"""A PC ISO written directly to USB can use a fourth partition for user data.

Only the disk identified in the live initramfs qualifies. Match the ISO's GPT
and kernel partition geometry before growing it, and never format an existing
partition. Both ISO boot loaders and the original three partitions stay in place.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import rpi_layout

LIVE = Path('/run/retroboot/live')
SYS = Path('/sys/class/block')
BASIC = 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7'
EFI = 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
LINUX = '0fc63daf-8483-4772-8e79-3d69d8477de4'
SECTOR = 512
MIN_BYTES = 2 << 30


def plan(table, kernel, disk, size):
    """Compute the exact new partition bounds in sectors, excluding both GPTs."""
    parts = table['partitions']
    names = [('Gap0', BASIC), ('EFI boot partition', EFI), ('Gap1', BASIC), ('RBUSB', LINUX)]
    if (table['label'] != 'gpt' or table['sectorsize'] != SECTOR or table['firstlba'] != 64
            or str(table.get('table-length')) != '248' or len(parts) not in (3, 4)
            or set(kernel) != set(range(1, len(parts) + 1))):
        raise ValueError('Use a direct copy of the PC ISO with no extra partitions.')
    end = 64
    for i, part in enumerate(parts, 1):
        node = kernel[i]
        if (part['node'] != disk + str(i) or '/dev/' + node['name'] != part['node']
                or (part['name'], part['type'].lower()) != names[i-1]
                or node['start'] != part['start'] * SECTOR or node['size'] != part['size'] * SECTOR
                or part['start'] != end or part['size'] <= 0):
            raise ValueError('The USB partition layout has changed.')
        end += part['size']
        if i == 3:
            start = end = (end + 64 + 2047) // 2048 * 2048
    last = size // SECTOR - 64
    space = (last + 1 - start) * SECTOR
    if space < MIN_BYTES:
        raise ValueError('This stick needs at least 2 GiB free after the installer.')
    if len(parts) == 4 and end != last + 1:
        raise ValueError('The USB data partition has an unexpected size.')
    return dict(start=start, last=last, bytes=space, existing=len(parts) == 4,
                identity=table['id'])


def identity(disk):
    if not re.fullmatch('/dev/sd[a-z]+', disk) or (LIVE / 'medium-device').read_text().strip() != disk:
        raise ValueError('Only the USB stick running this installer can be used.')
    sys = SYS / Path(disk).name
    seq = (LIVE / 'usb-diskseq').read_text().strip()
    if (not seq.isdigit() or (sys / 'diskseq').read_text().strip() != seq
            or not re.search(r'/usb[0-9]+/', str(sys.resolve()))
            or (sys / 'ro').read_text().strip() != '0'
            or (sys / 'queue/logical_block_size').read_text().strip() != '512'
            or not Path(disk).is_block_device() or os.path.realpath(disk) != disk):
        raise ValueError('The installer USB stick changed or is not writable.')
    return sys, seq


def inspect(disk):
    sys, seq = identity(disk)
    table = subprocess.check_output(['sfdisk', '--json', disk], stderr=subprocess.DEVNULL, timeout=10)
    result = plan(json.loads(table)['partitiontable'], rpi_layout.sysfs_partitions(disk),
                  disk, int((sys / 'size').read_text()) * SECTOR)
    result['identity'] += '-' + seq
    return result


def verify_volume(path):
    base = Path(path)
    if (base / '.rb-usb').is_symlink() or (base / '.rb-usb').read_text() != (LIVE / 'iso-marker').read_text():
        raise ValueError('This storage belongs to another installer.')
    if (base / '.rb-start').exists():
        raise ValueError('RetroBoot is already installed on this USB stick.')
    for name in ('downloads', 'images', 'config', 'logs', 'machines', 'network', 'state', 'bluetooth'):
        if (base / name).is_symlink():
            raise ValueError('Unexpected link on USB storage.')


def describe(disk):
    try:
        result = inspect(disk)
        if result['existing']:
            part = disk + '4'
            with tempfile.TemporaryDirectory(dir=LIVE) as tmp:
                subprocess.run(['mount', '-t', 'xfs', '-o', 'ro,norecovery,nosuid,nodev,noexec', part, tmp],
                               check=True, stderr=subprocess.DEVNULL)
                try:
                    verify_volume(tmp)
                    result['bytes'] = shutil.disk_usage(tmp).free
                finally:
                    subprocess.run(['umount', tmp], check=True)
        return result
    except ValueError as error:
        return {'message': str(error)}
    except (OSError, KeyError, TypeError, subprocess.SubprocessError):
        return {'message': 'Use a writable USB stick flashed directly from the PC ISO.'}
