"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import threading
import time
import zlib
from pathlib import Path
from typing import Any


DEFAULT_QEMU_ROOT = Path(os.environ.get("RB_WIN_QEMU", "qemu-x86")).resolve()


QKEY_MAP: dict[str, list[str]] = {
    " ": ["spc"],
    "\n": ["ret"],
    "\r": ["ret"],
    "\t": ["tab"],
    "-": ["minus"],
    "_": ["shift", "minus"],
    "=": ["equal"],
    "+": ["shift", "equal"],
    "[": ["bracket_left"],
    "{": ["shift", "bracket_left"],
    "]": ["bracket_right"],
    "}": ["shift", "bracket_right"],
    "\\": ["backslash"],
    "|": ["shift", "backslash"],
    ";": ["semicolon"],
    ":": ["shift", "semicolon"],
    "'": ["apostrophe"],
    '"': ["shift", "apostrophe"],
    ",": ["comma"],
    "<": ["shift", "comma"],
    ".": ["dot"],
    ">": ["shift", "dot"],
    "/": ["slash"],
    "?": ["shift", "slash"],
    "`": ["grave_accent"],
    "~": ["shift", "grave_accent"],
    "!": ["shift", "1"],
    "@": ["shift", "2"],
    "#": ["shift", "3"],
    "$": ["shift", "4"],
    "%": ["shift", "5"],
    "^": ["shift", "6"],
    "&": ["shift", "7"],
    "*": ["shift", "8"],
    "(": ["shift", "9"],
    ")": ["shift", "0"],
}


def char_to_qkeys(ch: str) -> list[str]:
    if ch in QKEY_MAP:
        return QKEY_MAP[ch]
    if "a" <= ch <= "z" or "0" <= ch <= "9":
        return [ch]
    if "A" <= ch <= "Z":
        return ["shift", ch.lower()]
    raise ValueError(f"Unsupported key character: {ch!r}")


def _parse_ppm(ppm_path: str | Path) -> tuple[int, int, bytes]:
    raw = Path(ppm_path).read_bytes()
    idx = 0
    n = len(raw)

    def next_token() -> bytes:
        nonlocal idx
        while idx < n and (raw[idx] in b" \t\r\n" or raw[idx : idx + 1] == b"#"):
            if raw[idx : idx + 1] == b"#":
                while idx < n and raw[idx] != 10:
                    idx += 1
            else:
                idx += 1
        start = idx
        while idx < n and raw[idx] not in b" \t\r\n":
            idx += 1
        return raw[start:idx]

    magic = next_token()
    if magic != b"P6":
        raise ValueError(f"Unsupported PPM format: {magic!r}")
    width = int(next_token())
    height = int(next_token())
    maxval = int(next_token())
    if maxval != 255:
        raise ValueError(f"Unsupported maxval: {maxval}")
    idx += 1
    return width, height, raw[idx : idx + width * height * 3]


def ppm_to_png(ppm_path: str | Path, png_path: str | Path) -> tuple[int, int]:
    """Convert binary PPM (P6) to PNG without external dependencies."""
    width, height, pixels = _parse_ppm(ppm_path)
    stride = width * 3
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        scanlines.extend(pixels[y * stride : (y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(scanlines), level=3)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    Path(png_path).write_bytes(png)
    return width, height


def ppm_to_ocr_pgm_bytes(ppm_path: str | Path) -> bytes:
    """Convert binary PPM (P6) to 2x-upscaled grayscale PGM (P5) bytes for OCR."""
    w, h, pixels = _parse_ppm(ppm_path)
    gray = bytes(
        (pixels[i] * 77 + pixels[i + 1] * 150 + pixels[i + 2] * 29) >> 8
        for i in range(0, min(len(pixels), w * h * 3), 3)
    )
    out = bytearray(f"P5\n{w * 2} {h * 2}\n255\n".encode("ascii"))
    for y in range(h):
        row = gray[y * w : (y + 1) * w]
        doubled = bytes(b for b in row for _ in (0, 1))
        out.extend(doubled)
        out.extend(doubled)
    return bytes(out)


def ppm_pixel_hash(ppm_path: str | Path) -> str:
    return hashlib.sha256(Path(ppm_path).read_bytes()).hexdigest()[:16]


class MockBatteryServer:
    """Unix-socket mock of hostd's power.sock for rb-battery APM 1.2 testing."""

    def __init__(self, sock_path: Path, *, percent: int = 72, ac: bool = False, charging: bool = False) -> None:
        self.sock_path = Path(sock_path)
        self.percent = percent
        self.ac = ac
        self.charging = charging
        self.seen: list[dict[str, Any]] = []
        self._srv: socket.socket | None = None
        self._conn: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> MockBatteryServer:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def start(self) -> None:
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sock_path.exists():
            self.sock_path.unlink()
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(str(self.sock_path))
        self._srv.listen(4)
        self._srv.settimeout(0.5)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _send_state(self, conn: socket.socket) -> None:
        msg = {
            "type": "battery",
            "present": True,
            "ac": self.ac,
            "charging": self.charging,
            "percent": self.percent,
            "time_to_empty_min": 145 if not self.ac else 0,
            "voltage_mv": 11400,
        }
        conn.sendall((json.dumps(msg) + "\n").encode("utf-8"))

    def update(self, *, percent: int | None = None, ac: bool | None = None, charging: bool | None = None) -> None:
        if percent is not None:
            self.percent = percent
        if ac is not None:
            self.ac = ac
        if charging is not None:
            self.charging = charging
        if self._conn is not None:
            try:
                self._send_state(self._conn)
            except OSError:
                pass

    def _serve(self) -> None:
        assert self._srv is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._conn = conn
            conn.settimeout(0.5)
            try:
                conn.sendall(b'{"type":"hello","version":1}\n')
                self._send_state(conn)
                buf = b""
                while not self._stop.is_set():
                    try:
                        chunk = conn.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if line:
                            self.seen.append(json.loads(line.decode("utf-8")))
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
                self._conn = None

    def close(self) -> None:
        self._stop.set()
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)


class QemuSession:
    """Manage a single RetroBoot QEMU i386 run via QMP with OCR, screenshots, and input helpers."""

    def __init__(
        self,
        disk_img: str | Path,
        work_dir: str | Path,
        *,
        qemu_root: str | Path = DEFAULT_QEMU_ROOT,
        accel: str = "kvm",
        cpu: str = "pentium",
        ram_mb: int = 64,
        vga: str = "std",
        boot: str = "c",
        floppy: str | Path | None = None,
        cdrom: str | Path | None = None,
        hdb: str | Path | None = None,
        nic: str = "pcnet",
        sound: str = "sb16",
        wav_out: str | Path | None = None,
        usb_tablet: bool = False,
        vmmouse: bool = True,
        voodoo2: bool = False,
        voodoo2_gl: str = "off",
        acpi: bool = False,
        battery_sock: str | Path | None = None,
        airport_sock: str | Path | None = None,
        bios_file: str | Path | None = None,
        smb_port: int | None = None,
        guestfwd_http: tuple[str, int, str, int] | None = None,
        serial_log: str | Path | None = None,
        extra_args: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.qmp_sock = self.work_dir / "qmp.sock"
        if self.qmp_sock.exists():
            self.qmp_sock.unlink()
        self.proc: subprocess.Popen[bytes] | None = None
        self.sock: socket.socket | None = None
        self._buf = b""

        qroot = Path(qemu_root)
        qemu_bin = qroot / "bin/qemu-system-i386"
        share_dir = qroot / "share/qemu"
        if bios_file is None and (share_dir / "bios-256k.bin").is_file():
            bios_file = share_dir / "bios-256k.bin"

        cmd: list[str] = [str(qemu_bin)]
        if accel == "kvm":
            cmd += ["-enable-kvm"]
        elif accel:
            cmd += ["-accel", accel]
        acpi_str = "on" if acpi else "off"
        mach = f"pc,acpi={acpi_str}"
        if not vmmouse:
            mach += ",vmport=off"
        cmd += ["-M", mach, "-cpu", cpu, "-m", str(ram_mb), "-L", str(share_dir)]
        if bios_file:
            cmd += ["-bios", str(bios_file)]
        cmd += [
            "-rtc", "base=localtime",
            "-display", "none",
            "-vga", vga,
            "-boot", f"order={boot}",
            "-drive", f"file={disk_img},format=raw,if=ide,index=0,media=disk",
            "-qmp", f"unix:{self.qmp_sock},server,nowait",
        ]
        if hdb:
            cmd += ["-drive", f"file={hdb},format=raw,if=ide,index=1,media=disk"]
        if cdrom:
            cmd += ["-drive", f"file={cdrom},format=raw,if=ide,index=2,media=cdrom,readonly=on"]
        if floppy:
            cmd += ["-drive", f"file={floppy},format=raw,if=floppy,index=0"]
        if usb_tablet:
            cmd += ["-usb", "-device", "usb-tablet"]

        # Audio
        if wav_out:
            cmd += ["-audiodev", f"wav,id=snd0,path={wav_out}"]
        else:
            cmd += ["-audiodev", "none,id=snd0"]
        if sound == "sb16":
            cmd += ["-device", "sb16,audiodev=snd0"]
        elif sound == "es1370":
            cmd += ["-device", "ES1370,audiodev=snd0"]

        # Network / Wi-Fi + optional SMB/WebHelper forwarding
        net_opts: list[str] = []
        if smb_port is not None:
            net_opts.append(f"guestfwd=tcp:10.0.2.4:445-tcp:127.0.0.1:{int(smb_port)}")
            net_opts.append(f"guestfwd=tcp:10.0.2.4:139-tcp:127.0.0.1:{int(smb_port)}")
        if guestfwd_http:
            gip, gp, hip, hp = guestfwd_http
            net_opts.append(f"guestfwd=tcp:{gip}:{gp}-tcp:{hip}:{hp}")
        net_extra = ("," + ",".join(net_opts)) if net_opts else ""

        if nic == "pcnet":
            cmd += ["-netdev", f"user,id=net0{net_extra}", "-device", "pcnet,netdev=net0"]
        elif nic == "orinoco":
            cmd += ["-netdev", f"user,id=wifi0{net_extra}"]
            if airport_sock:
                cmd += [
                    "-chardev", f"socket,id=airport0,path={airport_sock},reconnect-ms=1000",
                    "-device", "rb-wifi-pci,netdev=wifi0,chardev=airport0",
                ]
            else:
                cmd += ["-device", "rb-wifi-pci,netdev=wifi0"]
        elif nic == "none":
            cmd += ["-nic", "none"]

        # 3dfx Voodoo2
        if voodoo2:
            cmd += ["-device", f"voodoo2,gl={voodoo2_gl}"]

        # Battery (APM 1.2 + optional ACPI)
        if acpi and (share_dir / "acpi-rb-battery.aml").is_file():
            cmd += ["-acpitable", f"file={share_dir / 'acpi-rb-battery.aml'}"]
        if battery_sock:
            cmd += [
                "-chardev", f"socket,id=power0,path={battery_sock},reconnect-ms=1000",
                "-device", "rb-battery,chardev=power0",
            ]

        if serial_log:
            cmd += ["-serial", f"file:{serial_log}"]
        if extra_args:
            cmd += extra_args

        self.cmd = cmd
        self.env = env

    def __enter__(self) -> QemuSession:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def start(self) -> None:
        log_path = self.work_dir / "qemu.log"
        merged_env = os.environ.copy()
        if self.env:
            merged_env.update(self.env)
        with log_path.open("ab") as lf:
            self.proc = subprocess.Popen(self.cmd, stdout=lf, stderr=subprocess.STDOUT, env=merged_env)
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"QEMU exited early ({self.proc.returncode}); see {log_path}")
            if self.qmp_sock.exists():
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(10.0)
                    s.connect(str(self.qmp_sock))
                    self.sock = s
                    self._recv_line()
                    self.qmp("qmp_capabilities")
                    return
                except OSError:
                    time.sleep(0.1)
            else:
                time.sleep(0.1)
        raise TimeoutError(f"Timed out waiting for QMP socket {self.qmp_sock}")

    def _recv_line(self) -> dict[str, Any]:
        assert self.sock is not None
        while b"\n" not in self._buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("QMP socket closed")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return json.loads(line.decode("utf-8"))

    def qmp(self, execute: str, arguments: dict[str, Any] | None = None) -> Any:
        assert self.sock is not None
        payload: dict[str, Any] = {"execute": execute}
        if arguments is not None:
            payload["arguments"] = arguments
        self.sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        while True:
            msg = self._recv_line()
            if "return" in msg:
                return msg["return"]
            if "error" in msg:
                raise RuntimeError(f"QMP error on {execute}: {msg['error']}")

    def hmp(self, command: str) -> str:
        return str(self.qmp("human-monitor-command", {"command-line": command}))

    def screendump(self, png_path: str | Path | None = None, ppm_path: str | Path | None = None) -> Path:
        ppm = Path(ppm_path) if ppm_path else (self.work_dir / "screen.ppm")
        self.qmp("screendump", {"filename": str(ppm)})
        if png_path:
            ppm_to_png(ppm, png_path)
            return Path(png_path)
        return ppm

    def ocr(self, ppm_path: str | Path | None = None, psm: int = 6) -> str:
        ppm = self.screendump(ppm_path=ppm_path)
        pgm_bytes = ppm_to_ocr_pgm_bytes(ppm)
        pgm = Path(str(ppm) + ".pgm")
        pgm.write_bytes(pgm_bytes)
        cmd = ["tesseract", str(pgm), "stdout", "--psm", str(psm)]
        res = subprocess.run(cmd, capture_output=True, check=False)
        return res.stdout.decode("utf-8", errors="replace")

    def wait_text(
        self,
        pattern: str | re.Pattern[str],
        *,
        timeout: float = 180.0,
        interval: float = 2.0,
        psm: int = 6,
        debug_prefix: str = "wait",
    ) -> tuple[str, Path]:
        rx = re.compile(pattern, re.IGNORECASE | re.MULTILINE) if isinstance(pattern, str) else pattern
        deadline = time.monotonic() + timeout
        last_ocr = ""
        while time.monotonic() < deadline:
            ppm = self.work_dir / f"{debug_prefix}_poll.ppm"
            txt = self.ocr(ppm_path=ppm, psm=psm)
            last_ocr = txt
            if rx.search(txt):
                png = self.work_dir / f"{debug_prefix}_hit.png"
                ppm_to_png(ppm, png)
                return txt, png
            time.sleep(interval)
        fail_png = self.work_dir / f"{debug_prefix}_timeout.png"
        self.screendump(png_path=fail_png)
        raise TimeoutError(f"Timeout ({timeout}s) waiting for {pattern!r}. Last OCR:\n{last_ocr[:800]}")

    def wait_stable(self, *, settle_sec: float = 4.0, timeout: float = 60.0, poll_sec: float = 1.0) -> Path:
        deadline = time.monotonic() + timeout
        last_hash = None
        stable_since = None
        ppm = self.work_dir / "stable_poll.ppm"
        while time.monotonic() < deadline:
            self.screendump(ppm_path=ppm)
            h = ppm_pixel_hash(ppm)
            if h == last_hash:
                if stable_since is not None and (time.monotonic() - stable_since) >= settle_sec:
                    png = self.work_dir / "stable.png"
                    ppm_to_png(ppm, png)
                    return png
            else:
                last_hash = h
                stable_since = time.monotonic()
            time.sleep(poll_sec)
        png = self.work_dir / "stable_timeout.png"
        ppm_to_png(ppm, png)
        return png

    def send_key(self, keys: list[str], hold_ms: int = 120) -> None:
        self.qmp(
            "send-key",
            {
                "keys": [{"type": "qcode", "data": k} for k in keys],
                "hold-time": hold_ms,
            },
        )

    def send_chord(self, mod: str, key: str, hold_s: float = 0.08) -> None:
        """Send a modifier+key chord via sequential key events (reliable in Win95)."""
        self.qmp("input-send-event", {"events": [{"type": "key", "data": {"down": True, "key": {"type": "qcode", "data": mod}}}]})
        time.sleep(0.05)
        self.qmp("input-send-event", {"events": [{"type": "key", "data": {"down": True, "key": {"type": "qcode", "data": key}}}]})
        time.sleep(hold_s)
        self.qmp("input-send-event", {"events": [{"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": key}}}]})
        time.sleep(0.04)
        self.qmp("input-send-event", {"events": [{"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": mod}}}]})

    def send_text(self, text: str, delay_sec: float = 0.07) -> None:
        for ch in text:
            self.send_key(char_to_qkeys(ch), hold_ms=45)
            time.sleep(max(0.06, delay_sec))

    def send_cad(self) -> None:
        self.send_key(["ctrl", "alt", "delete"], hold_ms=100)

    def mouse_move_abs(self, x_norm: int, y_norm: int) -> None:
        x = max(0, min(32767, int(x_norm)))
        y = max(0, min(32767, int(y_norm)))
        self.qmp(
            "input-send-event",
            {
                "events": [
                    {"type": "abs", "data": {"axis": "x", "value": x}},
                    {"type": "abs", "data": {"axis": "y", "value": y}},
                ]
            },
        )

    def mouse_move_rel(self, dx: int, dy: int) -> None:
        self.qmp(
            "input-send-event",
            {
                "events": [
                    {"type": "rel", "data": {"axis": "x", "value": int(dx)}},
                    {"type": "rel", "data": {"axis": "y", "value": int(dy)}},
                ]
            },
        )

    def mouse_click(self, x_norm: int | None = None, y_norm: int | None = None, button: str = "left") -> None:
        if x_norm is not None and y_norm is not None:
            self.mouse_move_abs(x_norm, y_norm)
            time.sleep(0.1)
        self.qmp("input-send-event", {"events": [{"type": "btn", "data": {"down": True, "button": button}}]})
        time.sleep(0.06)
        self.qmp("input-send-event", {"events": [{"type": "btn", "data": {"down": False, "button": button}}]})

    def shutdown_win95(self, timeout: float = 45.0, *, allow_safe_screen: bool = False) -> int | None:
        """Clean Windows 95 Start-menu shutdown (matching hostd power_winpc.shutdown_win95)."""
        self.send_key(["ctrl", "esc"], hold_ms=120)
        time.sleep(0.7)
        self.send_key(["u"], hold_ms=120)
        time.sleep(0.7)
        self.send_key(["ret"], hold_ms=120)
        if not allow_safe_screen:
            return self.wait_exit(timeout=timeout)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc and self.proc.poll() is not None:
                return self.proc.returncode
            try:
                txt = self.ocr(ppm_path=self.work_dir / "shutdown_poll.ppm", psm=6)
                if re.search(r"safe to turn off", txt, re.I):
                    self.quit()
                    return self.wait_exit(timeout=10.0)
            except Exception:
                pass
            time.sleep(1.5)
        return self.wait_exit(timeout=5.0)

    def quit(self) -> None:
        if self.sock:
            try:
                self.qmp("quit")
            except Exception:
                pass

    def wait_exit(self, timeout: float = 60.0) -> int | None:
        if not self.proc:
            return None
        return self.proc.wait(timeout=timeout)

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.quit()
            try:
                self.proc.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5.0)
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
