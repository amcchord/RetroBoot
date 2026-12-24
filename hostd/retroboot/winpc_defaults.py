"""Set up game and desktop defaults on clean, stopped Windows catalog disks."""
from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess

from .guestprep import _fat_partition_range
from .qmp import QMPError

EXE = "05e4a11643ec7055b1c811531a73c5b4f5c67c463612f3e4910e557301c3179f"
MENU = "::/WINDOWS/STARTM~1/PROGRAMS/GAMES/"
# Only replace the exact shortcuts shipped with the game. Use the same disk's
# ordinary Windows DOS box settings, never import a PIF from another machine.
SHORTCUTS = {
    "95": ("53da20f9fb13f079ed8c84d94b67c3946d58a46b06f4ce84321d43c878a211a7",
           "ac5983f2812bb4f2360e93444d19f9177c5f5178f8b8ec495ffb1d15108ba6ad"),
    "98": ("807c520fd0313e2d157ac0f348fc5bc1496d2a6dc9da682a439ad72a7a1ef5f5",
           "11a469437dcab83b4fc46f336a2ca001723b10222dc4a9cf9c724e934c44db5c"),
}
VBMOUSE = "eb34c5fc0a215d310bd486cfd63dd747df63481db0bbb18635b57e67585b8c91"
# USB imports have the verified archive digest, but no catalog template ID.
ARCHIVES = {
    "c3f73c06c277adce35a49a388691a576f7383e40d93d20bcadf29461562af581": "311",
    "94b734c86746b4d47edfef8a28a50de86431a9bb15004cd4d8403b4a5dca8d54": "311",
    "d8059003bae4cb05db5e837616a09f4eed518d22a2f801c4d9eb146d7562842e": "95",
    "2ef3fd03a2b1e7811319cc9112b094e8f48a81b438365881af2b7b3a22e8a00b": "98",
    "be6225b53ac7678318991f28a2d949d236051e69ebe485d2524d36d98e13ce54": "98",
}


def _defaults(profile: str) -> bytes:
    # VGA doubles both axes to 640x480. The DOS drivers use different motion units.
    rate = {"311": b"0.16", "95": b"0.16", "98": b"0.32"}[profile]
    return (b"GRAPHICS_MODE=320x240\r\nPOINTER=mouse\r\n"
            b"MOUSE_RATE=" + rate + b"\r\nBIOS_KEYBOARD=On\r\n")


def profile_for(machine) -> str | None:
    source = (getattr(machine, "meta", None) or {}).get("source") or {}
    if not isinstance(source, dict):
        return None
    known = ARCHIVES.get(str(source.get("archive_sha256")))
    if known and getattr(machine, "guest_os", None) == "win" + known:
        return known
    if source.get("type") != "catalog" or source.get("catalog") not in ("internet", "lab", None):
        return None
    match = re.fullmatch(r"win-(311|95|98)-(?:mega-)?deluxe-v[1-9]\d*", str(source.get("template_id")))
    if match and getattr(machine, "guest_os", None) == "win" + match[1]:
        return match[1]
    return None


def _shortcut(profile: str, template: bytes) -> bytes:
    data = bytearray(template)
    # Standard PIF fields and Windows VMM 4.0 icon path in these pinned files.
    for pos, value in ((2, b"Scorched Earth".ljust(30)),
                       (36, b"C:\\GAMES\\SCORCH\\RBSTART.BAT\0"),
                       (101, b"C:\\GAMES\\SCORCH\0"),
                       (627, b"C:\\GAMES\\SCORCH\\SCORCH.ICO\0")):
        data[pos:pos + len(value)] = value
    # Windows 98's DOS box has a mouse. Windows 95 needs real DOS and
    # its own driver. Keep the Windows 95 prompt to save any open work.
    data[432] |= 4  # Clear “Suggest MS-DOS mode as necessary”.
    if profile == "95":
        data[431] |= 0x80  # Run in MS-DOS mode.
    else:
        data[99] |= 0x10  # Close the Windows 98 DOS window on exit.
    data[1] = -sum(data[2:369]) % 256
    return bytes(data)


def _launcher(profile: str) -> bytes:
    if profile == "98":
        # The emulated serial port writes only to this session's guest log.
        return (b"@ECHO OFF\r\nC:\r\nCD \\GAMES\\SCORCH\r\nECHO RBSCORCH1>COM1\r\n"
                b"SCORCH.EXE\r\nECHO RBSCORCH0>COM1\r\nEXIT\r\n")
    driver = b"C:\\DRIVERS\\VBMOUSE\\VBMOUSE.EXE\r\n" if profile == "95" else b""
    return b"@ECHO OFF\r\nC:\r\nCD \\GAMES\\SCORCH\r\n" + driver + b"SCORCH.EXE\r\nEXIT\r\n"


async def _route_buttons(qmp, playing: bool) -> None:
    # The Windows 98 DOS box sees USB tablet motion but drops its buttons.
    # QEMU still dispatches absolute motion to the tablet with PS/2 selected.
    mice = await qmp.execute("query-mice")
    before, after = "QEMU HID Tablet", "QEMU PS/2 Mouse"
    if not playing:
        before, after = after, before
    targets = [m["index"] for m in mice if m["name"] == after]
    if (len(targets) == 1 and type(targets[0]) is int
            and any(m["current"] and m["name"] == before for m in mice)):
        await qmp.hmp(f"mouse_set {targets[0]}")


async def watch_buttons(qmp, serial_log: Path) -> None:
    """Follow the game's two fixed markers. Never interpret guest commands."""
    try:
        # The launcher rotates this file before starting the emulator. A
        # reattached supervisor can also recover the last complete marker.
        fd = os.open(serial_log, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as serial:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return
            offset = 0
            while not qmp.closed.is_set():
                end = os.fstat(serial.fileno()).st_size
                if end != offset:
                    # Bound reads even for a noisy serial port. Include a
                    # preceding line in case a marker arrived in two writes.
                    start = max(0, end - 4096, min(end, offset) - 32)
                    chunk = os.pread(fd, end - start, start)
                    markers = [m for m in re.finditer(rb"(?m)^RBSCORCH([01])\r?\n", chunk)
                               if m.end() + start > offset]
                    if markers:
                        await _route_buttons(qmp, markers[-1][1] == b"1")
                    offset = end
                await asyncio.sleep(0.4)
    except (QMPError, OSError, asyncio.TimeoutError):
        return


# Both Windows 98 game editions use this Plus! bitmap and a one-shot
# registry import at startup. Never edit a running registry or replace a
# user's startup script, wallpaper, or pending registry changes.
BITMAP = "::/WINDOWS/PLUS98~1.BMP"
PLUS98 = "1ea260dd1a3296b6f67b2aacf5aaf47dafcbefd1e48d74e8a629a13b14c080a8"
AUTOEXEC = "cbf551f7186edea5be3548226166279072faa000692d9c1ef8ce4871f8bfa7df"
PRESET = "afe8476954e6fa2e44a7e74aa95c17621201ffee209a18340767baf6eafdf9ac"
CENTER = b'\r\n[HKEY_USERS\\.Default\\Control Panel\\Desktop]\r\n"WallpaperStyle"="0"\r\n\r\n'


def stretched_wallpaper(ini):
    settings = {b"wallpaper=c:\\windows\\plus98~1.bmp", b"tilewallpaper=0", b"wallpaperstyle=2"}
    return settings.issubset((ini or b"").lower().splitlines())


async def _center_wallpaper(fat):
    async def read(path):
        return await fat("mtype", path)

    pending = "::/RBQA/PRE.REG"
    backup = "::/RBQA/RBWALL.OLD"
    staged = "::/RBQA/RBWALL.REG"
    previous = await read(backup)
    if previous is not None:
        # A retained original is also the one-time marker. Recover a move
        # interrupted before the updated import reached PRE.REG.
        if (hashlib.sha256(previous).hexdigest() == PRESET and
                await read(staged) == previous + CENTER and await read(pending) is None):
            await fat("mmove", "-D", "s", staged, pending)
        return
    preset = await read(pending)
    if preset is not None and hashlib.sha256(preset).hexdigest() != PRESET:
        return
    if hashlib.sha256(await read("::/AUTOEXEC.BAT") or b"").hexdigest() != AUTOEXEC:
        return
    if not stretched_wallpaper(await read("::/WINDOWS/WIN.INI")):
        return
    user = await read("::/WINDOWS/USER.DAT") or b""
    start = user.find(b"WallpaperC:\\WINDOWS\\Plus98_Wallpaper.bmp")
    if start < 0 or not re.search(rb"TileWallpaper0.*WallpaperStyle2", user[start:start+192], re.S):
        return
    if hashlib.sha256(await read(BITMAP) or b"").hexdigest() != PLUS98:
        return

    data = (preset or b"REGEDIT4\r\n") + CENTER
    if await read(staged) is None:
        await fat("mcopy", "-D", "s", "-", staged, data=data)
    if await read(staged) != data:
        return
    if preset is not None:
        await fat("mmove", "-D", "s", pending, backup)
        if await read(backup) != preset:
            return
    try:
        await fat("mmove", "-D", "s", staged, pending)
    finally:
        if preset is not None and await read(pending) is None:
            await fat("mmove", "-D", "s", backup, pending)
    if preset is None and await read(pending) == data:
        await fat("mcopy", "-D", "s", "-", backup, data=b"No previous PRE.REG\r\n")


# The Windows 95 ATI tray utility displays a blocking error when the guest
# uses its VESA driver. Keep its Run entry and the display drivers intact.
ATI_TRAY = "::/WINDOWS/SYSTEM/ATIPTAXX.EXE"
ATI_SAVED = "::/WINDOWS/SYSTEM/RBATIPTA.OLD"
ATI_TRAY_SHA = "84f85d251e35920f30b796744d37c4fa2f6584875f8951be27abed16d9492706"


def _tray_setting(machine) -> bool | None:
    """Only Windows 95 downloads with the Radeon driver need the utility."""
    if getattr(machine, "guest_os", None) != "win95":
        return None
    from . import winpc

    source = (getattr(machine, "meta", None) or {}).get("source")
    if not isinstance(source, dict) or source.get("type") not in ("catalog", "usb"):
        return None
    return winpc.radeon_selected(machine) if winpc.radeon_prepared(machine) else None


async def _listing(fat, path):
    # mtype can concatenate a directory's contents and mmove can move a
    # file into a directory. Check the actual names, including hidden files.
    return await fat("mdir", "-a", "-b", "-f", path)


async def _verified_file(fat, path, digest):
    listing = await _listing(fat, path)
    if (listing or b"").upper().splitlines() != [path.encode("ascii")]:
        return None
    data = await fat("mtype", path)
    return data if hashlib.sha256(data or b"").hexdigest() == digest else None


async def _ati_tray(fat, enabled):
    src, dst = (ATI_SAVED, ATI_TRAY) if enabled else (ATI_TRAY, ATI_SAVED)
    if await _listing(fat, dst) is not None:
        return
    data = await _verified_file(fat, src, ATI_TRAY_SHA)
    if data is None:
        return
    await fat("mmove", "-D", "s", src, dst)
    if await fat("mtype", dst) != data:
        raise OSError("Could not verify the Windows 95 ATI tray utility")


SYSTEM_INI = "::/WINDOWS/SYSTEM.INI"
MOUSE_BACKUP = "::/WINDOWS/RBMS95.OLD"
MOUSE_STAGED = "::/WINDOWS/RBMS95.INI"
QEMOUSE = "::/WINDOWS/SYSTEM/QEMOUSE.DRV"
BASE_INI_SHA = "b29bd7053a03b98413e25121f05ea1865d1b7d87ae4a7b15ca38153a21ca30e2"
QEMOUSE_SHA = "049b0cc00ba812c00fcf5c7b68e1676c827a3c7d3551bb248e280d18ce4d46b9"


async def _mouse95(fat):
    """Restore the missing mouse driver line on the stock Windows 95 Base disk."""
    # Keep the original as a backup and a one-time marker. If interrupted
    # between renames, accept only our verified original and prepared file.
    backup = await _listing(fat, MOUSE_BACKUP) is not None
    if backup and await _listing(fat, SYSTEM_INI) is not None:
        return
    original = await _verified_file(fat, MOUSE_BACKUP if backup else SYSTEM_INI, BASE_INI_SHA)
    if original is None or await _verified_file(fat, QEMOUSE, QEMOUSE_SHA) is None:
        return
    display = b"display.drv=pnpdrvr.drv\r\n"
    updated = original.replace(display, display + b"mouse.drv=qemouse.drv\r\n", 1)
    if not backup and await _listing(fat, MOUSE_STAGED) is None:
        await fat("mcopy", "-D", "s", "-", MOUSE_STAGED, data=updated)
    if await _verified_file(fat, MOUSE_STAGED, hashlib.sha256(updated).hexdigest()) != updated:
        return
    try:
        if not backup:
            await fat("mmove", "-D", "s", SYSTEM_INI, MOUSE_BACKUP)
            if await fat("mtype", MOUSE_BACKUP) != original:
                return
        await fat("mmove", "-D", "s", MOUSE_STAGED, SYSTEM_INI)
    finally:
        if await _listing(fat, SYSTEM_INI) is None:
            await fat("mmove", "-D", "s", MOUSE_BACKUP, SYSTEM_INI)


async def _apply(profile, fat, *, ati_tray=None):
    if ati_tray is not None:
        await _ati_tray(fat, ati_tray)
        await _mouse95(fat)
    if profile:
        await _game(profile, fat)
    if profile == "98":
        await _center_wallpaper(fat)


async def _game(profile, fat):
    base = "::/GAMES/" + ("DOS/" if profile == "311" else "") + "SCORCH/"

    async def read(path):
        return await fat("mtype", path)

    async def put(path, data):
        # Skip name conflicts, including a user's hidden or zero-length file.
        if await read(path) is None:
            await fat("mcopy", "-D", "s", "-", path, data=data)
        return await read(path) == data

    cfg = base + "SCORCH.CFG"
    if await read(cfg) is None:
        if hashlib.sha256(await read(base + "SCORCH.EXE") or b"").hexdigest() != EXE:
            return
        if not await put(cfg, _defaults(profile)):
            return
    if profile == "311":
        return
    menu = MENU + ("CLASSI~1/" if profile == "98" else "")
    shortcut = menu + "Scorched Earth.pif"
    backup = base + "RBORIG.PIF"
    old = await read(shortcut)
    old_sha, template_sha = SHORTCUTS[profile]
    tmp = base + "RBNEW.PIF"
    if old is None:
        # Recover a factory shortcut if power failed between the two moves.
        # A manually deleted shortcut has no pending file to install.
        if (await read(tmp) is not None and
                hashlib.sha256(await read(backup) or b"").hexdigest() == old_sha):
            await fat("mmove", "-D", "s", backup, shortcut)
            old = await read(shortcut)
    if hashlib.sha256(old or b"").hexdigest() != old_sha or await read(backup) is not None:
        return
    template = await read(menu + "Commander Keen 4.pif")
    if hashlib.sha256(template or b"").hexdigest() != template_sha:
        return
    if hashlib.sha256(await read(base + "SCORCH.EXE") or b"").hexdigest() != EXE:
        return
    if profile == "95":
        driver = await read("::/DRIVERS/VBMOUSE/VBMOUSE.EXE")
        if hashlib.sha256(driver or b"").hexdigest() != VBMOUSE:
            return
    if not await put(base + "RBSTART.BAT", _launcher(profile)):
        return
    if not await put(tmp, _shortcut(profile, template)):
        return
    await fat("mmove", "-D", "s", shortcut, backup)
    if await read(backup) != old:
        return
    try:
        await fat("mmove", "-D", "s", tmp, shortcut)
    finally:
        if await read(shortcut) is None:
            await fat("mmove", "-D", "s", backup, shortcut)


async def prepare(machine, user: str | None):
    profile = profile_for(machine)
    ati_tray = _tray_setting(machine)
    if not profile and ati_tray is None:
        return
    path = Path(machine.disk)
    part = _fat_partition_range(path)
    if not part or part[0] != (32256 if profile == "311" else 1048576):
        return
    with open(os.open(path, os.O_RDWR | os.O_NOFOLLOW), "rb+") as disk:
        fd = disk.fileno()
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or sum(part) > info.st_size:
            return
        boot = os.pread(fd, 512, part[0])
        if (boot[510:] != b"\x55\xaa" or boot[11:13] != b"\0\x02" or
                (boot[54:62] != b"FAT16   " if profile == "311" else boot[82:90] != b"FAT32   ")):
            return
        reserved = int.from_bytes(boot[14:16], "little")
        # FAT entry 1 carries the clean-shutdown and disk-error bits.
        fat_head = os.pread(fd, 8, part[0] + reserved * 512)
        if (len(fat_head) != 8 or not reserved or
                (fat_head[3] & 0xc0 != 0xc0 if profile == "311" else fat_head[7] & 0x0c != 0x0c)):
            return
        # Only the inherited file descriptor grants access through private
        # parent directories. Drop privileges before parsing any FAT contents.
        options = {}
        restore_gid = False
        restore_mode = False
        if os.geteuid() == 0:
            if not user:
                return
            pw = pwd.getpwnam(user)
            if not pw.pw_uid or not pw.pw_gid:
                return
            options = dict(user=pw.pw_uid, group=pw.pw_gid, extra_groups=[])
            if info.st_gid != pw.pw_gid:
                restore_gid = True

        async def fat(tool, *args, data=None):
            p = await asyncio.create_subprocess_exec(
                tool, "-i", f"/proc/self/fd/{fd}@@{part[0]}", *args, pass_fds=(fd,),
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "MTOOLSRC": "/dev/null"},
                stdin=subprocess.PIPE if data else subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, **options)
            try:
                if data:
                    p.stdin.write(data)
                    p.stdin.close()
                limit = 2359350 if args == (BITMAP,) else 512 * 1024
                out = bytearray()
                while block := await p.stdout.read(65536):
                    out.extend(block)
                    if len(out) > limit:
                        raise ValueError("Unexpected Windows file size")
                rc = await p.wait()
                if rc and tool not in ("mtype", "mdir"):
                    raise OSError("Could not stage Windows settings")
                return bytes(out) if not rc else None
            finally:
                if p.returncode is None:
                    p.kill()
                    await p.communicate()
        try:
            if restore_gid:
                os.fchown(fd, -1, pw.pw_gid)
            if options and (info.st_mode & 0o060) != 0o060:
                os.fchmod(fd, stat.S_IMODE(info.st_mode) | 0o060)
                restore_mode = True
            await asyncio.wait_for(_apply(profile, fat, ati_tray=ati_tray), timeout=6)
        finally:
            if restore_mode:
                os.fchmod(fd, stat.S_IMODE(info.st_mode))
            if restore_gid:
                os.fchown(fd, -1, info.st_gid)
