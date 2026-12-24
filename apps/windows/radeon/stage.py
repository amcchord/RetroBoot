"""Install the Radeon timings and resize helper on a new private Win9x disk.

Use a pinned, offline image that already contains the matching ATI driver.
Keep the input and any published images intact.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import menu_gl
from prepare import (COMBINED_SLOTS, PROFILES, SCALED_SLOTS, STANDARD, add_modes,
                     driver_modes, mode_option, registry, timing)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from win98.dma.stage import AUTOEXEC_SHA, PRE_REG
from win98.mega.build import PROGRAMS, link, sha

DRIVER = "/WINDOWS/SYSTEM/ATI2I9AG.DLL"
OPENGL = "/WINDOWS/SYSTEM/ATIO9XXX.DLL"
QUEUE = "/WINDOWS/SYSTEM/ATI2CQAG.DLL"
QUEUE_9138_SHA256 = "a9f1440e2822b0b8940e7e9f699b6c0bdc92c17a7e005c47b23a94854fb297c5"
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
LOCAL_OPTIONS = "+set com_introplayed 1 +set net_ip 127.0.0.1 +exec rb3local.cfg"
LOCAL_ARGS = "+set r_glDriver opengl32 " + LOCAL_OPTIONS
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


def local_args(size=None, *, fit_menus=False):
    """Set a fixed fullscreen mode before the first OpenGL context."""
    args = "+set r_glDriver rbq3gl " + LOCAL_OPTIONS if fit_menus else LOCAL_ARGS
    if size is None:
        return args
    width, height = size
    # A prepared panel adds timings beyond the factory list. The custom
    # fullscreen path still requires a whole number of eight-pixel columns.
    if width % 8:
        raise ValueError("Local Play requires a width divisible by 8")
    timing(width, height, PROFILES["98"][1], panel=True)
    return (f"+set r_fullscreen 1 +set r_customwidth {width} +set r_customheight {height} "
            f"+set r_customaspect 1 +set r_mode -1 {args}")


def quake3_files(listing, *, single_model=False, bot_match=False, local_play=False,
                 wide=None, size=None, fit_menus=False):
    if fit_menus and (not local_play or wide is not None):
        raise ValueError("Use --fit-menus with --local-play and omit --local-wide")
    if size is not None and (not local_play or wide is not None):
        raise ValueError("Choose one fixed size for Local Play")
    files = {GAMES + "/Quake III Arena Demo (Radeon).lnk":
             link(GAME, GAMES, arguments=quake3_args(single_model))}
    if local_play:
        files.update(local_play_files(listing, wide))
        # Fit menus by default for fixed sizes narrower than the demo UI.
        # Saved game settings can cover multiple displays on one installation.
        if size is not None and 3 * size[0] < 4 * size[1]:
            fit_menus = True
        args = WIDE_ARGS if wide is not None else local_args(size, fit_menus=fit_menus)
        if fit_menus:
            files["/Q3ADEMO/" + menu_gl.DLL] = menu_gl.build()
        files[GAMES + "/Quake III Local Play (Radeon).lnk"] = link(
            GAME, GAMES, arguments=args)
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


def queue_storage_9138(data):
    """Keep the save-list pointer in the 9138 queue across DOS switches."""
    if hashlib.sha256(data).hexdigest() != QUEUE_9138_SHA256:
        raise ValueError("Unrecognized 9138 queue library")
    # The queue keeps the address of a caller-owned slot. The cleanup
    # callback can later find unrelated data there. Store the list itself
    # in the same four bytes of queue state. Initialize once, then take
    # the field's address when replacing, publishing or releasing the list.
    # This leaves the allocation, existing null checks and frees intact.
    updated = bytearray(data)
    updated[0x4537:0x453A] = bytes((0x31, 0xD2, 0x90))  # xor edx, edx / nop
    for offset in (0x11FB1, 0x11FCE, 0x120C3):
        updated[offset] = 0x8D  # lea instead of mov, same base + displacement
    return bytes(updated)


def expand_9031(data, *, scaled_modes=False, combined_modes=False):
    """Resize the adjacent mode lists in the Windows 95 driver."""
    # Pin all 33 code segments, including the registry readers and every
    # reference to the lists. The timing table follows them in the data.
    layout = hashlib.sha256(data[:0xA9B80]).hexdigest()
    if layout != "0c941b755f56ede19eddf7bcad41c3923f01d5a8080d55ccde2420ac75bd029a":
        raise ValueError("Unrecognized 9031 display driver layout")
    return _partition_9031(data, scaled_modes=scaled_modes, combined_modes=combined_modes)


def _partition_9031(data, *, scaled_modes=False, combined_modes=False):
    # Three lists share the stack frame, each with an eight-byte header.
    # Grow into the cleared restriction list first, keeping eight entries.
    # For 104 sizes also take 21 slots from the unused large-desktop list.
    capacity = SCALED_SLOTS if scaled_modes else 48
    if combined_modes:
        capacity = COMBINED_SLOTS
    right = min(capacity, SCALED_SLOTS) - 40
    left = capacity - 40 - right
    begin, end = 0x3E14E, 0x3EBED
    restricted = (0x3E159, 0x3E18E)
    custom = (0x3E267, 0x3E2A8)
    large = (0x3E2F0,) if left else ()
    limits = restricted + custom + large
    if len(data) < end or any(struct.unpack_from("<H", data, p)[0] != 320 for p in limits):
        raise ValueError("Unexpected 9031 mode list limits")
    updated = bytearray(data)

    def move_list(base, counts, slots):
        # Use the original offsets for every search, including the header.
        for index, count in enumerate(counts):
            offset = base - 2 * index
            refs = [p for p in range(begin, end - 1) if struct.unpack_from("<h", data, p)[0] == offset]
            if len(refs) != count:
                raise ValueError("Unexpected 9031 mode list references")
            for p in refs:
                struct.pack_into("<h", updated, p, offset + slots * 8)

    move_list(-0x2A0, (7, 10, 12, 8, 8), right)
    if left:
        move_list(-0x3E8, (3, 2, 3, 6, 8), -left)
    for positions, slots in ((restricted, 40 - right), (custom, capacity), (large, 40 - left)):
        for p in positions:
            struct.pack_into("<H", updated, p, slots * 8)
    return bytes(updated)


def expand_9138(data, *, scaled_modes=False, combined_modes=False):
    """Resize the DAL lists on the tested private 9138 build."""
    # The operator also pins the complete driver set. Independently match
    # all 62 code segments up to the first data segment, including all accesses
    # to the custom list. A version string alone cannot identify this layout.
    layout = hashlib.sha256(data[:0xE7E00]).hexdigest()
    if layout != "019b0f398c52a25002372ea085ea8eb881b1589f8e185a2b6645c17aa12b1b75":
        raise ValueError("Unrecognized 9138 display driver layout")
    if combined_modes:
        return _combined_9138(data)
    return _partition_modes(data, scaled_modes=scaled_modes)


def _combined_9138(data):
    # The adapter has only 80 slots in total. For a single emulated RV100
    # use fresh zero-filled storage at the end of the NE automatic data
    # segment. Leave the adapter layout, file size and relocations alone.
    ne = 0x80
    segment = ne + 0x40 + 79 * 8
    if (len(data) < 0xED200 + 0xA3ED or struct.unpack_from("<I", data, 60)[0] != ne
            or data[ne:ne+2] != b"NE"
            or struct.unpack_from("<3H", data, ne+14) != (80, 0, 0)
            or struct.unpack_from("<H", data, ne+28)[0] != 80
            or struct.unpack_from("<H", data, ne+34)[0] != 0x40
            or struct.unpack_from("<H", data, ne+50)[0] != 9
            or struct.unpack_from("<4H", data, segment) != (0xED200 >> 9, 0xA3ED, 0xD61, 0xE102)):
        raise ValueError("Unexpected 9138 automatic data segment")
    capacity = 0x489C2
    uses = (0x489BA, 0x5E146, 0x5E401)
    if data[capacity] != 40 or any(struct.unpack_from("<H", data, pos + 1)[0] != 0x6D5E
                                   for pos in uses):
        raise ValueError("Unexpected 9138 custom list references")
    updated = bytearray(data)
    start = 0xE104  # Align after the existing 0xE102 bytes of data and BSS.
    struct.pack_into("<H", updated, segment + 6, start + 8 + COMBINED_SLOTS * 8)
    updated[capacity] = COMBINED_SLOTS
    # Registry load, lookup and enumeration must all pass the same far
    # pointer. Keep DX intact for the next argument. No segment fixup.
    for pos in uses:
        # mov ax, start / push ds / push ax
        struct.pack_into("<BHBB", updated, pos, 0xB8, start, 0x1E, 0x50)
    return bytes(updated)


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
    # Leave texture, viewport and allocation limits alone. The emulator
    # keeps columns beyond the 2048-wide guest pitch on the host.
    layout = hashlib.sha256(data[:0x5A5000]).hexdigest()
    if len(data) != 6582272 or layout != "dfc54b01715ee36ec66d0d800d86b081baf5de4ea4639e5869acc9d545720827":
        raise ValueError("Unrecognized 9165 OpenGL driver layout")
    return _pixel_format_limit(data)


def wide_opengl_9031(data):
    """Allow wide formats with the 9031 full-stride page-flip path."""
    # Pin the PE headers and complete code section. The 9031 viewport
    # and 11-bit clip require separate handling in the emulator.
    layout = hashlib.sha256(data[:0x247000]).hexdigest()
    if len(data) != 2568272 or layout != "3b4f4a54724cb31fa7a9b9c79fe7f555918c33189a7bae75f228961e595aacc0":
        raise ValueError("Unrecognized 9031 OpenGL driver layout")
    return _pixel_format_limit(data, 0x16094D)


def _pixel_format_limit(data, offset=0xDBB4B):
    if len(data) < offset + 4 or struct.unpack_from("<I", data, offset)[0] != 2048:
        raise ValueError("Unexpected Radeon pixel format limit")
    updated = bytearray(data)
    struct.pack_into("<I", updated, offset, 2560)
    return bytes(updated)


def display_plan(windows, profile, replace_mode, panel, local_size, local_wide, wide_opengl):
    """Use the same final set of desktop sizes for the driver and shortcut."""
    size = None
    if local_size is not None:
        if local_wide is not None:
            raise ValueError("Choose --local-size or --local-wide")
        if windows != "98":
            raise ValueError("--local-size requires Windows 98")
        if not any(profile[k] for k in ("expand_modes", "scaled_modes", "combined_modes")):
            raise ValueError("--local-size requires an expanded 9138 profile")
        if not re.fullmatch(r"[1-9][0-9]{2,3}x[1-9][0-9]{2,3}", local_size):
            raise ValueError("Expected a size such as 1920x1080")
        size = tuple(map(int, local_size.split("x")))
        timing(*size, PROFILES[windows][1])
        if max(size) > 2048 and not wide_opengl:
            raise ValueError("Direct startup above 2048 on either axis requires --wide-opengl")
    if panel:
        if replace_mode or not (profile["scaled_modes"] or profile["combined_modes"]):
            raise ValueError("Use --panel with --scaled-modes or --combined-modes and omit --replace-mode")
        from panel_modes import substitutions
        reserve = [size] if size else []
        if local_wide:
            reserve.extend((w, h) for w, h in driver_modes(windows, (), **profile)
                           if f"{w}x{h}" == local_wide)
        replace_mode = substitutions(panel, combined_modes=profile["combined_modes"], reserve=reserve)
    modes = driver_modes(windows, replace_mode, **profile)
    if size and size not in STANDARD and size not in modes:
        raise ValueError("Local Play size is absent from this image. Use --panel or --replace-mode")
    return modes, replace_mode, size


def stage(source, disk_sha256, driver_sha256, helper, windows, adapter, output,
          dma=False, quake3=False, single_model=False, replace_mode=(), bot_match=False,
          display_9138=None, display_sha256=None, expand_modes=False, local_play=False,
          scaled_modes=False, local_wide=None, wide_opengl=False, combined_modes=False,
          panel=(), local_size=None, queue_storage=False, fit_menus=False):
    if source.is_symlink() or not source.is_file() or output.exists() or output.is_symlink():
        raise ValueError("Use a regular input and a new output disk")
    if single_model and not quake3:
        raise ValueError("--single-model requires --quake3")
    if bot_match and not quake3:
        raise ValueError("--bot-match requires --quake3")
    if local_play and not quake3:
        raise ValueError("--local-play requires --quake3")
    if fit_menus and (not local_play or local_wide is not None):
        raise ValueError("Use --fit-menus with --local-play and omit --local-wide")
    if local_size is not None and not local_play:
        raise ValueError("--local-size requires --local-play")
    if local_wide is not None and not local_play:
        raise ValueError("--local-wide requires --local-play")
    display = display_files(windows, display_9138, display_sha256)
    if queue_storage:
        if QUEUE not in display:
            raise ValueError("--queue-storage requires the Windows 98 --display-9138 files")
        display[QUEUE] = queue_storage_9138(display[QUEUE])
    grids = dict(scaled_modes=scaled_modes, combined_modes=combined_modes)
    expanded = expand_modes or scaled_modes or combined_modes
    profile = dict(display_9138=bool(display), expand_modes=expand_modes, **grids)
    modes, replace_mode, size = display_plan(windows, profile, replace_mode, panel,
                                             local_size, local_wide, wide_opengl)
    if panel:
        for pair in replace_mode:
            print(f"Replacing desktop timing {pair}", file=sys.stderr)
    if wide_opengl and not (expanded and (windows == "95" or display)
                            and any(max(w, h) > 2048 for w, h in modes)):
        raise ValueError("--wide-opengl requires an expanded 9031 or 9138 profile with wide modes")
    wide = None
    if local_wide is not None:
        wide = next(((w, h) for w, h in modes if w > 2048 and f"{w}x{h}" == local_wide), None)
        if not wide or not display or not expanded:
            raise ValueError("Use an installed mode wider than 2048 with the expanded 9138 profile")
    reg = registry(adapter, windows, replace_mode, **profile)
    if expanded and display:
        display[DRIVER] = expand_9138(display[DRIVER], **grids)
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
            update_icd = wide_opengl_9031 if windows == "95" else wide_opengl_9165
            display[OPENGL] = update_icd(read(OPENGL))
        files.update(display)
        driver = display.get(DRIVER, original)
        if expanded and windows == "95":
            driver = expand_9031(driver, **grids)
        files[DRIVER] = add_modes(driver, windows, modes, **grids)
        files[HELPER] = exe
        if quake3:
            fat("mdir", "::" + GAME)
            listing = fat("mdir", "-b", "::" + DEMO) if bot_match or local_play else b""
            files.update(quake3_files(listing, single_model=single_model,
                                      bot_match=bot_match, local_play=local_play, wide=wide,
                                      size=size, fit_menus=fit_menus))
        for name, data in files.items():
            replace = name in display or name in (DRIVER, HELPER, "/AUTOEXEC.BAT")
            fat("mcopy", "-o" if replace else "-Ds", "-", "::" + name, data=data)
            if read(name) != data:
                raise ValueError(f"Readback failed for {name}")
        os.link(disk, output)


def stage_machine(machine_dir, windows, **options):
    """Publish the machine template only after the new private disk passes readback."""
    name = {"95": "Windows 95", "98": "Windows 98 SE"}[windows]
    template = {"name": name + " (Radeon 7000)", "machineFamily": "windowsPC",
                "guestOS": "win" + windows, "win9xDisplay": "radeon7000"}
    if machine_dir.exists() or machine_dir.is_symlink():
        raise ValueError("Use a new directory for the Radeon machine")
    with tempfile.TemporaryDirectory(dir=machine_dir.parent) as tmp:
        disk = Path(tmp) / "disk.img"
        stage(windows=windows, output=disk, **options)
        machine_dir.mkdir(mode=0o700)
        os.link(disk, machine_dir / "disk.img")
        with (machine_dir / "config.json").open("x", encoding="utf-8") as f:
            json.dump(template, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--output", type=Path, help="Write just the prepared disk")
    target.add_argument("--machine-dir", type=Path, help="Create a private archive directory with the Radeon profile")
    for option in ("source", "helper"):
        parser.add_argument("--" + option, type=Path, required=True)
    for option in ("disk-sha256", "driver-sha256", "adapter"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--windows", choices=PROFILES, required=True)
    parser.add_argument("--display-9138", type=Path, metavar="DIR",
                        help="Use four private 9138 display files on a 9165 Windows 98 image")
    parser.add_argument("--display-sha256", help="Expected SHA-256 of the 9138 file manifest")
    parser.add_argument("--queue-storage", action="store_true",
                        help="Keep the 9138 saved list in the queue for Windows 98 DOS switches")
    parser.add_argument("--expand-modes", action="store_true",
                        help="Enable 57 desktop sizes on Windows 95 (9031) or Windows 98 with --display-9138")
    parser.add_argument("--scaled-modes", action="store_true",
                        help="Enable 83 desktop sizes on Windows 95 or Windows 98 with --display-9138")
    parser.add_argument("--combined-modes", action="store_true",
                        help="Enable 104 desktop sizes on Windows 95 or Windows 98 with --display-9138")
    parser.add_argument("--wide-opengl", action="store_true",
                        help="Enable direct OpenGL startup above 2048 pixels on the 9031 or 9165 ICD")
    parser.add_argument("--dma", action="store_true", help="Enable first-boot DMA on a pre-DMA 98 image")
    parser.add_argument("--quake3", action="store_true", help="Add a Radeon shortcut for an installed demo")
    parser.add_argument("--single-model", action="store_true",
                        help="Use the same player model to reduce pauses when opponents join")
    parser.add_argument("--local-play", action="store_true",
                        help="Add a local Quake III menu shortcut that preloads players on each map")
    parser.add_argument("--panel", action="append", default=[], metavar="WIDTHxHEIGHT",
                        help="Reserve desktop sizes for this panel and all its pixel scales. Repeat as needed.")
    parser.add_argument("--fit-menus", action="store_true",
                        help="Fit Local Play menus on displays narrower than 4:3, including saved modes")
    parser.add_argument("--local-size", metavar="WIDTHxHEIGHT",
                        help="Start Local Play directly at an installed fullscreen desktop size")
    parser.add_argument("--local-wide", metavar="WIDTHxHEIGHT",
                        help="Start Local Play at 1024x768 and switch to a mode wider than 2048")
    parser.add_argument("--bot-match", action="store_true",
                        help="Add a local Quake III match that preloads distinct player models")
    mode_option(parser)
    options = vars(parser.parse_args())
    machine_dir = options.pop("machine_dir")
    if machine_dir is None:
        stage(**options)
    else:
        options.pop("output")
        stage_machine(machine_dir, **options)
