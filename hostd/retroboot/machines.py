"""Machine registry and QEMU argument construction.

Machines live under ``/var/lib/retroboot/machines/<id>/`` with ``machine.json``
and a sparse raw ``disk.img``; ``state.json`` records the last exit so
checkpoints and disk replacement only run after a verified clean shutdown.

``build_argv`` ports the validation rules of ``emulator/scripts/machine.py``
(B's qualified Power Mac contract) onto appliance settings: structured argv
arrays only, absolute validated paths without commas/newlines, manifest-
verified package assets, no arbitrary extra arguments.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .audio import qemu_audiodev, screamer_args
from .config import Paths
from .display import GUEST_MAX, GUEST_MIN, guest_geometry, guest_limits, suggested_scale  # noqa: F401 (re-exported)
from .schema import MACHINE_ID_RE, WINPC_3D_CHOICES
from .util import atomic_write_json, read_json, wall

CRITICAL_PACKAGE_FILES = ("bin/qemu-system-ppc", "share/qemu/openbios-ppc",
                          "share/qemu/qemu_vga.ndrv", "share/qemu/ndrvloader")

log = logging.getLogger("retroboot.machines")

# Removing a machine (MachineRegistry.trash/purge): the machine directory, then its
# checkpoints, are first renamed to ``.trash-<id>-<stamp>`` beside them, then deleted.
# Dot names are never listed, so the rename of the machine directory is the commit
# point; recover_removals() finishes whatever a power cut interrupted at the next start.
TRASH_PREFIX = ".trash-"
STAGING_PREFIX = ".staging-"      # catalog.install_machine's extraction directory
UPLOAD_PREFIX = "upload-"         # web upload of a machine archive (downloads/)

class MachineError(ValueError):
    pass


class MachineUnavailable(MachineError):
    """A Mac that can't start on this computer as it is (its emulator package or its ROM is
    missing): the message is a plain sentence for the panel and the web."""


class ExtraDiskError(Exception):
    """Structured HTTP-mapped error for per-machine extra hard disk validation and ops."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# --- Machine families (D044) ------------------------------------------------
# machine.json "family": the emulated Mac.  A machine without it is a Power Mac G4
# (QEMU mac99, qemu-system-ppc) exactly as before; "quadra800" is a Quadra 800
# (QEMU q800, qemu-system-m68k, quadra.py) with its own ROM and PRAM files.
POWERMAC = "powermac"
QUADRA800 = "quadra800"
COMPACT_68K = "compact68k"
OLDWORLD_PPC = "oldworld-ppc"
POWERMAC_G5 = "powermac-g5"
PIPPIN = "pippin"
WINPC = "winpc"
FAMILIES = (POWERMAC, QUADRA800, COMPACT_68K, OLDWORLD_PPC, POWERMAC_G5, PIPPIN, WINPC)
CLASSIC = "classic"
OSX_PROFILES = ("macosx-10.2", "macosx-10.3", "macosx-10.4")
ALL_OSX_PROFILES = (*OSX_PROFILES, "macosx-10.5")
WIN_PROFILES = ("win311", "win95", "win98")
GUEST_OS_CHOICES = {CLASSIC: "Mac OS 8.5–9.2.2", "macosx-10.2": "Mac OS X 10.2 Jaguar",
                    "macosx-10.3": "Mac OS X 10.3 Panther", "macosx-10.4": "Mac OS X 10.4 Tiger"}
G5_OS_CHOICES = {"macosx-10.4": "Mac OS X 10.4 Tiger", "macosx-10.5": "Mac OS X 10.5 Leopard"}
WIN_OS_CHOICES = {
    "win98": "Windows 98 SE",
    "win95": "Windows 95",
    "win311": "Windows for Workgroups 3.11",
}
# Catalog and template (ClassicMac config.json) machineFamily values -> family.
OSX_TEMPLATE_FAMILY = "powerMacOSX"
G5_TEMPLATE_FAMILY = "powerMacG5"
PIPPIN_TEMPLATE_FAMILY = "pippin"
COMPACT_TEMPLATE_FAMILY = "compact68k"
OLDWORLD_TEMPLATE_FAMILY = "oldworldPpc"
WIN_TEMPLATE_FAMILY = "windowsPC"
OSX_CATALOG_FAMILY = "powermac-osx"   # capability-filtered catalog kind; machine family stays powermac
TEMPLATE_FAMILIES = {
    "powerMacG4": POWERMAC,
    OSX_TEMPLATE_FAMILY: POWERMAC,
    "quadra800": QUADRA800,
    COMPACT_TEMPLATE_FAMILY: COMPACT_68K,
    "mac128k": COMPACT_68K,
    "mac512k": COMPACT_68K,
    "macplus": COMPACT_68K,
    "macse": COMPACT_68K,
    "macclassic": COMPACT_68K,
    OLDWORLD_TEMPLATE_FAMILY: OLDWORLD_PPC,
    "pmac7500": OLDWORLD_PPC,
    G5_TEMPLATE_FAMILY: POWERMAC_G5,
    PIPPIN_TEMPLATE_FAMILY: PIPPIN,
    WIN_TEMPLATE_FAMILY: WINPC,
    WINPC: WINPC,
    "win311": WINPC,
    "win95": WINPC,
    "win98": WINPC,
}
FAMILY_LABELS = {
    POWERMAC: "PowerPC",
    QUADRA800: "68k",
    COMPACT_68K: "Compact 68k",
    OLDWORLD_PPC: "Old World PowerPC",
    POWERMAC_G5: "PowerPC G5",
    PIPPIN: "Pippin",
    WINPC: "Windows PC",
}
# What each family runs, for New Blank Disk (panel and web).
FAMILY_CHOICES = {
    POWERMAC: "PowerPC: Mac OS 8.5–9.2.2",
    QUADRA800: "68k Quadra: System 7.1–Mac OS 8.1",
    COMPACT_68K: "Compact 68k: System 1.0–7.5.5",
    OLDWORLD_PPC: "Power Mac 7500: System 7.5.2–Mac OS 8.1",
    POWERMAC_G5: "Power Mac G5: Mac OS X 10.3–10.4",
    PIPPIN: "Apple / Bandai Pippin",
    WINPC: "Windows PC: Windows 3.11, 95, 98 SE",
}
ROM_FILE = "Quadra800.rom"           # a Quadra Mac's ROM and PRAM, in its machine directory
PRAM_FILE = "pram.img"
_FILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_EXTRA_DISKS = 4
EXTRA_DISK_EXTENSIONS = (".img", ".dsk", ".raw", ".qcow2")
EXTRA_DISK_FAMILIES = (POWERMAC, QUADRA800, POWERMAC_G5, WINPC)
EXTRA_DISK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,63}$")


def supports_extra_disks(machine_or_family: Any) -> bool:
    fam = getattr(machine_or_family, "family", machine_or_family)
    return fam in EXTRA_DISK_FAMILIES


def disk_format(path_or_name: str | Path) -> str:
    return "qcow2" if str(path_or_name).strip().lower().endswith(".qcow2") else "raw"


def validate_extra_disks(meta: Any, machine_dir: Path | None = None) -> list[str]:
    """Validate ``machine.json['extra_disks']`` (managed filenames inside ``machine.dir``)."""
    raw = meta.get("extra_disks") if isinstance(meta, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MachineError("Additional hard drives list is invalid.")
    if len(raw) > MAX_EXTRA_DISKS:
        raise MachineError(f"At most {MAX_EXTRA_DISKS} additional hard drives are supported.")
    boot_disk = (meta.get("disk") or "disk.img") if isinstance(meta, dict) else "disk.img"
    reserved = {
        boot_disk, "machine.json", "state.json", "nvram.img", "pram.img",
        "floppy.img", "floppy2.img", ROM_FILE, "MacROM.rom", "pmac-7500.rom",
        "pippin.rom", "kinka13.rom", "bootrom.bin", "ati-radeon-9800.rom", "ati-radeon-7000.rom",
        "ati-radeon-7000-pc.rom",
    }
    boot_resolved = None
    if machine_dir is not None:
        try:
            boot_resolved = (machine_dir / boot_disk).resolve()
        except OSError:
            boot_resolved = None
    out: list[str] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, str) or not entry or "/" in entry or "\\" in entry \
                or ".." in entry or entry.startswith(".") or any(c in entry for c in (",", "\n", "\r", "\0")) \
                or not EXTRA_DISK_NAME_RE.fullmatch(entry):
            raise MachineError("Invalid additional hard drive filename.")
        if Path(entry).suffix.lower() not in EXTRA_DISK_EXTENSIONS:
            raise MachineError(f"Additional hard drive must end with {', '.join(EXTRA_DISK_EXTENSIONS)}.")
        if entry in reserved:
            raise MachineError("The boot hard drive or system file cannot be attached as an additional drive.")
        if machine_dir is not None and boot_resolved is not None:
            try:
                if (machine_dir / entry).resolve() == boot_resolved:
                    raise MachineError("The boot hard drive cannot be attached again as an additional drive.")
            except OSError:
                pass
        key = entry.lower()
        if key in seen:
            raise MachineError("Duplicate additional hard drive.")
        seen.add(key)
        out.append(entry)
    return out


def resolved_extra_disks(machine: "Machine") -> list[Path]:
    """Return validated, regular-file paths inside ``machine.dir`` for QEMU attachment."""
    if not supports_extra_disks(machine):
        return []
    names = validate_extra_disks(machine.meta, machine.dir)
    dir_resolved = machine.dir.resolve()
    boot_resolved = machine.disk.resolve()
    out: list[Path] = []
    for name in names:
        p = machine.dir / name
        try:
            st = p.lstat()
        except OSError as exc:
            raise MachineError(f"Missing additional hard drive: {name}") from exc
        if os.path.islink(p) or not os.path.isfile(p) or st.st_size < 512:
            raise MachineError(f"Additional hard drive is not a valid image file: {name}")
        resolved = p.resolve()
        if resolved.parent != dir_resolved or resolved == boot_resolved:
            raise MachineError(f"Invalid additional hard drive location: {name}")
        out.append(resolved)
    return out


def family_of_template(template) -> str | None:
    """The family a template's (config.json) machineFamily names; POWERMAC when it names
    none; None for a family RetroBoot does not know (or a value that is no name at all)."""
    if not isinstance(template, dict) or "machineFamily" not in template:
        return POWERMAC
    fam = template.get("machineFamily")
    return TEMPLATE_FAMILIES.get(fam) if isinstance(fam, str) else None


# machine.json schema_version: 1 for Power Macs, as always; 2 for 68k Macs, so a RetroBoot
# from before 68k Macs (Go Back to the Previous Version), which reads only 1, leaves them out
# instead of starting them as Power Macs. Schema 3 is OS X, schema 4 is G5 / Pippin (also
# hidden from 3.5.1 and earlier); this hostd reads all four.
SCHEMA_VERSIONS = (1, 2, 3, 4, 5)
QUADRA_SCHEMA = 2
OSX_SCHEMA = 3
G5_SCHEMA = 4
PIPPIN_SCHEMA = 4
COMPACT_SCHEMA = 4
OLDWORLD_SCHEMA = 4
WIN_SCHEMA = 5


def guest_os_of_template(template) -> str:
    """An explicit OS profile: never infer OS X from a display name or download URL.

    Older exports omit guestOS and retain the original classic launch route. A new
    value must fail closed instead of silently installing classic startup extensions.
    """
    tag = template.get("machineFamily", "powerMacG4") if isinstance(template, dict) else "powerMacG4"
    fam = family_of_template(template)
    if fam == WINPC:
        default_win = tag if tag in WIN_PROFILES else "win98"
        value = template.get("guestOS", default_win) if isinstance(template, dict) else default_win
        if not isinstance(value, str) or value not in WIN_PROFILES:
            raise MachineError("This Windows PC's operating system is not supported by this RetroBoot.")
        return value
    value = template.get("guestOS", CLASSIC) if isinstance(template, dict) else CLASSIC
    valid = (*GUEST_OS_CHOICES, "macosx-10.5") if fam == POWERMAC_G5 else tuple(GUEST_OS_CHOICES)
    if not isinstance(value, str) or value not in valid:
        raise MachineError("This machine's operating system is not supported by this RetroBoot.")
    if (value in ALL_OSX_PROFILES) != (tag in (OSX_TEMPLATE_FAMILY, G5_TEMPLATE_FAMILY)):
        raise MachineError("Mac OS X needs its own machine type and operating-system version.")
    if value != CLASSIC and fam not in (POWERMAC, POWERMAC_G5):
        raise MachineError("Mac OS X needs a PowerPC Mac.")
    if fam == POWERMAC_G5 and value not in ALL_OSX_PROFILES:
        raise MachineError("Power Mac G5 requires Mac OS X.")
    return value


def family_fields(template) -> dict:
    """machine.json fields for a new Mac made from ``template`` (catalog import, the
    installer, image builds): nothing for a Power Mac (machine.json stays as before)."""
    fam = family_of_template(template)
    if fam == WINPC:
        return {"schema_version": WIN_SCHEMA, "family": WINPC, "guest_os": guest_os_of_template(template)}
    if fam == QUADRA800:
        guest_os_of_template(template)
        return {"schema_version": QUADRA_SCHEMA, "family": QUADRA800, "rom": ROM_FILE, "pram": PRAM_FILE}
    if fam == COMPACT_68K:
        guest_os_of_template(template)
        return {"schema_version": COMPACT_SCHEMA, "family": COMPACT_68K, "guest_os": CLASSIC, "pram": PRAM_FILE}
    if fam == OLDWORLD_PPC:
        guest_os_of_template(template)
        return {"schema_version": OLDWORLD_SCHEMA, "family": OLDWORLD_PPC, "guest_os": CLASSIC,
                "nvram": "nvram.img", "pram": PRAM_FILE}
    if fam == PIPPIN:
        guest_os_of_template(template)
        return {"schema_version": PIPPIN_SCHEMA, "family": PIPPIN, "guest_os": CLASSIC}
    profile = guest_os_of_template(template)
    if fam == POWERMAC_G5:
        return {"schema_version": G5_SCHEMA, "family": POWERMAC_G5, "guest_os": profile, "nvram": "nvram.img"}
    if profile in OSX_PROFILES:
        # Versions before OS X support read only schemas 1/2. Go Back must hide an
        # OS X Mac rather than start it with classic drivers and disk preparation.
        return {"schema_version": OSX_SCHEMA, "family": POWERMAC, "guest_os": profile, "nvram": "nvram.img"}
    return {}


def direct_framebuffer(template: Any) -> bool:
    """A machine may opt in to scanning direct framebuffer writes each frame.

    Some classic games update screen memory without marking its pages dirty.
    The compatibility option belongs to the imported machine, not the host's
    display settings, and is off for every existing machine.
    """
    if not isinstance(template, dict) or "directFramebuffer" not in template:
        return False
    value = template["directFramebuffer"]
    if type(value) is not bool:
        raise MachineError("The Mac's display compatibility option must be true or false.")
    return value


def safe_path(value: str | Path, label: str, kind: str = "file") -> str:
    s = str(value)
    p = Path(s)
    if not p.is_absolute() or any(c in s for c in (",", "\n", "\r", "\0")):
        raise MachineError(f"{label} requires an absolute path without commas or newlines")
    if kind == "file" and not p.is_file():
        raise MachineError(f"Missing file: {label}")
    if kind == "dir" and not p.is_dir():
        raise MachineError(f"Missing directory: {label}")
    if kind == "device" and not p.exists():
        raise MachineError(f"Missing drive: {label}")
    return str(p.resolve()) if kind in ("file", "dir") else s


# --- Package --------------------------------------------------------------

def sha256_file(path: Path, chunk: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def verify_package(root: Path, files: tuple[str, ...] = CRITICAL_PACKAGE_FILES) -> dict:
    """Verify critical assets against manifest.json; returns {name: sha256}."""
    root = Path(root)
    manifest_path = root / "manifest.json"
    try:
        manifest = read_json(manifest_path, 16 * 1024 * 1024)
    except (OSError, ValueError) as exc:
        raise MachineError(f"Emulator package manifest unreadable: {exc}") from exc
    out = {}
    for name in files:
        p = root / name
        if not p.is_file():
            raise MachineError(f"Emulator package is missing {name}")
        expected = manifest.get("files", {}).get(name, {}).get("sha256")
        actual = sha256_file(p)
        if not expected or actual != expected:
            raise MachineError(f"Package hash mismatch: {name}")
        out[name] = actual
    return out


NDRV_FILE = "qemu_vga.ndrv"


def verify_ndrv_overlay(directory: Path | None) -> dict | None:
    """The RetroBoot video driver variant (emulator/ndrv), installed beside the
    emulator package instead of over it, so the package manifest stays exactly
    as built.  ``<dir>/qemu_vga.ndrv`` must match ``<dir>/manifest.json``
    ``sha256``; QEMU finds it first because hostd passes ``-L <dir>`` before the
    package's ``-L``.  Returns None when no variant is installed."""
    if directory is None:
        return None
    d = Path(directory)
    f = d / NDRV_FILE
    if not f.exists():
        return None
    try:
        manifest = read_json(d / "manifest.json", 65536)
    except (OSError, ValueError) as exc:
        raise MachineError(f"Video driver manifest unreadable: {exc}") from exc
    expected = manifest.get("sha256")
    actual = sha256_file(f)
    if not expected or actual != expected:
        raise MachineError(f"Video driver hash mismatch: {NDRV_FILE}")
    return {"dir": str(d), "file": NDRV_FILE, "sha256": actual,
            "replaces_sha256": manifest.get("pinned_unmodified_sha256"),
            "source": manifest.get("source"), "define": manifest.get("define")}


LOADER_FILE = "ndrvloader"


def verify_loader_overlay(directory: Path | None) -> dict | None:
    """The RetroBoot classicvirtio loader variant (emulator/classicvirtio: the
    shared folder's guest driver with directory caching and Finder refresh),
    installed beside the package like the video driver variant.
    ``<dir>/ndrvloader`` must match ``<dir>/manifest.json`` ``sha256``; hostd
    then loads it instead of the package's ``share/qemu/ndrvloader`` (the
    package and its manifest stay as built).  Returns None when none is
    installed."""
    if directory is None:
        return None
    d = Path(directory)
    f = d / LOADER_FILE
    if not f.exists():
        return None
    try:
        manifest = read_json(d / "manifest.json", 65536)
    except (OSError, ValueError) as exc:
        raise MachineError(f"Shared folder driver manifest unreadable: {exc}") from exc
    expected = manifest.get("sha256")
    actual = sha256_file(f)
    if not expected or actual != expected:
        raise MachineError(f"Shared folder driver hash mismatch: {LOADER_FILE}")
    return {"dir": str(d), "file": LOADER_FILE, "sha256": actual,
            "replaces_sha256": manifest.get("pinned_unmodified_sha256"),
            "source": manifest.get("source"), "features": manifest.get("features")}


class PackageCache:
    """Verifies once per (size, mtime) tuple so repeated starts stay fast.  Thread-safe:
    hostd starts the first verification early in a worker thread (hostboot report), and
    the launch's own call waits for it instead of hashing the files a second time."""

    def __init__(self, root: Path, ndrv_dir: Path | None = None, loader_dir: Path | None = None,
                 files: tuple[str, ...] = CRITICAL_PACKAGE_FILES):
        self.root = Path(root)
        self.ndrv_dir = Path(ndrv_dir) if ndrv_dir else None
        self.loader_dir = Path(loader_dir) if loader_dir else None
        self.files = tuple(files)            # the 68k package (quadra.py) has its own
        self._key: tuple | None = None
        self.hashes: dict | None = None
        self.ndrv: dict | None = None
        self.loader: dict | None = None
        self._lock = threading.Lock()

    def _stat_key(self) -> tuple:
        paths = [self.root / n for n in self.files]
        if self.ndrv_dir:
            paths += [self.ndrv_dir / NDRV_FILE, self.ndrv_dir / "manifest.json"]
        if self.loader_dir:
            paths += [self.loader_dir / LOADER_FILE, self.loader_dir / "manifest.json"]
        return tuple((str(p), *(lambda s: (s.st_size, s.st_mtime_ns))(p.stat())) for p in paths if p.exists())

    def verify(self) -> dict:
        with self._lock:
            key = self._stat_key()
            if self.hashes is None or key != self._key:
                self.hashes = verify_package(self.root, self.files)
                self.ndrv = verify_ndrv_overlay(self.ndrv_dir)
                self.loader = verify_loader_overlay(self.loader_dir)
                self._key = key
            return self.hashes

    def summary(self) -> dict:
        try:
            m = read_json(self.root / "manifest.json", 16 * 1024 * 1024)
        except (OSError, ValueError):
            return {"present": False}
        src = m.get("sources", {})
        ndrv = loader = None
        if self.ndrv_dir and (self.ndrv_dir / NDRV_FILE).exists():
            try:
                ndrv = verify_ndrv_overlay(self.ndrv_dir)
            except MachineError as exc:
                ndrv = {"error": str(exc)}
        if self.loader_dir and (self.loader_dir / LOADER_FILE).exists():
            try:
                loader = verify_loader_overlay(self.loader_dir)
            except MachineError as exc:
                loader = {"error": str(exc)}
        return {"present": True, "ndrv": ndrv, "classicvirtio": loader,
                "qemu": src.get("qemu", {}).get("tag"),
                "qemu_commit": src.get("qemu", {}).get("commit"),
                "classicmac_commit": src.get("classicmac", {}).get("commit"),
                "files": {k: v.get("sha256") for k, v in m.get("files", {}).items()}}


# --- Display policy (ARCHITECTURE 4.5): retroboot/display.py ---------------
# suggested_scale and guest_geometry (the presenter's guest target for the
# display, display.guest_size and display.pixel_scale) are re-exported here.


# --- Registry ---------------------------------------------------------------

@dataclass
class Machine:
    id: str
    dir: Path
    meta: dict

    @property
    def disk(self) -> Path:
        return self.dir / self.meta.get("disk", "disk.img")

    @property
    def name(self) -> str:
        return self.meta.get("name") or self.id

    @property
    def family(self) -> str:
        """POWERMAC (default), QUADRA800, POWERMAC_G5, or PIPPIN."""
        return self.meta.get("family") or POWERMAC

    @property
    def quadra(self) -> bool:
        return self.family == QUADRA800

    @property
    def compact68k(self) -> bool:
        return self.family == COMPACT_68K

    @property
    def oldworld(self) -> bool:
        return self.family == OLDWORLD_PPC

    @property
    def g5(self) -> bool:
        return self.family == POWERMAC_G5

    @property
    def pippin(self) -> bool:
        return self.family == PIPPIN

    @property
    def winpc(self) -> bool:
        return self.family == WINPC

    @property
    def guest_os(self) -> str:
        return self.meta.get("guest_os") or guest_os_of_template(self.meta.get("template"))

    @property
    def osx(self) -> bool:
        return self.guest_os in ALL_OSX_PROFILES

    @property
    def nvram(self) -> Path:
        return self.dir / "nvram.img"

    @property
    def rom(self) -> Path:
        """A 68k or Old World Mac's ROM file (Apple code, never in Git or the image)."""
        default = "MacROM.rom" if self.compact68k else ("pmac-7500.rom" if self.oldworld else ROM_FILE)
        return self.dir / self.meta.get("rom", default)

    @property
    def pram(self) -> Path:
        """A Quadra, Compact 68k, or Old World Mac's own PRAM."""
        return self.dir / self.meta.get("pram", PRAM_FILE)

    @property
    def blank(self) -> bool:
        """Made as a blank disk (New Blank Disk): Mac OS is installed on it from a CD."""
        return (self.meta.get("source") or {}).get("type") == "blank"

    def startup_volume(self) -> str:
        if self.pippin or (self.compact68k and not self.disk.is_file()):
            return "system"
        if self.winpc:
            return winpc_startup_volume(self.disk)
        return startup_volume(self.disk, osx=self.osx)

    def needs_cd(self) -> bool:
        """A blank disk that has no Mac OS yet: it starts up from a CD."""
        if self.pippin or (self.compact68k and not self.disk.is_file()):
            return False
        return self.blank and self.startup_volume() != "system"

    def state(self) -> dict:
        try:
            return read_json(self.dir / "state.json", 65536)
        except (OSError, ValueError):
            return {"clean": True, "last_exit": None}

    def set_state(self, **fields: Any) -> dict:
        st = self.state()
        st.update(fields)
        atomic_write_json(self.dir / "state.json", st)
        return st

    def update_meta(self, **fields: Any) -> dict:
        self.meta.update(fields)
        self._write_meta()
        return self.meta

    def drop_meta(self, *keys: str) -> dict:
        if any(k in self.meta for k in keys):
            for k in keys:
                self.meta.pop(k, None)
            self._write_meta()
        return self.meta

    def _write_meta(self) -> None:
        if self.winpc:
            self.meta["schema_version"] = WIN_SCHEMA
        elif self.pippin:
            self.meta["schema_version"] = PIPPIN_SCHEMA
        elif self.compact68k:
            self.meta["schema_version"] = COMPACT_SCHEMA
        elif self.oldworld:
            self.meta["schema_version"] = OLDWORLD_SCHEMA
        elif self.g5:
            self.meta["schema_version"] = G5_SCHEMA
        elif self.quadra:
            self.meta["schema_version"] = QUADRA_SCHEMA     # an earlier build may have written 1
        elif self.osx:
            self.meta["schema_version"] = OSX_SCHEMA
        atomic_write_json(self.dir / "machine.json", self.meta)

    @property
    def optional_usb(self) -> bool:
        return ((self.winpc and self.guest_os == "win95") or
                (self.oldworld and self.meta.get("os_version") == "8.6"))

    def settings(self) -> dict:
        raw = self.meta.get("settings")
        return dict(raw) if isinstance(raw, dict) else {}

    def cpu_label(self, active_cpu: str | None = None) -> str:
        if self.winpc:
            cpu = self.settings().get("cpu") or {"win311": "486", "win95": "pentium", "win98": "pentium2"}.get(
                self.guest_os, "pentium2")
            return {"486": "Intel 80486DX", "pentium": "Intel Pentium", "pentium2": "Intel Pentium II"}.get(cpu, cpu)
        if self.quadra:
            return "Motorola 68040"
        if self.compact68k:
            return "Motorola 68000"
        if self.oldworld:
            return "PowerPC 604e"
        if self.pippin:
            return "PowerPC 603 (Pippin)"
        if self.g5:
            return "PowerPC G5 (970FX)"
        if self.osx:
            return "PowerPC G4 (7400)"
        cpu = self.settings().get("cpu") or active_cpu or "7400"
        return "PowerPC G3" if cpu == "g3" else "PowerPC G4 (7400)"

    @property
    def supports_extra_disks(self) -> bool:
        return supports_extra_disks(self.family)

    def extra_disk_names(self) -> list[str]:
        if not self.supports_extra_disks:
            return []
        try:
            return validate_extra_disks(self.meta, self.dir)
        except MachineError:
            return []

    def extra_disks_info(self) -> list[dict]:
        out: list[dict] = []
        for name in self.extra_disk_names():
            p = self.dir / name
            try:
                st = p.lstat()
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                out.append({
                    "name": name,
                    "bytes": st.st_size,
                    "allocated_bytes": st.st_blocks * 512,
                    "format": disk_format(name),
                })
            except OSError:
                continue
        return out

    def public(self) -> dict:
        st = self.state()
        disk = None
        if not self.pippin:
            try:
                stat = self.disk.stat()
                disk = {"bytes": stat.st_size, "allocated_bytes": stat.st_blocks * 512}
            except OSError:
                disk = None
        return {"id": self.id, "name": self.name, "os_version": self.meta.get("os_version"),
                "created": self.meta.get("created"), "source": self.meta.get("source"),
                "disk": disk, "clean": st.get("clean", True), "last_exit": st.get("last_exit"),
                "prep": self.meta.get("prep"), "blank": self.blank,
                "startup_volume": self.startup_volume() if self.blank else "system",
                "family": self.family, "family_label": FAMILY_LABELS[self.family], "guest_os": self.guest_os,
                "settings": self.settings(), "cpu_label": self.cpu_label(),
                "supports_extra_disks": self.supports_extra_disks,
                "max_extra_disks": MAX_EXTRA_DISKS if self.supports_extra_disks else 0,
                "extra_disks": self.extra_disks_info()}


_CLASSIC_RAM_CHOICES = (256, 384, 512, 768, 896)
_OSX_RAM_CHOICES = (128, 256, 384, 512, 768, 896, 1024, 1536, 2048)
_G5_RAM_CHOICES = (512, 1024, 1536, 2048, 3072, 4096, 6144, 8192, 12288, 16384)
_PIPPIN_RAM_CHOICES = (5, 6, 8, 13, 16)
_QUADRA_RAM_CHOICES = (64, 128, 256)
_OLDWORLD_RAM_CHOICES = (64, 128, 256, 512)
_COMPACT_MODELS = ("mac128k", "mac512k", "macplus", "macse", "macclassic")
_WINPC_RAM_CHOICES = ("auto", 16, 32, 64, 128, 256, 512)
_WINPC_CPUS = ("486", "pentium", "pentium2")
_WIN98_ACCEL_MODES = ("auto", "tcg", "kvm")
_VALID_GRAPHICS = ("vga", "ati-radeon")
_VALID_G5_GRAPHICS = ("ati-radeon9800", "ati-radeon7000", "standard")
_VALID_G5_GL_MODES = ("fast", "on", "off")
_VALID_PIPPIN_VIDEO = ("ntsc", "pal", "vga")
_VALID_PIPPIN_BOOT = ("chooser", "direct")
_VALID_ADAPTERS = ("ethernet", "airport")
_VALID_CPUS = ("7400", "g3")


def _snap_ram(val: int, choices: tuple[int, ...], minimum: int = 0) -> int:
    eligible = [c for c in choices if c >= minimum]
    if not eligible:
        return choices[-1]
    if val in eligible:
        return val
    above = [c for c in eligible if c >= val]
    return above[0] if above else eligible[-1]


def default_machine_settings(machine: Machine, *, recommended_settings: dict | None = None,
                             host_ram_mb: int | None = None, gl_available: bool = False,
                             quadra_max_mb: int | None = None,
                             g5_gl_available: bool = False) -> dict:
    """Initial per-Mac hardware settings derived from catalog recommendedSettings,
    machine.json['template'], and host RAM / OpenGL capabilities (#44)."""
    rs = dict(recommended_settings or machine.meta.get("recommended_settings") or {})
    tpl = machine.meta.get("template") if isinstance(machine.meta.get("template"), dict) else {}
    out: dict[str, Any] = {}
    if machine.winpc:
        req_ram = rs.get("winpc_ram_mb") if "winpc_ram_mb" in rs else rs.get("ram_mb", tpl.get("ramMB"))
        max_ram = quadra_max_mb if quadra_max_mb is not None else 512
        if req_ram == "auto" or req_ram is None:
            out["winpc_ram_mb"] = "auto"
        elif isinstance(req_ram, int) and not isinstance(req_ram, bool):
            valid_ints = tuple(c for c in _WINPC_RAM_CHOICES if isinstance(c, int) and c <= max_ram) or (16,)
            out["winpc_ram_mb"] = _snap_ram(req_ram, valid_ints)
        else:
            out["winpc_ram_mb"] = "auto"
        if machine.guest_os == "win98":
            out["winpc_accel"] = "auto"
        mode_3d = rs.get("winpc_3d") or tpl.get("winpc3D") or "auto"
        from . import winpc
        if mode_3d == "ati" and not winpc.radeon_prepared(machine):
            mode_3d = "auto"
        out["winpc_3d"] = mode_3d if mode_3d in WINPC_3D_CHOICES else "auto"
        if machine.guest_os == "win311" and out["winpc_3d"] not in ("auto", "off"):
            out["winpc_3d"] = "off"
        if rs.get("guest_adapter") in _VALID_ADAPTERS:
            out["guest_adapter"] = rs["guest_adapter"]
        if rs.get("cpu") in _WINPC_CPUS:
            out["cpu"] = rs["cpu"]
        return out
    if machine.compact68k:
        model = rs.get("model") or tpl.get("compactModel") or tpl.get("machineFamily")
        if model not in _COMPACT_MODELS:
            model = "macclassic"
        out["model"] = model
        from . import compact68k
        spec = compact68k.MODELS[model]
        req_kb = rs.get("ram_kb")
        if not isinstance(req_kb, int) or isinstance(req_kb, bool):
            req_mb = rs.get("ram_mb") or tpl.get("ramMB")
            req_kb = int(req_mb) * 1024 if isinstance(req_mb, int) and not isinstance(req_mb, bool) else None
        out["ram_kb"] = req_kb if req_kb in spec["ram_choices_kb"] else spec["default_ram_kb"]
        rom_disk = rs["rom_disk"] if isinstance(rs.get("rom_disk"), bool) else tpl.get("romDisk")
        if model == "macclassic" and isinstance(rom_disk, bool):
            out["rom_disk"] = rom_disk
        return out
    if machine.oldworld:
        req_ram = rs.get("ram_mb") or tpl.get("ramMB")
        out["ram_mb"] = req_ram if req_ram in _OLDWORLD_RAM_CHOICES else 128
        return out
    if machine.pippin:
        req_ram = rs.get("ram_mb") or tpl.get("ramMB")
        out["ram_mb"] = req_ram if req_ram in _PIPPIN_RAM_CHOICES else 13
        vo = rs.get("video_out") or tpl.get("pippinVideoOut")
        out["video_out"] = vo if vo in _VALID_PIPPIN_VIDEO else "ntsc"
        bm = rs.get("boot_mode")
        out["boot_mode"] = bm if bm in _VALID_PIPPIN_BOOT else "chooser"
        out["active_disc"] = rs.get("active_disc") or "none"
        return out
    if machine.g5:
        req_cpus = rs.get("g5_cpus") or tpl.get("cpuCount")
        out["g5_cpus"] = req_cpus if isinstance(req_cpus, int) and 1 <= req_cpus <= 16 else 2
        if machine.guest_os == "macosx-10.3":
            out["g5_cpus"] = min(out["g5_cpus"], 2)
        req_ram = rs.get("g5_ram_mb") or rs.get("ram_mb") or tpl.get("ramMB")
        target = int(req_ram) if isinstance(req_ram, int) and not isinstance(req_ram, bool) else 2048
        if host_ram_mb is not None and host_ram_mb < 2500:
            target = min(target, 1024)
        out["g5_ram_mb"] = _snap_ram(target, _G5_RAM_CHOICES, 512)
        gfx = rs.get("g5_graphics") or tpl.get("graphicsCard")
        out["g5_graphics"] = gfx if gfx in _VALID_G5_GRAPHICS else "ati-radeon9800"
        gl_mode = rs.get("g5_gl_mode") or tpl.get("g5GraphicsGLMode")
        if gl_mode == "off" or (gl_mode in _VALID_G5_GL_MODES and g5_gl_available):
            out["g5_gl_mode"] = gl_mode
        elif g5_gl_available:
            out["g5_gl_mode"] = "on"
        out["guest_adapter"] = "ethernet"
        return out
    if machine.osx:
        tpl_id = str((machine.meta.get("source") or {}).get("template_id") or "")
        is_deluxe = "deluxe" in machine.id.lower() or "deluxe" in machine.name.lower() or "deluxe" in tpl_id.lower()
        req_ram = rs.get("osx_ram_mb") or rs.get("ram_mb") or tpl.get("ramMB")
        req_ram = int(req_ram) if isinstance(req_ram, int) and not isinstance(req_ram, bool) else None
        floor = 256 if machine.guest_os == "macosx-10.4" else 128
        if is_deluxe or (req_ram and req_ram >= 2048):
            if host_ram_mb is None or host_ram_mb >= 3500:
                target = 2048
            elif host_ram_mb >= 1800:
                target = 1024
            else:
                target = max(floor, 512)
        elif machine.guest_os == "macosx-10.4" and (host_ram_mb is None or host_ram_mb >= 3500):
            target = max(req_ram or 0, 1024)
        else:
            target = req_ram or (512 if machine.guest_os == "macosx-10.4" else 256)
        out["osx_ram_mb"] = _snap_ram(target, _OSX_RAM_CHOICES, floor)
        want_gfx = rs.get("graphics") or tpl.get("graphics")
        if want_gfx == "ati-radeon" and gl_available:
            out["graphics"] = "ati-radeon"
        else:
            out["graphics"] = "vga"
        out["guest_adapter"] = "ethernet"
    elif machine.quadra:
        req_ram = rs.get("ram_mb") or tpl.get("ramMB")
        choices = tuple(c for c in _QUADRA_RAM_CHOICES if quadra_max_mb is None or c <= quadra_max_mb) or (64,)
        low_host = host_ram_mb is not None and host_ram_mb <= 1024
        if isinstance(req_ram, int) and not isinstance(req_ram, bool) and req_ram in choices:
            out["ram_mb"] = min(req_ram, 64) if low_host and 64 in choices else req_ram
        else:
            out["ram_mb"] = 128 if 128 in choices and not low_host else choices[0]
    else:
        req_ram = rs.get("ram_mb") or tpl.get("ramMB")
        if isinstance(req_ram, int) and not isinstance(req_ram, bool):
            out["ram_mb"] = _snap_ram(req_ram, _CLASSIC_RAM_CHOICES)
        if rs.get("graphics") in _VALID_GRAPHICS:
            out["graphics"] = rs["graphics"] if rs["graphics"] != "ati-radeon" or gl_available else "vga"
        if rs.get("guest_adapter") in _VALID_ADAPTERS:
            out["guest_adapter"] = rs["guest_adapter"]
        if tpl.get("useG4CPU") is False:
            out["cpu"] = "g3"
        elif rs.get("cpu") in _VALID_CPUS:
            out["cpu"] = rs["cpu"]
    return out


def validate_machine_settings(machine: Machine, changes: dict, *, host_ram_mb: int | None = None,
                              quadra_max_mb: int | None = None, gl_available: bool = True,
                              g5_gl_available: bool = True) -> dict:
    """Validate and merge per-machine settings for ``machine.json['settings']``."""
    if not isinstance(changes, dict):
        raise ValueError("Settings must be a JSON object.")
    cur = machine.settings()
    if machine.winpc:
        allowed = {"winpc_ram_mb", "winpc_3d", "ram_mb", "guest_adapter", "cpu"}
        if machine.guest_os == "win98":
            allowed.add("winpc_accel")
    elif machine.pippin:
        allowed = {"ram_mb", "video_out", "boot_mode", "active_disc"}
    elif machine.compact68k:
        allowed = {"model", "ram_kb", "ram_mb", "rom_disk", "floppy", "floppy_b"}
    elif machine.oldworld:
        allowed = {"ram_mb"}
    elif machine.g5:
        allowed = {"g5_cpus", "g5_ram_mb", "ram_mb", "g5_graphics", "g5_gl_mode", "graphics", "guest_adapter"}
    elif machine.osx:
        allowed = {"graphics", "guest_adapter", "osx_ram_mb", "ram_mb"}
    elif machine.quadra:
        allowed = {"graphics", "guest_adapter", "ram_mb"}
    else:
        allowed = {"graphics", "guest_adapter", "ram_mb", "cpu"}
    if machine.optional_usb:
        allowed.add("usb_controller")
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"Unsupported per-machine setting(s): {', '.join(sorted(unknown))}.")
    merged = dict(cur)
    for k, v in changes.items():
        if k == "usb_controller":
            if type(v) is not bool:
                raise ValueError("Choose whether to install the USB controller.")
            merged[k] = v
        elif machine.winpc and k in ("winpc_ram_mb", "ram_mb"):
            max_ram = quadra_max_mb if quadra_max_mb is not None else 512
            valid = tuple(c for c in _WINPC_RAM_CHOICES if c == "auto" or (isinstance(c, int) and c <= max_ram))
            if v != "auto" and (type(v) is not int or v not in valid):
                raise ValueError(f"Windows PC memory must be 'auto' or one of {[c for c in valid if isinstance(c, int)]} MB.")
            merged["winpc_ram_mb"] = v
        elif machine.winpc and k == "winpc_3d":
            from . import winpc
            if v not in WINPC_3D_CHOICES:
                raise ValueError("Choose a Windows graphics card.")
            if machine.guest_os == "win311" and v not in ("auto", "off"):
                raise ValueError("ATI Radeon and 3dfx Voodoo2 require Windows 95 or Windows 98.")
            if v == "ati" and not winpc.radeon_prepared(machine):
                raise ValueError("This Windows disk needs the ATI Radeon 7000 driver.")
            merged["winpc_3d"] = v
        elif machine.winpc and k == "winpc_accel":
            if v not in _WIN98_ACCEL_MODES:
                raise ValueError("Choose a Windows 98 SE processor mode.")
            merged[k] = v
        elif machine.winpc and k == "cpu":
            if v not in _WINPC_CPUS:
                raise ValueError(f"Windows PC processor must be one of {_WINPC_CPUS}.")
            merged["cpu"] = v
        elif machine.compact68k and k == "model":
            if v not in _COMPACT_MODELS:
                raise ValueError(f"Compact Mac model must be one of {_COMPACT_MODELS}.")
            merged["model"] = v
        elif machine.compact68k and k == "ram_kb":
            from . import compact68k
            model = merged.get("model") or compact68k.model_of(machine)
            if model not in compact68k.MODELS:
                model = "macclassic"
            choices = compact68k.MODELS[model]["ram_choices_kb"]
            if type(v) is not int or v not in choices:
                raise ValueError(f"{model} memory must be one of {choices} KB.")
            merged["ram_kb"] = v
        elif machine.compact68k and k == "ram_mb":
            from . import compact68k
            model = merged.get("model") or compact68k.model_of(machine)
            if model not in compact68k.MODELS:
                model = "macclassic"
            choices = compact68k.MODELS[model]["ram_choices_kb"]
            if type(v) is not int or v * 1024 not in choices:
                raise ValueError(f"{model} memory must be one of {[c // 1024 for c in choices if c >= 1024]} MB.")
            merged["ram_kb"] = v * 1024
        elif machine.compact68k and k == "rom_disk":
            if type(v) is not bool:
                raise ValueError("rom_disk must be true or false.")
            merged["rom_disk"] = v
        elif machine.compact68k and k in ("floppy", "floppy_b"):
            if v is not None and (not isinstance(v, str) or not Path(v).is_absolute()
                                  or any(c in v for c in (",", "\n", "\r", "\0"))):
                raise ValueError("Floppy path must be an absolute path without commas or newlines.")
            merged[k] = v
        elif machine.oldworld and k == "ram_mb":
            if type(v) is not int or v not in _OLDWORLD_RAM_CHOICES:
                raise ValueError(f"Power Mac 7500 memory must be one of {_OLDWORLD_RAM_CHOICES} MB.")
            merged["ram_mb"] = v
        elif machine.pippin and k == "ram_mb":
            if type(v) is not int or not 5 <= v <= 16:
                raise ValueError("Pippin memory must be between 5 MB and 16 MB.")
            merged["ram_mb"] = v
        elif k == "video_out":
            if v not in _VALID_PIPPIN_VIDEO:
                raise ValueError(f"Pippin video output must be one of {_VALID_PIPPIN_VIDEO}.")
            merged["video_out"] = v
        elif k == "boot_mode":
            if v not in _VALID_PIPPIN_BOOT:
                raise ValueError("Pippin boot mode must be chooser or direct.")
            merged["boot_mode"] = v
        elif k == "active_disc":
            if (not isinstance(v, str) or not v or len(v) > 160
                    or v.startswith(".") or "/" in v or "\\" in v or ".." in v
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in v)):
                raise ValueError("Invalid Pippin disc identifier.")
            merged["active_disc"] = v
        elif k == "g5_cpus":
            if type(v) is not int or not 1 <= v <= 16:
                raise ValueError("Power Mac G5 CPUs must be between 1 and 16.")
            if machine.guest_os == "macosx-10.3" and v > 2:
                raise ValueError("Mac OS X 10.3 Panther supports up to 2 CPUs on Power Mac G5.")
            merged["g5_cpus"] = v
        elif k == "g5_ram_mb" or (machine.g5 and k == "ram_mb"):
            if type(v) is not int or not 512 <= v <= 16384:
                raise ValueError("Power Mac G5 memory must be between 512 MB and 16384 MB.")
            merged["g5_ram_mb"] = v
        elif k == "g5_graphics" or (machine.g5 and k == "graphics"):
            val = "standard" if v == "vga" else v
            if val not in _VALID_G5_GRAPHICS:
                raise ValueError(f"Power Mac G5 graphics must be one of {_VALID_G5_GRAPHICS}.")
            merged["g5_graphics"] = val
        elif k == "g5_gl_mode":
            if v not in _VALID_G5_GL_MODES:
                raise ValueError("Power Mac G5 OpenGL mode must be fast, on, or off.")
            if v in ("fast", "on") and not g5_gl_available:
                raise ValueError("Host OpenGL 3.3 acceleration is not available on this computer.")
            merged["g5_gl_mode"] = v
        elif k == "osx_ram_mb" or (machine.osx and not machine.g5 and k == "ram_mb"):
            if type(v) is not int or v not in _OSX_RAM_CHOICES:
                raise ValueError(f"Mac OS X memory must be one of {_OSX_RAM_CHOICES} MB.")
            if machine.guest_os == "macosx-10.4" and v < 256:
                raise ValueError("Mac OS X 10.4 Tiger needs at least 256 MB of memory.")
            merged["osx_ram_mb"] = v
        elif k == "ram_mb" and machine.quadra:
            choices = tuple(c for c in _QUADRA_RAM_CHOICES if quadra_max_mb is None or c <= quadra_max_mb)
            if type(v) is not int or v not in choices:
                raise ValueError(f"68k Mac memory must be one of {choices} MB.")
            merged["ram_mb"] = v
        elif k == "ram_mb":
            if type(v) is not int or v not in _CLASSIC_RAM_CHOICES:
                raise ValueError(f"Classic Mac memory must be one of {_CLASSIC_RAM_CHOICES} MB.")
            merged["ram_mb"] = v
        elif k == "graphics":
            val = "vga" if v == "standard" else v
            if val not in _VALID_GRAPHICS:
                raise ValueError("Graphics must be vga or ati-radeon.")
            if val == "ati-radeon" and not gl_available:
                raise ValueError("ATI Radeon 3D acceleration is not available on this computer.")
            if machine.quadra and val != "vga":
                raise ValueError("68k Macs use Standard VGA display.")
            merged["graphics"] = val
        elif k == "guest_adapter":
            if v not in _VALID_ADAPTERS:
                raise ValueError("Network adapter must be ethernet or airport.")
            if (machine.osx or machine.quadra) and v != "ethernet":
                raise ValueError("AirPort is only available for Classic PowerPC Mac OS.")
            merged["guest_adapter"] = v
        elif k == "cpu":
            if v not in _VALID_CPUS:
                raise ValueError("Processor must be 7400 or g3.")
            merged["cpu"] = v
    return merged


def startup_volume(disk: Path, *, osx: bool = False) -> str:
    """What a disk holds for Mac OS's startup (read-only, a few sectors):

    * ``system``: an HFS or HFS+ volume with a blessed System Folder (Mac OS starts from it);
    * ``volume``: initialized (Apple partition map or a volume) but no System Folder yet;
    * ``empty``: nothing at all, a new blank disk.

    Mac OS's installer initializes a blank disk with Drive Setup (an Apple partition map
    and an HFS+ volume inside an HFS wrapper) and blesses the System Folder it installs:
    the volume header's first Finder info word (HFS ``drFndrInfo[0]``, HFS+
    ``finderInfo[0]``) then names that folder, as OpenBIOS expects.
    """
    try:
        with open(disk, "rb") as f:
            def at(off: int, n: int) -> bytes:
                f.seek(off)
                return f.read(n)
            head = at(0, 512)
            starts = []
            if head[:2] == b"ER":
                for i in range(1, 64):
                    e = at(512 * i, 512)
                    if e[:2] != b"PM":
                        break
                    if e[48:80].split(b"\0")[0] == b"Apple_HFS":
                        starts.append(struct.unpack(">I", e[8:12])[0] * 512)
            else:
                starts.append(0)
            found = head[:2] == b"ER"
            for start in starts:
                hdr = at(start + 1024, 512)
                if hdr[:2] == b"BD" and hdr[0x7C:0x7E] == b"H+":      # HFS wrapper around HFS+
                    al_size = struct.unpack(">I", hdr[0x14:0x18])[0]
                    al_start = struct.unpack(">H", hdr[0x1C:0x1E])[0]
                    emb_start = struct.unpack(">H", hdr[0x7E:0x80])[0]
                    hdr = at(start + al_start * 512 + emb_start * al_size + 1024, 512)
                if hdr[:2] in (b"H+", b"HX"):
                    found = True
                    if struct.unpack(">I", hdr[0x50:0x54])[0] or \
                            (osx and struct.unpack(">I", hdr[0x64:0x68])[0]):
                        return "system"
                elif hdr[:2] == b"BD":
                    found = True
                    if struct.unpack(">I", hdr[0x5C:0x60])[0]:
                        return "system"
            return "volume" if found else "empty"
    except (OSError, struct.error):
        return "empty"


def validate_meta(meta: Any, expected_id: str) -> dict:
    if not isinstance(meta, dict) or type(meta.get("schema_version")) is not int \
            or meta.get("schema_version") not in SCHEMA_VERSIONS:
        raise MachineError("Unsupported machine.json")
    if meta.get("id") != expected_id or not MACHINE_ID_RE.fullmatch(expected_id):
        raise MachineError("Machine identifier mismatch")
    disk = meta.get("disk", "disk.img")
    if not isinstance(disk, str) or "/" in disk or disk.startswith("."):
        raise MachineError("Invalid disk file name")
    family = meta.get("family", POWERMAC)
    if family not in FAMILIES:
        raise MachineError("Unknown kind of machine")
    profile = guest_os_of_template(meta.get("template"))
    stored_profile = meta.get("guest_os", profile)
    valid_profiles = (
        WIN_PROFILES if family == WINPC
        else (*GUEST_OS_CHOICES, "macosx-10.5") if family == POWERMAC_G5
        else tuple(GUEST_OS_CHOICES)
    )
    if not isinstance(stored_profile, str) or stored_profile not in valid_profiles:
        raise MachineError("Unknown operating system")
    if stored_profile != profile:
        raise MachineError("The system's operating system does not match its settings.")
    if family == WINPC and (profile not in WIN_PROFILES or meta["schema_version"] != WIN_SCHEMA):
        raise MachineError("Windows PC requires schema version 5 and a supported Windows profile.")
    if profile in ALL_OSX_PROFILES and family not in (POWERMAC, POWERMAC_G5):
        raise MachineError("Mac OS X needs a PowerPC Mac.")
    if profile in ALL_OSX_PROFILES and family == POWERMAC and meta["schema_version"] != OSX_SCHEMA:
        raise MachineError("Mac OS X requires the OS X machine format.")
    if family == POWERMAC_G5 and (profile not in ALL_OSX_PROFILES or meta["schema_version"] != G5_SCHEMA):
        raise MachineError("Power Mac G5 requires schema version 4 and Mac OS X.")
    if family == COMPACT_68K and (profile != CLASSIC or meta["schema_version"] != COMPACT_SCHEMA):
        raise MachineError("Compact 68k Macs require schema version 4.")
    if family == OLDWORLD_PPC and (profile != CLASSIC or meta["schema_version"] != OLDWORLD_SCHEMA):
        raise MachineError("Old World PowerPC Macs require schema version 4.")
    if family == PIPPIN and (profile != CLASSIC or meta["schema_version"] != PIPPIN_SCHEMA):
        raise MachineError("Pippin requires schema version 4.")
    if meta["schema_version"] == OSX_SCHEMA and profile not in OSX_PROFILES:
        raise MachineError("The OS X machine format requires an OS X profile.")
    if "nvram" in meta and (
        (profile not in ALL_OSX_PROFILES and family != OLDWORLD_PPC) or meta["nvram"] != "nvram.img"
    ):
        raise MachineError("Invalid OS X startup-memory file name")
    if profile in ALL_OSX_PROFILES:
        from .osx_identity import validate
        try:
            validate(profile, meta.get("os_version"), meta.get("os_build"))
        except ValueError as exc:
            raise MachineError(str(exc)) from None
    for key, default in (("rom", ROM_FILE), ("pram", PRAM_FILE)):
        if key not in meta:
            continue
        name = meta[key]
        if family not in (QUADRA800, COMPACT_68K, OLDWORLD_PPC) or not isinstance(name, str) \
                or not _FILE_NAME_RE.fullmatch(name) or name in (disk, "machine.json", "state.json"):
            raise MachineError(f"Invalid {key} file name")
    direct_framebuffer(meta.get("template"))
    if "extra_disks" in meta and meta["extra_disks"] is not None:
        if not supports_extra_disks(family):
            if meta["extra_disks"]:
                raise MachineError("Additional hard drives are not supported for this machine.")
        else:
            validate_extra_disks(meta)
    return meta


BLANK_MIN_BYTES = 1024 ** 3
BLANK_MAX_BYTES = 128 * 1024 ** 3      # Mac OS 9's ATA driver addresses 28-bit LBAs: 128 GiB
BLANK_SIZES_GB = (2, 4, 8, 16, 32, 64)
# A 68k Mac starts up only from HFS (standard) volumes: up to 2 GB with System 7.5.x and up
# to 4 GB with Mac OS 7.6 to 8.1 (the disk's partition map and drivers take a little of it).
QUADRA_BLANK_SIZES_GB = (1, 2, 4)
QUADRA_BLANK_DEFAULT_GB = 2
QUADRA_BLANK_NOTE = "System 7.5 can use up to 2 GB of a disk; Mac OS 7.6 to 8.1 up to 4 GB."
COMPACT_BLANK_SIZES_GB = (1, 2)
COMPACT_BLANK_DEFAULT_GB = 1
COMPACT_BLANK_NOTE = "Compact Macs (Plus/SE/Classic) boot System 6–7.5.5 from SCSI disks up to 2 GB; 128K/512K use floppies."
OLDWORLD_BLANK_SIZES_GB = (2, 4, 8)
OLDWORLD_BLANK_DEFAULT_GB = 2
OLDWORLD_BLANK_NOTE = "Power Mac 7500 runs System 7.5.2 through Mac OS 8.1 on HFS volumes up to 4 GB."


WINPC_BLANK_SIZES_GB = (1, 2, 4, 8, 16, 32)


def winpc_startup_volume(disk: Path) -> str:
    """Check whether a Windows PC raw disk has a bootable MBR/FAT volume or is blank."""
    try:
        with open(disk, "rb") as f:
            head = f.read(512)
    except OSError:
        return "empty"
    if len(head) < 512 or not any(head):
        return "empty"
    if head[510:512] == b"\x55\xaa":
        for i in range(4):
            ent = head[446 + i * 16:462 + i * 16]
            if ent[4] != 0 and (ent[0] == 0x80 or any(ent[8:12])):
                return "system"
        if b"FAT" in head[54:62] or b"FAT32" in head[82:90]:
            return "system"
        return "volume"
    return "volume"


def blank_sizes_gb(family: str = POWERMAC) -> tuple[int, ...]:
    if family == WINPC:
        return WINPC_BLANK_SIZES_GB
    if family == QUADRA800:
        return QUADRA_BLANK_SIZES_GB
    if family == COMPACT_68K:
        return COMPACT_BLANK_SIZES_GB
    if family == OLDWORLD_PPC:
        return OLDWORLD_BLANK_SIZES_GB
    return BLANK_SIZES_GB


def clean_machine_name(name: object) -> str:
    """A Mac's name as typed: printable, single-spaced, at most 63 characters."""
    if not isinstance(name, str):
        raise MachineError("Type a name for the new machine.")
    name = " ".join("".join(c if c.isprintable() else " " if c.isspace() else "" for c in name).split())[:63].strip()
    if not name:
        raise MachineError("Type a name for the new machine.")
    return name


def machine_slug(base: str) -> str:
    """A machine id made from a name ("Mac OS 9.2.2 Deluxe v4" -> "mac-os-9-2-2-deluxe-v4")."""
    slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:40] or "mac"
    if not slug[0].isalnum():
        slug = "m" + slug
    return slug


def unique_machine_id(base: str, machines: Path, checkpoints: Path | None = None,
                      taken: set[str] | frozenset = frozenset()) -> str:
    """A new machine id from ``base`` that names no machine directory in ``machines``, no
    checkpoint directory (left by an interrupted removal) and nothing in ``taken``.  Also used
    by the installer for the disk it is installing on (its own ``machines`` directory)."""
    slug = machine_slug(base)
    candidate = slug
    n = 2
    while candidate in taken or (Path(machines) / candidate).exists() or \
            (checkpoints is not None and (Path(checkpoints) / candidate).exists()):
        candidate = f"{slug[:44]}-{n}"
        n += 1
    return candidate


class MachineRegistry:
    def __init__(self, paths: Paths):
        self.paths = paths

    def list(self) -> list[Machine]:
        out = []
        root = self.paths.machines
        if not root.is_dir():
            return out
        for d in sorted(root.iterdir()):
            if d.name.startswith(".") or not d.is_dir():
                continue
            m = self.get(d.name)
            if m:
                out.append(m)
        return out

    def ids(self) -> set[str]:
        return {m.id for m in self.list()}

    def get(self, machine_id: str | None) -> Machine | None:
        if not machine_id or not MACHINE_ID_RE.fullmatch(machine_id):
            return None
        d = self.paths.machines / machine_id
        try:
            meta = validate_meta(read_json(d / "machine.json", 1024 * 1024), machine_id)
        except (OSError, ValueError):
            return None
        m = Machine(machine_id, d, meta)
        if not m.pippin and not m.compact68k and not m.disk.is_file():
            return None
        return m

    def unique_id(self, base: str) -> str:
        return unique_machine_id(base, self.paths.machines, self.paths.checkpoints)

    def create_blank(self, name: str, size_bytes: int, family: str = POWERMAC,
                     rom: Path | None = None, guest_os: str = CLASSIC,
                     compact_model: str = "macclassic") -> Machine:
        """A new Mac with an empty sparse disk (New Blank Disk).  Mac OS is installed on it
        from a CD (Startup Disk: Start Up from CD); until then it starts up from the CD.
        Staged under a dot name and registered by one rename, like an import."""
        name = clean_machine_name(name)
        if family not in (POWERMAC, QUADRA800, COMPACT_68K, OLDWORLD_PPC, POWERMAC_G5, WINPC):
            raise MachineError("Choose the kind of system.")
        if family == WINPC and guest_os == CLASSIC:
            guest_os = "win98"
        if family == COMPACT_68K:
            from . import compact68k
            if compact_model not in compact68k.MODELS:
                raise MachineError("Choose a Compact Macintosh model.")
            needs_disk = bool(compact68k.MODELS[compact_model]["has_scsi"])
        else:
            needs_disk = True
        tag = (
            WIN_TEMPLATE_FAMILY if family == WINPC
            else G5_TEMPLATE_FAMILY if family == POWERMAC_G5
            else OSX_TEMPLATE_FAMILY if guest_os in OSX_PROFILES
            else "powerMacG4" if family == POWERMAC
            else COMPACT_TEMPLATE_FAMILY if family == COMPACT_68K
            else OLDWORLD_TEMPLATE_FAMILY if family == OLDWORLD_PPC
            else family
        )
        template: dict[str, Any] = {"machineFamily": tag, "guestOS": guest_os}
        if family == COMPACT_68K:
            template["compactModel"] = compact_model
        if family not in (POWERMAC, POWERMAC_G5, WINPC) and guest_os != CLASSIC:
            raise MachineError("Mac OS X needs a PowerPC Mac.")
        guest_os_of_template(template)
        top = max(blank_sizes_gb(family)) * 1024 ** 3 if family in (QUADRA800, COMPACT_68K, OLDWORLD_PPC, WINPC) else BLANK_MAX_BYTES
        if needs_disk and (type(size_bytes) is not int or not BLANK_MIN_BYTES <= size_bytes <= top
                           or size_bytes % (1024 * 1024)):
            raise MachineError(f"Choose a disk size from 1 GB to {top // 1024 ** 3} GB.")
        if family == QUADRA800 and (rom is None or not Path(rom).is_file()):
            raise MachineError("A 68k Mac needs a Quadra 800 ROM, and there is none on this computer yet.")
        if family == COMPACT_68K and (rom is None or not Path(rom).is_file()):
            from . import compact68k
            raise MachineError(f"{compact68k.MODELS[compact_model]['label']} needs its ROM before creating it.")
        if family == OLDWORLD_PPC and (rom is None or not Path(rom).is_file()):
            raise MachineError("Power Mac 7500 needs its 4 MB ROM before creating it.")
        root = self.paths.machines
        root.mkdir(parents=True, exist_ok=True)
        mid = self.unique_id(name)
        staging = root / f"{STAGING_PREFIX}{os.getpid()}-{int(time.time() * 1000)}"
        staging.mkdir()
        try:
            if needs_disk:
                with open(staging / "disk.img", "wb") as f:
                    f.truncate(size_bytes)            # sparse: grows as Mac OS fills it
            meta: dict[str, Any] = {
                "schema_version": 1, "id": mid, "name": name, "os_version": None, "disk": "disk.img",
                "created": wall(),
                "source": {"type": "blank", "size_bytes": size_bytes if needs_disk else 0},
                "template": {},
            }
            if family == WINPC:
                meta.update(family_fields(template), template=template)
                meta["os_version"] = WIN_OS_CHOICES.get(guest_os)
                meta["settings"] = {"winpc_ram_mb": "auto", "winpc_3d": "auto"}
            elif family == QUADRA800:
                meta.update(family_fields({"machineFamily": QUADRA800}), template={"machineFamily": QUADRA800})
                shutil.copyfile(rom, staging / ROM_FILE)
                os.chmod(staging / ROM_FILE, 0o644)
            elif family == COMPACT_68K:
                meta.update(family_fields(template), template=template)
                meta["settings"] = {"model": compact_model}
                shutil.copyfile(rom, staging / "MacROM.rom")
                os.chmod(staging / "MacROM.rom", 0o644)
                from . import compact68k
                compact68k.prepare(Machine(mid, staging, meta), self.paths.qemu_m68k_package, self.paths)
            elif family == OLDWORLD_PPC:
                meta.update(family_fields(template), template=template)
                shutil.copyfile(rom, staging / "pmac-7500.rom")
                os.chmod(staging / "pmac-7500.rom", 0o644)
                from . import oldworld
                oldworld.prepare(Machine(mid, staging, meta), self.paths.qemu_package, self.paths)
            elif family == POWERMAC_G5:
                meta.update(family_fields(template), template=template)
                from . import g5
                g5.prepare(Machine(mid, staging, meta), self.paths.qemu_g5_package)
            elif guest_os in OSX_PROFILES:
                meta.update(family_fields(template), template=template)
                from .osx import prepare as osx_prepare
                osx_prepare(Machine(mid, staging, meta), self.paths.qemu_osx_package)
            atomic_write_json(staging / "machine.json", meta)
            atomic_write_json(staging / "state.json", {"clean": True, "last_exit": None})
            os.chmod(staging, 0o770)
            os.rename(staging, root / mid)       # fails if it exists: never replaces a machine
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        m = self.get(mid)
        if m is None:
            raise MachineError("The new disk could not be made.")
        return m

    def create_pippin(self, name: str = "Apple Pippin", *, settings: dict | None = None) -> Machine:
        """Create an Apple / Bandai Pippin console machine (no hard disk; flash/nvram/pram)."""
        name = clean_machine_name(name)
        root = self.paths.machines
        root.mkdir(parents=True, exist_ok=True)
        mid = self.unique_id(name)
        staging = root / f"{STAGING_PREFIX}{os.getpid()}-{int(time.time() * 1000)}"
        staging.mkdir()
        try:
            template = {"machineFamily": PIPPIN_TEMPLATE_FAMILY, "guestOS": CLASSIC}
            meta: dict[str, Any] = {
                "schema_version": PIPPIN_SCHEMA,
                "id": mid,
                "name": name,
                "os_version": "Pippin OS",
                "family": PIPPIN,
                "guest_os": CLASSIC,
                "created": wall(),
                "source": {"type": "pippin"},
                "template": template,
            }
            m_stage = Machine(mid, staging, meta)
            from . import pippin
            pippin.prepare(m_stage, self.paths.qemu_package)
            if settings:
                meta["settings"] = validate_machine_settings(m_stage, settings)
            atomic_write_json(staging / "machine.json", meta)
            atomic_write_json(staging / "state.json", {"clean": True, "last_exit": None})
            os.chmod(staging, 0o770)
            os.rename(staging, root / mid)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        m = self.get(mid)
        if m is None:
            raise MachineError("The Pippin console could not be created.")
        return m

    def validate(self, machine: Machine | None) -> list[str]:
        problems = []
        if machine is None:
            return ["No machine is installed."]
        if machine.pippin:
            return []
        if machine.compact68k and not machine.disk.exists():
            return []
        try:
            size = machine.disk.stat().st_size
            if size < 512 or size % 512:
                problems.append("The machine's disk is not a valid raw disk.")
        except OSError:
            problems.append("The machine's disk is missing.")
        return problems

    # -- removal -----------------------------------------------------------------
    @staticmethod
    def trash_id(name: str) -> str | None:
        """The machine id in a trash name ``.trash-<id>-<ms>-<hex>`` (None: not one)."""
        if not name.startswith(TRASH_PREFIX):
            return None
        parts = name[len(TRASH_PREFIX):].rsplit("-", 2)
        if len(parts) != 3 or not MACHINE_ID_RE.fullmatch(parts[0]) or not parts[1].isdigit() \
                or not re.fullmatch(r"[0-9a-f]{6}", parts[2]):
            return None
        return parts[0]

    def trash(self, machine: Machine) -> list[Path]:
        """Take a machine out of the registry: rename its directory, then its checkpoints,
        to trash names (the first rename is the commit point; both are instant).  The
        caller deletes the returned paths (``purge``), normally at once; a power cut
        before that leaves them for ``recover_removals`` at the next start."""
        name = f"{TRASH_PREFIX}{machine.id}-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        out = [self.paths.machines / name]
        os.rename(machine.dir, out[0])
        cps = self.paths.checkpoints / machine.id
        if cps.is_dir():
            try:
                os.rename(cps, self.paths.checkpoints / name)
                out.append(self.paths.checkpoints / name)
            except OSError as exc:    # recover_removals() moves them at the next start
                log.error("checkpoints of the removed machine %s stay in place: %s", machine.id, exc)
        return out

    def recover_removals(self) -> list[Path]:
        """At hostd start, before any import or removal: finish removals a power cut
        interrupted (checkpoints still under the id of a machine already in the trash
        are moved to the trash too) and return everything left to delete: trashed
        machines and checkpoints, extraction directories of imports that never
        finished (``.staging-*``, thin or classic archives) and unfinished web uploads."""
        machines, cps, downloads = self.paths.machines, self.paths.checkpoints, self.paths.downloads
        out: list[Path] = []

        def entries(d: Path) -> list[Path]:
            try:
                return sorted(d.iterdir())
            except OSError:
                return []
        for d in entries(machines):
            mid = self.trash_id(d.name)
            if mid and (cps / mid).is_dir() and not (machines / mid).exists():
                try:
                    os.rename(cps / mid, cps / d.name)
                except OSError as exc:
                    log.error("checkpoints of the removed machine %s: %s", mid, exc)
        out += [d for d in entries(machines) if d.name.startswith((TRASH_PREFIX, STAGING_PREFIX))]
        out += [d for d in entries(cps) if d.name.startswith(TRASH_PREFIX)]
        out += [f for f in entries(downloads) if f.name.startswith(UPLOAD_PREFIX) and f.name.endswith(".tar.gz")]
        return out

    @staticmethod
    def allocated(paths: list[Path]) -> int:
        """Bytes the files under ``paths`` occupy (reflinked extents are counted for every file)."""
        total = 0
        for p in paths:
            if p.is_file() and not p.is_symlink():
                total += p.lstat().st_blocks * 512
                continue
            for root, _dirs, files in os.walk(p):
                for n in files:
                    try:
                        total += os.lstat(os.path.join(root, n)).st_blocks * 512
                    except OSError:
                        pass
        return total

    @staticmethod
    def purge(paths: list[Path]) -> int:
        """Delete trashed directories and leftover files (blocking: run in a worker thread).
        Returns how many were removed completely."""
        done = 0
        for p in paths:
            try:
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
                done += 1
            except OSError as exc:
                log.error("could not delete %s: %s", p, exc)
        return done


# --- Argument builder -------------------------------------------------------

@dataclass
class LaunchOptions:
    display_backend: str = "retroboot"   # retroboot | vnc
    audio_capable: bool = True
    tools_media: Path | None = None
    boot_cd: Path | None = None          # start up from this CD: a CD image, or a drive (boot_cd_drive)
    boot_cd_drive: bool = False          # boot_cd is this computer's CD-ROM drive (optical.py)
    cd_image: Path | None = None         # user disc from the media library (media.py); read-only
    cd_drive: Path | None = None         # this computer's CD-ROM drive with a disc, in the second CD-ROM drive
    ndrv_dir: Path | None = None         # verified video driver variant directory (-L before the package)
    loader_dir: Path | None = None       # verified classicvirtio loader variant directory (shared folder driver)
    audio_device: str | None = None      # explicit ALSA playback device (audio.choose); None: ALSA default
    lab_qmp: Path | None = None          # LAB ONLY third QMP socket
    power_socket: Path | None = None     # battery passthrough: PMU machine fed over this socket (battery.py)
    buttons: str | None = None           # Mac OS's special-function buttons: powerbook | desktop (keys.py)
    usb_mouse: bool = False              # USB mouse for buttons and wheel next to the tablet (pointer.py)
    usb_wheel_per_report: int | None = None   # usb-mouse wheel-per-report (package feature hid-wheel-per-report)
    mac_cities: list | None = None       # the guest's Date & Time cities (macclock.choose_city), read before launch
    tb_size_mb: int = 512                # TCG translation buffer (MB); smaller on small Raspberry Pis (platform.py)
    screamer: dict | None = None         # screamer properties (audio.screamer_options; Gemini PDA: the host lead)
    osx_48k_output: bool = False         # verified 48 kHz host sink for this Tiger machine
    win_share_port: int | None = None    # loopback SMB1 port for Windows PC shared folder (win_share.py)
    winpc_gl: bool = True                # host GL available for 3dfx Voodoo2
    winpc_ram_max_mb: int = 512          # board budget (Zero 2 W: 128)
    winpc_is_zero2w: bool = False        # board flag for Voodoo2 auto policy
    airport_socket: Path | None = None   # /run/retroboot/airport.sock when Wi-Fi enabled


def build_argv(machine: Machine, settings: dict, paths: Paths, display: dict | None,
               options: LaunchOptions | None = None) -> list[str]:
    options = options or LaunchOptions()
    if machine.winpc:
        from .winpc import build_argv as winpc_argv
        return winpc_argv(machine, settings, paths, display, options)
    if machine.g5:
        from .g5 import build_argv as g5_argv
        return g5_argv(machine, settings, paths, display, options)
    if machine.pippin:
        from .pippin import build_argv as pippin_argv
        return pippin_argv(machine, settings, paths, display, options)
    if machine.oldworld:
        from .oldworld import build_argv as oldworld_argv
        return oldworld_argv(machine, settings, paths, display, options)
    if machine.compact68k:
        from .compact68k import build_argv as compact_argv
        return compact_argv(machine, settings, paths, display, options)
    if machine.osx:
        from .osx import build_argv as osx_argv
        return osx_argv(machine, settings, paths, display, options)
    if machine.family == QUADRA800:          # a 68k Mac: QEMU q800 (quadra.py)
        from .quadra import build_argv as quadra_argv
        return quadra_argv(machine, settings, paths, display, options)
    per = machine.settings()
    cpu = per.get("cpu") or settings["machine.cpu"]
    if cpu not in ("g3", "7400"):
        raise MachineError("Unsupported CPU")
    ram = per.get("ram_mb") if per.get("ram_mb") is not None else settings["machine.ram_mb"]
    if type(ram) is not int or not 128 <= ram <= 1024:
        raise MachineError("RAM outside prototype bounds")
    eff_settings = dict(settings)
    if per.get("graphics") in _VALID_GRAPHICS:
        eff_settings["display.graphics"] = per["graphics"]
    if per.get("guest_adapter") in _VALID_ADAPTERS:
        eff_settings["network.guest_adapter"] = per["guest_adapter"]
    package = safe_path(paths.qemu_package, "qemu package", "dir")
    bios = Path(package) / "share/qemu"
    qemu = safe_path(Path(package) / "bin/qemu-system-ppc", "qemu")
    for name in ("openbios-ppc", "qemu_vga.ndrv", "ndrvloader"):
        safe_path(bios / name, name)
    disk = safe_path(machine.disk, "disk")
    width, height = guest_geometry(display, settings["display.guest_size"], settings.get("display.pixel_scale", "auto"))
    lo, hi = guest_limits(width, height)   # a portrait Mac screen on a rotated display has its own range
    if not (lo[0] <= width <= hi[0] and lo[1] <= height <= hi[1]):
        raise MachineError("Display dimensions outside prototype bounds")
    run = paths.run
    serial = safe_path(paths.serial_log, "serial log", "output")
    audio_on = bool(settings["audio.enabled"]) and options.audio_capable
    audio = qemu_audiodev(options.audio_device) if audio_on else "none,id=snd0"
    try:
        sound_globals = screamer_args(options.screamer) if audio_on else []
    except ValueError as exc:
        raise MachineError(str(exc)) from None
    boot_cd = options.boot_cd is not None
    if boot_cd and cpu != "7400":
        raise MachineError("G3 optical compatibility route is not qualified")
    accelerated = settings["machine.boot_speed"] == "accelerated" and not boot_cd
    sharing = bool(settings["share.enabled"]) and not boot_cd
    tag = settings["share.volume_name"]
    if not re.fullmatch(r"[A-Za-z0-9 _-]{1,27}", tag):
        raise MachineError("Invalid classic volume name")
    tools = options.tools_media is not None and not boot_cd
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", machine.name)[:40] or machine.id

    data_dirs = []
    if options.ndrv_dir is not None:
        ndrv = safe_path(options.ndrv_dir, "video driver directory", "dir")
        safe_path(Path(ndrv) / "qemu_vga.ndrv", "qemu_vga.ndrv (RetroBoot variant)")
        data_dirs += ["-L", ndrv]   # searched first: QEMU loads qemu_vga.ndrv from here
    data_dirs += ["-L", str(bios)]
    # Battery passthrough (battery.py): a PowerBook-style PMU with a battery bay, else Cuda.
    from .battery import machine_args as power_machine_args
    via, power_args = power_machine_args(None if boot_cd else options.power_socket)
    # The graphics card (graphics.py): std-VGA, or the experimental ATI Radeon when it is
    # requested, the package has it and Mac OS has ATI's drivers.  Never for the CD route.
    from . import graphics
    card = graphics.STANDARD if boot_cd else graphics.effective(eff_settings, machine, paths.qemu_package)
    if card != graphics.STANDARD:
        accelerated = False      # the accelerated boot's hand-off is a std-VGA feature
    # OpenBIOS, the Radeon monitor timing and RetroBoot Display share a size.
    # The helper restores it if ATI resets the card while loading its driver.
    exact = card == graphics.ATI and graphics.edid_modes(paths.qemu_package)
    startup, card_args = graphics.launch_args(card, display, eff_settings, exact)
    if startup:
        width, height = startup
    tb = options.tb_size_mb
    if type(tb) is not int or tb not in (128, 256, 512):
        raise MachineError("Unsupported translation buffer size")
    direct = direct_framebuffer(machine.meta.get("template"))
    args = [qemu, "-accel", f"tcg,tb-size={tb}", "-M", f"mac99,via={via},audiodev=snd0",
            "-cpu", cpu, "-m", str(ram), *data_dirs,
            *graphics.launch_device_args(card, display, eff_settings, exact, direct_framebuffer=direct),
            *(["-global", "cuda.idle-irq-ms=50"] if via == "cuda" and card == graphics.STANDARD else []),
            "-global", f"macio-ide.dma-completion-delay-ns={1000000 if boot_cd else 0}",
            # Disk boots: finish an in-flight PIO read before a status read, so OpenBIOS's
            # polling no longer stalls (Mac OS gray ~7 s after launch instead of ~16 s, and
            # no extension-parade stalls in qemu-display's qualification). Never for the
            # CD/installer route (its 1 ms DMA completion safeguard stays unchanged).
            *([] if boot_cd else ["-global", "macio-ide.pio-status-drain=on"]),
            "-prom-env", "output-device=ttya", "-g", f"{width}x{height}x32",
            *card_args,
            "-name", name, "-audiodev", audio, *sound_globals,
            "-action", "reboot=shutdown", "-rtc", "base=localtime",
            "-qmp", f"unix:{safe_path(paths.qmp_control, 'qmp control', 'output')},server=on,wait=off",
            "-qmp", f"unix:{safe_path(paths.qmp_events, 'qmp events', 'output')},server=on,wait=off",
            "-serial", f"file:{serial}",
            "-drive", f"file={disk},format=raw,media=disk,index=0"]
    # Mac OS's own time zone (macclock.py): the zone whose local time the clock runs on
    # (guest-launcher's TZ), applied by RetroBoot's tablet driver while Mac OS starts.
    from .macclock import prom_env as mac_location_env
    location = mac_location_env(settings.get("system.timezone") or "UTC", cities=options.mac_cities)
    if location:
        args += ["-prom-env", location]
    if options.lab_qmp is not None:
        args += ["-qmp", f"unix:{safe_path(options.lab_qmp, 'lab qmp', 'output')},server=on,wait=off"]
    args += power_args
    # The volume/mute/brightness buttons Mac OS's Button Manager takes (keys.py); never the CD route.
    from .keys import machine_args as keys_machine_args
    args += keys_machine_args(None if boot_cd else options.buttons, via)
    if options.display_backend == "retroboot":
        backend = f"retroboot,socket={safe_path(paths.display_sock, 'display socket', 'output')}"
        # Direct VGA compares every visible row, even at a still Finder. After
        # one quiet second, halve these scans. Only use a backend that resumes
        # active refresh on keys, buttons and both kinds of pointer motion.
        if direct and card == graphics.STANDARD and not boot_cd:
            features = graphics.package_features(paths.qemu_package)
            if "display-idle-refresh" in features and "display-idle-input-wake" in features:
                backend += ",idle-refresh=200"
        args += ["-display", backend]
    elif options.display_backend == "vnc":
        args += ["-display", "none", "-vnc", f"unix:{safe_path(paths.vnc_sock, 'vnc socket', 'output')}"]
    else:
        raise MachineError("Unsupported display backend")
    if accelerated:
        args += ["-icount", "shift=4,sleep=off", "-global", "VGA.classicmac-boot-handoff=on"]
    def cd_medium(path: Path, drive: bool, label: str) -> str:
        if drive:   # this computer's CD-ROM drive: QEMU locks its door and ejects for Mac OS
            return f",file.driver=host_cdrom,file.filename={safe_path(path, label, 'device')},format=raw"
        return ",file=" + safe_path(path, label) + ",format=raw"
    user_cd = f"if=ide,index={2 if boot_cd else 3},media=cdrom,id=cd0,readonly=on"
    if boot_cd:
        user_cd += cd_medium(options.boot_cd, options.boot_cd_drive, "cd")
    elif options.cd_image is not None:
        # Mac OS 9 does not notice IDE media changes while it runs, so a disc is
        # inserted for a whole session (setting media.cd, applied at guest start).
        user_cd += cd_medium(options.cd_image, False, "cd image")
    # The second drive holds the disc in this computer's CD-ROM drive (optical.py), unless
    # Mac OS starts up from that very disc; otherwise it stays empty.
    second_cd = f"if=ide,index={3 if boot_cd else 2},media=cdrom,id=cd1,readonly=on"
    if options.cd_drive is not None and not (boot_cd and options.boot_cd_drive):
        second_cd += cd_medium(options.cd_drive, True, "cd drive")
    args += ["-drive", user_cd, "-drive", second_cd]
    if boot_cd:
        args += ["-boot", "d"]
    if tools:
        t = safe_path(options.tools_media, "tools")
        args += ["-blockdev", json.dumps({"driver": "file", "node-name": "tools-file", "filename": t, "read-only": True}),
                 "-blockdev", json.dumps({"driver": "raw", "node-name": "tools-disk", "file": "tools-file", "read-only": True}),
                 "-device", "virtio-blk-pci,drive=tools-disk"]
    # Guest network adapter (AirPort hook): Sungem Ethernet, the AirPort card, or none.
    from .airport import guest_nic_args
    args += guest_nic_args(settings, paths, machine)
    # The appliance always uses the virtio tablet (absolute pointer from the presenter).
    # The classicvirtio loader (tablet and shared-folder drivers) is RetroBoot's variant
    # when one is installed and verified (verify_loader_overlay), else the package's.
    loader = f"{bios}/ndrvloader"
    if options.loader_dir is not None:
        loader = safe_path(Path(safe_path(options.loader_dir, "shared folder driver directory", "dir")) / LOADER_FILE,
                           "ndrvloader (RetroBoot variant)")
    args += ["-device", f"loader,addr=0x4000000,file={loader}",
             "-prom-env", "boot-command=init-program go", "-device", "virtio-tablet-pci"]
    if options.usb_mouse and not boot_cd:
        # Buttons and wheel for USB Overdrive (Control-click, scrolling); the tablet
        # keeps the absolute position (pointer.py).
        from .pointer import device_arg
        args += ["-device", device_arg(options.usb_wheel_per_report)]
    # Classic Mac99 only. Leave both pointer paths intact. The virtual
    # tablet stays idle until the Mac driver selects PenPartner mode.
    if (settings.get("input.pen_pressure") and not boot_cd and options.display_backend == "retroboot"
            and "penpartner-1" in graphics.package_features(paths.qemu_package)):
        args += ["-device", "usb-wacom-tablet,id=rb-pen,retroboot=on"]
    if sharing:
        share = safe_path(paths.share, "share path", "dir")
        args += ["-device", f"virtio-9p-pci,addr=0x14,fsdev=share0,mount_tag={tag}",
                 "-fsdev", f"local,id=share0,security_model=none,path={share}"]
    for i, ep in enumerate(resolved_extra_disks(machine)):
        p_str = safe_path(ep, f"extra disk {ep.name}")
        fmt = disk_format(ep)
        if i == 0:
            args += ["-drive", f"file={p_str},format={fmt},media=disk,index=1"]
        else:
            slot = 0x15 + (i - 1)
            args += ["-drive", f"file={p_str},format={fmt},if=none,id=extra{i}",
                     "-device", f"virtio-blk-pci,drive=extra{i},addr={hex(slot)}"]
    return args


def launch_spec(machine: Machine, argv: list[str], paths: Paths, session: str, settings: dict,
                run_as: str | None, display_backend: str, ndrv: dict | None = None,
                lab_qmp: Path | None = None, loader: dict | None = None) -> dict:
    """The argv.json document consumed by guest-launcher."""
    if machine.winpc:
        from .winpc import launch_spec as winpc_launch_spec
        return winpc_launch_spec(machine, argv, paths, session, settings, run_as,
                                 display_backend, lab_qmp=lab_qmp)
    if machine.pippin:
        from . import pippin
        writable = [
            str(machine.dir),
            str(machine.dir / pippin.FLASH_FILE),
            str(machine.dir / pippin.NVRAM_FILE),
            str(machine.dir / pippin.PRAM_FILE),
        ]
        package = {"root": str(paths.qemu_package), "verify": list(CRITICAL_PACKAGE_FILES)}
    elif machine.compact68k:
        from . import compact68k
        writable = [str(machine.dir)]
        if machine.disk.is_file():
            writable.append(str(machine.disk))
        for flp_name in ("floppy.img", "floppy2.img"):
            flp_p = machine.dir / flp_name
            if flp_p.is_file():
                writable.append(str(flp_p))
        writable += [str(machine.pram), str(paths.share)]
        package = {"root": str(paths.qemu_m68k_package), "verify": list(compact68k.PACKAGE_FILES)}
    elif machine.oldworld:
        from . import oldworld
        writable = [str(machine.dir)]
        if machine.disk.is_file():
            writable.append(str(machine.disk))
        writable += [str(machine.nvram), str(machine.pram), str(paths.share)]
        package = {"root": str(paths.qemu_package), "verify": list(oldworld.PACKAGE_FILES)}
    elif machine.family == QUADRA800:
        writable = [str(machine.dir), str(machine.disk), str(paths.share)]
        # The 68k package; the launcher checks the Mac's ROM again (``rom``) and gives
        # QEMU its PRAM file to write.
        from .quadra import PACKAGE_FILES, ROM_SHA256
        package = {"root": str(paths.qemu_m68k_package), "verify": list(PACKAGE_FILES),
                   "rom": {"dir": str(machine.dir), "files": {machine.rom.name: ROM_SHA256}}}
        writable.insert(2, str(machine.pram))
    elif machine.g5:
        writable = [str(machine.dir), str(machine.disk), str(paths.share)]
        from .g5 import PACKAGE_FILES as G5_PACKAGE_FILES
        package = {"root": str(paths.qemu_g5_package), "verify": list(G5_PACKAGE_FILES)}
        writable.insert(2, str(machine.nvram))
    else:
        writable = [str(machine.dir), str(machine.disk), str(paths.share)]
        package = {"root": str(paths.qemu_package), "verify": list(CRITICAL_PACKAGE_FILES)}
        if machine.osx:
            from .osx import PACKAGE_FILES as OSX_PACKAGE_FILES
            package["root"] = str(paths.qemu_osx_package)
            package["verify"] = list(OSX_PACKAGE_FILES)
            writable.insert(2, str(machine.nvram))
    for ep in resolved_extra_disks(machine):
        writable.append(str(ep))
    if ndrv:
        # The launcher re-verifies the variant it is about to load.
        package["overlay"] = {"dir": ndrv["dir"], "files": {ndrv["file"]: ndrv["sha256"]}}
    if loader:
        package["loader_overlay"] = {"dir": loader["dir"], "files": {loader["file"]: loader["sha256"]}}
    spec = {
        "schema": 1,
        "session": session,
        "machine": machine.id,
        "created": wall(),
        "argv": argv,
        "package": package,
        "qmp_events": str(paths.qmp_events),
        "qmp_control": str(paths.qmp_control),
        "sockets": [str(paths.qmp_events), str(paths.qmp_control)] +
                   ([str(paths.vnc_sock)] if display_backend == "vnc" else []) +
                   ([str(lab_qmp)] if lab_qmp else []),
        "serial_log": str(paths.serial_log),
        "status": str(paths.status_json),
        "lifecycle_log": str(paths.lifecycle_log),
        "stderr_log": str(paths.logs / "qemu-stderr.log"),
        "run_as": run_as,
        "writable": writable,
        "cwd": str(machine.dir),
        "boot_speed": ("realtime" if machine.family in (QUADRA800, COMPACT_68K, OLDWORLD_PPC, POWERMAC_G5, PIPPIN) or machine.osx
                       else settings["machine.boot_speed"]),
        "timezone": settings.get("system.timezone", "UTC"),
    }
    if machine.family in (QUADRA800, COMPACT_68K, OLDWORLD_PPC, POWERMAC_G5, PIPPIN):
        spec["family"] = machine.family
    if machine.g5:
        spec["guest_os"] = machine.guest_os
        spec["os_build"] = machine.meta.get("os_build")
        from . import g5, g5_graphics
        r9800_gl = any(
            a.startswith("ati-radeon9800,")
            and any(opt in ("gl=fast", "gl=on") for opt in a.split(",")[1:])
            for a in argv
        )
        rv100_gl = any(
            a.startswith("ati-vga,")
            and "model=rv100" in a.split(",")[1:]
            and any(opt in ("gl=fast", "gl=on") for opt in a.split(",")[1:])
            for a in argv
        )
        if (r9800_gl and g5_graphics.hardware_ready()) or (
            rv100_gl and g5.rv100_gl_capable(paths.qemu_g5_package) and g5_graphics.rv100_hardware_ready()
        ):
            spec["egl_render_node"] = g5_graphics.host_gl()["render_node"]
            spec["shader_cache"] = str(paths.data / "cache" / "mesa-g5")
    elif machine.osx:
        spec["guest_os"] = machine.guest_os
        spec["os_build"] = machine.meta.get("os_build")
        if any(a.startswith("ati-vga,") for a in argv):
            from . import osx_graphics
            if not osx_graphics.hardware_ready():
                raise MachineUnavailable("This computer's graphics are not available for Mac OS X.")
            spec["egl_render_node"] = osx_graphics.host_gl()["render_node"]
            spec["shader_cache"] = str(paths.data / "cache" / "mesa-osx")
    return spec
