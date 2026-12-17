"""Power Mac G5 (``PowerMac7,3``, PowerPC 970FX) backend and ``qemu-system-ppc64`` builder."""
from __future__ import annotations

import logging
import os
import re
import stat
from pathlib import Path
from typing import Any

from . import g5_graphics, osx, roms as rom_mod
from .audio import qemu_audiodev
from .display import osx_target
from .guestnet import slirp_hostfwd_suffix
from .machines import MachineError, MachineUnavailable, disk_format, guest_geometry, resolved_extra_disks, safe_path
from .quadra import read_regular, write_new
from .util import read_json

log = logging.getLogger("retroboot.g5")

FEATURE = "g5-runtime-1"
QEMU_FEATURE = "g5-qemu-11.1-1"
FIRMWARE_FEATURE = "g5-firmware-1"
RV100_GL_FEATURE = "g5-ati-rv100-egl-1"
PACKAGE_BIN = "bin/qemu-system-ppc64"
FIRMWARE = "share/qemu/openbios-ppc64-g5"
PACKAGE_FILES = (
    PACKAGE_BIN,
    FIRMWARE,
    "share/qemu/qemu_vga.ndrv",
    "share/qemu/vgabios-stdvga.bin",
)
NO_PACKAGE = "This RetroBoot needs the Power Mac G5 emulator package before it can start a G5 Mac."

STANDARD = "standard"
RADEON_9800 = "ati-radeon9800"
RADEON_7000 = "ati-radeon7000"
GRAPHICS_CARDS = (RADEON_9800, RADEON_7000, STANDARD)
GL_MODES = ("fast", "on", "off")

MIN_CPUS = 1
MAX_CPUS = 16
DEFAULT_CPUS = 2
MIN_RAM_MB = 512
MAX_RAM_MB = 16384
DEFAULT_RAM_MB = 2048
RAM_CHOICES = (512, 1024, 1536, 2048, 3072, 4096, 6144, 8192, 12288, 16384)
NVRAM_BYTES = osx.NVRAM_BYTES


def package_present(paths) -> bool:
    return (Path(paths.qemu_g5_package) / PACKAGE_BIN).is_file()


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
    return {FEATURE, QEMU_FEATURE, FIRMWARE_FEATURE, "display-retroboot"}.issubset(features)


def rv100_gl_capable(root: Path | None) -> bool:
    """True when the G5 emulator package advertises Radeon 7000 (RV100) EGL/GLES 3D support."""
    if not package_capable(root):
        return False
    try:
        manifest = read_json(Path(root) / "manifest.json", 16 * 1024 * 1024)
    except (OSError, ValueError):
        return False
    return RV100_GL_FEATURE in set(manifest.get("features") or ())


def read_nvram(path: Path) -> bytes:
    """Read G5 16 KiB dual-bank flash NVRAM (allows blank 0xFF before first OpenBIOS format)."""
    try:
        data = read_regular(path, NVRAM_BYTES)
    except (OSError, ValueError) as exc:
        raise MachineError("This G5 Mac's startup memory could not be read.") from exc
    if len(data) != NVRAM_BYTES:
        raise MachineError("This G5 Mac's startup memory size is invalid.")
    return data


def rtc_base_for_nvram(path: Path) -> str:
    """Compute QEMU ``-rtc`` base from Core99 NVRAM if formatted, else ``base=utc``."""
    try:
        data = read_nvram(path)
    except MachineError:
        return "base=utc"
    if osx.valid_banks(data):
        try:
            return osx.rtc_base(data)
        except MachineError:
            return "base=utc"
    return "base=utc"


def prepare(machine, package: Path | None = None, paths=None) -> bool:
    """Ensure ``nvram.img`` exists and stage verified ATI ROMs into ``machine.dir`` (``0o644``)."""
    created = False
    if os.path.lexists(machine.nvram):
        read_nvram(machine.nvram)
    else:
        write_new(machine.dir, machine.nvram, b"\xff" * NVRAM_BYTES, 0o660)
        created = True
    if paths is not None:
        for card in (RADEON_9800, RADEON_7000):
            supply_rom(machine, card, paths)
    return created


def effective_cpus(machine, settings: dict) -> int:
    ms = machine.settings()
    raw = ms.get("g5_cpus")
    if raw is None:
        raw = settings.get("machine.g5_cpus", DEFAULT_CPUS)
    if type(raw) is not int or not MIN_CPUS <= raw <= MAX_CPUS:
        raise MachineError(f"Power Mac G5 CPU count must be between {MIN_CPUS} and {MAX_CPUS}.")
    if getattr(machine, "guest_os", "") == "macosx-10.3":
        return min(raw, 2)
    return raw


def effective_ram_mb(machine, settings: dict) -> int:
    ms = machine.settings()
    raw = ms.get("g5_ram_mb")
    if raw is None:
        raw = ms.get("ram_mb")
    if raw is None:
        raw = settings.get("machine.g5_ram_mb", DEFAULT_RAM_MB)
    if type(raw) is not int or not MIN_RAM_MB <= raw <= MAX_RAM_MB:
        raise MachineError(f"Power Mac G5 memory must be between {MIN_RAM_MB} MB and {MAX_RAM_MB} MB.")
    return raw


def _locate_card_rom(machine, card: str, paths, *, stage: bool = True) -> Path | None:
    if card == RADEON_9800:
        names = ("ati-radeon-9800.rom", "radeon9800.rom")
        kind = rom_mod.RADEON_9800_KIND
    elif card == RADEON_7000:
        names = ("ati-radeon-7000.rom", "radeon7000.rom")
        kind = rom_mod.RADEON_7000_KIND
    else:
        return None
    for name in names:
        candidate = machine.dir / name
        try:
            st = os.lstat(candidate)
            if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= rom_mod.ATI_MAX_USER_BYTES:
                data = read_regular(candidate, rom_mod.ATI_MAX_USER_BYTES)
                rom_mod.validate_ati_rom_bytes(data, kind)
                if stage and stat.S_IMODE(st.st_mode) != 0o644:
                    os.chmod(candidate, 0o644)
                return candidate
        except (OSError, ValueError, MachineError):
            continue
    roms_dir = getattr(paths, "roms_dir", None) if paths is not None else None
    if roms_dir is None:
        return None
    stored = rom_mod.RomManager(roms_dir).find(kind)
    if stored is None:
        return None
    try:
        data = read_regular(stored, rom_mod.ATI_MAX_USER_BYTES)
        rom_mod.validate_ati_rom_bytes(data, kind)
    except (OSError, ValueError, MachineError):
        return None
    if not stage:
        return stored
    dest = machine.dir / names[0]
    write_new(machine.dir, dest, data, 0o644)
    return dest


def supply_rom(machine, card: str, paths) -> Path | None:
    """Stage a verified ATI FCode ROM into ``machine.dir`` (``0o644`` for ``rbguest``).

    ``RomManager`` keeps ``/var/lib/retroboot/roms/`` at ``0o700`` (``root:root``),
    so QEMU (running as ``rbguest``) cannot read from ``paths.roms_dir`` directly.
    Mirroring ``quadra.supply_rom()``, copy verified ROM bytes into ``machine.dir``
    with mode ``0o644`` while leaving ``paths.roms_dir`` private.
    """
    return _locate_card_rom(machine, card, paths, stage=True)


def resolve_card_rom(machine, card: str, paths, *, stage: bool = True) -> Path | None:
    """Look up and optionally stage a verified ATI FCode ROM in ``machine.dir``."""
    return _locate_card_rom(machine, card, paths, stage=stage)


def resolve_graphics(machine, settings: dict, paths, *, boot_cd: bool = False, stage_rom: bool = True) -> dict[str, Any]:
    """Resolve effective G5 graphics card, GL mode, and ROM path with Standard VGA fallback."""
    ms = machine.settings()
    requested = ms.get("g5_graphics") or settings.get("display.g5_graphics", RADEON_9800)
    if requested not in GRAPHICS_CARDS:
        requested = RADEON_9800
    req_gl = ms.get("g5_gl_mode") or settings.get("display.g5_gl_mode", "on")
    if req_gl not in GL_MODES:
        req_gl = "on"
    if boot_cd:
        return {
            "requested": requested,
            "requested_gl_mode": req_gl,
            "card": STANDARD,
            "gl_mode": "off",
            "rom": None,
            "fallback": "boot-cd",
            "gl_fallback": None,
        }

    gl_ready = g5_graphics.hardware_ready()
    eff_gl = req_gl if gl_ready else "off"
    gl_fallback = "host-gl" if req_gl in ("fast", "on") and not gl_ready else None

    if requested in (RADEON_9800, RADEON_7000):
        rom_path = resolve_card_rom(machine, requested, paths, stage=stage_rom)
        if rom_path is None:
            log.info("G5 %s ROM missing for %s; falling back to Standard VGA", requested, machine.id)
            return {
                "requested": requested,
                "requested_gl_mode": req_gl,
                "card": STANDARD,
                "gl_mode": "off",
                "rom": None,
                "fallback": "missing-rom",
                "gl_fallback": None,
            }
        if requested == RADEON_7000:
            pkg = getattr(paths, "qemu_g5_package", None) if paths is not None else None
            if rv100_gl_capable(pkg):
                rv100_ready = g5_graphics.rv100_hardware_ready()
                rv100_gl = "on" if req_gl in ("fast", "on") and rv100_ready else "off"
                rv100_fb = "host-gl" if req_gl in ("fast", "on") and not rv100_ready else None
            else:
                rv100_gl = "off"
                rv100_fb = None
            return {
                "requested": requested,
                "requested_gl_mode": req_gl,
                "card": requested,
                "gl_mode": rv100_gl,
                "rom": rom_path,
                "fallback": None,
                "gl_fallback": rv100_fb,
            }
        return {
            "requested": requested,
            "requested_gl_mode": req_gl,
            "card": requested,
            "gl_mode": eff_gl,
            "rom": rom_path,
            "fallback": None,
            "gl_fallback": gl_fallback,
        }

    return {
        "requested": requested,
        "requested_gl_mode": req_gl,
        "card": STANDARD,
        "gl_mode": "off",
        "rom": None,
        "fallback": None,
        "gl_fallback": None,
    }


def build_argv(machine, settings: dict, paths, display: dict | None, options) -> list[str]:
    """Build structured ``qemu-system-ppc64`` argv for Power Mac G5 (``PowerMac7,3``)."""
    package = Path(safe_path(paths.qemu_g5_package, "Power Mac G5 emulator package", "dir"))
    if not package_capable(package):
        raise MachineUnavailable(NO_PACKAGE)

    bios = package / "share/qemu"
    qemu = safe_path(package / PACKAGE_BIN, "G5 emulator")
    firmware = safe_path(package / FIRMWARE, "Power Mac G5 OpenBIOS")
    disk = safe_path(machine.disk, "disk")
    nvram = safe_path(machine.nvram, "G5 startup memory")
    rtc = rtc_base_for_nvram(machine.nvram)

    cpus = effective_cpus(machine, settings)
    ram = effective_ram_mb(machine, settings)
    tb = options.tb_size_mb
    if type(tb) is not int or tb not in (128, 256, 512):
        raise MachineError("Unsupported translation buffer size")

    target = osx_target(machine, display, settings)
    w, h = target or guest_geometry(
        display, settings.get("display.guest_size", "auto"), settings.get("display.pixel_scale", "auto"))
    w = max(640, (w // 8) * 8)
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id
    audio = (
        qemu_audiodev(options.audio_device)
        if settings.get("audio.enabled", True) and options.audio_capable
        else "none,id=snd0"
    )
    boot_cd = options.boot_cd is not None

    args = [
        qemu,
        "-L", str(bios),
        "-bios", firmware,
        "-name", name,
        "-accel", f"tcg,tb-size={tb}",
        "-M", "mac99,via=pmu",
        "-cpu", "970fx",
        "-smp", str(cpus),
        "-m", str(ram),
        "-audiodev", audio,
        "-global", "macio-newworld.audiodev=snd0",
        "-rtc", rtc,
        "-drive", f"if=mtd,index=0,file={nvram},format=raw",
        "-drive", f"file={disk},format=raw,if=none,id=sata0",
        "-device", "ide-hd,bus=sata.0,drive=sata0",
    ]

    cd = options.boot_cd or options.cd_image
    cd_drive = bool(options.boot_cd and options.boot_cd_drive)
    medium = "if=ide,index=0,media=cdrom,id=cd0,readonly=on"
    if cd is not None:
        if cd_drive:
            medium += f",file.driver=host_cdrom,file.filename={safe_path(cd, 'CD-ROM drive', 'device')},format=raw"
        else:
            medium += f",file={safe_path(cd, 'CD image')},format=raw"
    args += ["-drive", medium, "-boot", "d" if boot_cd else "c"]
    for i, ep in enumerate(resolved_extra_disks(machine)):
        p_str = safe_path(ep, f"extra disk {ep.name}")
        fmt = disk_format(ep)
        if i == 0:
            args += ["-drive", f"file={p_str},format={fmt},if=none,id=sata1",
                     "-device", "ide-hd,bus=sata.1,drive=sata1"]
        elif i == 1:
            args += ["-drive", f"file={p_str},format={fmt},if=none,id=extra1",
                     "-device", "ide-hd,bus=ide.2,unit=1,drive=extra1"]
        else:
            args += ["-drive", f"file={p_str},format={fmt},if=none,id=extra{i}",
                     "-device", f"usb-storage,bus=usb-bus.2,drive=extra{i}"]

    gfx = resolve_graphics(machine, settings, paths, boot_cd=boot_cd)
    if gfx["card"] == RADEON_9800:
        rom = safe_path(gfx["rom"], "ATI Radeon 9800 ROM")
        args += [
            "-vga", "none",
            "-device", f"ati-radeon9800,bus=pci.0,addr=0x10,gl={gfx['gl_mode']},romfile={rom}",
        ]
    elif gfx["card"] == RADEON_7000:
        rom = safe_path(gfx["rom"], "ATI Radeon 7000 ROM")
        dev = f"ati-vga,model=rv100,bus=pci.0,addr=0x10,agp=on,romfile={rom}"
        if target:
            # Without a preferred timing RV100 describes a 1152 x 870 CRT.
            # Keep this card's native refresh and change only its geometry.
            dev += f",xres={w},yres={h}"
        if rv100_gl_capable(package):
            dev += f",gl={gfx['gl_mode']}"
        args += [
            "-vga", "none",
            "-device", dev,
        ]
    else:
        args += [
            "-vga", "std",
            "-global", "VGA.host-resize=on",
            "-global", "VGA.vgamem_mb=64",
            "-g", f"{w}x{h}x32",
        ]

        if target:
            args += ["-global", f"VGA.xres={w}", "-global", f"VGA.yres={h}",
                     "-global", "VGA.refresh_rate=60000"]

    args += ["-prom-env", "output-device=ttya"]

    guest_os = str(getattr(machine, "guest_os", "") or "")
    tablet_inset = guest_os.startswith("macosx-10.4") or guest_os.startswith("macosx-10.5")
    # The U3 board creates its own keyboard and mouse on the first K2
    # OHCI controller. Adding another keyboard on the default NEC EHCI
    # bus can leave both keyboard and tablet unresponsive after boot.
    tablet = "usb-tablet,axis-inset=75" if tablet_inset else "usb-tablet"
    args += ["-device", tablet + ",bus=usb-bus.0"]

    if settings.get("share.enabled") and not boot_cd:
        tag = settings.get("share.volume_name") or "RetroBoot Share"
        if not re.fullmatch(r"[A-Za-z0-9 _-]{1,27}", tag):
            raise MachineError("Invalid classic volume name")
        share = safe_path(paths.share, "share path", "dir")
        args += [
            "-fsdev", f"local,id=hostshare,path={share},security_model=none,macos_compat=on",
            "-device", f"virtio-9p-pci,bus=pcix1,addr=0x2,fsdev=hostshare,mount_tag={tag}",
        ]

    net_arg = f"user,model=sungem{slirp_hostfwd_suffix(settings)}" if settings.get("network.guest", "nat") == "nat" else "none"
    args += [
        "-nic", net_arg,
        "-serial", f"file:{safe_path(paths.serial_log, 'serial log', 'output')}",
        "-action", "reboot=shutdown",
        "-qmp", f"unix:{safe_path(paths.qmp_control, 'qmp control', 'output')},server=on,wait=off",
        "-qmp", f"unix:{safe_path(paths.qmp_events, 'qmp events', 'output')},server=on,wait=off",
    ]
    if options.lab_qmp is not None:
        args += ["-qmp", f"unix:{safe_path(options.lab_qmp, 'lab qmp', 'output')},server=on,wait=off"]

    if options.display_backend == "retroboot":
        args += ["-display", f"retroboot,socket={safe_path(paths.display_sock, 'display socket', 'output')}"]
    elif options.display_backend == "vnc":
        args += ["-display", "none", "-vnc", f"unix:{safe_path(paths.vnc_sock, 'vnc socket', 'output')}"]
    else:
        raise MachineError("Unsupported display backend")

    return args
