"""Apple / Bandai Pippin (``-M pippin``) hardware backend and ``qemu-system-ppc`` builder."""
from __future__ import annotations

import logging
import os
import re
import stat
from pathlib import Path
from typing import Any

from . import roms as rom_mod
from .audio import qemu_audiodev
from .machines import MachineError, MachineUnavailable, safe_path
from .quadra import read_regular, write_new
from .util import read_json

log = logging.getLogger("retroboot.pippin")

FEATURE = "pippin-runtime-1"
CDDA_FEATURE = "pippin-cdda-1"
PACKAGE_BIN = "bin/qemu-system-ppc"
NO_PACKAGE = "This RetroBoot needs an updated PowerPC emulator before it can start Apple Pippin."
NO_ROM = (
    "Apple Pippin requires the 4 MB Kinka boot ROM. Download it or copy pippin.rom "
    "from a USB drive in RetroBoot setup."
)

ROM_BYTES = rom_mod.PIPPIN_ROM_BYTES
FLASH_BYTES = 131_072
NVRAM_BYTES = 8_192
PRAM_BYTES = 256

FLASH_FILE = "flash.img"
NVRAM_FILE = "nvram.img"
PRAM_FILE = "pram.img"

VIDEO_OUT_MODES = ("ntsc", "pal", "vga")
VIDEO_OUT_DIMENSIONS = {
    "ntsc": (640, 480),
    "pal": (640, 512),
    "vga": (640, 480),
}
MIN_RAM_MB = 5
MAX_RAM_MB = 16
DEFAULT_RAM_MB = 13
RAM_CHOICES = (5, 6, 8, 13, 16)
BOOT_MODES = ("chooser", "direct")

SCSI_CD_DEVICE = (
    "scsi-cd,bus=mesh-scsi.0,scsi-id=3,drive=cd0,"
    "vendor=SONY    ,product=CD-ROM CDU-8003A,ver=1.9a,"
    "quirk_mode_page_apple_vendor=on,"
    "quirk_mode_sense_rom_use_dbd=on,"
    "quirk_mode_page_vendor_specific_apple=on,"
    "quirk_mode_page_truncated=on"
)


def package_present(paths) -> bool:
    return (Path(paths.qemu_package) / PACKAGE_BIN).is_file()


def package_capable(root: Path) -> bool:
    root = Path(root)
    if not (root / PACKAGE_BIN).is_file():
        return False
    try:
        manifest = read_json(root / "manifest.json", 16 * 1024 * 1024)
    except (OSError, ValueError):
        return False
    features = set(manifest.get("features") or ())
    return {FEATURE, "display-retroboot"}.issubset(features)


def package_features(root: Path) -> set[str]:
    try:
        manifest = read_json(Path(root) / "manifest.json", 16 * 1024 * 1024)
    except (OSError, ValueError):
        return set()
    return set(manifest.get("features") or ())


def supply_rom(machine, paths) -> Path | None:
    """Stage a verified 4 MiB Pippin boot ROM into ``machine.dir`` (``0o644`` for ``rbguest``)."""
    for name in ("pippin.rom", "kinka13.rom", "bootrom.bin"):
        candidate = machine.dir / name
        try:
            st = os.lstat(candidate)
            if stat.S_ISREG(st.st_mode) and st.st_size == ROM_BYTES:
                data = read_regular(candidate, ROM_BYTES)
                rom_mod.validate_pippin_rom_bytes(data)
                if stat.S_IMODE(st.st_mode) != 0o644:
                    os.chmod(candidate, 0o644)
                return candidate
        except (OSError, ValueError, MachineError):
            continue
    roms_dir = getattr(paths, "roms_dir", None) if paths is not None else None
    if roms_dir is None:
        return None
    stored = rom_mod.RomManager(roms_dir).find(rom_mod.PIPPIN_KIND)
    if stored is None:
        return None
    try:
        data = read_regular(stored, ROM_BYTES)
        rom_mod.validate_pippin_rom_bytes(data)
    except (OSError, ValueError, MachineError):
        return None
    dest = machine.dir / "pippin.rom"
    write_new(machine.dir, dest, data, 0o644)
    return dest


def resolve_rom(machine, paths) -> Path | None:
    """Resolve and stage a 4 MiB Pippin boot ROM in ``machine.dir`` (from local copy or ``paths.roms_dir``)."""
    return supply_rom(machine, paths)


def prepare(machine, package: Path | None = None, paths=None) -> dict[str, bool]:
    """Ensure ``flash.img`` (128 KiB 0xFF), ``nvram.img`` (8 KiB 0x00), and ``pram.img`` (256 B 0x00) exist."""
    created: dict[str, bool] = {}
    specs = (
        (FLASH_FILE, FLASH_BYTES, b"\xff"),
        (NVRAM_FILE, NVRAM_BYTES, b"\x00"),
        (PRAM_FILE, PRAM_BYTES, b"\x00"),
    )
    for filename, size, fill in specs:
        p = machine.dir / filename
        if os.path.lexists(p):
            data = read_regular(p, size)
            if len(data) != size:
                raise MachineError(f"Pippin persistence file {filename} has an invalid size.")
            created[filename] = False
        else:
            write_new(machine.dir, p, fill * size, 0o660)
            created[filename] = True
    if paths is not None:
        supply_rom(machine, paths)
    return created


def effective_video_out(machine, settings: dict) -> str:
    ms = machine.settings()
    val = ms.get("video_out") or settings.get("pippin.video_out", "ntsc")
    if val not in VIDEO_OUT_MODES:
        raise MachineError(f"Pippin video output must be one of {VIDEO_OUT_MODES}.")
    return val


def effective_ram_mb(machine, settings: dict) -> int:
    ms = machine.settings()
    val = ms.get("ram_mb")
    if val is None:
        val = settings.get("pippin.ram_mb", DEFAULT_RAM_MB)
    if type(val) is not int or not MIN_RAM_MB <= val <= MAX_RAM_MB:
        raise MachineError(f"Pippin memory must be between {MIN_RAM_MB} MB and {MAX_RAM_MB} MB.")
    return val


def display_geometry(machine, settings: dict) -> tuple[int, int]:
    return VIDEO_OUT_DIMENSIONS[effective_video_out(machine, settings)]


def _resolve_active_disc(machine, settings: dict, paths, options) -> tuple[Path | None, bool]:
    if options.boot_cd is not None:
        return options.boot_cd, bool(options.boot_cd_drive)
    if options.cd_image is not None:
        return options.cd_image, False
    disc_id = settings.get("pippin.active_disc", "none")
    if not disc_id or disc_id == "none":
        disc_id = machine.settings().get("active_disc") or "none"
    if not disc_id or disc_id == "none":
        return None, False
    from .pippin_catalog import PippinCatalog
    cat = PippinCatalog(paths.pippin_games_dir, paths.downloads / "pippin")
    found = cat.resolve_disc(disc_id)
    return (Path(found["path"]), False) if found else (None, False)


def build_argv(machine, settings: dict, paths, display: dict | None, options) -> list[str]:
    """Build structured ``qemu-system-ppc`` argv for Apple / Bandai Pippin."""
    package = Path(safe_path(paths.qemu_package, "qemu package", "dir"))
    if not package_capable(package):
        raise MachineUnavailable(NO_PACKAGE)
    rom = resolve_rom(machine, paths)
    if rom is None:
        raise MachineUnavailable(NO_ROM)

    bios = package / "share/qemu"
    qemu = safe_path(package / PACKAGE_BIN, "qemu")
    rom_path = safe_path(rom, "Pippin boot ROM")
    flash = safe_path(machine.dir / FLASH_FILE, "Pippin flash")
    nvram = safe_path(machine.dir / NVRAM_FILE, "Pippin NVRAM")
    pram = safe_path(machine.dir / PRAM_FILE, "Pippin PRAM")

    video_out = effective_video_out(machine, settings)
    ram = effective_ram_mb(machine, settings)
    tb = options.tb_size_mb
    if type(tb) is not int or tb not in (128, 256, 512):
        tb = 512

    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id
    audio = (
        qemu_audiodev(options.audio_device)
        if settings.get("audio.enabled", True) and options.audio_capable
        else "none,id=snd0"
    )

    args = [
        qemu,
        "-accel", f"tcg,tb-size={tb}",
        "-M", f"pippin,video-out={video_out},audiodev=snd0",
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
        "-drive", f"file={flash},if=pflash,format=raw",
        "-drive", f"file={nvram},if=mtd,index=0,format=raw",
        "-drive", f"file={pram},if=mtd,index=1,format=raw",
    ]

    if options.lab_qmp is not None:
        args += ["-qmp", f"unix:{safe_path(options.lab_qmp, 'lab qmp', 'output')},server=on,wait=off"]

    cd_path, cd_is_drive = _resolve_active_disc(machine, settings, paths, options)
    scsi_cd = SCSI_CD_DEVICE
    if cd_path is not None:
        if cd_is_drive:
            drive_arg = f"file.driver=host_cdrom,file.filename={safe_path(cd_path, 'CD-ROM drive', 'device')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
        else:
            drive_arg = f"file={safe_path(cd_path, 'Pippin disc image')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
            if CDDA_FEATURE in package_features(package):
                cue_sidecar = Path(str(cd_path) + ".cue")
                if not cue_sidecar.is_file() and cd_path.suffix.lower() != ".cue":
                    alt_cue = cd_path.with_suffix(".cue")
                    if alt_cue.is_file():
                        cue_sidecar = alt_cue
                if cue_sidecar.is_file() and not os.path.islink(cue_sidecar):
                    scsi_cd += f",cue={safe_path(cue_sidecar, 'Pippin cue sidecar')}"
    else:
        drive_arg = "if=none,id=cd0,media=cdrom,readonly=on"

    args += [
        "-drive", drive_arg,
        "-device", scsi_cd,
    ]

    if options.display_backend == "retroboot":
        args += ["-display", f"retroboot,socket={safe_path(paths.display_sock, 'display socket', 'output')}"]
    elif options.display_backend == "vnc":
        args += ["-display", "none", "-vnc", f"unix:{safe_path(paths.vnc_sock, 'vnc socket', 'output')}"]
    else:
        raise MachineError("Unsupported display backend")

    return args
