"""Install the Radeon timings and resize helper on a new private Win9x disk.

Use a pinned, offline image that already contains the matching ATI driver.
Keep the input and any published images intact.
"""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from prepare import PROFILES, SCALED_SLOTS, add_modes, driver_modes, mode_option, registry

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from win98.dma.stage import AUTOEXEC_SHA, PRE_REG
from win98.mega.build import PROGRAMS, link, sha

DRIVER = "/WINDOWS/SYSTEM/ATI2I9AG.DLL"
OPENGL = "/WINDOWS/SYSTEM/ATIO9XXX.DLL"
DISPLAY_9138 = ("ati2cqag.dll", "ati2drag.drv", "ati2i9ag.dll", "ati2vxag.vxd")
HELPER = "/WINDOWS/RBDISP9X.EXE"
GAMES = PROGRAMS + "/Games"
QUAKE3 = ("+set r_glDriver opengl32 +set r_mode 6 +set com_introplayed 1 "
          "+set com_maxfps 125 +set cg_deferPlayers 0 +set s_volume 0.5")
GAME = "/Q3ADEMO/quake3.exe"
DEMO = "/Q3ADEMO/DEMOQ3/"
BOT_ARGS = ("+set r_glDriver opengl32 +set r_mode 6 +set com_introplayed 1 "
            "+set net_ip 127.0.0.1 +exec rb3bots.cfg")
# Start at the menu, keeping the user's saved r_mode. Bind local games to
# loopback so cycling player appearances is separate from online play.
LOCAL_ARGS = ("+set r_glDriver opengl32 +set com_introplayed 1 "
              "+set net_ip 127.0.0.1 +exec rb3local.cfg")
WIDE_ARGS = ("+set r_glDriver opengl32 +set com_introplayed 1 "
             "+set net_ip 127.0.0.1 +set r_mode 6 +exec rb3wide.cfg")
APPEARANCES = ("grunt", "grunt/stripe", "major", "major/daemia", "visor", "sarge")


def quake3_args(single_model):
    # A single player model avoids loading a new mesh and skins mid-match.
    # Keep the original art choices unless the image explicitly requests it.
    return QUAKE3 + (" +set cg_forceModel 1" if single_model else "")


def match_settings():
    return [
        "set cg_forceModel 0", "set cg_deferPlayers 0", "set s_volume 0.5",
        "set com_maxfps 125", "set timedemo 0", "set g_gametype 0",
        "set bot_minplayers 0", "set fraglimit 50", "set timelimit 10",
        'set activeAction "exec rb3warm.cfg"', "map q3dm7",
    ]


def warm_settings():
    # The demo loads a model on a player change. Allow game frames for each
    # change, then restore the archived player settings before admitting bots.
    warm = ["writeconfig rb3prefs.cfg", "wait"]
    for model in APPEARANCES:
        warm += ["set model " + model] + ["wait"] * 20
    warm += ["exec rb3prefs.cfg"] + ["wait"] * 20
    return warm


def demo_configs(listing, scripts):
    """Reserve only the files used by this launcher, including its runtime save."""

    names = {line.rsplit(b"/", 1)[-1].lower() for line in listing.splitlines()}
    reserved = {name.encode("ascii") for name in scripts} | {b"rb3prefs.cfg"}
    if b"pak0.pk3" not in names or names & reserved:
        raise ValueError("Expected a fresh Quake III demo installation")

    def config(lines):
        return ("\r\n".join(lines) + "\r\n").encode("ascii")

    return {DEMO + name: config(lines) for name, lines in scripts.items()}


def bot_match_files(listing):
    return demo_configs(listing, {
        "rb3bots.cfg": match_settings(),
        "rb3warm.cfg": warm_settings() + ["set bot_minplayers 4"],
    })


def local_play_scripts():
    # Quake clears activeAction when a map starts. Arm it again after
    # restoring the player so the next map works without restarting.
    arm = 'set activeAction "exec rb3load.cfg"'
    return {
        "rb3local.cfg": ["set cg_forceModel 0", "set cg_deferPlayers 0",
                         "set com_maxfps 125", "set timedemo 0", arm],
        "rb3load.cfg": warm_settings() + [arm],
    }


def local_play_files(listing, wide=None):
    scripts = local_play_scripts()
    if wide is not None:
        w, h = wide
        if not (2048 < w <= 2560 and w % 8 == 0 and 480 <= h <= 1600):
            raise ValueError("Expected a wide Radeon desktop mode")
        # The Win98 ICD needs its first context at a supported preset.
        # R_Init runs after startup commands. Yield before switching and
        # force preset 6 on every launch, even with a saved r_mode of -1.
        scripts["rb3wide.cfg"] = (["exec rb3local.cfg"] + ["wait"] * 20 +
                                  [f"set r_customwidth {w}", f"set r_customheight {h}",
                                   "set r_customaspect 1", "set r_mode -1", "vid_restart"])
    return demo_configs(listing, scripts)


def quake3_files(listing, *, single_model=False, bot_match=False, local_play=False,
                 wide=None):
    files = {GAMES + "/Quake III Arena Demo (Radeon).lnk":
             link(GAME, GAMES, arguments=quake3_args(single_model))}
    if local_play:
        files.update(local_play_files(listing, wide))
        files[GAMES + "/Quake III Local Play (Radeon).lnk"] = link(
            GAME, GAMES, arguments=WIDE_ARGS if wide is not None else LOCAL_ARGS)
    if bot_match:
        files.update(bot_match_files(listing))
        files[GAMES + "/Quake III Bot Match (Radeon).lnk"] = link(
            GAME, GAMES, arguments=BOT_ARGS)
    return files


def boot_files(windows, autoexec, reg, dma):
    if not reg.startswith(b"REGEDIT4\r\n\r\n"):
        raise ValueError("Expected Windows 9x registry data")
    if windows == "98":
        if hashlib.sha256(autoexec).hexdigest() != AUTOEXEC_SHA:
            raise ValueError("Expected the factory Windows 98 PRE.REG import")
        if dma:
            reg = PRE_REG + b"\r\n" + reg.split(b"\r\n", 2)[2]
        return {"/RBQA/PRE.REG": reg}
    if dma or not autoexec.upper().startswith(b"@ECHO OFF\r\n"):
        raise ValueError("Expected the Windows 95 factory AUTOEXEC without DMA")
    # DOS reopens the batch file between commands. Leave a guarded one-time
    # import in place instead of replacing a batch file while DOS executes it.
    pre = (b"IF EXIST C:\\RBATI.REG C:\\WINDOWS\\REGEDIT.EXE /L:C:\\WINDOWS\\SYSTEM.DAT "
           b"/R:C:\\WINDOWS\\USER.DAT C:\\RBATI.REG\r\n"
           b"IF EXIST C:\\RBATI.REG DEL C:\\RBATI.REG\r\n")
    first, rest = autoexec.split(b"\r\n", 1)
    return {"/RBATI.REG": reg, "/AUTOEXEC.BAT": first + b"\r\n" + pre + rest}


def display_files(windows, folder, expected):
    """Read only the pinned display components. Keep the installed 3D libraries."""
    if folder is None and expected is None:
        return {}
    if windows != "98" or folder is None or not expected:
        raise ValueError("Use --display-9138 and --display-sha256 together on Windows 98")
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected a private 9138 directory")
    manifest = hashlib.sha256()
    files = {}
    for name in (*DISPLAY_9138, "setup.inf"):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular {name}")
        data = path.read_bytes()
        manifest.update(f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode("ascii"))
        if name == "setup.inf":
            if b"4.14.01.9138" not in data or b"PCI\\VEN_1002&DEV_5159" not in data.upper():
                raise ValueError("Expected the 9138 Radeon 7000 setup information")
        else:
            if not data.startswith(b"MZ"):
                raise ValueError(f"Invalid display component {name}")
            files["/WINDOWS/SYSTEM/" + name.upper()] = data
    if manifest.hexdigest() != expected:
        raise ValueError("Unexpected private 9138 file set")
    return files


def expand_9031(data, *, scaled_modes=False):
    """Resize the two adjacent mode lists in the Windows 95 driver."""
    # Pin all 33 code segments, including the registry readers and every
    # reference to the lists. The timing table follows them in the data.
    layout = hashlib.sha256(data[:0xA9B80]).hexdigest()
    if layout != "0c941b755f56ede19eddf7bcad41c3923f01d5a8080d55ccde2420ac75bd029a":
        raise ValueError("Unrecognized 9031 display driver layout")
    return _partition_9031(data, scaled_modes=scaled_modes)


def _partition_9031(data, *, scaled_modes=False):
    # Move the restricted header up by exactly the bytes added to the
    # custom table. Both formats must still end at frame offset -0x160.
    capacity = SCALED_SLOTS if scaled_modes else 48
    shift = (capacity - 40) * 8
    begin, end = 0x3E14E, 0x3EBED
    restricted = (0x3E159, 0x3E18E)
    custom = (0x3E267, 0x3E2A8)
    if len(data) < end or any(struct.unpack_from("<H", data, p)[0] != 320 for p in restricted + custom):
        raise ValueError("Unexpected 9031 mode list limits")
    updated = bytearray(data)
    # Check counts against the pinned layout. Read all offsets from
    # the original so a change cannot affect a later search.
    for index, count in enumerate((7, 10, 12, 8, 8)):
        offset = -0x2A0 - 2 * index
        refs = [p for p in range(begin, end - 1) if struct.unpack_from("<h", data, p)[0] == offset]
        if len(refs) != count:
            raise ValueError("Unexpected 9031 restricted list references")
        for p in refs:
            struct.pack_into("<h", updated, p, offset + shift)
    for p in restricted:
        struct.pack_into("<H", updated, p, (80 - capacity) * 8)
    for p in custom:
        struct.pack_into("<H", updated, p, capacity * 8)
    return bytes(updated)


def expand_9138(data, *, scaled_modes=False):
    """Repartition the existing DAL lists on the tested private 9138 build."""
    # The operator also pins the complete driver set. Independently match
    # all 62 code segments up to the first data segment, including all accesses
    # to the custom list. A version string alone cannot identify this layout.
    layout = hashlib.sha256(data[:0xE7E00]).hexdigest()
    if layout != "019b0f398c52a25002372ea085ea8eb881b1589f8e185a2b6645c17aa12b1b75":
        raise ValueError("Unrecognized 9138 display driver layout")
    return _partition_modes(data, scaled_modes=scaled_modes)


def _partition_modes(data, *, scaled_modes=False):
    # Each adjacent list has an eight-byte header and eight bytes per entry.
    # The image clears the factory restrictions. Keep both headers,
    # at least eight restricted entries and the original combined size.
    capacity = SCALED_SLOTS if scaled_modes else 48
    remaining = 80 - capacity
    restricted, custom = 0x489A3, 0x489C2
    references = (0x489BB, 0x5E147, 0x5E402)
    first = 0x6EA6  # Both list addresses are subtracted from the same base.
    old = first - (8 + 40 * 8)
    new = first - (8 + remaining * 8)
    if (len(data) < references[-1] + 2 or data[restricted] != 40 or data[custom] != 40
            or any(struct.unpack_from("<H", data, pos)[0] != old for pos in references)):
        raise ValueError("Unexpected 9138 mode list limits or locations")
    updated = bytearray(data)
    updated[restricted], updated[custom] = remaining, capacity
    for pos in references:
        struct.pack_into("<H", updated, pos, new)
    return bytes(updated)


def wide_opengl_9165(data):
    """Allow the first pixel format query at a wide RV100 desktop size."""
    # Pin the PE headers and both executable sections. The 9165 ICD tests
    # both screen dimensions against one limit during format discovery.
    # The display profile still limits height to 1920. Leave the actual
    # texture, viewport and allocation limits alone. The matching emulator
    # keeps columns beyond the 2048-wide guest pitch on the host.
    layout = hashlib.sha256(data[:0x5A5000]).hexdigest()
    if len(data) != 6582272 or layout != "dfc54b01715ee36ec66d0d800d86b081baf5de4ea4639e5869acc9d545720827":
        raise ValueError("Unrecognized 9165 OpenGL driver layout")
    return _pixel_format_limit(data)


def _pixel_format_limit(data):
    offset = 0xDBB4B
    if len(data) < offset + 4 or struct.unpack_from("<I", data, offset)[0] != 2048:
        raise ValueError("Unexpected 9165 pixel format limit")
    updated = bytearray(data)
    struct.pack_into("<I", updated, offset, 2560)
    return bytes(updated)


def stage(source, disk_sha256, driver_sha256, helper, windows, adapter, output,
          dma=False, quake3=False, single_model=False, replace_mode=(), bot_match=False,
          display_9138=None, display_sha256=None, expand_modes=False, local_play=False,
          scaled_modes=False, local_wide=None, wide_opengl=False):
    if source.is_symlink() or not source.is_file() or output.exists() or output.is_symlink():
        raise ValueError("Use a regular input and a new output disk")
    if single_model and not quake3:
        raise ValueError("--single-model requires --quake3")
    if bot_match and not quake3:
        raise ValueError("--bot-match requires --quake3")
    if local_play and not quake3:
        raise ValueError("--local-play requires --quake3")
    if local_wide is not None and not local_play:
        raise ValueError("--local-wide requires --local-play")
    display = display_files(windows, display_9138, display_sha256)
    profile = dict(display_9138=bool(display), expand_modes=expand_modes, scaled_modes=scaled_modes)
    modes = driver_modes(windows, replace_mode, **profile)
    if wide_opengl and not (windows == "98" and display and (expand_modes or scaled_modes)
                            and any(w > 2048 for w, h in modes)):
        raise ValueError("--wide-opengl requires wide modes in an expanded Windows 98 9138 profile")
    wide = None
    if local_wide is not None:
        wide = next(((w, h) for w, h in modes if w > 2048 and f"{w}x{h}" == local_wide), None)
        if not wide or not display or not (expand_modes or scaled_modes):
            raise ValueError("Use an installed mode wider than 2048 with the expanded 9138 profile")
    reg = registry(adapter, windows, replace_mode, **profile)
    if (expand_modes or scaled_modes) and display:
        display[DRIVER] = expand_9138(display[DRIVER], scaled_modes=scaled_modes)
    exe = helper.read_bytes()
    if not exe.startswith(b"MZ") or (quake3 and windows != "98"):
        raise ValueError("Supply the Radeon helper and select Quake III only on Windows 98")
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        disk = Path(folder) / "copy.img"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", source, disk], check=True)
        disk.chmod(0o600)
        if sha(disk) != disk_sha256:
            raise ValueError("Unexpected source image")

        def fat(command, *args, data=None):
            return subprocess.check_output([command, "-i", str(disk) + "@@1048576", *args],
                                           input=data)

        def read(path):
            return fat("mtype", "::" + path)

        original = read(DRIVER)
        if not original.startswith(b"MZ") or hashlib.sha256(original).hexdigest() != driver_sha256:
            raise ValueError("Unexpected installed driver")
        files = boot_files(windows, read("/AUTOEXEC.BAT"), reg, dma)
        if wide_opengl:
            display[OPENGL] = wide_opengl_9165(read(OPENGL))
        files.update(display)
        driver = display.get(DRIVER, original)
        if (expand_modes or scaled_modes) and windows == "95":
            driver = expand_9031(driver, scaled_modes=scaled_modes)
        files[DRIVER] = add_modes(driver, windows, modes, scaled_modes=scaled_modes)
        files[HELPER] = exe
        if quake3:
            fat("mdir", "::" + GAME)
            listing = fat("mdir", "-b", "::" + DEMO) if bot_match or local_play else b""
            files.update(quake3_files(listing, single_model=single_model,
                                      bot_match=bot_match, local_play=local_play, wide=wide))
        for name, data in files.items():
            replace = name in display or name in (DRIVER, HELPER, "/AUTOEXEC.BAT")
            fat("mcopy", "-o" if replace else "-Ds", "-", "::" + name, data=data)
            if read(name) != data:
                raise ValueError(f"Readback failed for {name}")
        os.link(disk, output)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "helper", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    for option in ("disk-sha256", "driver-sha256", "adapter"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--windows", choices=PROFILES, required=True)
    parser.add_argument("--display-9138", type=Path, metavar="DIR",
                        help="Use four private 9138 display files on a 9165 Windows 98 image")
    parser.add_argument("--display-sha256", help="Expected SHA-256 of the 9138 file manifest")
    parser.add_argument("--expand-modes", action="store_true",
                        help="Enable 57 desktop sizes on Windows 95 (9031) or Windows 98 with --display-9138")
    parser.add_argument("--scaled-modes", action="store_true",
                        help="Enable 83 desktop sizes on Windows 95 or Windows 98 with --display-9138")
    parser.add_argument("--wide-opengl", action="store_true",
                        help="Enable direct OpenGL startup above 2048 pixels on the tested 9165 ICD")
    parser.add_argument("--dma", action="store_true", help="Enable first-boot DMA on a pre-DMA 98 image")
    parser.add_argument("--quake3", action="store_true", help="Add a Radeon shortcut for an installed demo")
    parser.add_argument("--single-model", action="store_true",
                        help="Use the same player model to reduce pauses when opponents join")
    parser.add_argument("--local-play", action="store_true",
                        help="Add a local Quake III menu shortcut that preloads players on each map")
    parser.add_argument("--local-wide", metavar="WIDTHxHEIGHT",
                        help="Start Local Play at 1024x768 and switch to a mode wider than 2048")
    parser.add_argument("--bot-match", action="store_true",
                        help="Add a local Quake III match that preloads distinct player models")
    mode_option(parser)
    stage(**vars(parser.parse_args()))
