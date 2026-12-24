#!/usr/bin/env python3
"""Generate and verify private Quake III Demo 1.11 join tests.

The log establishes game conditions. Measure cadence separately at display flips.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from quake3_compare import verify_minute
from quake3_modes import QUAKE3_MODES

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/radeon"))
from stage import APPEARANCES, local_play_scripts, match_settings, warm_settings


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


def fullscreen(mode):
    """Return the game mode number and requested dimensions."""
    if isinstance(mode, str):
        if re.fullmatch(r"[1-9][0-9]{2,3}x[1-9][0-9]{2,3}", mode):
            w, h = map(int, mode.split("x"))
            if (w >= 320 and h >= 200 and max(w, h) <= 3840 and min(w, h) <= 2160
                    and (w % 8 == 0 or (w >= 640 and h >= 480))):
                return -1, w, h
        raise ValueError("Expected a custom size such as 1920x1080")
    if mode not in range(len(QUAKE3_MODES)):
        raise ValueError("Unknown Quake III preset")
    return mode, *QUAKE3_MODES[mode]


def local_fixtures(mode, *, on_demand=False, respawn=False):
    """For a fresh disposable installation with the Local Play shortcut."""
    r_mode, width, height = fullscreen(mode)
    settings = [f"seta r_mode {r_mode}", "seta model sarge/krusade", "seta s_volume 0.5",
                "seta cg_forceModel 0", "seta cg_deferPlayers 0", "seta g_log rbmatch.log",
                "seta logfile 1", "seta g_gametype 0", "seta bot_minplayers 0",
                "seta fraglimit 50", "seta timelimit 10"]
    if r_mode == -1:
        settings[1:1] = [f"seta r_customwidth {width}", f"seta r_customheight {height}",
                         "seta r_customaspect 1"]
    # Engine waits also delay input commands, including turning and firing.
    # Trigger each arrival with a key while the game is accepting movement.
    commands = ["echo RB_END", "model", "modellist", "cg_forceModel", "cg_deferPlayers",
                "echo RB_BOTS", "viewpos", 'bind F5 "echo RB_TURN;viewpos"']
    for i, bot in enumerate(("Stripe", "Visor", "Daemia"), 1):
        commands.append(f'bind F{5+i} "echo RB_ARRIVE{i};addbot {bot} 3"')
    if respawn:
        commands.extend(['bind F9 "echo RB_FALL;viewpos;kill"', 'bind F10 "echo RB_ALIVE;viewpos"'])
    scripts = {"q3config.cfg": settings, "rbtest.cfg": commands}
    if on_demand:
        # Retain the same setup waits and map rearming in the control.
        scripts["rb3load.cfg"] = [line for line in local_play_scripts()["rb3load.cfg"]
                                  if not line.startswith("set model ")]
    return {name: ("\r\n".join(lines) + "\r\n").encode("ascii")
            for name, lines in scripts.items()}


def check_graphics(log, mode):
    r_mode, width, height = fullscreen(mode)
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


def check_roster(log, preloaded, commands, *, keyed=False):
    lines = [line.strip() for line in log.splitlines()]
    checks = commands + ["RB_END", '"model" is:"sarge/krusade^7"', '"cg_forceModel" is:"0^7"',
                         '"cg_deferPlayers" is:"0^7"', "RB_BOTS",
                         "RB_TURN" if keyed else "execing rbdelay.cfg",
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


def verify_menu_driver(log, startup):
    """The system GL library and MiniGL report the same Radeon renderer."""
    loads = [line.strip() for line in log.splitlines() if line.startswith("...calling LoadLibrary(")]
    if (len(loads) != 1 or loads[0] not in startup.splitlines() or
            not re.fullmatch(r"\.\.\.calling LoadLibrary\( '(?:[^']*\\)?rbq3gl\.dll' \): succeeded",
                             loads[0], re.I) or
            "...assuming 'rbq3gl' is a standalone driver" not in startup):
        raise ValueError("Expected one successful rbq3gl load at Local Play startup")


def verify_local(log, server, r_mode, *, on_demand=False, single_map=None, require_direct=False,
                 require_menu_driver=False):
    """Pair each local map with its server log. Reject carried or missing bots."""
    matches = re.split(r"^Server: ", log, flags=re.M)
    rounds = server.split("InitGame: ")[1:]
    if len(matches) != len(rounds) + 1:
        raise ValueError("Console and server map counts differ")
    if single_map is not None:
        if len(rounds) != 1 or matches[1].partition("\n")[0].strip() != single_map:
            raise ValueError("Expected exactly one match on the selected map")
    elif len(rounds) < 2:
        raise ValueError("Expected matching logs from at least two maps")
    if log.count("execing rb3local.cfg") != 1 or "execing rb3local.cfg" not in matches[0]:
        raise ValueError("Expected a single Local Play launch")
    startup = matches[0]
    if require_menu_driver:
        verify_menu_driver(log, startup)
    if require_direct and ("execing rb3wide.cfg" in log or startup.count("----- R_Init -----") != 1):
        raise ValueError("Expected a single direct renderer startup at the requested size")
    if "execing rb3wide.cfg" in startup:
        # Only the wide launcher may initialize a different mode first.
        # The menu and every match must then use the requested dimensions.
        init = startup.split("----- R_Init -----")
        if (fullscreen(r_mode)[1] <= 2048 or len(init) != 3 or
                log.count("execing rb3wide.cfg") != 1 or
                "execing rb3wide.cfg" not in init[0] or "execing rb3local.cfg" not in init[0]):
            raise ValueError("Unexpected wide launcher initialization")
        check_graphics(init[0] + init[1], 6)
        startup = init[2]
    check_graphics(startup, r_mode)
    names = []
    for number, (game, events) in enumerate(zip(matches[1:], rounds), 1):
        name = game.partition("\n")[0].strip()
        if not name or f"\\mapname\\{name}\\" not in events.partition("\n")[0]:
            raise ValueError("Server and console map names differ")
        names.append(name)
        # The demo reports the deliberate /disconnect between games as an error.
        lines = [line.strip() for line in game.splitlines() if line.strip()]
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
        check_roster(game, not on_demand, commands, keyed=True)
        if "execing rbdelay.cfg" in lines:
            raise ValueError("Queued waits can delay movement input")
        # A death or another server message can appear between samples.
        before = lines[lines.index("RB_BOTS") + 1:lines.index("RB_ARRIVE1")]
        poses = []
        for line in before:
            if line == "RB_TURN":
                poses.append(None)
            elif match := re.fullmatch(r"\(-?\d+ -?\d+ -?\d+\) : (-?\d+)", line):
                poses.append(int(match[1]) % 360)
        if len(poses) != 3 or poses[1] is not None or poses.count(None) != 1 or poses[0] == poses[2]:
            raise ValueError("Turn the player and press F5 before the first arrival")
        if (re.findall(r"ClientBegin: (\d+)", events) != ["0", "1", "2", "3"]
                or events.count("ShutdownGame:") != 1):
            raise ValueError("Incomplete server roster")
        models = re.findall(r"ClientUserinfoChanged: 0 [^\n]*?\\model\\([^\\\n]+)", events)
        player = "sarge/krusade"
        # Restoring rb3prefs.cfg sends a second player update even in the control.
        expected = [player, player] if on_demand else [player, *APPEARANCES, player]
        if models != expected or (
                events.rindex("ClientUserinfoChanged: 0 ") > events.index("ClientBegin: 1")):
            raise ValueError("Unexpected player appearance history before joins")
    return names


def join_times(names, server, phases):
    """Compare F6 to F8 on the host with bot 1 to bot 3 on the game clock."""
    intervals = []
    active = None
    last = -1
    for event in phases:
        if event["phase"] not in ("start", "key", "end"):
            continue
        stamp = event["us"]
        if not isinstance(stamp, int) or stamp < last:
            raise ValueError("Expected monotonic host times in microseconds")
        last = stamp
        if event["phase"] == "start":
            if active is not None:
                raise ValueError("Overlapping play intervals")
            active = event["mode"]
            keys = []
        elif event["phase"] == "end":
            if active is None or active != event["mode"]:
                raise ValueError("Unmatched play interval")
            if [code for code, _ in keys] != [64, 65, 66] or not keys[0][1] < keys[1][1] < keys[2][1]:
                raise ValueError("Expected separate F6, F7 and F8 presses during play")
            intervals.append((active, (keys[2][1] - keys[0][1]) / 1e6))
            active = None
        elif active is not None and event["down"] and event["key"] in (64, 65, 66):
            keys.append((event["key"], stamp))
    rounds = server.split("InitGame: ")[1:]
    if active is not None or [name for name, _ in intervals] != names or len(rounds) != len(names):
        raise ValueError("Play intervals must match the verified maps in order")
    result = []
    for (name, seconds), events in zip(intervals, rounds):
        arrivals = re.findall(r"^ *([0-9]+):([0-5][0-9]) +ClientBegin: ([123])\s*$", events, re.M)
        times = [int(m) * 60 + int(s) for m, s, _ in arrivals]
        if [bot for _, _, bot in arrivals] != ["1", "2", "3"] or times != sorted(times):
            raise ValueError("Expected three ordered server join timestamps")
        result.append((name, seconds, times[2] - times[0]))
    return result


def match_deaths(server):
    """Whole-match timestamps for local deaths on a verified single-map server."""
    if server.count("InitGame: ") != 1:
        raise ValueError("Expected a single server match")
    deaths = []
    for line in server.splitlines():
        if not re.match(r"\s*\S+\s+Kill:", line):
            continue
        event = re.match(r"\s*(\d+:[0-5]\d)\s+Kill:\s+\d+\s+(\d+)\s+\d+:", line)
        if not event:
            raise ValueError("Invalid kill event in server log")
        if event[2] == "0":
            deaths.append(event[1])
    return deaths


def verify_respawn(log, server, phases):
    """Check a separate ten-second interval after a verified Local Play minute."""
    markers = ("start", "end", "life_start", "fall", "return", "alive", "life_end", "life_counts")
    found = [row for row in phases if row["phase"] in markers]
    if [row["phase"] for row in found] != list(markers):
        raise ValueError("Expected one respawn interval after normal play")
    minute, end, start, fall, attack, alive, stop, finish = found
    a, b = start["us"], stop["us"]
    if (a <= end["us"] or end["mode"] != start["mode"] or stop["mode"] != end["mode"]
            or start.get("size") != minute["size"] or not 0 <= finish["us"] - b <= 100_000):
        raise ValueError("Respawn must follow the same match with immediate final counters")
    for row, ms in ((fall, 2000), (attack, 4000), (alive, 5500), (stop, 10000)):
        if abs(row["us"] - a - ms * 1000) > 100_000:
            raise ValueError("Unexpected respawn timing")
    # Hold forward and turn. F9 requests the in-game death. Attack after
    # two seconds, jump and sample the new position with F10 twice.
    expected = [(0, 106, 1), (0, 17, 1), (2000, 67, 1), (2090, 67, 0),
                (4000, 29, 1), (4250, 29, 0), (4500, 57, 1), (4650, 57, 0),
                (5500, 68, 1), (5590, 68, 0), (5800, 29, 1), (9500, 29, 0),
                (9500, 68, 1), (9590, 68, 0), (10000, 17, 0), (10000, 106, 0)]
    keys = [row for row in phases if row["phase"] == "key" and a <= row["us"] <= b]
    if len(keys) != len(expected):
        raise ValueError("Incomplete or extra respawn inputs")
    for row, (ms, key, down) in zip(keys, expected):
        if ((row["key"], row["down"]) != (key, down)
                or abs(row["us"] - a - ms * 1000) > 100_000):
            raise ValueError("Unexpected respawn key or timing")
    deaths = re.findall(r"^ *(\d+:[0-5]\d) +Kill: 0 0 \d+: .*by MOD_SUICIDE\s*$", server, re.M)
    if len(deaths) != 1 or deaths[0] not in match_deaths(server):
        raise ValueError("Expected one server-confirmed local death from F9")
    # The server clock has whole-second resolution. Anchor the death to
    # the last join so an earlier death cannot satisfy this interval.
    last_join = re.findall(r"^ *(\d+):([0-5]\d) +ClientBegin: 3\s*$", server, re.M)
    f8 = [row["us"] for row in phases if row["phase"] == "key" and row["key"] == 66
          and row["down"] and minute["us"] <= row["us"] <= end["us"]]
    if len(f8) != 1 or len(last_join) != 1:
        raise ValueError("Expected one F8 and the third bot's arrival")
    m, s = map(int, deaths[0].split(":"))
    jm, js = map(int, last_join[0])
    if abs((m - jm) * 60 + s - js - (keys[2]["us"] - f8[0]) / 1e6) > 2:
        raise ValueError("Death time does not match the interval from F8 to F9")
    lines = [line.strip() for line in log.splitlines()]
    marks = [i for i, line in enumerate(lines) if line in ("RB_FALL", "RB_ALIVE")]
    if [lines[i] for i in marks] != ["RB_FALL", "RB_ALIVE", "RB_ALIVE"]:
        raise ValueError("Missing game acknowledgments for the respawn keys")
    poses = []
    for i, j in zip(marks, marks[1:] + [len(lines)]):
        samples = [line for line in lines[i + 1:j]
                   if re.fullmatch(r"\(-?\d+ -?\d+ -?\d+\) : -?\d+", line)]
        if len(samples) != 1:
            raise ValueError("Expected one view position per respawn key")
        poses.append(samples[0])
    if poses[0].split(" : ")[0] == poses[1].split(" : ")[0] or poses[1] == poses[2]:
        raise ValueError("Missing change of position and subsequent movement")
    for marker in (start, finish):
        counts = marker.get("counts")
        if (not isinstance(counts, list) or len(counts) != 2
                or not all(type(v) is int and v >= 0 for v in counts)):
            raise ValueError("Expected both graphics counters for respawn")
    updates = finish["counts"][1] - start["counts"][1]
    if updates <= 0 or start["counts"][0] != finish["counts"][0]:
        raise ValueError("Expected only Radeon to advance during respawn")
    return dict(start_us=a, fall_us=fall["us"], attack_us=attack["us"], alive_us=alive["us"],
                end_us=b, death=deaths[0], updates=updates, views=poses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--prepare-local", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--check-local", type=Path, nargs=2, metavar=("CONSOLE_LOG", "SERVER_LOG"))
    parser.add_argument("--play-events", type=Path, metavar="JSONL",
                        help="Compare timed F6 through F8 input with the server clock on each map")
    parser.add_argument("--check-minute", action="store_true",
                        help="Check ten movement cycles, all bot keys and both graphics counters")
    parser.add_argument("--single-map", metavar="MAP",
                        help="Check a fresh single-map Local Play run instead of map transitions")
    parser.add_argument("--require-direct", action="store_true",
                        help="Require one renderer initialization without the wide startup script")
    parser.add_argument("--require-menu-driver", action="store_true",
                        help="Require Local Play to load rbq3gl.dll without falling back to another driver")
    action.add_argument("--check", type=Path, nargs=2, metavar=("ON_DEMAND_LOG", "PRELOAD_LOG"))
    parser.add_argument("--on-demand", action="store_true",
                        help="Use a disposable Local Play control without model preloading")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--r-mode", type=int, default=6, choices=range(len(QUAKE3_MODES)),
                      help="fullscreen preset for local fixtures and log checks (default 6)")
    mode.add_argument("--custom-size", metavar="WIDTHxHEIGHT", dest="r_mode",
                      help="request a custom fullscreen mode for Local Play")
    parser.add_argument("--respawn", action="store_true",
                        help="Include F9 and F10 for a separate death and respawn check after the minute")
    args = parser.parse_args()
    if args.respawn and not (args.prepare_local or args.check_minute):
        parser.error("--respawn requires --prepare-local or --check-minute")
    if args.check_minute and not (args.single_map and args.play_events):
        parser.error("--check-minute requires --single-map and --play-events")
    if args.play_events and not args.check_local:
        parser.error("--play-events requires --check-local")
    if args.single_map is not None and not args.check_local:
        parser.error("--single-map requires --check-local")
    if args.require_direct and not args.check_local:
        parser.error("--require-direct requires --check-local")
    if args.require_menu_driver and not args.check_local:
        parser.error("--require-menu-driver requires --check-local")
    if args.on_demand and not (args.prepare_local or args.check_local):
        parser.error("--on-demand requires --prepare-local or --check-local")
    if isinstance(args.r_mode, str):
        if not (args.prepare_local or args.check_local):
            parser.error("--custom-size requires --prepare-local or --check-local")
        try:
            fullscreen(args.r_mode)
        except ValueError as error:
            parser.error(str(error))
    if args.prepare or args.prepare_local:
        folder = args.prepare or args.prepare_local
        files = fixtures() if args.prepare else local_fixtures(
            args.r_mode, on_demand=args.on_demand, respawn=args.respawn)
        folder.mkdir(mode=0o700)
        for name, data in files.items():
            (folder / name).write_bytes(data)
    elif args.check_local:
        console, server = (p.read_text(encoding="latin1") for p in args.check_local)
        names = verify_local(console, server, args.r_mode, on_demand=args.on_demand,
                             single_map=args.single_map, require_direct=args.require_direct,
                             require_menu_driver=args.require_menu_driver)
        print("Local roster and model checks passed for", ", ".join(names))
        if args.play_events:
            with args.play_events.open() as file:
                phases = [json.loads(line) for line in file]
            intervals = join_times(names, server, phases)
            for name, host, guest in intervals:
                print(f"{name} input interval {host:.3f} s, server arrivals {guest} s apart")
            if args.check_minute:
                result = verify_minute("radeon", phases, args.single_map, fullscreen(args.r_mode)[1:],
                                       late_joins=True)
                result["match_local_deaths"] = match_deaths(server)
                if args.respawn:
                    result["respawn"] = verify_respawn(console, server, phases)
                print(json.dumps(result))
    else:
        for path, mode in zip(args.check, ("6a", "6b")):
            verify(path.read_text(encoding="latin1"), mode, args.r_mode)
        print("Both rosters and player model checks passed.")
