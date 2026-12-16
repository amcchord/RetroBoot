"""Old World Power Macintosh (``-M pmac7500``, PowerPC 604e) hardware backend."""
from __future__ import annotations

import logging
import os
import re
import stat
from pathlib import Path

from . import roms as rom_mod
from .audio import qemu_audiodev
from .machines import MachineError, MachineUnavailable, safe_path
from .quadra import read_regular, write_new
from .util import read_json

log = logging.getLogger("retroboot.oldworld")

FEATURE = "oldworld-pmac7500-1"
PACKAGE_BIN = "bin/qemu-system-ppc"
PACKAGE_FILES = (PACKAGE_BIN,)
NO_PACKAGE = "This RetroBoot needs an updated PowerPC emulator before it can start a Power Macintosh 7500."
NO_ROM = (
    "Power Macintosh 7500 requires the 4 MB Power Mac 7500/8500/9500 ROM. "
    "Download or upload it on Storage & Media."
)

ROM_BYTES = rom_mod.PMAC_7500_ROM_BYTES
NVRAM_BYTES = 8_192
PRAM_BYTES = 256
NVRAM_FILE = "nvram.img"
PRAM_FILE = "pram.img"
# Mac OS 8.6 writes warm-resume / diagnostic state ('RobG' at 0x117c, counters,
# vectors) into 0x1044..0x12ff without clearing it on shutdown, causing Open
# Firmware on cold -M pmac7500 boots to halt at '>'.  Apple XPRAM (0x1300..0x13ff),
# Name Registry properties like 'gprf' display mode (0x1400..0x17ff), and Open
# Firmware (0x1800..0x1fff) live above 0x1300 and must be preserved.
NVRAM_WARM_START = 0x1044
NVRAM_WARM_END = 0x1300

MIN_RAM_MB = 64
MAX_RAM_MB = 512
DEFAULT_RAM_MB = 128
RAM_CHOICES = (64, 128, 256, 512)

SCSI_CD_QUIRKS = (
    "vendor=SONY    ,product=CD-ROM CDU-8003A,ver=1.9a,"
    "quirk_mode_page_apple_vendor=on,"
    "quirk_mode_sense_rom_use_dbd=on,"
    "quirk_mode_page_vendor_specific_apple=on,"
    "quirk_mode_page_truncated=on"
)


def package_present(paths) -> bool:
    return (Path(paths.qemu_package) / PACKAGE_BIN).is_file()


def package_capable(root: Path | None) -> bool:
    if root is None:
        return False
    root = Path(root)
    if not (root / PACKAGE_BIN).is_file():
        return False
    try:
        manifest = read_json(root / "manifest.json", 16 * 1024 * 1024)
    except (OSError, ValueError):
        return False
    features = set(manifest.get("features") or ())
    return {FEATURE, "display-retroboot"}.issubset(features)


def in_argv(argv: list[str]) -> bool:
    """True when ``argv`` invokes ``-M pmac7500`` on ``qemu-system-ppc``."""
    if not argv or os.path.basename(str(argv[0])) != "qemu-system-ppc":
        return False
    for idx, arg in enumerate(argv[:-1]):
        if arg == "-M":
            return str(argv[idx + 1]).split(",", 1)[0] == "pmac7500"
    return False


def effective_ram_mb(machine, settings: dict) -> int:
    ms = machine.settings()
    val = ms.get("ram_mb")
    if val is None:
        val = DEFAULT_RAM_MB
    if type(val) is not int or val not in RAM_CHOICES:
        raise MachineError(f"Power Mac 7500 memory must be one of {RAM_CHOICES} MB.")
    return val


def supply_rom(machine, paths) -> Path | None:
    """Stage a verified 4 MiB Power Mac 7500 ROM into ``machine.dir`` (``0o644``)."""
    candidates = [machine.rom]
    for alt in ("pmac-7500.rom", "pmac7500.rom", "MacROM.rom"):
        p = machine.dir / alt
        if p not in candidates:
            candidates.append(p)
    for candidate in candidates:
        try:
            st = os.lstat(candidate)
            if stat.S_ISREG(st.st_mode) and st.st_size == ROM_BYTES:
                data = read_regular(candidate, ROM_BYTES)
                rom_mod.validate_system_rom_bytes(data, rom_mod.PMAC_7500_KIND)
                if stat.S_IMODE(st.st_mode) != 0o644:
                    os.chmod(candidate, 0o644)
                return candidate
        except (OSError, ValueError, MachineError):
            continue

    roms_dir = getattr(paths, "roms_dir", None) if paths is not None else None
    if roms_dir is None:
        return None
    stored = rom_mod.RomManager(roms_dir).find(rom_mod.PMAC_7500_KIND)
    if stored is None:
        return None
    try:
        data = read_regular(stored, ROM_BYTES)
        rom_mod.validate_system_rom_bytes(data, rom_mod.PMAC_7500_KIND)
    except (OSError, ValueError, MachineError):
        return None
    dest = machine.rom
    write_new(machine.dir, dest, data, 0o644)
    return dest


def sanitize_nvram(data: bytes) -> bytes:
    """Clear volatile warm-resume state (``0x1044..0x12ff``) while keeping PRAM/OF."""
    if len(data) != NVRAM_BYTES:
        return data
    if not any(data[NVRAM_WARM_START:NVRAM_WARM_END]):
        return data
    buf = bytearray(data)
    buf[NVRAM_WARM_START:NVRAM_WARM_END] = b"\x00" * (NVRAM_WARM_END - NVRAM_WARM_START)
    return bytes(buf)


def prepare(machine, package: Path | None = None, paths=None) -> dict[str, bool]:
    """Ensure ``nvram.img`` (8 KiB) and ``pram.img`` (256 B) exist and stage the 7500 ROM."""
    created: dict[str, bool] = {"nvram_sanitized": False}
    for filename, path, size in (
        (NVRAM_FILE, machine.nvram, NVRAM_BYTES),
        (PRAM_FILE, machine.pram, PRAM_BYTES),
    ):
        if os.path.lexists(path):
            data = read_regular(path, size)
            if len(data) != size:
                raise MachineError(f"Power Mac 7500 persistence file {filename} has an invalid size.")
            created[filename] = False
            if filename == NVRAM_FILE:
                sanitized = sanitize_nvram(data)
                if sanitized != data:
                    write_new(machine.dir, path, sanitized, 0o660)
                    created["nvram_sanitized"] = True
        else:
            write_new(machine.dir, path, b"\x00" * size, 0o660)
            created[filename] = True
    if paths is not None:
        created["rom"] = supply_rom(machine, paths) is not None
    return created


def build_argv(machine, settings: dict, paths, display: dict | None, options) -> list[str]:
    """Build structured ``qemu-system-ppc`` argv for Power Macintosh 7500 (``-M pmac7500``)."""
    package = Path(safe_path(paths.qemu_package, "qemu package", "dir"))
    if not package_capable(package):
        raise MachineUnavailable(NO_PACKAGE)
    rom = supply_rom(machine, paths)
    if rom is None:
        raise MachineUnavailable(NO_ROM)

    bios = package / "share/qemu"
    qemu = safe_path(package / PACKAGE_BIN, "qemu")
    rom_path = safe_path(rom, "Power Mac 7500 ROM")
    nvram_path = safe_path(machine.nvram, "Power Mac 7500 NVRAM")
    pram_path = safe_path(machine.pram, "Power Mac 7500 PRAM")

    ram = effective_ram_mb(machine, settings)
    tb = options.tb_size_mb
    if type(tb) is not int or tb not in (128, 256, 512):
        tb = 512

    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id
    audio_on = bool(settings.get("audio.enabled", True)) and options.audio_capable
    audio = qemu_audiodev(options.audio_device) if audio_on else "none,id=snd0"

    args = [
        qemu,
        "-accel", f"tcg,tb-size={tb}",
        "-M", "pmac7500,audiodev=snd0",
        "-m", str(ram),
        "-bios", rom_path,
        "-L", str(bios),
        "-name", name,
        "-audiodev", audio,
        "-action", "reboot=shutdown",
        "-rtc", "base=localtime",
        "-qmp", f"unix:{safe_path(paths.qmp_control, 'qmp control', 'output')},server=on,wait=off",
        "-qmp", f"unix:{safe_path(paths.qmp_events, 'qmp events', 'output')},server=on,wait=off",
        "-serial", f"file:{safe_path(paths.serial_log, 'serial log', 'output')}",
        "-drive", f"file={nvram_path},if=mtd,index=0,format=raw",
        "-drive", f"file={pram_path},if=mtd,index=1,format=raw",
    ]

    if options.lab_qmp is not None:
        args += ["-qmp", f"unix:{safe_path(options.lab_qmp, 'lab qmp', 'output')},server=on,wait=off"]

    if machine.optional_usb and machine.settings().get("usb_controller") is True:
        # The first Bandit PCI slot maps to Grand Central's PCI A IRQ.
        args += ["-device", "pci-ohci,id=direct-usb,addr=0xd"]
    if machine.disk.is_file():
        args += [
            "-drive", f"file={safe_path(machine.disk, 'disk')},if=none,id=hd0,format=raw",
            "-device", "scsi-hd,bus=mesh-scsi.0,scsi-id=0,drive=hd0",
        ]

    boot_cd = options.boot_cd is not None
    if boot_cd:
        if options.boot_cd_drive:
            cd_arg = f"file.driver=host_cdrom,file.filename={safe_path(options.boot_cd, 'cd', 'device')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
        else:
            cd_arg = f"file={safe_path(options.boot_cd, 'cd')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
    elif options.cd_image is not None:
        cd_arg = f"file={safe_path(options.cd_image, 'cd image')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
    else:
        cd_arg = "if=none,id=cd0,media=cdrom,readonly=on"

    args += [
        "-drive", cd_arg,
        "-device", f"scsi-cd,bus=mesh-scsi.0,scsi-id=3,drive=cd0,{SCSI_CD_QUIRKS}",
    ]

    if options.cd_drive is not None and not (boot_cd and options.boot_cd_drive):
        args += [
            "-drive", f"file.driver=host_cdrom,file.filename={safe_path(options.cd_drive, 'cd drive', 'device')},if=none,id=cd1,media=cdrom,readonly=on,format=raw",
            "-device", f"scsi-cd,bus=mesh-scsi.0,scsi-id=4,drive=cd1,{SCSI_CD_QUIRKS}",
        ]

    if options.display_backend == "retroboot":
        args += ["-display", f"retroboot,socket={safe_path(paths.display_sock, 'display socket', 'output')}"]
    elif options.display_backend == "vnc":
        args += ["-display", "none", "-vnc", f"unix:{safe_path(paths.vnc_sock, 'vnc socket', 'output')}"]
    else:
        raise MachineError("Unsupported display backend")

    return args
