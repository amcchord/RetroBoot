#!/usr/bin/env python3
"""Stateful mock of the RetroBoot management API for web client development.

Serves the static client from web/ and fakes every endpoint in
docs/ARCHITECTURE.md section 7: pairing, sessions and CSRF, the settings
schema with revisions, 409/422 responses and timed confirmation, lifecycle
jobs that progress over time, generated PNG screenshots, logs, evidence
bundles, machines and checkpoints, and host networking with or without Wi-Fi.

Python 3 standard library only. Development use only: it listens on
loopback over plain HTTP and keeps everything in memory.

    python3 web/dev/mock_server.py            # http://127.0.0.1:8099/
    python3 web/dev/mock_server.py --help

Open /__mock/ for live controls (hang the guest, simulate another client's
edit, go offline, toggle capabilities).
"""

from __future__ import annotations

import argparse
import copy
import gzip
import http.server
import io
import json
import mimetypes
import os
import re
import secrets
import socket
import struct
import sys
import tarfile
import threading
import time
import urllib.parse
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path

DEV_DIR = Path(__file__).resolve().parent
WEB_ROOT = DEV_DIR.parent

COOKIE = "rb_session"
PAIR_CODE_TTL = 300
MOCK_STARTUP_MACHINE = "os921"
ACCEPTED_BOOT_EVENTS = [
    ("host", "RetroBoot started", 0),
    ("display", "Display ready", 1850),
    ("guest-launch", "Mac OS emulator launched", 2400),
    ("guest-content", "First Mac OS video detected", 4300),
    ("finder-detected", "Finder detected", 17600),
]

WIN_BOOT_EVENTS = [
    ("host", "RetroBoot started", 0),
    ("display", "Display ready", 1850),
    ("guest-launch", "Windows 98 SE emulator launched", 2400),
    ("guest-content", "First Windows 98 SE video detected", 4300),
    ("guest-idle", "Idle detected", 17600),
]


def load_hostd_schema():
    """hostd/retroboot/schema.py, the one description of the settings: the mock's
    settings, defaults, choices, labels, help, notes and validation are hostd's own,
    so they cannot drift from it (hostd/tests/test_web_mock.py checks).  Standard
    library only, like the mock."""
    hostd = WEB_ROOT.parent / "hostd"
    sys.path.insert(0, str(hostd))
    try:
        from retroboot import schema
    except ImportError as exc:
        raise SystemExit(f"mock_server: hostd's settings schema ({hostd}/retroboot/schema.py) "
                         f"must be beside the web client: {exc}")
    finally:
        sys.path.remove(str(hostd))
    return schema


hschema = load_hostd_schema()


def now() -> float:
    return time.time()


def iso(t: float | None) -> str | None:
    if t is None:
        return None
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: dict | None = None, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.extra = extra

    def body(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.fields:
            err["fields"] = self.fields
        err.update(self.extra)
        return {"error": err}


# ---------------------------------------------------------------------------
# Tiny raster + PNG encoder (no Pillow)
# ---------------------------------------------------------------------------

DIGITS = {
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"],
    "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"],
    "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "111"],
    ":": ["0", "1", "0", "1", "0"],
}

ARROW = [
    "X...........",
    "XX..........",
    "XOX.........",
    "XOOX........",
    "XOOOX.......",
    "XOOOOX......",
    "XOOOOOX.....",
    "XOOOOOOX....",
    "XOOOOOOOX...",
    "XOOOOOOOOX..",
    "XOOOOOXXXXX.",
    "XOOXOOX.....",
    "XOX.XOOX....",
    "XX..XOOX....",
    "X....XOOX...",
    ".....XOOX...",
    "......XX....",
]


class Canvas:
    def __init__(self, w: int, h: int, color=(0, 0, 0)):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(color) * (w * h))

    def rect(self, x, y, w, h, color):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            off = (yy * self.w + x0) * 3
            self.buf[off:off + len(row)] = row

    def frame(self, x, y, w, h, color):
        self.rect(x, y, w, 1, color)
        self.rect(x, y + h - 1, w, 1, color)
        self.rect(x, y, 1, h, color)
        self.rect(x + w - 1, y, 1, h, color)

    def dither(self, x, y, w, h, a, b):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        n = x1 - x0
        ab = (bytes(a) + bytes(b)) * (n // 2 + 2)
        ba = (bytes(b) + bytes(a)) * (n // 2 + 2)
        for yy in range(y0, y1):
            src = ab if (yy + x0) % 2 == 0 else ba
            off = (yy * self.w + x0) * 3
            self.buf[off:off + n * 3] = src[: n * 3]

    def bitmap(self, x, y, rows, palette, scale=1):
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                c = palette.get(ch)
                if c is not None:
                    self.rect(x + i * scale, y + j * scale, scale, scale, c)

    def text_digits(self, x, y, text, color, scale=2):
        for ch in text:
            g = DIGITS.get(ch)
            if g is None:
                x += 4 * scale
                continue
            self.bitmap(x, y, [r.replace("0", ".").replace("1", "#") for r in g], {"#": color}, scale)
            x += (len(g[0]) + 1) * scale

    def blit_scaled(self, src: "Canvas", dx, dy, dw, dh):
        if dw <= 0 or dh <= 0:
            return
        cols = [min(src.w - 1, (i * src.w) // dw) for i in range(dw)]
        for j in range(dh):
            yy = dy + j
            if yy < 0 or yy >= self.h:
                continue
            sy = min(src.h - 1, (j * src.h) // dh)
            srow = memoryview(src.buf)[sy * src.w * 3:(sy + 1) * src.w * 3]
            out = bytearray(dw * 3)
            for i, c in enumerate(cols):
                out[i * 3:i * 3 + 3] = srow[c * 3:c * 3 + 3]
            x0 = max(0, dx)
            x1 = min(self.w, dx + dw)
            if x1 <= x0:
                continue
            off = (yy * self.w + x0) * 3
            self.buf[off:off + (x1 - x0) * 3] = out[(x0 - dx) * 3:(x1 - dx) * 3]

    def png(self) -> bytes:
        stride = self.w * 3
        raw = bytearray()
        for y in range(self.h):
            raw.append(0)
            raw += self.buf[y * stride:(y + 1) * stride]

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")


BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
GRAY = (204, 204, 204)
MID = (153, 153, 153)
DARK = (102, 102, 102)


def draw_finder(w: int, h: int, clock: float, cursor_t: float, frozen: bool) -> Canvas:
    c = Canvas(w, h)
    c.dither(0, 0, w, h, (92, 100, 168), (104, 112, 180))
    # Menu bar
    c.rect(0, 0, w, 20, WHITE)
    c.rect(0, 20, w, 1, BLACK)
    c.rect(12, 5, 11, 11, (60, 60, 60))
    for x, wd in ((34, 22), (66, 22), (98, 26), (134, 40)):
        c.rect(x, 8, wd, 5, DARK)
    stamp = time.strftime("%H:%M:%S", time.localtime(clock))
    c.text_digits(w - 92, 5, stamp, BLACK, 2)
    # Disk and trash icons
    ix = w - 76
    c.rect(ix, 40, 40, 26, GRAY)
    c.frame(ix, 40, 40, 26, BLACK)
    c.rect(ix + 3, 43, 34, 2, WHITE)
    c.rect(ix + 30, 58, 4, 3, (40, 160, 70))
    c.rect(ix - 8, 72, 56, 11, WHITE)
    c.rect(ix - 4, 75, 48, 5, BLACK)
    c.rect(ix + 6, h - 70, 28, 34, GRAY)
    c.frame(ix + 6, h - 70, 28, 34, BLACK)
    c.rect(ix + 2, h - 74, 36, 5, MID)
    c.frame(ix + 2, h - 74, 36, 5, BLACK)
    for k in range(4):
        c.rect(ix + 11 + k * 6, h - 64, 1, 24, DARK)
    c.rect(ix + 4, h - 30, 32, 11, WHITE)
    c.rect(ix + 8, h - 27, 24, 5, BLACK)
    # A Finder-like window
    wx, wy = max(24, w // 16), 48
    ww, wh = min(w - 150, max(300, w // 2 + 60)), min(h - 120, max(220, h // 2 + 40))
    c.rect(wx + 2, wy + 2, ww, wh, (40, 40, 60))
    c.rect(wx, wy, ww, wh, (221, 221, 221))
    c.frame(wx, wy, ww, wh, BLACK)
    for k in range(5):
        c.rect(wx + 4, wy + 5 + k * 2, ww - 8, 1, (150, 150, 150))
    c.rect(wx + ww // 2 - 60, wy + 3, 120, 13, (221, 221, 221))
    c.rect(wx + ww // 2 - 42, wy + 7, 84, 5, BLACK)
    c.rect(wx, wy + 19, ww, 1, BLACK)
    c.rect(wx + 1, wy + 20, ww - 2, 16, (238, 238, 238))
    c.rect(wx + 8, wy + 25, 70, 5, DARK)
    c.rect(wx + ww - 120, wy + 25, 100, 5, DARK)
    c.rect(wx, wy + 36, ww, 1, MID)
    body_y = wy + 37
    c.rect(wx + 1, body_y, ww - 17, wh - 54, WHITE)
    c.rect(wx + ww - 16, body_y, 15, wh - 38, (238, 238, 238))
    c.rect(wx + ww - 16, body_y, 1, wh - 38, MID)
    c.rect(wx + 1, wy + wh - 17, ww - 17, 16, (238, 238, 238))
    c.rect(wx + 1, wy + wh - 17, ww - 17, 1, MID)
    cols = max(3, (ww - 40) // 84)
    for i in range(6):
        fx = wx + 22 + (i % cols) * 84
        fy = body_y + 16 + (i // cols) * 70
        if fy + 50 > wy + wh - 20:
            break
        c.rect(fx + 8, fy + 2, 16, 6, (140, 140, 220))
        c.rect(fx, fy + 6, 44, 28, (160, 160, 235))
        c.frame(fx, fy + 6, 44, 28, BLACK)
        c.rect(fx + 1, fy + 7, 42, 2, (210, 210, 255))
        c.rect(fx - 6, fy + 40, 56, 5, DARK)
    # Pointer (moves while the guest is responsive)
    if not frozen:
        import math
        px = int(w * 0.55 + math.cos(cursor_t / 3.0) * w * 0.18)
        py = int(h * 0.55 + math.sin(cursor_t / 2.0) * h * 0.18)
    else:
        px, py = int(w * 0.62), int(h * 0.48)
    c.bitmap(px, py, ARROW, {"X": BLACK, "O": WHITE})
    return c


def draw_win98_desktop(w: int, h: int, clock: float, cursor_t: float, frozen: bool) -> Canvas:
    TEAL = (0, 128, 128)
    FACE = (192, 192, 192)
    DARK_SHADOW = (128, 128, 128)
    NAVY = (0, 0, 128)
    BLUE_HI = (16, 132, 208)
    c = Canvas(w, h, TEAL)

    # Classic Windows 98 desktop icons (left column: My Computer, Network Neighborhood, Recycle Bin, RetroBoot Share)
    icons = [
        ((210, 218, 224), (0, 112, 192)),
        ((184, 210, 232), (0, 128, 64)),
        ((200, 208, 216), (96, 128, 160)),
        ((240, 208, 112), (176, 136, 40)),
    ]
    for idx, (body_col, accent_col) in enumerate(icons):
        ix, iy = 20, 20 + idx * 68
        if iy + 52 >= h - 32:
            break
        c.rect(ix, iy, 30, 28, body_col)
        c.frame(ix, iy, 30, 28, BLACK)
        c.rect(ix + 4, iy + 4, 22, 12, accent_col)
        c.rect(ix - 6, iy + 33, 42, 7, TEAL)
        c.rect(ix - 4, iy + 35, 38, 3, WHITE)

    # Classic Explorer / My Computer window
    wx, wy = max(84, w // 7), 44
    ww, wh = min(w - wx - 36, max(300, w // 2 + 80)), min(h - 108, max(220, h // 2 + 40))
    c.rect(wx, wy, ww, wh, FACE)
    c.frame(wx, wy, ww, wh, BLACK)
    c.rect(wx + 1, wy + 1, ww - 2, 1, WHITE)
    c.rect(wx + 1, wy + 1, 1, wh - 2, WHITE)
    c.rect(wx + 2, wy + wh - 2, ww - 3, 1, DARK_SHADOW)
    c.rect(wx + ww - 2, wy + 2, 1, wh - 3, DARK_SHADOW)

    # Horizontal gradient titlebar (#000080 -> #1084d0)
    tbx, tby, tbw, tbh = wx + 3, wy + 3, ww - 6, 18
    steps = 16
    for s in range(steps):
        sx0 = tbx + (tbw * s) // steps
        sx1 = tbx + (tbw * (s + 1)) // steps
        col = (
            (NAVY[0] * (steps - s) + BLUE_HI[0] * s) // steps,
            (NAVY[1] * (steps - s) + BLUE_HI[1] * s) // steps,
            (NAVY[2] * (steps - s) + BLUE_HI[2] * s) // steps,
        )
        c.rect(sx0, tby, max(1, sx1 - sx0), tbh, col)
    c.rect(tbx + 4, tby + 3, 12, 12, (208, 224, 240))
    c.rect(tbx + 22, tby + 7, 74, 4, WHITE)
    # [_][□][×] buttons
    for bi in range(3):
        bx = tbx + tbw - 50 + bi * 16
        c.rect(bx, tby + 2, 14, 14, FACE)
        c.frame(bx, tby + 2, 14, 14, BLACK)
        c.rect(bx + 1, tby + 3, 12, 1, WHITE)
        c.rect(bx + 1, tby + 3, 1, 12, WHITE)
        if bi == 0:
            c.rect(bx + 4, tby + 11, 6, 2, BLACK)
        elif bi == 1:
            c.frame(bx + 4, tby + 5, 7, 7, BLACK)
        else:
            c.rect(bx + 5, tby + 7, 5, 4, BLACK)

    # Menu & address strip + sunken white client area
    c.rect(wx + 4, wy + 23, ww - 8, 16, FACE)
    for mx, mw in ((wx + 10, 24), (wx + 40, 26), (wx + 72, 26), (wx + 104, 28)):
        c.rect(mx, wy + 29, mw, 4, BLACK)
    body_x, body_y, body_w, body_h = wx + 5, wy + 42, ww - 10, wh - 62
    c.rect(body_x, body_y, body_w, body_h, WHITE)
    c.frame(body_x, body_y, body_w, body_h, DARK_SHADOW)
    cols = max(3, (body_w - 32) // 84)
    for i in range(6):
        fx = body_x + 20 + (i % cols) * 84
        fy = body_y + 18 + (i // cols) * 70
        if fy + 48 > body_y + body_h - 10:
            break
        col = (240, 200, 96) if i >= 3 else (196, 204, 214)
        c.rect(fx, fy + 4, 38, 26, col)
        c.frame(fx, fy + 4, 38, 26, BLACK)
        c.rect(fx - 4, fy + 35, 46, 4, DARK)

    # Sunken statusbar
    c.rect(wx + 4, wy + wh - 17, ww - 8, 13, FACE)
    c.frame(wx + 4, wy + wh - 17, ww - 8, 13, DARK_SHADOW)
    c.rect(wx + 10, wy + wh - 12, 68, 3, DARK)

    # Win98 Taskbar at bottom
    ty = h - 28
    c.rect(0, ty, w, 28, FACE)
    c.rect(0, ty, w, 1, (223, 223, 223))
    c.rect(0, ty + 1, w, 1, WHITE)
    # Raised Start button + 4-color flag
    c.rect(3, ty + 3, 56, 22, FACE)
    c.frame(3, ty + 3, 56, 22, BLACK)
    c.rect(4, ty + 4, 54, 1, WHITE)
    c.rect(4, ty + 4, 1, 20, WHITE)
    c.rect(8, ty + 9, 4, 4, (220, 40, 40))
    c.rect(13, ty + 9, 4, 4, (40, 170, 60))
    c.rect(8, ty + 14, 4, 4, (40, 110, 220))
    c.rect(13, ty + 14, 4, 4, (235, 190, 30))
    c.rect(21, ty + 12, 30, 5, BLACK)
    # Active taskbar button
    c.rect(65, ty + 3, 128, 22, (220, 220, 220))
    c.frame(65, ty + 3, 128, 22, BLACK)
    c.rect(66, ty + 4, 126, 1, DARK_SHADOW)
    c.rect(72, ty + 12, 84, 4, BLACK)
    # Sunken System Tray + green LED + live clock
    tr_w = 114
    tr_x = w - tr_w - 3
    c.rect(tr_x, ty + 3, tr_w, 22, FACE)
    c.rect(tr_x, ty + 3, tr_w, 1, DARK_SHADOW)
    c.rect(tr_x, ty + 3, 1, 22, DARK_SHADOW)
    c.rect(tr_x, ty + 24, tr_w, 1, WHITE)
    c.rect(tr_x + tr_w - 1, ty + 3, 1, 22, WHITE)
    c.rect(tr_x + 7, ty + 10, 8, 8, (40, 180, 70))
    c.frame(tr_x + 7, ty + 10, 8, 8, BLACK)
    stamp = time.strftime("%H:%M:%S", time.localtime(clock))
    c.text_digits(w - 92, ty + 8, stamp, BLACK, 2)

    if not frozen:
        import math
        px = int(w * 0.55 + math.cos(cursor_t / 3.0) * w * 0.18)
        py = int(h * 0.50 + math.sin(cursor_t / 2.0) * h * 0.16)
    else:
        px, py = int(w * 0.62), int(h * 0.48)
    c.bitmap(px, py, ARROW, {"X": BLACK, "O": WHITE})
    return c


def draw_startup(w: int, h: int, progress: float) -> Canvas:
    c = Canvas(w, h, (153, 153, 153))
    bw, bh = min(320, w - 40), 120
    bx, by = (w - bw) // 2, (h - bh) // 2
    c.rect(bx + 3, by + 3, bw, bh, (90, 90, 90))
    c.rect(bx, by, bw, bh, (238, 238, 238))
    c.frame(bx, by, bw, bh, BLACK)
    c.rect(bx + bw // 2 - 50, by + 30, 100, 10, (60, 60, 60))
    c.rect(bx + 30, by + 80, bw - 60, 12, WHITE)
    c.frame(bx + 30, by + 80, bw - 60, 12, BLACK)
    c.rect(bx + 31, by + 81, int((bw - 62) * max(0.0, min(1.0, progress))), 10, (90, 90, 200))
    return c


def draw_checkerboard(w: int, h: int) -> Canvas:
    c = Canvas(w, h)
    c.dither(0, 0, w, h, WHITE, BLACK)
    return c


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


class Job:
    """A job advances through timed steps; each step may run a side effect when entered."""

    def __init__(self, kind: str, steps: list, finish=None, determinate: bool = True, owner: str | None = None):
        self.id = "job-" + secrets.token_hex(4)
        self.kind = kind
        self.steps = steps  # [(seconds, message, enter_callable_or_None)]
        self.finish = finish
        self.determinate = determinate
        self.owner = owner
        self.created = now()
        self.updated = self.created
        self.state = "running"
        self.progress = 0.0 if determinate else None
        self.message = steps[0][1] if steps else ""
        self.result = None
        self.error = None
        self.entered = -1
        self.ended = None

    def fail(self, code: str, message: str, result=None):
        self.state = "failed"
        self.error = {"code": code, "message": message}
        self.message = message
        self.result = result
        self.ended = now()
        self.updated = self.ended

    def succeed(self, message: str, result=None):
        self.state = "succeeded"
        self.message = message
        self.result = result
        self.progress = 1.0 if self.determinate else None
        self.ended = now()
        self.updated = self.ended

    def tick(self, t: float):
        if self.state not in ("queued", "running"):
            return
        elapsed = t - self.created
        start = 0.0
        total = sum(s[0] for s in self.steps) or 0.001
        for i, (dur, msg, enter) in enumerate(self.steps):
            if elapsed < start:
                break
            if i > self.entered:
                self.entered = i
                self.message = msg
                self.updated = t
                if enter is not None:
                    outcome = enter(self)
                    if self.state != "running":
                        return
                    if outcome == "stop":
                        return
            start += dur
        if self.determinate:
            self.progress = round(min(0.99, elapsed / total), 3)
        if elapsed >= total:
            if self.finish:
                self.finish(self)
            if self.state == "running":
                self.succeed(self.message)

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "progress": self.progress,
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "created_at": iso(self.created),
            "updated_at": iso(self.updated),
        }


# ---------------------------------------------------------------------------
# Mock appliance state
# ---------------------------------------------------------------------------


_EXTRA_31_DEFS = [
    {
        "key": "audio.startup_chime",
        "label": "Startup chime",
        "group": "audio",
        "type": "enum",
        "choices": [
            {"value": "auto", "label": "Automatic (by Mac model)"},
            {"value": "os9", "label": "Mac OS 9"},
            {"value": "quadra", "label": "Quadra"},
            {"value": "powermac", "label": "Power Mac"},
            {"value": "macii", "label": "Mac II"},
            {"value": "se", "label": "Macintosh SE"},
            {"value": "off", "label": "Off"},
        ],
        "default": "auto",
        "apply": "live",
        "help": "Chime played when RetroBoot finishes starting.",
    },
    {
        "key": "audio.output",
        "label": "Sound output",
        "group": "audio",
        "type": "enum",
        "choices": [
            {"value": "auto", "label": "Automatic"},
            {"value": "analog", "label": "Built-in Speakers / Headphone Jack"},
            {"value": "hdmi", "label": "HDMI Audio"},
        ],
        "default": "auto",
        "apply": "guest_restart",
        "help": "Audio device RetroBoot sends Mac OS sound and chimes to.",
    },
    {
        "key": "input.gamepad_mode",
        "label": "Game controller",
        "group": "input",
        "type": "enum",
        "choices": [
            {"value": "arrows", "label": "Arrow keys"},
            {"value": "wasd", "label": "WASD"},
            {"value": "pippin", "label": "Apple Pippin (AppleJack)"},
            {"value": "off", "label": "Off"},
        ],
        "default": "arrows",
        "apply": "live",
        "help": "Map a connected USB/Bluetooth game controller's D-pad and buttons into Mac OS keys or Pippin AppleJack.",
    },
    {
        "key": "input.natural_scroll",
        "label": "Natural scrolling",
        "group": "input",
        "type": "bool",
        "default": False,
        "apply": "live",
        "help": "Reverse trackpad and scroll-wheel direction inside Mac OS.",
    },
    {
        "key": "printer.enabled",
        "label": "Enable printing",
        "group": "printer",
        "type": "bool",
        "default": True,
        "apply": "live",
        "help": "Listen for guest PostScript print jobs and save PDFs into RetroBoot Share/Printed PDFs or forward to a configured printer.",
    },
    {
        "key": "printer.target",
        "label": "Mac OS printer output",
        "group": "printer",
        "type": "string",
        "default": "pdf",
        "apply": "live",
        "help": "Where Mac OS print jobs go: Save as PDF or a configured Linux CUPS printer.",
    },
    {
        "key": "printer.keep_pdf",
        "label": "Also save a PDF copy in RetroBoot Share",
        "group": "printer",
        "type": "bool",
        "default": False,
        "apply": "live",
        "help": "When printing to a physical printer, also keep a PDF copy in RetroBoot Share/Printed PDFs.",
    },
    {
        "key": "printer.mac_auto_setup",
        "label": "Automatically set up Mac OS 9 Desktop Printer",
        "group": "printer",
        "type": "bool",
        "default": True,
        "apply": "guest_restart",
        "help": "Automatically configure RetroBoot Printer (Color LaserWriter 12/600 PS over TCP/IP LPR, AppleTalk off) on Mac OS 9 startup.",
    },
    {
        "key": "usb_share.enabled",
        "label": "USB flash drive sharing",
        "group": "storage",
        "type": "bool",
        "default": True,
        "apply": "live",
        "help": "Expose connected USB flash drives inside RetroBoot Share.",
    },
    # RetroBoot 4.0 G5 + Pippin schema definitions for standalone dev / responsive checks
    {
        "key": "machine.g5_cpus",
        "label": "Power Mac G5 CPUs",
        "group": "machine",
        "type": "int",
        "min": 1,
        "max": 2,
        "default": 2,
        "apply": "guest_restart",
        "help": "Number of virtual PowerPC 970FX cores allocated for Power Mac G5.",
    },
    {
        "key": "machine.g5_ram_mb",
        "label": "Power Mac G5 memory",
        "group": "machine",
        "type": "enum",
        "choices": [
            {"value": 512, "label": "512 MB"},
            {"value": 1024, "label": "1024 MB"},
            {"value": 2048, "label": "2048 MB (Recommended)"},
            {"value": 4096, "label": "4096 MB"},
        ],
        "default": 2048,
        "apply": "guest_restart",
        "help": "RAM allocated for Power Mac G5 OS X machines.",
    },
    {
        "key": "display.g5_graphics",
        "label": "Power Mac G5 graphics card",
        "group": "display",
        "type": "enum",
        "choices": [
            {"value": "ati-radeon9800", "label": "ATI Radeon 9800 (3D Acceleration)"},
            {"value": "ati-radeon7000", "label": "ATI Radeon 7000"},
            {"value": "standard", "label": "Standard VGA"},
        ],
        "default": "ati-radeon9800",
        "apply": "guest_restart",
        "help": "Graphics adapter emulated for Power Mac G5 OS X Tiger/Panther.",
    },
    {
        "key": "display.g5_gl_mode",
        "label": "Power Mac G5 OpenGL mode",
        "group": "display",
        "type": "enum",
        "choices": [
            {"value": "on", "label": "Full GL (recommended)"},
            {"value": "fast", "label": "Fast"},
            {"value": "off", "label": "Software (off)"},
        ],
        "default": "on",
        "apply": "guest_restart",
        "help": "Select hardware-accelerated OpenGL or CPU fallback for Power Mac G5.",
    },
    {
        "key": "pippin.ram_mb",
        "label": "Pippin memory",
        "group": "pippin",
        "type": "enum",
        "choices": [
            {"value": 5, "label": "5 MB (Stock)"},
            {"value": 6, "label": "6 MB"},
            {"value": 8, "label": "8 MB"},
            {"value": 13, "label": "13 MB (Expanded — Recommended)"},
            {"value": 16, "label": "16 MB"},
        ],
        "default": 13,
        "apply": "guest_restart",
        "help": "RAM installed in the emulated Apple / Bandai Pippin console.",
    },
    {
        "key": "pippin.video_out",
        "label": "Pippin video output",
        "group": "pippin",
        "type": "enum",
        "choices": [
            {"value": "ntsc", "label": "NTSC (640x480)"},
            {"value": "pal", "label": "PAL (768x576)"},
            {"value": "vga", "label": "VGA (640x480)"},
        ],
        "default": "ntsc",
        "apply": "guest_restart",
        "help": "Composite / S-Video / VGA display standard for Pippin.",
    },
    {
        "key": "pippin.boot_mode",
        "label": "Pippin startup mode",
        "group": "pippin",
        "type": "enum",
        "choices": [
            {"value": "chooser", "label": "Show Pippin Game Chooser at startup"},
            {"value": "direct", "label": "Boot straight into selected game"},
        ],
        "default": "chooser",
        "apply": "live",
        "help": "Start into the controller-navigable Pippin Game Chooser or launch a game directly.",
    },
    {
        "key": "pippin.active_disc",
        "label": "Pippin active game disc",
        "group": "pippin",
        "type": "string",
        "default": "racing-days",
        "apply": "guest_restart",
        "help": "Installed Pippin disc image mounted when booting straight into a game.",
    },
    {
        "key": "input.pippin_stick_mode",
        "label": "AppleJack thumbstick mode",
        "group": "input",
        "type": "enum",
        "choices": [
            {"value": "bothTrackball", "label": "Both sticks -> Trackball (Recommended)"},
            {"value": "leftTrackball", "label": "Left stick -> Trackball"},
            {"value": "rightTrackball", "label": "Right stick -> Trackball"},
            {"value": "dpad", "label": "Analog sticks -> D-Pad"},
        ],
        "default": "bothTrackball",
        "apply": "live",
        "help": "How analog sticks map to the Pippin AppleJack trackball.",
    },
    {
        "key": "input.pippin_keyboard_mode",
        "label": "Pippin keyboard emulation",
        "group": "input",
        "type": "bool",
        "default": True,
        "apply": "live",
        "help": "Allow keyboard keys to drive the AppleJack controller.",
    },
    {
        "key": "input.pippin_gamepad_map",
        "label": "Custom AppleJack button map",
        "group": "input",
        "type": "string",
        "default": "{}",
        "apply": "live",
        "help": "JSON button mapping override for AppleJack.",
    },
    {
        "key": "machine.winpc_ram_mb",
        "label": "Windows PC memory",
        "group": "machine",
        "families": ["winpc"],
        "type": "enum",
        "choices": [
            {"value": "auto", "label": "Automatic"},
            {"value": 16, "label": "16 MB"},
            {"value": 32, "label": "32 MB"},
            {"value": 64, "label": "64 MB"},
            {"value": 128, "label": "128 MB"},
            {"value": 256, "label": "256 MB"},
            {"value": 512, "label": "512 MB"},
        ],
        "default": "auto",
        "apply": "guest_restart",
        "help": "RAM allocated for Windows PC machines (or Automatic).",
    },
    {
        "key": "display.winpc_3d",
        "label": "Graphics card",
        "group": "display",
        "families": ["winpc"],
        "type": "enum",
        "choices": [
            {"value": "auto", "label": "Automatic"},
            {"value": "ati", "label": "ATI Radeon 7000"},
            {"value": "voodoo", "label": "3dfx Voodoo2"},
            {"value": "none", "label": "None (2D only)"},
            {"value": "on", "label": "Voodoo2 on (legacy)"},
            {"value": "off", "label": "Voodoo2 off (legacy)"},
        ],
        "default": "auto",
        "apply": "guest_restart",
        "help": "Choose the graphics card for this Windows PC in Storage & Media.",
    },
    {
        "key": "network.port_forwards",
        "label": "Port forwarding",
        "group": "network",
        "type": "list",
        "kind": "port_forwards",
        "default": [],
        "apply": "guest_restart",
        "max_items": 16,
        "reserved_ports": [631, 5353, 8443],
        "host_port_range": [1024, 65535],
        "guest_port_range": [1, 65535],
        "protos": ["tcp", "udp"],
        "help": "Forward TCP or UDP ports from the host to the emulated machine (SLIRP NAT).",
    },
]


class Mock:
    def __init__(self, args):
        self.args = args
        self.lock = threading.RLock()
        self.started = now() - 3 * 3600 - 17 * 60
        self.schema_version = hschema.SCHEMA_VERSION
        self.defs = {d["key"]: d for d in hschema.describe(None)}
        self.desired = copy.deepcopy(hschema.defaults())
        if self.defs.get("printer.enabled", {}).get("default") is False:
            self.desired["printer.enabled"] = True
        self.desired["machine.active"] = "win98se" if getattr(args, "theme", "platinum") == "win98" else MOCK_STARTUP_MACHINE
        self._extra_defs = []
        for d in _EXTRA_31_DEFS:
            if d["key"] not in self.defs:
                self._extra_defs.append(d)
                self.defs[d["key"]] = d
                self.desired.setdefault(d["key"], d["default"])
        self.applied = copy.deepcopy(self.desired)
        self.revision = 12
        self.applied_revision = 12
        self.known_good = {"revision": 12, "values": dict(self.applied), "at": iso(self.started + 40)}
        self.pending_confirm = None
        self.last_confirm = None
        self.gfx = {"software": not getattr(args, "no_ati_software", False)}
        # hostd host.form_factor: "portable" (battery or portable chassis) or "desktop".
        self.form_factor = args.form_factor or ("portable" if args.profile == "laptop" else "desktop")
        # hostd's capabilities (Hostd.capabilities) for this profile; "screenshots" is the mock's own.
        laptop = args.profile == "laptop"
        self.backlight_percent = 65 if laptop else None
        self.caps = {
            "display_modes": True, "second_display": False, "presenter": True,
            "audio": not args.no_audio, "audio_output": not args.no_audio,
            "share": True, "wifi": laptop, "guest_prep": True, "emulator": True, "web": True,
            "checkpoints": True, "airport": True, "ati_radeon": True,
            "host_battery": laptop, "lid_suspend": laptop, "lid_mac_sleep": False, "battery": laptop, "bluetooth": False, "mac_os_keys": laptop,
            "pippin": True, "powermac_g5": True, "winpc": True,
            "web_proxy": True, "media_install": True, "remote_screen": True,
            "internal_display": laptop, "touch": False, "accelerometer": False,
            "cpu_limit": True,
            "screenshots": True,
        }
        self.host_modes = [[1366, 768, 60], [1280, 720, 60], [1024, 768, 60], [1920, 1080, 60]]
        self.guest = {
            "state": "running",
            "since": self.started + 2.4,
            "content": True,
            "hung": args.hung,
            "hung_since": now() - 95 if args.hung else None,
            "session": str(uuid.uuid4()),
            "detail": None,
            "evidence_id": None,
            "last_exit": {"reason": "guest-reset", "at": iso(self.started - 600)},
        }
        self.boot_started = self.started
        ev_src = WIN_BOOT_EVENTS if self.ui_theme() == "win98" else ACCEPTED_BOOT_EVENTS
        self.boot_events = [{"id": i, "label": l, "t_ms": t} for i, l, t in ev_src]
        self.boot_id = str(uuid.uuid4())
        self.powered_off = False
        self.jobs: dict[str, Job] = {}
        self.lifecycle_job: Job | None = None
        self.sessions: dict[str, dict] = {}
        self.devices: dict[str, dict] = {
            "dev-air": {"id": "dev-air", "name": "Studio MacBook Air", "paired_at": iso(now() - 86400 * 9), "last_seen": iso(now() - 3600 * 5), "user_agent": "Safari on macOS"},
            "dev-ipad": {"id": "dev-ipad", "name": "Kitchen iPad", "paired_at": iso(now() - 86400 * 30), "last_seen": iso(now() - 86400 * 12), "user_agent": "Safari on iPadOS"},
        }
        self.code = args.code or self._new_code()
        self.code_expires = now() + PAIR_CODE_TTL
        self.failed_attempts = 0
        self.offline_until = 0.0
        self.notices = []
        if args.notice:
            self.notices.append({"id": "settings-recovered", "level": "warning", "message": "Settings could not be read at startup and were restored from the last working configuration (revision 11)."})
        self.roms: list = []        # the ROM store (hostd quadra.RomStore + g5/pippin): hashes only
        self.cd_drives = [
            {
                "id": "sr0",
                "kind": "USB CD-ROM drive",
                "usb": True,
                "product": "MOCK DVD-RW",
                "status": "disc",
                "disc": "Mac OS 9.2.1",
                "volume_name": "Mac OS 9.2.1",
                "label": "Mac OS 9.2.1 (USB CD-ROM drive)",
            },
        ]
        self.tray_open = False
        self.tray_locked = False
        self.extra_disks: dict[str, list[dict]] = {
            "os921": [],
            "os904": [],
            "os81": [],
            "osx104": [],
            "win98se": [],
        }
        self.pippin_installed = [
            {"id": "racing-days", "title": "Racing Days", "file_name": "Racing_Days.iso", "size_bytes": 412 * 1024 * 1024, "active": True},
        ]
        self.pippin_catalog = [
            {"id": "racing-days", "title": "Racing Days", "display_name": "Racing Days (USA)", "region": "usa", "region_label": "USA", "source_label": "Archive.org Pippin Set", "collection": "bandai-pippin", "file_name": "Racing_Days.iso", "archive_bytes": 412 * 1024 * 1024, "sha1": "a" * 40, "suggested_video_out": "ntsc", "featured": True, "featured_rank": 1, "installed": True, "iso_path": "/data/pippin/games/Racing_Days.iso"},
            {"id": "marathon", "title": "Super Marathon", "display_name": "Super Marathon (USA)", "region": "usa", "region_label": "USA", "source_label": "Archive.org Pippin Set", "collection": "bandai-pippin", "file_name": "Super_Marathon.iso", "archive_bytes": 380 * 1024 * 1024, "sha1": "b" * 40, "suggested_video_out": "ntsc", "featured": True, "featured_rank": 2, "installed": False, "iso_path": None},
            {"id": "gundam-tactics", "title": "Gundam Tactics Mobility Fleet 0079", "display_name": "Gundam Tactics (Japan)", "region": "japan", "region_label": "Japan", "source_label": "Archive.org Pippin Set", "collection": "bandai-pippin", "file_name": "Gundam_Tactics.iso", "archive_bytes": 520 * 1024 * 1024, "sha1": "c" * 40, "suggested_video_out": "ntsc", "featured": False, "featured_rank": None, "installed": False, "iso_path": None},
        ]
        self.machines = {
            "os921": {"id": "os921", "name": "Mac OS 9.2.1", "system": "Mac OS 9.2.1 with GXMetal 2.3.0", "cpu_label": "PowerPC G4 (7400)", "disk_bytes": 32 * 1024 ** 3, "disk_used_bytes": int(3.4 * 1024 ** 3), "created_at": iso(now() - 86400 * 40), "source": "catalog:classicmac-921-gxmetal"},
            "os904": {"id": "os904", "name": "Mac OS 9.0.4 Test", "system": "Mac OS 9.0.4", "cpu_label": "PowerPC G4 (7400)", "disk_bytes": 8 * 1024 ** 3, "disk_used_bytes": int(1.1 * 1024 ** 3), "created_at": iso(now() - 86400 * 6), "source": "upload"},
            # A 68k Mac (hostd quadra.py): Mac OS 8.1 on an emulated Quadra 800.
            "os81": {"id": "os81", "name": "Mac OS 8.1", "system": "8.1", "cpu_label": "Motorola 68040", "disk_bytes": 2 * 1024 ** 3, "disk_used_bytes": int(0.14 * 1024 ** 3), "created_at": iso(now() - 86400 * 2), "source": "catalog:macos81-quadra", "family": "quadra800", "family_label": "68k"},
            # Power Mac G5 running Mac OS X 10.4 Tiger (RetroBoot 4.0)
            "osx104": {"id": "osx104", "name": "Mac OS X 10.4 Tiger", "system": "Mac OS X 10.4.11", "guest_os": "macosx-10.4", "cpu_label": "PowerPC 970FX (G5)", "disk_bytes": 32 * 1024 ** 3, "disk_used_bytes": int(5.2 * 1024 ** 3), "created_at": iso(now() - 86400 * 1), "source": "catalog:osx-104-tiger", "family": "powermac-g5", "family_label": "Power Mac G5"},
            # Apple / Bandai Pippin console (RetroBoot 4.0)
            "pippin0": {"id": "pippin0", "name": "Apple Pippin", "system": "Pippin System 7.5.2 (Taos)", "guest_os": "pippin", "cpu_label": "PowerPC 603 (66 MHz)", "disk_bytes": 512 * 1024 ** 2, "disk_used_bytes": 64 * 1024 ** 2, "created_at": iso(now() - 3600 * 5), "source": "pippin-wizard", "family": "pippin", "family_label": "Apple Pippin"},
            # Windows 98 SE PC (RetroBoot 7.0)
            "win98se": {"id": "win98se", "name": "Windows 98 SE", "system": "Windows 98 SE", "guest_os": "win98", "cpu_label": "Pentium II (400 MHz)", "disk_bytes": 8 * 1024 ** 3, "disk_used_bytes": int(1.6 * 1024 ** 3), "created_at": iso(now() - 86400 * 3), "source": "catalog:win-98-deluxe-v1", "family": "winpc", "family_label": "Windows PC", "settings": {"winpc_ram_mb": 128, "winpc_3d": "auto"}},
        }
        self.catalog = [
            {"id": "classicmac-921-gxmetal", "name": "Mac OS 9.2.1 with GXMetal 2.3.0", "description": "Ready-to-run Mac OS 9.2.1 from the ClassicMac catalog.", "tags": ["Classic"], "highlights": ["GXMetal", "Classilla"], "recommended": False, "download_bytes": 82844731, "disk_bytes": 32 * 1024 ** 3, "sha256": "bc0290edf6e0eccba26738d14723d76d9b3acd9018463ce0c427f9152f77959d", "machine": "os921"},
            {"id": "mock-922-clean", "name": "Mac OS 9.2.2 Clean Install (mock)", "description": "A fresh Mac OS 9.2.2 system with no extra applications. Mock catalog entry for development.", "tags": ["Classic"], "recommended": False, "partial_bytes": 24_500_000, "partial_complete": False, "download_bytes": 61234567, "disk_bytes": 16 * 1024 ** 3, "sha256": "5f1c0d6f9c3a2b7e8d4e0f1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e", "machine": None},
            {"id": "osx-104-tiger-mock", "name": "Mac OS X 10.4 Tiger (mock)", "description": "Mac OS X 10.4.11 Tiger for Power Mac G5 or G4.", "tags": ["Mac OS X"], "highlights": ["Power Mac G5", "Radeon 9800"], "recommended": False, "guest_os": "macosx-10.4", "download_bytes": 1_850_000_000, "disk_bytes": 32 * 1024 ** 3, "sha256": "8" * 64, "machine": None},
            {"id": "win-98-deluxe-v1", "name": "Windows 98 SE Deluxe (mock)", "description": "Windows 98 Second Edition with 3dfx Voodoo2 Direct3D/Glide drivers and retro utilities.", "machine_family": "winpc", "guest_os": "win98", "system": "98", "tags": ["winpc", "win98", "3dfx"], "highlights": ["DirectX 7", "3dfx Voodoo2", "IE 5"], "recommended": False, "download_bytes": 620_000_000, "disk_bytes": 8 * 1024 ** 3, "sha256": "9" * 64, "machine": "win98se", "catalog": "lab", "older": False},
            {"id": "win-95-base-v1", "name": "Windows 95 OSR2 (mock)", "description": "Classic 32-bit Windows 95 with RetroBoot Share and NAT networking.", "machine_family": "winpc", "guest_os": "win95", "system": "95", "tags": ["winpc", "win95"], "highlights": ["Lightweight", "Pi Zero 2 W"], "recommended": False, "download_bytes": 380_000_000, "disk_bytes": 4 * 1024 ** 3, "sha256": "a" * 64, "machine": None, "catalog": "lab", "older": False},
            {"id": "win-311-base-v1", "name": "Windows for Workgroups 3.11 (mock)", "description": "Fast 16-bit Windows 3.11 with Program Manager and File Manager.", "machine_family": "winpc", "guest_os": "win311", "system": "3.11", "tags": ["winpc", "win311"], "highlights": ["Instant Boot", "Program Manager"], "recommended": False, "download_bytes": 110_000_000, "disk_bytes": 1 * 1024 ** 3, "sha256": "b" * 64, "machine": None, "catalog": "lab", "older": False},
            # RetroBoot downloads (hostd offers them with a stored sign-in; catalogs.py): a family
            # whose older version waits behind "Show older versions".
            {"id": "os922-deluxe-v4", "name": "Mac OS 9.2.2 Deluxe v4 (mock)", "description": "Mock RetroBoot downloads entry: games, After Dark, GoMac.", "tags": ["Kids & Family", "Classic"], "highlights": ["Kid Pix", "Oregon Trail", "After Dark", "GoMac"], "recommended": True, "download_bytes": 911174491, "disk_bytes": 34910650676, "sha256": "7" * 64, "machine": None, "catalog": "lab", "older": False},
            {"id": "os922-deluxe-v3", "name": "Mac OS 9.2.2 Deluxe v3 (mock)", "description": "Mock RetroBoot downloads entry, an older version.", "tags": ["Classic"], "recommended": False, "download_bytes": 911175606, "disk_bytes": 34910650676, "sha256": "6" * 64, "machine": None, "catalog": "lab", "older": True},
        ]
        self.checkpoints = {
            "os921": [
                {"id": "cp-20261004-1512", "label": "Before installing Myst", "created_at": iso(now() - 86400 * 7), "size_bytes": int(3.1 * 1024 ** 3), "clean": True},
                {"id": "cp-20260928-0930", "label": "Fresh Install", "kind": "fresh", "created_at": iso(now() - 86400 * 13), "size_bytes": int(2.6 * 1024 ** 3), "clean": True},
            ],
            "os904": [],
        }
        self.direct_usb = [
            {"id": "a" * 32, "name": "USB Flash Drive (46f4:0001, port 1-1)", "reason": "", "attached": False},
            {"id": "b" * 32, "name": "USB Keyboard (0627:0001, port 2-1)", "attached": False,
             "reason": "Host input is reserved for controls and recovery."},
        ]
        self.usb_drives = [
            {"device": "/dev/sdb1", "name": "KIDS USB", "label": "KIDS USB", "fstype": "vfat", "mountpoint": "/mnt/usb/sdb1", "share_path": None, "bytes": 16 * 1024 ** 3, "free_bytes": 12 * 1024 ** 3, "read_only": False},
        ]
        self.printed_pdf = None
        self._print_seq = 0
        self.cups_available = True
        self.printers = [
            {
                "name": "HP_LaserJet_4000",
                "description": "HP LaserJet 4000 Series",
                "location": "Studio Desk",
                "uri": "socket://192.168.1.50:9100",
                "state": "idle",
                "state_message": "Ready",
                "accepting": True,
                "lpd_queue": "HP_LaserJet_4000",
                "ipp_url": "ipp://retroboot.local:631/printers/HP_LaserJet_4000",
            },
        ]
        self.discovered_printers = [
            {
                "id": "disc-brother-ipp",
                "name": "Brother HL-L2350DW",
                "model": "Brother HL-L2350DW series",
                "uri": "ipp://192.168.1.72:631/ipp/print",
                "transport": "network",
                "driver_hint": "auto",
                "address": "192.168.1.72",
            },
            {
                "id": "disc-epson-usb",
                "name": "Epson Stylus Photo R280",
                "model": "Epson Stylus Photo R280",
                "uri": "usb://EPSON/Stylus%20Photo%20R280?serial=ABC12345",
                "transport": "usb",
                "driver_hint": "generic_ps",
                "address": "USB",
            },
        ]
        self.print_jobs = [
            {
                "id": "pj-1",
                "timestamp": iso(now() - 180),
                "job": "MacWrite Letter",
                "source": "lpd",
                "queue": "retroboot",
                "destination": "pdf",
                "destination_label": "Save as PDF (RetroBoot Share)",
                "status": "completed",
                "bytes": 48210,
                "path": "Printed PDFs/MacWrite Letter.pdf",
                "cups_job_id": None,
                "error": None,
            },
        ]
        self.wifi = {
            "radio": True,
            "state": "connected",
            "ssid": "Workshop",
            "networks": [
                {"ssid": "Workshop", "signal": 82, "security": "wpa2", "known": True, "active": True},
                {"ssid": "Workshop-5G", "signal": 64, "security": "wpa3", "known": False, "active": False},
                {"ssid": "Neighbors", "signal": 31, "security": "wpa2", "known": False, "active": False},
                {"ssid": "Cafe Guest", "signal": 18, "security": "open", "known": False, "active": False},
            ],
            "profiles": [
                {"id": "wp-workshop", "ssid": "Workshop", "security": "wpa2", "autoconnect": True},
                {"id": "wp-office", "ssid": "Office", "security": "wpa2", "autoconnect": True},
            ],
            "scanned_at": now() - 40,
        }
        self.bundles: dict[str, bytes] = {}
        self.logs = self._seed_logs()
        self.frame_cache: dict = {}

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _new_code() -> str:
        return f"{secrets.randbelow(1000000):06d}"

    def announce_code(self):
        lines = [f"RetroBoot pairing code:  {self.code[:3]} {self.code[3:]}", "(the laptop panel would show this; 5 min)"]
        width = max(len(s) for s in lines) + 4
        bar = "+" + "-" * width + "+"
        body = "\n".join(f"|  {s.ljust(width - 2)}|" for s in lines)
        print(f"\n{bar}\n{body}\n{bar}\n", flush=True)

    def log(self, source: str, level: str, msg: str):
        stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        self.logs.setdefault(source, []).append(f"{stamp} {level:<5} {msg}")
        if len(self.logs[source]) > 4000:
            del self.logs[source][:1000]

    def _seed_logs(self) -> dict:
        base = self.started
        def stamp(dt):
            return datetime.fromtimestamp(base + dt).strftime("%Y-%m-%dT%H:%M:%S")
        pc = self.ui_theme() == "win98"
        machine = self.applied.get("machine.active")
        hostd = [
            f"{stamp(0.4)} INFO  hostd 0.2.0-dev starting (schema 1)",
            f"{stamp(0.5)} INFO  settings: loaded revision 12 (applied 12, known good 12)",
            f"{stamp(0.6)} INFO  web: listening on 127.0.0.1:80 and 192.168.1.40:443 (management interfaces: eth0)",
            f"{stamp(0.7)} INFO  web: TLS certificate fingerprint SHA-256 4F:1C:…:9A:E2",
            f"{stamp(1.9)} INFO  presenter: display ready card0 Virtual-1 1366x768@60 scale 1",
            f"{stamp(2.0)} INFO  lifecycle: starting guest machine={machine}",
            f"{stamp(2.4)} INFO  launcher: package manifest verified",
            f"{stamp(4.3)} INFO  presenter: guest_content t_ms=4300; revealed",
            f"{stamp(17.6)} INFO  lifecycle: {'guest idle' if pc else 'Finder detected'}",
            f"{stamp(47.6)} INFO  settings: known good advanced to revision 12",
            f"{stamp(812.0)} WARN  network: dhcp lease renewal slow on eth0 (2.8 s)",
            f"{stamp(1904.2)} INFO  web: paired device 'Studio MacBook Air' signed in",
        ]
        guest = [
            f"{stamp(2.5)} INFO  SeaBIOS",
            f"{stamp(2.6)} INFO  Booting from Hard Disk...",
        ] if pc else [
            f"{stamp(2.5)} INFO  >> OpenBIOS 1.1 [classic-retroboot]",
            f"{stamp(2.6)} INFO  >> Memory: 512M",
            f"{stamp(2.7)} INFO  >> CPUs: 1 (PowerPC 7400)",
            f"{stamp(2.9)} INFO  >> switching to new context: entry point 0x3000 stack 0x01fb4f00",
            f"{stamp(3.8)} INFO  ndrv: classic display driver loaded",
            f"{stamp(15.9)} INFO  classicvirtio: share 'RetroBoot Share' mounted (9p)",
            f"{stamp(17.6)} INFO  guest: boot handoff",
            f"{stamp(1200.0)} INFO  screamer: audio stream opened 44100 Hz stereo",
        ]
        presenter = [
            f"{stamp(1.2)} INFO  rb-presenter 0.2.0: DRM card0 driver bochs-drm connector Virtual-1",
            f"{stamp(1.3)} INFO  mode kept 1366x768@60 (no modeset), suggested scale 1",
            f"{stamp(1.8)} INFO  scene splash (checkerboard) from initramfs handoff",
            f"{stamp(2.5)} INFO  display socket: qemu connected pid 812 session 6a1f…",
            f"{stamp(2.5)} INFO  surface 640x480 XRGB8888",
            f"{stamp(4.3)} INFO  guest_content after 1800 ms (gray 63% of samples)",
            f"{stamp(4.3)} INFO  scene guest (revealed)",
        ]
        kernel = [
            f"{stamp(0.0)} INFO  Linux version 6.12.48-amd64 (debian) #1 SMP PREEMPT_DYNAMIC",
            f"{stamp(0.1)} INFO  Command line: quiet loglevel=0 systemd.show_status=false console=ttyS0,115200",
            f"{stamp(0.8)} INFO  [drm] Initialized bochs-drm 1.0.0 for 0000:00:02.0 on minor 0",
            f"{stamp(1.0)} INFO  XFS (sda5): Mounting V5 Filesystem with reflink",
            f"{stamp(1.1)} INFO  EXT4-fs (sda3): mounted filesystem ro with ordered data mode",
        ]
        return {"hostd": hostd, "guest": guest, "presenter": presenter, "kernel": kernel}

    def session_for(self, token: str | None) -> dict | None:
        if not token:
            return None
        s = self.sessions.get(token)
        if s and s["device"] in self.devices:
            return s
        return None

    def effective_scale(self):
        """The pixel size in use: hostd's display policy (retroboot/display.py)."""
        w, h, _ = self.host_mode()
        return hschema.dpolicy.effective_scale(w, h, self.applied.get("display.pixel_scale", "auto"))

    # 3D acceleration (hostd graphics.py): the emulator's monitor reports the standard
    # card's Mac screen (ati-edid-modes), else ATI's fixed sizes and the policy that picks one
    ATI_SIZES = ((640, 480), (800, 600), (832, 624), (1024, 768), (1152, 870), (1280, 800), (1280, 960),
                 (1280, 1024), (1600, 1200), (1792, 1344), (1856, 1392), (1920, 1080), (1920, 1200), (1920, 1440))

    def ati_screen(self, values: dict) -> list:
        w, h, _ = self.host_mode()
        gs = values.get("display.guest_size", "auto")
        if gs != "auto":
            bw, bh = (int(v) for v in gs.split("x"))
        else:
            s = self.effective_scale()
            bw, bh = (w // s // 8) * 8, h // s
        ew = bw // 8 * 8                  # graphics.exact_size: landscape, 640 x 480 .. 1920 x 1440
        if ew >= bh and 640 <= ew <= 1920 and 480 <= bh <= 1440:
            return [ew, bh]
        fits = [z for z in self.ATI_SIZES if z[0] <= bw and z[1] <= bh] or [(640, 480)]
        return list(max(fits, key=lambda z: (z[0] * z[1], z[0])))

    def ui_theme(self) -> str:
        mid = self.applied.get("machine.active") or self.desired.get("machine.active")
        m = (getattr(self, "machines", None) or {}).get(mid) or {}
        if m.get("family") == "winpc" or (not m and mid == "win98se"):
            return "win98"
        return "platinum"

    def graphics_json(self) -> dict:
        g = self.gfx
        active_mid = self.applied["machine.active"]
        active_fam = (self.machines.get(active_mid) or {}).get("family", "powermac")
        if active_fam == "winpc":
            mode = self.applied.get("display.winpc_3d", "auto")
            machine = self.machines[active_mid]
            win311 = machine.get("guest_os") == "win311"
            voodoo_on = not win311 and mode in ("auto", "voodoo", "on")
            ati = not win311 and bool(machine.get("winpc_radeon")) and mode in ("auto", "ati", "on", "off")
            primary = "radeon" if ati else "cirrus" if win311 else "std"
            card = "voodoo2" if voodoo_on else primary
            return {
                "capable": True,
                "family": "winpc",
                "card": card,
                "primary_card": primary,
                "radeon_enabled": ati,
                "mode": mode,
                "voodoo2_enabled": voodoo_on,
                "voodoo2_gl": voodoo_on,
                "gl_available": True,
                "running": card if self.guest["state"] == "running" else None,
                "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                "reason": None,
                "available": True,
                "unavailable_reason": None,
                "unavailable_message": None,
                "ati_screen": None,
                "mac_screen": self.guest_surface(),
                "host_gl": {"ok": True, "reason": None, "renderer": "AMD Radeon 890M (radeonsi, gfx1150)", "software": False, "render_nodes": 1, "checked": True},
            }
        avail = None if g["software"] else "guest-software"
        msg = {"guest-software": "This Mac's disk doesn't have ATI's graphics software. Install it from the Mac OS 9.2.1 CD."}
        req = self.applied.get("display.graphics", "standard")
        eff = req if req == "standard" or not avail else "standard"
        return {"capable": True, "requested": req, "effective": eff,
                "family": active_fam,
                "running": eff if self.guest["state"] == "running" else None,
                "guest_software": "present" if g["software"] else "absent", "helper": True if g["software"] else None,
                "reason": None if eff == req else avail, "available": avail is None,
                "unavailable_reason": avail, "unavailable_message": msg.get(avail),
                "mac_screen": self.ati_screen(self.applied) if eff == "ati-radeon" else self.guest_surface(),
                "ati_screen": self.ati_screen(self.applied),
                "startup_screen": [640, 480], "experimental": False,
                "host_gl": {"ok": True, "reason": None, "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                            "software": False, "render_nodes": 1, "checked": True},
                "g5": {
                    "emulator_present": True,
                    "hardware_ready": True,
                    "checked": True,
                    "reason": None,
                    "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                    "version": "3.3 (Core Profile) Mesa 25.0.7",
                    "render_node": "/dev/dri/renderD128",
                    "render_nodes": 1,
                    "software": False,
                    "radeon9800_rom": any(r.get("kind") == "ati-radeon-9800" for r in self.roms),
                    "radeon7000_rom": any(r.get("kind") == "ati-radeon-7000" for r in self.roms),
                    "default_graphics": "ati-radeon9800",
                    "default_gl_mode": "on",
                    "requested_card": self.applied.get("display.g5_graphics", "ati-radeon9800"),
                    "requested_gl_mode": self.applied.get("display.g5_gl_mode", "on"),
                    "effective_card": self.applied.get("display.g5_graphics", "ati-radeon9800"),
                    "effective_gl_mode": self.applied.get("display.g5_gl_mode", "on"),
                    "running_card": None,
                    "running_gl_mode": None,
                }}

    def install_ati(self, body: dict) -> Job:
        cd = body.get("cd")
        if not isinstance(cd, str) or not cd:
            raise ApiError(422, "invalid-request", "Choose the Mac OS 9.2.1 CD image from the media library.",
                           fields={"cd": "A CD image in the media library."})

        def done():
            self.gfx["software"] = True
            self.log("hostd", "INFO", f"graphics: ATI software installed from {cd}")
        steps = [(1.0, "Shutting down Mac OS…", None), (1.5, "Copying Mac OS's disk…", None),
                 (2.0, "Installing ATI's graphics software from the CD…", None), (1.0, "Starting Mac OS again…", None)]
        job = Job("graphics.install", steps, lambda j: (done(), {"helper": True})[1])
        self.jobs[job.id] = job
        return job

    MEDIA = [
        {"id": "Myst.toast", "name": "Myst.toast", "kind": "cd-image", "kind_label": "CD image", "format": "toast",
         "volume_name": "Myst", "label": "Myst (Myst.toast)", "bytes": 512_000_000, "can_insert": True, "can_install": False},
        {"id": "SimCity.sit", "name": "SimCity.sit", "kind": "archive", "kind_label": "StuffIt archive", "format": "sit",
         "volume_name": None, "label": "SimCity.sit", "bytes": 1_450_000, "can_insert": False, "can_install": True},
        {"id": "Speedometer.iso", "name": "Speedometer.iso", "kind": "cd-image", "kind_label": "CD image", "format": "iso",
         "volume_name": "Speedometer", "label": "Speedometer (Speedometer.iso)", "bytes": 8_400_000, "can_insert": True, "can_install": True},
    ]

    def media_json(self) -> dict:
        items = [dict(m, modified=iso(self.started - 86400)) for m in self.MEDIA]
        running = self.guest["state"] in ("running", "starting")
        raw_cd = self.applied.get("media.cd", "none")
        inserted = raw_cd if (running and raw_cd and raw_cd != "none") else None
        label = None
        if inserted:
            if inserted.startswith("drive:"):
                did = inserted.split(":", 1)[1]
                drv = next((d for d in self.cd_drives if d["id"] == did), None)
                label = drv["label"] if drv else inserted
            else:
                mitem = next((m for m in self.MEDIA if m["id"] == inserted), None)
                label = mitem["label"] if mitem else inserted
        return {
            "media": items,
            "cd": {"desired": self.desired.get("media.cd", "none"), "applied": raw_cd,
                   "inserted": inserted},
            "cd_drives": [dict(d) for d in self.cd_drives],
            "cdrom": {
                "inserted": inserted,
                "label": label,
                "tray_open": self.tray_open,
                "tray_locked": self.tray_locked,
                "live_supported": True,
                "active_device": "ide1-cd0" if running else None,
                "guest_active": running,
                "paused": False,
            },
            "install": {"available": True, "reason": None},
            "upload_max_bytes": 4 * 1024 ** 3,
        }

    def eject_cd(self, body: dict) -> dict:
        unknown = set(body) - {"force"}
        if unknown:
            raise ApiError(400, "invalid-request", f"Unknown field: {', '.join(sorted(unknown))}")
        force = body.get("force", False)
        if type(force) is not bool:
            raise ApiError(422, "invalid", "force must be true or false.", fields={"force": "Must be a boolean."})
        mj = self.media_json()
        if not mj["cdrom"]["inserted"]:
            raise ApiError(409, "empty-drive", "No CD-ROM disc is currently inserted.")
        if self.tray_locked and not force:
            raise ApiError(409, "tray-locked", "The guest OS has locked the CD-ROM tray. Use Force Eject to eject anyway.", tray_locked=True)
        self.desired["media.cd"] = "none"
        self.applied["media.cd"] = "none"
        self.tray_open = True
        self.tray_locked = False
        self.revision += 1
        if not self.pending_keys():
            self.applied_revision = self.revision
        self.log("hostd", "INFO", "media: ejected CD-ROM" + (" (forced)" if force else ""))
        out = self.media_json()
        return {"cd": out["cd"], "cdrom": out["cdrom"]}

    def change_cd(self, body: dict) -> dict:
        unknown = set(body) - {"cd", "force"}
        if unknown:
            raise ApiError(400, "invalid-request", f"Unknown field: {', '.join(sorted(unknown))}")
        cd = body.get("cd")
        force = body.get("force", False)
        if not isinstance(cd, str) or not cd.strip():
            raise ApiError(422, "invalid", "Choose a CD image or drive.", fields={"cd": "Required."})
        if type(force) is not bool:
            raise ApiError(422, "invalid", "force must be true or false.", fields={"force": "Must be a boolean."})
        cd = cd.strip()
        if cd == "none":
            return self.eject_cd({"force": force})
        if cd.startswith("drive:"):
            did = cd.split(":", 1)[1]
            if not any(d["id"] == did for d in self.cd_drives):
                raise ApiError(404, "not_found", f"Physical CD drive {did!r} was not found.")
        elif not any(m["id"] == cd and m["can_insert"] for m in self.MEDIA):
            raise ApiError(404, "not_found", f"CD image {cd!r} was not found in the media library.")
        mj = self.media_json()
        if self.tray_locked and not force and mj["cdrom"]["inserted"] and mj["cdrom"]["inserted"] != cd:
            raise ApiError(409, "tray-locked", "The guest OS has locked the CD-ROM tray. Use Force Replace to swap the disc anyway.", tray_locked=True)
        self.desired["media.cd"] = cd
        self.applied["media.cd"] = cd
        self.tray_open = False
        self.tray_locked = False
        self.revision += 1
        if not self.pending_keys():
            self.applied_revision = self.revision
        self.log("hostd", "INFO", f"media: changed CD-ROM to {cd}" + (" (forced)" if force else ""))
        out = self.media_json()
        return {"cd": out["cd"], "cdrom": out["cdrom"]}

    def bluetooth_json(self) -> dict:
        """hostd's GET /api/v1/bluetooth on a computer without Bluetooth (the mock has no
        devices; dev/run_real_hostd.py has simulated ones)."""
        return {"available": False, "state": "unavailable", "enabled": self.desired["bluetooth.enabled"],
                "powered": False, "blocked": None, "scanning": False, "adapter": None, "devices": [],
                "pairing": None, "assistant": {"active": False, "looking_for": None, "stage": None,
                                               "offer": self.desired["bluetooth.offer_keyboard_setup"]},
                "reason": "This computer has no Bluetooth hardware."}

    def validation_context(self):
        """What hostd's Hostd.validation_context gives schema.describe and validate_changes:
        the mock's machines, display modes, capabilities, CD images, current display and
        desired values, and 3D acceleration's availability."""
        w, h, _ = self.host_mode()
        g = self.graphics_json()
        return hschema.ValidationContext(
            machines=set(self.machines), machine_names={k: m["name"] for k, m in self.machines.items()},
            machine_families={k: m.get("family", "powermac") for k, m in self.machines.items()},
            machine_guest_os={k: m.get("guest_os", "classic") for k, m in self.machines.items()},
            host_modes=[f"{mw}x{mh}@{mr}" for mw, mh, mr in self.host_modes],
            capabilities=dict(self.caps), media_cds={m["id"]: m["label"] for m in self.MEDIA if m["can_insert"]},
            display_mode=(w, h), values=dict(self.desired),
            graphics={"available": g["available"], "reason": g["unavailable_reason"],
                      "message": g["unavailable_message"], "ati_screen": self.ati_screen(self.desired)})

    def pending_keys(self) -> list:
        return [k for k in self.desired if self.desired[k] != self.applied.get(k)]

    def host_mode(self):
        v = self.applied.get("display.host_mode", "auto")
        if v == "auto":
            return self.host_modes[0]
        m = re.match(r"^(\d+)x(\d+)@(\d+)$", v)
        return [int(m.group(1)), int(m.group(2)), int(m.group(3))]

    def mac_surface(self):
        """The screen Mac OS has: with 3D acceleration running, ATI's size (hostd reports the
        guest's own surface in status.display.guest_size and graphics.mac_screen)."""
        if self.graphics_json()["running"] == "ati-radeon":
            return self.ati_screen(self.applied)
        return self.guest_surface()

    def guest_surface(self):
        v = self.applied.get("display.guest_size", "auto")
        if v == "auto":
            w, h, _ = self.host_mode()
            s = self.effective_scale()
            return [(w // s // 8) * 8, h // s]
        a, b = v.split("x")
        return [int(a), int(b)]

    # -- time-driven updates ----------------------------------------------

    def tick(self):
        t = now()
        if t > self.code_expires and not self.args.code:
            self.code = self._new_code()
            self.code_expires = t + PAIR_CODE_TTL
            self.failed_attempts = 0
            self.announce_code()
        elif t > self.code_expires:
            self.code_expires = t + PAIR_CODE_TTL
        for job in list(self.jobs.values()):
            job.tick(t)
        if self.lifecycle_job and self.lifecycle_job.state not in ("queued", "running"):
            self.lifecycle_job = None
        pc = self.pending_confirm
        if pc and t >= pc["deadline"]:
            self._revert_confirm("timeout")
        # Drop old finished jobs
        for jid, job in list(self.jobs.items()):
            if job.ended and t - job.ended > 900:
                del self.jobs[jid]

    # -- settings ----------------------------------------------------------

    def settings_json(self) -> dict:
        schema = hschema.describe(self.validation_context())
        have = {d["key"] for d in schema}
        for d in schema:
            if d["key"] == "machine.active":
                for c in d.get("choices") or []:
                    meta = self.machines.get(c.get("value"))
                    if meta:
                        c.setdefault("family", meta.get("family", "powermac"))
                        if meta.get("guest_os"):
                            c.setdefault("guest_os", meta["guest_os"])
            elif d["key"] == "input.gamepad_mode":
                extra = next((x for x in self._extra_defs if x["key"] == "input.gamepad_mode"), None)
                if extra:
                    vals = {c["value"] for c in (d.get("choices") or [])}
                    for c in extra.get("choices") or []:
                        if c["value"] not in vals:
                            d.setdefault("choices", []).append(c)
        for d in self._extra_defs:
            if d["key"] not in have:
                schema.append(d)
        pc = None
        if self.pending_confirm:
            p = self.pending_confirm
            pc = {
                "keys": p["keys"],
                "revision": p["revision"],
                "deadline": iso(p["deadline"]),
                "seconds_left": max(0.0, round(p["deadline"] - now(), 1)),
                "values": {k: self.applied[k] for k in p["keys"]},
                "previous": p["previous"],
            }
        caps = {}
        for name, present in self.caps.items():
            if present:
                caps[name] = {"present": True}
            else:
                reason = {   # hostd's web/server.py settings_get
                    "audio": "No supported sound hardware was found on this RetroBoot.",
                    "wifi": "This RetroBoot has no supported Wi-Fi adapter.",
                    "bluetooth": "This computer has no Bluetooth hardware.",
                    "display_modes": "The display has not reported its modes.",
                }.get(name, "Not available on this RetroBoot.")
                caps[name] = {"present": False, "reason": reason}
        return {
            "schema_version": self.schema_version,
            "revision": self.revision,
            "applied_revision": self.applied_revision,
            "schema": schema,
            "desired": self.desired,
            "applied": self.applied,
            "pending": self.pending_keys(),
            "pending_confirm": pc,
            "last_confirm": self.last_confirm,
            "known_good": self.known_good,
            "capabilities": caps,
        }

    def validate(self, changes: dict) -> dict:
        """hostd's own validation (schema.validate_changes: every setting, the capability
        check, 3D acceleration's availability, the whole-candidate rules), plus the
        lifecycle rule the mock simulates."""
        errors = {}
        extra_keys = {d["key"]: d for d in self._extra_defs}
        core_changes = {k: v for k, v in changes.items() if k not in extra_keys}
        core_desired = {k: v for k, v in self.desired.items() if k not in extra_keys}
        try:
            if core_changes:
                hschema.validate_changes(core_desired, core_changes, self.validation_context())
        except hschema.ValidationError as exc:
            errors = dict(exc.fields)
        for k, v in changes.items():
            if k not in extra_keys:
                continue
            d = extra_keys[k]
            if d["type"] == "bool" and type(v) is not bool:
                errors[k] = "Must be true or false."
            elif d["type"] == "int" and (type(v) is not int or v < d.get("min", -1) or v > d.get("max", 999999)):
                errors[k] = "Enter a valid number."
            elif d["type"] == "string" and k != "input.pippin_gamepad_map" and not isinstance(v, str):
                errors[k] = "Must be a string."
            elif d["type"] == "enum" and v not in {c["value"] for c in d["choices"]}:
                errors[k] = "Choose one of the listed values."
            elif d["type"] == "list" and k == "network.port_forwards":
                if not isinstance(v, list):
                    errors[k] = "Port forwards must be a list."
                elif len(v) > 16:
                    errors[k] = "At most 16 port forwarding rules are allowed."
                else:
                    seen_hp = set()
                    for idx, item in enumerate(v):
                        if not isinstance(item, dict):
                            errors[k] = f"Rule #{idx + 1} must be an object."
                            break
                        proto = item.get("proto")
                        hp = item.get("host_port")
                        gp = item.get("guest_port")
                        if proto not in ("tcp", "udp"):
                            errors[k] = f"Rule #{idx + 1} protocol must be tcp or udp."
                            break
                        if type(hp) is not int or not (1024 <= hp <= 65535):
                            errors[k] = f"Rule #{idx + 1} host port must be between 1024 and 65535."
                            break
                        if hp in (631, 5353, 8443):
                            errors[k] = f"Host port {hp} is reserved by RetroBoot."
                            break
                        if type(gp) is not int or not (1 <= gp <= 65535):
                            errors[k] = f"Rule #{idx + 1} guest port must be between 1 and 65535."
                            break
                        if (proto, hp) in seen_hp:
                            errors[k] = f"Duplicate rule for {proto.upper()} host port {hp}."
                            break
                        seen_hp.add((proto, hp))
        if not errors and "machine.active" in changes and self.lifecycle_job is None and \
                any(j.kind == "checkpoint.restore" and j.state == "running" for j in self.jobs.values()):
            errors["machine.active"] = "A checkpoint restore is in progress. Try again when it finishes."
        return errors

    def patch(self, body: dict) -> dict:
        rev = body.get("revision")
        changes = body.get("changes")
        if not isinstance(changes, dict) or not isinstance(rev, int):
            raise ApiError(400, "bad-request", "Send {revision, changes}.")
        if rev != self.revision:
            raise ApiError(409, "stale-revision", "Settings were changed elsewhere since this page loaded them.", current_revision=self.revision)
        errors = self.validate(changes)
        if errors:
            raise ApiError(422, "invalid-settings", "Some settings weren't accepted.", fields=errors)
        changed = {k: v for k, v in changes.items() if self.desired.get(k) != v}
        if changed:
            self.desired.update(changed)
            self.revision += 1
            self.log("hostd", "INFO", f"settings: revision {self.revision} desired {sorted(changed)}")
        return {"revision": self.revision, "pending": self.pending_keys()}

    def _apply_live(self, keys: list):
        confirm_keys = []
        previous = {}
        for k in keys:
            old = self.applied.get(k)
            self.applied[k] = self.desired[k]
            if self.defs[k].get("confirm"):
                confirm_keys.append(k)
                previous[k] = old
        if not self.pending_keys():
            self.applied_revision = self.revision
        self.frame_cache.clear()
        if confirm_keys:
            secs = max(self.defs[k]["confirm"] for k in confirm_keys)
            self.pending_confirm = {"keys": confirm_keys, "previous": previous, "revision": self.revision, "deadline": now() + secs}
            self.log("hostd", "INFO", f"settings: timed confirmation for {confirm_keys} ({secs} s)")
        if "management.hostname" in keys:
            self.log("hostd", "INFO", f"network: hostname now {self.applied['management.hostname']}.local")

    def _revert_confirm(self, reason: str):
        pc = self.pending_confirm
        if not pc:
            return
        for k, old in pc["previous"].items():
            self.applied[k] = old
            self.desired[k] = old
        self.revision += 1
        if not self.pending_keys():
            self.applied_revision = self.revision
        self.pending_confirm = None
        self.frame_cache.clear()
        self.last_confirm = {"outcome": "reverted", "reason": reason, "keys": pc["keys"], "values": pc["previous"], "at": iso(now()), "revision": self.revision}
        self.log("hostd", "WARN" if reason == "timeout" else "INFO", f"settings: reverted {pc['keys']} ({'not confirmed in time' if reason == 'timeout' else 'reverted on request'})")

    def confirm(self, body: dict) -> dict:
        if not self.pending_confirm:
            raise ApiError(409, "no-pending-confirmation", "There's no change waiting for confirmation. It may already have been kept or reverted.")
        keep = body.get("keep", True)
        if keep:
            pc = self.pending_confirm
            self.pending_confirm = None
            self.known_good = {"revision": self.revision, "values": dict(self.applied), "at": iso(now())}
            self.last_confirm = {"outcome": "kept", "keys": pc["keys"], "at": iso(now()), "revision": self.revision}
            self.log("hostd", "INFO", f"settings: confirmed {pc['keys']}")
        else:
            self._revert_confirm("requested")
        return {"revision": self.revision, "outcome": self.last_confirm["outcome"]}

    def apply(self, body: dict) -> Job:
        rev = body.get("revision")
        restart = bool(body.get("restart"))
        if rev != self.revision:
            raise ApiError(409, "stale-revision", "Settings were changed elsewhere since this page loaded them.", current_revision=self.revision)
        if self.pending_confirm:
            raise ApiError(409, "confirmation-pending", "Keep or revert the display change that is waiting for confirmation first.")
        pending = self.pending_keys()
        live = [k for k in pending if self.defs[k]["apply"] == "live"]
        later = [k for k in pending if self.defs[k]["apply"] != "live"]
        g = self.guest["state"]
        guest_off = g in ("stopped", "failed")
        if restart:
            existing = self._lifecycle_busy()
            if existing:
                return existing
        steps = []

        def enter_live(job):
            self._apply_live(live)
            if guest_off:
                for k in later:
                    self.applied[k] = self.desired[k]
                if not self.pending_keys():
                    self.applied_revision = self.revision

        steps.append((0.9, f"Applying {len(live) + (len(later) if guest_off else 0) or 'no'} setting{'s' if len(live) + (len(later) if guest_off else 0) != 1 else ''}", enter_live))

        if restart and not guest_off:
            if self.guest["hung"]:
                steps.append((7.0, "Asking Mac OS to restart", None))

                def fin(job):
                    job.fail("guest-unresponsive", "Settings were saved, but Mac OS didn't respond to the restart request. Changes that need a restart are still waiting. If Mac OS is frozen, use Force Restart.", {"force_available": True, "pending": self.pending_keys()})
                job = Job("settings.apply", steps, fin, determinate=False)
            else:
                def apply_restart_keys(job):
                    for k in later:
                        self.applied[k] = self.desired[k]
                    if not self.pending_keys():
                        self.applied_revision = self.revision
                    self.log("hostd", "INFO", f"settings: applied {later} for restart")
                steps += self._restart_steps(extra_on_stopped=apply_restart_keys)

                def fin(job):
                    job.succeed("Settings applied and Mac OS restarted.", {"applied_revision": self.applied_revision, "restarted": True})
                job = Job("settings.apply", steps, fin, determinate=True)
            self.lifecycle_job = job
        else:
            def fin(job):
                waiting = [k for k in self.pending_keys() if self.defs[k]["apply"] != "live"]
                msg = "Settings applied." if not waiting else f"Settings applied. {len(waiting)} change{'s' if len(waiting) != 1 else ''} will take effect after Mac OS restarts."
                job.succeed(msg, {"applied_revision": self.applied_revision, "restarted": False, "waiting_for_restart": waiting})
            job = Job("settings.apply", steps, fin, determinate=True)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    # -- lifecycle ---------------------------------------------------------

    def _lifecycle_busy(self) -> Job | None:
        j = self.lifecycle_job
        if j and j.state in ("queued", "running"):
            return j
        return None

    def _set_guest(self, state: str, **kw):
        self.guest["state"] = state
        self.guest.update(kw)
        self.frame_cache.clear()
        self.log("hostd", "INFO", f"lifecycle: guest {state}")

    def _start_steps(self, prefix: str = "") -> list:
        os_label = "Windows" if self.ui_theme() == "win98" else "Mac OS"
        ready_label = "Idle detected" if self.ui_theme() == "win98" else "Finder detected"
        wait_label = "Waiting for Windows to become idle" if self.ui_theme() == "win98" else "Waiting for the Finder"

        def launching(job):
            self._set_guest("starting", content=False, since=now(), session=str(uuid.uuid4()), detail=None, evidence_id=None, hung=False, hung_since=None)
            self.boot_started = now()
            self.boot_events = [{"id": "guest-launch", "label": f"{os_label} emulator launched", "t_ms": 0}]
            self.log("presenter", "INFO", "display socket: qemu connected; scene splash until first content")

        def content(job):
            self.guest["content"] = True
            self.boot_events.append({"id": "guest-content", "label": f"First {os_label} video detected", "t_ms": int((now() - self.boot_started) * 1000)})
            self.log("presenter", "INFO", "guest_content; scene guest (revealed)")
            self.frame_cache.clear()

        def finder(job):
            self.boot_events.append({"id": "guest-idle" if os_label == "Windows" else "finder-detected", "label": ready_label, "t_ms": int((now() - self.boot_started) * 1000)})
            self._set_guest("running", since=now())

        return [
            (1.2, prefix + f"Starting {os_label}", launching),
            (1.6, f"Waiting for {os_label} video", content),
            (3.0, wait_label, None),
            (0.2, f"{os_label} is running", finder),
        ]

    def _restart_steps(self, extra_on_stopped=None) -> list:
        def ask(job):
            self._set_guest("stopping", detail="restart")
            self.log("hostd", "INFO", "lifecycle: power key + R sent (restart)")

        def stopped(job):
            self.guest["last_exit"] = {"reason": "guest-reset", "at": iso(now())}
            if extra_on_stopped:
                extra_on_stopped(job)

        return [
            (1.4, "Asking the system to restart", ask),
            (1.6, "Waiting for the system to close applications", None),
            (0.3, "The system restarted cleanly", stopped),
        ] + self._start_steps()

    def lifecycle(self, action: str, power_off: bool = False) -> tuple[Job, bool]:
        existing = self._lifecycle_busy()
        if existing:
            return existing, False
        g = self.guest
        state = g["state"]
        steps: list
        finish = None
        kind = f"guest.{action}"
        if action == "start":
            if state in ("running", "starting"):
                steps = [(0.2, "The system is already running", None)]
            else:
                steps = self._start_steps()

                def finish(job):
                    job.succeed("The system is running.")
        elif action in ("restart", "shutdown"):
            if state in ("stopped", "failed"):
                raise ApiError(409, "guest-not-running", "The system isn't running.")
            if g["hung"]:
                verb = "restart" if action == "restart" else "shut down"
                steps = [(8.0, f"Asking the system to {verb}", lambda job: self.log("hostd", "INFO", f"lifecycle: power key sent ({action})"))]

                def finish(job, verb=verb, action=action):
                    self.log("hostd", "WARN", f"lifecycle: no guest-{'reset' if action == 'restart' else 'shutdown'} within timeout; force available")
                    job.fail("guest-unresponsive", f"The system didn't respond to the request to {verb}. It may be frozen. You can wait and try again, or use Force {'Restart' if action == 'restart' else 'Shut Down'} (unsaved work will be lost).", {"force_available": True})
            elif action == "restart":
                steps = self._restart_steps()

                def finish(job):
                    job.succeed("The system restarted.")
            else:
                def ask(job):
                    self._set_guest("stopping", detail="shutdown")

                def done(job):
                    self._set_guest("stopped", content=False, since=now(), last_exit={"reason": "guest-shutdown", "at": iso(now())})

                steps = [
                    (1.4, "Asking the system to shut down", ask),
                    (2.0, "Waiting for the system to close applications", None),
                    (0.2, "The system shut down cleanly", done),
                ]

                def finish(job, power_off=power_off):
                    if power_off:
                        job.succeed("The system shut down cleanly. RetroBoot is turning off.", {"powered_off": True})
                        self.power_down("poweroff")
                    else:
                        job.succeed("The system shut down cleanly. RetroBoot is still on.")
        elif action in ("force-stop", "force-restart"):
            if state == "stopped" and action == "force-stop":
                raise ApiError(409, "guest-not-running", "The system isn't running.")
            evidence = "ev-" + datetime.now().strftime("%Y%m%d-%H%M%S")

            def kill(job):
                self.log("hostd", "WARN", f"lifecycle: FORCE STOP requested from web (evidence {evidence})")
                self._set_guest("stopped", content=False, hung=False, hung_since=None, since=now(), last_exit={"reason": "host-qmp-quit", "at": iso(now()), "forced": True, "evidence_id": evidence})

            steps = [(1.0, "Stopping the system immediately", kill)]
            if action == "force-restart":
                steps += self._start_steps()

            def finish(job):
                job.succeed("The system was force-restarted." if action == "force-restart" else "The system was stopped.", {"evidence_id": evidence})
        else:
            raise ApiError(404, "not-found", "Unknown lifecycle action.")
        job = Job(kind, steps, finish, determinate=False)
        self.jobs[job.id] = job
        self.lifecycle_job = job
        job.tick(now())
        return job, True

    # -- RetroBoot power ---------------------------------------------------

    def power_down(self, action: str):
        """Simulate the device going away: off until /__mock power-on, or back after 12 s for a restart."""
        self.log("hostd", "INFO", f"host: {'poweroff' if action == 'poweroff' else 'reboot'} requested")
        if action == "poweroff":
            self.powered_off = True
            self.offline_until = now() + 365 * 86400
        else:
            self.offline_until = now() + 12
            self.power_on(delay=12)

    def power_on(self, delay: float = 0.0):
        """A new boot: new boot id, the system starts again (autostart)."""
        self.powered_off = False
        self.offline_until = now() + delay
        self.boot_id = str(uuid.uuid4())
        self.started = now() + delay
        self.lifecycle_job = None
        self._set_guest("running", content=True, hung=False, hung_since=None, since=now() + delay + 6, detail=None, session=str(uuid.uuid4()))
        self.boot_started = now() + delay
        self.boot_events = [{"id": i, "label": l, "t_ms": t} for i, l, t in (WIN_BOOT_EVENTS if self.ui_theme() == "win98" else ACCEPTED_BOOT_EVENTS)]

    def host_power(self, action: str, body: dict) -> tuple[Job, bool]:
        existing = self._lifecycle_busy()
        force = body.get("force") is True
        if existing and not force:
            return existing, False
        g = self.guest
        verb = "Turning off RetroBoot" if action == "poweroff" else "Restarting RetroBoot"
        steps: list = []
        finish = None
        if g["state"] in ("running", "starting", "stopping"):
            if force:
                def kill(job):
                    self._set_guest("stopped", content=False, hung=False, hung_since=None, since=now(), last_exit={"reason": "host-qmp-quit", "at": iso(now()), "forced": True})
                steps.append((1.0, "Stopping the system immediately", kill))
            elif g["hung"]:
                steps.append((8.0, "Asking the system to shut down", None))

                def finish(job):
                    job.fail("guest-unresponsive", "The system didn't respond to the request to shut down. It may be frozen. You can wait and try again, or force it (unsaved work will be lost).", {"force_available": True})
            else:
                steps += [
                    (1.4, "Asking the system to shut down", lambda job: self._set_guest("stopping", detail="shutdown")),
                    (2.0, "Waiting for the system to close applications", None),
                    (0.2, "The system shut down cleanly", lambda job: self._set_guest("stopped", content=False, since=now(), last_exit={"reason": "guest-shutdown", "at": iso(now())})),
                ]
        if finish is None:
            steps.append((0.8, f"{verb}…", None))

            def finish(job):
                job.succeed(f"{verb}.", {"action": action, "forced_guest_stop": force})
                self.power_down(action)
        job = Job(f"host.{action}", steps, finish, determinate=False)
        self.jobs[job.id] = job
        self.lifecycle_job = job
        job.tick(now())
        return job, True

    # -- status ------------------------------------------------------------

    def status_json(self) -> dict:
        g = self.guest
        m = self.machines.get(self.applied["machine.active"]) or {}
        guest = {
            "state": g["state"],
            "responsive": None if g["state"] != "running" else (not g["hung"]),
            "content": g["content"],
            "machine": self.applied["machine.active"],
            "machine_name": m.get("name"),
            "guest_os": m.get("guest_os", "classic"),
            "system": m.get("system"),
            "cpu": m.get("cpu_label"),
            "family": m.get("family", "powermac"),
            "since": iso(g["since"]),
            "session": g["session"],
            "detail": g.get("detail"),
            "last_exit": g.get("last_exit"),
            "evidence_id": g.get("evidence_id"),
        }
        if g["hung"]:
            guest["unresponsive_since"] = iso(g["hung_since"])
        hostname = self.applied["management.hostname"]
        w, h, r = self.host_mode()
        theme = self.ui_theme()
        return {
            "ui_theme": theme,
            "startup_style": "winpc" if theme == "win98" else "classic",
            "power": {"backlight_percent": self.backlight_percent},
            "guest": guest,
            "boot": {"started_at": iso(self.boot_started), "events": self.boot_events},
            "host": {
                "name": "RetroBoot",
                "hostname": hostname,
                "version": "0.2.0-dev (mock)",
                "uptime_s": max(0, int(now() - self.started)),
                "boot_id": self.boot_id,
                "addresses": [
                    {"interface": "eth0", "family": "ipv4", "address": "192.168.1.40"},
                    {"interface": "eth0", "family": "ipv6", "address": "fe80::5054:ff:fe12:3456"},
                ] + ([{"interface": "wlan0", "family": "ipv4", "address": "192.168.7.23"}] if self.caps["wifi"] and self.wifi["state"] == "connected" else []),
                "urls": [f"https://{hostname}.local/", "https://192.168.1.40/"],
                "fingerprint": "4F:1C:2B:88:0E:D1:7A:63:9C:41:5B:22:E0:8F:31:C6:77:0A:B9:5E:12:D4:6F:83:A1:3C:58:E9:07:B2:9A:E2",
                "form_factor": self.form_factor,
                "arch": "x86_64",
            },
            "input": {
                "gamepads": [
                    {"name": "8BitDo Pro 2", "devnode": "/dev/input/event9", "bus": "bluetooth", "layout": "gamepad"},
                ],
            },
            "gamepads": [
                {"name": "8BitDo Pro 2", "devnode": "/dev/input/js0", "bus": "bluetooth"},
            ],
            "display": {"mode": [w, h, r], "guest_size": self.guest_surface() if theme == "win98" else self.mac_surface(), "scale": self.effective_scale(), "pixel_scale": self.applied.get("display.pixel_scale", "auto"), "scaling": self.applied["display.scaling"], "device": "card0", "driver": "bochs-drm", "connector": "Virtual-1"},
            "capabilities": {k: v for k, v in self.caps.items()},
            "graphics": self.graphics_json(),
            "host_graphics": {
                "cards": [
                    {
                        "card": "card0",
                        "name": "AMD Radeon 890M",
                        "vendor": "AMD",
                        "driver": "amdgpu",
                        "pci_id": "1002:150e",
                        "vram_bytes": 512 * 1024 * 1024,
                        "vram_label": "512 MB",
                        "render_node": "/dev/dri/renderD128",
                        "virtual": False,
                        "virtualbox_controller": None,
                    }
                ],
                "accel_3d": {
                    "supported": True,
                    "status": "supported",
                    "gles_supported": True,
                    "gl33_supported": True,
                    "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                    "version": "4.6 (Core Profile) Mesa 25.0.7",
                    "reason": "Hardware 3D acceleration is supported (AMD Radeon 890M).",
                },
            },
            "web_proxy": self.web_proxy_json(),
            "cpu_limit": {
                "available": bool(self.caps.get("cpu_limit")),
                "limit_pct": self.applied.get("machine.cpu_limit", 100),
                "active": bool(self.caps.get("cpu_limit")) and self.guest["state"] == "running" and self.applied.get("machine.cpu_limit", 100) < 100,
                "effective_quota": f"{self.applied.get('machine.cpu_limit', 100)}%" if self.applied.get("machine.cpu_limit", 100) < 100 else None,
                "waiting_for_boot": False,
            },
            "versions": {
                "RetroBoot": "0.2.0-dev (mock)",
                "hostd": "0.2.0-dev",
                "rb-presenter": "0.2.0-dev",
                "Emulator": "QEMU 11.0.2" if m.get("family") == "winpc" else "QEMU 9.2.0 + ClassicMac patches (rb3)",
                "Image": "retroboot-0.2.0-dev-private (2026-10-11)",
                "Package manifest": "sha256:7d1e9c0b4a…31f0",
                "Settings schema": str(self.schema_version),
            },
            "jobs": [j.to_json() for j in self.jobs.values() if j.state in ("queued", "running")],
            "notices": self.notices,
            "printed_pdf": self.printed_pdf,
            "pending": self.pending_keys(),
            "settings_revision": self.revision,
        }

    def web_proxy_json(self) -> dict:
        """Modern Web Helper state as hostd reports it (retroboot/webproxy.py)."""
        on = self.applied.get("network.web_proxy", "on") == "on"
        up = int(now() - self.started)
        return {"available": True, "enabled": on, "state": "running" if on else "off",
                "intercepting": True if on else False, "error": None,
                "view": self.applied.get("network.web_proxy_view", "auto"),
                "homepages": self.applied.get("network.web_proxy_homepages", True),
                "search": self.applied.get("network.web_proxy_search", "frogfind"), "address": "10.0.2.2:8080",
                "bypass_count": len(self.applied.get("network.web_proxy_bypass") or []),
                "stats": {"counts": {"pages": 42 + up // 300, "images_converted": 118 + up // 120,
                                     "downloads": 3, "bypassed": 4},
                          "started": int(self.started), "version": "1.0.0"} if on else {}}

    # -- screenshots -------------------------------------------------------

    def screenshot(self, what: str) -> bytes:
        g = self.guest
        t = now()
        if what not in ("guest", "composed"):
            raise ApiError(400, "bad-request", "what must be guest or composed.")
        sec = int(t)
        frozen = g["hung"]
        theme_key = self.ui_theme()
        key = (theme_key, what, g["state"], g["content"], frozen, sec if not frozen else int(g["hung_since"]), tuple(self.mac_surface()), tuple(self.host_mode()), self.applied["display.scaling"])
        if key in self.frame_cache:
            return self.frame_cache[key]
        gw, gh = self.mac_surface()

        def guest_frame():
            if g["state"] in ("stopped", "failed"):
                return None
            if g["state"] == "starting" and not g["content"]:
                return Canvas(gw, gh)
            if g["state"] == "starting":
                return draw_startup(gw, gh, (t - self.boot_started - 2.8) / 3.0)
            clock = g["hung_since"] if frozen else t
            if theme_key == "win98":
                return draw_win98_desktop(gw, gh, clock, clock, frozen)
            return draw_finder(gw, gh, clock, clock, frozen)

        if what == "guest":
            frame = guest_frame()
            if frame is None:
                raise ApiError(409, "guest-not-running", "No system is running. There is no screen to capture.")
            data = frame.png()
        else:
            w, h, _ = self.host_mode()
            ow, oh = w // 2, h // 2
            frame = guest_frame()
            if g["state"] in ("stopped", "failed") or (g["state"] == "starting" and not g["content"]):
                out = draw_checkerboard(ow, oh) if g["state"] != "stopped" else Canvas(ow, oh, (221, 221, 221))
                if g["state"] == "stopped":
                    # The classic panel over a checkerboard background.
                    out = draw_checkerboard(ow, oh)
                    pw, ph = min(220, ow - 20), 120
                    px, py = (ow - pw) // 2, (oh - ph) // 2
                    out.rect(px + 2, py + 2, pw, ph, (60, 60, 60))
                    out.rect(px, py, pw, ph, (221, 221, 221))
                    out.frame(px, py, pw, ph, BLACK)
                    for k in range(5):
                        out.rect(px + 3, py + 4 + k * 2, pw - 6, 1, MID)
                    out.rect(px + 20, py + 34, pw - 40, 4, DARK)
                    out.rect(px + 20, py + 46, pw - 70, 4, DARK)
                    out.rect(px + pw - 76, py + ph - 30, 60, 18, (238, 238, 238))
                    out.frame(px + pw - 76, py + ph - 30, 60, 18, BLACK)
            else:
                out = Canvas(ow, oh)
                if self.applied["display.scaling"] == "fit":
                    s = min(w / gw, h / gh)
                else:
                    s = max(1, min(w // gw, h // gh)) if gw <= w and gh <= h else min(w / gw, h / gh)
                dw, dh = int(gw * s) // 2, int(gh * s) // 2
                out.blit_scaled(frame, (ow - dw) // 2, (oh - dh) // 2, dw, dh)
            data = out.png()
        if len(self.frame_cache) > 16:
            self.frame_cache.clear()
        self.frame_cache[key] = data
        return data

    # -- machines ----------------------------------------------------------

    EXTRA_DISK_FAMILIES = ("powermac", "quadra800", "powermac-g5", "winpc")
    EXTRA_DISK_SIZES = {
        "powermac": [2, 4, 8, 16, 32, 64],
        "powermac-g5": [2, 4, 8, 16, 32, 64],
        "quadra800": [1, 2, 4],
        "winpc": [1, 2, 4, 8, 16, 32],
    }
    EXTRA_DISK_MAX_GB = {"powermac": 128, "powermac-g5": 128, "quadra800": 4, "winpc": 32}

    def machines_json(self) -> dict:
        active = self.desired["machine.active"]
        running_id = self.applied["machine.active"] if self.guest["state"] not in ("stopped", "failed") else None
        machines = []
        for m in self.machines.values():
            item = dict(m)
            fam = m.get("family", "powermac")
            item["active"] = m["id"] == active
            item["in_use"] = m["id"] == running_id
            cps = self.checkpoints.get(m["id"], [])
            item["checkpoints"] = len(cps)
            item["checkpoints_bytes"] = sum(c.get("size_bytes") or 0 for c in cps)
            item["supports_extra_disks"] = fam in self.EXTRA_DISK_FAMILIES
            item["max_extra_disks"] = 4
            item["extra_disks"] = [dict(d) for d in self.extra_disks.get(m["id"], [])]
            blocked = self._remove_blocked(m["id"])
            item["can_remove"] = blocked is None
            item["remove_blocked_reason"] = blocked[1] if blocked else None
            machines.append(item)
        catalog = []
        labels = {"lab": "RetroBoot downloads", "internet": "Internet"}
        for c in sorted(self.catalog, key=lambda c: c.get("catalog") != "lab"):
            item = dict(c)
            item.setdefault("catalog", "internet")
            item.setdefault("older", False)
            item["catalog_label"] = labels[item["catalog"]]
            item["imported"] = bool(c.get("machine") and c["machine"] in self.machines)
            running = [j for j in self.jobs.values() if j.kind == "machines.import" and j.state == "running" and j.owner == c["id"]]
            item["job"] = running[0].id if running else None
            catalog.append(item)
        catalogs = [{"id": k, "label": v, "state": "ready", "error": None} for k, v in labels.items()]
        cds = [{"id": "drive:sr0", "label": "Mac OS 9.2.1 (USB CD-ROM drive)", "title": "Mac OS 9.2.1",
                "where": "USB CD-ROM drive", "kind": "drive"}]
        return {"machines": machines, "catalog": catalog, "catalog_state": "ready", "catalogs": catalogs,
                "upload_supported": True, "blank_sizes_gb": [2, 4, 8, 16, 32, 64], "cds": cds,
                "blank_kinds": self.blank_kinds(),
                "cd_drives": [{"id": "sr0", "kind": "USB CD-ROM drive", "usb": True, "product": "MOCK DVD-RW",
                               "status": "disc", "volume_name": "Mac OS 9.2.1"}]}

    def _require_extra_disk_machine(self, mid: str) -> tuple[dict, str]:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "That machine no longer exists.")
        m = self.machines[mid]
        fam = m.get("family", "powermac")
        return m, fam

    def extra_disks_json(self, mid: str) -> dict:
        m, fam = self._require_extra_disk_machine(mid)
        supported = fam in self.EXTRA_DISK_FAMILIES
        return {
            "machine": mid,
            "family": fam,
            "supported": supported,
            "max_disks": 4,
            "extra_disks": [dict(d) for d in self.extra_disks.get(mid, [])],
            "blank_sizes_gb": self.EXTRA_DISK_SIZES.get(fam, []),
        }

    def add_extra_disk(self, mid: str, body: dict) -> dict:
        m, fam = self._require_extra_disk_machine(mid)
        if fam not in self.EXTRA_DISK_FAMILIES:
            raise ApiError(409, "not-supported", f"Additional hard drives are not supported for {m.get('family_label') or fam} machines.")
        if self.applied["machine.active"] == mid and self.guest["state"] not in ("stopped", "failed"):
            raise ApiError(409, "guest-running", f"Shut down {m['name']} before changing additional hard drives.")
        disks = self.extra_disks.setdefault(mid, [])
        if len(disks) >= 4:
            raise ApiError(409, "limit-reached", "Up to 4 additional hard drives are supported per machine.")
        mode = body.get("mode")
        if mode not in ("blank", "media", "share"):
            raise ApiError(422, "invalid", "Choose blank, media, or share.", fields={"mode": "Must be blank, media, or share."})
        name = body.get("name")
        if mode == "blank":
            size_gb = body.get("size_gb")
            max_gb = self.EXTRA_DISK_MAX_GB.get(fam, 128)
            if type(size_gb) is not int or not (1 <= size_gb <= max_gb):
                raise ApiError(422, "invalid", f"Size must be between 1 and {max_gb} GB.", fields={"size_gb": f"1..{max_gb} GB."})
            if not name:
                idx = len(disks) + 1
                name = f"Extra-{idx}.img"
            size_bytes = size_gb * (1024 ** 3)
            alloc_bytes = 64 * 1024
        elif mode == "media":
            src = str(body.get("media") or "").strip()
            if not src:
                raise ApiError(422, "invalid", "Choose a media file to copy.", fields={"media": "Required."})
            name = name or Path(src).name
            size_bytes = 512 * 1024 * 1024
            alloc_bytes = 256 * 1024 * 1024
        else:
            src = str(body.get("path") or "").strip()
            if not src:
                raise ApiError(422, "invalid", "Choose a file in RetroBoot Share to copy.", fields={"path": "Required."})
            import mock_share
            sh = mock_share._share(self)
            target = (sh.dir / src.lstrip("/")).resolve()
            if sh.dir.resolve() not in target.parents or not target.is_file():
                raise ApiError(404, "not-found", f"Share file {src!r} was not found.")
            name = name or target.name
            size_bytes = max(target.stat().st_size, 1024 * 1024)
            alloc_bytes = target.stat().st_size
        name = str(name).strip()
        if "." not in name:
            name += ".img"
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,63}", name):
            raise ApiError(422, "invalid", "Use 1–64 letters, digits, spaces, or . _ ( ) -.", fields={"name": "Invalid filename."})
        ext = Path(name).suffix.lower()
        allowed_exts = (".img", ".dsk", ".raw") if mode == "blank" else (".img", ".dsk", ".raw", ".qcow2")
        if ext not in allowed_exts:
            raise ApiError(422, "invalid", f"Unsupported extension {ext or '(none)'}.", fields={"name": f"Allowed: {', '.join(allowed_exts)}"})
        if name.lower() == "disk.img" or any(d["name"].lower() == name.lower() for d in disks):
            raise ApiError(409, "conflict", f"A drive named {name} already exists on this machine.", fields={"name": "Choose a unique drive name."})
        disk = {"name": name, "bytes": size_bytes, "allocated_bytes": alloc_bytes, "format": "qcow2" if ext == ".qcow2" else "raw"}
        disks.append(disk)
        self.log("hostd", "INFO", f"machines: added extra disk {name} to {mid} ({mode})")
        return {"machine": mid, "disk": dict(disk), "extra_disks": [dict(d) for d in disks]}

    def delete_extra_disk(self, mid: str, name: str) -> dict:
        m, fam = self._require_extra_disk_machine(mid)
        if self.applied["machine.active"] == mid and self.guest["state"] not in ("stopped", "failed"):
            raise ApiError(409, "guest-running", f"Shut down {m['name']} before removing an additional hard drive.")
        disks = self.extra_disks.setdefault(mid, [])
        idx = next((i for i, d in enumerate(disks) if d["name"] == name), None)
        if idx is None:
            raise ApiError(404, "not-found", f"Extra drive {name!r} was not found.")
        disks.pop(idx)
        self.log("hostd", "INFO", f"machines: removed extra disk {name} from {mid}")
        return {"machine": mid, "deleted": name, "extra_disks": [dict(d) for d in disks]}

    def blank_kinds(self) -> list:
        """hostd's Hostd.blank_kinds: PowerPC, Windows PC, and a 68k Quadra once a ROM was added."""
        rom = any((r.get("kind") or r.get("family")) == "quadra800" for r in self.roms)
        return [{"family": "powermac", "label": "PowerPC: Mac OS 8.5–9.2.2", "available": True, "reason": None,
                 "sizes_gb": [2, 4, 8, 16, 32, 64], "default_gb": 8, "note": None},
                {"family": "winpc", "label": "Windows PC: Windows 98 / 95 / 3.11", "available": True, "reason": None,
                 "sizes_gb": [1, 2, 4, 8, 16, 32], "default_gb": 4, "note": None,
                 "guest_os_choices": [
                     {"value": "win98", "label": "Windows 98 SE"},
                     {"value": "win95", "label": "Windows 95"},
                     {"value": "win311", "label": "Windows 3.11"},
                 ]},
                {"family": "quadra800", "label": "68k Quadra: System 7.1–Mac OS 8.1", "available": rom,
                 "reason": None if rom else ("A 68k Mac needs a Quadra 800 ROM. Download or copy it here, add it on "
                                             "the web page (Storage & Media), or install a 68k Mac that comes with its ROM."),
                 "sizes_gb": [1, 2, 4], "default_gb": 2,
                 "note": "System 7.5 can use up to 2 GB of a disk; Mac OS 7.6 to 8.1 up to 4 GB."}]

    def roms_json(self) -> dict:
        have = {r.get("kind") or r.get("family"): r for r in self.roms}
        kinds = [
            {"kind": "quadra800", "family": "quadra800", "present": "quadra800" in have, "label": "Quadra 800 ROM", "models": "Quadra 610, 650 and 800", "sha256": (have.get("quadra800") or {}).get("sha256"), "size_bytes": 1 << 20, "downloadable": True, "copyright_required": True},
            {"kind": "ati-radeon-9800", "family": "powermac-g5", "present": "ati-radeon-9800" in have, "label": "ATI Radeon 9800 Mac FCode ROM", "models": "Power Mac G5 (AGP / QEMU)", "sha256": (have.get("ati-radeon-9800") or {}).get("sha256"), "size_bytes": 131072, "downloadable": True, "copyright_required": True},
            {"kind": "ati-radeon-7000", "family": "powermac-g5", "present": "ati-radeon-7000" in have, "label": "ATI Radeon 7000 Mac FCode ROM", "models": "Power Mac G5 (fallback FCode)", "sha256": (have.get("ati-radeon-7000") or {}).get("sha256"), "size_bytes": 131072, "downloadable": True, "copyright_required": True},
            {"kind": "ati-radeon-7000-pc", "family": "winpc", "present": "ati-radeon-7000-pc" in have, "label": "ATI Radeon 7000 PCI for Windows (36 KB)", "models": "Windows 95 and 98 SE", "sha256": (have.get("ati-radeon-7000-pc") or {}).get("sha256"), "size_bytes": 36 * 1024, "downloadable": True, "copyright_required": True},
            {"kind": "pippin", "family": "pippin", "present": "pippin" in have, "label": "Apple Pippin Kinka 1.3 ROM", "models": "Bandai / Apple Pippin Atmark & @WORLD", "sha256": (have.get("pippin") or {}).get("sha256"), "size_bytes": 4 << 20, "downloadable": True, "copyright_required": True},
            {"kind": "mac-128k", "family": "compact68k", "present": "mac-128k" in have, "label": "Macintosh 128K ROM (64 KB)", "models": "Macintosh 128K", "sha256": (have.get("mac-128k") or {}).get("sha256"), "size_bytes": 65536, "downloadable": True, "copyright_required": True},
            {"kind": "mac-512k", "family": "compact68k", "present": "mac-512k" in have, "label": "Macintosh 512K ROM (64 KB)", "models": "Macintosh 512K", "sha256": (have.get("mac-512k") or {}).get("sha256"), "size_bytes": 65536, "downloadable": True, "copyright_required": True},
            {"kind": "mac-plus", "family": "compact68k", "present": "mac-plus" in have, "label": "Macintosh Plus v3 ROM (128 KB)", "models": "Macintosh Plus", "sha256": (have.get("mac-plus") or {}).get("sha256"), "size_bytes": 131072, "downloadable": True, "copyright_required": True},
            {"kind": "mac-se-fdhd", "family": "compact68k", "present": "mac-se-fdhd" in have, "label": "Macintosh SE (FDHD) ROM (256 KB)", "models": "Macintosh SE (FDHD)", "sha256": (have.get("mac-se-fdhd") or {}).get("sha256"), "size_bytes": 262144, "downloadable": True, "copyright_required": True},
            {"kind": "mac-classic", "family": "compact68k", "present": "mac-classic" in have, "label": "Macintosh Classic ROM (512 KB)", "models": "Macintosh Classic", "sha256": (have.get("mac-classic") or {}).get("sha256"), "size_bytes": 524288, "downloadable": True, "copyright_required": True},
            {"kind": "pmac-7500", "family": "oldworld-ppc", "present": "pmac-7500" in have, "label": "Power Mac 7500/8500/9500 v2 ROM (4 MB)", "models": "Power Macintosh 7200, 7500, 8500 and 9500", "sha256": (have.get("pmac-7500") or {}).get("sha256"), "size_bytes": 4 << 20, "downloadable": True, "copyright_required": True},
            {"kind": "pmac-g3-beige", "family": "oldworld-ppc", "present": "pmac-g3-beige" in have, "label": "Power Mac G3 Beige v3 ROM (4 MB)", "models": "Power Macintosh G3 (Beige)", "sha256": (have.get("pmac-g3-beige") or {}).get("sha256"), "size_bytes": 4 << 20, "downloadable": True, "copyright_required": True},
        ]
        return {"roms": list(self.roms), "kinds": kinds, "emulator_68k": True, "emulator_compact68k": True,
                "emulator_oldworld": True, "emulator_g5": True, "emulator_pippin": True,
                "accepted": [{"label": "Quadra 800 ROM", "models": "Quadra 610, 650 and 800"},
                             {"label": "ATI Radeon 9800 Mac FCode ROM", "models": "Power Mac G5"},
                             {"label": "Apple Pippin Kinka 1.3 ROM", "models": "Apple / Bandai Pippin"}]}

    def download_rom(self, body: dict) -> Job:
        kind = str(body.get("kind") or "")
        labels = {
            "quadra800": "Quadra 800 ROM",
            "ati-radeon-9800": "ATI Radeon 9800 Mac FCode ROM",
            "ati-radeon-7000": "ATI Radeon 7000 Mac FCode ROM",
            "ati-radeon-7000-pc": "ATI Radeon 7000 PCI for Windows (36 KB)",
            "pippin": "Apple Pippin Kinka 1.3 ROM",
            "mac-128k": "Macintosh 128K ROM (64 KB)",
            "mac-512k": "Macintosh 512K ROM (64 KB)",
            "mac-plus": "Macintosh Plus v3 ROM (128 KB)",
            "mac-se-fdhd": "Macintosh SE (FDHD) ROM (256 KB)",
            "mac-classic": "Macintosh Classic ROM (512 KB)",
            "pmac-7500": "Power Mac 7500/8500/9500 v2 ROM (4 MB)",
            "pmac-g3-beige": "Power Mac G3 Beige v3 ROM (4 MB)",
        }
        if kind not in labels:
            raise ApiError(422, "invalid-request", "Unsupported ROM kind.", fields={"kind": "Choose a supported ROM kind."})
        if body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        fam = (
            "quadra800" if kind == "quadra800"
            else "pippin" if kind == "pippin"
            else "compact68k" if kind.startswith("mac-")
            else "oldworld-ppc" if kind.startswith("pmac-")
            else "winpc" if kind == "ati-radeon-7000-pc"
            else "powermac-g5"
        )
        sizes = {
            "quadra800": 1 << 20, "ati-radeon-9800": 131072, "ati-radeon-7000": 131072, "pippin": 4 << 20,
            "ati-radeon-7000-pc": 36 * 1024,
            "mac-128k": 65536, "mac-512k": 65536, "mac-plus": 131072, "mac-se-fdhd": 262144, "mac-classic": 524288,
            "pmac-7500": 4 << 20, "pmac-g3-beige": 4 << 20,
        }
        size = sizes[kind]

        def save(job):
            self.roms = [r for r in self.roms if r.get("kind") != kind]
            self.roms.append({"kind": kind, "family": fam, "label": labels[kind], "sha256": "e" * 64, "bytes": size})

        job = Job("roms.download", [(0.2, f"Downloading {labels[kind]}…", None), (0.2, "Verifying SHA-256 checksum…", save)],
                  lambda j: j.succeed(f"{labels[kind]} downloaded and verified.", {"kind": kind}), owner=kind)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def switch_family(self, mid: str, body: dict) -> dict:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "Machine not found.")
        fam = body.get("family")
        if fam not in ("powermac", "powermac-g5"):
            raise ApiError(422, "invalid-request", "Family must be powermac or powermac-g5.")
        m = self.machines[mid]
        m["family"] = fam
        m["family_label"] = "Power Mac G5" if fam == "powermac-g5" else "PowerPC"
        m["cpu_label"] = "PowerPC 970FX (G5)" if fam == "powermac-g5" else "PowerPC G4 (7400)"
        return {"machine": dict(m), "settings": dict(self.desired)}

    def create_pippin(self, body: dict) -> dict:
        mid = "pippin0"
        m = {
            "id": mid,
            "name": str(body.get("name") or "Apple Pippin"),
            "system": "Pippin System 7.5.2 (Taos)",
            "guest_os": "pippin",
            "cpu_label": "PowerPC 603 (66 MHz)",
            "disk_bytes": 512 * 1024 ** 2,
            "disk_used_bytes": 64 * 1024 ** 2,
            "created_at": iso(now()),
            "source": "pippin-wizard",
            "family": "pippin",
            "family_label": "Apple Pippin",
        }
        self.machines[mid] = m
        self.desired["pippin.ram_mb"] = body.get("ram_mb", 13)
        self.desired["pippin.video_out"] = body.get("video_out", "ntsc")
        self.desired["pippin.boot_mode"] = body.get("boot_mode", "chooser")
        if body.get("activate"):
            self.desired["machine.active"] = mid
            self.applied["machine.active"] = mid
        return {"machine": dict(m)}

    def pippin_games_json(self) -> dict:
        rom_ok = any((r.get("kind") == "pippin" or r.get("family") == "pippin") for r in self.roms)
        return {
            "catalog": list(self.pippin_catalog),
            "catalog_error": None,
            "installed": list(self.pippin_installed),
            "rom": {"present": rom_ok, "label": "Apple Pippin Kinka 1.3 ROM", "sha256": "e" * 64 if rom_ok else None, "size_bytes": 1 << 20},
            "usb_discs": [{"id": "usb-marathon", "name": "Super_Marathon.iso", "label": "Super Marathon (USB)", "size_bytes": 380 * 1024 * 1024, "path": "/mnt/usb/sdb1/Super_Marathon.iso", "drive": "KIDS USB"}],
            "emulator_pippin": True,
        }

    def pippin_download_games(self, body: dict) -> Job:
        ids = body.get("ids") or []
        if body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        if not ids:
            raise ApiError(422, "invalid-request", "Select at least one Pippin game.")

        def finish(job):
            for gid in ids:
                cat = next((c for c in self.pippin_catalog if c["id"] == gid), None)
                if cat:
                    cat["installed"] = True
                    if not any(g["id"] == gid for g in self.pippin_installed):
                        self.pippin_installed.append({"id": gid, "title": cat["title"], "file_name": cat["file_name"], "size_bytes": cat["archive_bytes"], "active": False})

        job = Job("pippin.download", [(0.2, "Downloading Pippin disc from Archive.org…", None), (0.2, "Verifying SHA-1 checksum & extracting ISO…", finish)],
                  lambda j: j.succeed("Pippin game(s) installed.", {"ids": ids}), owner=",".join(ids))
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def pippin_play(self, gid: str) -> Job:
        for g in self.pippin_installed:
            g["active"] = (g["id"] == gid)
        self.desired["pippin.active_disc"] = gid
        self.applied["pippin.active_disc"] = gid
        job = Job("pippin.play", [(0.15, f"Launching {gid}…", None)], lambda j: j.succeed(f"Now playing {gid}.", {"id": gid}), owner=gid)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def blank_machine(self, body: dict) -> dict:
        """POST /api/v1/machines/blank (hostd's create_blank_machine)."""
        name = " ".join(str(body.get("name") or "").split())[:63]
        size = body.get("size_gb")
        family = body.get("family", "powermac")
        if not name:
            raise ApiError(422, "invalid", "Type a name for the new Mac.")
        kind = next((k for k in self.blank_kinds() if k["family"] == family), None)
        if kind is None:
            raise ApiError(422, "invalid", "Choose the kind of Mac.")
        if not kind["available"]:
            raise ApiError(422, "invalid", kind["reason"])
        if size not in kind["sizes_gb"]:
            raise ApiError(422, "invalid", "Choose one of the disk sizes.")
        gos = body.get("guest_os")
        mid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or ("winpc" if family == "winpc" else "mac")
        base, n = mid, 2
        while mid in self.machines:
            mid, n = f"{base}-{n}", n + 1
        flabel = "Windows PC" if family == "winpc" else "68k" if family == "quadra800" else "PowerPC"
        self.machines[mid] = {"id": mid, "name": name, "system": None, "guest_os": gos,
                              "cpu_label": "Pentium II (400 MHz)" if family == "winpc" else None,
                              "disk_bytes": size * 1024 ** 3,
                              "disk_used_bytes": 0, "created_at": iso(now()), "source": {"type": "blank"},
                              "blank": True, "startup_volume": "empty", "family": family,
                              "family_label": flabel}
        return {"machine": dict(self.machines[mid])}

    def start_cd(self, mid: str, body: dict) -> Job:
        """POST /api/v1/machines/{id}/start-cd (hostd's guest.cd-start job)."""
        if mid not in self.machines:
            raise ApiError(404, "not-found", "That machine isn't installed on this RetroBoot.")
        name = self.machines[mid]["name"]

        def switch(job):
            self.desired["machine.active"] = self.applied["machine.active"] = mid
        job = Job("guest.cd-start", [(0.5, "Restarting Mac OS from the CD…", switch)],
                  lambda j: j.succeed(f"{name} started up from the CD.", {"machine": mid}), owner=mid)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def import_machine(self, body: dict) -> tuple[Job, bool]:
        cid = body.get("catalog_id")
        entry = next((c for c in self.catalog if c["id"] == cid), None)
        if entry is None:
            raise ApiError(422, "invalid-request", "Choose a catalog entry to import.", fields={"catalog_id": "Unknown catalog entry."})
        if entry.get("machine") and entry["machine"] in self.machines:
            raise ApiError(409, "already-imported", f"{entry['name']} is already on this RetroBoot.")
        if entry.get("machine_family") == "winpc" and body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        for j in self.jobs.values():
            if j.kind == "machines.import" and j.state == "running" and j.owner == cid:
                return j, False
        total = entry["download_bytes"]
        steps = []
        n = 8
        for i in range(n):
            done_mb = total * (i + 1) / n / 1e6
            steps.append((0.75, f"Downloading {done_mb:.0f} of {total / 1e6:.0f} MB", None))
        steps.append((1.2, "Verifying SHA-256 checksum", None))
        steps.append((1.6, "Expanding the disk image", None))

        def register(job):
            if entry.get("machine_family") == "winpc":
                mid = re.sub(r"[^a-z0-9]+", "", str(entry.get("guest_os") or cid).lower())[:20] or "winpc"
                while mid in self.machines:
                    mid = mid + "2"
                used = int(0.8 * 1024 ** 3)
                self.machines[mid] = {
                    "id": mid,
                    "name": entry["name"],
                    "system": entry["name"],
                    "guest_os": entry.get("guest_os") or "win98",
                    "cpu_label": "Pentium II (400 MHz)",
                    "family": "winpc",
                    "family_label": "Windows PC",
                    "disk_bytes": entry["disk_bytes"],
                    "disk_used_bytes": used,
                    "created_at": iso(now()),
                    "source": f"catalog:{cid}",
                }
                self.checkpoints[mid] = [{"id": "cp-" + datetime.now().strftime("%Y%m%d-%H%M%S"), "label": "Fresh Install", "kind": "fresh", "created_at": iso(now()), "size_bytes": used, "clean": True}]
                entry["machine"] = mid
                entry["partial_bytes"] = 0
                entry["partial_complete"] = True
                self.log("hostd", "INFO", f"machines: imported {cid} as {mid} (sha256 verified)")
                return
            mid = "os922"
            used = int(0.9 * 1024 ** 3)
            self.machines[mid] = {"id": mid, "name": "Mac OS 9.2.2", "system": "Mac OS 9.2.2 (clean)", "cpu_label": "PowerPC G4 (7400)", "disk_bytes": entry["disk_bytes"], "disk_used_bytes": used, "created_at": iso(now()), "source": f"catalog:{cid}"}
            self.checkpoints[mid] = [{"id": "cp-" + datetime.now().strftime("%Y%m%d-%H%M%S"), "label": "Fresh Install", "kind": "fresh", "created_at": iso(now()), "size_bytes": used, "clean": True}]
            entry["machine"] = mid
            entry["partial_bytes"] = 0
            entry["partial_complete"] = True
            self.log("hostd", "INFO", f"machines: imported {cid} as {mid} (sha256 verified)")

        steps.append((0.6, "Registering the machine", register))

        def fin(job):
            job.succeed(f"{entry['name']} is ready. Choose it as the startup machine to use it.", {"machine": entry["machine"]})

        job = Job("machines.import", steps, fin, owner=cid)
        self.jobs[job.id] = job
        job.tick(now())
        return job, True

    def import_upload(self, name: str, nbytes: int, gzip_magic: bool) -> Job:
        """application/gzip upload (hostd's machines.import "upload" source): a new machine, never a replacement."""
        if not gzip_magic:
            raise ApiError(422, "unsafe_archive", "The archive is not a valid machine package.")
        name = (name or "Uploaded Mac")[:100]
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "mac-os"
        mid, n = base, 2
        while mid in self.machines:
            mid, n = f"{base}-{n}", n + 1
        steps = [(0.8, "Installing disk.img…", None), (0.8, "Installing disk.img…", None), (0.6, "Preparing Mac OS…", None)]

        def register(job):
            used = max(nbytes * 2, 400 * 1024 ** 2)
            self.machines[mid] = {"id": mid, "name": name, "system": None, "cpu_label": "PowerPC G4 (7400)", "disk_bytes": 34359738368, "disk_used_bytes": used, "created_at": iso(now()), "source": "upload"}
            self.checkpoints[mid] = [{"id": "cp-" + datetime.now().strftime("%Y%m%d-%H%M%S"), "label": "Fresh Install", "kind": "fresh", "created_at": iso(now()), "size_bytes": used, "clean": True}]
            self.log("hostd", "INFO", f"machines: imported an upload ({nbytes} bytes) as {mid}")

        steps.append((0.3, "Registering the machine", register))

        def fin(job):
            job.succeed(f"{name} is installed.", {"machine": mid, "prep": "prepared"})

        job = Job("machines.import", steps, fin, owner=f"upload:{mid}")
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def _remove_blocked(self, mid: str):
        """hostd's Hostd.remove_blocked: (code, reason) or None."""
        running = self.guest["state"] not in ("stopped", "failed")
        if running and mid == self.applied["machine.active"]:
            return ("guest-running", "Shut down this machine and choose another startup disk before removing it.")
        if mid == self.applied["machine.active"]:
            return ("machine-active", "This is the startup machine. Choose another machine in Machine & Startup "
                                      "before you remove it.")
        if mid == self.desired["machine.active"]:
            return ("machine-active", "This machine is chosen to start next. Choose another machine before you "
                                      "remove it.")
        if len(self.machines) <= 1:
            return ("last-machine", "This is the only Mac on this RetroBoot. Install another before you remove it.")
        return None

    def remove_machine(self, mid: str) -> tuple[Job, bool]:
        """DELETE /api/v1/machines/{id} (hostd's machines.remove job)."""
        if mid not in self.machines:
            raise ApiError(404, "not-found", "That machine isn't installed on this RetroBoot.")
        if entry.get("machine_family") == "winpc" and body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        for j in self.jobs.values():
            if j.kind == "machines.remove" and j.state == "running" and j.owner == mid:
                return j, False
        busy = [j for j in self.jobs.values() if j.state == "running" and
                (j.kind.startswith("checkpoint.") or j.kind.startswith("machines.") or j.kind.startswith("guest."))]
        if busy:
            raise ApiError(409, "busy", "RetroBoot is busy with another operation. Try again when it finishes.",
                           job=busy[0].to_json())
        blocked = self._remove_blocked(mid)
        if blocked:
            raise ApiError(409, blocked[0], blocked[1], blocked_reason=blocked[1])
        name = self.machines[mid]["name"]
        n = len(self.checkpoints.get(mid, []))

        def drop(job):
            m = self.machines.pop(mid, None)
            self.checkpoints.pop(mid, None)
            for c in self.catalog:
                if c.get("machine") == mid:
                    c["machine"] = None
            self.log("hostd", "INFO", f"lifecycle: machine_removed machine={mid} checkpoints={n}")
            job.result = {"machine": mid, "name": name, "checkpoints": n,
                          "allocated_bytes": (m or {}).get("disk_used_bytes", 0)}

        job = Job("machines.remove", [(0.4, f"Removing {name}…", None),
                                      (1.2, f"Deleting {name}’s disk and checkpoints…", drop)],
                  lambda j: j.succeed(f"{name} was removed.", j.result), owner=mid)
        self.jobs[job.id] = job
        job.tick(now())
        return job, True

    def _checkpoint_blocked(self, mid: str) -> str | None:
        if mid == self.applied["machine.active"] and self.guest["state"] not in ("stopped", "failed"):
            return "This machine is running. Shut it down cleanly before saving or restoring a checkpoint."
        if mid == self.applied["machine.active"] and self.guest["state"] == "failed":
            return "This machine didn't shut down cleanly last time. Start it and shut it down normally first."
        busy = [j for j in self.jobs.values() if j.kind.startswith("checkpoint.") and j.state == "running"]
        if busy:
            return "Another checkpoint job is running."
        return None

    def checkpoints_json(self, mid: str) -> dict:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "No such machine.")
        reason = self._checkpoint_blocked(mid)
        return {"machine": mid, "checkpoints": self.checkpoints.get(mid, []), "can_create": reason is None, "can_restore": reason is None, "blocked_reason": reason}

    def create_checkpoint(self, mid: str, body: dict) -> Job:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "No such machine.")
        reason = self._checkpoint_blocked(mid)
        if reason:
            raise ApiError(409, "guest-running", reason)
        label = (body.get("label") or "").strip()[:60] or "Checkpoint"

        def make(job):
            cp = {"id": "cp-" + datetime.now().strftime("%Y%m%d-%H%M%S"), "label": label, "created_at": iso(now()), "size_bytes": self.machines[mid]["disk_used_bytes"], "clean": True}
            self.checkpoints[mid].insert(0, cp)
            job.result = {"checkpoint": cp["id"]}

        job = Job("checkpoint.create", [(1.0, "Verifying the last shut down was clean", None), (1.5, "Copying the disk (reflink)", None), (0.4, "Recording the checkpoint", make)],
                  lambda j: j.succeed(f"Checkpoint “{label}” created.", j.result), owner=mid)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def reset_fresh(self, mid: str) -> Job:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "No such machine.")
        cps = self.checkpoints.get(mid, [])
        cp = next((c for c in cps if c.get("kind") == "fresh" or c.get("label") == "Fresh Install"), None)
        if cp is None:
            raise ApiError(404, "not-found", "No Fresh Install checkpoint is available for this machine.")
        return self.restore_checkpoint(mid, cp["id"])

    def restore_checkpoint(self, mid: str, cpid: str) -> Job:
        if mid not in self.machines:
            raise ApiError(404, "not-found", "No such machine.")
        cp = next((c for c in self.checkpoints.get(mid, []) if c["id"] == cpid), None)
        if cp is None:
            raise ApiError(404, "not-found", "No such checkpoint.")
        reason = self._checkpoint_blocked(mid)
        if reason:
            raise ApiError(409, "guest-running", reason)
        job = Job("checkpoint.restore", [(1.0, "Checking the machine is shut down", None), (2.0, f"Restoring “{cp['label']}”", None), (0.5, "Verifying the restored disk", lambda j: self.log("hostd", "INFO", f"checkpoints: restored {mid}/{cpid}"))],
                  lambda j: j.succeed(f"{self.machines[mid]['name']} was restored to “{cp['label']}”.", {"checkpoint": cpid}), owner=mid)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    # -- network -----------------------------------------------------------

    def network_json(self) -> dict:
        hostname = self.applied["management.hostname"]
        ifaces = [
            {"name": "eth0", "kind": "ethernet", "label": "Ethernet", "state": "connected", "addresses": ["192.168.1.40/24", "fe80::5054:ff:fe12:3456/64"], "gateway": "192.168.1.1", "dns": ["192.168.1.1"], "mac": "52:54:00:12:34:56", "management": True},
        ]
        wifi: dict = {"available": self.caps["wifi"]}
        if self.caps["wifi"]:
            w = self.wifi
            ifaces.append({"name": "wlan0", "kind": "wifi", "label": "Wi-Fi", "state": w["state"] if w["radio"] else "off", "ssid": w["ssid"] if w["state"] == "connected" else None, "addresses": ["192.168.7.23/24"] if w["state"] == "connected" else [], "gateway": "192.168.7.1" if w["state"] == "connected" else None, "mac": "a4:c3:f0:11:22:33", "management": True})
            wifi.update({"radio": w["radio"], "state": w["state"], "ssid": w["ssid"] if w["state"] == "connected" else None, "networks": w["networks"], "profiles": w["profiles"], "scanned_at": iso(w["scanned_at"])})
        else:
            wifi["reason"] = "This RetroBoot has no supported Wi-Fi adapter. Wi-Fi is planned for laptop hardware with a qualified adapter."
        return {
            "host": {"state": "connected", "primary": "eth0", "hostname": hostname, "mdns": f"{hostname}.local", "internet": True},
            "interfaces": ifaces,
            "wifi": wifi,
            "guest": {"mode": self.applied["network.guest"], "state": "up" if self.applied["network.guest"] == "nat" and self.guest["state"] == "running" else "down", "address": "10.0.2.15" if self.applied["network.guest"] == "nat" else None, "adapter": "AMD PCnet" if self.ui_theme() == "win98" else "Ethernet (Sungem)", "port_forwards": list(self.applied.get("network.port_forwards") or [])},
            "management": {"urls": [f"https://{hostname}.local/", "https://192.168.1.40/"], "interfaces": ["eth0"] + (["wlan0"] if self.caps["wifi"] else [])},
            "web_proxy": self.web_proxy_json(),
        }

    def _need_wifi(self):
        if not self.caps["wifi"]:
            raise ApiError(409, "capability-missing", "Wi-Fi isn't available on this RetroBoot (no supported adapter).")

    def wifi_scan(self) -> Job:
        self._need_wifi()
        if entry.get("machine_family") == "winpc" and body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        for j in self.jobs.values():
            if j.kind == "wifi.scan" and j.state == "running":
                return j

        def fin(job):
            self.wifi["scanned_at"] = now()
            for n in self.wifi["networks"]:
                n["signal"] = max(5, min(99, n["signal"] + secrets.randbelow(11) - 5))
            job.succeed(f"Found {len(self.wifi['networks'])} networks.", {"networks": self.wifi["networks"]})

        job = Job("wifi.scan", [(2.2, "Scanning for Wi-Fi networks", None)], fin, determinate=False)
        self.jobs[job.id] = job
        return job

    def wifi_connect(self, body: dict) -> Job:
        self._need_wifi()
        ssid = (body.get("ssid") or "").strip()
        password = body.get("password")
        net = next((n for n in self.wifi["networks"] if n["ssid"] == ssid), None)
        if not ssid:
            raise ApiError(422, "invalid-request", "Choose a network.", fields={"ssid": "Choose a network."})
        known = any(p["ssid"] == ssid for p in self.wifi["profiles"])
        secured = (net or {}).get("security", "wpa2") != "open"
        if secured and not known and not password:
            raise ApiError(422, "invalid-request", "Enter the network password.", fields={"password": f"Enter the password for “{ssid}”."})
        if password is not None and secured and len(password) < 8:
            raise ApiError(422, "invalid-request", "WPA passwords are at least 8 characters.", fields={"password": "WPA passwords are at least 8 characters."})

        def associate(job):
            self.wifi["state"] = "connecting"

        def fin(job):
            if password == "wrongpassword":
                self.wifi["state"] = "disconnected"
                for n in self.wifi["networks"]:
                    n["active"] = False
                job.fail("auth-failed", f"Couldn't join “{ssid}”: the password was not accepted.")
                return
            self.wifi["state"] = "connected"
            self.wifi["ssid"] = ssid
            for n in self.wifi["networks"]:
                n["active"] = n["ssid"] == ssid
                if n["ssid"] == ssid:
                    n["known"] = True
            if not known:
                self.wifi["profiles"].append({"id": "wp-" + secrets.token_hex(3), "ssid": ssid, "security": (net or {}).get("security", "wpa2"), "autoconnect": True})
            self.log("hostd", "INFO", f"network: joined wifi ssid=<redacted:{len(ssid)}> profile saved")
            job.succeed(f"Connected to “{ssid}”.")

        job = Job("wifi.connect", [(0.8, f"Joining “{ssid}”", associate), (1.6, "Getting an address", None)], fin, determinate=False)
        self.jobs[job.id] = job
        job.tick(now())
        return job

    def wifi_forget(self, body: dict) -> dict:
        self._need_wifi()
        pid = body.get("id")
        prof = next((p for p in self.wifi["profiles"] if p["id"] == pid or p["ssid"] == body.get("ssid")), None)
        if prof is None:
            raise ApiError(404, "not-found", "That saved network no longer exists.")
        self.wifi["profiles"].remove(prof)
        for n in self.wifi["networks"]:
            if n["ssid"] == prof["ssid"]:
                n["known"] = False
                if n["active"]:
                    n["active"] = False
                    self.wifi["state"] = "disconnected"
        return {"forgotten": prof["id"]}

    # -- printers ----------------------------------------------------------

    def _virtual_printer_json(self) -> dict:
        enabled = bool(self.applied.get("printer.enabled", True))
        return {
            "enabled": enabled,
            "running": enabled,
            "lpd_port": 515,
            "ipp_port": 631,
            "raw_port": 9100,
            "jobs": len(self.print_jobs),
            "guest_ip": "10.0.2.2",
            "queue": "retroboot",
            "target": self.applied.get("printer.target", "pdf"),
            "keep_pdf": bool(self.applied.get("printer.keep_pdf", False)),
            "mac_auto_setup": bool(self.applied.get("printer.mac_auto_setup", True)),
        }

    def printers_json(self) -> dict:
        target = self.applied.get("printer.target", "pdf")
        printers = [dict(p, is_target=(target == f"cups:{p['name']}")) for p in self.printers]
        return {
            "cups_available": self.cups_available,
            "cups_reason": None if self.cups_available else "CUPS is not installed on this RetroBoot.",
            "virtual": self._virtual_printer_json(),
            "printers": printers,
            "jobs": list(self.print_jobs),
        }

    def printers_discover(self) -> dict:
        if not self.cups_available:
            raise ApiError(409, "cups-unavailable", "CUPS is not installed on this RetroBoot.")
        existing_uris = {p["uri"] for p in self.printers}
        existing_names = {p["name"] for p in self.printers}
        out = []
        for d in self.discovered_printers:
            qname = re.sub(r"[^A-Za-z0-9_-]+", "_", d["name"]).strip("_")
            out.append(dict(d, already_added=(d["uri"] in existing_uris or qname in existing_names)))
        return {"printers": out}

    def add_printer(self, body: dict) -> dict:
        if not self.cups_available:
            raise ApiError(409, "cups-unavailable", "CUPS is not installed on this RetroBoot.")
        uri = str(body.get("uri") or "").strip()
        host = str(body.get("host") or "").strip()
        proto = str(body.get("protocol") or "ipp").strip().lower()
        port = body.get("port")
        path = str(body.get("path") or "").strip()
        if not uri:
            if not host:
                raise ApiError(422, "invalid-request", "Enter a printer URI or IP address/hostname.",
                               fields={"host": "Enter an IP address, hostname, or URI."})
            if proto == "socket":
                p = int(port) if port else 9100
                uri = f"socket://{host}:{p}"
            elif proto == "lpd":
                p = int(port) if port else 515
                q = path.lstrip("/") or "auto"
                uri = f"lpd://{host}:{p}/{q}"
            else:
                scheme = "ipps" if proto == "ipps" else "ipp"
                p = int(port) if port else 631
                sub = path if path.startswith("/") else f"/{path}" if path else "/ipp/print"
                uri = f"{scheme}://{host}:{p}{sub}"
        raw_name = str(body.get("name") or "").strip() or host or "Printer"
        qname = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_name).strip("_")[:64] or "Printer"
        base, n = qname, 2
        while any(p["name"] == qname for p in self.printers):
            qname, n = f"{base}_{n}", n + 1
        desc = str(body.get("description") or raw_name).strip()
        loc = str(body.get("location") or "").strip()
        hostname = self.applied.get("management.hostname", "retroboot")
        printer = {
            "name": qname,
            "description": desc,
            "location": loc,
            "uri": uri,
            "state": "idle",
            "state_message": "Ready",
            "accepting": True,
            "lpd_queue": qname,
            "ipp_url": f"ipp://{hostname}.local:631/printers/{qname}",
        }
        self.printers.append(printer)
        if body.get("set_as_target"):
            target = f"cups:{qname}"
            self.desired["printer.target"] = self.applied["printer.target"] = target
            self.revision += 1
        target = self.applied.get("printer.target", "pdf")
        return {"printer": dict(printer, is_target=(target == f"cups:{qname}")), "target": target}

    def remove_printer(self, name: str) -> dict:
        hit = next((p for p in self.printers if p["name"] == name), None)
        if not hit:
            raise ApiError(404, "not-found", f"Printer “{name}” was not found.")
        self.printers.remove(hit)
        if self.applied.get("printer.target") == f"cups:{name}":
            self.desired["printer.target"] = self.applied["printer.target"] = "pdf"
            self.revision += 1
        return {"removed": name, "target": self.applied.get("printer.target", "pdf")}

    def set_printer_enabled(self, body: dict) -> dict:
        enabled = bool(body.get("enabled"))
        self.desired["printer.enabled"] = self.applied["printer.enabled"] = enabled
        self.revision += 1
        return {"enabled": enabled, "virtual": self._virtual_printer_json()}

    def set_printer_target(self, body: dict) -> dict:
        target = str(body.get("target") or "").strip()
        if target != "pdf":
            if not target.startswith("cups:"):
                raise ApiError(422, "invalid-request", "Target must be 'pdf' or 'cups:<name>'.",
                               fields={"target": "Choose PDF or a configured printer."})
            qname = target[5:]
            if not any(p["name"] == qname for p in self.printers):
                raise ApiError(404, "not-found", f"Printer “{qname}” was not found.")
        self.desired["printer.target"] = self.applied["printer.target"] = target
        self.revision += 1
        return {"target": target, "virtual": self._virtual_printer_json()}

    def test_printer(self, name: str) -> dict:
        self._print_seq += 1
        jid = f"pj-test-{self._print_seq}"
        if name == "pdf":
            import mock_share
            sh = mock_share._share(self)
            fname = f"RetroBoot Test Page {self._print_seq}.pdf"
            rel = f"Printed PDFs/{fname}"
            (sh.dir / "Printed PDFs").mkdir(parents=True, exist_ok=True)
            mock_share._put(sh.dir, rel, mock_share._TINY_PDF, b"PDF ", b"CARO")
            self.printed_pdf = {"seq": self._print_seq, "path": rel, "name": fname, "at": iso(now()), "timestamp": int(now())}
            job = {
                "id": jid,
                "timestamp": iso(now()),
                "job": "RetroBoot Test Page",
                "source": "test",
                "queue": "retroboot",
                "destination": "pdf",
                "destination_label": "Save as PDF (RetroBoot Share)",
                "status": "completed",
                "bytes": len(mock_share._TINY_PDF),
                "path": rel,
                "cups_job_id": None,
                "error": None,
            }
        else:
            p = next((x for x in self.printers if x["name"] == name), None)
            if not p:
                raise ApiError(404, "not-found", f"Printer “{name}” was not found.")
            job = {
                "id": jid,
                "timestamp": iso(now()),
                "job": "RetroBoot Test Page",
                "source": "test",
                "queue": name,
                "destination": f"cups:{name}",
                "destination_label": p.get("description") or name,
                "status": "completed",
                "bytes": 4096,
                "path": None,
                "cups_job_id": 100 + self._print_seq,
                "error": None,
            }
        self.print_jobs.insert(0, job)
        return {"ok": True, "job": job, "printer": name}

    def cancel_print_job(self, job_id: str) -> dict:
        job = next((j for j in self.print_jobs if j["id"] == job_id), None)
        if not job:
            raise ApiError(404, "not-found", "Print job not found.")
        job["status"] = "canceled"
        return {"canceled": True}

    # -- diagnostics -------------------------------------------------------

    def logs_json(self, source: str, lines: int) -> dict:
        if source not in self.logs:
            raise ApiError(422, "invalid-request", "Unknown log source.", fields={"source": "Choose hostd, guest, presenter or kernel."})
        lines = max(1, min(5000, lines))
        if source == "guest" and self.guest["state"] == "running" and not self.guest["hung"] and secrets.randbelow(3) == 0:
            self.log("guest", "INFO", f"heartbeat ticks={int(now()) % 100000}")
        return {"source": source, "sources": list(self.logs), "lines": self.logs[source][-lines:], "truncated": len(self.logs[source]) > lines}

    def bundle(self) -> Job:
        if entry.get("machine_family") == "winpc" and body.get("copyright_accepted") is not True:
            raise ApiError(422, "copyright-required", "Confirm the Copyright & Software License Notice first.")
        for j in self.jobs.values():
            if j.kind == "diagnostics.bundle" and j.state == "running":
                return j
        bid = "ev-" + datetime.now().strftime("%Y%m%d-%H%M%S")

        def build(job):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                def add(name, data: bytes):
                    info = tarfile.TarInfo(f"{bid}/{name}")
                    info.size = len(data)
                    info.mtime = int(now())
                    tar.addfile(info, io.BytesIO(data))
                add("manifest.json", json.dumps({"id": bid, "created_at": iso(now()), "source": "mock", "redacted": True}, indent=2).encode())
                add("status.json", json.dumps(self.status_json(), indent=2).encode())
                s = self.settings_json()
                add("settings.json", json.dumps({k: s[k] for k in ("revision", "applied_revision", "desired", "applied", "pending", "known_good")}, indent=2).encode())
                for src, lines in self.logs.items():
                    add(f"logs/{src}.log", ("\n".join(lines) + "\n").encode())
                try:
                    add("screens/composed.png", self.screenshot("composed"))
                    add("screens/guest.png", self.screenshot("guest"))
                except ApiError:
                    pass
            self.bundles[bid] = buf.getvalue()
            self.log("hostd", "INFO", f"diagnostics: evidence bundle {bid} ({len(self.bundles[bid])} bytes)")

        def fin(job):
            data = self.bundles[bid]
            job.succeed("Evidence bundle ready.", {"id": bid, "filename": f"retroboot-{bid}.tar.gz", "size_bytes": len(data), "download": f"/api/v1/diagnostics/bundle/{bid}"})

        job = Job("diagnostics.bundle", [(0.8, "Collecting logs", None), (0.8, "Capturing screenshots", None), (0.6, "Recording versions and settings (credentials removed)", None), (0.5, "Compressing", build)], fin)
        self.jobs[job.id] = job
        job.tick(now())
        return job


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

STATIC_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}

MOCK_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RetroBoot mock controls</title><style>body{{font:15px system-ui;margin:24px;max-width:720px;background:#eee}}h1{{font-size:20px}}
form{{display:inline}}button{{font:inherit;margin:4px 4px 4px 0;padding:6px 10px}}section{{background:#fff;border:1px solid #999;padding:12px 16px;margin:12px 0}}
code{{background:#f4f4f4;padding:1px 4px}}</style></head><body><h1>RetroBoot mock controls</h1>
<p>Development only. These endpoints don't exist on a real RetroBoot. Open the client at <a href="/">/</a>.</p>
<section><h2>Pairing</h2><p>Current code: <code>{code}</code> (expires in {expires}s)</p>
{actions_pair}</section>
<section><h2>Guest</h2><p>State: <code>{state}</code>, hung: <code>{hung}</code></p>{actions_guest}</section>
<section><h2>Settings</h2><p>Revision <code>{revision}</code>, pending <code>{pending}</code>, confirm <code>{confirm}</code></p>{actions_settings}</section>
<section><h2>Capabilities</h2><p>{caps}</p>{actions_caps}</section>
<section><h2>Connectivity</h2>{actions_net}</section>
</body></html>"""


def mock_buttons(actions):
    return "".join(f'<form method="post" action="/__mock/action"><input type="hidden" name="do" value="{a}"><button>{label}</button></form>' for a, label in actions)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "RetroBootMock/0.2"
    protocol_version = "HTTP/1.1"
    mock: Mock = None  # type: ignore

    def log_message(self, fmt, *args):
        if self.mock.args.quiet:
            return
        path = self.path.split("?")[0]
        if path.startswith("/api/v1/jobs/") or path in ("/api/v1/status", "/api/v1/screen.png"):
            return
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    # -- plumbing ------------------------------------------------------------

    def _cookie_token(self) -> str | None:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not extra or "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        merged = dict(STATIC_HEADERS)
        for k, v in (extra or {}).items():
            merged[k] = v
        for k, v in merged.items():
            if isinstance(v, list):
                for item in v:
                    self.send_header(k, item)
            else:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra: dict | None = None):
        self._send(status, json.dumps(obj).encode(), "application/json; charset=utf-8", extra)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n == 0:
            return {}
        if n > 1 << 20:
            raise ApiError(413, "too-large", "Request too large.")
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode() or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "bad-json", "The request body isn't valid JSON.")
        if not isinstance(data, dict):
            raise ApiError(400, "bad-json", "Send a JSON object.")
        return data

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method: str):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        query = dict(urllib.parse.parse_qsl(url.query))
        m = self.mock
        try:
            if path.startswith("/__mock"):
                return self._mock_route(method, path, query)
            if path.startswith(("/api/v1/share/", "/api/v1/files/")) or (path == "/api/v1/media" and method == "POST"):
                import mock_share     # Files page: hostd's own share service on a scratch folder
                return mock_share.handle(self, method, path, query)
            if path.startswith("/api/"):
                if now() < m.offline_until:
                    # Simulate an unreachable device: drop the connection without a response.
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                if m.args.latency:
                    time.sleep(m.args.latency / 1000)
                with m.lock:
                    m.tick()
                    return self._api(method, path, query)
            if method != "GET":
                raise ApiError(405, "method-not-allowed", "Method not allowed.")
            if path.startswith("/assets/platinum/"):
                return self._platinum(path)
            if path.startswith("/assets/win98/"):
                return self._win98(path)
            return self._static(path)
        except ApiError as e:
            self._json(e.status, e.body())
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _static(self, path: str):
        rel = urllib.parse.unquote(path).lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (WEB_ROOT / rel).resolve()
        if WEB_ROOT not in target.parents and target != WEB_ROOT:
            raise ApiError(404, "not-found", "Not found.")
        parts = target.relative_to(WEB_ROOT).parts
        gallery = self.mock.args.gallery and parts[:2] == ("dev", "gallery")
        if (parts and parts[0] in ("dev", "docs") and not gallery) or target.name.startswith("."):
            raise ApiError(404, "not-found", "Not found (dev and docs folders aren't served).")
        if not target.is_file():
            raise ApiError(404, "not-found", "Not found.")
        ctype = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8", ".png": "image/png", ".webmanifest": "application/manifest+json"}.get(target.suffix, mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    def _platinum(self, path: str):
        """The Platinum asset bundle, as hostd serves it (/assets/platinum/, --platinum DIR)."""
        bundle = self.mock.args.platinum
        rel = urllib.parse.unquote(path)[len("/assets/platinum/"):]
        if not bundle or not rel or any(p in ("", "..") or p.startswith(".") for p in rel.split("/")):
            raise ApiError(404, "not-found", "Not found.")
        root = Path(bundle).resolve()
        target = (root / rel).resolve()
        if root not in target.parents or not target.is_file():
            raise ApiError(404, "not-found", "Not found.")
        ctype = {".ttf": "font/ttf", ".png": "image/png", ".json": "application/json"}.get(target.suffix, "application/octet-stream")
        cache = "no-cache" if rel == "manifest.json" else "public, max-age=31536000, immutable"
        self._send(200, target.read_bytes(), ctype, {"Cache-Control": cache})

    def _win98(self, path: str):
        """The Win98 icon bundle, as hostd serves it (/assets/win98/, --win98 DIR)."""
        bundle = getattr(self.mock.args, "win98", None)
        rel = urllib.parse.unquote(path)[len("/assets/win98/"):]
        if not bundle or not rel or any(p in ("", "..") or p.startswith(".") for p in rel.split("/")):
            raise ApiError(404, "not-found", "Not found.")
        root = Path(bundle).resolve()
        target = (root / rel).resolve()
        if root not in target.parents or not target.is_file():
            raise ApiError(404, "not-found", "Not found.")
        ctype = {".png": "image/png", ".json": "application/json"}.get(target.suffix, "application/octet-stream")
        cache = "no-cache" if rel == "manifest.json" else "public, max-age=31536000, immutable"
        self._send(200, target.read_bytes(), ctype, {"Cache-Control": cache})

    # -- API -----------------------------------------------------------------

    def _api(self, method: str, path: str, query: dict):
        m = self.mock
        token = self._cookie_token()
        session = m.session_for(token)
        mutating = method in ("POST", "PATCH", "DELETE")
        if mutating:
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            if origin and urllib.parse.urlsplit(origin).netloc != host:
                raise ApiError(403, "origin-not-allowed", "Requests must come from this RetroBoot's own page.")

        if path == "/api/v1/session" and method == "GET":
            theme = m.ui_theme()
            if session:
                dev = m.devices[session["device"]]
                dev["last_seen"] = iso(now())
                return self._json(200, {"paired": True, "device_name": dev["name"], "device_id": dev["id"], "csrf": session["csrf"], "hostname": m.applied["management.hostname"], "form_factor": m.form_factor, "ui_theme": theme})
            return self._json(200, {"paired": False, "device_name": None, "csrf": "unpaired-" + secrets.token_hex(8), "form_factor": m.form_factor, "ui_theme": theme, "pairing": {"code_length": 6, "code_ttl_s": PAIR_CODE_TTL}})

        if path == "/api/v1/pair" and method == "POST":
            body = self._body()
            code = re.sub(r"\D", "", str(body.get("code") or ""))
            name = str(body.get("device_name") or "").strip()
            if m.failed_attempts >= 5:
                raise ApiError(429, "too-many-attempts", "Too many incorrect codes. Show a new code on RetroBoot and try again.")
            fields = {}
            if len(code) != 6:
                fields["code"] = "Enter all 6 digits."
            if not name or len(name) > 40:
                fields["device_name"] = "Give this device a name (up to 40 characters)."
            if fields:
                raise ApiError(422, "invalid-request", "Check the highlighted fields.", fields=fields)
            if not secrets.compare_digest(code, m.code):
                m.failed_attempts += 1
                raise ApiError(403, "pairing-code-invalid", "That code doesn't match the one RetroBoot shows. Codes change every 5 minutes.", fields={"code": "That code doesn't match."}, attempts_left=max(0, 5 - m.failed_attempts))
            dev_id = "dev-" + secrets.token_hex(4)
            m.devices[dev_id] = {"id": dev_id, "name": name, "paired_at": iso(now()), "last_seen": iso(now()), "user_agent": (self.headers.get("User-Agent") or "")[:300]}
            tok = secrets.token_urlsafe(24)
            m.sessions[tok] = {"device": dev_id, "csrf": secrets.token_urlsafe(18)}
            m.code = m.args.code or m._new_code()
            m.code_expires = now() + PAIR_CODE_TTL
            m.failed_attempts = 0
            m.log("hostd", "INFO", f"web: paired new device '{name}'")
            if not m.args.code:
                m.announce_code()
            # Real hostd adds Secure; plain-HTTP loopback mock cannot.
            cookie = f"{COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
            return self._json(200, {"paired": True, "device_name": name, "device_id": dev_id, "csrf": m.sessions[tok]["csrf"]}, {"Set-Cookie": cookie})

        if not session:
            raise ApiError(401, "not-paired", "Pair this browser with RetroBoot to continue.")
        if mutating:
            if self.headers.get("X-RetroBoot-CSRF") != session["csrf"]:
                raise ApiError(403, "csrf-invalid", "This page's security token is out of date. Reload and try again.")
        dev = m.devices[session["device"]]
        dev["last_seen"] = iso(now())

        if path == "/api/v1/logout" and method == "POST":
            m.sessions.pop(token, None)
            return self._send(204, b"", "text/plain", {"Set-Cookie": f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
        if path == "/api/v1/devices" and method == "GET":
            out = []
            for d in m.devices.values():
                item = dict(d)
                item["current"] = d["id"] == session["device"]
                out.append(item)
            out.sort(key=lambda d: (not d["current"], d["name"].lower()))
            return self._json(200, {"devices": out})
        mo = re.fullmatch(r"/api/v1/devices/([\w-]+)", path)
        if mo and method == "DELETE":
            did = mo.group(1)
            if did not in m.devices:
                raise ApiError(404, "not-found", "That device is no longer paired.")
            del m.devices[did]
            for t in [t for t, s in m.sessions.items() if s["device"] == did]:
                del m.sessions[t]
            m.log("hostd", "INFO", f"web: revoked device {did}")
            return self._send(204, b"", "text/plain")

        if path == "/api/v1/status" and method == "GET":
            return self._json(200, m.status_json())
        if path == "/api/v1/media" and method == "GET":
            return self._json(200, m.media_json())
        if path == "/api/v1/media/cd/eject" and method == "POST":
            return self._json(200, m.eject_cd(self._body()))
        if path == "/api/v1/media/cd/change" and method == "POST":
            return self._json(200, m.change_cd(self._body()))
        if path == "/api/v1/settings" and method == "GET":
            return self._json(200, m.settings_json())
        if path == "/api/v1/bluetooth" and method == "GET":
            return self._json(200, m.bluetooth_json())
        if path == "/api/v1/settings" and method == "PATCH":
            return self._json(200, m.patch(self._body()))
        if path == "/api/v1/settings/apply" and method == "POST":
            job = m.apply(self._body())
            return self._json(202, job.to_json())
        if path == "/api/v1/graphics/install" and method == "POST":
            return self._json(202, m.install_ati(self._body()).to_json())
        if path == "/api/v1/settings/confirm" and method == "POST":
            return self._json(200, m.confirm(self._body()))
        if path == "/api/v1/guest/send-cad" and method == "POST":
            self._body()
            active_mid = m.applied.get("machine.active")
            active_fam = (m.machines.get(active_mid) or {}).get("family", "powermac")
            if m.guest["state"] != "running" or active_fam != "winpc":
                raise ApiError(409, "guest-not-running", "Ctrl+Alt+Delete requires a running Windows guest.")
            m.log("hostd", "INFO", "guest: sent Ctrl+Alt+Delete chord")
            return self._json(200, {"ok": True})
        mo = re.fullmatch(r"/api/v1/guest/(start|restart|shutdown|force-stop|force-restart)", path)
        if mo and method == "POST":
            body = self._body()
            power_off = body.get("power_off", False)
            if type(power_off) is not bool:
                raise ApiError(422, "invalid-request", "power_off must be true or false.", fields={"power_off": "Must be a boolean."})
            job, created = m.lifecycle(mo.group(1), power_off=power_off)
            return self._json(202 if created else 200, job.to_json())
        mo = re.fullmatch(r"/api/v1/host/(poweroff|reboot)", path)
        if mo and method == "POST":
            job, created = m.host_power(mo.group(1), self._body())
            return self._json(202 if created else 200, job.to_json())
        mo = re.fullmatch(r"/api/v1/jobs/([\w-]+)", path)
        if mo and method == "GET":
            job = m.jobs.get(mo.group(1))
            if not job:
                raise ApiError(404, "not-found", "That job has expired or never existed.")
            return self._json(200, job.to_json())
        if path == "/api/v1/screen.png" and method == "GET":
            data = m.screenshot(query.get("what", "guest"))
            return self._send(200, data, "image/png", {"X-RetroBoot-Captured-At": iso(now())})
        if path == "/api/v1/machines" and method == "GET":
            return self._json(200, m.machines_json())
        if path == "/api/v1/machines/import" and method == "POST" and \
                (self.headers.get("Content-Type") or "").split(";")[0].strip() in ("application/gzip", "application/x-gzip", "application/octet-stream"):
            n = int(self.headers.get("Content-Length") or 0)
            if not 1024 <= n:
                raise ApiError(411, "bad_length", "Send the archive with a Content-Length.")
            head, left = b"", n
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                head = head or chunk[:2]
                left -= len(chunk)
            if left:
                raise ApiError(400, "incomplete", "The upload did not complete.")
            return self._json(202, m.import_upload(query.get("name", ""), n, head == b"\x1f\x8b").to_json())
        if path == "/api/v1/machines/import" and method == "POST":
            job, created = m.import_machine(self._body())
            return self._json(202 if created else 200, job.to_json())
        if path == "/api/v1/machines/blank" and method == "POST":
            return self._json(201, m.blank_machine(self._body()))
        if path == "/api/v1/roms" and method == "GET":
            return self._json(200, m.roms_json())
        if path == "/api/v1/roms" and method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(n) if 0 < n <= 8 << 20 else b""
            kind = query.get("kind")
            if not kind:
                kind = "ati-radeon-9800" if len(data) == 131072 else "quadra800"
            if kind == "quadra800" and len(data) != 1 << 20:
                raise ApiError(422, "unsupported-rom", "That file isn't a Mac ROM RetroBoot can use. RetroBoot's 68k "
                                                       "Macs need the Quadra 800 ROM (the same ROM as the Quadra 610 and 650).")
            import hashlib as _h
            sha = _h.sha256(data).hexdigest()
            fam = (
                "quadra800" if kind == "quadra800"
                else "pippin" if kind == "pippin"
                else "compact68k" if kind.startswith("mac-")
                else "oldworld-ppc" if kind.startswith("pmac-")
                else "winpc" if kind == "ati-radeon-7000-pc"
                else "powermac-g5"
            )
            lbl = {
                "quadra800": "Quadra 800 ROM",
                "ati-radeon-9800": "ATI Radeon 9800 Mac FCode ROM",
                "ati-radeon-7000": "ATI Radeon 7000 Mac FCode ROM",
                "ati-radeon-7000-pc": "ATI Radeon 7000 PCI for Windows (36 KB)",
                "pippin": "Apple Pippin Kinka 1.3 ROM",
                "mac-128k": "Macintosh 128K ROM (64 KB)",
                "mac-512k": "Macintosh 512K ROM (64 KB)",
                "mac-plus": "Macintosh Plus v3 ROM (128 KB)",
                "mac-se-fdhd": "Macintosh SE (FDHD) ROM (256 KB)",
                "mac-classic": "Macintosh Classic ROM (512 KB)",
                "pmac-7500": "Power Mac 7500/8500/9500 v2 ROM (4 MB)",
                "pmac-g3-beige": "Power Mac G3 Beige v3 ROM (4 MB)",
            }.get(kind, kind)
            added = not any(r["sha256"] == sha and r.get("kind", r.get("family")) == kind for r in m.roms)
            if added:
                m.roms.append({"sha256": sha, "kind": kind, "family": fam, "label": lbl, "bytes": len(data)})
            return self._json(201 if added else 200, {"rom": {"sha256": sha, "kind": kind, "label": lbl, "family": fam, "added": added}})
        if path == "/api/v1/roms/download" and method == "POST":
            return self._json(202, m.download_rom(self._body()).to_json())
        if path == "/api/v1/machines/create-pippin" and method == "POST":
            return self._json(201, m.create_pippin(self._body()))
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/settings", path)
        if mo:
            mid = mo.group(1)
            mach = m.machines.get(mid)
            if not mach:
                raise ApiError(404, "not-found", "That machine isn't installed on this RetroBoot.")
            fam = mach.get("family", "powermac")
            s = mach.setdefault("settings", {})
            if method in ("GET", "PATCH"):
                body = self._body() if method == "PATCH" else {}
                if fam == "winpc":
                    defaults = {"winpc_ram_mb": "auto", "winpc_3d": "auto"}
                    if mach.get("guest_os") == "win98":
                        defaults["winpc_accel"] = "auto"
                    if "winpc_accel" in body and (
                        "winpc_accel" not in defaults or body["winpc_accel"] not in ("auto", "tcg", "kvm")
                    ):
                        raise ApiError(422, "invalid", "Choose a Windows 98 SE processor mode.")
                    if "winpc_3d" in body:
                        cards = ["auto", "off"]
                        if mach.get("guest_os") in ("win95", "win98"):
                            cards.extend(("voodoo", "none", "on"))
                            if mach.get("winpc_radeon"):
                                cards.append("ati")
                        if body["winpc_3d"] not in cards:
                            raise ApiError(422, "invalid", "Choose a graphics card for this Windows PC.")
                    if "ram_mb" in body and "winpc_ram_mb" not in body:
                        body["winpc_ram_mb"] = body["ram_mb"]
                    s.update({k: body[k] for k in defaults if k in body})
                    out_s = {k: s.get(k, v) for k, v in defaults.items()}
                else:
                    s.update(body)
                    out_s = dict(s)
                return self._json(200, {"machine": mid, "family": fam, "guest_os": mach.get("guest_os", "classic"),
                                        "settings": out_s, "gl_available": True, "winpc_radeon": bool(mach.get("winpc_radeon"))})
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/family", path)
        if mo and method == "POST":
            return self._json(200, m.switch_family(mo.group(1), self._body()))
        if path == "/api/v1/pippin/games" and method == "GET":
            return self._json(200, m.pippin_games_json())
        if path == "/api/v1/pippin/games/download" and method == "POST":
            return self._json(202, m.pippin_download_games(self._body()).to_json())
        if path == "/api/v1/pippin/games/upload" and method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > 0:
                self.rfile.read(n)
            fname = query.get("filename") or "Uploaded.iso"
            gid = re.sub(r"[^a-z0-9]+", "-", fname.lower()).strip("-") or "uploaded-game"
            if not any(g["id"] == gid for g in m.pippin_installed):
                m.pippin_installed.append({"id": gid, "title": fname, "file_name": fname, "size_bytes": n or 1024, "active": False})
            job = Job("pippin.upload", [(0.15, f"Adding {fname}…", None)], lambda j: j.succeed(f"{fname} added.", {"id": gid}), owner=gid)
            m.jobs[job.id] = job
            job.tick(now())
            return self._json(202, job.to_json())
        if path == "/api/v1/pippin/play" and method == "POST":
            body = self._body()
            return self._json(202, m.pippin_play(str(body.get("id") or "racing-days")).to_json())
        mo = re.fullmatch(r"/api/v1/pippin/games/([\w-]+)", path)
        if mo and method == "DELETE":
            gid = mo.group(1)
            m.pippin_installed = [g for g in m.pippin_installed if g["id"] != gid]
            return self._json(200, {"deleted": gid})
        mo = re.fullmatch(r"/api/v1/pippin/games/([\w-]+)/play", path)
        if mo and method == "POST":
            self._body()
            return self._json(202, m.pippin_play(mo.group(1)).to_json())
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/start-cd", path)
        if mo and method == "POST":
            return self._json(202, m.start_cd(mo.group(1), self._body()).to_json())
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/extra-disks", path)
        if mo and method == "GET":
            return self._json(200, m.extra_disks_json(mo.group(1)))
        if mo and method == "POST":
            return self._json(201, m.add_extra_disk(mo.group(1), self._body()))
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/extra-disks/([^/]+)", path)
        if mo and method == "DELETE":
            return self._json(200, m.delete_extra_disk(mo.group(1), urllib.parse.unquote(mo.group(2))))
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)", path)
        if mo and method == "DELETE" and mo.group(1) not in ("import", "catalog", "archives"):
            job, created = m.remove_machine(mo.group(1))
            return self._json(202 if created else 200, job.to_json())
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/checkpoints", path)
        if mo and method == "GET":
            return self._json(200, m.checkpoints_json(mo.group(1)))
        if mo and method == "POST":
            return self._json(202, m.create_checkpoint(mo.group(1), self._body()).to_json())
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/checkpoints/([\w-]+)/restore", path)
        if mo and method == "POST":
            self._body()
            return self._json(202, m.restore_checkpoint(mo.group(1), mo.group(2)).to_json())
        mo = re.fullmatch(r"/api/v1/machines/([\w-]+)/reset-fresh", path)
        if mo and method == "POST":
            self._body()
            return self._json(202, m.reset_fresh(mo.group(1)).to_json())
        if path == "/api/v1/usb/devices" and method == "GET":
            active = m.applied.get("machine.active")
            from types import SimpleNamespace
            from retroboot.usbguest import profile
            info = m.machines.get(active, {})
            family = info.get("family", "powermac")
            pc = SimpleNamespace(family=family, guest_os=info.get("guest_os"), pippin=family == "pippin",
                                 winpc=family == "winpc", quadra=family == "quadra800", compact68k=False,
                                 oldworld=False, g5=family == "powermac-g5", osx=False)
            return self._json(200, {"machine": active, "name": m.machines.get(active, {}).get("name", ""),
                                    "note": profile(pc)[1],
                                    "devices": m.direct_usb, "reason": ""})
        if path in ("/api/v1/usb/attach", "/api/v1/usb/release") and method == "POST":
            body = self._body()
            release = path.endswith("release")
            item = next((d for d in m.direct_usb if d["id"] == body.get("id")), None)
            if not item or item["reason"] or item["attached"] != release or (release and not body.get("ejected")):
                raise ApiError(409, "usb-busy", "Refresh and select the device again.")
            item["attached"] = not release
            return self._json(200, {"ok": True})
        if path == "/api/v1/usb/drives" and method == "GET":
            return self._json(200, {"drives": list(m.usb_drives)})
        if path == "/api/v1/usb/eject" and method == "POST":
            body = self._body()
            unknown = set(body) - {"device"}
            if unknown:
                raise ApiError(400, "invalid-request", f"Unknown field: {', '.join(sorted(unknown))}")
            dev_path = str(body.get("device") or "")
            hit = next((d for d in m.usb_drives if d["device"] == dev_path), None)
            if not hit:
                raise ApiError(404, "not-found", "That USB drive is no longer attached.")
            m.usb_drives.remove(hit)
            return self._json(200, {"ok": True, "ejected": dev_path})
        if path == "/api/v1/display/brightness" and method == "POST":
            body = self._body()
            pct = body.get("percent")
            if set(body) != {"percent"} or type(pct) is not int or not 2 <= pct <= 100:
                raise ApiError(422, "invalid-request", "Choose a brightness from 2% to 100%.")
            if m.backlight_percent is None:
                raise ApiError(409, "backlight-unavailable", "RetroBoot couldn't adjust the built-in display.")
            m.backlight_percent = pct
            return self._json(200, {"backlight_percent": pct})
        if path == "/api/v1/audio/test" and method == "POST":
            body = self._body()
            unknown = set(body) - {"output"}
            if unknown:
                raise ApiError(400, "invalid-request", f"Unknown field: {', '.join(sorted(unknown))}")
            if not m.caps.get("audio", True):
                raise ApiError(409, "audio-unavailable", "No supported sound hardware was found.")
            out = str(body.get("output") or m.desired.get("audio.output") or "auto")
            return self._json(200, {"ok": True, "output": out, "device": "Mock Built-in Speakers", "player": "aplay", "error": None})
        if path == "/api/v1/network" and method == "GET":
            return self._json(200, m.network_json())
        if path == "/api/v1/network/wifi/scan" and method == "POST":
            self._body()
            return self._json(202, m.wifi_scan().to_json())
        if path == "/api/v1/network/wifi/connect" and method == "POST":
            return self._json(202, m.wifi_connect(self._body()).to_json())
        if path == "/api/v1/network/wifi/forget" and method == "POST":
            return self._json(200, m.wifi_forget(self._body()))
        if path == "/api/v1/printers" and method == "GET":
            return self._json(200, m.printers_json())
        if path == "/api/v1/printers" and method == "POST":
            return self._json(201, m.add_printer(self._body()))
        if path == "/api/v1/printers/discover" and method == "POST":
            self._body()
            return self._json(200, m.printers_discover())
        if path == "/api/v1/printers/enabled" and method == "POST":
            return self._json(200, m.set_printer_enabled(self._body()))
        if path == "/api/v1/printers/target" and method == "POST":
            return self._json(200, m.set_printer_target(self._body()))
        mo = re.fullmatch(r"/api/v1/printers/jobs/([\w-]+)/cancel", path)
        if mo and method == "POST":
            self._body()
            return self._json(200, m.cancel_print_job(mo.group(1)))
        mo = re.fullmatch(r"/api/v1/printers/([^/]+)/test", path)
        if mo and method == "POST":
            self._body()
            return self._json(200, m.test_printer(urllib.parse.unquote(mo.group(1))))
        mo = re.fullmatch(r"/api/v1/printers/([^/]+)", path)
        if mo and method == "DELETE":
            return self._json(200, m.remove_printer(urllib.parse.unquote(mo.group(1))))
        if path == "/api/v1/logs" and method == "GET":
            try:
                lines = int(query.get("lines", "200"))
            except ValueError:
                lines = 200
            return self._json(200, m.logs_json(query.get("source", "hostd"), lines))
        if path == "/api/v1/diagnostics/bundle" and method == "POST":
            self._body()
            return self._json(202, m.bundle().to_json())
        mo = re.fullmatch(r"/api/v1/diagnostics/bundle/([\w-]+)", path)
        if mo and method == "GET":
            data = m.bundles.get(mo.group(1))
            if data is None:
                raise ApiError(404, "not-found", "That evidence bundle has expired. Collect a new one.")
            return self._send(200, data, "application/gzip", {"Content-Disposition": f'attachment; filename="retroboot-{mo.group(1)}.tar.gz"'})
        raise ApiError(404, "not-found", "Unknown API endpoint.")

    # -- mock controls -------------------------------------------------------

    def _mock_route(self, method: str, path: str, query: dict):
        m = self.mock
        with m.lock:
            m.tick()
            if path == "/__mock/code":
                return self._json(200, {"code": m.code, "expires_in_s": int(m.code_expires - now())})
            if path == "/__mock/login":
                name = query.get("name", "Screenshot browser")
                dev_id = next((d["id"] for d in m.devices.values() if d["name"] == name), None) or "dev-" + secrets.token_hex(4)
                m.devices.setdefault(dev_id, {"id": dev_id, "name": name, "paired_at": iso(now()), "last_seen": iso(now()), "user_agent": "Chrome on macOS (mock login)"})
                tok = secrets.token_urlsafe(24)
                m.sessions[tok] = {"device": dev_id, "csrf": secrets.token_urlsafe(18)}
                nxt = query.get("next", "/")
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = "/"
                return self._send(302, b"", "text/plain", {"Location": nxt, "Set-Cookie": f"{COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict"})
            if path == "/__mock/action" and method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode())) if n else {}
                form.update(query)
                result = self._mock_action(form.get("do", ""), form)
                if "json" in (self.headers.get("Accept") or "") or "json" in query:
                    return self._json(200, {"ok": True, "result": result})
                return self._send(303, b"", "text/plain", {"Location": "/__mock/"})
            if path in ("/__mock", "/__mock/"):
                g = m.guest
                page = MOCK_PAGE.format(
                    code=m.code, expires=int(m.code_expires - now()),
                    state=g["state"], hung=g["hung"], revision=m.revision, pending=", ".join(m.pending_keys()) or "none",
                    confirm=(", ".join(m.pending_confirm["keys"]) if m.pending_confirm else "none"),
                    caps=", ".join(f"{k}={'yes' if v else 'no'}" for k, v in m.caps.items()),
                    actions_pair=mock_buttons([("new-code", "Show a new code"), ("signout-all", "Sign out every browser")]),
                    actions_guest=mock_buttons([("hang", "Hang Mac OS"), ("unhang", "Unhang"), ("crash", "Crash (needs attention)"), ("stop", "Mark stopped"), ("run", "Mark running")]),
                    actions_settings=mock_buttons([("bump", "Edit settings elsewhere (pointer speed)"), ("bump-ram", "Edit memory elsewhere"), ("demo-pending", "Save a change that needs a restart"), ("demo-confirm", "Start a 60 s display confirmation"), ("notice", "Add recovery notice"), ("clear-notices", "Clear notices"), ("reset", "Reset mock state")]),
                    actions_caps=mock_buttons([("wifi-on", "Wi-Fi adapter present"), ("wifi-off", "No Wi-Fi adapter"), ("audio-on", "Audio present"), ("audio-off", "No audio")]),
                    actions_net=mock_buttons([("offline-15", "Go unreachable for 15 s"), ("offline-60", "Go unreachable for 60 s"), ("power-on", "Turn RetroBoot back on")]),
                )
                return self._send(200, page.encode(), "text/html; charset=utf-8", {"Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'"})
        raise ApiError(404, "not-found", "Unknown mock endpoint.")

    def _mock_action(self, action: str, form: dict):
        m = self.mock
        g = m.guest
        if action == "new-code":
            m.code = m._new_code()
            m.code_expires = now() + PAIR_CODE_TTL
            m.failed_attempts = 0
            m.announce_code()
        elif action == "signout-all":
            m.sessions.clear()
        elif action == "hang":
            if g["state"] == "running":
                g["hung"] = True
                g["hung_since"] = now()
                m.log("hostd", "WARN", "lifecycle: guest heartbeat lost (no display updates for 30 s, no QMP progress)")
        elif action == "unhang":
            g["hung"] = False
            g["hung_since"] = None
        elif action == "crash":
            g.update({"state": "failed", "content": False, "hung": False, "hung_since": None, "since": now(), "detail": "The system stopped unexpectedly and didn't start again after one retry.", "evidence_id": "ev-" + datetime.now().strftime("%Y%m%d-%H%M%S"), "last_exit": {"reason": "crash", "at": iso(now())}})
            m.log("hostd", "ERROR", f"lifecycle: emulator exited (crash); retry failed; evidence {g['evidence_id']}")
        elif action == "stop":
            g.update({"state": "stopped", "content": False, "hung": False, "since": now()})
        elif action == "run":
            g.update({"state": "running", "content": True, "hung": False, "hung_since": None, "since": now(), "detail": None})
        elif action == "bump":
            cur = m.desired["input.pointer_speed"]
            m.desired["input.pointer_speed"] = m.applied["input.pointer_speed"] = 1.5 if cur != 1.5 else 1.25
            m.revision += 1
            m.applied_revision = m.revision if not m.pending_keys() else m.applied_revision
            m.log("hostd", "INFO", "settings: changed from the laptop panel (pointer speed)")
        elif action == "bump-ram":
            m.desired["machine.ram_mb"] = 768 if m.desired["machine.ram_mb"] != 768 else 384
            m.revision += 1
        elif action == "demo-pending":
            # A saved change that waits for a Mac OS restart (for screenshots and tests).
            m.desired["machine.ram_mb"] = 768 if m.applied["machine.ram_mb"] != 768 else 512
            m.revision += 1
        elif action == "quadra-startup":
            # A 68k Mac (Quadra 800) as the startup Mac, with its ROM on this computer.
            m.desired["machine.active"] = m.applied["machine.active"] = "os81"
            if not m.roms:
                m.roms.append({"sha256": "0" * 64, "family": "quadra800", "label": "Quadra 800 ROM",
                               "models": "Quadra 610, 650 and 800", "bytes": 1 << 20})
            m.revision += 1
            m.applied_revision = m.revision
        elif action == "win98-startup":
            m.desired["machine.active"] = m.applied["machine.active"] = "win98se"
            m.boot_events = [{"id": i, "label": l, "t_ms": t} for i, l, t in WIN_BOOT_EVENTS]
            m.revision += 1
            m.applied_revision = m.revision
        elif action == "platinum-startup":
            m.desired["machine.active"] = m.applied["machine.active"] = MOCK_STARTUP_MACHINE
            m.boot_events = [{"id": i, "label": l, "t_ms": t} for i, l, t in ACCEPTED_BOOT_EVENTS]
            m.revision += 1
            m.applied_revision = m.revision
        elif action == "demo-confirm":
            # A display mode change waiting for timed confirmation (60 s, for screenshots).
            prev = m.applied["display.host_mode"]
            m.desired["display.host_mode"] = m.applied["display.host_mode"] = "1920x1080@60" if prev != "1920x1080@60" else "1280x720@60"
            m.revision += 1
            m.applied_revision = m.revision if not m.pending_keys() else m.applied_revision
            m.pending_confirm = {"keys": ["display.host_mode"], "previous": {"display.host_mode": prev}, "revision": m.revision, "deadline": now() + 60}
            m.frame_cache.clear()
        elif action == "reset":
            fresh = Mock(m.args)
            m.__dict__.update({k: v for k, v in fresh.__dict__.items() if k not in ("lock", "sessions", "devices")})
        elif action == "notice":
            m.notices = [{"id": "settings-recovered", "level": "warning", "message": "Settings could not be read at startup and were restored from the last working configuration (revision 11)."}]
        elif action == "clear-notices":
            m.notices = []
        elif action == "lock-tray":
            m.tray_locked = True
        elif action == "unlock-tray":
            m.tray_locked = False
        elif action == "power-on":
            m.power_on()
        elif action.startswith("offline-"):
            m.offline_until = now() + int(action.split("-")[1])
        elif action in ("wifi-on", "wifi-off"):
            m.caps["wifi"] = action == "wifi-on"
        elif action in ("audio-on", "audio-off"):
            m.caps["audio"] = m.caps["audio_output"] = action == "audio-on"
        elif action == "print-pdf":
            import mock_share
            sh = mock_share._share(m)
            m._print_seq += 1
            name = f"Printed Drawing {m._print_seq}.pdf"
            mock_share._put(sh.dir, name, mock_share._TINY_PDF, b"PDF ", b"CARO")
            m.printed_pdf = {"seq": m._print_seq, "path": name, "name": name, "at": iso(now()), "timestamp": int(now())}
        else:
            raise ApiError(404, "not-found", "Unknown mock action.")
        return action


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _default_platinum_bundle() -> str | None:
    env = os.environ.get("RB_PLATINUM_BUNDLE")
    if env is not None:
        return env or None
    repo_root = WEB_ROOT.parent
    candidates = [repo_root / "private" / "platinum" / "bundle6"]
    git_file = repo_root / ".git"
    if git_file.is_file():
        try:
            txt = git_file.read_text().strip()
            if txt.startswith("gitdir:"):
                gd = Path(txt.split(":", 1)[1].strip())
                if not gd.is_absolute():
                    gd = (repo_root / gd).resolve()
                candidates.append(gd.parent.parent.parent / "private" / "platinum" / "bundle6")
        except OSError:
            pass
    for cand in candidates:
        if (cand / "manifest.json").is_file():
            return str(cand)
    return None


def _default_win98_bundle() -> str | None:
    env = os.environ.get("RB_WIN98_BUNDLE")
    if env is not None:
        return env or None
    repo_root = WEB_ROOT.parent
    candidates = [repo_root / "private" / "win98-bundle"]
    git_file = repo_root / ".git"
    if git_file.is_file():
        try:
            txt = git_file.read_text().strip()
            if txt.startswith("gitdir:"):
                gd = Path(txt.split(":", 1)[1].strip())
                if not gd.is_absolute():
                    gd = (repo_root / gd).resolve()
                candidates.append(gd.parent.parent.parent / "private" / "win98-bundle")
        except OSError:
            pass
    for cand in candidates:
        if (cand / "manifest.json").is_file():
            return str(cand)
    return None


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="RetroBoot web client mock API server (development only).")
    p.add_argument("--host", default="127.0.0.1", help="listen address (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8099, help="listen port (default 8099)")
    p.add_argument("--profile", choices=["vm", "laptop"], default="vm", help="vm: no Wi-Fi adapter, a desktop (default); laptop: Wi-Fi present, a portable")
    p.add_argument("--form-factor", choices=["portable", "desktop"], help="override the profile's form factor (product wording: 'the laptop' or 'the computer')")
    p.add_argument("--theme", choices=["platinum", "win98"], default="platinum", help="initial UI theme / startup machine")
    p.add_argument("--code", help="fixed pairing code (6 digits) instead of a rotating random one")
    p.add_argument("--hung", action="store_true", help="start with Mac OS hung (not responding)")
    p.add_argument("--no-audio", action="store_true", help="report no sound hardware (audio settings disabled)")
    p.add_argument("--no-ati-software", action="store_true",
                   help="the Mac's disk lacks ATI's software (3D acceleration shown unavailable, Install ATI Software…)")
    p.add_argument("--notice", action="store_true", help="show a settings-recovered notice")
    p.add_argument("--latency", type=int, default=0, help="extra milliseconds before every API response")
    p.add_argument("--quiet", action="store_true", help="don't log requests")
    p.add_argument("--platinum", default=_default_platinum_bundle(),
                   help="serve a locally generated Platinum asset bundle (rbplatinum build --out DIR) at /assets/platinum/")
    p.add_argument("--win98", default=_default_win98_bundle(),
                   help="serve extracted Windows 98 icon bundle at /assets/win98/")
    p.add_argument("--gallery", action="store_true", help="also serve web/dev/gallery/ (Platinum component gallery)")
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if args.code and not re.fullmatch(r"\d{6}", args.code):
        p.error("--code must be 6 digits")
    Handler.mock = Mock(args)
    httpd = Server((args.host, args.port), Handler)
    print(f"RetroBoot mock serving {WEB_ROOT} at http://{args.host}:{args.port}/  (controls: /__mock/)", flush=True)
    Handler.mock.announce_code()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
