import os
import plistlib
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rbguestprep import hfsplus, osxprep  # noqa: E402


def _build_ds_store(records: list[tuple[str, str, str, bytes]]) -> bytes:
    """Build a minimal valid ``.DS_Store`` (Bud1 + 1-leaf DSDB B-tree)."""
    buf = bytearray(4096)
    buf[0:8] = b"\x00\x00\x00\x01Bud1"
    # Block 0: root directory (at +4 + 0x800, size 2048 -> log2=11)
    # Block 1: DSDB header (at +4 + 0x100, size 32 -> log2=5)
    # Block 2: B-tree leaf node (at +4 + 0x200, size 1024 -> log2=10)
    leaf = bytearray(1024)
    struct.pack_into(">II", leaf, 0, 0, len(records))
    pos = 8
    for fname, code, dtype, val in records:
        u16 = fname.encode("utf-16-be")
        struct.pack_into(">I", leaf, pos, len(fname))
        pos += 4
        leaf[pos:pos + len(u16)] = u16
        pos += len(u16)
        leaf[pos:pos + 4] = code.encode("latin1")
        leaf[pos + 4:pos + 8] = dtype.encode("latin1")
        pos += 8
        if dtype == "blob":
            struct.pack_into(">I", leaf, pos, len(val))
            pos += 4
            leaf[pos:pos + len(val)] = val
            pos += len(val)
        else:
            leaf[pos:pos + len(val)] = val
            pos += len(val)
    buf[4 + 0x200:4 + 0x200 + 1024] = leaf

    dsdb = bytearray(32)
    struct.pack_into(">IIIII", dsdb, 0, 2, 0, len(records), 1, 1024)
    buf[4 + 0x100:4 + 0x100 + 32] = dsdb

    root = bytearray(2048)
    struct.pack_into(">II", root, 0, 3, 0)
    struct.pack_into(">III", root, 8, 0x800 | 11, 0x100 | 5, 0x200 | 10)
    dir_off = 8 + 4 * 256
    struct.pack_into(">I", root, dir_off, 1)
    p = dir_off + 4
    root[p] = 4
    root[p + 1:p + 5] = b"DSDB"
    struct.pack_into(">I", root, p + 5, 1)
    buf[4 + 0x800:4 + 0x800 + 2048] = root

    struct.pack_into(">III", buf, 8, 0x800, 2048, 0x800)
    return bytes(buf)


def _build_hfsplus_image(path: str, *, os_version: str = "10.2.8", attrs: int = 0x100,
                         finder_plist: bytes | None = None, ds_store: bytes | None = None) -> None:
    """Create a minimal raw HFS+ image with catalog records and file data blocks."""
    block_size = 4096
    total_blocks = 32
    img = bytearray(total_blocks * block_size)

    def write_blk(b: int, data: bytes) -> None:
        img[b * block_size:b * block_size + len(data)] = data

    # Block 1: HFS+ Volume Header at byte offset 1024; Blocks 2-3: Catalog file
    next_blk = 4
    files_spec: list[tuple[int, str, int, bytes, int]] = []  # (parent_id, name, cnid, data, blocks)

    def add_file(parent_id: int, name: str, cnid: int, data: bytes, min_blocks: int = 1) -> None:
        nonlocal next_blk
        nblks = max(min_blocks, (len(data) + block_size - 1) // block_size)
        start = next_blk
        for k in range(nblks):
            chunk = data[k * block_size:(k + 1) * block_size]
            if chunk:
                write_blk(start + k, chunk)
        next_blk += nblks
        files_spec.append((parent_id, name, cnid, data, (start, nblks)))

    sv_bytes = plistlib.dumps({"ProductVersion": os_version}, fmt=plistlib.FMT_XML)
    add_file(13, "SystemVersion.plist", 14, sv_bytes)
    if finder_plist is not None:
        add_file(23, "com.apple.finder.plist", 24, finder_plist, min_blocks=2)
    if ds_store is not None:
        add_file(2, ".DS_Store", 25, ds_store, min_blocks=2)

    # Volume Header at +1024
    vh = bytearray(512)
    vh[0:2] = b"H+"
    struct.pack_into(">H", vh, 2, 4)
    struct.pack_into(">I", vh, 4, attrs)
    struct.pack_into(">II", vh, 0x28, block_size, total_blocks)
    cat_fork = hfsplus.Fork(2 * block_size, block_size, 2, [hfsplus.Extent(2, 2)] + [hfsplus.Extent(0, 0)] * 7)
    vh[0x110:0x160] = cat_fork.pack()
    img[1024:1024 + 512] = vh

    # Catalog B-tree: node 0 = header, node 1 = single leaf
    node_size = 4096
    cat_hdr = bytearray(node_size)
    struct.pack_into(">IIbBH", cat_hdr, 0, 0, 0, 1, 0, 1)
    struct.pack_into(">III", cat_hdr, 14 + 10, 1, 1, 1)
    struct.pack_into(">H", cat_hdr, 14 + 18, node_size)

    leaf = bytearray(node_size)
    entries = []

    def folder_rec(parent: int, name: str, cnid: int) -> bytes:
        u16 = name.encode("utf-16-be")
        key = struct.pack(">IH", parent, len(name)) + u16
        klen = len(key)
        rec = bytearray(88)
        struct.pack_into(">h", rec, 0, hfsplus.REC_FOLDER)
        struct.pack_into(">I", rec, 8, cnid)
        return struct.pack(">H", klen) + key + bytes(rec)

    def file_rec(parent: int, name: str, cnid: int, data_len: int, start: int, nblks: int) -> bytes:
        u16 = name.encode("utf-16-be")
        key = struct.pack(">IH", parent, len(name)) + u16
        klen = len(key)
        rec = bytearray(248)
        struct.pack_into(">h", rec, 0, hfsplus.REC_FILE)
        struct.pack_into(">I", rec, 8, cnid)
        df = hfsplus.Fork(data_len, block_size, nblks,
                          [hfsplus.Extent(start, nblks)] + [hfsplus.Extent(0, 0)] * 7)
        rec[88:168] = df.pack()
        rec[168:248] = hfsplus.Fork.empty().pack()
        return struct.pack(">H", klen) + key + bytes(rec)

    for pid, name, cnid in (
        (1, "Macintosh HD", 2),
        (2, "System", 10),
        (10, "Library", 11),
        (11, "CoreServices", 13),
        (2, "Users", 20),
        (20, "retroboot", 21),
        (21, "Library", 22),
        (22, "Preferences", 23),
    ):
        entries.append(folder_rec(pid, name, cnid))
    for pid, name, cnid, data, (start, nblks) in files_spec:
        entries.append(file_rec(pid, name, cnid, len(data), start, nblks))

    struct.pack_into(">IIbBH", leaf, 0, 0, 0, -1, 1, len(entries))
    off = 14
    offsets = []
    for ent in entries:
        offsets.append(off)
        leaf[off:off + len(ent)] = ent
        off += len(ent)
    for idx, roff in enumerate(offsets):
        struct.pack_into(">H", leaf, node_size - 2 * (idx + 1), roff)

    write_blk(2, cat_hdr)
    write_blk(3, leaf)
    with open(path, "wb") as f:
        f.write(img)


class OSXPrepTests(unittest.TestCase):
    def test_sanitize_finder_plist_disables_zoom_and_keeps_healthy_bounds(self):
        raw = plistlib.dumps({
            "FileViewer.LastWindowLocation": "0, 44, 1,024, 693",
            "WindowState": [
                "BROw",
                {"WindowBounds": {"top": 44, "left": 0, "bottom": 693, "right": 1024}, "ViewHeight": 573},
            ],
        }, fmt=plistlib.FMT_XML)
        out, tags = osxprep.sanitize_finder_plist(raw, 8192)
        self.assertIsNotNone(out)
        self.assertEqual(tags, ["zoom-rects-off", "animate-window-zoom-off"])
        pl = plistlib.loads(out)
        self.assertFalse(pl["ZoomRects"])
        self.assertFalse(pl["AnimateWindowZoom"])
        self.assertEqual(pl["FileViewer.LastWindowLocation"], "0, 44, 1,024, 693")
        self.assertEqual(pl["WindowState"][1]["WindowBounds"]["right"], 1024)
        # Idempotent
        out2, tags2 = osxprep.sanitize_finder_plist(out, 8192)
        self.assertIsNone(out2)
        self.assertEqual(tags2, [])

    def test_sanitize_finder_plist_fixes_tiny_bounds_and_compacts_when_tight(self):
        raw = plistlib.dumps({
            "FileViewer.LastWindowLocation": "100, 100, 260, 210",
            "WindowState": [
                {"WindowBounds": {"top": 100, "left": 800, "bottom": 210, "right": 960}, "ViewHeight": 70},
            ],
            "recent-folders": [{"idx": i, "pad": "x" * 200} for i in range(10)],
        }, fmt=plistlib.FMT_XML)
        # Capacity slightly below normal formatted size forces compaction / recent-folders trimming
        out, tags = osxprep.sanitize_finder_plist(raw, len(raw) - 200)
        self.assertIsNotNone(out)
        self.assertLessEqual(len(out), len(raw) - 200)
        self.assertIn("last-window-location-sanitized", tags)
        self.assertIn("window-state-sanitized", tags)
        pl = plistlib.loads(out)
        self.assertEqual(pl["FileViewer.LastWindowLocation"], osxprep.DEFAULT_LAST_LOCATION)
        self.assertEqual(pl["WindowState"][0]["WindowBounds"], {"top": 92, "left": 204, "bottom": 497, "right": 819})
        self.assertEqual(pl["WindowState"][0]["ViewHeight"], 305)

    def test_sanitize_ds_store_patches_tiny_fwi0_and_icvo_in_place(self):
        tiny_fwi0 = struct.pack(">hhhh4sI", 200, 790, 310, 950, b"icnv", 0x00010000)
        tiny_icvo = b"icv4" + struct.pack(">H", 16) + bytes(12)
        raw = _build_ds_store([
            (".", "Iloc", "blob", bytes(16)),
            (".", "fwi0", "blob", tiny_fwi0),
            (".", "icvo", "blob", tiny_icvo),
        ])
        out, tags = osxprep.sanitize_ds_store(raw)
        self.assertIsNotNone(out)
        self.assertEqual(len(out), len(raw))
        self.assertEqual(tags, ["dsstore-fwi0-sanitized", "dsstore-icvo-sanitized"])
        # Second pass is a clean no-op
        out2, tags2 = osxprep.sanitize_ds_store(out)
        self.assertIsNone(out2)
        self.assertEqual(tags2, [])
        # Verify new fwi0 rect is DEFAULT_RECT
        self.assertIn(struct.pack(">hhhh", *osxprep.DEFAULT_RECT) + b"icnv", out)
        self.assertIn(b"icv4" + struct.pack(">H", osxprep.DEFAULT_ICON_SIZE), out)

    def test_apply_and_inspect_jaguar_image_and_skip_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = os.path.join(tmp, "jaguar.img")
            tiny_fwi0 = struct.pack(">hhhh4sI", 10, 10, 110, 170, b"icnv", 0)
            ds = _build_ds_store([(".", "fwi0", "blob", tiny_fwi0)])
            fp = plistlib.dumps({"FileViewer.LastWindowLocation": "10, 10, 170, 120"}, fmt=plistlib.FMT_XML)
            _build_hfsplus_image(img, os_version="10.2.8", attrs=0x100, finder_plist=fp, ds_store=ds)

            pre = osxprep.inspect(img)
            self.assertEqual(pre["result"], "needs-prep")
            self.assertEqual(pre["os_version"], "10.2.8")
            self.assertEqual(len(pre["pending"]), 2)

            res = osxprep.apply(img)
            self.assertEqual(res["result"], "applied")
            self.assertEqual(len(res["changes"]), 2)

            # Verify stored plist & .DS_Store inside the HFS+ volume
            with hfsplus.Volume(img) as vol:
                pl = plistlib.loads(vol.read_fork(vol.lookup(["Users", "retroboot", "Library", "Preferences", "com.apple.finder.plist"]), "data"))
                self.assertFalse(pl["ZoomRects"])
                self.assertFalse(pl["AnimateWindowZoom"])
                self.assertEqual(pl["FileViewer.LastWindowLocation"], osxprep.DEFAULT_LAST_LOCATION)
                ds_after = vol.read_fork(vol.lookup([".DS_Store"]), "data")
                self.assertIn(struct.pack(">hhhh", *osxprep.DEFAULT_RECT), ds_after)

            # Idempotent on second run
            self.assertEqual(osxprep.inspect(img)["result"], "unchanged")
            self.assertEqual(osxprep.apply(img)["result"], "unchanged")

            # Skips non-10.2 (Tiger), journaled, and dirty volumes
            tiger = os.path.join(tmp, "tiger.img")
            _build_hfsplus_image(tiger, os_version="10.4.11", attrs=0x100, finder_plist=fp)
            self.assertEqual(osxprep.apply(tiger)["reason"], "not-macosx-10.2")

            journaled = os.path.join(tmp, "journaled.img")
            _build_hfsplus_image(journaled, os_version="10.2.8", attrs=0x2100, finder_plist=fp)
            self.assertEqual(osxprep.apply(journaled)["reason"], "volume-journaled")

            dirty = os.path.join(tmp, "dirty.img")
            _build_hfsplus_image(dirty, os_version="10.2.8", attrs=0x0, finder_plist=fp)
            self.assertEqual(osxprep.apply(dirty)["reason"], "volume-not-clean")


if __name__ == "__main__":
    unittest.main()
