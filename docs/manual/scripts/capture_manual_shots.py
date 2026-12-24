#!/usr/bin/env python3
"""Generate and verify user-manual screenshots under docs/images/manual/.

Sources:
  - Group A: live Proxmox / ARM64 captures from MAIN_REPO/private/releases/.
    Centered setup/installer dialogs are cropped cleanly around the Platinum window
    with 44 px checkerboard margin on all 4 sides; full desktop/panel scenes are
    copied 1:1.
  - Group C (16 images): fresh Web Management UI screenshots against an
    in-process HTTPS server wrapping web/dev/mock_server.py (Apple Platinum +
    Iconfactory Copland bundle via --platinum-bundle when present), captured with
    chromium_headless_shell (or Chrome fallback).
  - Group D: fresh local Platinum panel renders generated from
    hostd/retroboot/panel/ scripts on a scratch Hostd and rendered via
    presenter/ui/build-make/rbui-render (Apple Platinum + Iconfactory Copland via
    RBUI_ASSETS when --platinum-bundle is present, 960x540, checkerboard,
    --no-cursor) cropped to window bounds + 32 px checkerboard padding.
  - Groups E and F: local Windows panels/feedback and browser
    captures with synthetic guest data and the private Windows 98 icon bundle.
    Build the renderer with make -C presenter/ui before capturing group E.

Run from the worktree root:
    python3 docs/manual/scripts/capture_manual_shots.py
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import glob
import hashlib
import http.server
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[3]


def detect_main_repo(worktree: Path) -> Path:
    raw = subprocess.check_output(
        ["git", "-C", str(worktree), "rev-parse", "--git-common-dir"],
        text=True,
    ).strip()
    git_common = Path(raw)
    if not git_common.is_absolute():
        git_common = worktree / git_common
    return git_common.resolve().parent


MAIN_REPO = detect_main_repo(WORKTREE)
OUT_DIR = WORKTREE / "docs" / "images" / "manual"
RBUI_RENDER = next(
    (
        p
        for p in (
            WORKTREE / "presenter" / "ui" / "build-make" / "rbui-render",
            MAIN_REPO / "presenter" / "ui" / "build-make" / "rbui-render",
        )
        if p.exists()
    ),
    WORKTREE / "presenter" / "ui" / "build-make" / "rbui-render",
)

# ---------------------------------------------------------------------------
# Pure-Python PNG decoder / cropper / encoder (stdlib only; no Pillow)
# ---------------------------------------------------------------------------

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(path: Path) -> tuple[int, int, int, list[bytes]]:
    """Decode an 8-bit PNG into (width, height, channels_rgb_or_rgba, row_bytes_list)."""
    data = path.read_bytes()
    if data[:8] != PNG_SIG:
        raise ValueError(f"{path} is not a valid PNG")
    pos = 8
    w = h = bd = ct = inter = 0
    plte: list[tuple[int, int, int]] | None = None
    trns: bytes | None = None
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bd, ct, _comp, _flt, inter = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            plte = [(chunk[i], chunk[i + 1], chunk[i + 2]) for i in range(0, len(chunk), 3)]
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if inter != 0 or bd != 8:
        raise ValueError(f"{path}: unsupported PNG format (bd={bd}, interlace={inter})")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    stride = w * bpp
    raw = zlib.decompress(bytes(idat))
    if len(raw) != (stride + 1) * h:
        raise ValueError(f"{path}: unexpected decompressed size {len(raw)} vs {(stride + 1) * h}")

    prev = bytearray(stride)
    rows_raw: list[bytes] = []
    idx = 0
    for _ in range(h):
        flt = raw[idx]
        idx += 1
        row = bytearray(raw[idx:idx + stride])
        idx += stride
        if flt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif flt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif flt == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(a, b, c)) & 0xFF
        elif flt != 0:
            raise ValueError(f"{path}: unsupported PNG filter {flt}")
        rows_raw.append(bytes(row))
        prev = row

    if ct in (2, 6):
        return w, h, bpp, rows_raw

    out_ch = 4 if (ct in (4, 6) or (ct == 3 and trns is not None)) else 3
    out_rows: list[bytes] = []
    for r in rows_raw:
        buf = bytearray(w * out_ch)
        if ct == 0:
            for x in range(w):
                v = r[x]
                buf[x * 3:x * 3 + 3] = bytes((v, v, v))
        elif ct == 3:
            assert plte is not None
            for x in range(w):
                rgb = plte[r[x]]
                if out_ch == 4:
                    a = trns[r[x]] if trns is not None and r[x] < len(trns) else 255
                    buf[x * 4:x * 4 + 4] = bytes((rgb[0], rgb[1], rgb[2], a))
                else:
                    buf[x * 3:x * 3 + 3] = bytes(rgb)
        elif ct == 4:
            for x in range(w):
                v, a = r[x * 2], r[x * 2 + 1]
                buf[x * 4:x * 4 + 4] = bytes((v, v, v, a))
        out_rows.append(bytes(buf))
    return w, h, out_ch, out_rows


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def encode_png(w: int, h: int, ch: int, rows: list[bytes]) -> bytes:
    ct = 2 if ch == 3 else 6
    raw = bytearray()
    for r in rows:
        raw.append(0)
        raw.extend(r)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0)
    return PNG_SIG + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + _png_chunk(b"IEND", b"")


def crop_png(src: Path, dst: Path, box: tuple[int, int, int, int]) -> tuple[int, int]:
    w, h, ch, rows = decode_png(src)
    x0, y0, x1, y1 = box
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(w, x1)
    y1 = min(h, y1)
    cw, ch_h = x1 - x0, y1 - y0
    cropped = [rows[y][x0 * ch:x1 * ch] for y in range(y0, y1)]
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(encode_png(cw, ch_h, ch, cropped))
    return cw, ch_h


def verify_png(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if data[:8] != PNG_SIG or len(data) < 33:
        raise ValueError(f"Invalid PNG header: {path}")
    w, h = struct.unpack(">II", data[16:24])
    if w <= 0 or h <= 0:
        raise ValueError(f"Invalid PNG dimensions {w}x{h}: {path}")
    # Also verify full decode works without error
    decode_png(path)
    return w, h


# ---------------------------------------------------------------------------
# Group A — Live Proxmox / ARM64 Captures (from MAIN_REPO/private/releases)
# ---------------------------------------------------------------------------

GROUP_A_DIALOGS = [
    ("installer-welcome.png", "7.6.2/audit/ship-welcome.png"),
]

GROUP_A_FULL = [
    ("finder-mega-deluxe-v7.png", "mega-deluxe-v7/finder-mega-deluxe-v7.png"),
    ("panel-main-341.png", "3.5.1/qa-353-351-cad.png"),
    ("panel-printers-341.png", "3.4.2/qa-350-printers-click.png"),
    ("macos9-print-dialog.png", "3.4.1/qa-348-printdlg2.png"),
    ("panel-web-helper.png", "3.2.0/qa-342-webhelper.png"),
    ("panel-web-helper-whitelist.png", "3.2.0/qa-342-whitelist.png"),
    ("panel-force-reboot.png", "3.2.0/qa-342-force-reboot.png"),
    ("macos9-volume-osd.png", "3.4.2/qa-350-vol-osd.png"),
    ("zero2w-system755.png", "3.4.2/qa-zero2w-latest.png"),
]


def detect_checkerboard_bbox(path: Path) -> tuple[int, int, int, int]:
    w, h, ch, rows = decode_png(path)
    c0 = rows[0][:3]
    c1 = rows[0][ch:ch + 3]
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        row = rows[y]
        for x in range(w):
            exp = c0 if (x + y) % 2 == 0 else c1
            off = x * ch
            if row[off:off + 3] != exp:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < minx or maxy < miny:
        raise ValueError(f"Could not detect window bounds in {path}")
    return minx, miny, maxx + 1, maxy + 1


def build_group_a() -> None:
    rel_root = MAIN_REPO / "private" / "releases"
    print("=== Group A: Live Proxmox / ARM64 Captures ===")
    for out_name, rel_src in GROUP_A_DIALOGS:
        src = rel_root / rel_src
        dst = OUT_DIR / out_name
        x0, y0, x1, y1 = detect_checkerboard_bbox(src)
        margin = 44
        cw, ch_h = crop_png(src, dst, (x0 - margin, y0 - margin, x1 + margin, y1 + margin))
        print(f"  [A-crop] {out_name:34s} <- {rel_src} ({cw}x{ch_h})")

    for out_name, rel_src in GROUP_A_FULL:
        src = rel_root / rel_src
        dst = OUT_DIR / out_name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        w, h = verify_png(dst)
        print(f"  [A-copy] {out_name:34s} <- {rel_src} ({w}x{h})")


# ---------------------------------------------------------------------------
# Group C — Web Management UI Screenshots
# ---------------------------------------------------------------------------

GROUP_C_SHOTS = [
    ("web-pairing.png", "/#/overview", (1024, 700), 1, False),
    ("web-overview.png", "/#/overview", (1280, 860), 1, True),
    ("web-screen.png", "/#/screen", (1280, 860), 1, True),
    ("web-files.png", "/#/files", (1280, 860), 1, True),
    ("web-machine.png", "/#/machine", (1280, 1010), 1, True),
    ("web-display.png", "/#/display", (1280, 1080), 1, True),
    ("web-drawing-tablet.png", "/#/display", (1120, 1376), 1, True),
    ("web-sound.png", "/#/sound", (1280, 760), 1, True),
    ("web-printers.png", "/#/printers", (1280, 920), 1, True),
    ("web-storage.png", "/#/storage", (1280, 980), 1, True),
    ("web-network.png", "/#/network", (1280, 980), 1, True),
    ("web-diagnostics.png", "/#/diagnostics", (1280, 860), 1, True),
    ("web-recovery.png", "/#/recovery", (1280, 860), 1, True),
    ("web-update.png", "/#/update", (1280, 540), 1, True),
    ("web-devices.png", "/#/devices", (1280, 960), 1, True),
    ("web-phone-overview.png", "/#/overview", (390, 844), 2, True),
]

GROUP_F_SHOTS = [
    (f"web-win98-{page}.png", f"/#/{page}", (1280, 1080 if page == "machine" else 820), 2, True)
    for page in ("overview", "machine", "network", "storage", "display", "sound", "diagnostics")
] + [
    ("web-win98-update.png", "/#/update", (1240, 590), 2, True),
    ("web-win98-options.png", "/win98-options.html#/storage", (1280, 820), 2, True),
    ("web-win98-mobile.png", "/#/overview", (390, 844), 2, True),
    ("web-win98-pairing.png", "/#/overview", (1280, 820), 2, False),
]

HEADLESS_SHELL_GLOBS = [
    "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-*/headless_shell",
    "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-*/headless_shell",
]

CHROME_CANDIDATES = [
    "chrome-headless-shell",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
]


def find_chrome() -> str:
    for pattern in HEADLESS_SHELL_GLOBS:
        hits = sorted(glob.glob(os.path.expanduser(pattern)))
        if hits:
            return hits[-1]
    for c in CHROME_CANDIDATES:
        path = c if os.path.isabs(c) else shutil.which(c)
        if path and os.path.exists(path):
            return path
    raise SystemExit("No chromium_headless_shell or Chrome found.")


def resolve_platinum_bundle(cli_arg: str | None = None) -> Path | None:
    """Resolve Apple Platinum + Iconfactory Copland bundle directory."""
    candidates: list[Path] = []
    if cli_arg:
        candidates.append(Path(cli_arg))
    for env_name in ("RB_PLATINUM_BUNDLE", "RBUI_ASSETS"):
        val = os.environ.get(env_name, "").strip()
        if val:
            candidates.append(Path(val))
    candidates.extend([
        MAIN_REPO / "private" / "platinum-bundle",
        WORKTREE / "private" / "platinum-bundle",
    ])
    for cand in candidates:
        if cand.is_dir() and (cand / "manifest.json").is_file():
            return cand.resolve()
    if cli_arg:
        raise SystemExit(f"--platinum-bundle directory missing manifest.json: {cli_arg}")
    return None


def resolve_win98_bundle(cli_arg: str | None = None) -> Path | None:
    candidates = [Path(cli_arg)] if cli_arg else [
        *(Path(os.environ[k]) for k in ("RB_WIN98_BUNDLE", "RBUI_WIN98_ASSETS") if os.environ.get(k)),
        MAIN_REPO / "private" / "win98-bundle",
        WORKTREE / "private" / "win98-bundle",
    ]
    for candidate in candidates:
        if (candidate / "manifest.json").is_file() and (candidate / "icons").is_dir():
            return candidate.resolve()
    if cli_arg:
        raise SystemExit(f"--win98-bundle directory missing manifest.json or icons: {cli_arg}")
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# Shared PC build examples for the local panel and browser. No live device data.
CURRENT_BUILD = "7.7.3-20261224T182849Z-af205de5"
PREVIOUS_BUILD = "7.7.2-20261224T172320Z-320ab283"
# Chapter 11 shows Software Update on an installation affected by the 7.7.1 firmware issue.
RECOVERY_BUILD = "7.7.1-20261224T112859Z-0b6c19fa"


def manual_update_status(*, offer: bool = False) -> dict:
    from datetime import datetime, timedelta

    def entry(build_id):
        version, stamp, _ = build_id.split("-")
        dt = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ")
        return {"version": version, "build_id": build_id, "label": f"{version} (build {dt:%Y-%m-%d %H:%M})"}, dt

    current, installed = entry(CURRENT_BUILD)
    previous, earlier = entry(RECOVERY_BUILD if offer else PREVIOUS_BUILD)
    history = [
        {"kind": "update", "result": "installed", "version": item["version"],
         "at": stamp.isoformat() + "Z", "message": f"RetroBoot was updated to {item['version']}."}
        for item, stamp in ((current, installed), (previous, earlier))
    ]
    url = "https://mcchord.net/retroboot-downloads/feed.json"
    latest = dict(current, bytes=617_052_160, notes=(
        "Choose ATI Radeon, 3dfx Voodoo2 or None per Windows 95 or 98 SE disk. "
        "Also repairs the mouse on Windows 95 Base and allows more time for Windows 98 SE "
        "hardware virtualization. Use a normal update to keep your disks and applications."
    ))
    return {
        "available": True,
        "reason": None,
        "current": dict(previous if offer else current, flavor="product", slot="a"),
        "boot": {"kind": "normal", "committed": True},
        "staged": None,
        "previous": None if offer else dict(previous, newer=False, update_capable=True, slot="b"),
        "last_result": None if offer else history[0],
        "history": [] if offer else history,
        "usb": [],
        "check": {
            "at": (installed + timedelta(minutes=5)).isoformat() + "Z",
            "url": url,
            "found": latest if offer else None,
            "latest": latest,
        },
        "url": url,
        "can_install": True,
    }


def build_manual_mock(platinum_bundle: Path | None = None, win98_bundle: Path | None = None):
    sys.path.insert(0, str(WORKTREE / "web" / "dev"))
    import mock_server  # noqa: E402
    from retroboot import __version__, schema as hschema  # noqa: E402

    def version_rows(version: str, *, windows: bool = False) -> dict:
        return {
            "RetroBoot service": version,
            "Display service": "1",
            "Emulator": "QEMU v11.0.2",
            "Package manifest": "sha256:07bbb8baebee2dd5" if windows else "sha256:7d1e9c0b4a…31f0",
            "68k emulator": "QEMU v11.0.2",
            "G5 emulator": "QEMU unknown",
            "Settings schema": str(hschema.SCHEMA_VERSION),
        }

    args = mock_server.parser().parse_args([
        "--profile", "laptop",
        "--form-factor", "desktop",
        "--code", "246810",
        "--quiet",
    ])
    args.platinum = str(platinum_bundle) if platinum_bundle else None
    if win98_bundle:
        # The existing public desktop screenshot contains no device or account data.
        desktop = (WORKTREE / "docs" / "images" / "manual" / "win98-deluxe-desktop.png").read_bytes()

        class ManualPC(mock_server.Mock):
            show_update = False

            def screenshot(self, what):
                return desktop

            def status_json(self):
                status = super().status_json()
                version = __version__
                if self.show_update:
                    status["update"] = manual_update_status(offer=True)
                    version = status["update"]["current"]["version"]
                    status["guest"].update(state="failed", responsive=None, content=False,
                                           detail="Windows stopped unexpectedly.")
                status["host"]["version"] = version
                status["versions"] = version_rows(version, windows=True)
                return status

            def network_json(self):
                status = super().network_json()
                status["guest"]["adapter"] = "AMD PCnet"
                return status

        args.theme, args.win98 = "win98", str(win98_bundle)
        m = ManualPC(args)
        m.logs["hostd"] = [line.replace("0.2.0-dev", __version__) for line in m.logs["hostd"]]
        # Keep the disk and its Options button visible in Storage & Media.
        pc = m.machines["win98se"]
        pc.update(name="Windows 98 SE Deluxe", source="catalog:win-98-deluxe-v10",
                  winpc_radeon=True, disk_bytes=4 * 1024 ** 3, disk_used_bytes=int(3.4 * 1024 ** 3))
        m.machines = {"win98se": pc, **m.machines}
        m.desired["display.guest_size"] = m.applied["display.guest_size"] = "1024x768"
        m.catalog = [e for e in m.catalog if e.get("machine_family") == "winpc"]
        for entry in m.catalog:
            entry["name"] = entry["name"].removesuffix(" (mock)")
            if entry.get("machine") == "win98se":
                entry.update(id="win-98-deluxe-v10", name="Windows 98 SE Deluxe with Encarta 98",
                             description="Windows 98 SE with ATI Radeon 7000 and 3dfx Voodoo2 drivers.",
                             highlights=["Radeon 7000", "3dfx Voodoo2", "Encarta 98"],
                             download_bytes=2_588_478_516, disk_bytes=pc["disk_bytes"])

        class ManualPCHandler(mock_server.Handler):
            mock = m

            def _static(self, path):
                # Show the real Options dialog without a production deep link.
                if path == "/win98-options.html":
                    html = (mock_server.WEB_ROOT / "index.html").read_bytes()
                    script = b'<script src="win98-options.js"></script>'
                    return self._send(200, html.replace(b"</body>", script + b"</body>"), "text/html")
                if path == "/win98-options.js":
                    return self._send(200, b"""
                        const watch = new MutationObserver(() => {
                          const button = document.querySelector('[data-focus-key="options-win98se"]');
                          if (!button) return;
                          watch.disconnect();
                          button.click();
                        });
                        watch.observe(document.body, { childList: true, subtree: true });
                    """, "text/javascript")
                return super()._static(path)

        return mock_server, m, ManualPCHandler

    m = mock_server.Mock(args)

    now = mock_server.now()
    m.machines = {
        "os922-mega-deluxe-v7": {
            "id": "os922-mega-deluxe-v7",
            "name": "Mac OS 9.2.2 Mega Deluxe v7",
            "system": "Mac OS 9.2.2",
            "cpu_label": "PowerPC G4 (7400)",
            "disk_bytes": 32 * 1024 ** 3,
            "disk_used_bytes": int(4.2 * 1024 ** 3),
            "created_at": mock_server.iso(now - 86400 * 14),
            "source": "catalog:os922-mega-deluxe-v7",
        },
        "os81-deluxe-v2": {
            "id": "os81-deluxe-v2",
            "name": "Mac OS 8.1 Deluxe v2",
            "system": "8.1",
            "cpu_label": "Motorola 68040",
            "disk_bytes": 2 * 1024 ** 3,
            "disk_used_bytes": int(0.42 * 1024 ** 3),
            "created_at": mock_server.iso(now - 86400 * 7),
            "source": "catalog:os81-deluxe-v2",
            "family": "quadra800",
            "family_label": "68k",
        },
        "osx-tiger": {
            "id": "osx-tiger",
            "name": "Mac OS X 10.4.11 Tiger",
            "system": "Mac OS X 10.4.11",
            "cpu_label": "PowerPC 970FX (G5)",
            "disk_bytes": 32 * 1024 ** 3,
            "disk_used_bytes": int(5.6 * 1024 ** 3),
            "created_at": mock_server.iso(now - 86400 * 3),
            "source": "catalog:osx-tiger-deluxe",
            "guest_os": "macosx-10.4",
            "family": "powermac-g5",
            "family_label": "Power Mac G5",
        },
        "pippin0": {
            "id": "pippin0",
            "name": "Apple Pippin",
            "system": "Pippin System 7.5.2 (Taos)",
            "cpu_label": "PowerPC 603 (66 MHz)",
            "disk_bytes": 512 * 1024 ** 2,
            "disk_used_bytes": 64 * 1024 ** 2,
            "created_at": mock_server.iso(now - 3600 * 5),
            "source": "pippin-wizard",
            "guest_os": "pippin",
            "family": "pippin",
            "family_label": "Apple Pippin",
        },
    }
    m.desired["machine.active"] = "os922-mega-deluxe-v7"
    m.applied["machine.active"] = "os922-mega-deluxe-v7"
    m.desired["management.hostname"] = "retroboot"
    m.applied["management.hostname"] = "retroboot"
    m.desired["update.url"] = "https://mcchord.net/retroboot-downloads/feed.json"
    m.applied["update.url"] = "https://mcchord.net/retroboot-downloads/feed.json"
    m.known_good["values"] = dict(m.applied)

    m.checkpoints = {
        "os922-mega-deluxe-v7": [
            {"id": "cp-20261120-1415", "label": "Before installing Myst", "created_at": mock_server.iso(now - 86400 * 5), "size_bytes": int(4.0 * 1024 ** 3), "clean": True},
            {"id": "cp-20261111-0930", "label": "Fresh Install", "kind": "fresh", "created_at": mock_server.iso(now - 86400 * 14), "size_bytes": int(3.8 * 1024 ** 3), "clean": True},
        ],
        "os81-deluxe-v2": [
            {"id": "cp-20261118-1000", "label": "Fresh Install", "kind": "fresh", "created_at": mock_server.iso(now - 86400 * 7), "size_bytes": int(0.4 * 1024 ** 3), "clean": True},
        ],
        "osx-tiger": [
            {"id": "cp-20261122-1100", "label": "Fresh Install", "kind": "fresh", "created_at": mock_server.iso(now - 86400 * 3), "size_bytes": int(5.5 * 1024 ** 3), "clean": True},
        ],
        "pippin0": [
            {"id": "cp-20261128-2100", "label": "Initial Pippin Setup", "kind": "fresh", "created_at": mock_server.iso(now - 3600 * 5), "size_bytes": 64 * 1024 ** 2, "clean": True},
        ],
    }

    m.wifi = {
        "radio": True,
        "state": "connected",
        "ssid": "Home",
        "networks": [
            {"ssid": "Home", "signal": 86, "security": "wpa2", "known": True, "active": True},
            {"ssid": "RetroBoot Lab", "signal": 72, "security": "wpa2", "known": True, "active": False},
            {"ssid": "Neighbors", "signal": 34, "security": "wpa2", "known": False, "active": False},
            {"ssid": "Cafe Guest", "signal": 19, "security": "open", "known": False, "active": False},
        ],
        "profiles": [
            {"id": "wp-home", "ssid": "Home", "security": "wpa2", "autoconnect": True},
            {"id": "wp-lab", "ssid": "RetroBoot Lab", "security": "wpa2", "autoconnect": True},
        ],
        "scanned_at": now - 35,
    }

    m.printers = [
        {
            "name": "Brother_MFC-L8900CDW",
            "description": "Brother MFC-L8900CDW",
            "location": "Studio Desk",
            "uri": "ipp://192.168.1.25/ipp/print",
            "state": "idle",
            "state_message": "Ready",
            "accepting": True,
            "lpd_queue": "Brother_MFC-L8900CDW",
            "ipp_url": "ipp://retroboot.local:631/printers/Brother_MFC-L8900CDW",
        },
    ]
    m.print_jobs = [
        {
            "id": "pj-1",
            "timestamp": mock_server.iso(now - 180),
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
        {
            "id": "pj-2",
            "timestamp": mock_server.iso(now - 940),
            "job": "ClarisWorks Flyer",
            "source": "lpd",
            "queue": "Brother_MFC-L8900CDW",
            "destination": "cups:Brother_MFC-L8900CDW",
            "destination_label": "Brother MFC-L8900CDW",
            "status": "completed",
            "bytes": 124680,
            "path": None,
            "cups_job_id": 42,
            "error": None,
        },
    ]

    m.caps["bluetooth"] = True
    m.roms = [
        {"sha256": "0" * 64, "kind": "quadra800", "family": "quadra800", "label": "Quadra 800 ROM",
         "models": "Quadra 610, 650 and 800", "bytes": 1 << 20},
        {"sha256": "1" * 64, "kind": "ati-radeon-9800", "family": "powermac-g5", "label": "ATI Radeon 9800 Mac FCode ROM",
         "models": "Power Mac G5 (AGP / QEMU)", "bytes": 128 << 10},
        {"sha256": "e" * 64, "kind": "pippin", "family": "pippin", "label": "Apple Pippin Kinka 1.3 ROM",
         "models": "Apple / Bandai Pippin Atmark & @WORLD", "bytes": 1 << 20},
    ]

    # Scrub 0.2.0-dev from seeded logs
    for src_name, lines in m.logs.items():
        m.logs[src_name] = [
            line.replace("0.2.0-dev", __version__)
            .replace("0.2.0", __version__)
            .replace("os921", "os922-mega-deluxe-v7")
            .replace("9.2.0-rb3", "9.2.0-rb22")
            for line in lines
        ]

    # Patch validation_context to include machine_guest_os
    def patched_vc():
        w, h, _ = m.host_mode()
        g = m.graphics_json()
        return hschema.ValidationContext(
            machines=set(m.machines),
            machine_names={k: v["name"] for k, v in m.machines.items()},
            machine_families={k: v.get("family", "powermac") for k, v in m.machines.items()},
            machine_guest_os={k: v.get("guest_os", "classic") for k, v in m.machines.items()},
            host_modes=[f"{mw}x{mh}@{mr}" for mw, mh, mr in m.host_modes],
            capabilities={**m.caps, "second_display": m.applied.get("machine.active") == "os81-deluxe-v2"},
            display_ports=("Virtual-1", "Virtual-2"),
            second_modes=["1024x768@60", "800x600@60"],
            media_cds={x["id"]: x["label"] for x in m.MEDIA if x["can_insert"]},
            display_mode=(w, h),
            values=dict(m.desired),
            graphics={
                "available": g["available"],
                "reason": g["unavailable_reason"],
                "message": g["unavailable_message"],
                "ati_screen": m.ati_screen(m.desired),
            },
        )

    m.validation_context = patched_vc

    # Patch bluetooth_json with simulated devices
    def patched_bt():
        return {
            "available": True,
            "state": "on",
            "enabled": m.desired["bluetooth.enabled"],
            "powered": True,
            "blocked": None,
            "scanning": False,
            "adapter": {"address": "00:1A:7D:DA:71:13", "name": "retroboot"},
            "devices": [
                {
                    "address": "C8:2B:96:1A:4E:05",
                    "name": "Magic Trackpad",
                    "kind": "trackpad",
                    "kind_label": "Trackpad",
                    "paired": True,
                    "connected": True,
                    "battery": 78,
                    "signal": 4,
                },
                {
                    "address": "C8:2B:96:1A:4E:01",
                    "name": "Bluetooth Keyboard",
                    "kind": "keyboard",
                    "kind_label": "Keyboard",
                    "paired": False,
                    "connected": False,
                    "battery": None,
                    "signal": 4,
                },
                {
                    "address": "C8:2B:96:1A:4E:02",
                    "name": "Wireless Mouse",
                    "kind": "mouse",
                    "kind_label": "Mouse",
                    "paired": False,
                    "connected": False,
                    "battery": None,
                    "signal": 3,
                },
            ],
            "pairing": None,
            "assistant": {
                "active": False,
                "looking_for": None,
                "stage": None,
                "offer": m.desired["bluetooth.offer_keyboard_setup"],
            },
            "reason": None,
        }

    m.bluetooth_json = patched_bt

    update_status = manual_update_status()

    orig_status_json = m.status_json

    def patched_status_json() -> dict:
        d = orig_status_json()
        d["host"]["version"] = __version__
        active_id = m.applied.get("machine.active")
        if active_id == "os81-deluxe-v2":
            d["display"]["outputs"] = [
                {"connector": "Virtual-1", "role": "primary", "on": True, "mode": [1280, 800, 60]},
                {"connector": "Virtual-2", "role": "mirror", "on": True, "mode": [1024, 768, 60]},
            ]
        active_m = m.machines.get(active_id) or {}
        if active_m:
            d["guest"]["machine"] = active_id
            d["guest"]["machine_name"] = active_m.get("name", active_id)
            d["guest"]["system"] = active_m.get("system", d["guest"].get("system"))
            d["guest"]["family"] = active_m.get("family", "powermac")
            d["guest"]["cpu"] = active_m.get("cpu_label")
            d["graphics"]["family"] = active_m.get("family", "powermac")
        d["versions"] = version_rows(__version__)
        d["update"] = update_status
        return d

    m.status_json = patched_status_json

    # Serve real Mega Deluxe v7 Finder frame for live screen previews & WebSocket stream
    finder_path = MAIN_REPO / "private" / "releases" / "mega-deluxe-v7" / "finder-mega-deluxe-v7.png"
    if not finder_path.is_file():
        finder_path = OUT_DIR / finder_path.name
    finder_w, finder_h = verify_png(finder_path)
    finder_png = finder_path.read_bytes()
    orig_screenshot = m.screenshot

    def patched_screenshot(what: str) -> bytes:
        if m.guest["state"] == "running" and what in ("guest", "composed"):
            return finder_png
        return orig_screenshot(what)

    m.screenshot = patched_screenshot

    # Patch Handler subclass to serve /api/v1/update and /api/v1/screen/stream over WSS
    def _ws_send(conn, opcode: int, payload: bytes) -> None:
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(n)
        elif n < 65536:
            header.append(126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", n))
        conn.sendall(bytes(header) + payload)

    def _ws_recv(conn) -> tuple[int, bytes] | None:
        b = conn.recv(2)
        if len(b) < 2:
            return None
        opcode = b[0] & 0x0F
        masked = bool(b[1] & 0x80)
        length = b[1] & 0x7F
        if length == 126:
            ext = conn.recv(2)
            if len(ext) < 2:
                return None
            length = struct.unpack("!H", ext)[0]
        elif length == 127:
            ext = conn.recv(8)
            if len(ext) < 8:
                return None
            length = struct.unpack("!Q", ext)[0]
        mask = conn.recv(4) if masked else b""
        data = bytearray()
        while len(data) < length:
            chunk = conn.recv(length - len(data))
            if not chunk:
                return None
            data.extend(chunk)
        if masked:
            for i in range(length):
                data[i] ^= mask[i % 4]
        return opcode, bytes(data)

    class ManualHandler(mock_server.Handler):
        mock = m

        def _dispatch(self, method: str):
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/api/v1/update" and method == "GET":
                return self._json(200, update_status)
            if url.path == "/api/v1/bluetooth/scan" and method == "POST":
                return self._json(200, {"scanning": False})
            if url.path == "/api/v1/screen/stream" and method == "GET":
                key = self.headers.get("Sec-WebSocket-Key")
                if key:
                    accept = base64.b64encode(
                        hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
                    ).decode()
                    self.send_response(101, "Switching Protocols")
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.send_header("Sec-WebSocket-Accept", accept)
                    self.end_headers()
                    self.close_connection = True
                    try:
                        # Wait for client hello
                        _ws_recv(self.connection)
                        _ws_send(self.connection, 1, json.dumps({
                            "t": "hello",
                            "v": 1,
                            "mode": "control",
                            "viewer": "v1",
                            "machine": "Mac OS 9.2.2 Mega Deluxe v7",
                            "hostname": "retroboot",
                            "source": "composed",
                            "swap": False,
                        }).encode())
                        _ws_send(self.connection, 1, json.dumps({
                            "t": "surface",
                            "gen": 1,
                            "w": finder_w,
                            "h": finder_h,
                            "view": "guest",
                            "kind": "guest",
                        }).encode())
                        frame_hdr = struct.pack("<BBHIII", 0x46, 1, 1, 1, 1, 0)
                        tile_hdr = struct.pack("<HHHHB3sI", 0, 0, finder_w, finder_h, 2, b"\x00\x00\x00", len(finder_png))
                        _ws_send(self.connection, 2, frame_hdr + tile_hdr + finder_png)
                        # Keep stream open until client closes
                        while True:
                            msg = _ws_recv(self.connection)
                            if msg is None or msg[0] == 8:
                                break
                    except (OSError, ssl.SSLError):
                        pass
                    return
            super()._dispatch(method)

    return mock_server, m, ManualHandler


def create_self_signed_cert(tmp: Path) -> tuple[Path, Path]:
    cert = tmp / "cert.pem"
    key = tmp / "key.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048",
            "-keyout", str(key), "-out", str(cert),
            "-days", "1", "-nodes",
            "-subj", "/CN=127.0.0.1",
            "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert, key


def capture_web(chrome: str, url: str, out: Path, size: tuple[int, int], scale: float) -> None:
    with tempfile.TemporaryDirectory(prefix="rb-manual-chrome-") as profile:
        shell = "headless_shell" in chrome or "headless-shell" in chrome
        cmd = [
            chrome,
            *([] if shell else ["--headless=new"]),
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--ignore-certificate-errors",
            f"--user-data-dir={profile}",
            f"--window-size={size[0]},{size[1]}",
            f"--force-device-scale-factor={scale}",
            "--virtual-time-budget=5000",
            f"--screenshot={out}",
            url,
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)


def capture_web_group(platinum_bundle: Path | None = None, win98_bundle: Path | None = None) -> None:
    group, shots = ("F", GROUP_F_SHOTS) if win98_bundle else ("C", GROUP_C_SHOTS)
    label = win98_bundle or platinum_bundle or "built-in Platinum fallback"
    print(f"=== Group {group}: Web Management UI Screenshots ({label}) ===")
    chrome = find_chrome()
    print(f"  Using browser: {chrome}")
    mock_server, m, handler_cls = build_manual_mock(platinum_bundle, win98_bundle)
    port = free_port()

    with tempfile.TemporaryDirectory(prefix="rb-manual-tls-") as td:
        cert, key = create_self_signed_cert(Path(td))
        httpd = mock_server.Server(("127.0.0.1", port), handler_cls)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)

        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"https://127.0.0.1:{port}"
        try:
            ssl_unverified = ssl._create_unverified_context()
            for _ in range(50):
                try:
                    urllib.request.urlopen(base + "/api/v1/session", timeout=1, context=ssl_unverified).read()
                    break
                except OSError:
                    time.sleep(0.1)

            for out_name, route, size, scale, paired in shots:
                if route == "/#/machine":
                    for key in ("system.lid_battery", "system.lid_ac"):
                        m.desired[key] = m.applied[key] = "suspend"
                if win98_bundle:
                    m.show_update = route == "/#/update"
                else:
                    active = {"web-machine.png": "osx-tiger", "web-display.png": "os81-deluxe-v2"}.get(
                        out_name, "os922-mega-deluxe-v7")
                    m.caps["second_display"] = out_name == "web-display.png"
                    m.desired["machine.active"] = m.applied["machine.active"] = active
                login = "__mock/login?name=Desk%20PC&" if win98_bundle else "__mock/login?"
                url = (
                    f"{base}/{login}next={urllib.parse.quote(route, safe='')}"
                    if paired
                    else f"{base}{route}"
                )
                dst = OUT_DIR / out_name
                capture_web(chrome, url, dst, size, scale)
                w, h = verify_png(dst)
                print(f"  [{group}-web ] {out_name:34s} <- {route:15s} ({w}x{h}, scale={scale})")
        finally:
            httpd.shutdown()
            httpd.server_close()


# ---------------------------------------------------------------------------
# Group D — 13 Fresh Local Platinum Panel Renders (rbui-render)
# ---------------------------------------------------------------------------

def _pure_qr_matrix(text: str) -> list[str]:
    """Minimal pure-Python QR Code (Version 2-M, 25x25, byte mode up to 26 bytes) fallback."""
    data = text.encode("utf-8")
    if len(data) > 26:
        raise ValueError(f"QR payload too long for Version 2-M: {len(data)}")

    # GF(256) with primitive polynomial 0x11D
    exp = [0] * 512
    log = [0] * 256
    v = 1
    for i in range(255):
        exp[i] = v
        log[v] = i
        v <<= 1
        if v & 0x100:
            v ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]

    def gf_mul(a: int, b: int) -> int:
        return 0 if a == 0 or b == 0 else exp[log[a] + log[b]]

    # Generator polynomial for 16 EC codewords (Version 2-M: 28 data + 16 EC = 44)
    gen = [1]
    for i in range(16):
        ng = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            ng[j] ^= g
            ng[j + 1] ^= gf_mul(g, exp[i])
        gen = ng

    # Encode byte mode bitstream
    bits: list[int] = []
    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)
    push(len(data), 8)
    for b in data:
        push(b, 8)
    push(0, min(4, 28 * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    codewords = [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits), 8)]
    pad_bytes = (0xEC, 0x11)
    pi = 0
    while len(codewords) < 28:
        codewords.append(pad_bytes[pi % 2])
        pi += 1

    # Reed-Solomon remainder
    rem = list(codewords) + [0] * 16
    for i in range(28):
        coef = rem[i]
        if coef != 0:
            for j, g in enumerate(gen):
                rem[i + j] ^= gf_mul(g, coef)
    all_cw = codewords + rem[28:]

    n = 25
    grid: list[list[int | None]] = [[None] * n for _ in range(n)]
    reserved = [[False] * n for _ in range(n)]

    def place_finder(ox: int, oy: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                x, y = ox + dx, oy + dy
                if 0 <= x < n and 0 <= y < n:
                    if dx in (-1, 7) or dy in (-1, 7):
                        val = 0
                    elif dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4):
                        val = 1
                    else:
                        val = 0
                    grid[y][x] = val
                    reserved[y][x] = True

    place_finder(0, 0)
    place_finder(n - 7, 0)
    place_finder(0, n - 7)

    # Alignment pattern at (18, 18)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            x, y = 18 + dx, 18 + dy
            val = 1 if (abs(dx) == 2 or abs(dy) == 2 or (dx == 0 and dy == 0)) else 0
            grid[y][x] = val
            reserved[y][x] = True

    # Timing patterns & dark module
    for i in range(8, n - 8):
        val = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            grid[6][i] = val
            reserved[6][i] = True
        if not reserved[i][6]:
            grid[i][6] = val
            reserved[i][6] = True
    grid[17][8] = 1
    reserved[17][8] = True

    # Reserve format info cells
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][n - 1 - i] = True
        reserved[n - 1 - i][8] = True

    # Place data bits zig-zag
    bit_stream = [(cw >> s) & 1 for cw in all_cw for s in range(7, -1, -1)]
    bi = 0
    col = n - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows_iter = range(n - 1, -1, -1) if up else range(n)
        for row in rows_iter:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    grid[row][c] = bit_stream[bi] if bi < len(bit_stream) else 0
                    bi += 1
        col -= 2
        up = not up

    # Mask 0: (r + c) % 2 == 0 (standard, clear, valid) — evaluate all 8 masks for best penalty
    def apply_mask(mask_id: int) -> list[list[int]]:
        fns = [
            lambda r, c: (r + c) % 2 == 0,
            lambda r, c: r % 2 == 0,
            lambda r, c: c % 3 == 0,
            lambda r, c: (r + c) % 3 == 0,
            lambda r, c: (r // 2 + c // 3) % 2 == 0,
            lambda r, c: ((r * c) % 2 + (r * c) % 3) == 0,
            lambda r, c: (((r * c) % 2 + (r * c) % 3) % 2) == 0,
            lambda r, c: (((r + c) % 2 + (r * c) % 3) % 2) == 0,
        ]
        fn = fns[mask_id]
        mgrid = [[0] * n for _ in range(n)]
        for r in range(n):
            for c in range(n):
                val = grid[r][c] or 0
                if not reserved[r][c] and fn(r, c):
                    val ^= 1
                mgrid[r][c] = val
        # Format bits for EC=M (00) + mask_id
        data5 = (0b00 << 3) | mask_id
        rem10 = data5 << 10
        for s in range(14, 9, -1):
            if rem10 & (1 << s):
                rem10 ^= 0x537 << (s - 10)
        fmt = ((data5 << 10) | rem10) ^ 0x5412
        for i in range(6):
            bit = (fmt >> i) & 1
            mgrid[8][i] = bit
            mgrid[n - 1 - i][8] = bit
        for i in range(6, 8):
            bit = (fmt >> i) & 1
            mgrid[8][i + 1] = bit
            mgrid[n - 1 - i][8] = bit
        mgrid[8][n - 8] = (fmt >> 7) & 1
        mgrid[7][8] = (fmt >> 8) & 1
        for i in range(9, 15):
            bit = (fmt >> i) & 1
            mgrid[14 - i][8] = bit
            mgrid[8][n - 15 + i] = bit
        return mgrid

    def penalty(mg: list[list[int]]) -> int:
        score = 0
        for line in mg + [[mg[r][c] for r in range(n)] for c in range(n)]:
            run = 1
            for i in range(1, n):
                if line[i] == line[i - 1]:
                    run += 1
                else:
                    if run >= 5:
                        score += 3 + (run - 5)
                    run = 1
            if run >= 5:
                score += 3 + (run - 5)
        dark = sum(sum(r) for r in mg)
        score += abs((dark * 100) // (n * n) - 50) // 5 * 10
        return score

    best = min((apply_mask(m) for m in range(8)), key=penalty)
    return ["".join("1" if cell else "0" for cell in row) for row in best]


async def generate_group_d_docs(doc_dir: Path) -> list[tuple[str, str]]:
    if not hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity = lambda _pid, _mask: None  # type: ignore[attr-defined]
    if not hasattr(os, "sched_getaffinity"):
        os.sched_getaffinity = lambda _pid: {0}  # type: ignore[attr-defined]

    sys.path.insert(0, str(WORKTREE / "hostd"))
    sys.path.insert(0, str(WORKTREE / "hostd" / "tests"))

    import helpers  # noqa: E402
    from retroboot import bluetooth as bt_mod, schema, security as sec_mod  # noqa: E402
    from retroboot.hostd import Hostd  # noqa: E402
    from retroboot.panel import (  # noqa: E402
        bluetooth as bt_panel,
        controller as c,
        g5_oobe,
        oobe,
        pippin_oobe,
        update as upd_panel,
    )

    # Ensure QR code renders even without python3-qrcode installed
    if sec_mod.qr_matrix("https://192.168.1.50/") is None:
        sec_mod.qr_matrix = lambda text, border=0: _pure_qr_matrix(text)  # type: ignore[assignment]
        c.qr_matrix = sec_mod.qr_matrix

    td, root = helpers.scratch()
    try:
        pkg = helpers.make_package(root)
        man = json.loads((pkg / "manifest.json").read_text())
        man["sources"] = {"qemu": {"tag": "v11.0.2"}}
        (pkg / "manifest.json").write_text(json.dumps(man))
        helpers.make_m68k_package(root)
        # 1. Mac OS 9.2.2 Mega Deluxe v7
        d9 = root / "var/lib/retroboot/machines/os922-mega-deluxe-v7"
        d9.mkdir(parents=True, exist_ok=True)
        with open(d9 / "disk.img", "wb") as f:
            f.truncate(8 * 1024 * 1024)
        (d9 / "machine.json").write_text(json.dumps({
            "schema_version": 1,
            "id": "os922-mega-deluxe-v7",
            "name": "Mac OS 9.2.2 Mega Deluxe v7",
            "os_version": "9.2.2",
            "disk": "disk.img",
        }))
        (d9 / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))

        # 2. Mac OS 8.1 Deluxe v2 (68k)
        helpers.make_quadra_machine(root, "os81-deluxe-v2", "Mac OS 8.1 Deluxe v2", os_version="8.1")

        # 3. Mac OS X 10.4.11 Tiger
        dx = root / "var/lib/retroboot/machines/osx-tiger"
        dx.mkdir(parents=True, exist_ok=True)
        with open(dx / "disk.img", "wb") as f:
            f.truncate(8 * 1024 * 1024)
        (dx / "machine.json").write_text(json.dumps({
            "schema_version": 3,
            "id": "osx-tiger",
            "name": "Mac OS X 10.4.11 Tiger",
            "os_version": "10.4.11",
            "family": "powermac",
            "guest_os": "macosx-10.4",
            "nvram": "nvram.img",
            "disk": "disk.img",
            "template": {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"},
        }))
        (dx / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))

        cfg = helpers.make_config(root)
        cfg.https_port = 443
        cfg.bluetooth_backend = "fake"
        app = Hostd(cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.settings.set_desired_and_applied(
            {"machine.active": "os922-mega-deluxe-v7"},
            schema.ValidationContext(
                machines={"os922-mega-deluxe-v7", "os81-deluxe-v2", "osx-tiger"},
                machine_families={"os922-mega-deluxe-v7": "powermac", "os81-deluxe-v2": "quadra800", "osx-tiger": "powermac"},
                machine_guest_os={"os922-mega-deluxe-v7": "classic", "os81-deluxe-v2": "classic", "osx-tiger": "macosx-10.4"},
                check_capabilities=False,
            ),
        )
        app.presenter.display = {
            "device": "/dev/dri/card0",
            "driver": "bochs-drm",
            "connector": "Virtual-1",
            "mode": [1280, 800, 60],
            "modes": [[1920, 1080, 60], [1280, 800, 60], [1024, 768, 60]],
            "suggested_scale": 1,
        }
        app.presenter.hello = {"version": 1}

        class _StubWeb:
            fingerprint = "4F:1C:2B:88:0E:D1:7A:63:9C:41:5B:22:E0:8F:31:C6:77:0A:B9:5E:12:D4:6F:83:A1:3C:58:E9:07:B2:9A:E2"

            @staticmethod
            def url_for(addr: str) -> str:
                return f"https://{addr}/"

        try:
            app.web.tls()
        except ModuleNotFoundError:
            app.web = _StubWeb()

        # Example IP 192.168.1.50 and example pairing code 246810
        async def addresses():
            return ["192.168.1.50"]

        async def primary_address():
            return "192.168.1.50"

        async def wifi_hw():
            return {"label": "Realtek RTL8821CE 802.11ac"}

        app.network.all_addresses = addresses
        app.network.primary_address = primary_address
        app.network.wifi_hardware = wifi_hw

        app.pairing.code = "246810"
        app.pairing.code_expires = app.pairing.clock() + 300

        app.webproxy.available = lambda: True
        app.webproxy.state = "running"
        app.webproxy.stats = {"counts": {"pages": 42}}

        p = app.panel

        # 36. Network & Web Access
        net = c.NetworkWeb(p)
        await asyncio.sleep(0.2)
        net.addresses = ["192.168.1.50"]
        net.primary = "192.168.1.50"
        net.wifi_hw = {"label": "Realtek RTL8821CE 802.11ac"}
        # Override pairing code display if needed so 246 810 or 2 4 6 8 1 0 matches
        net_doc = net.doc()

        # 37. Startup Disk (Mega Deluxe v7 running, Mac OS 8.1, Tiger)
        app.supervisor.machine = app.machines.get("os922-mega-deluxe-v7")
        app.supervisor.state = "running"
        # Ensure sup.active is True for StartupDisk's running check
        orig_sup_cls = type(app.supervisor)
        sd_doc = None
        if not app.supervisor.active:
            class _RunningProxy:
                def __init__(self, real):
                    self._real = real
                def __getattr__(self, name):
                    if name == "active":
                        return True
                    return getattr(self._real, name)
            saved_sup = app.supervisor
            app.supervisor = _RunningProxy(saved_sup)
            sd = c.StartupDisk(p, back=lambda: None, selected="os922-mega-deluxe-v7")
            sd_doc = sd.doc()
            app.supervisor = saved_sup
        else:
            sd = c.StartupDisk(p, back=lambda: None, selected="os922-mega-deluxe-v7")
            sd_doc = sd.doc()

        from retroboot.panel.usb import UsbDevices
        usb = UsbDevices(p, back=lambda: None)
        usb.state = {"name": "Mac OS 9.2.2", "reason": "",
                     "note": "This Mac needs the USB extensions and a compatible USB 1.1 device driver (OHCI).",
                     "devices": [
                         {"id": "a" * 32, "name": "USB Flash Drive (46f4:0001, port 1-1)", "reason": "", "attached": False},
                         {"id": "b" * 32, "name": "USB Keyboard (0627:0001, port 2-1)", "attached": False,
                          "reason": "Host input is reserved for controls and recovery."},
                     ]}
        usb.selected = "a" * 32

        # 38. Display & Sound (Monitor tab)
        ds = c.DisplaySound(p, page="monitor")
        ds_doc = ds.doc()
        app.settings.applied["machine.active"] = app.settings.desired["machine.active"] = "osx-tiger"
        original_display = app.presenter.display
        app.presenter.display = {**original_display, "mode": [1920, 1080, 60], "suggested_scale": 2, "scale": 2}
        osx_display_doc = c.DisplaySound(p, page="monitor").doc()
        app.presenter.display = original_display
        app.presenter.display["outputs"] = [
            {"connector": "Virtual-1", "role": "primary", "on": True, "mode": [1280, 800, 60]},
            {"connector": "Virtual-2", "role": "extended", "on": True, "mode": [1024, 768, 60],
             "modes": [[1024, 768, 60], [800, 600, 60]]},
        ]
        app.settings.applied["machine.active"] = app.settings.desired["machine.active"] = "os81-deluxe-v2"
        app.settings.applied["display.desktop"] = app.settings.desired["display.desktop"] = "extend"
        screens_doc = c.DisplaySound(p, page="screens").doc()
        app.settings.applied["machine.active"] = app.settings.desired["machine.active"] = "os922-mega-deluxe-v7"
        app.settings.applied["display.desktop"] = app.settings.desired["display.desktop"] = "mirror"
        del app.presenter.display["outputs"]
        # Display & Sound (Keyboard & Mouse tab): recovery-key choices (GitHub issue #12)
        # and the Close button (#11); a fresh render replaces the 3.2.0 live capture.
        km_doc = c.DisplaySound(p, page="keyboard").doc()

        # 39. Software Update
        app.updates.public = manual_update_status

        async def _noop_scan_usb():
            return []
        app.updates.scan_usb = _noop_scan_usb
        orig_auto_check = upd_panel.SoftwareUpdate._auto_check
        upd_panel.SoftwareUpdate._auto_check = lambda self: None  # type: ignore[method-assign]
        try:
            su = upd_panel.SoftwareUpdate(p)
        finally:
            upd_panel.SoftwareUpdate._auto_check = orig_auto_check  # type: ignore[method-assign]
        su.scanning = False
        su_doc = su.doc()
        request = upd_panel.ConfirmRestartUpdate(p, manual_update_status()["current"]["version"])
        offer = {"guest": "Windows 3.11 for Workgroups Deluxe", "token": "sample"}
        blocked = upd_panel.UpdateBlocked(p, request, offer)
        force = upd_panel.UpdateBlocked(p, request, offer, confirming=True)

        # 40. Bluetooth (simulated paired + available devices via FakeBackend.demo)
        app.bluetooth = bt_mod.Bluetooth(app, backend=bt_mod.FakeBackend.demo())
        app.bluetooth.backend.powered = True
        app.bluetooth.backend.discovering = True
        bt_scr = bt_panel.BluetoothDevices(p)
        bt_doc = bt_scr.doc()

        # 41. Diagnostics (example address, with example host GPU / VRAM / 3D status)
        saved_host_gfx = getattr(app, "host_graphics", None)
        app.host_graphics = lambda: {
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
                "renderer": "AMD Radeon 890M",
                "version": "4.6 (Core Profile)",
                "reason": "Hardware 3D acceleration is supported (AMD Radeon 890M).",
            },
        }
        try:
            diag = c.Diagnostics(p)
            await asyncio.sleep(0.2)
            diag.addresses = ["192.168.1.50"]
            diag_doc = diag.doc()
        finally:
            if saved_host_gfx is None:
                delattr(app, "host_graphics")
            else:
                app.host_graphics = saved_host_gfx

        # 46. Speed Limit (live emulator CPU speed limiter)
        class _StubCpuLimit:
            @staticmethod
            def available() -> bool:
                return True

            @staticmethod
            def public() -> dict:
                return {
                    "available": True,
                    "limit_pct": 75,
                    "active": True,
                    "effective_quota": "75%",
                    "waiting_for_boot": False,
                }

        saved_cpulim = app.cpulimit
        app.cpulimit = _StubCpuLimit()
        saved_desired_lim = app.settings.desired.get("machine.cpu_limit")
        app.settings.desired["machine.cpu_limit"] = 75
        saved_sup = app.supervisor

        class _RunningSpeedProxy:
            def __init__(self, real):
                self._real = real

            def __getattr__(self, name):
                if name == "active":
                    return True
                if name == "paused":
                    return False
                if name == "_guest_load":
                    return lambda: type("_GL", (), {"utilization": staticmethod(lambda _now, _win: 0.72)})()
                return getattr(self._real, name)

        app.supervisor = _RunningSpeedProxy(saved_sup)
        speed_scr = c.SpeedLimit(p, back=lambda: None)
        speed_scr.cpu.sample = lambda: 0.24
        speed_doc = speed_scr.doc()
        app.supervisor = saved_sup
        app.cpulimit = saved_cpulim
        if saved_desired_lim is None:
            app.settings.desired.pop("machine.cpu_limit", None)
        else:
            app.settings.desired["machine.cpu_limit"] = saved_desired_lim

        # Synthetic setup data. Do not scan a real network or an attached disk.
        from unittest.mock import patch
        from types import SimpleNamespace
        from retroboot.panel import installer, picker
        from retroboot.catalog import validate_catalog
        from retroboot.jobs import Job
        from test_310_panel import PUBLIC_CATALOG

        choose_doc = oobe.ChooseSystemScreen(p, back=lambda: None).doc()
        ip = installer.InstallerPanel(app)
        ip.st.target = {"path": "/dev/example", "model": "Example SSD", "size_bytes": 48 * 1024**3,
                        "serial": "EXAMPLE0421", "is_boot_medium": False, "transport": "NVMe",
                        "contents": "Empty", "removable": False}
        with (patch.object(app, "loop", SimpleNamespace(create_task=lambda coro: coro.close())),
              patch.object(installer, "keyboard_present", return_value=True)):
            hardware = installer.HardwareCheck(ip)
            ip.st.disks = [ip.st.target]
            hardware.wifi = {"label": "802.11ac"}
            hardware.addresses = []
            hardware_doc = hardware.doc()
        disk_doc = installer.Destination(ip).doc()
        erase_doc = installer.EraseConfirm(ip).doc()
        disk = ip.st.target
        ip.st.disks = [dict(disk, mode=mode, key="usb#" + mode, model=label, device="Example USB",
                            size_bytes=23 * 1024**3, usb_identity="example")
                       for mode, label in (("portable", "Run from USB"), ("images", "Save Images to USB"))] + [disk]
        ip.st.target = None
        usb_doc = installer.Destination(ip).doc()
        ip.st.target, ip.st.disks = disk, [disk]
        ps = ip.st.picker = picker.Picker(ip)
        ps.loading = asyncio.current_task()
        ps.status.update({k: {"state": "ready"} for k in ("catalog", "disc", "usb")})
        entries = validate_catalog(json.loads(PUBLIC_CATALOG.read_text()))
        ps.found.update(picker.hosted_choices([("catalog", entries, "https://example.com/", None)], []))
        ps._recommend()
        systems = picker.ChooseMacs(ip)
        ip.st.plan = picker.plan_install(ps, app)
        first = ip.st.plan[0]
        transfer = Job(id="example", kind="installer.install", resources=())
        transfer.update(.45, "Mac OS 9.2.2 Mega Deluxe v7\n50% · 2.0 of 4.0 GB · 20 MB/s · 1 min 42 sec left")
        ip.st.download = asyncio.current_task()
        progress = installer.InstallProgress(ip, transfer, "Installing RetroBoot", None)
        progress.started -= 102
        progress_doc = progress.doc()
        ip.st.download = None
        ip.st.results[first["key"]] = {"state": "installed"}
        with (patch.object(app, "_guessed_timezone", "America/New_York"),
              patch.object(c, "_local_clock", return_value="10:15 AM")):
            zone_doc = installer.InstallSettings(ip, systems).doc()
        with (patch.object(app, "loop", None), patch.object(app.machines, "list", return_value=[]),
              patch.object(app.bluetooth, "capable", return_value=True)):
            welcome = oobe.OobeWelcome(p)
            welcome.addresses = []
            welcome.wifi = {"label": "Wi-Fi"}
            welcome_doc = welcome.doc()

        # 43. G5 Hardware & Graphics screen for Mac OS X 10.4 Tiger + Radeon 9800
        class _StubG5Graphics:
            @staticmethod
            def hardware_ready() -> bool:
                return True

            @staticmethod
            def status() -> dict:
                return {
                    "ok": True,
                    "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                    "render_node": "/dev/dri/renderD128",
                }

        class _StubRoms:
            def __init__(self, present: set[str]):
                self._present = present

            def available(self, kind: str) -> bool:
                return kind in self._present

        app.g5_graphics = _StubG5Graphics()
        app.roms = _StubRoms(set())  # Show "Next step lets you download or copy ROM"

        async def _noop_g5_sel(_fam: str, _opts: dict) -> None:
            return None

        g5_scr = g5_oobe.G5HardwareGraphicsScreen(
            p,
            "Mac OS X 10.4.11 Tiger",
            back=lambda: None,
            on_selected=_noop_g5_sel,
            initial_family="powermac-g5",
            initial_graphics="ati-radeon9800",
            initial_cpus=2,
            initial_ram_mb=2048,
            os_version="10.4.11",
        )
        g5_doc = g5_scr.doc()

        # 44. Apple / Bandai Pippin 6-step OOBE Wizard (Step 1)
        pip_wiz_scr = pippin_oobe.PippinWelcomeScreen(p, back=lambda: None)
        pip_wiz_doc = pip_wiz_scr.doc()

        # 45. Controller-navigable Pippin Game Chooser
        class _StubPippinCatalog:
            @staticmethod
            def list_installed() -> list[dict]:
                return [
                    {
                        "id": "racing-days",
                        "title": "Racing Days",
                        "file_name": "Racing_Days.iso",
                        "region_label": "USA",
                        "size_bytes": 412 * 1024 * 1024,
                        "active": True,
                    },
                    {
                        "id": "super-marathon",
                        "title": "Super Marathon",
                        "file_name": "Super_Marathon.iso",
                        "region_label": "USA",
                        "size_bytes": 380 * 1024 * 1024,
                        "active": False,
                    },
                    {
                        "id": "gundam-tactics",
                        "title": "Gundam Tactics Mobility Fleet 0079",
                        "file_name": "Gundam_Tactics.iso",
                        "region_label": "Japan",
                        "size_bytes": 520 * 1024 * 1024,
                        "active": False,
                    },
                ]

        app.pippin_catalog = _StubPippinCatalog()
        app.roms = _StubRoms({"pippin"})
        app.presenter.gamepads = [
            {"name": "Xbox Wireless Controller", "bus": "bluetooth", "battery": 84},
        ]
        pip_chooser_scr = pippin_oobe.PippinGameChooser(p, back=lambda: None, selected="racing-days")
        pip_chooser_doc = pip_chooser_scr.doc()

        # 47. AppleJack button chart (Controller Mapping > All AppleJack Buttons, GitHub issue #14)
        # with a numbered-button pad (presenter layout "joystick") connected.
        app.presenter.gamepads = [
            {"name": "Logitech Dual Action", "bus": "usb", "layout": "joystick"},
        ]
        pip_buttons_doc = pippin_oobe.PippinButtonsScreen(p, back=lambda: None).doc()

        app.laptop.power = {"batteries": 1, "ac": True, "battery": {"percent": 0}}
        app.laptop.can_suspend_on_lid = lambda: True
        app.settings.applied.update({"system.lid_ac": "suspend", "system.lid_battery": "suspend"})
        # Synthetic running Quadra with a local saved position.
        helpers.make_quadra_machine(root, "demo-755", "Mac OS 7.5.5 Deluxe", os_version="7.5.5")
        app.supervisor.machine = app.machines.get("demo-755")
        app.supervisor.state = "running"
        app.supervisor.finder_seen = True
        app.settings.applied["share.enabled"] = False
        state_screen = c.SaveStates(p, app.supervisor.machine)
        state_screen.info = {"created": "2026-12-17T15:08:00.000Z"}
        docs = [
            ("panel-save-states.png", state_screen.doc()),
            ("panel-battery.png", c.BatterySettings(p).doc()),
            ("panel-network-web-access.png", net_doc),
            ("panel-startup-disk.png", sd_doc),
            ("panel-direct-usb.png", usb.doc()),
            ("panel-display-sound.png", ds_doc),
            ("panel-display-osx.png", osx_display_doc),
            ("panel-displays.png", screens_doc),
            ("panel-keyboard-mouse.png", km_doc),
            ("panel-speed-limit.png", speed_doc),
            ("panel-software-update.png", su_doc),
            ("panel-update-blocked.png", blocked.doc()),
            ("panel-update-force.png", force.doc()),
            ("panel-bluetooth.png", bt_doc),
            ("panel-diagnostics.png", diag_doc),
            ("installer-hardware.png", hardware_doc),
            ("installer-disk.png", disk_doc),
            ("installer-usb.png", usb_doc),
            ("installer-erase.png", erase_doc),
            ("installer-macs.png", systems.doc()),
            ("installer-review.png", installer.ReadyToInstall(ip, systems).doc()),
            ("installer-display.png", installer.DisplayCheck(ip).doc()),
            ("installer-timezone.png", zone_doc),
            ("installer-progress.png", progress_doc),
            ("installer-done.png", installer.Done(ip).doc()),
            ("pi45-first-setup.png", welcome_doc),
            ("oobe-choose-system.png", choose_doc),
            ("oobe-startup-system.png", c.RpiOobeStartupMac(p, back=None).doc()),
            ("oobe-mac-installed.png", c.Installed(p, d9.name).doc()),
            ("oobe-g5-tiger.png", g5_doc),
            ("oobe-pippin-wizard.png", pip_wiz_doc),
            ("pippin-game-chooser.png", pip_chooser_doc),
            ("pippin-applejack-buttons.png", pip_buttons_doc),
        ]
        pairs = []
        for png_name, doc in docs:
            jpath = doc_dir / f"{png_name}.json"
            jpath.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
            pairs.append((png_name, str(jpath)))
        return pairs
    finally:
        td.cleanup()


def build_group_d(platinum_bundle: Path | None = None) -> None:
    label = f"Platinum bundle: {platinum_bundle}" if platinum_bundle else "built-in Platinum fallback"
    print(f"=== Group D: Local Platinum Panel Renders ({label}) ===")
    if not RBUI_RENDER.exists():
        raise SystemExit(f"Missing rbui-render binary: {RBUI_RENDER}")

    env = dict(os.environ)
    if platinum_bundle:
        env["RBUI_ASSETS"] = str(platinum_bundle)
        env["RB_PLATINUM_BUNDLE"] = str(platinum_bundle)
    else:
        env.pop("RBUI_ASSETS", None)
        env.pop("RB_PLATINUM_BUNDLE", None)

    with tempfile.TemporaryDirectory(prefix="rb-manual-panels-") as td:
        td_path = Path(td)
        pairs = asyncio.run(generate_group_d_docs(td_path))
        for png_name, jpath in pairs:
            raw_png = td_path / f"raw-{png_name}"
            desc_raw = subprocess.check_output(
                [
                    str(RBUI_RENDER),
                    jpath,
                    str(raw_png),
                    "--size", "960x540",
                    "--scale", "1",
                    "--background", "checkerboard",
                    "--no-cursor",
                    "--describe",
                ],
                env=env,
                text=True,
            )
            desc = json.loads(desc_raw)
            x, y, w, h = desc["window"]
            pad = 32
            dst = OUT_DIR / png_name
            cw, ch_h = crop_png(raw_png, dst, (x - pad, y - pad, x + w + pad, y + h + pad))
            print(f"  [D-rbui] {png_name:34s} window={w}x{h} -> cropped {cw}x{ch_h}")


GROUP_E_PANELS = ("dialog", "battery", "options", "display", "sound", "keyboard", "bundle", "setup", "editions", "installed", "restart", "erase")


async def generate_group_e_docs(doc_dir: Path) -> None:
    """Real panel documents on a synthetic PC. No guest or host identifiers."""
    from types import SimpleNamespace
    from unittest.mock import patch

    sys.path[:0] = [str(WORKTREE / "hostd"), str(WORKTREE / "hostd" / "tests")]
    from test_310_panel import _FakeApp, _FakeMachine
    from retroboot.panel.controller import BatterySettings, DisplaySound, Installed, MacOptions, Panel, Printers, RetroBootWindow, StartupDisk
    import helpers
    from test_310_panel import PUBLIC_CATALOG, _FakeCatalogs
    from retroboot.catalog import validate_catalog
    from retroboot.panel.win_oobe import WinEditionPickerScreen, WinWelcomeScreen
    from retroboot.panel.update import ConfirmRestartUpdate

    machine = _FakeMachine("win98", "Windows 98 SE Deluxe", os_version="98", guest_os="win98")
    machine.winpc, machine.family, machine.guest_os = True, "winpc", "win98"
    machine.meta["settings"] = {"winpc_ram_mb": 128, "winpc_3d": "auto", "winpc_accel": "auto"}
    machine.settings = lambda: dict(machine.meta["settings"])
    machine.meta["source"] = {"type": "catalog", "template_id": "win-98-deluxe-v10"}
    machine.meta["template"] = {"win9xDisplay": "radeon7000"}
    app = _FakeApp(doc_dir / "hostd", machines=[machine])
    app.updates.restart_id = lambda: "manual-restart"
    app.active_ui_theme = lambda: "win98"
    app.platform.model = "RetroBoot PC"
    app.bluetooth.capable = lambda: True
    app.laptop = SimpleNamespace(can_mute=True, muted=False,
                                 power={"batteries": 1, "ac": True, "battery": {"percent": 0}})
    app._caps["lid_suspend"] = True
    app.settings.applied.update({"system.lid_ac": "suspend", "system.lid_battery": "suspend"})
    app.settings.set_desired_and_applied({"machine.active": machine.id, "printer.enabled": True})
    sup = app.supervisor
    sup.machine, sup.family, sup.active, sup.state = machine, machine.family, True, "running"
    sup.failure = None
    sup.guest_surface = (800, 600)
    sup._guest_load = lambda: SimpleNamespace(utilization=lambda *_: 0.12)

    panel = Panel(app)
    home = RetroBootWindow(panel)
    home.selected = "disk"
    home.cpu.sample = lambda: 0.41
    printers = Printers(panel)
    printers.cups_available = True
    app.catalogs = _FakeCatalogs(validate_catalog(json.loads(PUBLIC_CATALOG.read_text())), app)
    app.import_space = lambda entry: (2 * 1024**3, 42 * 1024**3)
    editions = WinEditionPickerScreen(panel)
    editions.wiz.copyright_accepted = True  # Synthetic view after the notice.
    await helpers.wait_for(lambda: not editions.loading)
    screens = {
        "editions": editions,
        "installed": Installed(panel, machine.id),
        "dialog": home,
        "battery": BatterySettings(panel),
        "options": MacOptions(panel, machine.id, StartupDisk(panel, back=panel.show_recovery)),
        "display": DisplaySound(panel),
        "sound": DisplaySound(panel, page="sound"),
        "keyboard": DisplaySound(panel, page="keyboard"),
        "bundle": printers,
        "setup": WinWelcomeScreen(panel),
        "restart": ConfirmRestartUpdate(panel, manual_update_status()["current"]["label"]),
        "erase": ConfirmRestartUpdate(panel, manual_update_status()["current"]["label"], clean=True),
    }
    with (patch("retroboot.panel.controller.hostinfo.processor_name", return_value="Intel Core"),
          patch("retroboot.panel.controller.os.cpu_count", return_value=4),
          patch("retroboot.panel.controller.hostinfo.memory_text", return_value="4 GB")):
        for name in GROUP_E_PANELS:
            doc = screens[name].doc()
            doc["theme"] = panel._doc_theme(screens[name])
            (doc_dir / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
        machine.guest_os = "win311"
        machine.meta.pop("source", None)
        machine.meta["template"] = {"guestOS": "win311", "win311Display": "rb-vbe-1"}
        machine.name = "Windows 3.11 Deluxe"
        app.presenter.display["mode"] = [1920, 1080, 60]
        app.settings.set_desired_and_applied({"display.win311_size": "800x600"})
        screen = DisplaySound(panel)
        screen.values["display.win311_size"] = "auto"
        screen.values["display.pixel_scale"] = "2"
        doc = screen.doc()
        doc["theme"] = panel._doc_theme(screen)
        (doc_dir / "win311.json").write_text(json.dumps(doc), encoding="utf-8")


def build_group_e(platinum_bundle: Path | None, win98_bundle: Path) -> None:
    print(f"=== Group E: Local Windows Panel Renders ({win98_bundle}) ===")
    if not RBUI_RENDER.is_file():
        raise SystemExit(f"Missing rbui-render binary: {RBUI_RENDER}")
    env = dict(os.environ, RBUI_WIN98_ASSETS=str(win98_bundle))
    if platinum_bundle:
        env["RBUI_ASSETS"] = str(platinum_bundle)
    with tempfile.TemporaryDirectory(prefix="rb-manual-win98-") as td:
        doc_dir = Path(td)
        asyncio.run(generate_group_e_docs(doc_dir))
        for name in (*GROUP_E_PANELS, "win311"):
            dst = OUT_DIR / ("win311-panel-display.png" if name == "win311" else f"win98-panel-{name}.png")
            desc = json.loads(subprocess.check_output([
                str(RBUI_RENDER), str(doc_dir / f"{name}.json"), str(dst),
                "--size", "640x480", "--no-cursor", "--describe",
            ], env=env, text=True))
            x, y, w, h = desc["window"]
            if verify_png(dst) != (640, 480) or x < 0 or y < 0 or x + w > 640 or y + h > 480:
                raise SystemExit(f"Panel does not fit at 640x480: {name}")
            print(f"  [E-rbui] {dst.name:34s} window={w}x{h}")
        dst = OUT_DIR / "win98-feedback-osd.png"
        subprocess.run([str(RBUI_RENDER), "volume:70", str(dst), "--theme", "win98"], env=env, check=True)
        print(f"  [E-rbui] {dst.name:34s} volume={verify_png(dst)}")


def verify_all(include_windows: bool = True) -> None:
    expected = (
        [name for name, _ in GROUP_A_DIALOGS]
        + [name for name, _ in GROUP_A_FULL]
        + [name for name, *_ in GROUP_C_SHOTS]
        + [
            "panel-save-states.png",
            "panel-network-web-access.png",
            "panel-battery.png",
            "panel-startup-disk.png",
            "panel-direct-usb.png",
            "panel-display-sound.png",
            "panel-display-osx.png",
            "panel-keyboard-mouse.png",
            "panel-speed-limit.png",
            "panel-software-update.png",
            "panel-bluetooth.png",
            "panel-diagnostics.png",
            "installer-hardware.png",
            "installer-disk.png",
            "installer-usb.png",
            "installer-erase.png",
            "installer-review.png",
            "installer-macs.png",
            "installer-timezone.png",
            "installer-display.png",
            "installer-progress.png",
            "installer-done.png",
            "pi45-first-setup.png",
            "oobe-choose-system.png",
            "oobe-startup-system.png",
            "oobe-mac-installed.png",
            "oobe-g5-tiger.png",
            "oobe-pippin-wizard.png",
            "pippin-game-chooser.png",
            "pippin-applejack-buttons.png",
        ]
    )
    if include_windows:
        expected.append("win311-panel-display.png")
        expected += [f"win98-panel-{name}.png" for name in GROUP_E_PANELS]
        expected += ["win98-feedback-osd.png"] + [name for name, *_ in GROUP_F_SHOTS]
    assert len(set(expected)) == len(expected), "Duplicate manual image name"
    for name in expected:
        p = OUT_DIR / name
        if not p.is_file():
            raise SystemExit(f"Missing expected output: {p}")
        w, h = verify_png(p)
        if p.stat().st_size == 0:
            raise SystemExit(f"Empty PNG: {p}")
    print(f"\nVerified all {len(expected)} PNG files in {OUT_DIR}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--group", choices=["a", "c", "d", "e", "f"], help="Run only one group (default: all)")
    ap.add_argument(
        "--platinum-bundle",
        help="Path to Apple Platinum + Iconfactory Copland bundle (default: RB_PLATINUM_BUNDLE / RBUI_ASSETS / private/platinum-bundle)",
    )
    ap.add_argument("--win98-bundle", help="Windows icon bundle (RB_WIN98_BUNDLE / RBUI_WIN98_ASSETS / private/win98-bundle)")
    args = ap.parse_args()
    platinum_bundle = resolve_platinum_bundle(args.platinum_bundle)
    win98_bundle = resolve_win98_bundle(args.win98_bundle)
    if not win98_bundle and args.group in ("e", "f"):
        raise SystemExit("Windows captures need --win98-bundle or private/win98-bundle")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.group in (None, "a"):
        build_group_a()
    if args.group in (None, "c"):
        capture_web_group(platinum_bundle)
    if args.group in (None, "d"):
        build_group_d(platinum_bundle=platinum_bundle)
    if win98_bundle and args.group in (None, "e"):
        build_group_e(platinum_bundle, win98_bundle)
    if win98_bundle and args.group in (None, "f"):
        capture_web_group(platinum_bundle, win98_bundle)
    if args.group is None:
        if not win98_bundle:
            print("Skipping Windows screenshots because the private icon bundle is unavailable.")
        verify_all(include_windows=bool(win98_bundle))


if __name__ == "__main__":
    main()
