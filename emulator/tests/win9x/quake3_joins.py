#!/usr/bin/env python3
"""Generate and verify a matched pair of private Quake III Demo 1.11 games.

The log establishes game conditions. Measure cadence separately at display flips.
"""
import argparse
from pathlib import Path
import re
import sys

from quake3_modes import QUAKE3_MODES

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/radeon"))
from stage import match_settings, warm_settings


def fixtures():
    # Reuse small config files to stay within the demo's command buffer.
    delay = []
    for i, bot in enumerate(("Stripe", "Visor", "Daemia"), 1):
        delay += ["exec pause.cfg"] * (12 if i == 1 else 7)
        delay += [f"echo RB_ARRIVE{i}", f"addbot {bot} 3"]
    scripts = {"pause.cfg": ["wait"] * 100, "rbdelay.cfg": delay}
    for mode in ("6a", "6b"):
        play = ["set model sarge/krusade"] + match_settings()
        play.insert(3, "set logfile 1")
        play[-2] = f'set activeAction "exec rbwarm{mode}.cfg"'
        warm = ["echo RB_START", "model"] + warm_settings()
        if mode == "6a":
            warm = [s for s in warm if not s.startswith("set model ")]
        warm += ["echo RB_END", "model", "modellist", "cg_forceModel",
                 "cg_deferPlayers", "echo RB_BOTS", "exec rbdelay.cfg"]
        scripts[f"rbplay{mode}.cfg"] = play
        scripts[f"rbwarm{mode}.cfg"] = warm
    return {name: ("\r\n".join(lines) + "\r\n").encode("ascii")
            for name, lines in scripts.items()}


def verify(log, mode, r_mode=6):
    if mode not in ("6a", "6b"):
        raise ValueError("Expected 6a or 6b")
    if r_mode not in range(len(QUAKE3_MODES)):
        raise ValueError("Unknown Quake III preset")
    width, height = QUAKE3_MODES[r_mode]
    if re.search(r"overflow|couldn't exec|unknown command|failed to load|^ERROR", log, re.I | re.M):
        raise ValueError("Game reported a load or script error")
    lines = [line.strip() for line in log.splitlines()]
    for prefix in ("Server: q3dm7", "GL_RENDERER: RADEON 7000 DDR x86",
                   f"MODE: {r_mode}, {width} x {height} fullscreen",
                   "PIXELFORMAT: color(32-bits)"):
        # The game may initialize graphics more than once. Reject any fallback.
        key = prefix.split(":", 1)[0] + ":"
        entries = [s for s in lines if s.startswith(key)]
        if not entries or any(not s.startswith(prefix) for s in entries):
            raise ValueError(f"Expected {prefix}")
    checks = [f"execing rbwarm{mode}.cfg", "RB_START", '"model" is:"sarge/krusade^7"',
              "Writing rb3prefs.cfg.", "execing rb3prefs.cfg", "RB_END",
              '"model" is:"sarge/krusade^7"', '"cg_forceModel" is:"0^7"',
              '"cg_deferPlayers" is:"0^7"', "RB_BOTS", "execing rbdelay.cfg",
              "RB_ARRIVE1", "Stripe^7 entered the game", "RB_ARRIVE2",
              "Visor^7 entered the game", "RB_ARRIVE3", "Daemia^7 entered the game"]
    pos = 0
    for prefix in checks:
        while pos < len(lines) and not lines[pos].startswith(prefix):
            pos += 1
        if pos == len(lines):
            raise ValueError(f"Missing or out of order: {prefix}")
        pos += 1
    arrivals = [s for s in lines if s.endswith("^7 entered the game")]
    if arrivals != [n + "^7 entered the game" for n in ("UnnamedPlayer", "Stripe", "Visor", "Daemia")]:
        raise ValueError("Unexpected player list")
    models = ("sarge",) if mode == "6a" else ("sarge", "grunt", "major", "visor")
    expected = {f"{model}/{part}" for model in models for part in ("head", "upper", "lower")}
    listing = log.split("RB_END", 1)[1].split("RB_BOTS", 1)[0]
    if set(re.findall(r"models/players/([^/\s]+/(?:head|upper|lower))\.md3", listing)) != expected:
        raise ValueError("Unexpected player models before joins")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--check", type=Path, nargs=2, metavar=("ON_DEMAND_LOG", "PRELOAD_LOG"))
    parser.add_argument("--r-mode", type=int, default=6, choices=range(len(QUAKE3_MODES)),
                        help="expected fullscreen preset when checking logs (default 6)")
    args = parser.parse_args()
    if args.prepare:
        args.prepare.mkdir(mode=0o700)
        for name, data in fixtures().items():
            (args.prepare / name).write_bytes(data)
    else:
        for path, mode in zip(args.check, ("6a", "6b")):
            verify(path.read_text(encoding="latin1"), mode, args.r_mode)
        print("Both rosters and player model checks passed.")
