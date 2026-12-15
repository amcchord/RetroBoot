"""Prepare two known Power Mac 7500 factory downloads before registration.

The caller verifies the catalog ID and archive digest. Existing machines,
recovery and uploaded media do not use this path.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import hfs, hfsplus, prep68k

_PREFS = ["System Folder", "Preferences"]
_ENERGY = "Energy Saver Preferences"


def _supported(version: str) -> bool:
    if not shutil.which("fsck.hfs") or not shutil.which("losetup"):
        return False
    if version == "7.6.1":
        return True  # bitmap repair only, no kernel HFS mount required
    if not shutil.which("modprobe"):
        return False
    if "hfs" in Path("/proc/filesystems").read_text().split():
        return True
    return subprocess.run(["modprobe", "-n", "-q", "hfs"], capture_output=True).returncode == 0


def _energy_defaults(vol: hfs.Volume, index: dict) -> bytes:
    """Use the guest's own desktop defaults, leaving its Energy Saver controls installed."""
    if prep68k._find(vol, index, _PREFS + [_ENERGY]) is not None:
        raise prep68k.PrepError("Energy Saver preferences already exist")
    check = vol.lookup([prep68k.SHUTDOWN_CHECK], index)
    if (not check.is_file or check.type_creator != (b"pref", b"MACS")
            or check.fork("data").logical_size or check.fork("rsrc").logical_size):
        raise prep68k.PrepError("Unexpected Shutdown Check file")
    ext = vol.lookup(["System Folder", "Extensions", "Energy Saver Extension"], index)
    if not ext.is_file or ext.type_creator != (b"INIT", b"wnke") or ext.fork("rsrc").logical_size > 65536:
        raise prep68k.PrepError("Unexpected Energy Saver extension")
    resources = hfsplus.parse_resource_fork(vol.read_fork(ext, "rsrc"))
    sizes = {("STR ", -16397): 231, ("wnkl", 300): 122}
    defaults = [(kind, rid, name, data) for kind, rid, name, _, data in resources if (kind, rid) in sizes]
    if (len(defaults) != len(sizes)
            or {(kind, rid): len(data) for kind, rid, _, data in defaults} != sizes):
        raise prep68k.PrepError("Unexpected Energy Saver resources")
    return hfsplus.build_resource_fork(defaults)


def prepare(image: str, version: str) -> bool:
    """Return False before writing if HFS tools are unavailable. Failures discard staging."""
    if version not in ("7.6.1", "8.1"):
        raise prep68k.PrepError("Unexpected Power Mac download")
    if not _supported(version):
        return False
    with hfs.Volume(image) as vol:
        index = vol.index()
        if prep68k.os_version(vol, index, prep68k._system_folder(vol, index)) != version:
            raise prep68k.PrepError("Unexpected Power Mac system version")
        prefs = _energy_defaults(vol, index) if version == "8.1" else None

    # 7.6.1 has orphaned allocation blocks. 8.1 arrived with a stale
    # Shutdown Check file. Never remove it before a successful disk check.
    if not prep68k.fsck(image, repair=True)[0]:
        raise prep68k.PrepError("Power Mac disk repair failed")
    if prefs is not None:
        if prep68k.remove_shutdown_check(image) != "removed":
            raise prep68k.PrepError("Could not remove the factory shutdown marker")
        prep68k._write_file(image, _PREFS, _ENERGY, prefs, b"espfdmes" + bytes(8), replace=False)
    if not prep68k.fsck(image, repair=False)[0]:
        raise prep68k.PrepError("Power Mac disk verification failed")
    with hfs.Volume(image) as vol:
        if not vol.clean:
            raise prep68k.PrepError("Power Mac disk was not cleanly unmounted")
        if prefs is not None:
            index = vol.index()
            file = vol.lookup(_PREFS + [_ENERGY], index)
            if (vol.read_fork(file, "rsrc") != prefs
                    or prep68k._find(vol, index, [prep68k.SHUTDOWN_CHECK]) is not None):
                raise prep68k.PrepError("Power Mac first-start verification failed")
    return True
