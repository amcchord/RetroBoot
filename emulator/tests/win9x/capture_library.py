#!/usr/bin/env python3
"""Capture installed Deluxe game shortcuts on private, disposable snapshots.

Use a raw Deluxe disk with the READY startup probe. The guest must be off.
Requires mtools, GNU cp and space for one temporary copy of the disk. Review
the images to distinguish gameplay from animated dialogs and title screens.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

from capture_graphics import arguments
from game_session import GameSession

PROGRAMS = "::/windows/startm~1/programs/"


def shortcuts(lines):
    return sorted(path for path in lines
                  if path.lower().startswith(PROGRAMS)
                  and "/games/" in path.lower()
                  and path.lower().endswith((".lnk", ".pif")))


def alias(index, path):
    return f"rbg{index:05d}{Path(path).suffix.lower()}"


def prepare(disk, selected):
    # Only the temporary copy is writable. Reject ambiguous wildcard matches
    # and never replace an existing root entry.
    drive = str(disk) + "@@1048576"
    subprocess.run(["mmd", "-i", drive, "::/rbgames"], check=True)
    for i, path in selected:
        if any(c in path for c in "*?[]"):
            raise ValueError(f"Unsupported mtools wildcard in {path}")
        data = subprocess.check_output(["mtype", "-i", drive, path])
        subprocess.run(["mcopy", "-i", drive, "-", "::/rbgames/" + alias(i, path)],
                       input=data, check=True)


def step(value):
    if value.startswith("wait="):
        try:
            seconds = float(value[5:])
            if 0 <= seconds <= 300:
                return seconds
        except ValueError:
            pass
        raise argparse.ArgumentTypeError("Wait must be between 0 and 300 seconds")
    if re.fullmatch(r"(?:click|move)=[0-9]{1,5},[0-9]{1,5}", value):
        return value
    if not re.fullmatch(r"[a-z0-9_]+(?:-[a-z0-9_]+)*", value):
        raise argparse.ArgumentTypeError("Expected a key, chord, wait=seconds, click=x,y or move=x,y")
    return value


def action(session, index, value):
    if isinstance(value, float):
        time.sleep(value)
        return
    if "=" in value:
        kind, coords = value.split("=")
        x, y = map(int, coords.split(","))
        # A game can switch video modes between actions.
        width, height = session.shot(f"before{index:02}").size
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"{value} outside {width}x{height}")
        pointer = session.q.mouse_click if kind == "click" else session.q.mouse_move_abs
        pointer(round(x * 32767 / width), round(y * 32767 / height))
        time.sleep(1)
    else:
        session.key(*value.split("-"))
    session.shot(f"key{index:02}")


def capture(args, index, path):
    out = args.output / f"{index:03d}"
    options = copy.copy(args)
    options.output = out
    session = GameSession(options)
    with session.desktop():
        session.device_stats("before")
        session.run("c:\\rbgames\\" + alias(index, path))
        time.sleep(args.delay)
        session.shot("launch")
        for n, value in enumerate(args.keys):
            action(session, n, value)
        frames = []
        for n in range(8):
            im = session.shot(f"frame{n:02}")
            frames.append({"size": im.size, "nonblack": bool(im.getbbox()),
                           "sha256": hashlib.sha256(im.tobytes()).hexdigest()})
            time.sleep(0.5)
        session.device_stats("after")
        (out / "frames.json").write_text(json.dumps(frames, indent=2) + "\n")
    return len({frame["sha256"] for frame in frames})


def main():
    parser = arguments(__doc__)
    parser.add_argument("--match", action="append", default=[], help="path substring, repeatable")
    parser.add_argument("--cd", type=Path, help="read-only test ISO")
    parser.add_argument("--keys", nargs="+", type=step, default=[],
                        help="QEMU key chords, wait=seconds or Windows 98 click=x,y and move=x,y")
    parser.add_argument("--delay", type=int, default=14, help="launch delay in seconds")
    args = parser.parse_args()
    if args.windows != "98" and any(isinstance(v, str) and "=" in v for v in args.keys):
        parser.error("Pointer actions require the Windows 98 USB tablet")
    if not 0 <= args.delay <= 300:
        parser.error("Use a launch delay from 0 to 300 seconds")
    listing = subprocess.check_output(["mdir", "-b", "-s", "-i", str(args.disk) + "@@1048576",
                                       PROGRAMS.rstrip("/")], text=True)
    entries = shortcuts(listing.splitlines())
    selected = [(i, path) for i, path in enumerate(entries)
                if not args.match or any(m.lower() in path.lower() for m in args.match)]
    for pattern in args.match:
        if not any(pattern.lower() in path.lower() for _, path in selected):
            parser.error(f"No games shortcut matched {pattern!r}")
    if not selected or len(entries) > 100000:
        parser.error("Expected 1 to 100000 games shortcuts")
    if (args.keys or args.cd) and len(selected) != 1:
        parser.error("Select one shortcut with --match to use --keys or --cd")
    args.output.mkdir(mode=0o700, exist_ok=False)
    (args.output / "inventory.json").write_text(json.dumps(entries, indent=2) + "\n")
    (args.output / "plan.json").write_text(json.dumps({
        "indices": [i for i, _ in selected], "keys": args.keys, "delay": args.delay,
    }, indent=2) + "\n")
    failed = []
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        disk = Path(tmp) / "games.img"
        subprocess.run(["cp", "--sparse=always", "--reflink=auto", args.disk, disk], check=True)
        disk.chmod(0o600)
        prepare(disk, selected)
        disk.chmod(0o400)
        args.disk = disk
        for i, path in selected:
            try:
                count = capture(args, i, path)
                print(i, path, count, "distinct frames", flush=True)
            except (OSError, RuntimeError, ValueError) as exc:
                print(i, path, exc, flush=True)
                (args.output / f"{i:03d}.error").write_text(str(exc) + "\n")
                failed.append(i)
    if failed:
        raise SystemExit(f"Capture errors at {failed}")


if __name__ == "__main__":
    main()
