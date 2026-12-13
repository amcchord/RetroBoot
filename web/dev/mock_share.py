"""Shared folder and media-upload endpoints for the mock API (mock_server.py).

The mock runs hostd's own share service (hostd/retroboot/share.py and macfiles.py,
standard library only) against a scratch folder seeded with small original Mac files,
so the web client meets the real name mapping, decoding, sidecars and refusals.  Mac
OS's open files are simulated: the seeded "Notes" counts as open.  StuffIt expansion
works when The Unarchiver (unar/lsar) is installed.

Environment: RB_MOCK_SHARE=DIR uses DIR instead of a temporary folder (kept as is);
RB_MOCK_SHARE_RATE=BYTES_PER_SECOND slows uploads down so progress is visible.
"""
from __future__ import annotations

import asyncio
import io
import os
import shutil
import sys
import tempfile
import time
import urllib.parse
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "hostd"))

from retroboot import macfiles as mf  # noqa: E402
from retroboot.share import Options, SharedFolder, ShareError  # noqa: E402

MEDIA_MAX = 64 * 1024 * 1024


def _fork(*resources) -> bytes:
    return mf.build_fork([mf.Resource(t, i, n, 0, d) for t, i, n, d in resources])


def _put(root: Path, rel: str, data: bytes, t: bytes | None = None, c: bytes | None = None, flags: int = 0,
         rsrc: bytes = b"", age_days: float = 0) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if t:
        (p.parent / (p.name + ".idump")).write_bytes(mf.idump(t, c or b"????", flags))
    if rsrc:
        with open(p.parent / (p.name + ".rdump"), "wb") as f:
            mf.derez(mf.parse_fork(rsrc), f)
    when = time.time() - age_days * 86400
    for q in (p, p.parent / (p.name + ".idump"), p.parent / (p.name + ".rdump")):
        if q.exists():
            os.utime(q, (when, when))


_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02"
    b"\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x14IDATx\x9ccdd\xf8\xcf"
    b"\xc0\xc0\xc0\xc0\xc4\xc0\x00\x00\x00,\x00\x07\xfa\xb6\x9d\xf5\x00\x00"
    b"\x00\x00IEND\xaeB`\x82"
)
_TINY_PDF = (
    b"%PDF-1.1\n1 0 obj<<>>endobj\n2 0 obj<< /Pages 3 0 R >>endobj\n"
    b"3 0 obj<< /Count 1 /Kids[4 0 R] >>endobj\n"
    b"4 0 obj<< /Parent 3 0 R /MediaBox[0 0 200 200] >>endobj\n"
    b"trailer<< /Root 2 0 R >>\n%%EOF\n"
)


def seed(root: Path) -> None:
    """Small original sample files, as Mac OS would have left them on the share."""
    styl = bytes.fromhex("0001000000000010000c00030000000c000000000000")
    _put(root, "Read Me", b"Welcome to RetroBoot Share.\rDrop files on this window to copy them to Mac OS.\r",
         b"TEXT", b"ttxt", 0x0100, _fork((b"styl", 128, None, styl)), age_days=12)
    _put(root, "Notes", b"Shopping list\r- floppy disks\r", b"TEXT", b"ttxt", 0x0100,
         _fork((b"styl", 128, None, styl)), age_days=0.02)
    _put(root, "Drawing.pdf", _TINY_PDF, b"PDF ", b"CARO", age_days=0.5)
    _put(root, "Pictures/Sunset.jpg", b"\xff\xd8\xff\xe0" + bytes(40_000) + b"\xff\xd9", b"JPEG", b"ogle", age_days=3)
    _put(root, "Pictures/Map.gif", b"GIF89a" + bytes(12_000), b"GIFf", b"ogle", age_days=40)
    _put(root, "Pictures/Sample.png", _TINY_PNG, b"PNGf", b"ogle", age_days=2)
    _put(root, "Pictures/Sketch.pict", bytes(512) + b"\x00\x11\x02\xff", b"PICT", b"ttxt", age_days=4)
    _put(root, "Hello App", b"", b"APPL", b"RBhi", 0x2100,
         _fork((b"STR ", 128, b"Greeting", b"\x0bHello, Mac!"), (b"vers", 1, None, b"\x01\x00\x80\x00\x00\x00\x031.0\x031.0")),
         age_days=1)
    _put(root, "Utilities.sit", b"SIT!" + bytes(30_000), b"SIT!", b"SITx", age_days=5)
    _put(root, "Startup Sound.aiff", b"FORM" + bytes(90_000), b"AIFF", b"TVOD", age_days=8)
    (root / "Old Projects").mkdir(exist_ok=True)
    (root / "TheVolumeSettingsFolder").mkdir(exist_ok=True)
    (root / "Trash").mkdir(exist_ok=True)


class MockShare:
    def __init__(self, mock):
        self.mock = mock
        given = os.environ.get("RB_MOCK_SHARE")
        self.dir = Path(given) if given else Path(tempfile.mkdtemp(prefix="rb-mock-share-"))
        self.dir.mkdir(parents=True, exist_ok=True)
        if not given or not any(self.dir.iterdir()):
            seed(self.dir)
        self.open_names = {"Notes"}
        self.share = SharedFolder(self.dir, apps_lib=REPO / "apps", guest_pids=lambda: None, guest_open=self._open)
        self.rate = int(os.environ.get("RB_MOCK_SHARE_RATE") or 0)

    def _open(self):
        inos = set()
        for n in self.open_names:
            try:
                st = (self.dir / n).stat()
                inos.add((st.st_dev, st.st_ino))
            except OSError:
                pass
        return inos, set()

    def state(self) -> dict:
        m = self.mock
        ok, why = self.share.expand_available()
        return {"enabled": bool(m.desired.get("share.enabled", True)), "applied": bool(m.applied.get("share.enabled", True)),
                "pending_restart": m.desired.get("share.enabled") != m.applied.get("share.enabled")
                or m.desired.get("share.volume_name") != m.applied.get("share.volume_name"),
                "volume_name": m.applied.get("share.volume_name", "RetroBoot Share"),
                "guest_running": m.guest["state"] in ("running", "starting", "stopping"),
                "max_file_bytes": self.share.max_file, "expand_available": ok, "expand_reason": why,
                "cd_upload_max_bytes": MEDIA_MAX}


_SHARES: dict[int, MockShare] = {}


def _share(mock) -> MockShare:
    if id(mock) not in _SHARES:
        _SHARES[id(mock)] = MockShare(mock)
    return _SHARES[id(mock)]


class _Err(Exception):
    def __init__(self, status, code, message, **extra):
        self.status, self.code, self.message, self.extra = status, code, message, extra


def _resolve(root: Path, rel: str, *, allow_missing: bool = False) -> Path:
    clean = rel.strip("/")
    if not clean or ".." in Path(clean).parts:
        raise _Err(400, "invalid-path", "Choose an item inside the shared folder.")
    root_r = root.resolve()
    target = (root_r / clean).resolve()
    if root_r not in target.parents:
        raise _Err(403, "forbidden", "Path leaves the shared folder.")
    if not allow_missing and not target.exists():
        raise _Err(404, "not-found", "That item doesn’t exist.")
    return target


def _preview(handler, sh: MockShare, rel: str) -> None:
    target = _resolve(sh.dir, rel)
    if target.is_dir():
        raise _Err(400, "not-a-file", "Folders can’t be previewed directly.")
    data = target.read_bytes()
    idump = target.parent / (target.name + ".idump")
    mac_type = mf.parse_idump(idump.read_bytes())[0] if idump.exists() else b""
    ext = target.suffix.lower()
    if ext == ".pdf" or mac_type == b"PDF ":
        pdf = data if data.startswith(b"%PDF") else _TINY_PDF
        csp = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; "
               "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        return handler._send(200, pdf, "application/pdf", {"X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": csp})
    if ext in (".pict", ".pct") or mac_type == b"PICT":
        return handler._send(200, _TINY_PNG, "image/png")
    if ext == ".png" or mac_type == b"PNGf":
        return handler._send(200, data if data.startswith(b"\x89PNG") else _TINY_PNG, "image/png")
    if ext in (".jpg", ".jpeg") or mac_type == b"JPEG":
        return handler._send(200, data if b"\xda" in data else _TINY_PNG, "image/jpeg" if b"\xda" in data else "image/png")
    if ext == ".gif" or mac_type == b"GIFf":
        return handler._send(200, data if data.startswith(b"GIF8") else _TINY_PNG, "image/gif" if data.startswith(b"GIF8") else "image/png")
    if ext in (".txt", ".text", ".md", ".log", ".csv", ".json", ".xml", ".htm", ".html", ".ini", ".cfg", ".rtf") or mac_type in (b"TEXT", b"ttro"):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("mac_roman", "replace")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return handler._send(200, text.encode("utf-8"), "text/plain; charset=utf-8")
    raise _Err(415, "unsupported-preview", "Preview isn’t available for this file type.")


def _zip(handler, sh: MockShare, rel: str) -> None:
    target = _resolve(sh.dir, rel)
    if not target.is_dir():
        raise _Err(400, "not-a-folder", "Only folders can be downloaded as a zip archive.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(target.rglob("*")):
            if p.name.endswith((".idump", ".rdump")) or p.name.startswith("."):
                continue
            arc = f"{target.name}/{p.relative_to(target).as_posix()}"
            if p.is_dir():
                zf.writestr(arc + "/", b"")
            else:
                zf.write(p, arc)
    q = urllib.parse.quote(f"{target.name}.zip", safe="")
    return handler._send(200, buf.getvalue(), "application/zip", {"Content-Disposition": f"attachment; filename*=UTF-8''{q}"})


def _move(handler, sh: MockShare, body: dict) -> None:
    src_rel = str(body.get("src") or "").strip("/")
    dst_rel = str(body.get("dst") or "").strip("/")
    src_p = _resolve(sh.dir, src_rel)
    dst_p = _resolve(sh.dir, dst_rel, allow_missing=True)
    if dst_p == src_p:
        raise _Err(400, "same-path", "The destination matches the source.")
    if src_p.is_dir() and (src_p in dst_p.parents or dst_p == src_p):
        raise _Err(400, "invalid-move", "A folder can’t be moved inside itself.")
    open_inos, _ = sh._open()
    try:
        st = src_p.stat()
        if (st.st_dev, st.st_ino) in open_inos:
            raise _Err(409, "file-open", f"“{src_p.name}” is open in Mac OS. Close it there first.")
    except OSError:
        pass
    if dst_p.exists():
        raise _Err(409, "exists", f"An item named “{dst_p.name}” already exists there.")
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_p), str(dst_p))
    for ext in (".idump", ".rdump"):
        sc = src_p.parent / (src_p.name + ext)
        if sc.exists():
            shutil.move(str(sc), str(dst_p.parent / (dst_p.name + ext)))
    return handler._json(200, {"moved": {"from": src_rel, "to": dst_rel, "item": {"path": dst_rel, "mac_name": dst_p.name}}})


def handle(handler, method: str, path: str, query: dict) -> None:
    """Serve /api/v1/share/*, /api/v1/files/*, and POST /api/v1/media for mock_server.Handler."""
    m = handler.mock
    try:
        with m.lock:
            session = m.session_for(handler._cookie_token())
            if not session:
                raise _Err(401, "not-paired", "Pair this browser with RetroBoot to continue.")
            if method != "GET":
                origin = handler.headers.get("Origin")
                if origin and urllib.parse.urlsplit(origin).netloc != handler.headers.get("Host"):
                    raise _Err(403, "origin-not-allowed", "Requests must come from this RetroBoot's own page.")
                if handler.headers.get("X-RetroBoot-CSRF") != session["csrf"]:
                    raise _Err(403, "csrf-invalid", "This page's security token is out of date. Reload and try again.")
            sh = _share(m)
        if path == "/api/v1/media" and method == "POST":
            return _media_upload(handler, m, query)
        if path in ("/api/v1/files/preview", "/api/v1/share/preview") and method == "GET":
            return _preview(handler, sh, query.get("path", ""))
        if path in ("/api/v1/files/zip", "/api/v1/share/zip") and method == "GET":
            return _zip(handler, sh, query.get("path", ""))
        if path in ("/api/v1/files/move", "/api/v1/share/move") and method == "POST":
            return _move(handler, sh, handler._body())
        if path == "/api/v1/share/list" and method == "GET":
            out = sh.share.list(query.get("path", ""))
            out["share"] = sh.state()
            return handler._json(200, out)
        if path == "/api/v1/share/check" and method == "POST":
            body = handler._body()
            return handler._json(200, {"items": sh.share.check(str(body.get("path") or ""), list(body.get("names") or []))})
        if path == "/api/v1/share/upload" and method == "POST":
            return _upload(handler, sh, query)
        if path == "/api/v1/share/download" and method == "GET":
            d = sh.share.download(query.get("path", ""), query.get("format", "auto"))
            try:
                data = b"".join(d.chunks())
            finally:
                d.close()
            q = urllib.parse.quote(d.filename, safe="")
            return handler._send(200, data, "application/macbinary" if d.macbinary else "application/octet-stream",
                                 {"Content-Disposition": f"attachment; filename*=UTF-8''{q}"})
        if path == "/api/v1/share/mkdir" and method == "POST":
            b = handler._body()
            item = sh.share.mkdir(str(b.get("path") or ""), str(b.get("name") or ""),
                                  "rename" if b.get("conflict") == "rename" else "fail", bool(b.get("sanitize")),
                                  str(b.get("relpath") or ""))
            return handler._json(201, {"item": item})
        if path == "/api/v1/share/rename" and method == "POST":
            b = handler._body()
            return handler._json(200, {"item": sh.share.rename(str(b.get("path") or ""), str(b.get("name") or ""))})
        if path == "/api/v1/share/delete" and method == "POST":
            b = handler._body()
            return handler._json(200, sh.share.delete(str(b.get("path") or ""), bool(b.get("recursive"))))
        raise _Err(404, "not-found", "RetroBoot doesn't support that request.")
    except ShareError as e:
        fields = e.extra.pop("fields", None)
        body = {"error": {"code": e.code, "message": e.message, **({"fields": fields} if fields else {}), **e.extra}}
        handler._json(e.status, body)
    except _Err as e:
        handler._json(e.status, {"error": {"code": e.code, "message": e.message, **e.extra}})


def _length(handler) -> int:
    n = handler.headers.get("Content-Length")
    if n is None:
        raise _Err(411, "length-required", "Send the file with a Content-Length.")
    return int(n)


def _upload(handler, sh: MockShare, query: dict) -> None:
    if (handler.headers.get("Content-Type") or "").split(";")[0] != "application/octet-stream":
        raise _Err(415, "unsupported-media-type", "Send the file itself (application/octet-stream).")
    length = _length(handler)
    rate = sh.rate
    read = [0]

    async def chunks():
        left = length
        while left:
            b = handler.rfile.read(min(64 * 1024, left))
            if not b:
                return
            left -= len(b)
            read[0] += len(b)
            if rate:
                time.sleep(len(b) / rate)
            yield b
    opts = Options(expand=query.get("expand") == "1", convert_text=query.get("text") == "1",
                   conflict=query.get("conflict", "rename"),
                   mtime=float(query["mtime"]) / 1000 if query.get("mtime") else None)
    try:
        result = asyncio.run(sh.share.receive(chunks(), length, query.get("path", ""), query.get("name", ""),
                                              query.get("relpath", ""), opts))
    except ShareError:
        # drain what the browser is still sending so it reads the error, not a reset
        left = length - read[0]
        while left > 0:
            b = handler.rfile.read(min(1 << 20, left))
            if not b:
                break
            left -= len(b)
        raise
    handler._json(201, result)


def _media_upload(handler, m, query: dict) -> None:
    length = _length(handler)
    if length > MEDIA_MAX:
        raise _Err(413, "bad-length", "The mock media library takes files up to 64 MB.")
    data = handler.rfile.read(length)
    name = os.path.basename(query.get("name") or "disc.iso")
    kind, fmt, vol = "unknown", None, None
    if len(data) > 0x8006 and data[0x8001:0x8006] == b"CD001":
        kind, fmt, vol = "cd-image", "iso9660", data[0x8028:0x8048].decode("ascii", "replace").strip() or None
    elif len(data) > 1026 and data[1024:1026] in (b"BD", b"H+") or data[:2] == b"ER":
        kind, fmt = "cd-image", "hfs"
    if kind == "unknown":
        raise _Err(415, "unsupported-media", "RetroBoot can use CD images (Mac or ISO 9660), Disk Copy images and "
                                             "software archives (StuffIt, BinHex, MacBinary, zip).")
    with m.lock:
        existing = {x["name"] for x in m.MEDIA}
        base, n = name, 2
        while name in existing:
            stem, dot, ext = base.rpartition(".")
            name = f"{stem} {n}.{ext}" if dot else f"{base} {n}"
            n += 1
        item = {"id": name, "name": name, "kind": kind, "kind_label": "CD image", "format": fmt, "volume_name": vol,
                "label": f"{vol} ({name})" if vol else name, "bytes": length, "can_insert": True, "can_install": False}
        m.MEDIA = list(m.MEDIA) + [item]
    handler._json(201, {"item": dict(item, modified=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))})


def cleanup() -> None:
    for sh in _SHARES.values():
        if not os.environ.get("RB_MOCK_SHARE"):
            shutil.rmtree(sh.dir, ignore_errors=True)
