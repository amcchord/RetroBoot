"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import time
import zlib
from pathlib import Path
from typing import Any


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


def ppm_to_png(ppm_path: str | Path, png_path: str | Path) -> tuple[int, int]:
    """Convert binary PPM (P6) or pass-through PNG screendumps to PNG without external dependencies."""
    raw = Path(ppm_path).read_bytes()
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        Path(png_path).write_bytes(raw)
        width, height = struct.unpack(">II", raw[16:24])
        return width, height
    idx = 0

    def next_token() -> bytes:
        nonlocal idx
        n = len(raw)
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
    idx += 1  # single whitespace byte after maxval
    pixels = raw[idx : idx + width * height * 3]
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


def ppm_to_ocr_pgm(ppm_path: str | Path, pgm_path: str | Path) -> Path:
    """Convert binary PPM (P6) to 2x-upscaled contrast-normalized grayscale PGM (P5) for crisp OCR."""
    raw = Path(ppm_path).read_bytes()
    idx = 0

    def next_token() -> bytes:
        nonlocal idx
        n = len(raw)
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
        return Path(ppm_path)
    w = int(next_token())
    h = int(next_token())
    _ = int(next_token())
    idx += 1
    pixels = raw[idx : idx + w * h * 3]
    # Luminance grayscale + 2x nearest-neighbor upscale for small VGA bitmap fonts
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
    Path(pgm_path).write_bytes(bytes(out))
    return Path(pgm_path)


def ppm_pixel_hash(ppm_path: str | Path) -> str:
    return hashlib.sha256(Path(ppm_path).read_bytes()).hexdigest()[:16]


class QemuSession:
    """Manage a single QEMU run via QMP with OCR, screenshots, and input helpers."""

    def __init__(
        self,
        disk_img: str | Path,
        work_dir: str | Path,
        *,
        qemu_bin: str = "/usr/bin/qemu-system-i386",
        accel: str = "kvm",
        cpu: str | None = None,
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
        no_acpi: bool = False,
        acpi_battery_aml: str | Path | None = None,
        battery_sock: str | Path | None = None,
        airport_sock: str | Path | None = None,
        bios_file: str | Path | None = None,
        rom_dir: str | Path | None = None,


        serial_log: str | Path | None = None,
        drive_cache: str = "writeback",
        pci_hostd_order: bool = False,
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

        cmd: list[str] = [qemu_bin]
        if accel == "kvm":
            cmd += ["-enable-kvm"]
        elif accel:
            cmd += ["-accel", accel]
        if cpu:
            cmd += ["-cpu", cpu]
        if bios_file:
            cmd += ["-bios", str(bios_file)]
        if rom_dir:
            cmd += ["-L", str(rom_dir)]
        if no_acpi:
            cmd += ["-M", "pc,acpi=off"]
        else:
            cmd += ["-M", "pc"]
        cmd += [
            "-m", str(ram_mb),
            "-rtc", "base=localtime",
            "-display", "none",
            "-vga", vga,
            "-boot", f"order={boot}",
            "-drive", f"file={disk_img},format=raw,if=ide,index=0,media=disk,cache={drive_cache}",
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
        if not vmmouse:
            cmd += ["-machine", "vmport=off"]

        # Audio / Network / 3dfx Voodoo2
        if wav_out:
            cmd += ["-audiodev", f"wav,id=snd0,path={wav_out}"]
        else:
            cmd += ["-audiodev", "none,id=snd0"]
        audio_args: list[str] = []
        if sound == "sb16":
            audio_args = ["-device", "sb16,audiodev=snd0"]
        elif sound == "es1370":
            audio_args = ["-device", "ES1370,audiodev=snd0"]

        net_extra = ""

        nic_args: list[str] = []
        if nic == "pcnet":
            nic_args = ["-netdev", f"user,id=net0{net_extra}", "-device", "pcnet,netdev=net0"]
        elif nic == "orinoco":
            nic_args = ["-netdev", f"user,id=wifi0{net_extra}"]
            if airport_sock:
                nic_args += [
                    "-chardev", f"socket,id=airport0,path={airport_sock}",
                    "-device", "rb-wifi-pci,id=wifi0,netdev=wifi0,chardev=airport0",
                ]
            else:
                nic_args += ["-device", "rb-wifi-pci,id=wifi0,netdev=wifi0"]
        elif nic == "none":
            nic_args = ["-nic", "none"]

        voodoo_args: list[str] = ["-device", f"voodoo2,id=voodoo2,gl={voodoo2_gl}"] if voodoo2 else []
        if pci_hostd_order:
            cmd += voodoo_args + audio_args + nic_args
        else:
            cmd += audio_args + nic_args + voodoo_args

        # Battery / ACPI
        if acpi_battery_aml:
            cmd += ["-acpitable", f"file={acpi_battery_aml}"]
        if battery_sock:
            cmd += [
                "-chardev", f"socket,id=power0,path={battery_sock}",
                "-device", "rb-battery,chardev=power0",
            ]
        elif battery_sock is False:
            pass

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
                    self._recv_line()  # greeting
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
        pgm = ppm_to_ocr_pgm(ppm, Path(str(ppm) + ".pgm"))
        img_str = str(pgm)
        cmd = ["tesseract", img_str, "stdout", "--psm", str(psm)]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return res.stdout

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
        step = 0
        while time.monotonic() < deadline:
            ppm = self.work_dir / f"{debug_prefix}_poll.ppm"
            txt = self.ocr(ppm_path=ppm, psm=psm)
            last_ocr = txt
            if rx.search(txt):
                png = self.work_dir / f"{debug_prefix}_hit.png"
                ppm_to_png(ppm, png)
                return txt, png
            step += 1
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

    def send_key(self, keys: list[str], hold_ms: int = 40) -> None:
        self.qmp(
            "send-key",
            {
                "keys": [{"type": "qcode", "data": k} for k in keys],
                "hold-time": hold_ms,
            },
        )

    def send_text(self, text: str, delay_sec: float = 0.04) -> None:
        for ch in text:
            self.send_key(char_to_qkeys(ch))
            time.sleep(delay_sec)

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

    def change_floppy(self, path: str | Path) -> None:
        self.hmp(f"change floppy0 {path}")

    def change_cdrom(self, path: str | Path) -> None:
        self.hmp(f"change ide1-cd0 {path}")

    def powerdown(self) -> None:
        self.qmp("system_powerdown")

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
