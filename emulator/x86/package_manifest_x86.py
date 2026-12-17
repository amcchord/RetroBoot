#!/usr/bin/env python3
"""Generate manifest.json for the RetroBoot x86 (linux-x86-rN) package."""
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / 'emulator/manifests/x86.lock.json'
FILES = [
    'bin/qemu-system-i386',
    'share/qemu/bios-256k.bin',
    'share/qemu/vgabios-stdvga.bin',
    'share/qemu/vgabios-cirrus.bin',
    'share/qemu/kvmvapic.bin',
    'share/qemu/efi-pcnet.rom',
    'share/qemu/efi-e1000.rom',
    'share/qemu/acpi-rb-battery.aml',
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    pkg, work = Path(sys.argv[1]), Path(sys.argv[2])
    arch = os.environ.get('PORT_ARCH', 'x86_64')
    prepared = json.loads((work / 'prepared.json').read_text())
    if prepared['arch'] != arch:
        raise SystemExit('Prepared sources do not match the package architecture')
    arm64 = arch == 'arm64'
    cross = 'aarch64-linux-gnu-' if arm64 else ''
    lock = json.loads(LOCK_PATH.read_text())

    needed = [
        line.split('[')[1].rstrip(']')
        for line in subprocess.check_output(
            [cross + 'readelf', '-d', str(pkg / 'bin/qemu-system-i386')], text=True
        ).splitlines()
        if '(NEEDED)' in line
    ]
    configure = work / 'logs/configure.log'
    fw_from = os.environ.get('PORT_FIRMWARE_FROM') if os.environ.get('PORT_FIRMWARE') == 'copy' else None
    manifest = {
        'schema_version': 1,
        'package': lock['package'],
        'package_revision': lock['package_revision'],
        'flavor': lock['flavor'],
        'host': {
            'system': platform.system(),
            'machine': platform.machine(),
            'platform': platform.platform(),
        },
        'sources': lock,
        'prepared': prepared,
        'files': {
            f: {'sha256': sha(pkg / f), 'bytes': (pkg / f).stat().st_size}
            for f in FILES
        },
        'compiler': subprocess.check_output(
            [cross + 'gcc' if cross else 'cc', '--version'], text=True
        ).splitlines()[0],
        'build': {
            'extra_cflags': os.environ.get('PORT_OPT_CFLAGS', '-O2'),
            'target_list': lock['target_list'],
            'display_backend': 'retroboot',
            'configure_log_sha256': sha(configure) if configure.exists() else None,
        },
        'features': list(lock['features']),
        'dependencies': subprocess.check_output(
            [cross + 'pkg-config', '--modversion', 'glib-2.0', 'pixman-1', 'slirp', 'alsa'],
            text=True,
        ).splitlines(),
        'runtime_needed': needed,
        'port_source_files': {
            str(f.relative_to(ROOT)): sha(f)
            for f in sorted([
                LOCK_PATH,
                *(ROOT / 'emulator/x86').glob('*'),
                *(ROOT / e['path'] for e in lock['retroboot_patches']),
                ROOT / 'emulator/scripts/build-linux-x86.sh',
                ROOT / 'emulator/scripts/verify_package_x86.py',
            ])
            if f.is_file() and '__pycache__' not in str(f)
        },
        'runtime_qualification': 'not run',
    }
    if arm64:
        manifest['arch'] = 'aarch64'
        manifest['build']['cross_prefix'] = cross
        manifest['build']['fp_contract'] = 'off'
    else:
        for entry in lock['x86_64_display_patches']:
            manifest['port_source_files'][entry['path']] = sha(ROOT / entry['path'])
        manifest['features'].append('win9x-radeon-1')
    if fw_from:
        manifest['build']['firmware_from'] = {
            'package': fw_from,
            'bios_256k_sha256': sha(Path(fw_from) / 'share/qemu/bios-256k.bin'),
            'acpi_rb_battery_sha256': sha(Path(fw_from) / 'share/qemu/acpi-rb-battery.aml'),
        }
    (pkg / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
