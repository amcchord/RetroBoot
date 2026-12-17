#!/usr/bin/env python3
"""Convert Retro68 MacBinary outputs into one rbapps canonical tree.

    make_tree.py --out TREE BIN[=MAC NAME] [BIN[=MAC NAME] ...]

Each MacBinary (I/II/III) file becomes a top-level file of the tree
(apps/rbapps/tree.py format: TREE/manifest.json, TREE/data/<name>,
TREE/rsrc/<name>) keeping its type, creator and Finder flags; kHasBeenInited
is cleared so the guest Finder places the file and registers it.  The Mac
name defaults to the name stored in the MacBinary header.

By default every input must be a PowerPC application: type APPL (``--types`` widens
that, e.g. ``appe`` for a background-only application), a 'cfrg' resource
and a PEF container ("Joy!peff" + "pwpc") in the data fork.  The SIZE -1
partition sizes are printed for the record.  The finished tree is re-hashed
with rbapps.tree.Tree.verify().

``--arch 68k`` accepts Retro68's classic segmented output instead, requiring
a CODE 0 jump table and a substantial executable CODE segment.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps"))
from rbapps import tree  # noqa: E402
from rbapps.resfork import parse_resource_fork  # noqa: E402

MAC_EPOCH = _dt.datetime(1904, 1, 1)


class MacBinaryError(Exception):
    pass


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def mac_date(seconds: int) -> str | None:
    if not seconds:
        return None
    return (MAC_EPOCH + _dt.timedelta(seconds=seconds)).isoformat()


def read_macbinary(path: Path) -> dict:
    blob = path.read_bytes()
    if len(blob) < 128:
        raise MacBinaryError(f"{path}: shorter than a MacBinary header")
    h = blob[:128]
    if h[0] != 0 or h[74] != 0 or not 1 <= h[1] <= 63:
        raise MacBinaryError(f"{path}: not a MacBinary file")
    version = h[122]
    crc = struct.unpack(">H", h[124:126])[0]
    if version >= 129 and crc and crc16_xmodem(h[:124]) != crc:
        raise MacBinaryError(f"{path}: MacBinary header CRC mismatch")
    name = h[2:2 + h[1]].decode("mac_roman")
    dlen, rlen = struct.unpack(">II", h[83:91])
    created, modified = struct.unpack(">II", h[91:99])
    sec_len = struct.unpack(">H", h[120:122])[0] if version >= 129 else 0
    pos = 128 + ((sec_len + 127) & ~127)
    data = blob[pos:pos + dlen]
    pos += (dlen + 127) & ~127
    rsrc = blob[pos:pos + rlen]
    if len(data) != dlen or len(rsrc) != rlen:
        raise MacBinaryError(f"{path}: truncated forks")
    flags = (h[73] << 8) | h[101]
    return {"name": name, "type": h[65:69], "creator": h[69:73], "flags": flags,
            "data": data, "rsrc": rsrc, "created": mac_date(created),
            "modified": mac_date(modified), "format": "macbinary-iii" if h[102:106] == b"mBIN"
            else ("macbinary-ii" if version >= 129 else "macbinary-i")}


def check_ppc_app(label: str, mb: dict, types: tuple = (b"APPL",)) -> dict:
    if mb["type"] not in types:
        raise MacBinaryError(f"{label}: type {mb['type']!r} is not one of {types!r}")
    if mb["data"][:12] != b"Joy!peffpwpc":
        raise MacBinaryError(f"{label}: data fork is not a PowerPC PEF container")
    res = parse_resource_fork(mb["rsrc"])
    kinds = {(t, i) for t, i, _n, _o, _d in res}
    if not any(t == "cfrg" for t, _i in kinds):
        raise MacBinaryError(f"{label}: no 'cfrg' resource (not a CFM application)")
    if any(t == "CODE" for t, _i in kinds):
        raise MacBinaryError(f"{label}: has 68K 'CODE' resources; expected PowerPC-only")
    size = [d for t, i, _n, _o, d in res if t == "SIZE" and i == -1]
    if len(size) != 1 or len(size[0]) < 10:
        raise MacBinaryError(f"{label}: expected exactly one SIZE -1 resource")
    sflags, preferred, minimum = struct.unpack(">HII", size[0][:10])
    return {"resources": sorted(f"{t}:{i}" for t, i in kinds),
            "size_flags": f"0x{sflags:04x}", "size_preferred": preferred,
            "size_minimum": minimum}


def check_68k_app(label: str, mb: dict, types: tuple = (b"APPL",)) -> dict:
    if mb['type'] not in types:
        raise MacBinaryError(f'{label}: incorrect 68k application type')
    resources = parse_resource_fork(mb['rsrc'])
    code = [(ident, blob) for kind, ident, _name, _offset, blob in resources if kind == 'CODE']
    if not any(ident == 0 for ident, _blob in code) or not any(
            ident > 0 and len(blob) > 1024 for ident, blob in code):
        raise MacBinaryError(f'{label}: missing real 68k CODE segments')
    size = [blob for kind, ident, _name, _offset, blob in resources if kind == 'SIZE' and ident == -1]
    if len(size) != 1 or len(size[0]) < 10:
        raise MacBinaryError(f'{label}: expected exactly one SIZE -1 resource')
    flags, preferred, minimum = struct.unpack('>HII', size[0][:10])
    return {'resources': sorted(f'{kind}:{ident}' for kind, ident, _n, _o, _b in resources),
            'code_bytes': sum(len(blob) for _ident, blob in code),
            'size_flags': f'0x{flags:04x}', 'size_preferred': preferred, 'size_minimum': minimum}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, type=Path, help="tree directory (must be empty or absent)")
    ap.add_argument("--types", default="APPL", help="accepted file types, comma separated (default APPL)")
    ap.add_argument('--arch', default='ppc', choices=('ppc', '68k'))
    ap.add_argument("inputs", nargs="+", help="MacBinary file, optionally =Mac name")
    args = ap.parse_args(argv)
    types = tuple(t.encode("mac_roman").ljust(4)[:4] for t in args.types.split(","))

    items = []
    for spec in args.inputs:
        src, _, mac_name = spec.partition("=")
        path = Path(src)
        mb = read_macbinary(path)
        info = (check_68k_app if args.arch == '68k' else check_ppc_app)(path.name, mb, types)
        items.append((path, mac_name or mb["name"], mb, info))

    source = {"kind": "retro68-macbinary", "tool": "research/gfx/guestapps/make_tree.py",
              "inputs": [{"file": p.name, "name": n, "format": mb["format"],
                          "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), **info}
                         for p, n, mb, info in items]}
    writer = tree.TreeWriter(args.out, source)
    for path, name, mb, info in items:
        flags = mb["flags"] & ~tree.FLAG_HAS_BEEN_INITED
        fi = tree.file_finder_info(mb["type"], mb["creator"], flags)
        writer.file((name,), mb["data"], mb["rsrc"], fi, mb["created"], mb["modified"])
        print(f"{name!r}: {tree.code(mb['type'])}/{tree.code(mb['creator'])} flags=0x{flags:04x} "
              f"data={len(mb['data'])} rsrc={len(mb['rsrc'])} SIZE pref={info['size_preferred']} "
              f"min={info['size_minimum']} <- {path.name}")
    writer.finish()
    problems = tree.Tree(args.out).verify()
    if problems:
        for p in problems:
            print("verify:", p, file=sys.stderr)
        return 1
    print(f"tree written and verified: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
