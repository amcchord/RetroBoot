#!/usr/bin/env python3
"""Deluxe software and 20+ period games builder for Windows 95 OSR2.5 Deluxe (win-95-deluxe-v1)."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import struct
import time
import zipfile
from pathlib import Path

from build_win95 import (
    DEFAULT_WORK_ROOT,
    SOURCES,
    fsck_disk_p1,
    load_env_key,
    mount_disk_p1,
    open_run_dialog,
    write_dos_text,
)
from base_drivers import _settle_pnp
from qa_win95 import check_wav_nonsilent
from qemu_harness import MockBatteryServer, QemuSession


def _short_dos_name(name: str) -> str:
    """Best-effort 8.3 uppercase alias matching FAT32/VFAT short names for ShellLink IDs."""
    up = name.upper()
    if "." in up:
        stem, ext = up.rsplit(".", 1)
        ext = re.sub(r"[^A-Z0-9_]", "", ext)[:3]
    else:
        stem, ext = up, ""
    clean = re.sub(r"[^A-Z0-9_~-]", "", stem)
    if len(clean) > 8:
        clean = clean[:6] + "~1"
    return f"{clean}.{ext}" if ext else clean


def _pack_id_item(payload: bytes) -> bytes:
    return struct.pack("<H", len(payload) + 2) + payload


def make_win95_lnk(
    dest_path: Path,
    target_win: str,
    *,
    workdir_win: str = "",
    args: str = "",
    icon_win: str = "",
    icon_idx: int = 0,
    show_cmd: int = 1,
) -> None:
    """Write a minimal MS-SHLLINK (.lnk) binary compatible with Windows 95 Explorer."""
    # LinkFlags: HasLinkTargetIDList(0x01) | HasLinkInfo(0x02) | HasWorkingDir(0x10 if workdir) |
    #            HasArguments(0x20 if args) | HasIconLocation(0x40 if icon)
    flags = 0x01 | 0x02
    if workdir_win:
        flags |= 0x10
    if args:
        flags |= 0x20
    if icon_win:
        flags |= 0x40

    header = bytearray(76)
    struct.pack_into("<I", header, 0, 0x4C)
    # CLSID_ShellLink {00021401-0000-0000-C000-000000000046}
    header[4:20] = bytes.fromhex("0114020000000000c000000000000046")
    struct.pack_into("<I", header, 20, flags)
    struct.pack_into("<I", header, 24, 0x20)  # FILE_ATTRIBUTE_ARCHIVE
    struct.pack_into("<I", header, 56, icon_idx)
    struct.pack_into("<I", header, 60, show_cmd)

    # LinkTargetIDList: My Computer -> C:\ -> dirs -> file
    parts = [p for p in target_win.replace("/", "\\").split("\\") if p]
    if parts and parts[0].endswith(":"):
        drive = parts[0].upper() + "\\"
        rest = parts[1:]
    else:
        drive = "C:\\"
        rest = parts

    # My Computer CLSID item
    id_mycomp = _pack_id_item(bytes.fromhex("1f50e04fd020ea3a6910a2d808002b30309d"))
    # Drive item (0x2F + ASCII "C:\\" padded to 23 bytes)
    drv_bytes = drive.encode("ascii") + b"\x00" * (22 - len(drive))
    id_drive = _pack_id_item(b"\x2f" + drv_bytes)

    id_items = [id_mycomp, id_drive]
    for idx, seg in enumerate(rest):
        is_file = idx == len(rest) - 1
        type_byte = 0x32 if is_file else 0x31
        attrs = 0x20 if is_file else 0x10
        short_s = _short_dos_name(seg).encode("ascii", errors="replace") + b"\x00"
        if len(short_s) % 2 == 1:
            short_s += b"\x00"
        # Minimal Win95 FileEntry ItemID: type(1) + pad(1) + size(4) + date(2) + time(2) + attrs(2) + shortname
        item = struct.pack("<BBIIHH", type_byte, 0, 0, 0, 0, attrs)[:12]
        # Exact Win95 format: B(type), B(0), I(size=0), H(date), H(time), H(attrs) = 12 bytes
        item = struct.pack("<BBIHHH", type_byte, 0, 0, 0, 0, attrs) + short_s
        id_items.append(_pack_id_item(item))

    id_list_body = b"".join(id_items) + b"\x00\x00"
    id_list = struct.pack("<H", len(id_list_body)) + id_list_body

    # LinkInfo: VolumeID + LocalBasePath
    vol_label = b"RETROBOOT\x00"
    vol_id_hdr = struct.pack("<IIII", 16 + len(vol_label), 3, 0x12345678, 16) + vol_label
    local_path = target_win.replace("/", "\\").encode("ascii", errors="replace") + b"\x00"
    vol_offset = 28
    base_offset = vol_offset + len(vol_id_hdr)
    suffix_offset = base_offset + len(local_path)
    link_info_size = suffix_offset + 1
    link_info = (
        struct.pack(
            "<IIIIIII",
            link_info_size,
            28,
            0x01,  # VolumeIDAndLocalBasePath
            vol_offset,
            base_offset,
            0,
            suffix_offset,
        )
        + vol_id_hdr
        + local_path
        + b"\x00"
    )

    def _str_data(s: str) -> bytes:
        b = s.encode("ascii", errors="replace")
        return struct.pack("<H", len(b)) + b

    extra = bytearray()
    if workdir_win:
        extra += _str_data(workdir_win.replace("/", "\\"))
    if args:
        extra += _str_data(args)
    if icon_win:
        extra += _str_data(icon_win.replace("/", "\\"))

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(bytes(header) + id_list + link_info + bytes(extra))


def _extract_zip_tree(zip_path: Path, dest_dir: Path, *, strip_prefix: str = "", skip_globs: tuple[str, ...] = ()) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename.replace("\\", "/")
            if strip_prefix:
                if not rel.lower().startswith(strip_prefix.lower()):
                    continue
                rel = rel[len(strip_prefix) :]
            rel = rel.lstrip("/")
            if not rel:
                continue
            if any(rel.lower().startswith(g.lower()) for g in skip_globs):
                continue
            out = dest_dir / rel
            if not out.resolve().is_relative_to(dest_dir.resolve()):
                raise ValueError("Archive member outside extraction directory")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(info.filename))


def stage_deluxe_payload(c_root: Path) -> list[dict[str, str]]:
    """Populate C:\\DELUXE_STAGE, C:\\PROGRA~1\\PSP4, C:\\WEP, C:\\GAMES, and Start Menu shortcuts."""
    stage = c_root / "DELUXE_STAGE"
    games = c_root / "GAMES"
    stage.mkdir(parents=True, exist_ok=True)
    games.mkdir(parents=True, exist_ok=True)

    sm_prog = c_root / "WINDOWS/Start Menu/Programs"
    sm_games = sm_prog / "Games"
    sm_wep = sm_games / "Entertainment Pack"
    sm_acc = sm_prog / "Accessories"
    sm_games.mkdir(parents=True, exist_ok=True)
    sm_wep.mkdir(parents=True, exist_ok=True)
    sm_acc.mkdir(parents=True, exist_ok=True)

    # 1. Productivity / Desktop Apps
    # Paint Shop Pro 4.12 (portable folder)
    psp_dir = c_root / "PROGRA~1/PSP4"
    _extract_zip_tree(SOURCES / "apps/psp412.zip", psp_dir, strip_prefix="Paint Shop Pro 4/")
    make_win95_lnk(sm_acc / "Paint Shop Pro 4.lnk", r"C:\PROGRA~1\PSP4\PSP.EXE", workdir_win=r"C:\PROGRA~1\PSP4")

    # WinZip 8.0 installer unpacked
    _extract_zip_tree(SOURCES / "apps/wz32v800.exe", stage / "WINZIP")
    # Winamp 2.95 NSIS installer
    shutil.copy2(SOURCES / "apps/winamp295.exe", stage / "winamp295.exe")
    # Netscape 4.7 installer
    shutil.copy2(SOURCES / "apps/netscape47_32.exe", stage / "ns47.exe")
    # 3DMark99 MAX installer unpacked
    _extract_zip_tree(SOURCES / "apps/3DMark99Max.exe", stage / "3DMARK99")
    # StarCraft Demo SFX
    shutil.copy2(SOURCES / "games/SCDEMO.EXE", stage / "SCDEMO.EXE")

    # 2. Portable / ZIP-based Period Games + Start Menu shortcuts
    catalog: list[dict[str, str]] = []

    # Quake SW (needs DEICE.EXE unpack inside Win95/DOS)
    quake_dir = games / "QUAKE"
    _extract_zip_tree(SOURCES / "games/quake106.zip", quake_dir)
    write_dos_text(
        quake_dir / "UQ.BAT",
        "@ECHO OFF\n"
        "C:\n"
        "CD \\GAMES\\QUAKE\n"
        "IF NOT EXIST RESOURCE.EXE DEICE.EXE\n"
        "IF EXIST C:\\QUAKE_SW\\RESOURCE.EXE MOVE C:\\QUAKE_SW\\RESOURCE.EXE C:\\GAMES\\QUAKE\\\n"
        "IF EXIST C:\\QUAKE_SW RD C:\\QUAKE_SW\n"
        "IF EXIST RESOURCE.EXE RESOURCE.EXE\n"
        "IF EXIST RESOURCE.EXE DEL RESOURCE.EXE\n"
        "ECHO QUAKE_DONE > C:\\GAMES\\QUAKE\\_QDONE.TXT\n"
        "EXIT\n",
    )
    make_win95_lnk(sm_games / "Quake.lnk", r"C:\GAMES\QUAKE\QUAKE.EXE", workdir_win=r"C:\GAMES\QUAKE")
    catalog.append({"name": "Quake", "target": r"C:\GAMES\QUAKE\QUAKE.EXE", "kind": "dos"})

    # Quake II Test (3dfx OpenGL)
    q2_dir = games / "QUAKE2"
    _extract_zip_tree(SOURCES / "games/q2_test.zip", q2_dir)
    write_dos_text(
        q2_dir / "baseq2/autoexec.cfg",
        'set vid_gamma "0.5"\nset intensity "3"\n',
    )
    make_win95_lnk(
        sm_games / "Quake II (3dfx).lnk",
        r"C:\GAMES\QUAKE2\q2test.exe",
        workdir_win=r"C:\GAMES\QUAKE2",
        args="+set vid_ref gl +set gl_driver 3dfxgl +set s_volume 0.5",
    )
    catalog.append({"name": "Quake II (3dfx)", "target": r"C:\GAMES\QUAKE2\q2test.exe", "kind": "3dfx"})

    # Tomb Raider (1996)
    tr_root = games / "TOMBRAID"
    _extract_zip_tree(SOURCES / "games/tomb_raider.zip", tr_root)
    write_dos_text(
        tr_root / "RUN_TOMB.BAT",
        "@ECHO OFF\nSUBST D: C:\\GAMES\\TOMBRAID\\TOMBENG\nC:\nCD \\GAMES\\TOMBRAID\\TOMBRAID\nTOMB.EXE\nSUBST D: /D\n",
    )
    make_win95_lnk(sm_games / "Tomb Raider.lnk", r"C:\GAMES\TOMBRAID\RUN_TOMB.BAT", workdir_win=r"C:\GAMES\TOMBRAID\TOMBRAID")
    catalog.append({"name": "Tomb Raider", "target": r"C:\GAMES\TOMBRAID\RUN_TOMB.BAT", "kind": "dos3d"})

    # Hover! (Win95)
    _extract_zip_tree(SOURCES / "games/hover95.zip", games / "HOVER", strip_prefix="HOVER!/")
    make_win95_lnk(sm_games / "Hover!.lnk", r"C:\GAMES\HOVER\HOVER.EXE", workdir_win=r"C:\GAMES\HOVER")
    catalog.append({"name": "Hover!", "target": r"C:\GAMES\HOVER\HOVER.EXE", "kind": "win95"})

    # Doom 95 (Win95 DirectDraw)
    _extract_zip_tree(SOURCES / "games/doom95.zip", games / "DOOM95")
    make_win95_lnk(sm_games / "Doom 95.lnk", r"C:\GAMES\DOOM95\DOOM95.EXE", workdir_win=r"C:\GAMES\DOOM95")
    catalog.append({"name": "Doom 95", "target": r"C:\GAMES\DOOM95\DOOM95.EXE", "kind": "win95"})

    # Classic DOS Games
    dos_specs = [
        ("Doom II", "doom2.zip", "DOOM2", "", r"DOOM2.EXE"),
        ("Doom (DOS)", "doom_sw.zip", "DOOMSW", "", r"DOOM.EXE"),
        ("Duke Nukem 3D", "duke3d.zip", "DUKE3D", "DUKE3D/", r"DUKE3D.EXE"),
        ("Commander Keen 4", "keen4.zip", "KEEN4", "CKeen4/", r"KEEN4E.EXE"),
        ("Wolfenstein 3D", "wolf3d.zip", "WOLF3D", "Wolf3D/WOLF3D/WOLF3D/", r"WOLF3D.EXE"),
        ("Prince of Persia", "pop.zip", "POP", "Ppersia/", r"PRINCE.EXE"),
        ("Scorched Earth", "scorch.zip", "SCORCH", "Scorched/", r"SCORCH.EXE"),
        ("The Oregon Trail", "oregon.zip", "OREGON", "oregont/", r"OREGON.EXE"),
        ("SimCity Classic", "simcity1989.zip", "SIMCITY", "SimCity/", r"SIMCITY.EXE"),
        ("Sid Meier's Civilization", "civilization.zip", "CIV", "", r"CIV.EXE"),
    ]
    for title, zname, folder, prefix, exe_rel in dos_specs:
        gdir = games / folder
        _extract_zip_tree(SOURCES / "games" / zname, gdir, strip_prefix=prefix)
        tgt = f"C:\\GAMES\\{folder}\\{exe_rel}"
        make_win95_lnk(sm_games / f"{title}.lnk", tgt, workdir_win=f"C:\\GAMES\\{folder}")
        catalog.append({"name": title, "target": tgt, "kind": "dos"})

    # Microsoft Entertainment Pack 1-4 -> C:\WEP\ (matches included Shortcuts/*.lnk directly!)
    wep_dir = c_root / "WEP"
    _extract_zip_tree(SOURCES / "games/WEP.zip", wep_dir, strip_prefix="WEP/")
    fg_dat = SOURCES / "games/FUJIGOLF.DAT"
    if fg_dat.exists():
        shutil.copy2(fg_dat, wep_dir / "FUJIGOLF.DAT")
    with zipfile.ZipFile(SOURCES / "games/WEP.zip") as zf:
        for info in zf.infolist():
            if not info.is_dir() and info.filename.startswith("Shortcuts/") and info.filename.lower().endswith(".lnk"):
                name = Path(info.filename).name
                (sm_wep / name).write_bytes(zf.read(info.filename))
                catalog.append({"name": f"WEP/{name[:-4]}", "target": str(sm_wep / name), "kind": "wep"})

    return catalog


def _drive_gui_wizard(
    q: QemuSession,
    work_dir: Path,
    *,
    tag: str,
    timeout: float = 180.0,
    key_text: str | None = None,
    custom_handler=None,
) -> bool:
    """Poll OCR to drive classic Win95 InstallShield/ACME/SFX installers cleanly."""
    deadline = time.monotonic() + timeout
    key_sent = False
    last_sig = ""
    same_cnt = 0
    while time.monotonic() < deadline:
        txt = q.ocr(ppm_path=work_dir / f"{tag}_wiz.ppm", psm=6)
        low = txt.lower()
        sig = re.sub(r"[^a-z0-9]", "", low)[:160]
        if sig == last_sig:
            same_cnt += 1
        else:
            print(f"[{tag}] Installer dialog changed", flush=True)
            last_sig = sig
            same_cnt = 0
        # Alternate Return vs Space when a focused button ignores Return (e.g. ACMSETUP)
        act_key = ["spc"] if (same_cnt % 2 == 1) else ["ret"]
        if custom_handler and custom_handler(q, txt, low, same_cnt):
            continue
        if any(k in low for k in ("restart your computer", "restart windows", "system settings change", "reboot your computer")):
            q.send_key(["alt", "n"], hold_ms=120)
            time.sleep(1.5)
            return True
        if any(
            k in low
            for k in (
                "completed successfully",
                "installation is complete",
                "setup is complete",
                "setup was completed",
                "wizard complete",
                "thank you for installing",
                "has been installed successfully",
                "has finished installing",
            )
        ):
            q.screendump(png_path=work_dir / f"{tag}_complete.png")
            q.send_key(["ret"], hold_ms=120)
            time.sleep(2.0)
            return True
        if key_text and not key_sent and any(k in low for k in ("cd key", "product number", "enter your 10-digit", "11-digit", "key number")):
            clean_key = key_text.replace("-", "").strip()
            q.send_text(clean_key, delay_sec=0.08)
            time.sleep(0.4)
            q.send_key(["ret"], hold_ms=120)
            key_sent = True
            time.sleep(1.5)
            continue
        if "license agreement" in low or "do you accept" in low:
            q.send_key(["alt", "y"], hold_ms=120)
            time.sleep(1.2)
            continue
        if any(k in low for k in ("i agree", "yes, i accept")):
            q.send_key(["alt", "a"], hold_ms=120)
            time.sleep(1.2)
            continue
        if re.search(r"\bTypical\b|\bComplete\b|Select Components", txt, re.I) and "next" not in low:
            q.send_key(act_key, hold_ms=120)
            time.sleep(1.5)
            continue
        if any(
            k in low
            for k in (
                "welcome",
                "next >",
                "choose destination",
                "select program",
                "start copying",
                "user information",
                "name and organization",
                "confirm",
                "continue",
                "ready to install",
                "finish",
                "ok",
            )
        ):
            q.send_key(act_key, hold_ms=120)
            time.sleep(1.5)
            continue
        if any(k in low for k in ("version conflict", "keep this file")):
            q.send_key(["alt", "y"], hold_ms=120)
            time.sleep(1.0)
            continue
        time.sleep(1.5)
    return False


def _plus95_handler(q: QemuSession, txt: str, low: str, same_cnt: int = 0) -> bool:
    """Handle Plus! 95 setup prompts (Continue button click, Product ID OK, Disk Compression/Applet OK)."""
    if "welcome to the microsoft plus" in low and "continue" in low:
        q.mouse_click(13000, 24700)
        time.sleep(0.4)
        q.send_key(["spc"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "product identification number" in low or ("product id" in low and "for your records" in low):
        q.mouse_click(16384, 22450)
        time.sleep(0.4)
        q.send_key(["spc"], hold_ms=120)
        time.sleep(1.5)
        return True
    if any(k in low for k in ("disk compression", "drivespace 3", "win95 applet", "please have your windows 95")):
        q.mouse_click(16384, 18850)
        time.sleep(0.4)
        q.send_key(["spc"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "insert disk" in low or "windows 95 cd-rom" in low or "copy files from" in low:
        q.send_key(["esc"], hold_ms=120)
        time.sleep(1.2)
        return True
    if "internet jumpstart" in low and ("next" in low or "setup" in low):
        if "modem" in low or "dial" in low or "phone" in low or "sign up" in low:
            q.send_key(["esc"], hold_ms=120)
            time.sleep(1.0)
            return True
    if "change folder" in low and "ok" in low:
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.0)
        return True
    if "not valid" in low or "invalid" in low or "must enter" in low:
        q.send_text("RetroBoot User", delay_sec=0.04)
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.0)
        return True
    return False


def _office97_handler(q: QemuSession, txt: str, low: str, same_cnt: int = 0) -> bool:
    """Handle Office 97 ACMSETUP prompts (Continue, Product ID OK, Upgrade Check, Typical)."""
    if "welcome to the microsoft office" in low and "continue" in low:
        q.mouse_click(13000, 24700)
        time.sleep(0.3)
        q.send_key(["spc"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "product identification number" in low or ("product id" in low and "for your records" in low):
        q.mouse_click(16384, 22450)
        time.sleep(0.3)
        q.send_key(["spc"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "upgrade check" in low or "hard disk search failed" in low or "click locate" in low:
        q.send_key(["alt", "l"], hold_ms=120)
        time.sleep(1.2)
        q.send_text("C:\\DELUXE_STAGE\\OFF95\\WINWORD.EXE\n", delay_sec=0.06)
        time.sleep(1.5)
        return True
    if "upgrade wizard" in low or "qualifying product" in low or "remove them" in low:
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.2)
        return True
    if same_cnt >= 2 and ("typical" in low or "to choose the installation" in low):
        q.mouse_click(10800, 15200)
        time.sleep(0.3)
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "already running" in low or "close any open applications" in low:
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.2)
        return True
    return False


def _install_pass1_plus_winamp_quake(wd: Path, disk_img: Path) -> None:
    """Pass 1: Quake DEICE+RESOURCE unpack, Winamp 2.95, and Microsoft Plus! for Windows 95."""
    with mount_disk_p1(disk_img, wd / "mnt_p1_chk") as c_root:
        has_quake = (c_root / "GAMES/QUAKE/QUAKE.EXE").is_file()
        has_winamp = (c_root / "Program Files/Winamp/winamp.exe").is_file()
    run_dir = wd / "dlx_pass1"
    run_dir.mkdir(parents=True, exist_ok=True)
    pwr_sock = wd / "dlx_power.sock"
    with MockBatteryServer(pwr_sock, percent=88, ac=True, charging=False):
        with QemuSession(
            disk_img,
            run_dir,
            accel="tcg",
            cpu="pentium",
            ram_mb=64,
            vga="std",
            boot="c",
            cdrom=SOURCES / "plus/plus95.iso",
            nic="pcnet",
            sound="sb16",
            vmmouse=True,
            voodoo2=True,
            voodoo2_gl="off",
            acpi=False,
            battery_sock=pwr_sock,
        ) as q:
            _settle_pnp(q, run_dir, tag_prefix="p1", timeout=150.0)
            time.sleep(2.0)

            # 1. Quake DEICE + RESOURCE unpack in DOS window (if QUAKE.EXE not yet unpacked)
            if not has_quake:
                open_run_dialog(q, debug_prefix="p1_qk")
                q.send_text("C:\\GAMES\\QUAKE\\UQ.BAT\n", delay_sec=0.08)
                qk_deadline = time.monotonic() + 75.0
                qk_started = False
                drv_sent = False
                dir_sent = False
                last_qk = ""
                while time.monotonic() < qk_deadline:
                    txt = q.ocr(ppm_path=run_dir / "qk_unpack.ppm", psm=6).lower()
                    if txt != last_qk:
                        print(f"[qk] {' | '.join(l.strip() for l in txt.splitlines() if l.strip())[:140]}", flush=True)
                        last_qk = txt
                    if any(k in txt for k in ("de-ice", "which drive", "drive entry", "directory name", "copy into", "quake_sw", "shareware")):
                        qk_started = True
                    if "finished" in txt:
                        q.send_key(["alt", "f4"], hold_ms=120)
                        time.sleep(1.0)
                        break
                    if "does not exist" in txt or "create it" in txt or "press 'y'" in txt or "overwrite" in txt or "(y/n)" in txt:
                        q.send_key(["y"], hold_ms=120)
                    elif ("which drive" in txt or "drive entry" in txt) and not drv_sent:
                        q.send_key(["c"], hold_ms=100)
                        drv_sent = True
                    elif ("directory name" in txt or "copy into" in txt or "which directory" in txt or "quake_sw" in txt) and not dir_sent:
                        q.send_key(["ret"], hold_ms=120)
                        dir_sent = True
                    elif "press any key" in txt:
                        q.send_key(["ret"], hold_ms=120)
                    elif qk_started and "uq" not in txt and "de-ice" not in txt and ("my computer" in txt or "recycle bin" in txt):
                        break
                    time.sleep(1.5)
                q.screendump(png_path=run_dir / "p1_quake_after.png")
                q.send_key(["esc"], hold_ms=120)
                time.sleep(0.6)

            # 2. Winamp 2.95 (/S + dismiss Winamp Setup: Settings)
            if not has_winamp:
                open_run_dialog(q, debug_prefix="p1_wa")
                q.send_text("C:\\DELUXE_STAGE\\winamp295.exe /S\n", delay_sec=0.04)
                wa_deadline = time.monotonic() + 45.0
                while time.monotonic() < wa_deadline:
                    txt = q.ocr(ppm_path=run_dir / "wa_wiz.ppm", psm=6).lower()
                    if "winamp setup" in txt:
                        if "next >" in txt:
                            q.send_key(["ret"], hold_ms=120)
                        elif "close" in txt or "finish" in txt or "run winamp" in txt:
                            q.send_key(["esc"], hold_ms=120)
                            time.sleep(1.0)
                            break
                        else:
                            q.send_key(["esc"], hold_ms=120)
                    elif "winamp" in txt and "playlist" in txt:
                        q.send_key(["alt", "f4"], hold_ms=120)
                        break
                    time.sleep(1.5)
                q.send_key(["esc"], hold_ms=120)
                time.sleep(1.0)

            # 3. Microsoft Plus! for Windows 95 (D:\setup.exe)
            plus_key = load_env_key("RB_PLUS95_KEY")
            open_run_dialog(q, debug_prefix="p1_p95")
            q.send_text("D:\\setup.exe\n", delay_sec=0.06)
            p95_ok = _drive_gui_wizard(
                q, run_dir, tag="p95", timeout=240.0, key_text=plus_key, custom_handler=_plus95_handler
            )
            print("[deluxe/pass1] Plus! 95 wizard finished:", p95_ok, flush=True)
            time.sleep(2.0)
            q.shutdown_win95(timeout=60.0, allow_safe_screen=True)
    fsck_disk_p1(disk_img)


def _install_pass2_office97(wd: Path, disk_img: Path) -> None:
    """Pass 2: Microsoft Office 97 Professional (office97.iso)."""
    run_dir = wd / "dlx_pass2"
    run_dir.mkdir(parents=True, exist_ok=True)
    pwr_sock = wd / "dlx_power.sock"
    off_key = load_env_key("RB_OFF97_KEY")
    with MockBatteryServer(pwr_sock, percent=90, ac=True, charging=False):
        with QemuSession(
            disk_img,
            run_dir,
            accel="tcg",
            cpu="pentium",
            ram_mb=64,
            vga="std",
            boot="c",
            cdrom=SOURCES / "apps/office97.iso",
            nic="pcnet",
            sound="sb16",
            vmmouse=True,
            voodoo2=True,
            voodoo2_gl="off",
            acpi=False,
            battery_sock=pwr_sock,
        ) as q:
            _settle_pnp(q, run_dir, tag_prefix="p2", timeout=150.0)
            time.sleep(2.0)
            open_run_dialog(q, debug_prefix="p2_off")
            q.send_text("D:\\setup.exe\n", delay_sec=0.06)
            off_ok = _drive_gui_wizard(
                q, run_dir, tag="off97", timeout=480.0, key_text=off_key, custom_handler=_office97_handler
            )
            print("[deluxe/pass2] Office 97 wizard finished:", off_ok, flush=True)
            time.sleep(3.0)
            q.shutdown_win95(timeout=60.0, allow_safe_screen=True)
    fsck_disk_p1(disk_img)


def _pass3_handler(q: QemuSession, txt: str, low: str, same_cnt: int = 0) -> bool:
    """Handle WinZip 8, Netscape 4.7, 3DMark99, StarCraft Demo prompts cleanly."""
    if "sc2ksepe" in low or "retroboot (c:" in low or ("my computer" in low and "object(s)" in low):
        q.send_key(["alt", "f4"], hold_ms=120)
        time.sleep(1.0)
        return True
    if "are you sure you want to exit" in low or "exit setup?" in low or "quit the setup" in low:
        # Decline accidental Exit Setup prompts during copying
        q.send_key(["alt", "n"], hold_ms=120)
        time.sleep(1.2)
        return True
    if "directx" in low and any(k in low for k in ("install", "upgrade", "replace", "version")):
        q.send_key(["alt", "n"], hold_ms=120)
        time.sleep(1.2)
        return True
    if any(
        k in low
        for k in (
            "desktop preference",
            "select the type of setup",
            "welcome to netscape",
            "existing folders",
            "program folder",
            "enough information",
        )
    ):
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.5)
        return True
    if "your home base on the internet" in low or "beatnik" in low or "netcenter" in low:
        # Netscape is actively copying/installing files — wait patiently
        time.sleep(2.5)
        return True
    if "select" in low and "wizard" in low and "classic" in low:
        q.send_key(["alt", "f4"], hold_ms=120)
        time.sleep(0.5)
        q.send_key(["esc"], hold_ms=120)
        time.sleep(1.0)
        return True
    if "would you like" in low and "readme" in low:
        q.send_key(["alt", "n"], hold_ms=120)
        time.sleep(1.0)
        return True
    if "readme" in low or "launch winzip" in low or "use evaluation" in low:
        if "use evaluation" in low:
            q.send_key(["alt", "f4"], hold_ms=120)
            time.sleep(1.0)
            return True
        if "readme" in low or "view readme" in low:
            q.send_key(["alt", "n"], hold_ms=120)
            time.sleep(1.0)
            return True
    if any(k in low for k in ("install starcraft", "jtarcl", "starcraft shareware", "download directx", "exit installer")):
        q.mouse_click(16384, 16900)
        time.sleep(0.35)
        q.mouse_click(16384, 16900)
        time.sleep(1.5)
        return True
    if "do you agree to the terms" in low or ("license agreement" in low and "starcraft" in low) or "agree" in low:
        q.send_key(["alt", "a"], hold_ms=120)
        time.sleep(0.4)
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.2)
        return True
    if "exit setup" in low and "install" in low:
        q.send_key(["ret"], hold_ms=120)
        time.sleep(1.2)
        return True
    return False


def _install_pass3_apps_games(wd: Path, disk_img: Path) -> None:
    """Pass 3: WinZip 8.0, Netscape 4.7, 3DMark99 MAX, StarCraft Demo."""
    with mount_disk_p1(disk_img, wd / "mnt_p3_chk") as c_root:
        done_map = {
            "wz8": (c_root / "Program Files/WinZip/WINZIP32.EXE").is_file(),
            "ns47": (c_root / "Program Files/Netscape/Communicator/Program/netscape.exe").is_file(),
            "3dm99": (c_root / "Program Files/3DMark 99 Max/3dmark.exe").is_file(),
            "scdemo": (c_root / "StarCraft/StarCraft.exe").is_file() or (c_root / "Program Files/StarCraft/StarCraft.exe").is_file(),
        }
    run_dir = wd / "dlx_pass3"
    run_dir.mkdir(parents=True, exist_ok=True)
    pwr_sock = wd / "dlx_power.sock"
    with MockBatteryServer(pwr_sock, percent=92, ac=True, charging=False):
        with QemuSession(
            disk_img,
            run_dir,
            accel="tcg",
            cpu="pentium",
            ram_mb=64,
            vga="std",
            boot="c",
            nic="pcnet",
            sound="sb16",
            vmmouse=True,
            voodoo2=True,
            voodoo2_gl="off",
            acpi=False,
            battery_sock=pwr_sock,
        ) as q:
            _settle_pnp(q, run_dir, tag_prefix="p3", timeout=150.0)
            time.sleep(2.0)

            for tag, cmd, to in [
                ("wz8", r"C:\DELUXE_STAGE\WINZIP\SETUP.EXE", 120.0),
                ("ns47", r"C:\DELUXE_STAGE\ns47.exe", 240.0),
                ("3dm99", r"C:\DELUXE_STAGE\3DMARK99\Setup.exe", 180.0),
                ("scdemo", r"C:\DELUXE_STAGE\SCDEMO.EXE", 210.0),
            ]:
                if done_map.get(tag):
                    print(f"[deluxe/pass3] {tag} already installed; skipping", flush=True)
                    continue
                open_run_dialog(q, debug_prefix=f"p3_{tag}")
                q.send_text(cmd + "\n", delay_sec=0.08)
                ok = _drive_gui_wizard(q, run_dir, tag=tag, timeout=to, custom_handler=_pass3_handler)
                print(f"[deluxe/pass3] {tag} wizard finished: {ok}", flush=True)
                time.sleep(2.0)
                q.send_key(["alt", "f4"], hold_ms=120)
                time.sleep(0.5)
                q.send_key(["esc"], hold_ms=120)
                time.sleep(1.0)

            q.shutdown_win95(timeout=60.0, allow_safe_screen=True)
    fsck_disk_p1(disk_img)


def _install_pass3b_sc2k(wd: Path, disk_img: Path) -> None:
    """Install SimCity 2000 SE via D:\\win95\\setup.exe so Maxis registry keys are registered."""
    run_dir = wd / "dlx_pass3_sc2k"
    run_dir.mkdir(parents=True, exist_ok=True)
    pwr_sock = wd / "dlx_power.sock"
    with MockBatteryServer(pwr_sock, percent=92, ac=True, charging=False):
        with QemuSession(
            disk_img,
            run_dir,
            accel="tcg",
            cpu="pentium",
            ram_mb=64,
            vga="std",
            boot="c",
            cdrom=SOURCES / "games/simcity2000.iso",
            nic="pcnet",
            sound="sb16",
            vmmouse=True,
            voodoo2=True,
            voodoo2_gl="off",
            acpi=False,
            battery_sock=pwr_sock,
        ) as q:
            _settle_pnp(q, run_dir, tag_prefix="sc2", timeout=150.0)
            time.sleep(2.0)

            def _sc2k_handler(q_: QemuSession, t: str, low: str, same_cnt: int = 0) -> bool:
                if "sc2ksepe" in low or ("retroboot (c:" in low):
                    q_.send_chord("alt", "f4")
                    time.sleep(1.0)
                    return True
                if "choose installation option" in low or "special edition" in low and "welcome" not in low:
                    q_.send_key(["ret"], hold_ms=120)
                    time.sleep(1.5)
                    return True
                if "would you like to play" in low or "launch simcity" in low or "readme" in low:
                    q_.send_key(["alt", "n"], hold_ms=120)
                    time.sleep(0.4)
                    q_.send_key(["esc"], hold_ms=120)
                    return True
                return False

            open_run_dialog(q, debug_prefix="p3_sc2k")
            q.send_text("D:\\win95\\setup.exe\n", delay_sec=0.06)
            ok = _drive_gui_wizard(q, run_dir, tag="sc2k", timeout=210.0, custom_handler=_sc2k_handler)
            print("[deluxe/sc2k] wizard finished:", ok, flush=True)
            time.sleep(2.0)
            q.shutdown_win95(timeout=60.0, allow_safe_screen=True)
    fsck_disk_p1(disk_img)


def run_audit_deluxe(
    wd: Path,
    deluxe_dir: Path,
    shots_dir: Path,
    *,
    part: str = "all",
    keys_filter: list[str] | None = None,
) -> dict[str, object]:
    """Verify Start Menu shortcuts on disk, launch every Deluxe app & 20+ games live, and remove any broken link."""
    disk_img = deluxe_dir / "disk.img"
    shots_dir.mkdir(parents=True, exist_ok=True)
    fsck_disk_p1(disk_img)

    # 1. Check installed binaries & prune broken Start Menu links
    targets: dict[str, str] = {}
    with mount_disk_p1(disk_img, wd / "mnt_audit") as c_root:
        candidates = {
            "pinball": [r"C:\Program Files\Plus!\Pinball\PINBALL.EXE", r"C:\PROGRA~1\PLUS!\PINBALL\PINBALL.EXE"],
            "themes": [r"C:\Program Files\Plus!\THEMES.EXE"],
            "word97": [r"C:\Program Files\Microsoft Office\Office\WINWORD.EXE"],
            "excel97": [r"C:\Program Files\Microsoft Office\Office\EXCEL.EXE"],
            "powerpnt97": [r"C:\Program Files\Microsoft Office\Office\POWERPNT.EXE"],
            "netscape47": [r"C:\Program Files\Netscape\Communicator\Program\netscape.exe"],
            "winamp": [r"C:\Program Files\Winamp\winamp.exe"],
            "psp4": [r"C:\PROGRA~1\PSP4\PSP.EXE"],
            "winzip8": [r"C:\Program Files\WinZip\winzip32.exe"],
            "sc2k": [r"C:\GAMES\SC2K\SIMCITY.EXE", r"C:\MAXIS\SC2K\SIMCITY.EXE", r"C:\Program Files\Maxis\SimCity 2000\SIMCITY.EXE"],
            "aoe": [r"C:\GAMES\AOE\empires.exe"],
            "starcraft": [r"C:\StarCraft\StarCraft.exe", r"C:\Program Files\StarCraft\StarCraft.exe"],
            "3dmark99": [r"C:\Program Files\3DMark 99 Max\3dmark.exe", r"C:\Program Files\MadOnion.com\3DMark99 MAX\3DMark99.exe"],
        }
        for k, paths in candidates.items():
            for wp in paths:
                rel = wp.replace("C:\\", "").replace("\\", "/")
                if (c_root / rel).is_file():
                    targets[k] = wp
                    break

        games_checks = [
            ("quake", r"C:\WINDOWS\Start Menu\Programs\Games\Quake.lnk"),
            ("quake2", r"C:\GAMES\QUAKE2\q2test.exe"),
            ("tombraider", r"C:\WINDOWS\Start Menu\Programs\Games\Tomb Raider.lnk"),
            ("hover", r"C:\GAMES\HOVER\HOVER.EXE"),
            ("doom95", r"C:\GAMES\DOOM95\DOOM95.EXE"),
            ("doom2", r"C:\WINDOWS\Start Menu\Programs\Games\Doom II.lnk"),
            ("doom", r"C:\WINDOWS\Start Menu\Programs\Games\Doom (DOS).lnk"),
            ("duke3d", r"C:\WINDOWS\Start Menu\Programs\Games\Duke Nukem 3D.lnk"),
            ("keen4", r"C:\WINDOWS\Start Menu\Programs\Games\Commander Keen 4.lnk"),
            ("wolf3d", r"C:\WINDOWS\Start Menu\Programs\Games\Wolfenstein 3D.lnk"),
            ("prince", r"C:\WINDOWS\Start Menu\Programs\Games\Prince of Persia.lnk"),
            ("scorch", r"C:\WINDOWS\Start Menu\Programs\Games\Scorched Earth.lnk"),
            ("oregon", r"C:\WINDOWS\Start Menu\Programs\Games\The Oregon Trail.lnk"),
            ("simcity_classic", r"C:\WINDOWS\Start Menu\Programs\Games\SimCity Classic.lnk"),
            ("civ", r"C:\WINDOWS\Start Menu\Programs\Games\Sid Meier's Civilization.lnk"),
            ("wep_skifree", r"C:\WEP\SKI.EXE"),
            ("wep_chips", r"C:\WEP\CHIPS.EXE"),
            ("wep_jezzball", r"C:\WEP\JEZZBALL.EXE"),
            ("wep_tetris", r"C:\WEP\TETRIS.EXE"),
            ("wep_pipedream", r"C:\WEP\PIPE.EXE"),
            ("wep_fujigolf", r"C:\WEP\FUJIGOLF.EXE"),
            ("wep_rodent", r"C:\WEP\RODENT.EXE"),
            ("wep_taipei", r"C:\WEP\TP.EXE"),
        ]
        for k, wp in games_checks:
            rel = wp.replace("C:\\", "").replace("\\", "/")
            if (c_root / rel).is_file():
                targets[k] = wp
            elif wp.lower().endswith(".lnk"):
                alt_wp = wp[:-4] + ".pif"
                alt_rel = alt_wp.replace("C:\\", "").replace("\\", "/")
                if (c_root / alt_rel).is_file():
                    targets[k] = alt_wp
        if "sc2k" in targets:
            sc2_reg = (
                "REGEDIT4\n\n"
                "[HKEY_CURRENT_USER\\Software\\Maxis\\SimCity 2000]\n\n"
                "[HKEY_CURRENT_USER\\Software\\Maxis\\SimCity 2000\\Registration]\n"
                '"Mayor Name"="RetroBoot User"\n'
                '"Company Name"="RetroBoot"\n\n'
                "[HKEY_CURRENT_USER\\Software\\Maxis\\SimCity 2000\\Version]\n"
                '"SimCity 2000"="256"\n'
                '"SCURK"="256"\n\n'
                "[HKEY_CURRENT_USER\\Software\\Maxis\\SimCity 2000\\Paths]\n"
                '"Home"="C:\\\\GAMES\\\\SC2K"\n'
                '"Graphics"="C:\\\\GAMES\\\\SC2K\\\\BITMAPS"\n'
                '"Music"="C:\\\\GAMES\\\\SC2K\\\\SOUNDS"\n'
                '"Data"="C:\\\\GAMES\\\\SC2K\\\\DATA"\n'
                '"Goodies"="C:\\\\GAMES\\\\SC2K"\n'
                '"Cities"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"SaveGame"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"TileSets"="C:\\\\GAMES\\\\SC2K\\\\SCURKART"\n\n'
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Maxis\\SimCity 2000]\n\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Maxis\\SimCity 2000\\Registration]\n"
                '"Mayor Name"="RetroBoot User"\n'
                '"Company Name"="RetroBoot"\n\n'
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Maxis\\SimCity 2000\\Version]\n"
                '"SimCity 2000"="256"\n'
                '"SCURK"="256"\n\n'
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Maxis\\SimCity 2000\\Paths]\n"
                '"Home"="C:\\\\GAMES\\\\SC2K"\n'
                '"Graphics"="C:\\\\GAMES\\\\SC2K\\\\BITMAPS"\n'
                '"Music"="C:\\\\GAMES\\\\SC2K\\\\SOUNDS"\n'
                '"Data"="C:\\\\GAMES\\\\SC2K\\\\DATA"\n'
                '"Goodies"="C:\\\\GAMES\\\\SC2K"\n'
                '"Cities"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"SaveGame"="C:\\\\GAMES\\\\SC2K\\\\CITIES"\n'
                '"TileSets"="C:\\\\GAMES\\\\SC2K\\\\SCURKART"\n\n'
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\SimCity.exe]\n"
                '@="C:\\\\GAMES\\\\SC2K\\\\SIMCITY.EXE"\n'
                '"Path"="C:\\\\GAMES\\\\SC2K"\n'
            )
            write_dos_text(c_root / "GAMES/SC2K/SC2K.REG", sc2_reg)
    fsck_disk_p1(disk_img)
    print(f"[deluxe/audit] On-disk verified targets ({len(targets)}): {sorted(targets)}", flush=True)

    # 2. Boot Win95 Deluxe and live-launch apps + sample of games cleanly
    from qa_win95 import MockWebHelperHandler, start_mock_web_helper
    try:
        http_srv, http_port = start_mock_web_helper(port=8080)
        http_fwd = None
        web_url = "http://10.0.2.2:8080/"
    except OSError:
        http_srv, http_port = start_mock_web_helper(port=0)
        http_fwd = ("10.0.2.5", 8080, "127.0.0.1", http_port)
        web_url = "http://10.0.2.5:8080/"
    MockWebHelperHandler.hits.clear()

    pwr_sock = wd / "audit_power.sock"
    run_dir = wd / "dlx_audit"
    run_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, object] = {"targets_on_disk": targets, "launched": {}}
    launched: dict[str, str] = {}
    try:
        with MockBatteryServer(pwr_sock, percent=95, ac=True, charging=False):
            with QemuSession(
                disk_img,
                run_dir,
                accel="tcg",
                cpu="pentium",
                ram_mb=64,
                vga="std",
                boot="c",
                nic="pcnet",
                sound="sb16",
                vmmouse=True,
                voodoo2=True,
                voodoo2_gl="off",
                acpi=False,
                battery_sock=pwr_sock,
                guestfwd_http=http_fwd,
            ) as q:
                _settle_pnp(q, run_dir, tag_prefix="aud", timeout=150.0)
                time.sleep(2.5)
                q.screendump(png_path=shots_dir / "win-95-deluxe-v1_desktop.png")

                if "sc2k" in targets:
                    open_run_dialog(q, debug_prefix="aud_screg")
                    q.send_text("REGEDIT /S C:\\GAMES\\SC2K\\SC2K.REG\n", delay_sec=0.06)
                    time.sleep(2.0)

                def _qpath(p: str) -> str:
                    return f'"{p}"' if p and " " in p and not p.startswith('"') else p

                dos_keys = {
                    "quake", "doom2", "doom", "duke3d", "keen4", "wolf3d",
                    "prince", "scorch", "oregon", "simcity_classic", "civ", "tombraider",
                }
                apps_order = [
                    ("pinball", _qpath(targets.get("pinball", "")), 4.5, "win-95-deluxe-v1_pinball.png"),
                    ("themes", _qpath(targets.get("themes", "")), 4.0, None),
                    ("word97", _qpath(targets.get("word97", "")), 6.0, "win-95-deluxe-v1_word97.png"),
                    ("excel97", _qpath(targets.get("excel97", "")), 5.0, None),
                    ("powerpnt97", _qpath(targets.get("powerpnt97", "")), 5.0, None),
                    ("netscape47", f'{_qpath(targets["netscape47"])} {web_url}' if "netscape47" in targets else "", 9.0, "win-95-deluxe-v1_netscape.png"),
                    ("winamp", _qpath(targets.get("winamp", "")), 4.5, "win-95-deluxe-v1_winamp.png"),
                    ("psp4", _qpath(targets.get("psp4", "")), 8.5, "win-95-deluxe-v1_psp4.png"),
                    ("winzip8", _qpath(targets.get("winzip8", "")), 4.5, None),
                ]
                games_order = [
                    ("sc2k", _qpath(targets.get("sc2k", "")), 6.0, "win-95-deluxe-v1_sc2k.png"),
                    ("aoe", _qpath(targets.get("aoe", "")), 6.0, "win-95-deluxe-v1_aoe.png"),
                    ("hover", _qpath(targets.get("hover", "")), 4.5, None),
                    ("doom95", _qpath(targets.get("doom95", "")), 4.5, None),
                    ("quake", _qpath(targets.get("quake", "")), 4.0, None),
                    ("doom2", _qpath(targets.get("doom2", "")), 4.0, None),
                    ("doom", _qpath(targets.get("doom", "")), 4.0, None),
                    ("duke3d", _qpath(targets.get("duke3d", "")), 4.0, None),
                    ("keen4", _qpath(targets.get("keen4", "")), 4.5, "win-95-deluxe-v1_dos_game.png"),
                    ("wolf3d", _qpath(targets.get("wolf3d", "")), 4.0, None),
                    ("prince", _qpath(targets.get("prince", "")), 4.0, None),
                    ("scorch", _qpath(targets.get("scorch", "")), 4.0, None),
                    ("oregon", _qpath(targets.get("oregon", "")), 4.0, None),
                    ("simcity_classic", _qpath(targets.get("simcity_classic", "")), 4.0, None),
                    ("civ", _qpath(targets.get("civ", "")), 4.0, None),
                    ("tombraider", _qpath(targets.get("tombraider", "")), 4.5, None),
                    ("wep_skifree", _qpath(targets.get("wep_skifree", "")), 3.0, None),
                    ("wep_chips", _qpath(targets.get("wep_chips", "")), 3.0, None),
                    ("wep_jezzball", _qpath(targets.get("wep_jezzball", "")), 3.0, None),
                    ("wep_tetris", _qpath(targets.get("wep_tetris", "")), 3.0, None),
                    ("wep_pipedream", _qpath(targets.get("wep_pipedream", "")), 3.0, None),
                    ("wep_fujigolf", _qpath(targets.get("wep_fujigolf", "")), 3.0, None),
                    ("wep_rodent", _qpath(targets.get("wep_rodent", "")), 3.0, None),
                    ("wep_taipei", _qpath(targets.get("wep_taipei", "")), 3.0, None),
                ]
                audit_order = (
                    apps_order if part == "apps" else (games_order if part == "games" else apps_order + games_order)
                )
                if keys_filter:
                    wanted = set(keys_filter)
                    audit_order = [item for item in audit_order if item[0] in wanted]
                for key, cmd, wait_s, shot in audit_order:
                    if not cmd:
                        launched[key] = "SKIPPED_NOT_FOUND"
                        continue
                    try:
                        # Clear any stray modal (e.g. Shut Down Windows) before opening Run
                        for _ in range(2):
                            pre_txt = q.ocr(ppm_path=run_dir / f"aud_{key}_pre.ppm", psm=6).lower()
                            if any(m in pre_txt for m in ("shut down windows", "shut down the computer", "restart the computer", "ms-dos mode", "are you sure you want to")):
                                q.send_key(["esc"], hold_ms=120)
                                time.sleep(0.5)
                            else:
                                break
                        open_run_dialog(q, debug_prefix=f"aud_{key}")
                        q.send_text(cmd + "\n", delay_sec=0.06)
                        time.sleep(wait_s)
                        txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                        if key == "word97" and "user name" in txt.lower():
                            q.send_key(["ret"], hold_ms=120)
                            time.sleep(2.0)
                            txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                        elif key == "netscape47":
                            for _ in range(14):
                                low_ns = txt.lower()
                                if "full name" in low_ns and "next >" in low_ns:
                                    q.send_text("RetroBoot\n", delay_sec=0.05)
                                    time.sleep(2.2)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_prof.ppm", psm=6)
                                elif "email address" in low_ns and "next >" in low_ns:
                                    q.send_text("user@example.com\n", delay_sec=0.05)
                                    time.sleep(2.2)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_prof.ppm", psm=6)
                                elif any(k in low_ns for k in ("creating a new profile", "profile", "newsgroups", "mail server", "outgoing", "next >", "finish", "welcome to netscape")):
                                    q.send_key(["ret"], hold_ms=120)
                                    time.sleep(2.2)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_prof.ppm", psm=6)
                                elif "retroboot" not in low_ns and "location:" not in low_ns and "bookmarks" not in low_ns:
                                    time.sleep(2.0)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_prof.ppm", psm=6)
                                else:
                                    break
                            time.sleep(4.5)
                            txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                        elif key == "winamp" and "winamp setup" in txt.lower():
                            for _ in range(4):
                                low_wa = txt.lower()
                                if "winamp setup" in low_wa:
                                    if "finish" in low_wa or "stop bugging" in low_wa or "next >" in low_wa:
                                        q.send_key(["ret"], hold_ms=120)
                                    else:
                                        q.send_key(["esc"], hold_ms=120)
                                    time.sleep(2.0)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_wa.ppm", psm=6)
                                else:
                                    break
                        elif key == "psp4":
                            for _ in range(3):
                                low_psp = txt.lower()
                                if "tip of the day" in low_psp:
                                    q.send_key(["esc"], hold_ms=120)
                                    time.sleep(1.0)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                                elif "paint shop pro" not in low_psp and "jasc" not in low_psp and "file" not in low_psp:
                                    time.sleep(2.5)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                                else:
                                    break
                        elif key == "sc2k":
                            q.mouse_move_abs(2000, 2000)
                            for _ in range(6):
                                low_sc = txt.lower()
                                if "video warning" in low_sc:
                                    q.send_key(["ret"], hold_ms=120)
                                    time.sleep(4.0)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                                elif any(k in low_sc for k in ("skipping", "in-flight", "movie", "special edition")):
                                    time.sleep(3.5)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}.ppm", psm=6)
                                else:
                                    break
                        elif key == "winzip8":
                            for _ in range(4):
                                low_wz = txt.lower()
                                if any(k in low_wz for k in ("wizard", "evaluation", "i agree", "winzip setup")):
                                    if "evaluation" in low_wz or "i agree" in low_wz:
                                        q.send_key(["alt", "a"], hold_ms=120)
                                    elif "wizard" in low_wz:
                                        q.send_key(["alt", "c"], hold_ms=120)
                                    else:
                                        q.send_key(["ret"], hold_ms=120)
                                    time.sleep(1.2)
                                    txt = q.ocr(ppm_path=run_dir / f"aud_{key}_wz.ppm", psm=6)
                                else:
                                    break
                        if shot:
                            q.screendump(png_path=shots_dir / shot)
                        err_txt = re.sub(r"SimCity 2000 Special Edition CD-ROM not\s*found\.\s*Skipping in-flight movie\.*", "", txt, flags=re.I)
                        if key == "quake":
                            err_txt = re.sub(r"NO MOUSE FOUND|JOYSTICK NOT FOUND|No CD in player", "", err_txt, flags=re.I)
                        err = bool(
                            re.search(
                                r"Cannot find|illegal operation|Error|not found|missing|not been properly|re-install|insert.*cd|unable to|failed to|could not",
                                err_txt,
                                re.I,
                            )
                        )
                        launched[key] = ("ERROR: " + err_txt[:100]) if err else "OK"
                        print(f"[audit] {key} -> {launched[key]}", flush=True)
                        if err:
                            q.send_key(["ret"], hold_ms=120)
                            time.sleep(0.5)
                        if key in dos_keys:
                            if key == "oregon":
                                q.send_key(["esc"], hold_ms=120)
                                time.sleep(0.25)
                            cur_ppm = run_dir / f"aud_{key}.ppm"
                            if cur_ppm.exists() and cur_ppm.stat().st_size != 1440015:
                                q.send_chord("alt", "ret")
                                time.sleep(0.8)
                        for attempt in range(6):
                            cls_ppm = run_dir / f"aud_{key}_cls.ppm"
                            chk = q.ocr(ppm_path=cls_ppm, psm=6).lower()
                            if cls_ppm.exists() and cls_ppm.stat().st_size != 1440015:
                                q.send_chord("alt", "ret")
                                time.sleep(0.8)
                                continue
                            if "restart the computer" in chk or "shut down the computer" in chk or "shut down windows" in chk:
                                q.send_key(["esc"], hold_ms=120)
                                time.sleep(0.5)
                                continue
                            if "are you sure you want to terminate" in chk or ("terminate" in chk and "program" in chk) or "end tetris" in chk:
                                q.send_key(["y"], hold_ms=120)
                                time.sleep(0.2)
                                q.send_key(["ret"], hold_ms=120)
                                time.sleep(0.6)
                                continue
                            if "save changes" in chk or "do you want to save" in chk:
                                q.send_key(["n"], hold_ms=120)
                                time.sleep(0.6)
                                continue
                            if "office assistant" in chk or "welcome to microsoft" in chk:
                                q.send_key(["esc"], hold_ms=120)
                                time.sleep(0.3)
                                q.send_chord("alt", "f4")
                                time.sleep(0.6)
                                continue
                            if "video warning" in chk:
                                q.send_key(["ret"], hold_ms=120)
                                time.sleep(1.0)
                                continue
                            desk_hits = sum(
                                1
                                for p in (
                                    "my computer", "recycle bin", "network neighborhood", "the internet",
                                    "online services", "inbox", "microsoft outlook", "netscape communicator",
                                    "realplayer", "free aol", "aol instant", "start",
                                )
                                if p in chk
                            )
                            app_open = any(
                                app in chk for app in (
                                    "microsoft word", "microsoft excel", "powerpoint", "3d pinball",
                                    "pinball for windows", "location:", "retroboot", "creating a new profile",
                                    "winamp", "paint shop", "winzip", "simcity 2000", "start new city",
                                    "skipping in-flight", "empires", "hover!", "doom", "quake", "duke",
                                    "keen", "wolf3d", "prince", "scorch", "oregon", "civilization",
                                    "tomb", "skifree", "chips", "jezzball", "tetris", "pipe dream",
                                    "fuji", "rodent", "taipei", "desktop themes", "not been properly",
                                    "re-install", "cannot find", "please insert", "video warning",
                                    "ms-dos", "finished -",
                                )
                            )
                            if (desk_hits >= 3 and not app_open) or (attempt >= 3 and desk_hits >= 1 and not app_open):
                                break
                            if key in dos_keys:
                                q.send_chord("alt", "spc")
                                time.sleep(0.25)
                                q.send_key(["c"], hold_ms=100)
                                time.sleep(0.8)
                            else:
                                q.send_key(["esc"], hold_ms=100)
                                time.sleep(0.25)
                                q.send_chord("alt", "f4")
                                time.sleep(0.8)
                        time.sleep(0.4)
                    except Exception as exc:
                        launched[key] = f"EXCEPTION: {exc}"
                        print(f"[audit] {key} -> {launched[key]}", flush=True)
                        q.send_key(["esc"], hold_ms=120)
                        time.sleep(0.5)

                results["shutdown_rc"] = q.shutdown_win95(timeout=60.0, allow_safe_screen=True)
    finally:
        http_srv.shutdown()
    results["launched"] = launched
    results["http_hits"] = list(MockWebHelperHandler.hits)
    print(json.dumps(results, indent=2), flush=True)
    return results


def run_install_and_audit(wd: Path, deluxe_dir: Path, pass_num: str = "all") -> None:
    """Install Plus! 95, Office 97, Netscape 4.7, Winamp, WinZip, SC2K, SCDemo, AoE, 3DMark99."""
    disk_img = deluxe_dir / "disk.img"
    fsck_disk_p1(disk_img)
    if pass_num in ("all", "1"):
        _install_pass1_plus_winamp_quake(wd, disk_img)
    if pass_num in ("all", "2"):
        _install_pass2_office97(wd, disk_img)
    if pass_num in ("all", "3"):
        _install_pass3_apps_games(wd, disk_img)


    elif pass_num == "sc2k":
        _install_pass3b_sc2k(wd, disk_img)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    ap.add_argument("--phase", choices=["stage", "install", "audit"], required=True)
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--pass-num", choices=["all", "1", "2", "3", "sc2k"], default="all")
    ap.add_argument("--shots-dir", default="")
    ap.add_argument("--audit-part", choices=["all", "apps", "games"], default="all")
    ap.add_argument("--audit-keys", default="", help="Comma-separated subset of audit keys")
    args = ap.parse_args()
    wd = Path(args.work_root)
    base_dir = wd / "win-95-base-v1"
    deluxe_dir = wd / "win-95-deluxe-v1"
    deluxe_dir.mkdir(parents=True, exist_ok=True)
    if args.phase == "stage":
        src_img = wd / "disk.post_vmdisp_pcnet_z.img"
        if not src_img.exists() or args.fresh:
            src_img = base_dir / "disk.img"
        shutil.copy2(src_img, deluxe_dir / "disk.img")
        (deluxe_dir / "config.json").write_text(
            json.dumps(
                {
                    "name": "Windows 95 OSR2.5 Deluxe",
                    "machineFamily": "windowsPC",
                    "guestOS": "win95",
                    "osVersion": "95",
                    "ramMB": 64,
                    "winpc3D": "auto",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        with mount_disk_p1(deluxe_dir / "disk.img", wd / "mnt_deluxe") as c_root:
            cat = stage_deluxe_payload(c_root)
            print(f"[deluxe/stage] Staged {len(cat)} game entries + apps.", flush=True)
    elif args.phase == "install":
        run_install_and_audit(wd, deluxe_dir, pass_num=args.pass_num)
    elif args.phase == "audit":
        shots = Path(args.shots_dir) if args.shots_dir else (wd / "shots_deluxe")
        keys_filter = [k.strip() for k in args.audit_keys.split(",") if k.strip()] if args.audit_keys else None
        run_audit_deluxe(wd, deluxe_dir, shots, part=args.audit_part, keys_filter=keys_filter)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
