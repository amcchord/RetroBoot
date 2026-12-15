#!/usr/bin/env python3
"""Convert an extracted AppleDouble directory to a verified rbapps tree.

Use after a separately verified extractor (for example, viseunpack). This
converts forks and Finder information; it does not run installer actions or
infer where an installer would place files.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from rbapps.resfork import parse_appledouble
from rbapps.tree import FLAG_HAS_BEEN_INITED, Tree, TreeError, TreeWriter


def convert(source: Path, output: Path, prefix: tuple[str, ...] = (),
            provenance: dict | None = None) -> dict:
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise TreeError("source must be a directory")
    if output.resolve().is_relative_to(source):
        raise TreeError("output cannot be inside the source directory")
    writer = TreeWriter(output, {"kind": "appledouble-directory",
                                 "name": source.name, **(provenance or {})})
    for i in range(1, len(prefix) + 1):
        writer.folder(prefix[:i])
    items = sorted(source.rglob("*"), key=lambda p: (len(p.relative_to(source).parts),
                                                    p.relative_to(source).parts))
    for item in items:
        if item.is_symlink():
            raise TreeError(f"symlink in source: {item.relative_to(source)}")
        if item.name.startswith("._"):
            original = item.with_name(item.name[2:])
            if not original.exists():
                raise TreeError(f"orphan AppleDouble: {item.relative_to(source)}")
            continue
        path = prefix + tuple(p.replace(":", "/") for p in item.relative_to(source).parts)
        side = item.with_name("._" + item.name)
        ad = parse_appledouble(side.read_bytes()) if side.is_file() else {}
        info = ad.get(9, bytes(32))
        if len(info) not in (16, 32):
            raise TreeError(f"unexpected Finder info size: {item.relative_to(source)}")
        info = info.ljust(32, b"\0")
        flags = int.from_bytes(info[8:10], "big") & ~FLAG_HAS_BEEN_INITED
        info = info[:8] + flags.to_bytes(2, "big") + info[10:]
        if item.is_dir():
            writer.folder(path, info)
        elif item.is_file():
            writer.file(path, item.read_bytes(), ad.get(2, b""), info)
        else:
            raise TreeError(f"unsupported source entry: {item.relative_to(source)}")
    manifest = writer.finish()
    problems = Tree(output).verify()
    if problems:
        raise TreeError("; ".join(problems))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--prefix", action="append", default=[],
                        help="Mac path component; repeat for nested folders")
    parser.add_argument("--provenance", type=Path, help="JSON object recording extractor/input hashes")
    args = parser.parse_args()
    provenance = json.loads(args.provenance.read_text()) if args.provenance else None
    manifest = convert(args.source, args.out, tuple(args.prefix), provenance)
    print(json.dumps(manifest["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
