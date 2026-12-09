"""Offline preparation for stopped Mac OS X 10.2 Jaguar disk images.

Issue #17: Mac OS X 10.2.8 Jaguar Finder spawns ``TWindowZoomRectOpenerThread``
when opening a folder or volume from a Desktop icon (e.g., ``Macintosh HD`` or
``Period Software``), animating the window scale/bounds outward from the icon.
Under software-rendered emulation (QEMU ``-vga std``, VirtualBox), that zoom
animation stalls mid-flight, leaving the opened Finder window stuck at tiny
(~160x110 or hidden/0x0) scaled dimensions until zoomed or reopened.

Setting ``ZoomRects = False`` and ``AnimateWindowZoom = False`` in the user's
``com.apple.finder.plist`` disables the broken zoom-open thread while leaving
``FileViewer.LastWindowLocation`` and normal Aqua windows intact.  We also
sanitize any corrupt or tiny Finder window bounds in ``com.apple.finder.plist``
and ``.DS_Store`` (``fwi0`` / ``icvo``) strictly in-place using pure-Python
HFS+ I/O (never ``mount``, ``losetup``, or ``fsck.hfsplus``).
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import struct
import sys

from . import hfsplus

JOURNALED_BIT = 0x2000
DEFAULT_RECT = (92, 204, 497, 819)  # top, left, bottom, right -> 615 x 405
DEFAULT_LAST_LOCATION = "204, 92, 819, 497"  # left, top, right, bottom
MIN_WIN_W = 320
MIN_WIN_H = 200
MIN_ICON_SIZE = 32
DEFAULT_ICON_SIZE = 48


def _parse_last_location(value: object) -> tuple[int, int, int, int] | None:
    """Parse Jaguar's ``'left, top, right, bottom'`` string (allowing thousands commas)."""
    if not isinstance(value, str):
        return None
    parts = [p.strip().replace(",", "") for p in value.split(", ")]
    if len(parts) != 4:
        return None
    try:
        left, top, right, bottom = (int(p) for p in parts)
    except ValueError:
        return None
    return left, top, right, bottom


def _rect_sane(left: int, top: int, right: int, bottom: int) -> bool:
    return (
        right - left >= MIN_WIN_W
        and bottom - top >= MIN_WIN_H
        and right > 100
        and bottom > 100
        and top >= 22
        and left >= -50
    )


def _serialize_plist_within(pl: dict, capacity: int) -> bytes | None:
    """Serialize ``pl`` as XML plist within ``capacity`` bytes, compacting if needed."""
    raw = plistlib.dumps(pl, fmt=plistlib.FMT_XML)
    if len(raw) <= capacity:
        return raw
    compact = re.sub(rb"\n\t+", b"\n", raw)
    if len(compact) <= capacity:
        return compact
    trimmed = dict(pl)
    recent = trimmed.get("recent-folders")
    if isinstance(recent, list):
        recent = list(recent)
        while recent and len(compact) > capacity:
            recent.pop()
            trimmed["recent-folders"] = recent
            compact = re.sub(rb"\n\t+", b"\n", plistlib.dumps(trimmed, fmt=plistlib.FMT_XML))
        if len(compact) <= capacity:
            return compact
    return None


def sanitize_finder_plist(raw: bytes, capacity: int) -> tuple[bytes | None, list[str]]:
    """Return ``(updated_bytes, change_tags)`` or ``(None, reasons)`` if unchanged/refused."""
    try:
        pl = plistlib.loads(raw)
    except Exception:
        return None, ["finder-plist-unparseable"]
    if not isinstance(pl, dict):
        return None, ["finder-plist-not-dict"]

    changes: list[str] = []
    if pl.get("ZoomRects") is not False:
        pl["ZoomRects"] = False
        changes.append("zoom-rects-off")
    if pl.get("AnimateWindowZoom") is not False:
        pl["AnimateWindowZoom"] = False
        changes.append("animate-window-zoom-off")

    loc = _parse_last_location(pl.get("FileViewer.LastWindowLocation"))
    if loc is None or not _rect_sane(*loc):
        pl["FileViewer.LastWindowLocation"] = DEFAULT_LAST_LOCATION
        changes.append("last-window-location-sanitized")

    ws = pl.get("WindowState")
    if isinstance(ws, list):
        top_d, left_d, bottom_d, right_d = DEFAULT_RECT
        for item in ws:
            if not isinstance(item, dict):
                continue
            wb = item.get("WindowBounds")
            if isinstance(wb, dict):
                try:
                    l = int(wb.get("left", 0))
                    t = int(wb.get("top", 0))
                    r = int(wb.get("right", 0))
                    b = int(wb.get("bottom", 0))
                except (TypeError, ValueError):
                    l, t, r, b = 0, 0, 0, 0
                if not _rect_sane(l, t, r, b):
                    item["WindowBounds"] = {
                        "top": top_d,
                        "left": left_d,
                        "bottom": bottom_d,
                        "right": right_d,
                    }
                    if isinstance(item.get("ViewHeight"), int) and item["ViewHeight"] < MIN_WIN_H:
                        item["ViewHeight"] = bottom_d - top_d - 100
                    if "window-state-sanitized" not in changes:
                        changes.append("window-state-sanitized")

    if not changes:
        return None, []
    out = _serialize_plist_within(pl, capacity)
    if out is None:
        return None, ["finder-plist-exceeds-allocated-blocks"]
    return out, changes


def sanitize_ds_store(data: bytes) -> tuple[bytes | None, list[str]]:
    """Sanitize tiny/off-screen ``fwi0`` bounds and tiny ``icvo`` icon sizes in a ``.DS_Store``.

    Only edits fixed-width fields in place; never alters B-tree shape or file size.
    """
    if len(data) < 36 or data[:8] != b"\x00\x00\x00\x01Bud1":
        return None, []
    try:
        root_off, root_sz, _ = struct.unpack(">III", data[8:20])
        base = 4
        if base + root_off + root_sz > len(data):
            return None, []
        root = data[base + root_off:base + root_off + root_sz]
        if len(root) < 8:
            return None, []
        num_blocks = struct.unpack(">I", root[:4])[0]
        if 8 + 4 * num_blocks > len(root):
            return None, []
        blks = [struct.unpack(">I", root[8 + 4 * i:12 + 4 * i])[0] for i in range(num_blocks)]
        dir_off = 8 + 4 * ((num_blocks + 255) // 256 * 256)
        if dir_off + 4 > len(root):
            return None, []
        ndir = struct.unpack(">I", root[dir_off:dir_off + 4])[0]
        pos = dir_off + 4
        dirs: dict[str, int] = {}
        for _ in range(ndir):
            nlen = root[pos]
            pos += 1
            name = root[pos:pos + nlen].decode("ascii")
            pos += nlen
            blk_id = struct.unpack(">I", root[pos:pos + 4])[0]
            pos += 4
            dirs[name] = blk_id
        if "DSDB" not in dirs:
            return None, []

        def blk_span(bid: int) -> tuple[int, int]:
            addr = blks[bid]
            off = base + (addr & ~0x1F)
            sz = 1 << (addr & 0x1F)
            if off + sz > len(data):
                raise ValueError("block out of range")
            return off, sz

        dsdb_off, dsdb_sz = blk_span(dirs["DSDB"])
        if dsdb_sz < 20:
            return None, []
        root_node, _levels, _nrec, _nnodes, _bsz = struct.unpack(">IIIII", data[dsdb_off:dsdb_off + 20])
        out = bytearray(data)
        changes: list[str] = []
        seen_nodes: set[int] = set()

        def walk(nid: int) -> None:
            if nid in seen_nodes or nid >= len(blks):
                return
            seen_nodes.add(nid)
            boff, bsz = blk_span(nid)
            b = data[boff:boff + bsz]
            if len(b) < 8:
                return
            p_next, count = struct.unpack(">II", b[:8])
            p = 8
            for _ in range(count):
                if p_next != 0:
                    walk(struct.unpack(">I", b[p:p + 4])[0])
                    p += 4
                flen = struct.unpack(">I", b[p:p + 4])[0]
                p += 4 + 2 * flen
                code = b[p:p + 4].decode("latin1")
                dtype = b[p + 4:p + 8].decode("latin1")
                p += 8
                if dtype in ("long", "shor", "type"):
                    p += 4
                elif dtype == "bool":
                    p += 1
                elif dtype in ("comp", "dutc"):
                    p += 8
                elif dtype == "ustr":
                    ulen = struct.unpack(">I", b[p:p + 4])[0]
                    p += 4 + 2 * ulen
                elif dtype == "blob":
                    blen = struct.unpack(">I", b[p:p + 4])[0]
                    voff = boff + p + 4
                    val = b[p + 4:p + 4 + blen]
                    p += 4 + blen
                    if code == "fwi0" and blen >= 16:
                        top, left, bottom, right = struct.unpack(">hhhh", val[:8])
                        if not _rect_sane(left, top, right, bottom):
                            out[voff:voff + 8] = struct.pack(">hhhh", *DEFAULT_RECT)
                            if "dsstore-fwi0-sanitized" not in changes:
                                changes.append("dsstore-fwi0-sanitized")
                    elif code == "icvo" and blen >= 6 and val[:4] == b"icv4":
                        icon_sz = struct.unpack(">H", val[4:6])[0]
                        if icon_sz < MIN_ICON_SIZE:
                            out[voff + 4:voff + 6] = struct.pack(">H", DEFAULT_ICON_SIZE)
                            if "dsstore-icvo-sanitized" not in changes:
                                changes.append("dsstore-icvo-sanitized")
                else:
                    return
            if p_next != 0:
                walk(p_next)

        walk(root_node)
        return (bytes(out), changes) if changes else (None, [])
    except Exception:
        return None, []


def _system_version(vol: hfsplus.Volume) -> str | None:
    try:
        rec = vol.lookup(["System", "Library", "CoreServices", "SystemVersion.plist"])
        pl = plistlib.loads(vol.read_fork(rec, "data"))
        ver = pl.get("ProductVersion") if isinstance(pl, dict) else None
        return str(ver) if ver else None
    except Exception:
        return None


def _user_finder_plists(vol: hfsplus.Volume) -> list[tuple[str, hfsplus.CatalogRecord]]:
    try:
        users_rec = vol.lookup(["Users"])
    except FileNotFoundError:
        return []
    homes = [r.name for r in vol.records()
             if r.parent_id == users_rec.cnid and r.is_folder and not r.name.startswith(".") and r.name != "Shared"]
    found: list[tuple[str, hfsplus.CatalogRecord]] = []
    for user in sorted(homes):
        try:
            rec = vol.lookup(["Users", user, "Library", "Preferences", "com.apple.finder.plist"])
            if rec.is_file:
                found.append((user, rec))
        except FileNotFoundError:
            continue
    return found


def _ds_store_targets(vol: hfsplus.Volume) -> list[tuple[str, hfsplus.CatalogRecord]]:
    paths = [[".DS_Store"], ["Applications", ".DS_Store"]]
    try:
        users_rec = vol.lookup(["Users"])
        for r in vol.records():
            if r.parent_id == users_rec.cnid and r.is_folder and not r.name.startswith(".") and r.name != "Shared":
                paths.append(["Users", r.name, "Desktop", ".DS_Store"])
    except FileNotFoundError:
        pass
    out: list[tuple[str, hfsplus.CatalogRecord]] = []
    for p in paths:
        try:
            rec = vol.lookup(p)
            if rec.is_file:
                out.append(("/" + "/".join(p), rec))
        except FileNotFoundError:
            continue
    return out


def _plan(vol: hfsplus.Volume) -> dict:
    if not vol.clean:
        return {"result": "skipped", "reason": "volume-not-clean"}
    if vol.attributes & JOURNALED_BIT:
        return {"result": "skipped", "reason": "volume-journaled"}
    ver = _system_version(vol)
    if not ver or not ver.startswith("10.2"):
        return {"result": "skipped", "reason": "not-macosx-10.2", "os_version": ver}

    updates: list[tuple[str, hfsplus.CatalogRecord, bytes, list[str], bool]] = []
    skipped_reasons: list[str] = []

    for user, rec in _user_finder_plists(vol):
        fork = rec.fork("data")
        cap = min(fork.total_blocks, fork.covered_blocks()) * vol.block_size
        raw = vol.read_fork(rec, "data")
        new_raw, tags = sanitize_finder_plist(raw, cap)
        if new_raw is not None:
            updates.append((f"/Users/{user}/Library/Preferences/com.apple.finder.plist", rec, new_raw, tags, True))
        elif tags:
            skipped_reasons.extend(tags)

    for label, rec in _ds_store_targets(vol):
        fork = rec.fork("data")
        if fork.covered_blocks() < fork.total_blocks:
            continue
        raw = vol.read_fork(rec, "data")
        new_raw, tags = sanitize_ds_store(raw)
        if new_raw is not None and len(new_raw) == len(raw):
            updates.append((label, rec, new_raw, tags, False))

    return {
        "result": "pending" if updates else "unchanged",
        "os_version": ver,
        "updates": updates,
        "skipped_reasons": skipped_reasons,
    }


def inspect(image: str) -> dict:
    """Read-only check of whether a stopped Jaguar disk needs Finder preparation."""
    with hfsplus.Volume(image, writable=False) as vol:
        plan = _plan(vol)
    if plan["result"] == "skipped":
        return plan
    pending = [{"path": path, "changes": tags} for path, _rec, _data, tags, _resize in plan["updates"]]
    return {
        "result": "needs-prep" if pending else "unchanged",
        "os_version": plan["os_version"],
        "pending": pending,
        **({"skipped_reasons": plan["skipped_reasons"]} if plan["skipped_reasons"] else {}),
    }


def apply(image: str) -> dict:
    """Prepare a stopped Mac OS X 10.2 Jaguar disk in place (pure-Python HFS+ I/O).

    Never mounts, repairs, or touches non-10.2 / dirty / journaled disks.
    """
    with hfsplus.Volume(image, writable=False) as vol:
        plan = _plan(vol)
    if plan["result"] == "skipped":
        return plan
    if not plan["updates"]:
        return {
            "result": "unchanged",
            "os_version": plan["os_version"],
            "changes": [],
            **({"skipped_reasons": plan["skipped_reasons"]} if plan["skipped_reasons"] else {}),
        }

    applied: list[dict] = []
    with hfsplus.Volume(image, writable=True) as vol:
        for path, rec, new_data, tags, may_resize in plan["updates"]:
            fork = rec.fork("data")
            old_len = fork.logical_size
            cap = min(fork.total_blocks, fork.covered_blocks()) * vol.block_size
            if len(new_data) > cap:
                continue
            if may_resize:
                vol._write_fork(fork, 0, new_data)
                if len(new_data) < old_len:
                    vol._write_fork(fork, len(new_data), bytes(old_len - len(new_data)))
                if len(new_data) != old_len:
                    fork.logical_size = len(new_data)
                    vol.set_fork_record(rec, "data", fork)
            else:
                if len(new_data) != old_len:
                    continue
                vol.write_fork_in_place(rec, "data", 0, new_data)
            applied.append({"path": path, "changes": tags})
        vol.flush()

    return {
        "result": "applied" if applied else "unchanged",
        "os_version": plan["os_version"],
        "changes": applied,
        **({"skipped_reasons": plan["skipped_reasons"]} if plan["skipped_reasons"] else {}),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rbguestprep osx", description="Prepare a stopped Mac OS X 10.2 Jaguar disk.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inspect", "apply"):
        p = sub.add_parser(name)
        p.add_argument("image")
    args = ap.parse_args(argv)
    out = inspect(args.image) if args.cmd == "inspect" else apply(args.image)
    json.dump(out, sys.stdout, indent=2)
    print()
    return 0
