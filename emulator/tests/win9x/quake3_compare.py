#!/usr/bin/env python3
"""Prepare or check a private Quake III Demo 1.11 dual-card comparison.

The console and server logs check the game conditions. Use the physical
presenter trace for delivery and the card counters for submissions.
"""
import argparse
import json
from pathlib import Path
import re


DRIVERS = {
    'radeon': ('opengl32', 'RADEON 7000 DDR x86'),
    'voodoo2': ('3dfxvgl', '3Dfx/Voodoo2/2 TMUs/2 MB'),
}


def fixtures(card):
    driver, _ = DRIVERS[card]
    settings = [
        'r_mode 3', 'r_fullscreen 1', 'r_colorbits 16', 'r_depthbits 16',
        'r_stencilbits 0', 'r_texturebits 16', 'r_picmip 1',
        'r_textureMode GL_LINEAR_MIPMAP_NEAREST', 'cg_forceModel 0',
        'cg_deferPlayers 0', 'model sarge/krusade', 'com_introplayed 1',
        'logfile 1', 'g_log rbpair.log', 's_volume 0.5', 'com_maxfps 125',
        'timedemo 0',
    ]
    files = {
        'q3config.cfg': ['seta ' + value for value in settings],
        'rbplay.cfg': [
            'set g_gametype 0', 'set bot_minplayers 0', 'set fraglimit 50',
            'set timelimit 10', 'map q3dm7', 'wait 5',
            'addbot Daemia 3', 'addbot Visor 3', 'addbot Major 3',
        ],
        'rbq3.bat': [
            '@echo off', r'cd \q3ademo',
            f'start /w quake3.exe +set r_glDriver {driver} +set r_mode 3 '
            '+set r_colorbits 16 +exec rbplay.cfg', 'exit',
        ],
    }
    return {name: ('\r\n'.join(lines) + '\r\n').encode('ascii')
            for name, lines in files.items()}


def verify(card, log, server):
    """Check every renderer startup. Return the actual stencil format."""
    if re.search(r"overflow|couldn't exec|unknown command|failed to load|^ERROR",
                 log, re.I | re.M):
        raise ValueError("Game reported a load or script error")
    lines = [line.strip() for line in log.splitlines()]

    def setting(key):
        values = {line[len(key):].strip() for line in lines if line.startswith(key)}
        if len(values) != 1:
            raise ValueError(f"Missing or inconsistent {key}")
        return values.pop()

    if setting("GL_RENDERER:") != DRIVERS[card][1]:
        raise ValueError("Unexpected renderer")
    if not setting("MODE:").startswith("3, 640 x 480 fullscreen "):
        raise ValueError("Expected fullscreen 640 x 480")
    fmt = setting("PIXELFORMAT:")
    if not re.fullmatch(r"color\(16-bits\) Z\(16-bit\) stencil\(\d+-bits\)", fmt):
        raise ValueError(f"Expected 16-bit color and depth, got {fmt}")
    if (setting("texturemode:") != "GL_LINEAR_MIPMAP_NEAREST" or
            setting("texture bits:") != "16" or setting("picmip:") != "1"):
        raise ValueError("Unexpected texture settings")
    if (lines.count("execing rbplay.cfg") != 1 or
            [line for line in lines if line.startswith("Server: ")] != ["Server: q3dm7"] or
            server.count("InitGame: ") != 1 or server.count("ShutdownGame:") != 1):
        raise ValueError("Expected one complete q3dm7 match")
    init = server.split("InitGame: ", 1)[1].partition("\n")[0].strip() + "\\"
    for field in (r"\mapname\q3dm7", r"\g_gametype\0", r"\timelimit\10", r"\fraglimit\50"):
        if field + "\\" not in init:
            raise ValueError("Server settings do not match the fixed comparison")
    roster = sorted(line.split("^7 entered the game")[0] for line in lines
                    if line.endswith("^7 entered the game"))
    if (roster != ["Daemia", "Major", "UnnamedPlayer", "Visor"] or
            sorted(re.findall(r"ClientBegin: (\d+)", server)) != ["0", "1", "2", "3"]):
        raise ValueError("Expected the player, Daemia, Visor and Major")
    expected = {("0", "UnnamedPlayer", "sarge/krusade"), ("1", "Daemia", "major/daemia"),
                ("2", "Visor", "visor"), ("3", "Major", "major")}
    players = set()
    for slot, info in re.findall(r"ClientUserinfoChanged: (\d+) (.+)", server):
        fields = info.strip().split("\\")
        if len(fields) % 2:
            raise ValueError("Incomplete player settings")
        values = dict(zip(fields[::2], fields[1::2]))
        if slot != "0" and values.get("skill") != "3":
            raise ValueError("Unexpected bot skill")
        players.add((slot, values.get("n"), values.get("model")))
    if players != expected:
        raise ValueError("Wrong server roster or player model")
    return fmt


def verify_play(card, events):
    """Check one physical run and return the interval for the presenter trace."""
    return verify_minute(card, events, "3", (640, 480), late_joins=False)


def verify_minute(card, events, mode, size, *, late_joins):
    """Verify ten movement cycles, optionally with F6–F8 in cycles 2, 5 and 8."""
    if card not in DRIVERS:
        raise ValueError("Unknown graphics card")
    rows = list(events)
    if not all(isinstance(r, dict) and isinstance(r.get("us"), int) for r in rows):
        raise ValueError("Missing host timestamp")
    if any(a["us"] > b["us"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Host timestamps out of order")
    markers = [r for r in rows if r.get("phase") in ("start", "end", "counts")]
    if [r["phase"] for r in markers] != ["start", "end", "counts"]:
        raise ValueError("Expected one play interval and final counters")
    start, end, finish = markers
    if start.get("size") != list(size) or start.get("mode") != mode or end.get("mode") != mode:
        raise ValueError(f"Expected {mode} at {size[0]} x {size[1]}")
    a, b = start["us"], end["us"]
    if abs(b - a - 59_800_000) > 100_000 or finish["us"] - b > 100_000:
        raise ValueError("Expected ten 5.98 second cycles and immediate counter capture")
    # Compare each press and release against the same host start. Allow
    # 100 ms of scheduling jitter over the entire minute of scripted play.
    keys = [r for r in rows if r.get("phase") == "key" and a <= r["us"] <= b]
    count = 86 if late_joins else 80
    if len(keys) != count:
        raise ValueError(f"Expected exactly {count} input events during play")
    inputs = iter(keys)
    for cycle in range(10):
        turn = 105 if cycle % 2 else 106
        base = a + cycle * 5_980_000
        expected = [(0, 17, 1), (150, turn, 1), (300, 29, 1), (3000, 17, 0),
                    (3000, 57, 1), (3160, 57, 0), (5000, 29, 0), (5980, turn, 0)]
        if late_joins and cycle in (1, 4, 7):
            bot = 64 + (cycle - 1) // 3
            expected[3:3] = [(2300, bot, 1), (2380, bot, 0)]
        for ms, key, down in expected:
            row = next(inputs)
            if ((row.get("key"), row.get("down")) != (key, down) or
                    abs(row["us"] - base - ms * 1000) > 100_000):
                raise ValueError(f"Unexpected input or timing in cycle {cycle + 1}")

    for marker in (start, finish):
        values = marker.get("counts")
        if (not isinstance(values, list) or len(values) != 2 or
                not all(isinstance(n, int) and n >= 0 for n in values)):
            raise ValueError("Expected Voodoo2 and Radeon counters")
    active = 1 if card == "radeon" else 0
    delta = [new - old for old, new in zip(start["counts"], finish["counts"])]
    if delta[active] <= 0 or delta[1 - active] != 0:
        raise ValueError(f"Expected only {card} to advance during play")
    return dict(start_us=a, end_us=b, updates=delta[active],
                updates_per_second=round(delta[active] * 1e6 / (b - a), 2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('card', choices=DRIVERS)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--prepare', type=Path, metavar='NEW_DIRECTORY')
    action.add_argument('--check', nargs=2, type=Path, metavar=('CONSOLE', 'SERVER'))
    parser.add_argument('--play-events', type=Path, metavar='JSONL',
                        help="Check the scripted inputs and device counters during play")
    args = parser.parse_args()
    if args.play_events and not args.check:
        parser.error("--play-events requires --check")
    if args.prepare:
        args.prepare.mkdir()
        for filename, data in fixtures(args.card).items():
            (args.prepare / filename).write_bytes(data)
    else:
        try:
            fmt = verify(args.card, *(p.read_text(encoding='latin1') for p in args.check))
            result = {"card": args.card, "format": fmt}
            if args.play_events:
                with args.play_events.open() as source:
                    result.update(verify_play(args.card, map(json.loads, source)))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        print(json.dumps(result))
