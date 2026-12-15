#!/usr/bin/env python3
"""Automated builder & launch-auditor for win-98-deluxe-v1 (Plus! 98, Office 97, browsers, utils, 25+ 2D/3D games)."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

os.environ.setdefault("OMP_THREAD_LIMIT", "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from qemu_harness import QemuSession, ppm_to_png

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_win98 import (
    AUTOEXEC_BASE_TEXT,
    QEMU_R1_ACPI,
    QEMU_R1_BIN,
    QEMU_R1_BIOS,
    QEMU_R1_SHARE,
    SOURCES,
    _patch_msdos_sys,
    _set_winini_run,
    _win_dialog_tick,
    build_v2_base_reg,
    run_local,
    declutter_desktop,
    local_path,
    load_env_key,
    mount_disk_p1,
    mount_iso,
    start_mock_power_server,
    write_dos_text,
)

# Catalog of portable / directly-extracted games & utilities under C:\GAMES and C:\APPS.
# Every shipped title MUST pass live launch + screenshot + input + clean exit in `--phase audit`.
DELUXE_AUDIT_LIST: list[dict[str, object]] = [
    # --- Microsoft Plus! 98 & OS Accessories ---
    {"id": "plus98_spider", "name": "Spider Solitaire (Plus! 98)", "category": "plus98", "menu": r"Microsoft Plus! 98",
     "exe": r"C:\Program Files\Plus!\Spider\spider.exe", "workdir": r"C:\Program Files\Plus!\Spider", "wait_ms": 4000},
    {"id": "plus98_themes", "name": "Desktop Themes (Plus! 98)", "category": "plus98", "menu": r"Microsoft Plus! 98",
     "exe": r"C:\Program Files\Plus!\Themes.exe", "workdir": r"C:\Program Files\Plus!", "wait_ms": 4000},
    {"id": "plus98_golf", "name": "Microsoft Golf 98 Lite (Plus! 98)", "category": "plus98", "menu": r"Microsoft Plus! 98",
     "exe": r"C:\Program Files\Plus!\Golf\msgolf98.exe", "workdir": r"C:\Program Files\Plus!\Golf", "wait_ms": 5000},
    {"id": "plus98_marbles", "name": "Lose Your Marbles (Plus! 98)", "category": "plus98", "menu": r"Microsoft Plus! 98",
     "exe": r"C:\Program Files\Plus!\Marbles\marbles.exe", "workdir": r"C:\Program Files\Plus!\Marbles", "wait_ms": 4000},
    # --- Productivity, Browsers, Media & Benchmarks ---
    {"id": "ie5_webhelper", "name": "Internet Explorer 5 (Web Helper)", "category": "browser", "menu": r"Internet",
     "exe": r"C:\Program Files\Internet Explorer\iexplore.exe", "workdir": r"C:\Program Files\Internet Explorer", "args": "http://retroboot.test/", "wait_ms": 6000},
    {"id": "netscape47", "name": "Netscape Communicator 4.7", "category": "browser", "menu": r"Internet",
     "exe": r"C:\Program Files\Netscape\Communicator\Program\netscape.exe", "workdir": r"C:\Program Files\Netscape\Communicator\Program", "wait_ms": 6000},
    {"id": "word97", "name": "Microsoft Word 97", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\Microsoft Office\Office\winword.exe", "workdir": r"C:\Program Files\Microsoft Office\Office", "wait_ms": 6000},
    {"id": "excel97", "name": "Microsoft Excel 97", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\Microsoft Office\Office\excel.exe", "workdir": r"C:\Program Files\Microsoft Office\Office", "wait_ms": 6000},
    {"id": "powerpnt97", "name": "Microsoft PowerPoint 97", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\Microsoft Office\Office\powerpnt.exe", "workdir": r"C:\Program Files\Microsoft Office\Office", "wait_ms": 6000},
    {"id": "winamp295", "name": "Winamp 2.95", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\Winamp\winamp.exe", "workdir": r"C:\Program Files\Winamp", "wait_ms": 5000},
    {"id": "psp50", "name": "Paint Shop Pro 5.0", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\Paint Shop Pro 5\psp.exe", "workdir": r"C:\Program Files\Paint Shop Pro 5", "wait_ms": 5000},
    {"id": "winzip80", "name": "WinZip 8.0", "category": "productivity", "menu": r"Productivity",
     "exe": r"C:\Program Files\WinZip\winzip32.exe", "workdir": r"C:\Program Files\WinZip", "wait_ms": 5000},
    # --- Period 2D Windows Games ---
    {"id": "hover95", "name": "Hover!", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\HOVER\HOVER.EXE", "workdir": r"C:\GAMES\HOVER", "wait_ms": 6000},
    {"id": "doom95", "name": "Doom 95", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\DOOM95\DOOM95.EXE", "workdir": r"C:\GAMES\DOOM95", "wait_ms": 6000},
    {"id": "starcraft_demo", "name": "StarCraft Demo", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\Program Files\Starcraft Shareware(ED)\Starcraft.exe", "workdir": r"C:\Program Files\Starcraft Shareware(ED)", "wait_ms": 7000},
    {"id": "simcity2000", "name": "SimCity 2000", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\Program Files\Maxis\SimCity 2000\SimCity.exe", "workdir": r"C:\Program Files\Maxis\SimCity 2000", "wait_ms": 6000},
    # --- 3D & 3dfx Games / Benchmarks ---
    {"id": "lego_island", "name": "LEGO Island", "category": "3dfx_3d", "menu": r"Games\3dfx 3D Games",
     "exe": r"C:\GAMES\LEGOISLD\ISLE.EXE", "workdir": r"C:\GAMES\LEGOISLD", "wait_ms": 20000},
    {"id": "gta2", "name": "Grand Theft Auto 2", "category": "3dfx_3d", "menu": r"Games\3dfx 3D Games",
     "exe": r"C:\GAMES\GTA2\gta2.exe", "workdir": r"C:\GAMES\GTA2", "wait_ms": 15000},
    {"id": "nfs2se", "name": "Need for Speed II SE (3dfx Glide)", "category": "3dfx_3d", "menu": r"Games\3dfx 3D Games",
     "exe": r"C:\GAMES\NFS2SE\nfs2sea.exe", "workdir": r"C:\GAMES\NFS2SE", "icon": r"C:\GAMES\ICONS\nfs2se.ico", "wait_ms": 25000},
    {"id": "quake2_test", "name": "Quake II Test (3dfx OpenGL)", "category": "3dfx_3d", "menu": r"Games\3dfx 3D Games",
     "exe": r"C:\GAMES\QUAKE2\q2test.exe", "workdir": r"C:\GAMES\QUAKE2",
     "args": "+set vid_ref gl +set gl_driver 3dfxgl +set vid_fullscreen 1 +set s_volume 0.5",
     "icon": r"C:\GAMES\ICONS\quake2.ico", "wait_ms": 21000},
    {"id": "3dmark99", "name": "3DMark 99 MAX", "category": "3dfx_3d", "menu": r"Games\3dfx 3D Games",
     "exe": r"C:\Program Files\3DMark 99 Max\3dmark.exe", "workdir": r"C:\Program Files\3DMark 99 Max", "wait_ms": 6000},
    # --- Classic DOS Games ---
    {"id": "wolf3d", "name": "Wolfenstein 3D", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\WOLF3D\WOLF3D.EXE", "workdir": r"C:\GAMES\WOLF3D", "icon": r"C:\GAMES\ICONS\wolf3d.ico", "wait_ms": 5000},
    {"id": "keen4", "name": "Commander Keen 4", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\KEEN4\KEEN4E.EXE", "workdir": r"C:\GAMES\KEEN4", "icon": r"C:\GAMES\ICONS\keen4.ico", "wait_ms": 5000},
    {"id": "prince", "name": "Prince of Persia", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\PRINCE\PRINCE.EXE", "workdir": r"C:\GAMES\PRINCE", "icon": r"C:\GAMES\ICONS\prince.ico", "wait_ms": 5000},
    {"id": "scorch", "name": "Scorched Earth", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\SCORCH\SCORCH.EXE", "workdir": r"C:\GAMES\SCORCH", "icon": r"C:\GAMES\ICONS\scorch.ico", "wait_ms": 5000},
    {"id": "civilization", "name": "Civilization", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\CIV\CIV.EXE", "workdir": r"C:\GAMES\CIV", "icon": r"C:\GAMES\ICONS\civ.ico", "wait_ms": 5000},
    {"id": "oregon", "name": "The Oregon Trail", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\OREGON\OREGON.EXE", "workdir": r"C:\GAMES\OREGON", "icon": r"C:\GAMES\ICONS\oregon.ico", "wait_ms": 5000},
    {"id": "simcity1989", "name": "SimCity Classic", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\SIMCITY\SIMCITY.EXE", "workdir": r"C:\GAMES\SIMCITY", "icon": r"C:\GAMES\ICONS\simcity.ico", "wait_ms": 5000},
    {"id": "doom2", "name": "Doom II", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\DOOM2\DOOM2.EXE", "workdir": r"C:\GAMES\DOOM2", "icon": r"C:\GAMES\ICONS\doom2.ico", "wait_ms": 8500},
    {"id": "doom_sw", "name": "DOOM", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\DOOM\DOOM.EXE", "workdir": r"C:\GAMES\DOOM", "icon": r"C:\GAMES\ICONS\doom.ico", "wait_ms": 8500},
    {"id": "duke3d", "name": "Duke Nukem 3D", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\DUKE3D\DUKE3D.EXE", "workdir": r"C:\GAMES\DUKE3D", "icon": r"C:\GAMES\ICONS\duke3d.ico", "wait_ms": 8500},
    {"id": "quake_dos", "name": "Quake (Software)", "category": "game_2d", "dos": True, "menu": r"Games\Classic DOS Games",
     "exe": r"C:\GAMES\QUAKE\QUAKE.EXE", "workdir": r"C:\GAMES\QUAKE", "icon": r"C:\GAMES\ICONS\quake.ico", "wait_ms": 6000},
    {"id": "skifree", "name": "SkiFree", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\SKIFREE\SKI.EXE", "workdir": r"C:\GAMES\SKIFREE", "wait_ms": 4000},
    {"id": "chips", "name": "Chip's Challenge", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\CHIPS.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "rodent", "name": "Rodent's Revenge", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\RODENT\rodent.exe", "workdir": r"C:\GAMES\RODENT", "wait_ms": 4000},
    {"id": "jezzball", "name": "JezzBall", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\JEZZBALL.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "pipedream", "name": "Pipe Dream", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\PIPE.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "taipei", "name": "Taipei", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\TP.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "tetravex", "name": "TetraVex", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\TETRAVEX.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "wintrek", "name": "WinTrek", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\WEP\WINTREK.EXE", "workdir": r"C:\GAMES\WEP", "wait_ms": 4000},
    {"id": "castle", "name": "Castle of the Winds", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\CASTLE\CASTLE1.EXE", "workdir": r"C:\GAMES\CASTLE", "wait_ms": 4000},
    {"id": "tetris", "name": "Tetris", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\TETRIS\TETRIS.EXE", "workdir": r"C:\GAMES\TETRIS", "wait_ms": 4000},
    {"id": "bangbang", "name": "Bang! Bang!", "category": "game_2d", "menu": r"Games\Windows Games",
     "exe": r"C:\GAMES\BANGBANG\BANGBANG.EXE", "workdir": r"C:\GAMES\BANGBANG", "wait_ms": 4000},
]


def _extract_zip_into(zip_path: Path, dest: Path, strip_prefix: str = "") -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename.replace("\\", "/")
            if strip_prefix:
                if not rel.lower().startswith(strip_prefix.lower()):
                    continue
                rel = rel[len(strip_prefix) :]
            out = dest / rel.lstrip("/")
            if not out.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Archive member outside extraction directory")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(info.filename))


def phase_stage_games(wd: Path, base_disk: Path, deluxe_disk: Path) -> None:
    """Clone Base disk -> Deluxe disk and populate C:\\GAMES plus staged installer dirs."""
    print(f"[win98/deluxe] Cloning {base_disk} -> {deluxe_disk}...", flush=True)
    subprocess.run(["cp", "--sparse=always", str(base_disk), str(deluxe_disk)], check=True)

    tmp = wd / "deluxe_tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)


    local_tmp = local_path(tmp)

    # Unpack Quake (resource.1 LHA) + NFS2SE + 3DMark99 + PSP50 and compile lego_dsound.dll locally
    shutil.copy2(SOURCES / "games/quake106.zip", tmp / "quake106.zip")
    shutil.copy2(SOURCES / "games/NFS2SEA.EXE", tmp / "NFS2SEA.EXE")
    shutil.copy2(SOURCES / "apps/3DMark99Max.exe", tmp / "3DMark99Max.exe")
    shutil.copy2(SOURCES / "apps/psp50.zip", tmp / "psp50.zip")
    shutil.copy2(HERE / "lego_dsound.c", tmp / "lego_dsound.c")
    shutil.copy2(HERE / "lego_dsound.def", tmp / "lego_dsound.def")
    run_local(
        f"""
set -euo pipefail
mkdir -p {local_tmp}/QUAKE {local_tmp}/NFS2SE {local_tmp}/3DMARK_INST {local_tmp}/PSP50_INST
7z x -y {local_tmp}/quake106.zip -o{local_tmp}/q_tmp >/dev/null
7z x -y {local_tmp}/q_tmp/resource.1 -o{local_tmp}/QUAKE >/dev/null
7z x -y {local_tmp}/NFS2SEA.EXE -o{local_tmp}/NFS2SE >/dev/null || true
7z x -y {local_tmp}/3DMark99Max.exe -o{local_tmp}/3DMARK_INST >/dev/null || true
7z x -y {local_tmp}/psp50.zip -o{local_tmp}/PSP50_INST >/dev/null
i686-w64-mingw32-gcc -shared -O2 -Wall -Wextra -Werror -static-libgcc -Wl,--kill-at \
    {local_tmp}/lego_dsound.c {local_tmp}/lego_dsound.def -o {local_tmp}/lego_dsound.dll
"""
    )

    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        games = c_root / "GAMES"
        games.mkdir(parents=True, exist_ok=True)
        sys_dir = c_root / "WINDOWS/SYSTEM"

        # 1. Quake (software mode; GLQuake excluded because 3dfxVGL crashes / MiniGL renders black)
        shutil.copytree(tmp / "QUAKE", games / "QUAKE", dirs_exist_ok=True)

        # 2. Quake II Test (3dfx OpenGL using authentic MiniGL 3dfxgl.dll + local PCM DSOUND shim)
        _extract_zip_into(SOURCES / "games/q2_test.zip", games / "QUAKE2")
        shutil.copy2(tmp / "lego_dsound.dll", games / "QUAKE2/DSOUND.DLL")

        # 3. Need for Speed II SE Demo (3dfx Glide + local PCM DSOUND shim)
        shutil.copytree(tmp / "NFS2SE", games / "NFS2SE", dirs_exist_ok=True)
        shutil.copy2(tmp / "lego_dsound.dll", games / "NFS2SE/DSOUND.DLL")

        # 4. Portable Windows / DOS Games
        _extract_zip_into(SOURCES / "games/hover95.zip", games / "HOVER", strip_prefix="HOVER!/")
        _extract_zip_into(SOURCES / "games/doom95.zip", games / "DOOM95")
        _extract_zip_into(SOURCES / "games/doom2.zip", games / "DOOM2")
        _extract_zip_into(SOURCES / "games/doom_sw.zip", games / "DOOM")
        _extract_zip_into(SOURCES / "games/duke3d.zip", games / "DUKE3D", strip_prefix="DUKE3D/")
        _extract_zip_into(SOURCES / "games/wolf3d.zip", games / "WOLF3D", strip_prefix="Wolf3D/WOLF3D/WOLF3D/")
        _extract_zip_into(SOURCES / "games/keen4.zip", games / "KEEN4", strip_prefix="CKeen4/")
        _extract_zip_into(SOURCES / "games/pop.zip", games / "PRINCE", strip_prefix="Ppersia/")
        _extract_zip_into(SOURCES / "games/scorch.zip", games / "SCORCH", strip_prefix="Scorched/")
        _extract_zip_into(SOURCES / "games/civilization.zip", games / "CIV")
        _extract_zip_into(SOURCES / "games/oregon.zip", games / "OREGON", strip_prefix="oregont/")
        _extract_zip_into(SOURCES / "games/simcity1989.zip", games / "SIMCITY", strip_prefix="SimCity/")
        _extract_zip_into(SOURCES / "games/SKIFREE.ZIP", games / "SKIFREE")
        _extract_zip_into(SOURCES / "games/rodents_revenge.zip", games / "RODENT")
        _extract_zip_into(SOURCES / "games/TETRIS.zip", games / "TETRIS")
        _extract_zip_into(SOURCES / "games/bangbang.zip", games / "BANGBANG")

        # WEP + Entertainment Pack puzzles
        _extract_zip_into(SOURCES / "games/WEP.zip", games / "WEP", strip_prefix="WEP/")
        for wz in ("chips_challenge.zip", "win3_JezzBall.zip", "win3_PipeDr3x.zip", "win3_Taipei.zip", "win3_TetraVex.zip", "win3_WinTrek.zip"):
            _extract_zip_into(SOURCES / "games" / wz, games / "WEP")
        _extract_zip_into(SOURCES / "games/win3_CasWin1.zip", games / "CASTLE")

        # SimCity 2000 directly from CD directory
        with mount_iso(SOURCES / "games/simcity2000.iso", wd / "mnt_sc2k") as sc_iso:
            sc_src = sc_iso / "win95/sc2k"
            if sc_src.exists():
                shutil.copytree(sc_src, games / "SC2K", dirs_exist_ok=True)

        # LEGO Island (1997, Mindscape) full diskless install + local DirectSound PCM shim (avoids Win98 VxD DSOUND crash)
        lego_iso_path = wd / "sources/lego_island.iso"
        if lego_iso_path.exists():
            lego_dst = games / "LEGOISLD"
            lego_dst.mkdir(parents=True, exist_ok=True)
            local_lego = local_path(lego_iso_path)
            local_ldst = local_path(tmp / "LEGO_EXT")
            run_local(
                f"mkdir -p {local_ldst} && "
                f"7z x -y {local_lego} \"DATA/DISK/*\" \"LEGO/*\" -o{local_ldst} >/dev/null"
            )
            disk_src = tmp / "LEGO_EXT/DATA/DISK"
            if disk_src.is_dir():
                shutil.copytree(disk_src, lego_dst, dirs_exist_ok=True)
            lego_cd = tmp / "LEGO_EXT/LEGO"
            if lego_cd.is_dir():
                shutil.copytree(lego_cd, lego_dst / "CD/LEGO", dirs_exist_ok=True)
            shutil.copy2(tmp / "lego_dsound.dll", lego_dst / "DSOUND.DLL")
            for dll in ("MFC42.DLL", "MSVCRT.DLL"):
                dp = lego_dst / dll
                if dp.exists() and not (sys_dir / dll).exists():
                    shutil.copy2(dp, sys_dir / dll)
            lego_reg = (
                "REGEDIT4\n\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Mindscape]\n\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Mindscape\\LEGO Island]\n"
                '"cdpath"="C:\\\\GAMES\\\\LEGOISLD\\\\CD"\n'
                '"diskpath"="C:\\\\GAMES\\\\LEGOISLD"\n'
                '"Full Screen"="YES"\n'
                '"Display Bit Depth"="16"\n'
                '"3DSound"="NO"\n'
                '"Music"="YES"\n'
                '"3D Device Name"="RGB Emulation"\n'
                '"3D Device ID"="0 0xa4665c60 0x11cf2673 0xaa001aa3 0x5633b900"\n'
                '"Flip Surfaces"="NO"\n'
                '"Back Buffers in Video RAM"="NO"\n'
                '"Wide View Angle"="YES"\n'
                '"Draw Cursor"="NO"\n'
                '"Island Quality"="2"\n'
                '"Island Texture"="1"\n'
                '"UseJoystick"="NO"\n'
                '"JoystickIndex"="-1"\n'
            )
            write_dos_text(c_root / "RBQA/LEGO.REG", lego_reg)

        # Stage GUI app/game installers cleanly under C:\INSTALL\ (deleted after install)
        inst = c_root / "INSTALL"
        inst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCES / "apps/winamp295.exe", inst / "winamp295.exe")
        shutil.copy2(SOURCES / "apps/wz32v800.exe", inst / "wz32v800.exe")
        shutil.copy2(SOURCES / "apps/netscape47_32.exe", inst / "netscape47.exe")
        shutil.copy2(SOURCES / "games/SCDEMO.EXE", inst / "scdemo.exe")
        shutil.copytree(tmp / "3DMARK_INST", inst / "3DMARK", dirs_exist_ok=True)
        shutil.copytree(tmp / "PSP50_INST", inst / "PSP50", dirs_exist_ok=True)
        print("[win98/deluxe] Staged 2D/3dfx games and installers into C:\\GAMES & C:\\INSTALL.", flush=True)


def _run_cd_installer(wd: Path, disk_img: Path, tag: str, cdrom_iso: Path | None, bat_body: str, timeout: float = 900.0, extra_cd: Path | None = None) -> None:
    with mount_disk_p1(disk_img, wd / "mnt_deluxe") as c_root:
        _patch_msdos_sys(c_root, autoscan=0, bootmenu=0)
        rbqa = c_root / "RBQA"
        rbqa.mkdir(parents=True, exist_ok=True)
        _set_winini_run(c_root / "WINDOWS", "")
        _patch_msdos_sys(c_root, autoscan=0, bootmenu=0)
        write_dos_text(c_root / "CONFIG.SYS", "DEVICE=C:\\WINDOWS\\HIMEM.SYS /TESTMEM:OFF\nFILES=60\n")
        for wos in ("CONFIG.WOS", "AUTOEXEC.WOS"):
            wp = c_root / wos
            if wp.exists():
                wp.unlink()
        write_dos_text(c_root / "AUTOEXEC.BAT", AUTOEXEC_BASE_TEXT)
        body = bat_body.rstrip("\n")
        if f"RB_{tag}_DONE" in body and "> COM1" not in body:
            body = body.replace(f"ECHO RB_{tag}_DONE", f"ECHO RB_{tag}_DONE > COM1")
        write_dos_text(rbqa / f"INST_{tag}.BAT", body + "\n")
        write_dos_text(
            rbqa / "PRE.REG",
            "REGEDIT4\n\n"
            "[-HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\RunOnce]\n\n"
            "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\RunOnce]\n"
            f'"01Inst"="COMMAND.COM /C C:\\\\RBQA\\\\INST_{tag}.BAT"\n',
        )

    run_dir = wd / f"dlx_run_{tag}"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    pwr_sock = wd / f"dlx_pwr_{tag}.sock"
    pwr_stop, _ = start_mock_power_server(pwr_sock, {
        "type": "battery", "present": True, "ac": True, "charging": False,
        "percent": 100, "time_to_empty_min": 0, "voltage_mv": 12400,
    })
    dlx_cd: dict[str, float] = {}

    def dlx_cool(k: str, sec: float = 4.0) -> bool:
        now = time.monotonic()
        if now - dlx_cd.get(k, 0.0) < sec:
            return False
        dlx_cd[k] = now
        return True

    try:
        done = False
        last_txt = ""
        key_sent = False
        sc_clicked_at = 0.0
        deadline = time.monotonic() + timeout
        for attempt in range(1, 5):
            if done or time.monotonic() >= deadline:
                break
            serial_log = run_dir / f"serial_{attempt}.log"
            desktop_seen_at = 0.0
            with QemuSession(
                disk_img,
                run_dir,
                qemu_bin=str(QEMU_R1_BIN),
                rom_dir=str(QEMU_R1_SHARE),
                bios_file=str(QEMU_R1_BIOS),
                acpi_battery_aml=str(QEMU_R1_ACPI),
                battery_sock=str(pwr_sock),
                cdrom=str(cdrom_iso) if cdrom_iso else None,
                accel="tcg,tb-size=512",
                pci_hostd_order=True,
                cpu="pentium2",
                ram_mb=128,
                vga="std",
                boot="c",
                nic="pcnet",
                sound="es1370",
                usb_tablet=True,
                vmmouse=False,
                voodoo2=True,
                voodoo2_gl="off",
                serial_log=str(serial_log),
                drive_cache="unsafe",
                extra_args=["-no-reboot"] + (["-drive", f"if=ide,index=3,media=cdrom,readonly=on,file={extra_cd}"] if extra_cd else []),
            ) as q:
                ppm = q.work_dir / f"{tag}_poll.ppm"
                png = q.work_dir / f"{tag}_now.png"
                while time.monotonic() < deadline:
                    assert q.proc is not None
                    if q.proc.poll() is not None:
                        print(f"[deluxe/{tag}] boot #{attempt} exited rc={q.proc.returncode}", flush=True)
                        break
                    if serial_log.exists() and f"RB_{tag}_DONE" in serial_log.read_text(errors="ignore"):
                        done = True
                        break
                    txt = q.ocr(ppm_path=ppm, psm=6)
                    ppm_to_png(ppm, png)
                    compact = " | ".join(line.strip() for line in txt.splitlines() if line.strip())
                    if compact != last_txt:
                        print(f"[deluxe/{tag}] Installer dialog changed", flush=True)
                        last_txt = compact
                    _win_dialog_tick(q, txt)
                    if attempt >= 2 and re.search(r"My Computer|Recycle Bin", txt, re.I) and not re.search(r"Setup|Wizard|Install|Copy|Password|Restart", txt, re.I):
                        if desktop_seen_at == 0.0:
                            desktop_seen_at = time.monotonic()
                        elif time.monotonic() - desktop_seen_at >= 8.0:
                            print(f"[deluxe/{tag}] Post-reboot desktop settled cleanly.", flush=True)
                            done = True
                            break
                    else:
                        desktop_seen_at = 0.0
                    if re.search(r"Are you sure you want to exit|Quit Setup|Setup is not yet complete", txt, re.I):
                        if dlx_cool("no_exit", 4.0):
                            q.send_key(["alt", "n"])
                    elif re.search(r"Please wait while|extracts the files|Installing Netscape|Setup is preparing|performing the requested operations|Copying Files|Copying program files|Installing Plus|Searching for installed|Checking for Necessary Disk Space|Get the most out of Microsoft|registering your|Welcome to Microsoft Office 97|Updating System", txt, re.I):
                        pass
                    elif tag in ("OFF97", "SC2K") and re.search(r"was completed.{0,40}successfully|completed successfully|Setup is complete|has finished installing SimCity|Setup Complete", txt, re.I | re.S):
                        if dlx_cool("completed_ok", 5.0):
                            q.send_key(["ret"])
                            time.sleep(6.0)
                            done = True
                            break
                    elif re.search(r"Installation complete|Exit\s+I[nm]staller|Uninstall Starcraft", txt, re.I):
                        if dlx_cool("sc_exit", 5.0):
                            q.mouse_click(9280, 24149)
                            time.sleep(0.3)
                            q.send_key(["alt", "f4"])
                    elif re.search(r"Install Starcraft\s*Shareware", txt, re.I):
                        if sc_clicked_at == 0.0:
                            if dlx_cool("sc_inst", 5.0):
                                q.mouse_click(13440, 16896)
                                sc_clicked_at = time.monotonic()
                        elif time.monotonic() - sc_clicked_at > 20.0:
                            if dlx_cool("sc_exit2", 5.0):
                                q.mouse_click(9280, 24149)
                    elif re.search(r"Enter your Name and Email Address", txt, re.I):
                        if dlx_cool("ns_prof_name", 6.0):
                            q.send_text("RetroBoot User")
                            time.sleep(0.2)
                            q.send_key(["tab"])
                            time.sleep(0.2)
                            q.send_text("user@example.com")
                            time.sleep(0.2)
                            q.send_key(["ret"])
                    elif re.search(r"Creating a New Profile", txt, re.I):
                        if dlx_cool("ns_prof", 5.0):
                            q.send_key(["ret"])
                    elif re.search(r"Desktop Themes|Maintenance Wizard", txt, re.I) and not re.search(r"Plus! 98 Setup", txt, re.I):
                        if dlx_cool("plus_post", 4.0):
                            q.send_key(["alt", "f4"])
                    elif re.search(r"scan your system for viruses", txt, re.I):
                        if dlx_cool("skip_vscan", 5.0):
                            q.send_key(["down"])
                            time.sleep(0.2)
                            q.send_key(["ret"])
                    elif re.search(r"Virus Scanning", txt, re.I):
                        pass
                    elif re.search(r"Product Key|Serial Number|CD Key", txt, re.I) and not key_sent:
                        key_name = {"PLUS98": "RB_PLUS98_KEY", "OFF97": "RB_OFF97_KEY"}.get(tag)
                        if not key_name:
                            raise RuntimeError(f"Unexpected license dialog for {tag}")
                        off_key = load_env_key(key_name).replace("-", "")
                        q.send_text(off_key)
                        time.sleep(0.3)
                        q.send_key(["ret"])
                        key_sent = True
                    elif re.search(r"User Registration Information|Number of PCs|Business Title", txt, re.I):
                        if dlx_cool("mcafee_reg", 4.0):
                            q.mouse_move_abs(17216, 25556)
                            time.sleep(0.15)
                            q.mouse_click(17216, 25556)
                            time.sleep(0.2)
                            q.send_key(["esc"])
                    elif re.search(r"McAfee VirusScan|Secure Cast|Welcome to McAfee|VShield", txt, re.I):
                        if dlx_cool("mcafee_close", 4.0):
                            q.send_key(["alt", "f4"])
                    elif re.search(r"Welcome to the Microsoft Office 97", txt, re.I):
                        if dlx_cool("off97_welcome", 4.0):
                            q.mouse_move_abs(13728, 23508)
                            time.sleep(0.15)
                            q.mouse_click(13728, 23508)
                    elif re.search(r"Name and Organization", txt, re.I):
                        if dlx_cool("off97_name", 4.0):
                            q.send_key(["ret"])
                    elif re.search(r"Locate Directory|Select the drive or directory", txt, re.I):
                        if re.search(r"e:\\", txt, re.I):
                            if dlx_cool("off97_drive_ok", 4.0):
                                q.send_key(["ret"])
                        elif dlx_cool("off97_drive_e", 6.0):
                            q.send_key(["alt", "v"])
                            time.sleep(0.3)
                            q.send_key(["e"])
                            time.sleep(0.3)
                            q.send_key(["ret"])
                    elif re.search(r"Upgrade Check|eligible for this upgrade|qualifying product", txt, re.I):
                        if dlx_cool("off97_upgrade", 4.0):
                            q.send_key(["ret"])
                    elif re.search(r"Run from CD|Custom.*Typical|Typical.*Custom", txt, re.I):
                        if dlx_cool("off97_typical", 4.0):
                            q.send_key(["alt", "t"])
                            time.sleep(0.2)
                            q.send_key(["ret"])
                    elif re.search(r"I Agree|Do you accept|License Agreement", txt, re.I):
                        if dlx_cool("agree", 4.0):
                            q.send_key(["alt", "a"])
                            time.sleep(0.2)
                            q.send_key(["alt", "y"])
                            time.sleep(0.2)
                            q.send_key(["ret"])
                    elif re.search(r"WinZip.*Wizard|Select \"Wizard\" or \"Classic\"|Winzip Classic", txt, re.I):
                        if dlx_cool("winzip_wiz", 4.0):
                            q.send_key(["alt", "f4"])
                    elif re.search(r"restart my computer later|restart your computer now|Yes, I want to restart|Must Restart", txt, re.I):
                        if dlx_cool("reboot_opt", 5.0):
                            q.send_key(["ret"])
                    elif re.search(r"Readme\.txt - Notepad|Notepad", txt, re.I):
                        if dlx_cool("notepad_close", 4.0):
                            q.send_key(["alt", "f4"])
                    elif re.search(r"Purchase Later|Register 3D\s*Mark", txt, re.I):
                        if dlx_cool("purchase_later", 4.0):
                            q.send_key(["alt", "p"])
                    elif re.search(r"Would you like to view|View.*ReadMe|Release Notes|Register.*Online|Online Registration", txt, re.I):
                        if dlx_cool("readme_skip", 4.0):
                            q.send_key(["alt", "n"])
                            time.sleep(0.2)
                            q.send_key(["esc"])
                    elif re.search(r"Setup Options|Select the type of Setup|Select the options you want|Setup is finished setting up Plus", txt, re.I):
                        if dlx_cool("plus_opts", 4.0):
                            q.send_key(["alt", "n"])
                            time.sleep(0.2)
                            q.send_key(["ret"])
                    elif re.search(r"Create Shortcut|Confirm Name|Product Identification|Choose Language|English \(", txt, re.I):
                        if dlx_cool("confirm_ok", 4.0):
                            q.send_key(["ret"])
                    elif re.search(
                        r"strongly recommended that you exit|Click Next to continue|Netscape Communicator|"
                        r"Choose Setup Type|Choose Destination|Select Program Folder|Start Copying Files|"
                        r"Select Destination Directory|Destination Directory|Please select a directory|Select Components|Ready to Install|successfully installed|"
                        r"Choose Installation Option|Enter Your Name|fearless leader|Folder Selection|Setup has finished|"
                        r"Welcome|\bNext\b|Install Now|Continue|Typical|Complete|Finish|Close|OK|\bYes\b",
                        txt,
                        re.I,
                    ):
                        if dlx_cool("wizard_ok", 4.0):
                            q.send_key(["ret"])
                    elif tag == "SC2K" and re.search(r"Special Edition Set|OLD WAYS ARE THE BEST|WELL, OK", txt, re.I) and not re.search(r"Copying", txt, re.I):
                        if dlx_cool("sc2k_next", 6.0):
                            q.send_key(["ret"])
                    time.sleep(3.5)
                if done:
                    # Dismiss login/residual dialog before ACPI powerdown so shutdown never stalls
                    for _ in range(5):
                        dtxt = q.ocr(ppm_path=ppm, psm=6)
                        if re.search(r"Password|Log On|Must Restart|System Settings", dtxt, re.I):
                            _win_dialog_tick(q, dtxt)
                            time.sleep(1.5)
                        else:
                            break
                    q.powerdown()
                    try:
                        q.wait_exit(timeout=60.0)
                    except subprocess.TimeoutExpired:
                        dtxt = q.ocr(ppm_path=ppm, psm=6)
                        _win_dialog_tick(q, dtxt)
                        q.send_key(["ret"])
                        time.sleep(1.5)
                        q.powerdown()
                        q.wait_exit(timeout=45.0)
        if not done:
            raise TimeoutError(f"Deluxe installer {tag} timeout")
    finally:
        pwr_stop.set()

    with mount_disk_p1(disk_img, wd / "mnt_deluxe") as c_root:
        _set_winini_run(c_root / "WINDOWS", "")


def _vfat_exists(root: Path, rel: str) -> bool:
    cur = root
    for part in rel.replace("\\", "/").strip("/").split("/"):
        if not cur.is_dir():
            return False
        hit = next((p for p in cur.iterdir() if p.name.lower() == part.lower()), None)
        if hit is None:
            return False
        cur = hit
    return cur.exists()


def _build_gta2_reg() -> str:
    """Return Windows 98 .reg text configuring GTA2 for 800x600 3dfx Glide and ES1370 audio."""
    lines = ["REGEDIT4", ""]
    for root in (
        r"HKEY_LOCAL_MACHINE\SOFTWARE\DMA Design Ltd\GTA2",
        r"HKEY_CURRENT_USER\Software\DMA Design Ltd\GTA2",
    ):
        lines.extend([
            f"[{root}]",
            "",
            f"[{root}\\Screen]",
            '"video_driver_name"="3dfx.dll"',
            '"video_driver_index"=dword:00000001',
            '"window_width"=dword:00000320',
            '"window_height"=dword:00000258',
            '"full_width"=dword:00000320',
            '"full_height"=dword:00000258',
            '"min_width"=dword:00000320',
            '"min_height"=dword:00000258',
            '"max_width"=dword:00000320',
            '"max_height"=dword:00000258',
            '"start_mode"=dword:00000000',
            '"lighting"=dword:00000001',
            '"exploding_on"=dword:00000001',
            '"gamma"=dword:0000000a',
            '"max_frame_rate"=dword:00000001',
            '"special_recognition"=dword:00000001',
            '"triple_buffer"=dword:00000000',
            "",
            f"[{root}\\Option]",
            '"do_play_movie"=dword:00000000',
            "",
            f"[{root}\\Sound]",
            '"sfx_vol"=dword:0000007f',
            '"cd_vol"=dword:0000007f',
            '"audio_3d"=dword:00000000',
            '"sound_card"=dword:00000001',
            "",
            f"[{root}\\Debug]",
            '"skip_frontend"=dword:00000000',
            '"do_test"=dword:00000000',
            "",
        ])
    return "\n".join(lines)


def _install_gta2(wd: Path, deluxe_disk: Path) -> None:
    """Extract Rockstar Classics GTA2 SFX installer, run setup in Win98, relocate to C:\\GAMES\\GTA2, and apply registry."""
    exe = SOURCES / "gta2_20200403_GTA2.exe"
    if not exe.exists():
        raise FileNotFoundError(f"Missing GTA2 installer: {exe}")
    stage = wd / "gta2_stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)
    subprocess.run(["7z", "x", "-y", str(exe), f"-o{stage}"], check=True)
    disk1 = stage / "Disk1"
    iso_path = stage / "gta2_cd.iso"
    subprocess.run(["genisoimage", "-J", "-r", "-V", "GTA2", "-o", str(iso_path), str(disk1)], check=True)
    _run_cd_installer(
        wd, deluxe_disk, "GTA2", iso_path,
        "@ECHO OFF\nD:\nCD \\\nSTART /WAIT D:\\setup.exe\nECHO RB_GTA2_SETUP_DONE > COM1\n",
        timeout=900.0,
    )
    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        src = c_root / "Program Files/Rockstar Games/GTA2"
        dst = c_root / "GAMES/GTA2"
        if src.is_dir() and not dst.is_dir():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        for junk in (
            c_root / "Program Files/Rockstar Games",
            c_root / "WINDOWS/Start Menu/Programs/Rockstar Games",
        ):
            if junk.is_dir():
                shutil.rmtree(junk)
        # GTA2 uses mss32.dll + system DSOUND.DLL; lego_dsound.dll triggers a DirectX version error.
        bad_ds = dst / "DSOUND.DLL"
        if bad_ds.exists():
            bad_ds.unlink()
        rbqa = c_root / "RBQA"
        rbqa.mkdir(parents=True, exist_ok=True)
        write_dos_text(rbqa / "GTA2.REG", _build_gta2_reg())
    _run_cd_installer(
        wd, deluxe_disk, "GTA2REG", None,
        "@ECHO OFF\nREGEDIT /S C:\\RBQA\\GTA2.REG\nECHO RB_GTA2_REG_DONE > COM1\n",
        timeout=240.0,
    )
    shutil.rmtree(stage, ignore_errors=True)


def phase_install_apps(wd: Path, deluxe_disk: Path) -> None:
    """Install Plus! 98, Office 97, Netscape 4.7, Winamp 2.95, WinZip 8.0, PSP 5, 3DMark99, StarCraft Demo, RCT, SimCity 2000 & GTA II."""
    def _has(rel: str) -> bool:
        with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
            return _vfat_exists(c_root, rel)

    if not _has("Program Files/Winamp/winamp.exe") or not _has("Program Files/WinZip/winzip32.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "WINAMP_ZIP", None,
            "@ECHO OFF\n"
            "IF EXIST C:\\RBQA\\LEGO.REG REGEDIT /S C:\\RBQA\\LEGO.REG\n"
            "START /WAIT C:\\INSTALL\\winamp295.exe /S\n"
            "START /WAIT C:\\INSTALL\\wz32v800.exe /auto\n"
            "ECHO RB_WINAMP_ZIP_DONE > COM1\n",
            timeout=300.0,
        )
    if not _has("Program Files/Netscape/Communicator/Program/netscape.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "NETSCAPE", None,
            "@ECHO OFF\n"
            "IF EXIST C:\\RBQA\\LEGO.REG REGEDIT /S C:\\RBQA\\LEGO.REG\n"
            "START /WAIT C:\\INSTALL\\netscape47.exe\n"
            "ECHO RB_NETSCAPE_DONE > COM1\n",
            timeout=600.0,
        )
    if not _has("Program Files/Paint Shop Pro 5/psp.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "PSP50", None,
            "@ECHO OFF\n"
            "START /WAIT C:\\INSTALL\\PSP50\\SETUP.EXE\n"
            "ECHO RB_PSP50_DONE > COM1\n",
            timeout=600.0,
        )
    if not _has("Program Files/3DMark 99 Max/3dmark.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "3DMARK", None,
            "@ECHO OFF\n"
            "START /WAIT C:\\INSTALL\\3DMARK\\Setup.exe -SMS\n"
            "ECHO RB_3DMARK_DONE > COM1\n",
            timeout=600.0,
        )
    if not _has("Program Files/Starcraft Shareware(ED)/Starcraft.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "SCDEMO", None,
            "@ECHO OFF\n"
            "START /WAIT C:\\INSTALL\\scdemo.exe\n"
            "ECHO RB_SCDEMO_DONE > COM1\n",
            timeout=600.0,
        )
    if not _has("Program Files/Plus!/Spider/spider.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "PLUS98", SOURCES / "plus/plus98.iso",
            "@ECHO OFF\n"
            "START /WAIT D:\\plus98\\setup.exe /is /iv\n"
            "ECHO RB_PLUS98_DONE > COM1\n",
            timeout=900.0,
        )
    if not _has("Program Files/Microsoft Office/Office/winword.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "OFF97", SOURCES / "apps/office97.iso",
            "@ECHO OFF\n"
            "D:\n"
            "CD \\\n"
            "START D:\\setup.exe\n",
            timeout=900.0,
            extra_cd=SOURCES / "apps/office95.iso",
        )
    if not _has("Program Files/Maxis/SimCity 2000/SimCity.exe"):
        _run_cd_installer(
            wd, deluxe_disk, "SC2K", SOURCES / "games/simcity2000.iso",
            "@ECHO OFF\n"
            "D:\n"
            "CD \\win95\n"
            "START D:\\win95\\setup.exe\n",
            timeout=600.0,
        )
    if not _has("GAMES/GTA2/gta2.exe"):
        _install_gta2(wd, deluxe_disk)


def _run_audit_boot(
    wd: Path,
    deluxe_disk: Path,
    items: list[dict[str, object]],
    shots: Path,
    gl_mode: str,
    tag: str = "audit",
) -> list[dict[str, object]]:
    """Run one QEMU boot auditing ``items`` (pre-3D -> 1024x768x32 reset -> 2D/apps -> DOS)."""
    rbqa_src = HERE / "rbqa98.exe"
    if not rbqa_src.exists():
        rbqa_src = wd / "rbqa98.exe"
    rbaudit_src = HERE / "rbaudit.exe"
    if not rbaudit_src.exists():
        rbaudit_src = wd / "rbaudit.exe"

    serial_log = wd / f"{tag}_serial.log"
    if serial_log.exists():
        serial_log.unlink()

    pre_ids: set[str] = set()
    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        rbqa = c_root / "RBQA"
        rbqa.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rbqa_src, rbqa / "rbqa98.exe")
        shutil.copy2(rbaudit_src, rbqa / "rbaudit.exe")

        bat_lines = ["@ECHO OFF", "IF EXIST C:\\RBQA\\AUDIT.LOG DEL C:\\RBQA\\AUDIT.LOG"]
        if (rbqa / "UI_PREF.REG").exists():
            bat_lines.append("REGEDIT /S C:\\RBQA\\UI_PREF.REG")
        if (rbqa / "LEGO.REG").exists():
            bat_lines.append("REGEDIT /S C:\\RBQA\\LEGO.REG")
        if (c_root / "GAMES/SC2K").exists():
            bat_lines.append("REGEDIT /S C:\\RBQA\\SC2K.REG")
        if (rbqa / "GTA2.REG").exists():
            bat_lines.append("REGEDIT /S C:\\RBQA\\GTA2.REG")

        pre_lst: list[str] = []
        lst_lines: list[str] = []
        dos_cmds: list[str] = []
        for item in items:
            gid = str(item["id"])
            win_exe = str(item["exe"])
            args_str = str(item.get("args", "")).strip()
            cmdline = f"{win_exe} {args_str}".strip()
            if item.get("dos"):
                # Separate rbqa98.exe processes avoid Win98 CONAGENT multi-console hang.
                dos_cmds.append(
                    f'C:\\RBQA\\rbqa98.exe launch-test "{gid}" "{cmdline}" "{item["workdir"]}" {item["wait_ms"]}'
                )
            elif gid in pre_ids:
                pre_lst.append(f'{gid}|{cmdline}|{item["workdir"]}|{item["wait_ms"]}')
            else:
                lst_lines.append(f'{gid}|{cmdline}|{item["workdir"]}|{item["wait_ms"]}')

        if pre_lst:
            write_dos_text(rbqa / "PRE3D.LST", "\n".join(pre_lst) + "\n")
            bat_lines.append("C:\\RBQA\\rbaudit.exe C:\\RBQA\\PRE3D.LST >> C:\\RBQA\\AUDIT.LOG")
            bat_lines.append("C:\\RBQA\\rbqa98.exe set-display 1024 768 32 >> C:\\RBQA\\AUDIT.LOG")
        if lst_lines:
            write_dos_text(rbqa / "AUDIT.LST", "\n".join(lst_lines) + "\n")
            bat_lines.append("C:\\RBQA\\rbaudit.exe C:\\RBQA\\AUDIT.LST >> C:\\RBQA\\AUDIT.LOG")
        bat_lines.extend(dos_cmds)
        bat_lines.append("ECHO RB_AUDIT_DONE > COM1")
        write_dos_text(rbqa / "AUDIT.BAT", "\n".join(bat_lines) + "\n")
        _set_winini_run(c_root / "WINDOWS", "")
        _patch_msdos_sys(c_root, autoscan=0, bootmenu=0)
        write_dos_text(c_root / "CONFIG.SYS", "DEVICE=C:\\WINDOWS\\HIMEM.SYS /TESTMEM:OFF\nFILES=60\n")
        for wos in ("CONFIG.WOS", "AUTOEXEC.WOS"):
            wp = c_root / wos
            if wp.exists():
                wp.unlink()
        write_dos_text(c_root / "AUTOEXEC.BAT", AUTOEXEC_BASE_TEXT)
        write_dos_text(
            rbqa / "PRE.REG",
            "REGEDIT4\n\n"
            "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run]\n"
            '"RealTray"=-\n'
            '"VsecomrEXE"=-\n'
            '"Vshwin32EXE"=-\n\n'
            "[-HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\RunOnce]\n\n"
            "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\RunOnce]\n"
            '"01Audit"="START /MIN COMMAND.COM /C C:\\\\RBQA\\\\AUDIT.BAT"\n',
        )

    audit_run = wd / f"{tag}_run"
    if audit_run.exists():
        shutil.rmtree(audit_run)
    audit_run.mkdir(parents=True)
    pwr_sock = wd / f"{tag}_pwr.sock"
    pwr_stop, _ = start_mock_power_server(pwr_sock, {
        "type": "battery", "present": True, "ac": True, "charging": False,
        "percent": 100, "time_to_empty_min": 0, "voltage_mv": 12400,
    })
    seen_launched: set[str] = set()
    try:
        with QemuSession(
            deluxe_disk,
            audit_run,
            qemu_bin=str(QEMU_R1_BIN),
            rom_dir=str(QEMU_R1_SHARE),
            bios_file=str(QEMU_R1_BIOS),
            acpi_battery_aml=str(QEMU_R1_ACPI),
            battery_sock=str(pwr_sock),
            accel="tcg,tb-size=512",
            pci_hostd_order=True,
            cpu="pentium2",
            ram_mb=128,
            vga="std",
            boot="c",
            nic="pcnet",
            sound="es1370",
            usb_tablet=True,
            vmmouse=False,
            voodoo2=True,
            voodoo2_gl=gl_mode,
            serial_log=str(serial_log),
            drive_cache="unsafe",
            extra_args=["-no-reboot"],
        ) as q:
            ppm = q.work_dir / "audit.ppm"
            wait_by_id = {str(x["id"]): int(x["wait_ms"]) for x in items}
            deadline = time.monotonic() + max(900.0, len(items) * 40.0)
            while time.monotonic() < deadline:
                assert q.proc is not None
                if q.proc.poll() is not None:
                    print(f"[{tag}] QEMU exited unexpectedly rc={q.proc.returncode}", flush=True)
                    break
                sdata = serial_log.read_text(errors="ignore") if serial_log.exists() else ""
                for line in sdata.splitlines():
                    m = re.match(r"^LAUNCHED (\S+) pid=(\d+)", line.strip())
                    if m and m.group(1) not in seen_launched:
                        gid = m.group(1)
                        seen_launched.add(gid)
                        shot_delay = max(2.0, min(19.0, wait_by_id.get(gid, 4000) / 1000.0 - 4.0))
                        time.sleep(shot_delay)
                        if q.proc.poll() is not None:
                            break
                        q.mouse_move_abs(16384, 16384)
                        q.send_key(["spc"])
                        time.sleep(0.5)
                        q.screendump(ppm)
                        ppm_to_png(ppm, shots / f"{gid}.png")
                if "RB_AUDIT_DONE" in sdata:
                    time.sleep(2.5)
                    break
                txt = q.ocr(ppm_path=ppm, psm=6)
                _win_dialog_tick(q, txt)
                time.sleep(0.5)
            else:
                raise TimeoutError(f"Win98 Deluxe {tag} timed out")
            if q.proc.poll() is None:
                for _ in range(4):
                    dtxt = q.ocr(ppm_path=ppm, psm=6)
                    if re.search(r"illegal operation|Close|Must Restart|Password", dtxt, re.I):
                        q.send_key(["ret"])
                        time.sleep(1.0)
                    else:
                        break
                q.powerdown()
                sd_deadline = time.monotonic() + 180.0
                while time.monotonic() < sd_deadline:
                    assert q.proc is not None
                    if q.proc.poll() is not None:
                        break
                    stxt = q.ocr(ppm_path=ppm, psm=6)
                    if re.search(r"Closing|cannot shut down|End Task|terminated|Yes", stxt, re.I):
                        q.send_key(["alt", "f4"])
                        time.sleep(0.25)
                        q.send_key(["ret"])
                    time.sleep(1.0)
                if q.proc.poll() is None:
                    q.wait_exit(timeout=30.0)
    finally:
        pwr_stop.set()

    sdata = serial_log.read_text(errors="ignore") if serial_log.exists() else ""
    results: list[dict[str, object]] = []
    for item in items:
        gid = str(item["id"])
        m = re.search(rf"^EXITED {re.escape(gid)} alive=(\d+) clean=(\d+) rc=(\d+)", sdata, re.M)
        ok = bool(m and (m.group(1) == "1" or m.group(2) == "1") and (shots / f"{gid}.png").exists())
        results.append({
            "id": gid,
            "name": item["name"],
            "category": item["category"],
            "ok": ok,
            "screenshot": str(shots / f"{gid}.png"),
            "detail": m.group(0) if m else "MISSING_EXIT",
        })
    return results


def _stage_deluxe_icons(wd: Path, c_root: Path) -> None:
    """Generate/extract all 14 multi-res game & folder .ico files into C:\\GAMES\\ICONS\\ locally."""
    ico_stage = wd / "icons_stage"
    if ico_stage.exists():
        shutil.rmtree(ico_stage)
    (ico_stage / "GAMES/WOLF3D").mkdir(parents=True, exist_ok=True)
    (ico_stage / "GAMES/SCORCH").mkdir(parents=True, exist_ok=True)
    (ico_stage / "GAMES/DOOM95").mkdir(parents=True, exist_ok=True)
    for src_rel in ("GAMES/WOLF3D/WOLF.ICO", "GAMES/SCORCH/SCORCH.ICO", "GAMES/DOOM95/DOOM95.EXE"):
        src_p = c_root / src_rel
        if src_p.exists():
            shutil.copy2(src_p, ico_stage / src_rel)
    bi_src = HERE / "build_icons.py"
    if not bi_src.exists():
        bi_src = wd / "build_icons.py"
    shutil.copy2(bi_src, ico_stage / "build_icons.py")


    local_stage = local_path(ico_stage)
    run_local(f"python3 {local_stage}/build_icons.py {local_stage}")
    dst_icons = c_root / "GAMES/ICONS"
    dst_icons.mkdir(parents=True, exist_ok=True)
    for ico in (ico_stage / "GAMES/ICONS").glob("*.ico"):
        shutil.copy2(ico, dst_icons / ico.name)


def _stage_plus98_wallpaper_bmp(wd: Path, c_root: Path) -> bool:
    """Convert Plus! 98 Windows 98 (high color) wallpaper JPG -> C:\\WINDOWS\\Plus98_Wallpaper.bmp."""
    src_jpg = c_root / "Program Files/Plus!/THEMES/Win98/wi_wallp.jpg"
    if not src_jpg.exists():
        return False
    wp_stage = wd / "wp_stage"
    if wp_stage.exists():
        shutil.rmtree(wp_stage)
    wp_stage.mkdir(parents=True)
    shutil.copy2(src_jpg, wp_stage / "wi_wallp.jpg")


    local_wp = local_path(wp_stage)
    run_local(
        f"python3 -c \"from PIL import Image; Image.open('{local_wp}/wi_wallp.jpg').convert('RGB').save('{local_wp}/Plus98_Wallpaper.bmp', 'BMP')\""
    )
    shutil.copy2(wp_stage / "Plus98_Wallpaper.bmp", c_root / "WINDOWS/Plus98_Wallpaper.bmp")
    return True


def _build_plus98_theme_reg() -> str:
    """Return REGEDIT4 patch activating the Plus! 98 'Windows 98 (high color)' theme & visual enhancements."""
    tdir = "C:\\\\Program Files\\\\Plus!\\\\THEMES\\\\Win98"
    return "\n".join([
        "REGEDIT4",
        "",
        "[HKEY_CURRENT_USER\\Software\\Microsoft\\Plus!\\Themes\\Current]",
        '@="C:\\\\Program Files\\\\Plus!\\\\THEMES\\\\Windows 98 (high color).Theme"',
        "",
        "[HKEY_CURRENT_USER\\Control Panel\\Desktop]",
        '"Wallpaper"="C:\\\\WINDOWS\\\\Plus98_Wallpaper.bmp"',
        '"WallpaperStyle"="2"',
        '"TileWallpaper"="0"',
        '"Pattern"="(None)"',
        '"FontSmoothing"="2"',
        '"DragFullWindows"="1"',
        '"ScreenSaveActive"="1"',
        '"ScreenSaveTimeOut"="600"',
        "",
        "[HKEY_CURRENT_USER\\Control Panel\\Desktop\\WindowMetrics]",
        '"Shell Icon BPP"="32"',
        '"IconMetrics"=hex:4c,00,00,00,4b,00,00,00,4b,00,00,00,01,00,00,00,f5,ff,ff,ff,00,00,00,00,00,00,00,00,00,00,00,00,90,01,00,00,00,00,00,00,00,00,00,00,54,61,68,6f,6d,61,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00',
        "",
        "[HKEY_CURRENT_USER\\Control Panel\\Colors]",
        '"ActiveTitle"="16 72 112"',
        '"Background"="33 146 220"',
        '"Hilight"="224 128 24"',
        '"HilightText"="255 255 255"',
        '"TitleText"="255 255 255"',
        '"Window"="255 255 255"',
        '"WindowText"="0 0 0"',
        '"Scrollbar"="192 192 192"',
        '"InactiveTitle"="0 64 0"',
        '"Menu"="192 192 192"',
        '"WindowFrame"="0 0 0"',
        '"MenuText"="0 0 0"',
        '"ActiveBorder"="192 192 192"',
        '"InactiveBorder"="192 192 192"',
        '"AppWorkspace"="205 162 82"',
        '"ButtonFace"="192 192 192"',
        '"ButtonShadow"="128 128 128"',
        '"GrayText"="128 128 128"',
        '"ButtonText"="0 0 0"',
        '"InactiveTitleText"="255 255 255"',
        '"ButtonHilight"="255 255 255"',
        '"ButtonDkShadow"="0 0 0"',
        '"ButtonLight"="224 224 224"',
        '"InfoText"="0 0 0"',
        '"InfoWindow"="255 255 225"',
        '"GradientActiveTitle"="32 144 216"',
        '"GradientInactiveTitle"="0 144 0"',
        "",
        "[HKEY_CURRENT_USER\\Control Panel\\Cursors]",
        '@="Windows 98 (high color)"',
        '"Scheme Source"=dword:00000001',
        f'"Arrow"="{tdir}\\\\wi_01Nor.cur"',
        f'"Help"="{tdir}\\\\wi_02Hel.cur"',
        f'"AppStarting"="{tdir}\\\\wi_03wor.cur"',
        f'"Wait"="{tdir}\\\\wi_04Bus.ani"',
        f'"NWPen"="{tdir}\\\\wi_07Han.cur"',
        f'"No"="{tdir}\\\\wi_08Una.cur"',
        f'"SizeNS"="{tdir}\\\\wi_10Ver.cur"',
        f'"SizeWE"="{tdir}\\\\wi_09Hor.cur"',
        f'"Crosshair"="{tdir}\\\\wi_05Pre.cur"',
        f'"IBeam"="{tdir}\\\\wi_06Tex.cur"',
        f'"SizeNWSE"="{tdir}\\\\wi_12Di2.cur"',
        f'"SizeNESW"="{tdir}\\\\wi_11Di1.cur"',
        f'"SizeAll"="{tdir}\\\\wi_13Mov.cur"',
        f'"UpArrow"="{tdir}\\\\wi_14Alt.cur"',
        "",
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\.Default\\.Current]",
        f'@="{tdir}\\\\wi_Defau.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\AppGPFault\\.Current]",
        f'@="{tdir}\\\\wi_Error.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\Maximize\\.Current]",
        f'@="{tdir}\\\\wi_Maxim.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\MenuCommand\\.Current]",
        f'@="{tdir}\\\\wi_MenuC.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\MenuPopup\\.Current]",
        f'@="{tdir}\\\\wi_MenuP.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\Minimize\\.Current]",
        f'@="{tdir}\\\\wi_Minim.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\MailBeep\\.Current]",
        f'@="{tdir}\\\\wi_NMail.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\RestoreDown\\.Current]",
        f'@="{tdir}\\\\wi_RestD.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\RestoreUp\\.Current]",
        f'@="{tdir}\\\\wi_RestU.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\RingIn\\.Current]",
        f'@="{tdir}\\\\wi_RingI.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\Ringout\\.Current]",
        f'@="{tdir}\\\\wi_RingO.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemAsterisk\\.Current]",
        f'@="{tdir}\\\\wi_Aster.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemDefault\\.Current]",
        f'@="{tdir}\\\\wi_Syste.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemExclamation\\.Current]",
        f'@="{tdir}\\\\wi_Excla.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemExit\\.Current]",
        f'@="{tdir}\\\\wi_ExitW.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemHand\\.Current]",
        f'@="{tdir}\\\\wi_Criti.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemQuestion\\.Current]",
        f'@="{tdir}\\\\wi_Quest.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\.Default\\SystemStart\\.Current]",
        f'@="{tdir}\\\\wi_Start.wav"',
        "[HKEY_CURRENT_USER\\AppEvents\\Schemes\\Apps\\Explorer\\EmptyRecycleBin\\.Current]",
        f'@="{tdir}\\\\wi_empty.wav"',
        "",
    ])


def _set_system_ini_screensaver(win_dir: Path, scr_path: str) -> None:
    sys_ini = win_dir / "SYSTEM.INI"
    raw = sys_ini.read_text(encoding="latin1", errors="ignore") if sys_ini.exists() else "[boot]\r\n"
    out_lines: list[str] = []
    in_boot = False
    replaced = False
    for line in raw.splitlines():
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if in_boot and not replaced:
                out_lines.append(f"SCRNSAVE.EXE={scr_path}")
                replaced = True
            in_boot = st.lower() == "[boot]"
            out_lines.append(line)
        elif in_boot and st.lower().startswith("scrnsave.exe="):
            if not replaced:
                out_lines.append(f"SCRNSAVE.EXE={scr_path}")
                replaced = True
        else:
            out_lines.append(line)
    if not replaced:
        if not in_boot:
            out_lines.append("[boot]")
        out_lines.append(f"SCRNSAVE.EXE={scr_path}")
    write_dos_text(sys_ini, "\n".join(out_lines) + "\n")


def _set_win_ini_wallpaper(win_dir: Path, bmp_path: str) -> None:
    win_ini = win_dir / "WIN.INI"
    raw = win_ini.read_text(encoding="latin1", errors="ignore") if win_ini.exists() else "[Desktop]\r\n"
    out_lines: list[str] = []
    in_desk = False
    seen: set[str] = set()
    kv = {"wallpaper": bmp_path, "tilewallpaper": "0", "wallpaperstyle": "2"}
    for line in raw.splitlines():
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if in_desk:
                for k, v in kv.items():
                    if k not in seen:
                        key_name = {"wallpaper": "Wallpaper", "tilewallpaper": "TileWallpaper", "wallpaperstyle": "WallpaperStyle"}[k]
                        out_lines.append(f"{key_name}={v}")
            in_desk = st.lower() == "[desktop]"
            out_lines.append(line)
        elif in_desk and "=" in st:
            k = st.split("=", 1)[0].strip().lower()
            if k in kv:
                key_name = {"wallpaper": "Wallpaper", "tilewallpaper": "TileWallpaper", "wallpaperstyle": "WallpaperStyle"}[k]
                out_lines.append(f"{key_name}={kv[k]}")
                seen.add(k)
            else:
                out_lines.append(line)
        else:
            out_lines.append(line)
    if not in_desk and len(seen) < len(kv):
        out_lines.append("[Desktop]")
    for k, v in kv.items():
        if k not in seen:
            key_name = {"wallpaper": "Wallpaper", "tilewallpaper": "TileWallpaper", "wallpaperstyle": "WallpaperStyle"}[k]
            out_lines.append(f"{key_name}={v}")
    write_dos_text(win_ini, "\n".join(out_lines) + "\n")


def _organize_deluxe_desktop_and_start_menu(wd: Path, deluxe_disk: Path, failed_ids: set[str] | None = None) -> None:
    """Declutter Desktop (<=7 icons), organize Start Menu, apply icons, Plus! 98 theme, RBDISP9X, and silent logon."""
    failed = failed_ids or set()
    rbdisp_path = next((p for p in (HERE / "RBDISP9X.EXE", wd / "RBDISP9X.EXE") if p.exists()), None)
    rbqa_path = next((p for p in (HERE / "rbqa98.exe", wd / "rbqa98.exe") if p.exists()), None)
    if rbdisp_path is None or rbqa_path is None:
        raise FileNotFoundError("Missing RBDISP9X.EXE or rbqa98.exe")

    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        _set_winini_run(c_root / "WINDOWS", "")
        shutil.copy2(rbdisp_path, c_root / "WINDOWS/RBDISP9X.EXE")
        rbqa = c_root / "RBQA"
        rbqa.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rbqa_path, rbqa / "rbqa98.exe")

        _stage_deluxe_icons(wd, c_root)
        has_wp = _stage_plus98_wallpaper_bmp(wd, c_root)
        if has_wp:
            _set_win_ini_wallpaper(c_root / "WINDOWS", "C:\\WINDOWS\\Plus98_Wallpaper.bmp")
        if (c_root / "WINDOWS/SYSTEM/Organic Art (Plus! 98).scr").exists():
            _set_system_ini_screensaver(c_root / "WINDOWS", "C:\\WINDOWS\\SYSTEM\\ORGANI~1.SCR")

        # Declutter Desktop and All Users\Desktop completely before recreating ONLY Shared Folder (Z) + Games
        declutter_desktop(c_root, remove_all_shortcuts=True)

        sm_root = c_root / "WINDOWS/Start Menu"
        sm_prog = sm_root / "Programs"
        for root_junk in (
            "Like Music - Try AOL!.url",
            "Netscape SmartUpdate.lnk",
            "New Office Document.lnk",
            "Open Office Document.lnk",
            "Windows Update.lnk",
        ):
            rj = sm_root / root_junk
            if rj.exists():
                rj.unlink()

        for old_dir in (
            "Online Services",
            "Real",
            "3DMark 99 Max",
            "Paint Shop Pro 5",
            "Starcraft Shareware(ED)",
            "Maxis",
            "Netscape Communicator",
            "Microsoft Reference",
            "Games",
            "Productivity",
            "Internet",
            "Microsoft Plus! 98",
        ):
            od = sm_prog / old_dir
            if od.is_dir():
                shutil.rmtree(od, ignore_errors=True)
            elif od.exists():
                od.unlink()
        for old_lnk in (
            "Microsoft Access.lnk",
            "Microsoft Excel.lnk",
            "Microsoft Word.lnk",
            "Microsoft Binder.lnk",
            "Microsoft PowerPoint.lnk",
            "Microsoft Outlook.lnk",
            "Outlook Express.lnk",
            "Internet Explorer.lnk",
        ):
            ol = sm_prog / old_lnk
            if ol.exists():
                ol.unlink()

        menu_folders = (
            r"Games\3dfx 3D Games",
            r"Games\Classic DOS Games",
            r"Games\Windows Games",
            r"Productivity",
            r"Internet",
            r"Microsoft Plus! 98",
        )
        for mf in menu_folders:
            (sm_prog / mf.replace("\\", "/")).mkdir(parents=True, exist_ok=True)

        write_dos_text(
            sm_prog / "Internet/RetroBoot Web Helper.url",
            "[InternetShortcut]\nURL=http://retroboot.test/\n",
        )

        bat_sc = [
            "@ECHO OFF",
            "REGEDIT /S C:\\RBQA\\DLX_POLISH.REG",
            "IF EXIST C:\\WINDOWS\\SYSTEM\\ZIPFLDR.DLL C:\\WINDOWS\\SYSTEM\\REGSVR32.EXE /S C:\\WINDOWS\\SYSTEM\\ZIPFLDR.DLL",
            'C:\\RBQA\\rbqa98.exe shortcut "C:\\WINDOWS\\Desktop\\Shared Folder (Z).lnk" "\\\\RBSHARE\\RETROBOOT" "C:\\." "" "C:\\WINDOWS\\SYSTEM\\SHELL32.DLL" 9 > C:\\RBQA\\SHRT.TXT',
            'C:\\RBQA\\rbqa98.exe shortcut "C:\\WINDOWS\\Desktop\\Games.lnk" "C:\\WINDOWS\\Start Menu\\Programs\\Games" "C:\\GAMES" "" "C:\\GAMES\\ICONS\\games.ico" 0 >> C:\\RBQA\\SHRT.TXT',
        ]
        for item in DELUXE_AUDIT_LIST:
            gid = str(item["id"])
            exe = str(item["exe"])
            if gid in failed:
                continue
            rel_exe = exe[3:].replace("\\", "/")
            if not _vfat_exists(c_root, rel_exe):
                continue
            safe_name = re.sub(r'[\\/:*?"<>|]', "", str(item["name"]))
            sub_menu = str(item.get("menu", "Games"))
            lnk_win = f"C:\\WINDOWS\\Start Menu\\Programs\\{sub_menu}\\{safe_name}.lnk"
            args_s = str(item.get("args", "")).strip()
            ico_s = str(item.get("icon", "")).strip()
            if ico_s:
                bat_sc.append(
                    f'C:\\RBQA\\rbqa98.exe shortcut "{lnk_win}" "{exe}" "{item["workdir"]}" "{args_s}" "{ico_s}" 0 >> C:\\RBQA\\SHRT.TXT'
                )
            else:
                bat_sc.append(
                    f'C:\\RBQA\\rbqa98.exe shortcut "{lnk_win}" "{exe}" "{item["workdir"]}" "{args_s}" >> C:\\RBQA\\SHRT.TXT'
                )

        # Additional Plus! 98 utilities under Microsoft Plus! 98
        extra_plus = [
            ("Deluxe CD Player", r"C:\Program Files\Plus!\DeluxeCD\deluxecd.exe", r"C:\Program Files\Plus!\DeluxeCD"),
            ("Disk Cleanup", r"C:\Program Files\Plus!\CleanUp\Filecln.exe", r"C:\Program Files\Plus!\CleanUp"),
            ("Maintenance Wizard", r"C:\WINDOWS\TUNEUP.EXE", r"C:\WINDOWS"),
        ]
        for pname, pexe, pwdir in extra_plus:
            if _vfat_exists(c_root, pexe[3:].replace("\\", "/")):
                lnk_win = f"C:\\WINDOWS\\Start Menu\\Programs\\Microsoft Plus! 98\\{pname}.lnk"
                bat_sc.append(f'C:\\RBQA\\rbqa98.exe shortcut "{lnk_win}" "{pexe}" "{pwdir}" "" >> C:\\RBQA\\SHRT.TXT')

        if _vfat_exists(c_root, "Program Files/Outlook Express/msimn.exe"):
            bat_sc.append(
                'C:\\RBQA\\rbqa98.exe shortcut "C:\\WINDOWS\\Start Menu\\Programs\\Internet\\Outlook Express.lnk" '
                '"C:\\Program Files\\Outlook Express\\msimn.exe" "C:\\Program Files\\Outlook Express" "" >> C:\\RBQA\\SHRT.TXT'
            )

        bat_sc.append("C:\\RBQA\\rbqa98.exe set-display 1024 768 32 >> C:\\RBQA\\SHRT.TXT")
        bat_sc.append("ECHO RB_SHORTCUTS_DONE")
        write_dos_text(c_root / "RBQA/MK_LINKS.BAT", "\n".join(bat_sc) + "\n")

        polish_reg = build_v2_base_reg() + "\n" + _build_plus98_theme_reg()
        write_dos_text(rbqa / "DLX_POLISH.REG", polish_reg)

    _run_cd_installer(
        wd, deluxe_disk, "MK_LINKS", None,
        "@ECHO OFF\nCALL C:\\RBQA\\MK_LINKS.BAT\nECHO RB_MK_LINKS_DONE > COM1\n",
        timeout=300.0,
    )
    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        _set_winini_run(c_root / "WINDOWS", "")
        _patch_msdos_sys(c_root, autoscan=1, bootmenu=0)
        declutter_desktop(c_root)
        # Re-verify only Shared Folder (Z).lnk and Games.lnk remain in Desktop
        for dd_rel in ("WINDOWS/Desktop", "WINDOWS/All Users/Desktop"):
            dd = c_root / dd_rel
            if dd.is_dir():
                for ent in list(dd.iterdir()):
                    if ent.name.lower() not in ("shared folder (z).lnk", "games.lnk"):
                        if ent.is_dir():
                            shutil.rmtree(ent, ignore_errors=True)
                        else:
                            ent.unlink()


def phase_polish_v3(wd: Path, src_disk: Path, dst_disk: Path) -> None:
    """Clone src_disk -> dst_disk and apply Win98 Deluxe v3 fixes (#2, #5, #6, #7, #8)."""
    if src_disk.resolve() != dst_disk.resolve():
        print(f"[win98/v3] Cloning {src_disk} -> {dst_disk}...", flush=True)
        subprocess.run(["cp", "--sparse=always", str(src_disk), str(dst_disk)], check=True)
    _organize_deluxe_desktop_and_start_menu(wd, dst_disk, failed_ids=set())


def phase_audit(
    wd: Path,
    deluxe_disk: Path,
    gl_mode: str = "off",
    skip_glide: bool = False,
    no_prune: bool = False,
    only_ids: set[str] | None = None,
    skip_ids: set[str] | None = None,
) -> dict[str, object]:
    """Launch EVERY installed Deluxe app & game, screenshot it, send input, verify clean exit."""
    shots = wd / "audit_shots"
    shots.mkdir(parents=True, exist_ok=True)
    glide_ids = {"quake2_test", "nfs2se", "3dmark99", "gta2"}

    present_items: list[dict[str, object]] = []
    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        rbqa = c_root / "RBQA"
        rbqa.mkdir(parents=True, exist_ok=True)
        if (c_root / "GAMES/SC2K").exists():
            write_dos_text(
                c_root / "WINDOWS/SIMCITY.INI",
                "[SimCity 2000]\n"
                "Version=1\n"
                "[Paths]\n"
                "Home=C:\\GAMES\\SC2K\n"
                "Data=C:\\GAMES\\SC2K\\DATA\n"
                "SaveGame=C:\\GAMES\\SC2K\\CITIES\n"
                "Cities=C:\\GAMES\\SC2K\\CITIES\n"
                "Goodies=C:\\GAMES\\SC2K\n"
                "Graphics=C:\\GAMES\\SC2K\\BITMAPS\n"
                "[Registration]\n"
                "Mayor Name=RetroBoot User\n"
                "Company Name=RetroBoot\n",
            )
            write_dos_text(
                rbqa / "SC2K.REG",
                "REGEDIT4\n\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Maxis\\SimCity 2000\\Paths]\n"
                '"Home"="C:\\\\GAMES\\\\SC2K"\n'
                '"Data"="C:\\\\GAMES\\\\SC2K\\\\DATA"\n'
                '"SaveGame"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"Cities"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"Goodies"="C:\\\\GAMES\\\\SC2K"\n'
                '"Graphics"="C:\\\\GAMES\\\\SC2K\\\\BITMAPS"\n\n'
                "[HKEY_CURRENT_USER\\Software\\Maxis\\SimCity 2000\\Paths]\n"
                '"Home"="C:\\\\GAMES\\\\SC2K"\n'
                '"Data"="C:\\\\GAMES\\\\SC2K\\\\DATA"\n'
                '"SaveGame"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"Cities"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"Goodies"="C:\\\\GAMES\\\\SC2K"\n'
                '"Graphics"="C:\\\\GAMES\\\\SC2K\\\\BITMAPS"\n',
            )
        for item in DELUXE_AUDIT_LIST:
            gid = str(item["id"])
            if only_ids and gid not in only_ids:
                continue
            if skip_ids and gid in skip_ids:
                print(f"[audit] SKIP (--skip-ids): {gid}", flush=True)
                continue
            if skip_glide and gid in glide_ids:
                print(f"[audit] SKIP glide item (--skip-glide): {gid}", flush=True)
                continue
            win_exe = str(item["exe"])
            rel = win_exe[3:].replace("\\", "/")
            if not _vfat_exists(c_root, rel):
                print(f"[audit] SKIP missing executable on disk: {win_exe}", flush=True)
                continue
            present_items.append(item)

    # Partition full audits into clean isolated boots to prevent DDraw/Glide/CONAGENT bleed across 41 titles.
    if not only_ids and len(present_items) > 12:
        g1_ids = {"lego_island", "nfs2se", "3dmark99", "gta2"}
        g3_ids = {"quake2_test"}
        b1 = [x for x in present_items if x["id"] in g1_ids]
        b3 = [x for x in present_items if x["id"] in g3_ids]
        b4 = [x for x in present_items if x.get("dos")]
        b2 = [x for x in present_items if x["id"] not in g1_ids and x["id"] not in g3_ids and not x.get("dos")]
        merged: list[dict[str, object]] = []
        for sub_items, sub_tag in ((b1, "audit_3d"), (b2, "audit_win"), (b3, "audit_q2"), (b4, "audit_dos")):
            if sub_items:
                merged.extend(_run_audit_boot(wd, deluxe_disk, sub_items, shots, gl_mode, tag=sub_tag))
        by_id = {str(r["id"]): r for r in merged}
        audit_results = [by_id[str(x["id"])] for x in present_items]
    else:
        audit_results = _run_audit_boot(wd, deluxe_disk, present_items, shots, gl_mode, tag="audit")

    summary = {"total_checked": len(audit_results), "passed": sum(1 for r in audit_results if r["ok"]), "results": audit_results}
    (wd / "deluxe_audit_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Remove any failed portable C:\GAMES\ entries and create clean Start Menu shortcuts for verified titles
    failed_ids = {str(r["id"]) for r in audit_results if not r["ok"]}
    if not no_prune:
        with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
            for item in present_items:
                gid = str(item["id"])
                exe = str(item["exe"])
                if gid in failed_ids and exe.upper().startswith("C:\\GAMES\\"):
                    gdir = c_root / "GAMES" / exe.split("\\")[2]
                    if gdir.is_dir():
                        shutil.rmtree(gdir, ignore_errors=True)
        _organize_deluxe_desktop_and_start_menu(wd, deluxe_disk, failed_ids=failed_ids)
    with mount_disk_p1(deluxe_disk, wd / "mnt_deluxe") as c_root:
        _set_winini_run(c_root / "WINDOWS", "")
        _patch_msdos_sys(c_root, autoscan=1, bootmenu=0)
        write_dos_text(c_root / "CONFIG.SYS", "DEVICE=C:\\WINDOWS\\HIMEM.SYS /TESTMEM:OFF\nFILES=60\n")
        for wos in ("CONFIG.WOS", "AUTOEXEC.WOS"):
            wp = c_root / wos
            if wp.exists():
                wp.unlink()
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", default=os.environ.get("RB_WIN98_WORK", "work-98"))
    ap.add_argument("--base-disk", default=None)
    ap.add_argument("--deluxe-disk", default=None)
    ap.add_argument("--phase", default="all", choices=["all", "stage-games", "install-apps", "audit", "polish-v3"])
    ap.add_argument("--gl", default="off", choices=["off", "on"])
    ap.add_argument("--skip-glide", action="store_true")
    ap.add_argument("--no-prune", action="store_true")
    ap.add_argument("--ids", default="")
    ap.add_argument("--skip-ids", default="")
    args = ap.parse_args()

    wd = Path(args.work_dir)
    base_disk = Path(args.base_disk) if args.base_disk else (wd / "disk.img")
    deluxe_disk = Path(args.deluxe_disk) if args.deluxe_disk else (wd / "disk_deluxe.img")
    only_ids = {x.strip() for x in args.ids.split(",") if x.strip()} or None
    skip_ids = {x.strip() for x in args.skip_ids.split(",") if x.strip()} or None

    if args.phase in ("all", "stage-games"):
        phase_stage_games(wd, base_disk, deluxe_disk)
    if args.phase in ("all", "install-apps"):
        phase_install_apps(wd, deluxe_disk)
    if args.phase in ("all", "audit"):
        res = phase_audit(
            wd,
            deluxe_disk,
            gl_mode=args.gl,
            skip_glide=args.skip_glide,
            no_prune=args.no_prune,
            only_ids=only_ids,
            skip_ids=skip_ids,
        )
        print(json.dumps({"total_checked": res["total_checked"], "passed": res["passed"], "failed": [r["id"] for r in res["results"] if not r["ok"]]}, indent=2))
    if args.phase == "polish-v3":
        src = Path(args.base_disk) if args.base_disk else (wd / "disk_deluxe_v2.img")
        dst = Path(args.deluxe_disk) if args.deluxe_disk else (wd / "disk_deluxe_v3.img")
        phase_polish_v3(wd, src, dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
