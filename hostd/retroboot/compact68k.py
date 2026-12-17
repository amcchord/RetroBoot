"""Compact Macintosh (``-M mac128k``, ``mac512k``, ``macplus``, ``macse``, ``macclassic``) backend."""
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

log = logging.getLogger("retroboot.compact68k")

FEATURE = "compact-mac-1"
PACKAGE_BIN = "bin/qemu-system-m68k"
PACKAGE_FILES = (PACKAGE_BIN,)
PRAM_BYTES = 256
PRAM_FILE = "pram.img"
DEFAULT_MODEL = "macclassic"

NO_PACKAGE = "This RetroBoot needs an updated 68k emulator before it can start a Compact Macintosh."

MODELS: dict[str, dict[str, Any]] = {
    "mac128k": {
        "label": "Macintosh 128K",
        "rom_kind": rom_mod.MAC_128K_KIND,
        "rom_bytes": rom_mod.MAC_128K_ROM_BYTES,
        "ram_choices_kb": (128,),
        "default_ram_kb": 128,
        "has_scsi": False,
        "has_rom_disk": False,
    },
    "mac512k": {
        "label": "Macintosh 512K",
        "rom_kind": rom_mod.MAC_512K_KIND,
        "rom_bytes": rom_mod.MAC_512K_ROM_BYTES,
        "ram_choices_kb": (512,),
        "default_ram_kb": 512,
        "has_scsi": False,
        "has_rom_disk": False,
    },
    "macplus": {
        "label": "Macintosh Plus",
        "rom_kind": rom_mod.MAC_PLUS_KIND,
        "rom_bytes": rom_mod.MAC_PLUS_ROM_BYTES,
        "ram_choices_kb": (1024, 2048, 4096),
        "default_ram_kb": 4096,
        "has_scsi": True,
        "has_rom_disk": False,
    },
    "macse": {
        "label": "Macintosh SE (FDHD)",
        "rom_kind": rom_mod.MAC_SE_FDHD_KIND,
        "rom_bytes": rom_mod.MAC_SE_FDHD_ROM_BYTES,
        "ram_choices_kb": (1024, 2048, 4096),
        "default_ram_kb": 4096,
        "has_scsi": True,
        "has_rom_disk": False,
    },
    "macclassic": {
        "label": "Macintosh Classic",
        "rom_kind": rom_mod.MAC_CLASSIC_KIND,
        "rom_bytes": rom_mod.MAC_CLASSIC_ROM_BYTES,
        "ram_choices_kb": (1024, 2048, 4096),
        "default_ram_kb": 4096,
        "has_scsi": True,
        "has_rom_disk": True,
    },
}


def package_present(paths) -> bool:
    return (Path(paths.qemu_m68k_package) / PACKAGE_BIN).is_file()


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
    """True when ``argv`` invokes a Compact Macintosh model on ``qemu-system-m68k``."""
    if not argv or os.path.basename(str(argv[0])) != "qemu-system-m68k":
        return False
    for idx, arg in enumerate(argv[:-1]):
        if arg == "-M":
            machine_arg = str(argv[idx + 1]).split(",", 1)[0]
            return machine_arg in MODELS
    return False


def model_of(machine) -> str:
    """Return the Compact Macintosh model id (`mac128k`..`macclassic`)."""
    ms = machine.settings()
    tpl = machine.meta.get("template") if isinstance(machine.meta.get("template"), dict) else {}
    raw = ms.get("model") or machine.meta.get("model") or tpl.get("compactModel") or tpl.get("machineFamily") or DEFAULT_MODEL
    if raw == "compact68k":
        raw = DEFAULT_MODEL
    if raw not in MODELS:
        raise MachineError(f"Unsupported Compact Macintosh model: {raw!r}")
    return raw


def effective_ram_kb(machine, model: str, settings: dict) -> int:
    spec = MODELS[model]
    ms = machine.settings()
    val = ms.get("ram_kb")
    if val is None and isinstance(ms.get("ram_mb"), int) and not isinstance(ms.get("ram_mb"), bool):
        val = ms["ram_mb"] * 1024
    if val is None:
        val = spec["default_ram_kb"]
    if type(val) is not int or val not in spec["ram_choices_kb"]:
        raise MachineError(f"{spec['label']} memory must be one of {spec['ram_choices_kb']} KB.")
    return val


def supply_rom(machine, paths, model: str | None = None) -> Path | None:
    """Resolve and stage the verified ROM for ``model`` into ``machine.dir`` (``0o644``)."""
    m_id = model or model_of(machine)
    spec = MODELS[m_id]
    rom_kind = spec["rom_kind"]
    rom_bytes = spec["rom_bytes"]
    rom_spec = rom_mod.ROM_SPECS[rom_kind]

    candidates = [machine.rom]
    for alt in (rom_spec["filename"], "MacROM.rom", "MacROM.bin"):
        p = machine.dir / alt
        if p not in candidates:
            candidates.append(p)
    for candidate in candidates:
        try:
            st = os.lstat(candidate)
            if stat.S_ISREG(st.st_mode) and st.st_size == rom_bytes:
                data = read_regular(candidate, rom_bytes)
                rom_mod.validate_system_rom_bytes(data, rom_kind)
                if stat.S_IMODE(st.st_mode) != 0o644:
                    os.chmod(candidate, 0o644)
                return candidate
        except (OSError, ValueError, MachineError):
            continue

    roms_dir = getattr(paths, "roms_dir", None) if paths is not None else None
    if roms_dir is None:
        return None
    stored = rom_mod.RomManager(roms_dir).find(rom_kind)
    if stored is None:
        return None
    try:
        data = read_regular(stored, rom_bytes)
        rom_mod.validate_system_rom_bytes(data, rom_kind)
    except (OSError, ValueError, MachineError):
        return None
    dest = machine.rom
    write_new(machine.dir, dest, data, 0o644)
    return dest


def prepare(machine, package: Path | None = None, paths=None) -> dict[str, bool]:
    """Ensure 256-byte ``pram.img`` exists and stage the model's ROM into ``machine.dir``."""
    created: dict[str, bool] = {}
    p = machine.pram
    if os.path.lexists(p):
        data = read_regular(p, PRAM_BYTES)
        if len(data) != PRAM_BYTES:
            raise MachineError("Compact Macintosh PRAM file has an invalid size.")
        created[PRAM_FILE] = False
    else:
        write_new(machine.dir, p, b"\x00" * PRAM_BYTES, 0o660)
        created[PRAM_FILE] = True
    if paths is not None:
        created["rom"] = supply_rom(machine, paths) is not None
    return created


def build_argv(machine, settings: dict, paths, display: dict | None, options) -> list[str]:
    """Build structured ``qemu-system-m68k`` argv for Compact Macintosh models."""
    root = Path(paths.qemu_m68k_package)
    if not package_capable(root):
        raise MachineUnavailable(NO_PACKAGE)
    package = Path(safe_path(root, "68k emulator package", "dir"))
    share = package / "share/qemu"
    qemu = safe_path(package / PACKAGE_BIN, "qemu")

    model = model_of(machine)
    spec = MODELS[model]
    rom = supply_rom(machine, paths, model)
    if rom is None:
        raise MachineUnavailable(
            f"{spec['label']} requires its ROM ({spec['rom_bytes'] // 1024} KB). "
            f"Download or upload it on Storage & Media."
        )
    rom_path = safe_path(rom, f"{spec['label']} ROM")
    pram_path = safe_path(machine.pram, "Compact Macintosh PRAM")

    ram_kb = effective_ram_kb(machine, model, settings)
    ram_arg = f"{ram_kb}K" if ram_kb < 1024 else str(ram_kb // 1024)

    tb = options.tb_size_mb
    if type(tb) is not int or tb not in (32, 64, 128, 256, 512):
        raise MachineError("Unsupported translation buffer size")
    if tb == 32:
        try:
            manifest = read_json(root / "manifest.json", 16 * 1024 * 1024)
        except (OSError, ValueError):
            manifest = {}
        features = manifest.get("features") if isinstance(manifest, dict) else None
        if not isinstance(features, list) or "tcg-tb-evict" not in features:
            tb = 64

    ms = machine.settings()
    tpl = machine.meta.get("template") if isinstance(machine.meta.get("template"), dict) else {}
    rom_disk = ms["rom_disk"] if isinstance(ms.get("rom_disk"), bool) else bool(tpl.get("romDisk", False))
    machine_opts = f"{model},rom-disk=on,audiodev=snd0" if (model == "macclassic" and rom_disk) else f"{model},audiodev=snd0"

    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id
    audio_on = bool(settings.get("audio.enabled", True)) and options.audio_capable
    audio = qemu_audiodev(options.audio_device) if audio_on else "none,id=snd0"

    # The 64 KiB ROM times its chime and single-sided floppy drive with
    # CPU loops. Host scheduling must not change how many instructions run
    # between PWM samples or tachometer edges. About 1 us per instruction
    # models the original 68000. Alignment keeps guest time from running fast.
    # SE and Classic also calibrate delay loops against VIA timer 2. A
    # preempted vCPU can leave the count at one, leading to a divide error.
    # The shorter tick preserves their faster SCSI boot and startup sound.
    # The Plus polls Finder events continuously. A 256 ns tick keeps its
    # floppy and SCSI desktops from consuming a core while they wait.
    shift = {"mac128k": 10, "mac512k": 10, "macplus": 8, "macse": 6, "macclassic": 6}[model]
    if model == "macclassic" and rom_disk and not machine.disk.is_file():
        # ROM-disk boot has a roughly 15 guest-second wait without a SCSI
        # disk. Keep that wait near real time on a busy host.
        shift = 9
    args = [
        qemu,
        "-accel", f"tcg,tb-size={tb},thread=single",
        "-icount", f"shift={shift},align=on",
        "-M", machine_opts,
        "-m", ram_arg,
        "-bios", rom_path,
        "-L", str(share),
        "-drive", f"file={pram_path},if=mtd,format=raw",
    ]

    for idx, (key, default_name) in enumerate((("floppy", "floppy.img"), ("floppy_b", "floppy2.img"))):
        flp = ms.get(key)
        if not flp:
            cand = machine.dir / default_name
            if cand.is_file():
                flp = str(cand)
        if flp:
            args += ["-drive", f"file={safe_path(flp, f'floppy {idx}')},if=floppy,index={idx},format=raw"]

    if spec["has_scsi"]:
        if machine.disk.is_file():
            args += [
                "-device", "scsi-hd,scsi-id=0,drive=hd0",
                "-drive", f"file={safe_path(machine.disk, 'disk')},if=none,format=raw,id=hd0",
            ]
        boot_cd = options.boot_cd is not None
        if boot_cd:
            if options.boot_cd_drive:
                cd_arg = f"file.driver=host_cdrom,file.filename={safe_path(options.boot_cd, 'cd', 'device')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
            else:
                cd_arg = f"file={safe_path(options.boot_cd, 'cd')},if=none,id=cd0,media=cdrom,readonly=on,format=raw"
            args += ["-device", "scsi-cd,scsi-id=3,drive=cd0", "-drive", cd_arg]
        elif options.cd_image is not None:
            args += [
                "-device", "scsi-cd,scsi-id=3,drive=cd0",
                "-drive", f"file={safe_path(options.cd_image, 'cd image')},if=none,id=cd0,media=cdrom,readonly=on,format=raw",
            ]
        else:
            args += [
                "-device", "scsi-cd,scsi-id=3,drive=cd0",
                "-drive", "if=none,id=cd0,media=cdrom,readonly=on",
            ]
        if options.cd_drive is not None and not (boot_cd and options.boot_cd_drive):
            args += [
                "-device", "scsi-cd,scsi-id=4,drive=cd1",
                "-drive", f"file.driver=host_cdrom,file.filename={safe_path(options.cd_drive, 'cd drive', 'device')},if=none,id=cd1,media=cdrom,readonly=on,format=raw",
            ]

    args += ["-name", name, "-audiodev", audio]
    if options.display_backend == "retroboot":
        args += ["-display", f"retroboot,socket={safe_path(paths.display_sock, 'display socket', 'output')}"]
    elif options.display_backend == "vnc":
        args += ["-display", "none", "-vnc", f"unix:{safe_path(paths.vnc_sock, 'vnc socket', 'output')}"]
    else:
        raise MachineError("Unsupported display backend")

    args += [
        "-qmp", f"unix:{safe_path(paths.qmp_control, 'qmp control', 'output')},server=on,wait=off",
        "-qmp", f"unix:{safe_path(paths.qmp_events, 'qmp events', 'output')},server=on,wait=off",
    ]
    if options.lab_qmp is not None:
        args += ["-qmp", f"unix:{safe_path(options.lab_qmp, 'lab qmp', 'output')},server=on,wait=off"]
    args += ["-action", "reboot=shutdown", "-rtc", "base=localtime",
             "-serial", f"file:{safe_path(paths.serial_log, 'serial log', 'output')}"]
    return args
