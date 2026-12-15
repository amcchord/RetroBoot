"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from qemu_harness import QemuSession


AUTOEXEC_BASE_TEXT = (
    "@ECHO OFF\n"
    "IF EXIST C:\\RBQA\\PRE.REG C:\\WINDOWS\\REGEDIT.EXE /L:C:\\WINDOWS\\SYSTEM.DAT /R:C:\\WINDOWS\\USER.DAT C:\\RBQA\\PRE.REG\n"
    "IF EXIST C:\\RBQA\\PRE.REG DEL C:\\RBQA\\PRE.REG\n"
    "SET FX_GLIDE_NO_SPLASH=1\n"
)


SOURCES = Path(os.environ.get("RB_WIN_SOURCES", "sources")).resolve()


QEMU_R1_DIR = Path(os.environ.get("RB_WIN_QEMU", "qemu-x86")).resolve()


QEMU_R1_BIN = QEMU_R1_DIR / "bin/qemu-system-i386"


QEMU_R1_SHARE = QEMU_R1_DIR / "share/qemu"


QEMU_R1_BIOS = QEMU_R1_SHARE / "bios-256k.bin"


QEMU_R1_ACPI = QEMU_R1_SHARE / "acpi-rb-battery.aml"


RB_DISPLAY_MODES: tuple[tuple[int, int], ...] = (
    (640, 480),
    (800, 600),
    (960, 540),
    (960, 600),
    (960, 720),
    (1024, 600),
    (1024, 768),
    (1152, 864),
    (1280, 720),
    (1280, 800),
    (1280, 960),
    (1280, 1024),
    (1366, 768),
    (1440, 900),
    (1600, 900),
    (1600, 1200),
    (1680, 1050),
    (1920, 1080),
    (1920, 1200),
)


DESKTOP_CLUTTER_PREFIXES: tuple[str, ...] = (
    "setup msn internet access",
    "setup the microsoft network",
    "online services",
    "connect to the internet",
    "outlook express",
    "wi-fi monitor",
    "retroboot web helper",
    "netscape communicator",
    "winamp",
    "3dmark 99 max",
    "microsoft word",
    "microsoft outlook",
    "realplayer g2",
)


def build_v2_base_reg() -> str:
    """Return REGEDIT4 patch configuring RBDISP9X, vmdisp9x modes, silent Windows Logon, Z: share, and MSN desktop removal."""
    lines = [
        "REGEDIT4",
        "",
        "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run]",
        '"RetroBootDisplay"="C:\\\\WINDOWS\\\\RBDISP9X.EXE"',
        "",
        "[HKEY_LOCAL_MACHINE\\Network\\Logon]",
        '"PrimaryProvider"="Windows Logon"',
        '"LMLogon"=dword:00000000',
        '"ProcessLoginScript"=dword:00000000',
        '"username"="RetroBoot User"',
        "",
        "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Winlogon]",
        '"AutoAdminLogon"="1"',
        '"DefaultUserName"="RetroBoot User"',
        '"DefaultPassword"=""',
        "",
        "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\Network]",
        '"DisablePwdCaching"=dword:00000001',
        "",
        "[-HKEY_CURRENT_USER\\Network\\Persistent\\Z]",
        "",
        "",
        "",
        "",
        "",
        "",
        "[-HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\explorer\\Desktop\\NameSpace\\{88667D10-10F0-11D0-8150-00AA00BF8457}]",
        "",
        "[-HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Streams\\Desktop]",
        "",
    ]
    for bpp in (16, 32):
        for w, h in RB_DISPLAY_MODES:
            lines.append(f"[HKEY_LOCAL_MACHINE\\System\\CurrentControlSet\\Services\\Class\\Display\\0000\\MODES\\{bpp}\\{w},{h}]")
            lines.append("")
    return "\n".join(lines)


def declutter_desktop(c_root: Path, *, remove_all_shortcuts: bool = False) -> None:
    """Remove cluttered desktop links/folders from Desktop and All Users\\Desktop."""
    for rel in ("WINDOWS/Desktop", "WINDOWS/All Users/Desktop"):
        dd = c_root / rel
        if not dd.is_dir():
            continue
        for entry in list(dd.iterdir()):
            low = entry.name.lower()
            should_rm = remove_all_shortcuts or any(low.startswith(pref) for pref in DESKTOP_CLUTTER_PREFIXES)
            if should_rm:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.chmod(0o644)
                    entry.unlink()
    for pwl in list((c_root / "WINDOWS").glob("*.pwl")) + list((c_root / "WINDOWS").glob("*.PWL")):
        pwl.chmod(0o644)
        pwl.unlink()


# Keep locally supplied keys out of child process environments.
_local_keys = {name: os.environ.pop(name, "").strip()
               for name in ("RB_OFF97_KEY", "RB_PLUS95_KEY", "RB_PLUS98_KEY")}


def load_env_key(name: str) -> str:
    if not _local_keys.get(name):
        raise RuntimeError(f"Supply an authorized license key locally in {name} before running this installer")
    return _local_keys[name]


def run_local(cmd: str) -> None:
    subprocess.run(["bash", "-ec", cmd], check=True)


def local_path(p: Path) -> str:
    path = str(p.resolve())
    if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", path):
        raise ValueError("Use a plain working path without spaces or shell characters")
    return path


def write_dos_text(path: Path, text: str) -> None:
    lines = text.replace("\r\n", "\n").split("\n")
    path.write_bytes(("\r\n".join(lines)).encode("ascii"))


@contextmanager
def mount_disk_p1(disk_img: Path, mnt_dir: Path) -> Iterator[Path]:
    mnt_dir.mkdir(parents=True, exist_ok=True)
    loop = subprocess.check_output(
        ["losetup", "-P", "-f", "--show", str(disk_img)], text=True
    ).strip()
    subprocess.run(["udevadm", "settle"], check=True)
    try:
        part = f"{loop}p1"
        subprocess.run(["mount", "-t", "vfat", part, str(mnt_dir)], check=True)
        try:
            yield mnt_dir
        finally:
            subprocess.run(["umount", str(mnt_dir)], check=True)
    finally:
        subprocess.run(["losetup", "-d", loop], check=True)


@contextmanager
def mount_iso(iso_path: Path, mnt_dir: Path) -> Iterator[Path]:
    mnt_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["mount", "-o", "loop,ro", str(iso_path), str(mnt_dir)], check=True)
    try:
        yield mnt_dir
    finally:
        subprocess.run(["umount", str(mnt_dir)], check=True)


def start_mock_power_server(sock_path: Path, state_holder: dict[str, object]) -> tuple[threading.Event, threading.Thread]:
    if sock_path.exists():
        sock_path.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(4)
    srv.settimeout(0.5)
    stop = threading.Event()
    conns: list[socket.socket] = []

    def loop() -> None:
        last_sent: dict[str, object] | None = None
        while not stop.is_set():
            try:
                c, _ = srv.accept()
                c.settimeout(0.5)
                try:
                    c.recv(4096)
                except OSError:
                    pass
                try:
                    c.sendall(b'{"type":"hello","version":1}\n')
                    msg = dict(state_holder)
                    c.sendall((json.dumps(msg) + "\n").encode("utf-8"))
                    last_sent = msg
                    conns.append(c)
                except OSError:
                    try:
                        c.close()
                    except OSError:
                        pass
            except socket.timeout:
                pass
            cur = dict(state_holder)
            if cur != last_sent:
                line = (json.dumps(cur) + "\n").encode("utf-8")
                for c in list(conns):
                    try:
                        c.sendall(line)
                    except OSError:
                        conns.remove(c)
                last_sent = cur
        for c in conns:
            try:
                c.close()
            except OSError:
                pass
        srv.close()

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return stop, t


_DIALOG_COOLDOWN: dict[str, float] = {}


def _cooldown_ok(key: str, sec: float) -> bool:
    now = time.monotonic()
    if now - _DIALOG_COOLDOWN.get(key, 0.0) < sec:
        return False
    _DIALOG_COOLDOWN[key] = now
    return True


def _win_dialog_tick(q: QemuSession, txt: str) -> None:
    if re.search(r"Please wait while Windows|Building driver information|Windows is installing the software", txt, re.I):
        return
    if re.search(r"Add/Edit Configuration Profile|Activate a wireless profile|Select Profile", txt, re.I):
        if _cooldown_ok("orinoco_profile", 4.0):
            q.send_key(["alt", "o"])
    elif re.search(r"Locate File|Copy files from|cannot be found|File.*was not found|Insert the disk|Insert Disk", txt, re.I):
        if _cooldown_ok("copy_files", 5.0):
            u = txt.upper()
            src = "C:\\DRIVERS\\ORINOCO" if any(k in u for k in ("ORINOCO", "LUC48", "WCLUC", "WLLUC", "WNLUC", "WALUC", "WILUC", "WULUC")) else "C:\\W98INST"
            q.send_text(src)
            time.sleep(0.2)
            q.send_key(["ret"])
    elif re.search(r"ORiNOCO Client Manager|Welcome to the InstallShield|Choose Destination|Select Components|InstallShield Wizard Complete", txt, re.I):
        if _cooldown_ok("installshield", 4.0):
            q.send_key(["ret"])
    elif re.search(r"Startup Menu", txt, re.I):
        if _cooldown_ok("startup_menu", 4.0):
            q.send_key(["1"])
            time.sleep(0.2)
            q.send_key(["ret"])
    elif re.search(r"Enter Windows Password|Enter Network Password|Log On to Windows|ScanDisk|press any|routed incorrectly", txt, re.I):
        if _cooldown_ok("login", 4.0):
            q.send_key(["ret"])
    elif re.search(r"Welcome to Windows 98|Register Now|Discover Windows 98|Maintain Your Computer", txt, re.I):
        if _cooldown_ok("welcome98", 5.0):
            q.send_key(["alt", "f4"])
    elif re.search(r"Click Finish|has finished installing the software", txt, re.I):
        if _cooldown_ok("wizard_finish", 5.0):
            q.send_key(["ret"])
    elif re.search(r"ready to install the best driver", txt, re.I):
        if _cooldown_ok("wizard_best", 8.0):
            q.send_key(["ret"])
    elif re.search(r"This wizard searches for new drivers|What do you want Windows to do|will search for new drivers|found an updated driver|What do you want to install", txt, re.I):
        if _cooldown_ok("wizard_next", 4.0):
            q.send_key(["ret"])
    elif re.search(r"System Settings Change|Restart Your Computer|must restart|Do you want to restart", txt, re.I):
        if _cooldown_ok("restart", 6.0):
            q.send_key(["ret"])
    elif re.search(r"License Agreement|Do you accept", txt, re.I):
        if _cooldown_ok("eula", 4.0):
            q.send_key(["alt", "y"])


def _set_winini_run(win_dir: Path, run_cmd: str) -> None:
    win_ini = win_dir / "WIN.INI"
    raw = win_ini.read_text(encoding="latin1", errors="ignore") if win_ini.exists() else "[windows]\r\n"
    out_lines: list[str] = []
    in_win = False
    replaced = False
    for line in raw.splitlines():
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if in_win and not replaced:
                if run_cmd:
                    out_lines.append(f"run={run_cmd}")
                replaced = True
            in_win = st.lower() == "[windows]"
            out_lines.append(line)
        elif in_win and st.lower().startswith("run="):
            if not replaced:
                out_lines.append(f"run={run_cmd}" if run_cmd else "run=")
                replaced = True
        else:
            out_lines.append(line)
    if not replaced:
        if not in_win:
            out_lines.append("[windows]")
        out_lines.append(f"run={run_cmd}" if run_cmd else "run=")
    write_dos_text(win_ini, "\n".join(out_lines) + "\n")


def _patch_msdos_sys(c_root: Path, *, autoscan: int, bootmenu: int = 0) -> None:
    msdos = c_root / "MSDOS.SYS"
    if not msdos.exists():
        return
    msdos.chmod(0o644)
    txt = msdos.read_text(encoding="latin1", errors="ignore")
    for k, v in (("AutoScan", str(autoscan)), ("BootMenu", str(bootmenu))):
        if re.search(rf"(?im)^{k}=", txt):
            txt = re.sub(rf"(?im)^{k}=.*$", f"{k}={v}", txt)
        elif "[Options]" in txt:
            txt = txt.replace("[Options]\r\n", f"[Options]\r\n{k}={v}\r\n")
    write_dos_text(msdos, txt)
