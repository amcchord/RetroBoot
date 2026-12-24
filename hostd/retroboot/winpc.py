"""Classic Windows PC backend (Windows for Workgroups 3.11, Windows 95, Windows 98 SE).

Runs ``qemu-system-i386`` from ``/usr/lib/retroboot/qemu-x86/`` (``linux-x86-rN``,
``Paths.qemu_x86_package``).  Never falls back to PowerPC or 68k emulator binaries
and never shares Mac OS ROMs, PRAM, or classic Mac disk preparation.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .audio import qemu_audiodev
from .display import guest_geometry, win311_geometry
from .guestnet import slirp_hostfwd_suffix
from .machines import WINPC, WIN_OS_CHOICES, WIN_PROFILES, MachineError, MachineUnavailable, disk_format, resolved_extra_disks, safe_path
from .util import read_json

if TYPE_CHECKING:
    from .config import Paths
    from .machines import LaunchOptions, Machine

log = logging.getLogger("retroboot.winpc")

# --- Package layout (/usr/lib/retroboot/qemu-x86/) ---------------------------------------
PACKAGE_BIN = "bin/qemu-system-i386"
BIOS_FILE = "share/qemu/bios-256k.bin"
VGABIOS_STD = "share/qemu/vgabios-stdvga.bin"
VGABIOS_CIRRUS = "share/qemu/vgabios-cirrus.bin"
ACPI_BATTERY_AML = "share/qemu/acpi-rb-battery.aml"
RB_DISPLAY_FEATURE = "rb-display-1"
RADEON_FEATURE = "win9x-radeon-1"
PACKAGE_MANIFEST = "manifest.json"
PACKAGE_FILES = (PACKAGE_BIN, BIOS_FILE, VGABIOS_STD, VGABIOS_CIRRUS, ACPI_BATTERY_AML)
CRITICAL_PACKAGE_FILES = (PACKAGE_BIN, BIOS_FILE)

NO_PACKAGE = ("Classic Windows PC support requires the RetroBoot x86 emulator package "
              "(/usr/lib/retroboot/qemu-x86).")

PROFILES: dict[str, dict[str, Any]] = {
    "win311": {
        "os_label": WIN_OS_CHOICES["win311"],
        "cpu": "486",
        "cpu_label": "Intel 80486DX",
        "auto_ram_mb": 16,
        "vga": "cirrus",
        "supports_3d": False,
        "supports_usb": False,
        "supports_acpi": False,
        "supports_airport": True,
        "nic": "pcnet",
        "audio": "sb16",
        "pointer": "vmmouse",
        "pci_slots": {"nic": "0x3", "ahci": "0x4"},
    },
    "win95": {
        "os_label": WIN_OS_CHOICES["win95"],
        "cpu": "pentium",
        "cpu_label": "Intel Pentium",
        "auto_ram_mb": 64,
        "vga": "std",
        "supports_3d": True,
        "supports_usb": False,
        "supports_acpi": False,
        "supports_airport": True,
        "nic": "pcnet",
        "audio": "sb16",
        "pointer": "vmmouse",
        "pci_slots": {"voodoo2": "0x3", "nic": "0x4", "ahci": "0x5"},
    },
    "win98": {
        "os_label": WIN_OS_CHOICES["win98"],
        "cpu": "pentium2",
        "cpu_label": "Intel Pentium II",
        "auto_ram_mb": 128,
        "vga": "std",
        "supports_3d": True,
        "supports_usb": True,
        "supports_acpi": True,
        "supports_airport": True,
        "nic": "pcnet",
        "audio": "ES1370",
        "pointer": "usb-tablet",
        "pci_slots": {"voodoo2": "0x3", "audio": "0x4", "nic": "0x5", "ahci": "0x6"},
    },
}

VALID_RAM_INTS = (16, 32, 64, 128, 256, 512)
VALID_CPUS = ("486", "pentium", "pentium2")
GUEST_SMB_IP = "10.0.2.4"
GUEST_SMB_PORTS = (445, 139)


def profile_of(machine: "Machine | None") -> str:
    """Return the validated Windows profile ('win311', 'win95', or 'win98')."""
    if machine is None:
        return "win98"
    gos = str(getattr(machine, "guest_os", None) or "").strip().lower()
    if gos in WIN_PROFILES:
        return gos
    meta = getattr(machine, "meta", None) or {}
    tpl = meta.get("template") if isinstance(meta.get("template"), dict) else {}
    t_gos = str(tpl.get("guestOS") or tpl.get("machineFamily") or "").strip().lower()
    if t_gos in WIN_PROFILES:
        return t_gos
    return "win98"


# Win95's image builder enumerates the network adapter before the Voodoo2.
# Preserve the original layout for PCs that installed drivers under hostd.
WIN95_NETWORK_FIRST = ("win-95-base-v1", "win-95-deluxe-v1", "win-95-base-v2", "win-95-base-v3",
                       "win-95-base-v4", "win-95-base-v5", "win-95-deluxe-v2")
RADEON_98 = ("win-98-base-v5", "win-98-deluxe-v10", "win-98-mega-deluxe-v6")
RADEON_IMAGES = ("win-95-base-v5", "win-95-deluxe-v6", *RADEON_98)


async def install_pc_bios(store, entry: dict, catalog_url: str, *, accepted: bool) -> None:
    """Use the separate verified firmware download for the selected factory images."""
    from . import roms

    # Original 7.7 catalogs predate the explicit driver capability. Future
    # editions can declare it without adding versioned IDs to this list.
    prepared = (entry.get("machineFamily") == "windowsPC" and entry.get("guestOS") in ("win95", "win98")
                and entry.get("win9xDisplay") == "radeon7000")
    if (not prepared and entry.get("id") not in RADEON_IMAGES) or catalog_url not in (
        "https://mcchord.net/retroboot-downloads/catalog-7.7.json",
        "https://mcchord.net/retroboot-lab/catalog-7.7.json",
    ):
        return
    if store.find(roms.RADEON_PC_KIND) is None:
        await store.download(roms.RADEON_PC_KIND, copyright_accepted=accepted)


def _factory_template_id(machine: "Machine") -> str | None:
    source = (getattr(machine, "meta", None) or {}).get("source")
    if isinstance(source, dict) and source.get("type") == "catalog" and source.get("catalog") in (None, "lab", "internet"):
        return source.get("template_id")
    return None


def native_311(machine: "Machine | None") -> bool:
    template = (getattr(machine, "meta", None) or {}).get("template")
    return (isinstance(template, dict) and template.get("win311Display") == "rb-vbe-1"
            and profile_of(machine) == "win311")


def radeon_prepared(machine: "Machine | None") -> bool:
    """The validated disk template identifies the installed Windows driver."""
    template = (getattr(machine, "meta", None) or {}).get("template")
    return (isinstance(template, dict) and template.get("win9xDisplay") == "radeon7000"
            and profile_of(machine) in ("win95", "win98"))


def radeon_selected(machine: "Machine | None") -> bool:
    """Auto and legacy on/off keep the original primary display adapter."""
    return radeon_prepared(machine) and machine.settings().get("winpc_3d") not in ("voodoo", "none")


def panel_modes(machine: "Machine | None", *, radeon: bool | None = None) -> tuple[tuple[int, int], ...]:
    """Extra desktop modes verified on this particular Windows disk."""
    meta = getattr(machine, "meta", None) or {}
    rows = meta.get("radeon_panel_modes")
    # VGA uses eight-pixel alignment, including on a 1366-wide panel.
    if radeon is None:
        radeon = radeon_selected(machine)
    if not isinstance(rows, list) or not rows or not radeon or not radeon_prepared(machine):
        return ()
    from .radeon_install import ARCHIVES, SPARE
    from .radeon_modes import panel_size

    source = meta.get("source")
    windows = profile_of(machine)[3:]
    prefix = f"win-{windows}-"
    if (not isinstance(source, dict) or source.get("type") not in ("catalog", "usb")
            or len(rows) > SPARE
            or not any(name.startswith(prefix) and source.get("archive_sha256") == digest
                       for name, digest in ARCHIVES.items())):
        return ()
    if any(not isinstance(row, list) or len(row) != 2 or not panel_size(*row) for row in rows):
        return ()
    sizes = tuple((w, h) for w, h in rows)
    return sizes if len(set(sizes)) == len(sizes) else ()


def boot_311(machine: "Machine", display: dict | None, settings: dict) -> tuple[int, int]:
    """Retry an unobserved desktop at VGA, without rewriting the user's choice."""
    size = win311_geometry(display, settings.get("display.win311_size", "auto"),
                           settings.get("display.pixel_scale", "auto"))
    if machine.state().get("win311_pending") == list(size):
        return 640, 480
    return size


def resize_note(machine: "Machine | None") -> str | None:
    """Guidance for PCs without the desktop helper. Custom 9x disks may supply it."""
    if not getattr(machine, "winpc", False):
        return None
    if profile_of(machine) == "win311":
        if native_311(machine):
            return "Restart Windows to change the desktop size. Choose 640 × 480 for recovery."
        return "Choose the display driver and resolution in Windows Setup."
    if _factory_template_id(machine) in ("win-95-base-v1", "win-95-deluxe-v1", "win-98-base-v1",
                                          "win-98-deluxe-v1", "win-98-deluxe-v2"):
        return "Choose the resolution in Windows Display Properties."
    return None


def package_features(package_root: Path | None) -> set[str]:
    """Read optional ``manifest.json`` features for the x86 package."""
    if package_root is None:
        return set()
    try:
        data = read_json(Path(package_root) / PACKAGE_MANIFEST, 16 * 1024 * 1024)
    except (OSError, ValueError):
        return set()
    feats = data.get("features") if isinstance(data, dict) else None
    return {str(f) for f in feats} if isinstance(feats, list) else set()


def package_present(paths: "Paths") -> bool:
    """True when ``qemu-system-i386`` exists in ``paths.qemu_x86_package``."""
    return (Path(paths.qemu_x86_package) / PACKAGE_BIN).is_file()


def package_capable(package_root: Path | None) -> bool:
    """True when ``package_root`` holds the x86 emulator binary and BIOS."""
    if package_root is None:
        return False
    root = Path(package_root)
    return (root / PACKAGE_BIN).is_file() and (root / BIOS_FILE).is_file()


def resolve_ram_mb(machine: "Machine | None", settings: dict | None = None, *,
                   max_ram_mb: int = 512) -> int:
    """Resolve effective guest RAM in MiB from per-machine or global ``machine.winpc_ram_mb``."""
    profile = profile_of(machine)
    spec = PROFILES[profile]
    per = machine.settings() if machine is not None else {}
    req = per.get("winpc_ram_mb")
    if req is None and "ram_mb" in per:
        req = per.get("ram_mb")
    if req is None and settings:
        req = settings.get("machine.winpc_ram_mb", "auto")
    if req in (None, "auto"):
        mb = int(spec["auto_ram_mb"])
    elif type(req) is int and req in VALID_RAM_INTS:
        mb = req
    else:
        mb = int(spec["auto_ram_mb"])
    return max(16, min(mb, int(max_ram_mb)))


def resolve_cpu(machine: "Machine | None") -> tuple[str, str]:
    """Return ``(qemu_cpu_arg, human_cpu_label)``."""
    profile = profile_of(machine)
    spec = PROFILES[profile]
    per = machine.settings() if machine is not None else {}
    cpu = per.get("cpu") if per.get("cpu") in VALID_CPUS else spec["cpu"]
    labels = {
        "486": "Intel 80486DX",
        "pentium": "Intel Pentium",
        "pentium2": "Intel Pentium II",
    }
    return cpu, labels.get(cpu, spec["cpu_label"])


def resolve_3d(machine: "Machine | None", settings: dict | None = None, *,
               gl_available: bool = True, is_zero2w: bool = False,
               pkg_features: set[str] | None = None) -> dict[str, Any]:
    """Resolve 3dfx Voodoo2 state for a Windows PC guest."""
    profile = profile_of(machine)
    spec = PROFILES[profile]
    per = machine.settings() if machine is not None else {}
    mode = per.get("winpc_3d") or (settings or {}).get("display.winpc_3d", "auto")
    # Only the legacy Voodoo switches can apply globally. An adapter
    # selection belongs to one disk and must never leak to another PC.
    from .schema import WINPC_3D_CHOICES
    if mode not in (WINPC_3D_CHOICES if per.get("winpc_3d") else ("auto", "on", "off")):
        mode = "auto"

    if not spec["supports_3d"]:
        return {
            "enabled": False,
            "requested": mode,
            "gl": False,
            "card": "std" if native_311(machine) else spec["vga"],
            "renderer": "Standard VGA" if native_311(machine) else "Cirrus GD5446",
            "reason": "3dfx Voodoo2 requires Windows 95 or Windows 98.",
        }
    if mode in ("off", "none", "ati"):
        if radeon_selected(machine):
            return {"enabled": False, "requested": mode, "gl": False, "card": "radeon",
                    "renderer": "ATI Radeon 7000", "reason": None}
        return {
            "enabled": False,
            "requested": mode,
            "gl": False,
            "card": spec["vga"],
            "renderer": "Standard VGA" if spec["vga"] == "std" else "Cirrus GD5446",
            "reason": "Disabled by setting.",
        }
    if mode == "auto" and is_zero2w:
        return {
            "enabled": False,
            "requested": mode,
            "gl": False,
            "card": spec["vga"],
            "renderer": "Standard VGA" if spec["vga"] == "std" else "Cirrus GD5446",
            "reason": "Disabled automatically on Raspberry Pi Zero 2 W.",
        }
    if pkg_features is not None and "voodoo2" in pkg_features:
        has_dev = True
    else:
        has_dev = pkg_features is None or not pkg_features or "no-voodoo2" not in pkg_features
    if not has_dev:
        return {
            "enabled": False,
            "requested": mode,
            "gl": False,
            "card": spec["vga"],
            "renderer": "Standard VGA" if spec["vga"] == "std" else "Cirrus GD5446",
            "reason": "Emulator package does not provide Voodoo2.",
        }
    use_gl = bool(gl_available) and not is_zero2w
    return {
        "enabled": True,
        "requested": mode,
        "gl": use_gl,
        "card": "voodoo2",
        "renderer": "3dfx Voodoo2 (Host OpenGL)" if use_gl else "3dfx Voodoo2 (Software)",
        "reason": None if use_gl else "Host OpenGL unavailable; using Voodoo2 software renderer.",
    }


def bios_info(machine: "Machine | None", settings: dict | None = None,
              paths: "Paths | None" = None, *, gl_available: bool = True,
              max_ram_mb: int = 512, is_zero2w: bool = False) -> dict[str, Any]:
    """Return presenter BIOS splash config dict for ``startup.py``."""
    profile = profile_of(machine)
    spec = PROFILES[profile]
    _, cpu_label = resolve_cpu(machine)
    ram_mb = resolve_ram_mb(machine, settings, max_ram_mb=max_ram_mb)
    disk_mb = 0
    if machine is not None:
        try:
            disk_mb = max(1, machine.disk.stat().st_size // (1024 * 1024))
        except OSError:
            disk_mb = 0
    pkg_feats = package_features(paths.qemu_x86_package) if paths is not None else None
    r3d = resolve_3d(machine, settings, gl_available=gl_available,
                     is_zero2w=is_zero2w, pkg_features=pkg_feats)
    return {
        "cpu": cpu_label,
        "ram_kb": ram_mb * 1024,
        "disk_mb": disk_mb,
        "os_label": spec["os_label"],
        "has_3d": bool(r3d["enabled"]),
    }


def _netdev_arg(smb_port: int | None, *, net_id: str = "net0", hostfwd: str = "") -> str:
    """User-mode SLIRP netdev, optionally forwarding SMB1 (ports 445/139) and user hostfwd rules."""
    base = f"user,id={net_id}{hostfwd}"
    if smb_port is None:
        return base
    port = int(smb_port)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid SMB port")
    fwds = ",".join(f"guestfwd=tcp:{GUEST_SMB_IP}:{gp}-tcp:127.0.0.1:{port}"
                    for gp in GUEST_SMB_PORTS)
    return f"{base},{fwds}"


def verify_package(root: Path) -> dict[str, str]:
    """Verify present x86 package files against ``manifest.json``."""
    from .machines import sha256_file
    root = Path(root)
    manifest_path = root / PACKAGE_MANIFEST
    try:
        manifest = read_json(manifest_path, 16 * 1024 * 1024)
    except (OSError, ValueError) as exc:
        raise MachineError(f"x86 emulator package manifest unreadable: {exc}") from exc
    out: dict[str, str] = {}
    files_map = manifest.get("files") if isinstance(manifest, dict) else {}
    for name in PACKAGE_FILES:
        p = root / name
        if name not in CRITICAL_PACKAGE_FILES and not p.is_file():
            continue
        if not p.is_file():
            raise MachineError(f"Emulator package is missing {name}")
        expected = (files_map.get(name) or {}).get("sha256") if isinstance(files_map, dict) else None
        actual = sha256_file(p)
        if expected and actual != expected:
            raise MachineError(f"Package hash mismatch: {name}")
        out[name] = actual
    return out


def in_argv(argv: list[str]) -> bool:
    """True if ``argv`` invokes ``qemu-system-i386``."""
    return bool(argv) and os.path.basename(str(argv[0])) == "qemu-system-i386"


def _radeon_device(machine: "Machine", paths: "Paths", features: set[str]) -> str | None:
    """Only templates prepared with the Windows ATI driver request this adapter."""
    if not radeon_selected(machine):
        if machine.settings().get("winpc_3d") == "ati" and profile_of(machine) in ("win95", "win98"):
            raise MachineUnavailable("This Windows disk needs the ATI Radeon 7000 driver.")
        return None
    if not {RADEON_FEATURE, RB_DISPLAY_FEATURE} <= features:
        raise MachineUnavailable("This PC needs an x86 emulator package with Radeon 7000 and desktop resize support.")

    from . import quadra, roms

    # rbguest cannot traverse the private ROM store. Stage just the PC BIOS.
    source = roms.RomManager(paths.roms_dir).find(roms.RADEON_PC_KIND)
    if source is None:
        raise MachineUnavailable("Add the Windows Radeon 7000 PC video BIOS in Web Management under Storage.")
    data = quadra.read_regular(source, roms.ATI_MAX_USER_BYTES)
    roms.validate_pc_radeon_rom_bytes(data)
    dest = machine.dir / source.name
    quadra.write_new(machine.dir, dest, data, 0o644)
    bios = safe_path(dest, "Radeon PC video BIOS")
    # The 9165 driver needs room for depth and textures after the compact
    # back buffer. The 9031 driver flips full-size pages and programs
    # MC_FB_LOCATION from half the BAR size. Both pages must fit.
    from .radeon_modes import large_gl_mode
    large = machine.meta.get("radeon_large_gl") is True and large_gl_mode(panel_modes(machine))
    aperture = f"x-linear-aper-size={256 * 1024 * 1024}," if large and profile_of(machine) == "win95" else ""
    # Advertise the landscape limit and portrait timings over analogue DDC.
    # These bounds belong to the emulated CRT, independent of the host panel.
    return (f"ati-vga,id=rv,model=rv100,vgamem_mb={128 if large else 64},{aperture}xres=2560,yres=1600,"
            f"xmax=2560,ymax=2560,addr=0x2,romfile={bios}")


def build_argv(machine: "Machine", settings: dict, paths: "Paths", display: dict | None,
               options: "LaunchOptions") -> list[str]:
    """Build structured ``qemu-system-i386`` arguments for a Windows PC machine."""
    root = Path(paths.qemu_x86_package)
    if not (root / PACKAGE_BIN).is_file():
        raise MachineUnavailable(NO_PACKAGE)
    package = safe_path(root, "x86 emulator package", "dir")
    share = Path(package) / "share/qemu"
    qemu = safe_path(Path(package) / PACKAGE_BIN, "qemu-system-i386")
    bios = safe_path(Path(package) / BIOS_FILE, "SeaBIOS")
    disk = safe_path(machine.disk, "disk")
    serial = safe_path(paths.serial_log, "serial log", "output")

    profile = profile_of(machine)
    spec = PROFILES[profile]
    feats = package_features(root)
    vga = "std" if native_311(machine) else spec["vga"]
    cpu, _ = resolve_cpu(machine)
    # The 98 SE virtual machine manager can poll for
    # interrupts instead of reaching its normal ACPI idle handler.
    if profile == "win98" and "x86-irq-poll-1" in feats:
        cpu += ",x-rb-irq-poll=on"
    ram_mb = resolve_ram_mb(machine, settings, max_ram_mb=getattr(options, "winpc_ram_max_mb", 512))
    r3d = resolve_3d(
        machine,
        settings,
        gl_available=getattr(options, "winpc_gl", True),
        is_zero2w=getattr(options, "winpc_is_zero2w", False),
        pkg_features=feats or None,
    )

    tb = getattr(options, "tb_size_mb", 512)
    if type(tb) is not int or tb not in (32, 64, 128, 256, 512):
        raise MachineError("Unsupported translation buffer size")
    if tb == 32 and "tcg-tb-evict" not in feats:
        tb = 64

    radeon = _radeon_device(machine, paths, feats)
    acpi_opt = "on" if spec["supports_acpi"] else "off"
    mach_opt = f"pc,acpi={acpi_opt}"
    if spec["supports_usb"]:
        mach_opt += ",vmport=off"
    args = [
        qemu,
        "-accel", f"tcg,tb-size={tb}",
        "-M", mach_opt,
        "-cpu", cpu,
        "-m", str(ram_mb),
        "-L", str(share),
        "-bios", bios,
        # DOS games poll multiple retrace phases on port 0x3da.
        "-vga", "none,retrace=precise" if radeon else vga,
    ]
    if profile == "win98":
        # Windows 98 SE hangs in 720x400 text mode on S3 resume, including
        # after idle standby. Keep ACPI shutdown and battery reporting.
        args += ["-global", "PIIX4_PM.disable_s3=1"]
    if radeon:
        args += ["-device", radeon]
    elif vga == "std":
        args += ["-global", "VGA.vgamem_mb=32"]

    if vga == "std" and RB_DISPLAY_FEATURE in feats:
        if native_311(machine):
            gw, gh = boot_311(machine, display, settings)
        else:
            gw, gh = guest_geometry(display, settings.get("display.guest_size", "auto"),
                                    settings.get("display.pixel_scale", "auto"), WINPC, panel_modes=panel_modes(machine))
        if not radeon:
            gw -= gw % 8
        args += ["-device", f"rb-display,id=rbdisp,width={gw},height={gh}"]

    slots = spec["pci_slots"]
    if profile == "win95" and _factory_template_id(machine) in WIN95_NETWORK_FIRST:
        slots = {**slots, "nic": "0x3", "voodoo2": "0x4"}
    if r3d["enabled"]:
        gl_flag = "on" if r3d["gl"] else "off"
        args += ["-device", f"voodoo2,gl={gl_flag},addr={slots['voodoo2']}"]

    # Storage: Primary master IDE HDD + up to 4 extra disks + Secondary IDE CD-ROM
    args += ["-drive", f"file={disk},format=raw,if=ide,index=0,media=disk"]
    extra_disks = resolved_extra_disks(machine)
    if len(extra_disks) > 1:
        args += ["-device", f"ich9-ahci,id=ahci0,addr={slots['ahci']}"]
    for i, ep in enumerate(extra_disks):
        p_str = safe_path(ep, f"extra disk {ep.name}")
        fmt = disk_format(ep)
        if i == 0:
            args += ["-drive", f"file={p_str},format={fmt},if=ide,index=1,media=disk"]
        else:
            args += ["-drive", f"file={p_str},format={fmt},if=none,id=extra{i}",
                     "-device", f"ide-hd,bus=ahci0.{i - 1},drive=extra{i}"]

    def cd_medium(path: Path, drive: bool, label: str) -> str:
        if drive:
            return f",file.driver=host_cdrom,file.filename={safe_path(path, label, 'device')},format=raw"
        return ",file=" + safe_path(path, label) + ",format=raw"

    boot_cd = options.boot_cd is not None
    cd = "if=ide,index=2,media=cdrom,id=cd0,readonly=on"
    if boot_cd:
        cd += cd_medium(options.boot_cd, options.boot_cd_drive, "cd")
    elif options.cd_image is not None:
        cd += cd_medium(options.cd_image, False, "cd image")
    args += ["-drive", cd]

    if options.cd_drive is not None and not (boot_cd and options.boot_cd_drive):
        args += ["-drive", "if=ide,index=3,media=cdrom,id=cd1,readonly=on" + cd_medium(options.cd_drive, True, "cd drive")]

    if boot_cd:
        args += ["-boot", "once=d,order=dc"]
    else:
        args += ["-boot", "order=cd"]

    for idx, flp_name in enumerate(("floppy.img", "floppy2.img")):
        flp = machine.dir / flp_name
        if flp.is_file():
            args += ["-drive", f"file={safe_path(flp, flp_name)},format=raw,if=floppy,index={idx}"]

    # Keep the same sound card when the host is silent. DOS startup scripts
    # configure the SB16 and games expect its IRQ/DMA to keep ticking. Removing
    # the ES1370 also makes Win98 re-enumerate hardware between boots.
    audio_on = bool(settings.get("audio.enabled", True)) and options.audio_capable
    audio = qemu_audiodev(options.audio_device) if audio_on else "none,id=snd0"
    args += ["-audiodev", audio]
    audio_dev = f"{spec['audio']},audiodev=snd0"
    if "audio" in slots:
        audio_dev += f",addr={slots['audio']}"
    args += ["-device", audio_dev]
    if spec["audio"] == "sb16":
        # QEMU's SB16 handles PCM only. The Creative FM driver and DOS games
        # also need an OPL synthesizer, including when host playback is muted.
        args += ["-device", "adlib,audiodev=snd0"]

    # Older packages still use only their native virtual mouse. With a
    # receiver, the guest must explicitly poll before it owns the wheel.
    if "rb-wheel-1" in feats:
        args += ["-device", "rb-wheel"]

    # Pointer / USB (-M pc auto-attaches vmmouse when vmport=on; explicit -device vmmouse fails)
    if spec["supports_usb"]:
        args += ["-usb", "-device", "usb-tablet"]
    elif machine.optional_usb and machine.settings().get("usb_controller") is True:
        # Preserve the Win95 PS/2 pointer and factory PCI slot order.
        args += ["-device", "piix3-usb-uhci,id=direct-usb"]

    # Battery passthrough (ACPI SSDT on Win98; APM 1.2 + rb-battery on all WinPC profiles)
    aml_path = Path(package) / ACPI_BATTERY_AML
    if options.power_socket is not None:
        if spec["supports_acpi"] and aml_path.is_file():
            args += ["-acpitable", f"file={safe_path(aml_path, 'acpi-rb-battery.aml')}"]
        args += [
            "-chardev", f"socket,id=power0,path={safe_path(options.power_socket, 'power socket', 'output')}",
            "-device", "rb-battery,chardev=power0",
        ]

    elif not spec["supports_acpi"]:
        # SeaBIOS routes APM power-off to rb-battery (including after WIN.COM
        # returns to DOS). Keep that port even with no host battery or bridge.
        args += ["-chardev", "null,id=apm0", "-device", "rb-battery,chardev=apm0"]

    # Network + SMB1 share forwarding
    per = machine.settings()
    adapter = per.get("guest_adapter") or settings.get("network.guest_adapter", "ethernet")
    net_on = settings.get("network.guest", "nat") == "nat"
    share_on = bool(settings.get("share.enabled", True)) and not boot_cd
    smb_port = getattr(options, "win_share_port", None) if share_on else None
    airport_sock = getattr(options, "airport_socket", None)
    use_airport = net_on and adapter == "airport" and spec["supports_airport"] and airport_sock is not None

    hostfwd = slirp_hostfwd_suffix(settings) if net_on else ""
    if use_airport:
        args += [
            "-netdev", _netdev_arg(smb_port, net_id="wifi0", hostfwd=hostfwd),
            "-chardev", f"socket,id=airport0,path={safe_path(airport_sock, 'airport socket', 'output')}",
            "-device", f"rb-wifi-pci,netdev=wifi0,chardev=airport0,addr={slots['nic']}",
        ]
    elif net_on or smb_port is not None:
        args += ["-netdev", _netdev_arg(smb_port, net_id="net0", hostfwd=hostfwd),
                 "-device", f"{spec['nic']},netdev=net0,addr={slots['nic']}"]
    else:
        args += ["-nic", "none"]

    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id
    args += ["-name", name]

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

    args += ["-action", "reboot=shutdown", "-rtc", "base=localtime", "-serial", f"file:{serial}"]
    return args


def launch_spec(machine: "Machine", argv: list[str], paths: "Paths", session: str, settings: dict,
                run_as: str | None, display_backend: str, lab_qmp: Path | None = None) -> dict:
    """Build the ``argv.json`` launch document consumed by ``guest-launcher``."""
    from .util import wall

    pkg_root = Path(paths.qemu_x86_package)
    verify_list = [f for f in PACKAGE_FILES if (f in CRITICAL_PACKAGE_FILES) or (pkg_root / f).is_file()]
    writable = [str(machine.dir), str(machine.disk)]
    for ep in resolved_extra_disks(machine):
        writable.append(str(ep))
    for flp_name in ("floppy.img", "floppy2.img"):
        flp = machine.dir / flp_name
        if flp.is_file():
            writable.append(str(flp))
    return {
        "schema": 1,
        "session": session,
        "machine": machine.id,
        "family": WINPC,
        "guest_os": profile_of(machine),
        "winpc_template": _factory_template_id(machine),
        "winpc_accel": machine.settings().get("winpc_accel", "auto"),
        "created": wall(),
        "argv": argv,
        "package": {"root": str(pkg_root), "verify": verify_list},
        "qmp_events": str(paths.qmp_events),
        "qmp_control": str(paths.qmp_control),
        "sockets": ([str(paths.qmp_events), str(paths.qmp_control)]
                    + ([str(paths.vnc_sock)] if display_backend == "vnc" else [])
                    + ([str(lab_qmp)] if lab_qmp else [])),
        "serial_log": str(paths.serial_log),
        "status": str(paths.status_json),
        "lifecycle_log": str(paths.lifecycle_log),
        "stderr_log": str(paths.logs / "qemu-stderr.log"),
        "run_as": run_as,
        "writable": writable,
        "cwd": str(machine.dir),
        "boot_speed": "realtime",
        "timezone": settings.get("system.timezone", "UTC"),
    }
