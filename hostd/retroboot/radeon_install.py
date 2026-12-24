"""Add panel timings to a newly extracted Windows PC before registration.

Only the five digest-pinned 7.7.0 archives have this driver layout, DAL
profile and first-boot registry importer. Never open an installed disk here.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import pwd
import stat
import struct
import subprocess

from . import radeon_modes as modes
from .display import PIXEL_SCALES, guest_geometry, scaled_guest_size

ARCHIVES = {
    "win-98-deluxe-v10": "25c3d27b79780611bd12c2e09e6cd4f849e883ae8b66c39fbc84d5d80ef46022",
    "win-98-mega-deluxe-v6": "033eedf5bfdab8d16a33d214bd3e621cfdf2177d9addb608982c19386c1cb77a",
    "win-98-base-v5": "0052b95974741d08ad212717c6b24eedc634f647f75fd3b8732d4a1c1c55bdac",
    "win-95-deluxe-v6": "eee48cf24e8da77e3f74c98cb706b0a12a7f73758e177de34a9ad5ef2d582139",
    "win-95-base-v5": "9f1f714e136a13b628dfb30ba04ceb0eba72bec5c6cdee0a595304c0a698e876"
}
# Timing-table offsets and factory adapter numbers are specific to these
# files. The 95 driver uses an adjacent list on its stack. The 98 list
# already occupies its own allocation in the NE automatic data segment.
DRIVER = "::/WINDOWS/SYSTEM/ATI2I9AG.DLL"
OPENGL = "::/WINDOWS/SYSTEM/ATIO9XXX.DLL"
# The factory 9031 and 9165 libraries already have a 2560-pixel format
# query limit. Only the verified editions share these offsets and digests.
OPENGL_PROFILES = {
    "95": (0x16094D, "35556e59676183106df519715c8f5e0323d25593f2fff4206be3ae1b2410f3ee"),
    "98": (0xDBB4B, "e42a183a34d2415a8811841bd3c5479b3b6a8b2acb29f9660c0a5b688be87d38"),
}
PROFILES = {
    "95": ("952edf6b5dea5a0c376b40de61df0728ef0b2e2c68df4af06c7d67efbba87b8b",
           "0f447dabdf28630db7533a468ccbf77351eb365378f79dfb7e16fe62d0297728",
           0xAEED8, "0002", "::/RBATI.REG"),
    "98": ("b037641afdffecf27532732b2c349bd665648bb4f95603dc0f82c0df37ea8cd2",
           "cbf551f7186edea5be3548226166279072faa000692d9c1ef8ce4871f8bfa7df",
           0xF1A58, "0001", "::/RBQA/PRE.REG"),
}
STOCK = modes.MODES + modes.SCALED_MODES + modes.EXTRA_GRIDS
DAL = tuple(size for size in STOCK if size not in modes.NATIVE_LIMITED)
# Use up to thirteen pairs in the ninth registry block, including the five existing sizes.
SPARE = 8


def panel_timings(width, height):
    """Prioritize every scale on the actual output, then its rotation."""
    if any(type(x) is not int or not 1 <= x <= 65535 for x in (width, height)):
        return ()
    extra = []
    for panel in ((width, height), (height, width)):
        for scale in ("auto", *PIXEL_SCALES):
            target = None
            if scale != "auto":
                if panel[0] % scale == 0 and panel[1] % scale == 0:
                    target = panel[0] // scale, panel[1] // scale
                else:
                    target = scaled_guest_size(*panel, scale)
            if not target or not modes.panel_size(*target):
                target = guest_geometry({"mode": panel}, "auto", scale, "winpc")
            if target not in STOCK and target not in modes.STANDARD and target not in extra:
                extra.append(target)
    if len(extra) > SPARE or (len(extra) >= 6 and modes.panel_size(width, height)):
        # Exact scales can supersede rounded sizes from Automatic and
        # from fallback scales. Keep every size either orientation uses.
        initial = tuple(extra)
        used = {
            guest_geometry({"mode": output}, "auto", scale, "winpc", panel_modes=initial)
            for output in ((width, height), (height, width)) for scale in ("auto", *PIXEL_SCALES)
        }
        extra = [size for size in initial if size in used]
    return tuple(extra[:SPARE])


def _capacity(data, windows, slots):
    """Extend only the DAL list. Keep all existing mode records."""
    out = bytearray(data)
    old = modes.COMBINED_SLOTS
    new = old + slots
    if windows == "98":
        minimum = 0x80 + 0x40 + 79 * 8 + 6
        base = 0xE104 + 8
        if data[0x489C2] != old or struct.unpack_from("<H", data, minimum)[0] != base + old * 8:
            raise ValueError("Unexpected Windows 98 DAL capacity")
        struct.pack_into("<H", out, minimum, base + new * 8)
        out[0x489C2] = new
    else:
        # The 93-entry layout left 19 records in the empty large-desktop
        # list. Extend the custom list down towards it, including its header.
        for offset, before, after in ((0x3E267, old, new), (0x3E2A8, old, new),
                                      (0x3E2F0, 19, 19 - slots)):
            if struct.unpack_from("<H", data, offset)[0] != before * 8:
                raise ValueError("Unexpected Windows 95 DAL capacity")
            struct.pack_into("<H", out, offset, after * 8)
        for i, count in enumerate((3, 2, 3, 6, 8)):
            displacement = -0x3E8 - 21 * 8 - i * 2
            refs = [pos for pos in range(0x3E14E, 0x3EBED - 1)
                    if struct.unpack_from("<h", data, pos)[0] == displacement]
            if len(refs) != count:
                raise ValueError("Unexpected Windows 95 mode references")
            for pos in refs:
                struct.pack_into("<h", out, pos, displacement - slots * 8)
    return bytes(out)


def prepare_files(windows, driver, autoexec, extra):
    driver_sha, startup_sha, table, adapter, _ = PROFILES[windows]
    if (hashlib.sha256(driver).hexdigest() != driver_sha
            or hashlib.sha256(autoexec).hexdigest() != startup_sha):
        raise ValueError("Unexpected factory Windows display files")
    if (not 0 < len(extra) <= SPARE or len(set(extra)) != len(extra)
            or set(extra).intersection(STOCK + modes.STANDARD)):
        raise ValueError("Expected distinct additional panel sizes")
    count, flags = modes.PROFILES[windows]
    if windows == "95" and len(extra) >= 6:
        # Extend the verified 9031 slice backwards only when needed.
        # The extra 90 and 100 Hz entries precede the usual 165 records. Keep
        # the existing terminator, lower rates and all desktop sizes.
        prefix = [(720, 576, rate) for rate in (59, 60, 75, 100)]
        if len(extra) >= 7:
            prefix.insert(0, (720, 480, 100))
        if len(extra) == 8:
            prefix.insert(0, (720, 480, 90))
        preceding = len(prefix) + 3  # 800 × 480 and two 800 × 600 timings
        table -= preceding * modes.TIMING.size
        count += preceding
        for i, (w, h, rate) in enumerate(prefix):
            pos = table + i * modes.TIMING.size + modes.KEY_OFFSET
            if modes.KEY.unpack_from(driver, pos) != (w, h, 0, rate):
                raise ValueError("Unexpected Windows 95 refresh timings")
    data = modes.insert_timings(driver, table, count, flags, extra, 75, panel=True)
    data = _capacity(data, windows, len(extra))
    # Values 1 to 8 each contain 11 entries. Preserve all five existing
    # entries in value 9, which must agree in both registry trees.
    display = rf"HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\Display\{adapter}"
    ati = rf"HKEY_LOCAL_MACHINE\Software\ATI Technologies\Driver\{adapter}"
    tail = DAL[88:] + tuple(extra)
    bcd = b"".join(bytes.fromhex(f"{w:04d}{h:04d}00000060") for w, h in tail)
    lines = ["REGEDIT4", ""]
    for key in (ati + r"\DAL", display + r"\INFO\INFO\DAL"):
        lines.extend([f"[{key}]", f'"DALNonStandardModesBCD9"=hex:{bcd.hex(",")}', ""])
    for depth in (8, 16, 32):
        for w, h in extra:
            lines.extend([rf"[{display}\MODES\{depth}\{w},{h}]", '@="60"', ""])
    return data, ("\r\n".join(lines) + "\r\n").encode("ascii")


def _large_opengl(windows, data):
    """Raise only the initial pixel format query limit of the verified ICD."""
    offset, digest = OPENGL_PROFILES[windows]
    if (hashlib.sha256(data).hexdigest() != digest or
            struct.unpack_from("<I", data, offset)[0] != 2560):
        raise ValueError(f"Unexpected Windows {windows} Radeon OpenGL driver")
    updated = bytearray(data)
    struct.pack_into("<I", updated, offset, 3840)
    return bytes(updated)


def _write_files(fat, windows, extra):
    pending = PROFILES[windows][-1]
    # mcopy's skip-on-conflict protects an existing registry import. Only
    # the current unregistered staging directory is discarded on failure.
    driver, reg = prepare_files(windows, fat("mtype", DRIVER), fat("mtype", "::/AUTOEXEC.BAT"), extra)
    icd = None
    if modes.large_gl_mode(extra):
        icd = _large_opengl(windows, fat("mtype", OPENGL))
    if windows == "98":
        # The game editions normally center the Plus! bitmap on first boot.
        # That step skips a pending PRE.REG. Include the same setting here
        # so Windows never tries to stretch the bitmap across a 4K desktop.
        from .winpc_defaults import BITMAP, CENTER, PLUS98, stretched_wallpaper
        if stretched_wallpaper(fat("mtype", "::/WINDOWS/WIN.INI")):
            if hashlib.sha256(fat("mtype", BITMAP)).hexdigest() != PLUS98:
                raise ValueError("Unexpected Windows desktop bitmap")
            reg += CENTER
    fat("mcopy", "-Ds", "-", pending, data=reg)
    if fat("mtype", pending) != reg:
        raise ValueError("Could not stage Windows panel settings")
    fat("mcopy", "-Do", "-", DRIVER, data=driver)
    if fat("mtype", DRIVER) != driver:
        raise ValueError("Could not verify Windows panel timings")
    if icd is not None:
        fat("mcopy", "-Do", "-", OPENGL, data=icd)
        if fat("mtype", OPENGL) != icd:
            raise ValueError("Could not verify Windows OpenGL driver")


def _install(path: Path, user: str, windows: str, extra):
    from .guestprep import _fat_partition_range

    part = _fat_partition_range(path)
    with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), "r+b") as disk:
        fd = disk.fileno()
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not part
                or part[0] != 1048576 or sum(part) > info.st_size):
            raise ValueError("Expected a private copy of the factory Windows disk")
        opts = {}
        if os.geteuid() == 0:
            account = pwd.getpwnam(user)
            if not account.pw_uid or not account.pw_gid:
                raise ValueError("Windows disk preparation needs an unprivileged account")
            opts = dict(user=account.pw_uid, group=account.pw_gid, extra_groups=[])

        def fat(tool, *args, data=None):
            result = subprocess.run(
                [tool, "-i", f"/proc/self/fd/{fd}@@{part[0]}", *args], pass_fds=(fd,),
                input=data if data is not None else b"", timeout=10, check=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "MTOOLSRC": "/dev/null"}, **opts)
            return result.stdout

        try:
            if opts:
                os.fchown(fd, -1, account.pw_gid)
                os.fchmod(fd, stat.S_IMODE(info.st_mode) | 0o060)
            _write_files(fat, windows, extra)
        finally:
            if opts:
                os.fchown(fd, -1, info.st_gid)
                os.fchmod(fd, stat.S_IMODE(info.st_mode))


def panel_defaults(app, source):
    """Return an import hook only when a trusted new download needs extra timings."""
    if platform.machine().lower() not in ("x86_64", "amd64"):
        return None
    digest = source.get("archive_sha256")
    if source.get("type") == "catalog":
        template = source.get("template_id")
    elif source.get("type") == "usb":
        # Both USB install paths verify the sidecar before extraction.
        # Do not rely on the archive's name or a guest-supplied identifier.
        template = next((key for key, value in ARCHIVES.items() if value == digest), None)
    else:
        return None
    if not isinstance(template, str) or template not in ARCHIVES or digest != ARCHIVES[template]:
        return None
    display = getattr(getattr(app, "presenter", None), "display", None)
    mode = display.get("mode") if isinstance(display, dict) else None
    if not isinstance(mode, (tuple, list)) or len(mode) < 2:
        return None
    windows = template.split("-")[1]
    extra = panel_timings(*mode[:2])
    if not extra:
        return None
    user = getattr(getattr(app, "cfg", None), "run_as_user", "rbguest")

    def prepare(path):
        _install(path, user, windows, extra)
        return modes.PreparedPanel(extra, modes.large_gl_mode(extra))

    return prepare
