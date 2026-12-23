#!/usr/bin/env python3
"""Generate and verify private Quake III Demo 1.11 join tests.

The log establishes game conditions. Measure cadence separately at display flips.
"""
import argparse
from pathlib import Path
import re
import sys

from quake3_modes import QUAKE3_MODES

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/radeon"))
from stage import APPEARANCES, match_settings, warm_settings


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


def local_fixtures(r_mode):
    """For a fresh disposable installation with the Local Play shortcut."""
    if r_mode not in range(len(QUAKE3_MODES)):
        raise ValueError("Unknown Quake III preset")
    settings = [f"seta r_mode {r_mode}", "seta model sarge/krusade", "seta s_volume 0.5",
                "seta cg_forceModel 0", "seta cg_deferPlayers 0", "seta g_log rbmatch.log",
                "seta logfile 1", "seta g_gametype 0", "seta bot_minplayers 0",
                "seta fraglimit 50", "seta timelimit 10"]
    commands = ["echo RB_END", "model", "modellist", "cg_forceModel", "cg_deferPlayers",
                "echo RB_BOTS", "exec rbdelay.cfg"]
    return {"q3config.cfg": ("\r\n".join(settings) + "\r\n").encode("ascii"),
            "rbtest.cfg": ("\r\n".join(commands) + "\r\n").encode("ascii"),
            "pause.cfg": b"wait\r\n" * 60, "rbdelay.cfg": fixtures()["rbdelay.cfg"]}


def check_graphics(log, r_mode):
    if r_mode not in range(len(QUAKE3_MODES)):
        raise ValueError("Unknown Quake III preset")
    width, height = QUAKE3_MODES[r_mode]
    if re.search(r"overflow|couldn't exec|unknown command|failed to load|^ERROR", log, re.I | re.M):
        raise ValueError("Game reported a load or script error")
    lines = [line.strip() for line in log.splitlines()]
    for prefix in ("GL_RENDERER: RADEON 7000 DDR x86",
                   f"MODE: {r_mode}, {width} x {height} fullscreen",
                   "PIXELFORMAT: color(32-bits)"):
        # The game may initialize graphics more than once. Reject any fallback.
        key = prefix.split(":", 1)[0] + ":"
        entries = [s for s in lines if s.startswith(key)]
        if not entries or any(not s.startswith(prefix) for s in entries):
            raise ValueError(f"Expected {prefix}")
    return lines


def check_roster(log, preloaded, commands):
    lines = [line.strip() for line in log.splitlines()]
    checks = commands + ["RB_END", '"model" is:"sarge/krusade^7"', '"cg_forceModel" is:"0^7"',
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
    models = ("sarge", "grunt", "major", "visor") if preloaded else ("sarge",)
    expected = {f"{model}/{part}" for model in models for part in ("head", "upper", "lower")}
    listing = log.split("RB_END", 1)[1].split("RB_BOTS", 1)[0]
    if set(re.findall(r"models/players/([^/\s]+/(?:head|upper|lower))\.md3", listing)) != expected:
        raise ValueError("Unexpected player models before joins")


def verify(log, mode, r_mode=6):
    if mode not in ("6a", "6b"):
        raise ValueError("Expected 6a or 6b")
    lines = check_graphics(log, r_mode)
    if [s for s in lines if s.startswith("Server:")] != ["Server: q3dm7"]:
        raise ValueError("Expected one match on q3dm7")
    check_roster(log, mode == "6b", [
        f"execing rbwarm{mode}.cfg", "RB_START", '"model" is:"sarge/krusade^7"',
        "Writing rb3prefs.cfg.", "execing rb3prefs.cfg"])


def verify_local(log, server, r_mode):
    """Pair each local map with its server log. Reject carried or missing bots."""
    matches = re.split(r"^Server: ", log, flags=re.M)
    rounds = server.split("InitGame: ")[1:]
    if len(rounds) < 2 or len(matches) != len(rounds) + 1:
        raise ValueError("Expected matching logs from at least two maps")
    if log.count("execing rb3local.cfg") != 1 or "execing rb3local.cfg" not in matches[0]:
        raise ValueError("Expected a single Local Play launch")
    check_graphics(matches[0], r_mode)
    names = []
    for number, (game, events) in enumerate(zip(matches[1:], rounds), 1):
        name = game.partition("\n")[0].strip()
        if not name or f"\\mapname\\{name}\\" not in events.partition("\n")[0]:
            raise ValueError("Server and console map names differ")
        names.append(name)
        # The demo reports the deliberate /disconnect between games as an error.
        lines = game.splitlines()
        disconnect = "ERROR: Disconnected from server"
        if lines.count(disconnect) != int(number < len(rounds)):
            raise ValueError("Expected a disconnect only between maps")
        if number < len(rounds):
            index = lines.index(disconnect)
            if "Daemia^7 entered the game" not in lines[:index]:
                raise ValueError("Disconnected before the last arrival")
            lines.pop(index)
        check_graphics("\n".join(lines), r_mode)
        commands = ["execing rb3load.cfg", "Writing rb3prefs.cfg.", "execing rb3prefs.cfg",
                    "execing rbtest.cfg"]
        if any(lines.count(command) != 1 for command in commands):
            raise ValueError("Missing or repeated map script")
        check_roster(game, True, commands)
        if (re.findall(r"ClientBegin: (\d+)", events) != ["0", "1", "2", "3"]
                or events.count("ShutdownGame:") != 1):
            raise ValueError("Incomplete server roster")
        models = re.findall(r"ClientUserinfoChanged: 0 [^\n]*?\\model\\([^\\\n]+)", events)
        player = "sarge/krusade"
        if models != [player, *APPEARANCES, player] or (
                events.rindex("ClientUserinfoChanged: 0 ") > events.index("ClientBegin: 1")):
            raise ValueError("Expected all appearances and the original player before joins")
    return names


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--prepare-local", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--check-local", type=Path, nargs=2, metavar=("CONSOLE_LOG", "SERVER_LOG"))
    action.add_argument("--check", type=Path, nargs=2, metavar=("ON_DEMAND_LOG", "PRELOAD_LOG"))
    parser.add_argument("--r-mode", type=int, default=6, choices=range(len(QUAKE3_MODES)),
                        help="fullscreen preset for local fixtures and log checks (default 6)")
    args = parser.parse_args()
    if args.prepare or args.prepare_local:
        folder = args.prepare or args.prepare_local
        files = fixtures() if args.prepare else local_fixtures(args.r_mode)
        folder.mkdir(mode=0o700)
        for name, data in files.items():
            (folder / name).write_bytes(data)
    elif args.check_local:
        console, server = (p.read_text(encoding="latin1") for p in args.check_local)
        print("Local roster and model checks passed for", ", ".join(
            verify_local(console, server, args.r_mode)))
    else:
        for path, mode in zip(args.check, ("6a", "6b")):
            verify(path.read_text(encoding="latin1"), mode, args.r_mode)
        print("Both rosters and player model checks passed.")
