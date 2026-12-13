"""Optional factory-copy preparation for After Dark 4.94 on Mac OS 9."""

import hashlib
import struct

from . import hfsplus, prep


# Deluxe v11, SuperDeluxe v8 and Mega Deluxe v7. Comparing clean shutdowns
# before and after using the panel's Off switch identified this byte in ADpr.
# Match the entire resource fork including the map and module selections.
_SWITCH = 17
_FACTORY_ON = {
    "08b6efc53d56e71cbb0ce13f2bee8b36b6205811f16c06bae49227c75fbff5c1",
    "852d3e865f7c3367f5452960e50ed661c67446f1661a5a288243a4b95ffad8f6",
}


def _switch_offset(fork: bytes) -> int:
    try:
        matches = [(name, start, data) for kind, rid, name, start, data
                   in hfsplus.parse_resource_fork(fork) if (kind, rid) == ("ADpr", 128)]
    except (struct.error, IndexError, hfsplus.HFSError) as exc:
        raise prep.PrepError("Invalid After Dark resource fork") from exc
    if len(matches) != 1:
        raise prep.PrepError("Expected a single ADpr 128 preference")
    name, start, data = matches[0]
    if name != "AD 3.0 Preferences" or len(data) != 124 or data[_SWITCH] not in (0, 1):
        raise prep.PrepError("Unexpected After Dark preference layout")
    pos = start + _SWITCH
    enabled = fork[:pos] + b"\x01" + fork[pos + 1:]
    if hashlib.sha256(enabled).hexdigest() not in _FACTORY_ON:
        raise prep.PrepError("Unrecognized After Dark settings, leaving preferences unchanged")
    return pos


def prepare(image: str, *, off: bool = False) -> dict:
    """Inspect a stopped raw factory copy. Only an explicit off=True may write."""
    with hfsplus.Volume(image, writable=off) as vol:
        if not vol.clean:
            raise prep.PrepError("After Dark preparation requires a clean, stopped volume")
        system = prep._system_folder(vol)
        panel = vol.lookup(system + ["Control Panels", "After Dark 4.94"])
        prefs = vol.lookup(system + ["Preferences", "After Dark Preferences", "Preferences"])
        if not panel.is_file or panel.type_creator != (b"cdev", b"ADr3"):
            raise prep.PrepError("Unrecognized After Dark control panel")
        if not prefs.is_file or prefs.type_creator != (b"pref", b"ADr3"):
            raise prep.PrepError("Unrecognized After Dark preferences")
        if prefs.fork("rsrc").logical_size > 65536:
            raise prep.PrepError("Unexpected After Dark resource fork size")
        fork = vol.read_fork(prefs, "rsrc")
        pos = _switch_offset(fork)
        changed = off and bool(fork[pos])
        if changed:
            vol.write_fork_in_place(prefs, "rsrc", pos, b"\x00")
            vol.flush()
            if vol.read_fork(prefs, "rsrc") != fork[:pos] + b"\x00" + fork[pos + 1:]:
                raise prep.PrepError("After Dark verification failed, discard this working copy")
        return {"after_dark": "off" if off or not fork[pos] else "on", "changed": changed}
