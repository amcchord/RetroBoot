"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import http.server
import math
import socketserver
import struct
import threading
import wave
from pathlib import Path


class MockWebHelperHandler(http.server.BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        self.hits.append(f"GET {self.path}")
        body = (
            "<html><head><title>RetroBoot Web Helper OK</title></head>"
            "<body><h1>RETROBOOT WEB HELPER ONLINE</h1>"
            "<p>HTTP 1.0/1.1 translation proxy active at 10.0.2.2:8080.</p></body></html>"
        ).encode("ascii")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def start_mock_web_helper(host: str = "127.0.0.1", port: int = 0) -> tuple[socketserver.ThreadingTCPServer, int]:
    class _ReuseThreadingTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    srv = _ReuseThreadingTCPServer((host, port), MockWebHelperHandler)
    actual_port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, actual_port


def check_wav_nonsilent(wav_path: Path) -> dict[str, float | int | bool]:
    if not wav_path.exists():
        return {"exists": False, "bytes": 0, "rms": 0, "nonzero": False}
    sz = wav_path.stat().st_size
    if sz <= 44:
        return {"exists": True, "bytes": sz, "rms": 0, "nonzero": False}
    try:
        with wave.open(str(wav_path), "rb") as w:
            sw = w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except wave.Error:
        raw = wav_path.read_bytes()
        if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise
        data_idx = raw.find(b"data", 12, 128)
        frames = raw[(data_idx + 8) if data_idx >= 0 else 44 :]
        sw = 2
    if not frames:
        rms = 0.0
    elif sw == 2:
        samples = struct.unpack(f"<{len(frames) // 2}h", frames[: (len(frames) // 2) * 2])
        rms = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
    elif sw == 1:
        samples = [b - 128 for b in frames]
        rms = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
    else:
        rms = float(sum(abs(b) for b in frames)) / len(frames)
    return {"exists": True, "bytes": sz, "rms": round(rms, 2), "nonzero": rms > 0}
