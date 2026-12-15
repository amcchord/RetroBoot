"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from qemu_harness import QemuSession


SOURCES = Path(os.environ.get("RB_WIN_SOURCES", "sources")).resolve()


DEFAULT_WORK_ROOT = Path(os.environ.get("RB_WIN95_WORK", "work-95")).resolve()


# Keep locally supplied keys out of child process environments.
_local_keys = {name: os.environ.pop(name, "").strip()
               for name in ("RB_OFF97_KEY", "RB_PLUS95_KEY", "RB_PLUS98_KEY")}


def load_env_key(name: str) -> str:
    if not _local_keys.get(name):
        raise RuntimeError(f"Supply an authorized license key locally in {name} before running this installer")
    return _local_keys[name]


def write_dos_text(path: Path, text: str) -> None:
    lines = text.replace("\r\n", "\n").split("\n")
    path.write_bytes(("\r\n".join(lines)).encode("ascii"))


@contextmanager
def mount_disk_p1(disk_img: Path, mnt_dir: Path) -> Iterator[Path]:
    mnt_dir.mkdir(parents=True, exist_ok=True)
    loop = subprocess.check_output(
        ["losetup", "-o", str(2048 * 512), "-f", "--show", str(disk_img)], text=True
    ).strip()
    try:
        subprocess.run(["mount", "-t", "vfat", "-o", "shortname=mixed", loop, str(mnt_dir)], check=True)
        try:
            yield mnt_dir
        finally:
            subprocess.run(["umount", str(mnt_dir)], check=True)
    finally:
        subprocess.run(["losetup", "-d", loop], check=True)


def fsck_disk_p1(disk_img: Path) -> None:
    loop = subprocess.check_output(["losetup", "-o", str(2048 * 512), "-f", "--show", str(disk_img)], text=True).strip()
    try:
        subprocess.run(["fsck.fat", "-a", loop], check=False)
    finally:
        subprocess.run(["losetup", "-d", loop], check=True)


def open_run_dialog(q: QemuSession, *, debug_prefix: str = "run") -> None:
    """Open the Win95 Start -> Run dialog reliably and wait until it is visible."""
    for attempt in range(6):
        q.send_key(["ctrl", "esc"], hold_ms=120)
        time.sleep(1.2)
        txt = q.ocr(ppm_path=q.work_dir / f"{debug_prefix}_start.ppm", psm=6)
        if re.search(r"Programs|Documents|Settings|Shut Down", txt, re.I):
            q.send_key(["r"], hold_ms=140)
            try:
                q.wait_text(r"Type the name|Open:|Browse", timeout=10, interval=0.8, debug_prefix=debug_prefix)
                time.sleep(0.4)
                return
            except TimeoutError:
                q.send_key(["esc"], hold_ms=100)
                time.sleep(0.6)
        time.sleep(2.0)
    raise RuntimeError("Could not open Win95 Start -> Run dialog")


def _handle_pnp_step(q: QemuSession, txt: str, *, id_entered: list[bool]) -> str:
    """Handle any Win95 PnP / Driver / Network / Restart popup. Returns status tag."""
    if re.search(r"Unable to load the dynamic link library", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "dll_warn"
    if re.search(r"Version Conflict|keep this file", txt, re.I):
        q.send_key(["alt", "y"], hold_ms=120)
        return "ver_conflict"
    if re.search(r"Press a key to continue", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "press_key"
    if re.search(r"You must provide computer and workgroup|must provide computer", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "net_warn"
    if re.search(r"Computer name:", txt, re.I) and re.search(r"Workgroup:", txt, re.I):
        if not id_entered[0]:
            q.send_text("RETROBOOT\tWORKGROUP\tRetroBoot Win95", delay_sec=0.04)
            id_entered[0] = True
            time.sleep(0.3)
        q.send_key(["ret"], hold_ms=120)
        return "net_id"
    if re.search(r"Files Needed|Copy files from", txt, re.I):
        q.send_key(["end"], hold_ms=80)
        for _ in range(36):
            q.send_key(["backspace"], hold_ms=40)
            time.sleep(0.02)
        if re.search(r"Voodoo|3dfx|voodoo2|glide|fxmemmap", txt, re.I):
            q.send_text("C:\\DRIVERS\\VOODOO2", delay_sec=0.04)
        elif re.search(r"VBEMP|VESA", txt, re.I):
            q.send_text("C:\\DRIVERS\\VBEMP", delay_sec=0.04)
        elif re.search(r"PCnet|AMD|PCNTN3", txt, re.I):
            q.send_text("C:\\DRIVERS\\PCNET", delay_sec=0.04)
        elif re.search(r"ORiNOCO|WaveLAN|WLLUC|WCLUC", txt, re.I):
            q.send_text("C:\\DRIVERS\\ORINOCO", delay_sec=0.04)
        elif re.search(r"VMMouse|VMware", txt, re.I):
            q.send_text("C:\\DRIVERS\\VMMOUSE", delay_sec=0.04)
        else:
            q.send_text("D:\\WIN95", delay_sec=0.04)
        time.sleep(0.35)
        q.send_key(["ret"], hold_ms=120)
        return "files_needed"
    if re.search(r"Insert Disk|Please insert the disk", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "insert_disk"
    if re.search(r"Windows Help|Help Topics", txt, re.I) and not re.search(r"Do you want to keep this file", txt, re.I):
        q.send_key(["alt", "f4"], hold_ms=120)
        return "close_help"
    if re.search(r"You are about to cancel|sure you want to do this", txt, re.I):
        q.send_key(["alt", "n"], hold_ms=120)
        return "cancel_abort"
    if re.search(r"System Settings Change", txt, re.I) or (
        re.search(r"restart your computer", txt, re.I)
        and not re.search(r"WARNING:|currently searching|While detection|detection is in progress", txt, re.I)
    ):
        q.send_key(["ret"], hold_ms=120)
        return "restart"
    if re.search(r"Set Windows Password|Confirm new password", txt, re.I):
        q.send_key(["backspace"], hold_ms=100)
        time.sleep(0.1)
        q.send_key(["shift", "tab"], hold_ms=100)
        time.sleep(0.1)
        q.send_key(["backspace"], hold_ms=100)
        time.sleep(0.1)
        q.send_key(["ret"], hold_ms=120)
        return "net_pw_confirm"
    if re.search(r"Enter (?:Network|Windows) Password|Microsoft Networking", txt, re.I):
        q.send_text("RetroBoot", delay_sec=0.04)
        time.sleep(0.2)
        q.send_key(["ret"], hold_ms=120)
        return "net_pw"
    if re.search(r"Microsoft Windows 95 Startup Menu", txt, re.I):
        q.send_key(["1"], hold_ms=100)
        time.sleep(0.2)
        q.send_key(["ret"], hold_ms=120)
        return "boot_menu"
    if re.search(r"ScanDisk found|Don't Fix|Surface scan|Safe Recovery", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "scandisk"
    if re.search(r"Configuration Profile|Select Profile|wireless profile|pull-down menu", txt, re.I):
        q.send_key(["ret"], hold_ms=120)
        return "orinoco_profile"
    if re.search(r"DHCP Client|unable to obtain an IP|future DHCP messages", txt, re.I):
        q.send_key(["alt", "n"], hold_ms=120)
        return "dhcp_no"
    if re.search(
        r"New Hardware Found|Add New Hardware Wizard|Display Properties|Select Device|finished detecting|fished detecting|ready to install|click Finish|cick Finish",
        txt,
        re.I,
    ):
        if not re.search(r"currently searching|progress indicator|installing the software|While detection|detection is in progress|Please wait|Building a driver", txt, re.I):
            if re.search(r"Finish|fiish|Next|OK|Details", txt, re.I):
                q.send_key(["ret"], hold_ms=120)
                return "wiz_next"
    return "idle"
