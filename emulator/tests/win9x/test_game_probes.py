"""Fixture-free checks for the private Win9x capture runners."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import capture_dos
import capture_game
import capture_gl
import capture_modes
import capture_low
import capture_vga
import check_boards
import check_graphics
import check_quake3_turn
import game_clock
import quake3_compare
import quake3_joins
import capture_library as library
from capture_graphics import display_counters, guest as graphics_guest
from game_session import GameSession


class GameClockTests(unittest.TestCase):
    rows = ["1 clock 0 4294967290 4270 3e8 3e8 80 100",
            "1000001 clock 1 794 5070 3e8 708 77359480 7a1300",
            "2000001 clock 2 1794 6070 3e8 af0 ee6b2880 112a980"]
    events = [{"phase": "start", "mode": "q3dm7", "us": 1},
              {"phase": "key", "us": 2},
              {"phase": "end", "mode": "q3dm7", "us": 2000001}]

    def test_clocks_in_play_and_millisecond_wrap(self):
        report = game_clock.intervals(game_clock.samples(self.rows), self.events)
        self.assertEqual(list(report), [("q3dm7", 2, 1.0, 0.8, 0.8, 0.8, 0.8, 2000.0)])

    def test_reject_broken_clock_trace(self):
        for bad in ("clock 3", "clock 0"):
            with self.assertRaises(ValueError):
                game_clock.samples([self.rows[0], self.rows[1].replace("clock 1", bad)])
        for a, b in (("1000001", "1"), ("3e8", "0"), ("3e8", "400"), ("708", "0")):
            with self.assertRaises(ValueError):
                game_clock.samples([self.rows[0], self.rows[1].replace(a, b)])
        rows = game_clock.samples(self.rows)
        for events in ([], self.events[:-1], self.events[1:], self.events[:1] + self.events,
                       self.events[:2] + [dict(self.events[-1], mode="q3dm1")],
                       self.events[:2] + [dict(self.events[-1], us=1000001)]):
            with self.assertRaises(ValueError):
                list(game_clock.intervals(rows, events))


class Quake3TurnTests(unittest.TestCase):
    def setUp(self):
        self.size = (144, 256)
        self.before = Image.new("RGB", self.size, "black")
        self.before.paste("white", (0, 0, 72, 128))
        self.before.paste("blue", (72, 128, 144, 256))
        self.after = self.before.point(lambda c: 255 - c)

    def check(self):
        return check_quake3_turn.suspect_bands(self.before, self.after, self.size)

    def test_turn_and_resize(self):
        self.assertEqual(self.check(), [])
        self.after = self.after.crop((0, 0, 144, 240))
        with self.assertRaises(ValueError):
            self.check()

    def test_blank_page_even_with_large_changes(self):
        self.after.paste("gray", (0, 64, 144, 256))
        self.assertEqual(self.check(), [("solid color", "rows", 64, 255)])

    def test_stale_scene_with_small_overlay(self):
        box = (0, 128, 144, 256)
        self.after.paste(self.before.crop(box), box)
        self.after.paste("red", (10, 200, 20, 220))
        self.assertEqual(self.check(), [("little change", "rows", 128, 255)])

    def test_right_edge_including_short_band(self):
        box = (64, 0, 144, 256)
        self.after.paste(self.before.crop(box), box)
        self.assertEqual(self.check(), [("little change", "columns", 64, 143)])


class Quake3CompareTests(unittest.TestCase):
    server = (r"InitGame: \mapname\q3dm7\g_gametype\0\timelimit\10\fraglimit\50" + "\n" +
              r"ClientUserinfoChanged: 0 n\UnnamedPlayer\model\sarge/krusade" + "\n" +
              r"ClientUserinfoChanged: 1 n\Daemia\model\major/daemia\skill\3" + "\n" +
              r"ClientUserinfoChanged: 2 n\Visor\model\visor\skill\3" + "\n" +
              r"ClientUserinfoChanged: 3 n\Major\model\major\skill\3" + "\n" +
              "".join(f"ClientBegin: {n}\n" for n in range(4)) + "ShutdownGame:\n")

    def log(self, card, stencil):
        return "\n".join([
            "execing rbplay.cfg", "Server: q3dm7",
            "GL_RENDERER: " + quake3_compare.DRIVERS[card][1],
            f"PIXELFORMAT: color(16-bits) Z(16-bit) stencil({stencil}-bits)",
            "MODE: 3, 640 x 480 fullscreen hz:N/A",
            "texturemode: GL_LINEAR_MIPMAP_NEAREST", "picmip: 1", "texture bits: 16",
            *(f"{name}^7 entered the game" for name in ("Daemia", "Major", "Visor", "UnnamedPlayer")),
        ])

    def test_same_fixture_except_driver(self):
        left = quake3_compare.fixtures("radeon")
        right = quake3_compare.fixtures("voodoo2")
        self.assertIn(b"seta timedemo 0\r\n", left["q3config.cfg"])
        self.assertIn(b"map q3dm7\r\n", left["rbplay.cfg"])
        self.assertIn(b"r_glDriver opengl32 ", left["rbq3.bat"])
        self.assertIn(b"r_glDriver 3dfxvgl ", right["rbq3.bat"])
        left["rbq3.bat"] = left["rbq3.bat"].replace(b"opengl32", b"3dfxvgl")
        self.assertEqual(left, right)

    def test_report_actual_stencil(self):
        for card, stencil in (("radeon", 0), ("voodoo2", 8)):
            fmt = quake3_compare.verify(card, self.log(card, stencil), self.server)
            self.assertIn(f"stencil({stencil}-bits)", fmt)

    def play_events(self, card):
        rows = [dict(phase="start", us=1234, mode="3", size=[640, 480], counts=[9, 11])]
        now = 1234
        for turn in [106, 105] * 5:
            for delay, key, down in [(0, 17, 1), (150, turn, 1), (150, 29, 1),
                                     (2700, 17, 0), (0, 57, 1), (160, 57, 0),
                                     (1840, 29, 0), (980, turn, 0)]:
                now += delay * 1000
                rows.append(dict(phase="key", key=key, down=down, us=now))
        rows.append(dict(phase="end", us=now + 500, mode="3"))
        counts = [9, 7486] if card == "radeon" else [7484, 11]
        rows.append(dict(phase="counts", us=now + 1000, counts=counts))
        rows.append(dict(phase="key", us=now + 2000, key=41, down=1))
        return rows

    def test_late_join_minute(self):
        rows = self.play_events("radeon")
        rows[0].update(mode="q3dm7", size=[2160, 1350])
        rows[-3]["mode"] = "q3dm7"
        for key, offset in [(64, 8280), (65, 26220), (66, 44160)]:
            rows.extend(dict(phase="key", key=key, down=down, us=1234 + 1000 * (offset + delay))
                        for down, delay in [(1, 0), (0, 80)])
        rows.sort(key=lambda r: r["us"])

        def verify(events):
            return quake3_compare.verify_minute("radeon", events, "q3dm7", (2160, 1350),
                                                late_joins=True)

        self.assertEqual(verify(rows)["updates"], 7475)
        release = next(i for i, r in enumerate(rows) if r.get("key") == 65 and not r["down"])
        for change in ({"key": 66}, {"down": 1}, {"us": rows[release]["us"] + 150000}):
            bad = rows.copy()
            bad[release] = dict(rows[release], **change)
            with self.assertRaises(ValueError):
                verify(bad)
        with self.assertRaises(ValueError):
            verify(rows[:release] + rows[release + 1:])
        with self.assertRaises(ValueError):
            verify([dict(rows[0], size=[640, 480])] + rows[1:])

    def test_match_deaths_are_local_and_use_game_time(self):
        server = ("  0:00 InitGame: test\n  0:37 Kill: 1 0 1: hit\n"
                  "  1:01 Kill: 1 3 8: hit\n  1:07 Kill: 0 0 8: self\n")
        self.assertEqual(quake3_joins.match_deaths(server), ["0:37", "1:07"])
        self.assertEqual(quake3_joins.match_deaths("0:00 InitGame: test\n0:20 Kill: 0 1 1: hit"), [])
        for bad in (server + server, server.replace("1:07", "1:87")):
            with self.assertRaises(ValueError):
                quake3_joins.match_deaths(bad)

    def test_compare_recomputes_rates_from_active_device(self):
        for card in ("radeon", "voodoo2"):
            got = quake3_compare.verify_play(card, iter(self.play_events(card)))
            self.assertEqual(got, dict(start_us=1234, end_us=59801734,
                                       updates=7475, updates_per_second=125.0))

    def test_compare_rejects_inconsistent_movement_and_counts(self):
        events = self.play_events("radeon")
        for pos, change in [(0, {"mode": "4"}), (0, {"size": [800, 600]}),
                            (2, {"key": 105}), (6, {"down": 1}), (7, {"us": 4800000}),
                            (7, {"us": 1}), (81, {"phase": "start"}),
                            (82, {"counts": [10, 7486]}), (82, {"counts": [9, 10]}),
                            (82, {"counts": [7475]}), (82, {"us": None})]:
            with self.subTest(pos=pos, change=change), self.assertRaises(ValueError):
                rows = list(events)
                rows[pos] = dict(rows[pos], **change)
                quake3_compare.verify_play("radeon", rows)
        with self.assertRaises(ValueError):
            quake3_compare.verify_play("radeon", events[:30] + events[31:])
        with self.assertRaises(ValueError):
            quake3_compare.verify_play("voodoo2", events)

    def test_reject_fallback_and_unmatched_settings(self):
        log = self.log("radeon", 0)
        for bad in (log + "\nGL_RENDERER: Software", log.replace("16-bits", "32-bits"),
                    log.replace("640 x 480", "800 x 600"), log.replace("texture bits: 16", "texture bits: 0"),
                    log.replace("Daemia", "Stripe")):
            with self.assertRaises(ValueError):
                quake3_compare.verify("radeon", bad, self.server)
        for bad in (self.server.replace("q3dm7", "q3dm1"),
                    self.server.replace(r"skill\3", r"skill\1"),
                    self.server.replace("sarge/krusade", "visor")):
            with self.assertRaises(ValueError):
                quake3_compare.verify("radeon", log, bad)


class Quake3JoinTests(unittest.TestCase):
    def test_same_match_and_waits(self):
        files = quake3_joins.fixtures()
        self.assertEqual(len(files), 6)
        self.assertLess(max(map(len, files.values())), 2048)
        self.assertEqual(files["rbplay6b.cfg"].replace(b"6b", b"6a"), files["rbplay6a.cfg"])
        warm = files["rbwarm6b.cfg"].splitlines()
        self.assertEqual([s for s in warm if not s.startswith(b"set model ")],
                         files["rbwarm6a.cfg"].splitlines())
        self.assertEqual(files["pause.cfg"], b"wait\r\n" * 100)
        self.assertEqual(files["rbdelay.cfg"].count(b"exec pause.cfg"), 26)
        self.assertEqual(files["rbdelay.cfg"].count(b"addbot "), 3)

    def test_join_times(self):
        server = (" 0:00 InitGame: test\n  0:00 ClientBegin: 0\n"
                  "  0:27 ClientBegin: 1\n  0:55 ClientBegin: 2\n  1:22 ClientBegin: 3\n")
        events = [{"phase": "start", "mode": "q3dm7", "us": 1000},
                  {"phase": "key", "key": 64, "down": 1, "us": 20_000_000},
                  {"phase": "key", "key": 64, "down": 0, "us": 20_100_000},
                  {"phase": "key", "key": 65, "down": 1, "us": 56_000_000},
                  {"phase": "key", "key": 66, "down": 1, "us": 91_800_000},
                  {"phase": "end", "mode": "q3dm7", "us": 108_000_000}]
        compare = quake3_joins.join_times
        self.assertEqual(compare(["q3dm7"], server, events), [("q3dm7", 71.8, 55)])
        for broken in (events[:-1], events[:3] + events[4:], events[:2] + events[1:],
                       events[:4] + [dict(events[4], us=50_000_000)] + events[5:]):
            with self.assertRaises(ValueError):
                compare(["q3dm7"], server, broken)
        with self.assertRaises(ValueError):
            compare(["q3dm1"], server, events)
        for bad in ("1:88", "0:12", ""):
            with self.assertRaises(ValueError):
                compare(["q3dm7"], server.replace("1:22", bad), events)

    def test_respawn(self):
        base = quake3_joins.local_fixtures("2560x1600")["rbtest.cfg"]
        commands = quake3_joins.local_fixtures("2560x1600", respawn=True)["rbtest.cfg"]
        self.assertTrue(commands.startswith(base))
        self.assertNotIn(b"bind F9", base)
        self.assertIn(b'bind F9 "echo RB_FALL;viewpos;kill"', commands)
        self.assertIn(b'bind F10 "echo RB_ALIVE;viewpos"', commands)
        log = ("RB_FALL \n(0 0 0) : 5\nRB_ALIVE\n(10 1 1) : -90\n"
               "RB_ALIVE\n(15 1 1) : 100\n")
        server = ("0:00 InitGame: test\n 0:56 ClientBegin: 3\n"
                  " 1:15 Kill: 0 0 20: p killed p by MOD_SUICIDE\n")
        markers = [("start", -61000), ("end", -1000), ("life_start", 0), ("fall", 2000), ("return", 4000),
                   ("alive", 5500), ("life_end", 10000), ("life_counts", 10003)]
        events = [dict(phase=name, us=61000000 + ms * 1000, mode="q3dm7", size=[2560, 1600],
                       counts=[0, 800 if name == "life_counts" else 100]) for name, ms in markers]
        keys = [(-17000, 66), (0, 106), (0, 17), (2000, 67), (2090, -67), (4000, 29), (4250, -29),
                (4500, 57), (4650, -57), (5500, 68), (5590, -68), (5800, 29), (9500, -29),
                (9500, 68), (9590, -68), (10000, -17), (10000, -106)]
        for ms, code in keys:
            events.append(dict(phase="key", us=61000000 + ms * 1000, key=abs(code), down=int(code > 0)))
        events.sort(key=lambda row: row["us"])
        check = quake3_joins.verify_respawn
        self.assertEqual(check(log, server, events)["updates"], 700)
        for bad in (log.replace("RB_FALL", ""), log.replace("10 1 1", "0 0 0"),
                    log.replace("15 1 1) : 100", "10 1 1) : -90")):
            with self.assertRaises(ValueError):
                check(bad, server, events)
        for bad in (server.replace("0 0 20", "0 2 20"), server.replace("1:15", "0:45")):
            with self.assertRaises(ValueError):
                check(log, bad, events)
        for bad in ([r for r in events if r.get("key") != 67],
                    [dict(r, size=[640, 480]) if r["phase"] == "life_start" else r for r in events],
                    [dict(r, counts=[1, 800]) if r["phase"] == "life_counts" else r for r in events],
                    [dict(r, us=r["us"] + 120000) if r["phase"] == "fall" else r for r in events]):
            with self.assertRaises(ValueError):
                check(log, server, bad)

    def test_local_join_scripts(self):
        files = quake3_joins.local_fixtures(10)
        self.assertEqual(set(files), {"q3config.cfg", "rbtest.cfg"})
        self.assertIn(b"seta r_mode 10\r\n", files["q3config.cfg"])
        self.assertNotIn(b"wait", files["rbtest.cfg"])
        self.assertIn(b'viewpos\r\nbind F5 "echo RB_TURN;viewpos"', files["rbtest.cfg"])
        for i, bot in enumerate(("Stripe", "Visor", "Daemia"), 1):
            command = f'bind F{5+i} "echo RB_ARRIVE{i};addbot {bot} 3"'
            self.assertIn(command.encode(), files["rbtest.cfg"])
        self.assertLess(max(map(len, files.values())), 2048)
        with self.assertRaises(ValueError):
            quake3_joins.local_fixtures(12)

    def test_local_on_demand(self):
        files = quake3_joins.local_fixtures(10, on_demand=True)
        control = files.pop("rb3load.cfg").splitlines()
        self.assertEqual(files, quake3_joins.local_fixtures(10))
        self.assertEqual(control.count(b"wait"), quake3_joins.warm_settings().count("wait"))
        self.assertFalse(any(line.startswith(b"set model ") for line in control))
        self.assertEqual(control[-1], b'set activeAction "exec rb3load.cfg"')

    def test_custom_fullscreen_settings(self):
        cfg = quake3_joins.local_fixtures("1920x1080")["q3config.cfg"]
        self.assertIn(b"seta r_mode -1\r\nseta r_customwidth 1920\r\n"
                      b"seta r_customheight 1080\r\nseta r_customaspect 1\r\n", cfg)
        tall = quake3_joins.local_fixtures("1440x2560")["q3config.cfg"]
        self.assertIn(b"seta r_customwidth 1440\r\nseta r_customheight 2560\r\n", tall)
        for size in ("3840x2160", "2160x3840", "3440x1440", "1366x768",
                     "2731x1536", "1537x2731"):
            self.assertEqual(quake3_joins.fullscreen(size), (-1, *map(int, size.split("x"))))
        for bad in ["639x480", "641x479", "1920x0", "2048x1536\nquit", "3848x2160", -1,
                    "1440x3841", "2168x2168"]:
            with self.assertRaises(ValueError):
                quake3_joins.local_fixtures(bad)

    def test_local_map_changes(self):
        graphics = ("GL_RENDERER: RADEON 7000 DDR x86\nMODE: 10, 2048 x 1536 fullscreen\n"
                    "PIXELFORMAT: color(32-bits)\n")
        meshes = [f"models/players/{model}/{part}.md3" for model in ("sarge", "grunt", "major", "visor")
                  for part in ("head", "upper", "lower")]
        body = "\n".join([graphics, "UnnamedPlayer^7 entered the game", "execing rb3load.cfg",
                          "Writing rb3prefs.cfg.", "execing rb3prefs.cfg", "execing rbtest.cfg",
                          "RB_END", '"model" is:"sarge/krusade^7"', *meshes,
                          '"cg_forceModel" is:"0^7"', '"cg_deferPlayers" is:"0^7"',
                          "RB_BOTS", "(12 20 4) : -180", "RB_TURN ", "(12 20 4) : 120",
                          "UnnamedPlayer^7 was in the wrong place.", "RB_ARRIVE1",
                          "Stripe^7 entered the game", "RB_ARRIVE2", "Visor^7 entered the game",
                          "RB_ARRIVE3", "Daemia^7 entered the game", ""])
        log = (graphics + "execing rb3local.cfg\nServer: q3dm7\n" + body
               + "ERROR: Disconnected from server\nServer: q3dm1\n" + body)
        player = "sarge/krusade"
        changes = "".join(f"ClientUserinfoChanged: 0 n\\p\\model\\{m}\\c1\\4\n"
                          for m in [player, *quake3_joins.APPEARANCES, player])
        events = "".join(f"InitGame: \\mapname\\{m}\\protocol\\43\nClientBegin: 0\n" + changes
                         + "ClientBegin: 1\nClientBegin: 2\nClientBegin: 3\nShutdownGame:\n"
                         for m in ("q3dm7", "q3dm1"))
        verify = quake3_joins.verify_local
        self.assertEqual(verify(log, events, 10), ["q3dm7", "q3dm1"])
        wide = log.replace("10, 2048 x 1536", "-1, 1920 x 1080")
        self.assertEqual(verify(wide, events, "1920x1080"), ["q3dm7", "q3dm1"])
        init = "----- R_Init -----\n"
        warm = ("execing rb3wide.cfg\nexecing rb3local.cfg\n" + init +
                graphics.replace("10, 2048 x 1536", "6, 1024 x 768") + init +
                log.replace("execing rb3local.cfg\n", "").replace("10, 2048 x 1536", "-1, 2560 x 1600"))
        self.assertEqual(verify(warm, events, "2560x1600"), ["q3dm7", "q3dm1"])
        direct = init + log.replace("10, 2048 x 1536", "-1, 2560 x 1600")
        self.assertEqual(verify(direct, events, "2560x1600", require_direct=True), ["q3dm7", "q3dm1"])
        driver = ("...assuming 'rbq3gl' is a standalone driver\n"
                  "...calling LoadLibrary( 'C:\\WINDOWS\\SYSTEM\\RBQ3GL.DLL' ): succeeded\n")
        fitted = direct.replace(init, init + driver)
        self.assertEqual(verify(fitted, events, "2560x1600", require_menu_driver=True),
                         ["q3dm7", "q3dm1"])
        for bad in (direct, fitted.replace("succeeded", "failed"), fitted.replace("RBQ3GL", "opengl32"),
                    fitted + driver.replace("RBQ3GL", "opengl32"), direct + driver):
            with self.assertRaisesRegex(ValueError, "rbq3gl"):
                verify(bad, events, "2560x1600", require_menu_driver=True)
        for bad in (warm, init + direct, direct.replace(init, ""), direct.replace("2560", "2048", 1),
                    "execing rb3wide.cfg\n" + direct):
            with self.assertRaisesRegex(ValueError, "direct renderer|Expected MODE"):
                verify(bad, events, "2560x1600", require_direct=True)
        first = warm.partition("ERROR: Disconnected")[0]
        first_events = events.rpartition("InitGame: ")[0]
        self.assertEqual(verify(first, first_events, "2560x1600", single_map="q3dm7"), ["q3dm7"])
        with self.assertRaises(ValueError):
            verify(first, first_events, "2560x1600")
        for console, server, name in [(first, first_events, "q3dm1"), (warm, events, "q3dm7"),
                                      (first.replace("RB_TURN", ""), first_events, "q3dm7"),
                                      (first, first_events.replace("q3dm7", "q3dm1"), "q3dm7")]:
            with self.assertRaises(ValueError):
                verify(console, server, "2560x1600", single_map=name)
        for wrong in [warm.replace("1024", "640"), warm.replace("2560", "2048", 1),
                      warm.replace("execing rb3wide.cfg", ""), warm.replace(init, init * 2, 1)]:
            with self.assertRaises(ValueError):
                verify(wrong, events, "2560x1600")
        for wrong in [wide.replace("1920", "1024", 1), wide.replace("fullscreen", "windowed", 1),
                      wide.replace("MODE: -1", "MODE: 6", 1)]:
            with self.assertRaises(ValueError):
                verify(wrong, events, "1920x1080")
        cold_log = log.replace("\n".join(meshes), "\n".join(meshes[:3]))
        cold_events = events.replace(changes, changes.splitlines(keepends=True)[0] * 2)
        self.assertEqual(verify(cold_log, cold_events, 10, on_demand=True), ["q3dm7", "q3dm1"])
        with self.assertRaises(ValueError):
            verify(cold_log, events, 10, on_demand=True)
        with self.assertRaises(ValueError):
            verify(log, cold_events, 10, on_demand=True)
        for bad in [log.replace("execing rb3load.cfg", "", 1), log.replace("q3dm1", "q3dm7"),
                    log.replace("2048", "640", 1), log.replace("Daemia", "Stripe", 1),
                    log.replace(" : 120", " : 180", 1), log.replace("RB_TURN", "", 1),
                    log.replace("RB_TURN", "execing rbdelay.cfg\nRB_TURN", 1),
                    log + "ERROR: Disconnected from server\n", log + "ERROR: failed\n"]:
            with self.assertRaises(ValueError):
                verify(bad, events, 10)
        for bad in [events.replace("ClientBegin: 1", "ClientBegin: 2", 1),
                    events.replace("grunt/stripe", "visor"), events.replace("ShutdownGame:", "", 1)]:
            with self.assertRaises(ValueError):
                verify(log, bad, 10)

    def test_roster_and_appearance(self):
        log = """Server: q3dm7
GL_RENDERER: RADEON 7000 DDR x86
MODE: 6, 1024 x 768 fullscreen
PIXELFORMAT: color(32-bits)
UnnamedPlayer^7 entered the game
execing rbwarm6b.cfg
RB_START
"model" is:"sarge/krusade^7"
Writing rb3prefs.cfg.
execing rb3prefs.cfg
RB_END
"model" is:"sarge/krusade^7"
{meshes}
"cg_forceModel" is:"0^7"
"cg_deferPlayers" is:"0^7"
RB_BOTS
execing rbdelay.cfg
RB_ARRIVE1
Stripe^7 entered the game
RB_ARRIVE2
Visor^7 entered the game
RB_ARRIVE3
Daemia^7 entered the game
"""
        meshes = ["\n".join(f"models/players/{model}/{part}.md3"
                            for part in ("head", "upper", "lower"))
                  for model in ("sarge", "grunt", "major", "visor")]
        good = log.format(meshes="\n".join(meshes))
        control = log.replace("6b", "6a").format(meshes=meshes[0])
        quake3_joins.verify(good, "6b")
        quake3_joins.verify(control, "6a")
        high = good.replace("6, 1024 x 768", "10, 2048 x 1536")
        quake3_joins.verify(high, "6b", 10)
        with self.assertRaises(ValueError):
            quake3_joins.verify(high, "6b")
        with self.assertRaises(ValueError):
            quake3_joins.verify(good, "6b", 10)
        with self.assertRaises(ValueError):
            quake3_joins.verify(good, "6b", -1)
        for bad in (good + "Cbuf_InsertText overflowed", good.replace("Visor", "Sarge"),
                    good.replace("krusade", "default"), good.replace("0^7", "1^7"),
                    good.replace("visor/head", "grunt/head"), good.replace("1024", "640"),
                    good + "MODE: 3, 640 x 480 fullscreen", good + "GL_RENDERER: Other",
                    good.replace("RB_ARRIVE3", ""), control.replace("6a", "6b")):
            with self.assertRaises(ValueError):
                quake3_joins.verify(bad, "6b")


class RadeonModesTests(unittest.TestCase):
    def test_fullscreen_gl(self):
        size = "2560x1440"
        self.assertEqual(capture_gl.ini([size]), b"[1]\r\nw=2560\r\nh=1440\r\n")
        self.assertIn(b"h=3840", capture_gl.ini(["3840x2160", "2160x3840"]))
        self.assertIn(b"w=1537", capture_gl.ini(["1366x768", "2731x1537", "1537x2731"]))
        for invalid in [[], [size, size], ["639x480"], ["641x479"],
                        ["319x200"], ["320x200\n"], ["2168x2168"], ["3848x2160"]]:
            with self.assertRaises(ValueError):
                capture_gl.ini(invalid)
        log = ("begin glmodes\nrequest 2560x1440\nrenderer 2560x1440 RADEON 7000 DDR x86\n"
               "shown 2560x1440\nend glmodes\n")
        capture_gl.verify(log, [size], {size: True})
        fresh = log.replace("request", "fresh 1 1024x768\nrequest")
        capture_gl.verify(fresh, [size], {size: True}, fresh=True)
        capture_gl.verify(fresh.replace("1024", "1360"), [size], {size: True},
                          fresh=True, desktop="1360x768")
        sdr = fresh.replace("RADEON 7000 DDR", "Radeon 7000 SDR")
        capture_gl.verify(sdr, [size], {size: True}, fresh=True, windows="95")
        for wrong, win in ((sdr, "98"), (fresh, "95")):
            with self.assertRaisesRegex(ValueError, "unexpected OpenGL renderer"):
                capture_gl.verify(wrong, [size], {size: True}, fresh=True, windows=win)
        with self.assertRaises(ValueError):
            capture_gl.verify(fresh, [size], {size: True})
        for bad in (log, fresh.replace("fresh 1", "fresh 2"), fresh.replace("1024", "1280")):
            with self.assertRaises(ValueError):
                capture_gl.verify(bad, [size], {size: True}, fresh=True)
        for bad, checks in [(log, {}), (log, {size: False}), (log.replace("RADEON", "GDI"), {size: True}),
                            (log.replace("shown", "reject"), {size: True}), ("", {size: True})]:
            with self.assertRaises(ValueError):
                capture_gl.verify(bad, [size], checks)

    def test_gl_checks_the_entire_width(self):
        for h in (720, 721):
            image = Image.new("RGB", (2560, h))
            for i, c in enumerate(capture_gl.COLORS):
                x = 1280 * (i % 2)
                y = h // 2 if i >= 2 else 0
                image.paste(c, (x, y, x + 1280, h if i >= 2 else h // 2))
            self.assertTrue(capture_gl.complete_frame(image, f"2560x{h}"))
            image.putpixel((2559, h - 1), (0, 0, 0))
            self.assertFalse(capture_gl.complete_frame(image, f"2560x{h}"))
            image.paste(image.crop((0, 0, 512, h)), (2048, 0))
            self.assertTrue(capture_low.quadrants(image, f"2560x{h}x32"))
            self.assertFalse(capture_gl.complete_frame(image, f"2560x{h}"))

    def test_gl_checks_partial_columns_and_odd_height(self):
        for x in (320, 321):
            for y in (240, 241):
                image = Image.new("RGB", (641, 481))
                boxes = [(0, 0, x, y), (x, 0, 641, y), (0, y, x, 481), (x, y, 641, 481)]
                for color, box in zip(capture_gl.COLORS, boxes):
                    image.paste(color, box)
                self.assertTrue(capture_gl.complete_frame(image, "641x481"))
                image.putpixel((640, 480), (0, 0, 0))
                self.assertFalse(capture_gl.complete_frame(image, "641x481"))

    def test_live_gdi_pixels(self):
        self.assertEqual(len(set(capture_low.EXPECTED)), 18)
        self.assertIn("640x400x32", capture_low.EXPECTED)
        frame = Image.new("RGB", (320, 200))
        frame.paste("red", (0, 0, 160, 100))
        frame.paste("lime", (160, 0, 320, 100))
        frame.paste("blue", (0, 100, 160, 200))
        frame.paste("white", (160, 100, 320, 200))
        self.assertTrue(capture_low.quadrants(frame, "320x200x32"))
        self.assertFalse(capture_low.quadrants(frame, "320x240x32"))
        self.assertFalse(capture_low.quadrants(frame.resize((640, 400)), "320x200x32"))
        frame.paste("red", (0, 100, 160, 200))
        self.assertFalse(capture_low.quadrants(frame, "320x200x32"))

    def test_matrix(self):
        modes = capture_modes.radeon_modes("98")
        self.assertEqual(len(set(capture_modes.radeon_modes("95"))), 51)
        low = capture_modes.radeon_modes("98", display_9138=True)
        self.assertEqual(low, capture_modes.radeon_modes("95"))
        self.assertIn("2048x1152", low)
        self.assertNotIn("1280x854", low)
        self.assertEqual(modes, capture_modes.radeon_modes(
            "98", display_9138=True, expand_modes=True))
        self.assertEqual(modes, capture_modes.radeon_modes("95", expand_modes=True))
        with self.assertRaises(ValueError):
            capture_modes.radeon_modes("98", expand_modes=True)
        with self.assertRaises(ValueError):
            capture_modes.radeon_modes("95", display_9138=True)
        self.assertEqual(len(set(modes)), 57)
        self.assertEqual(modes[-1], "1024x768")
        self.assertTrue({"960x540", "1080x1920", "2048x1536", "2560x1600"} <= set(modes))

    def test_scaled_matrix(self):
        modes = capture_modes.radeon_modes("95", scaled_modes=True)
        self.assertEqual(modes, capture_modes.radeon_modes(
            "98", display_9138=True, scaled_modes=True))
        self.assertEqual(len(set(modes)), 83)
        self.assertEqual(len(modes), 84)
        self.assertEqual(modes[-1], "1024x768")
        self.assertTrue(set(capture_modes.radeon_modes("98")) <= set(modes))
        for panel, scale in [((1280, 1024), 2), ((1680, 1050), 2), ((2560, 1600), 3),
                             ((3200, 1800), 3), ((3440, 1440), 2), ((3440, 1440), 3),
                             ((3000, 2000), 2), ((3000, 2000), 4), ((5120, 1440), 3)]:
            self.assertIn(f"{panel[0] // scale // 8 * 8}x{panel[1] // scale}", modes)
        with self.assertRaises(ValueError):
            capture_modes.radeon_modes("98", scaled_modes=True)

    def test_combined_matrix(self):
        modes = capture_modes.radeon_modes("95", combined_modes=True)
        self.assertEqual(modes, capture_modes.radeon_modes(
            "98", display_9138=True, combined_modes=True))
        self.assertEqual((len(set(modes)), len(modes), modes[-1]), (104, 105, "1024x768"))
        self.assertTrue(set(capture_modes.radeon_modes("95", scaled_modes=True)) < set(modes))
        self.assertTrue({"1064x666", "720x720", "2160x1350", "1440x810"} <= set(modes))
        with self.assertRaises(ValueError):
            capture_modes.radeon_modes("98", combined_modes=True)

    def test_targeted_mode_switches(self):
        sizes = ["1440x2560", "1600x2560", "1536x2048", "1440x2160", "1152x2048"]
        self.assertIn(b"h=2560", capture_gl.ini(sizes))
        for win in ("95", "98"):
            flags = dict(combined_modes=True, display_9138=win == "98")
            self.assertEqual(capture_modes.radeon_modes(win, only=sizes, **flags),
                             sizes + ["1024x768"])
            self.assertEqual(capture_modes.radeon_modes(win, only=["1024x768", *sizes], **flags),
                             sizes + ["1024x768"])
        for wrong in (["1024x768"], ["1440x2560"] * 2, ["1600x2561"]):
            with self.assertRaises(ValueError):
                capture_modes.radeon_modes("95", only=wrong, combined_modes=True)

    def test_custom_matrix(self):
        for windows in ("95", "98"):
            modes = capture_modes.radeon_modes(windows, ["1128x752=1720x720"])
            self.assertIn("1720x720", modes)
            self.assertNotIn("1128x752", modes)
            self.assertEqual(modes[-1], "1024x768")

    def test_taskbar_at_old_height(self):
        icon = Image.new("RGB", (50, 26), "silver")
        desktop = Image.new("RGB", (1280, 1024), "teal")
        desktop.paste(icon, (0, 768 - 26))
        self.assertFalse(capture_modes.taskbar_matches(icon, desktop))
        desktop.paste(icon, (0, 1024 - 26))
        self.assertTrue(capture_modes.taskbar_matches(icon, desktop))


class RateTests(unittest.TestCase):
    def rate(self, before, after, device="v2"):
        session = Mock()
        session.device_stats.side_effect = [before, after]
        with patch.object(capture_game, "time") as clock:
            clock.monotonic.side_effect = [10.0, 12.5]
            result = capture_game.sample_rate(session, device, 2, require_gl=True)
            clock.sleep.assert_called_once_with(2)
        return result

    def test_measure_elapsed_not_requested_time(self):
        before = {"v2": "gl=on swaps=7 tris=20 drawn=20 fallback=0"}
        after = {"v2": "gl=on swaps=157 tris=999 drawn=999 fallback=0"}
        self.assertEqual(self.rate(before, after)["per_second"], 60)
        rv = {"rv": "gl=on rb_scanout=100 draws3d=10", **before}
        end = {"rv": "gl=on rb_scanout=150 draws3d=9000", **before}
        self.assertEqual(self.rate(rv, end, "rv")["per_second"], 20)
        with self.assertRaises(ValueError):
            self.rate(rv, {**end, **after}, "rv")

    def test_low_mode_presentations(self):
        v2 = {"v2": "gl=on swaps=0 tris=0 drawn=0 fallback=0"}
        start = {**v2, "rv": "gl=on rb_scanout=0 gl_presents=17 draws3d=100"}
        end = {**v2, "rv": "gl=on rb_scanout=0 gl_presents=257 draws3d=9000"}
        rate = self.rate(start, end, "rv")
        self.assertEqual((rate["counter"], rate["per_second"]), ("gl_presents", 96))
        for text in ("rb_scanout=1 gl_presents=257", "rb_scanout=20", "rb_scanout=0 gl_presents=3"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.rate(start, {**v2, "rv": "gl=on draws3d=9000 " + text}, "rv")

    def test_reject_stall_counter_reset_missing_field_and_fallback(self):
        before = {"v2": "gl=on swaps=7 tris=20 drawn=20 fallback=0"}
        for text in ("gl=on swaps=7 tris=25 drawn=25 fallback=0",
                     "gl=on swaps=9 tris=25 drawn=12 fallback=0",
                     "gl=on swaps=9 drawn=25 fallback=0",
                     "gl=off swaps=9 tris=25 drawn=25 fallback=0"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.rate(before, {"v2": text})

    def test_release_probe_flags_are_optional(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = argparse.Namespace(windows="98", disk=root / "disk.img", output=root,
                                      qemu=root / "qemu", support=root, rom=None)
            cmd = graphics_guest(args, trace=False).cmd
            self.assertIn("voodoo2,id=v2,gl=off,addr=3", cmd)
            self.assertIn("pentium2", cmd)
            args.voodoo_gl = args.irq_poll = True
            cmd = graphics_guest(args, trace=False).cmd
            self.assertIn("voodoo2,id=v2,gl=on,addr=3", cmd)
            self.assertIn("pentium2,x-rb-irq-poll=on", cmd)
            args.kvm = True
            cmd = graphics_guest(args, trace=False).cmd
            self.assertIn("voodoo2,id=v2,gl=on,addr=3,x-ordered-fifo=on", cmd)
            self.assertIn("pentium2,x-rb-irq-poll=on,vendor=GenuineIntel", cmd)
            self.assertEqual(cmd[1:3], ["-accel", "kvm"])
            deferred = "isa-i8259.x-rb-defer-ticks=on"
            self.assertNotIn(deferred, cmd)
            for timer in ("split", "deferred"):
                args.kvm_timer = timer
                cmd = graphics_guest(args, trace=False).cmd
                self.assertEqual(cmd[1:3], ["-accel", "kvm,kernel-irqchip=split"])
                self.assertEqual(deferred in cmd, timer == "deferred")
            args.kvm = False
            with self.assertRaises(ValueError):
                graphics_guest(args, trace=False)


class GraphicsAdapterTests(unittest.TestCase):
    def test_single_adapter_commands_and_counters(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for windows in ("95", "98"):
                for rom in (None, root / "pc.rom"):
                    with self.subTest(windows=windows, rom=rom):
                        args = argparse.Namespace(windows=windows, disk=root / "disk.img", output=root,
                                                  qemu=root / "qemu", support=root, rom=rom, voodoo=False)
                        cmd = graphics_guest(args, trace=False).cmd
                        self.assertFalse(any(a.startswith("voodoo2,") for a in cmd))
                        self.assertEqual(any(a.startswith("ati-vga,") for a in cmd), bool(rom))
                        self.assertEqual(cmd[cmd.index("-vga") + 1], "none,retrace=precise" if rom else "std")
                        self.assertEqual(display_counters(args), {"rv": "x-accel-stats"} if rom else {})

    @patch("check_graphics.frame")
    def test_single_adapter_readbacks(self, frame):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for radeon in (False, True):
                device = "pci=1002:5159" if radeon else "pci=1234:1111"
                provider = ("ATI Technologies Inc. renderer=RADEON 7000" if radeon else
                            "Microsoft Corporation renderer=GDI Generic")
                log = ("begin\ndesktop 1024x768x32\nadapter primary=1\n"
                       f"{device}\nhal_blt=1 hal_3d={int(radeon)}\nvideo_surface hr=00000000\n"
                       "gdi_inset ok=1 pixels=00db8535,00000000,00000000,00db8535\n"
                       "ddraw_inset pixels=0000ff00,000000ff,000000ff,0000ff00\n"
                       f"system_gl vendor={provider} rgb=0,255,0 error=0\n")
                log += "gdi ok=1 pixel=00db8535 ms=4\nddraw pixel=0000ff00 ms=8\n" * 3
                log += ("d3d_hal=1\nd3d_begin\nd3d_mode\nd3d_device\nframe 0\nframe 1\nd3d_end\n"
                        if radeon else "d3d_hal=0\n")
                end = "enumeration hr=00000000\nend\n"
                (path / "dbg").write_text(log + end)
                frame.reset_mock()
                self.assertEqual(check_graphics.check(path, radeon, voodoo=False),
                                 {"GDI": 4, "DirectDraw": 8})
                self.assertEqual(frame.call_count, 2 if radeon else 0)
                with self.assertRaisesRegex(ValueError, "missing Voodoo2"):
                    check_graphics.check(path, radeon)
                (path / "dbg").write_text(log + "adapter primary=0\npci=121a:0002 hal_3d=1\n" + end)
                with self.assertRaisesRegex(ValueError, "unexpected secondary"):
                    check_graphics.check(path, radeon, voodoo=False)


class LibraryTests(unittest.TestCase):
    def test_inventory_keeps_duplicate_titles_and_subfolders(self):
        names = ["Games/Main.lnk", "Accessories/Games/Main.lnk", "Games/DOS/Test.PIF",
                 "Games/README.txt", "Programs/Game/Setup.lnk", "Games/Uninstall.exe"]
        paths = [library.PROGRAMS + name for name in names]
        self.assertEqual(library.shortcuts(paths + ["::/other/games/hidden.lnk"]),
                         sorted(paths[:3]))
        self.assertEqual(library.alias(1, paths[2]), "rbg00001.pif")

    def test_iso_is_read_only_and_both_cards_stay_installed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = argparse.Namespace(windows="95", disk=root / "disk.img", output=root,
                                      qemu=root / "qemu", support=root, rom=root / "pc.rom",
                                      cd=root / "disc,one.iso")
            cmd = graphics_guest(args, trace=False).cmd
            self.assertIn("if=ide,index=2,media=cdrom,id=cd0,readonly=on,"
                          f"format=raw,file={root}/disc,,one.iso", cmd)
            self.assertTrue(any("snapshot=on" in arg for arg in cmd))
            for card in ("ati-vga,", "voodoo2,"):
                self.assertTrue(any(arg.startswith(card) for arg in cmd))

    def test_key_and_delay_are_distinct(self):
        self.assertEqual(library.step("1"), "1")
        self.assertEqual(library.step("ctrl-esc"), "ctrl-esc")
        self.assertEqual(library.step("wait=0.25"), 0.25)
        for value in ("", "wait=-1", "wait=301", "wait=nan", "ctrl--x",
                      "click=-1,0", "move=1", "click=0,1,2", "click=3.1,2"):
            with self.assertRaises(argparse.ArgumentTypeError):
                library.step(value)

    @patch("capture_library.time.sleep")
    def test_pointer_tracks_mode_and_rejects_out_of_bounds(self, sleep):
        session = Mock()
        desktop = Image.new("RGB", (1024, 768))
        game = Image.new("RGB", (640, 480))
        session.shot.side_effect = [desktop, game, game, game, game, game]
        library.action(session, 0, library.step("click=512,384"))
        library.action(session, 1, library.step("move=160,120"))
        session.q.mouse_click.assert_called_once_with(16384, 16384)
        session.q.mouse_move_abs.assert_called_once_with(8192, 8192)
        session.shot.assert_called_with("key01")
        for coords in ("640,0", "0,480"):
            with self.assertRaisesRegex(ValueError, "outside 640x480"):
                library.action(session, 2, library.step("click=" + coords))
        self.assertEqual(session.q.mouse_click.call_count, 1)

    @patch("sys.argv", ["capture_library.py", "--windows", "95", "--disk", "test",
                        "--support", ".", "--output", "out", "--qemu", "test",
                        "--keys", "click=100,200"])
    @patch("sys.stderr")
    def test_relative_mouse_guest_rejected_before_disk_access(self, stderr):
        with self.assertRaises(SystemExit):
            library.main()
        self.assertIn("Windows 98 USB tablet", str(stderr.write.call_args))

    @patch("capture_library.subprocess")
    def test_shortcut_bytes_reach_only_the_private_folder(self, sp):
        path = library.PROGRAMS + "Games/Test Game.lnk"
        sp.check_output.return_value = b"sample\x00\x1a\r\n"
        library.prepare(Path("temporary.img"), [(2, path)])
        drive = "temporary.img@@1048576"
        sp.run.assert_any_call(["mmd", "-i", drive, "::/rbgames"], check=True)
        sp.check_output.assert_called_once_with(["mtype", "-i", drive, path])
        sp.run.assert_called_with(["mcopy", "-i", drive, "-", "::/rbgames/rbg00002.lnk"],
                                  input=sp.check_output.return_value, check=True)

    @patch("capture_library.time.sleep")
    @patch("game_session.guest")
    def test_a_static_dialog_is_recorded_without_claiming_gameplay(self, guest, sleep):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "001"
            q = guest.return_value
            q.qmp.side_effect = ['swaps=0', 'swaps=1']

            def ready(args, trace):
                (args.output / "dbg").write_text("begin ready\nend\n")
                return q

            guest.side_effect = ready
            options = argparse.Namespace(output=Path(tmp), keys=["ret", 0.1], delay=0, cd=None, rom=None)
            image = Image.new("RGB", (1024, 768), "gray")
            with patch.object(GameSession, "shot", return_value=image):
                count = library.capture(options, 1, "Test.lnk")
            self.assertEqual(count, 1)
            q.send_text.assert_called_once_with("c:\\rbgames\\rbg00001.lnk\n", 0.075)
            self.assertEqual(len(json.loads((out / "frames.json").read_text())), 8)
            self.assertEqual((out / "before-v2").read_text().strip(), "swaps=0")
            self.assertEqual((out / "after-v2").read_text().strip(), "swaps=1")
            self.assertFalse((out / "after-rv").exists())
            q.__exit__.assert_called_once()
            q.wait_exit.assert_not_called()


class ModeTests(unittest.TestCase):
    def test_ack_requires_the_requested_serial_after_the_request(self):
        request = "host-resize-request 1920x1080 -> serial=2\n"
        ack = "guest ack_serial=2 (serial=2)\n"
        for trace in (ack + request, request + "guest ack_serial=1 (serial=2)",
                      request + "guest ack_serial=2 (serial=3)", ack):
            self.assertFalse(capture_modes.acknowledged(trace, "1920x1080"))
        self.assertTrue(capture_modes.acknowledged(request + ack, "1920x1080"))
        self.assertFalse(capture_modes.acknowledged(request + ack, "800x600"))

    def test_reissued_mode_uses_only_the_current_serial(self):
        first = "host-resize-request 960x540 -> serial=2\n"
        retry = "host-resize-request 960x540 -> serial=3\n"
        old = "guest ack_serial=2 (serial=2)\n"
        current = "guest ack_serial=3 (serial=3)\n"
        self.assertTrue(capture_modes.acknowledged(first + retry + current, "960x540"))
        for trace in (first + old + retry, first + retry + old, first + current + retry,
                      first + old + retry.replace("960x540", "1024x768")):
            self.assertFalse(capture_modes.acknowledged(trace, "960x540"))

    @patch("capture_modes.time.sleep")
    def test_acknowledged_fallback_black_and_reverted_modes_fail(self, sleep):
        with TemporaryDirectory() as tmp:
            session = Mock(out=Path(tmp))
            log = session.out / "qemu.log"
            log.touch()

            def request(*args):
                with log.open("a") as trace:
                    trace.write("host-resize-request 800x600 -> serial=2\n"
                                "guest ack_serial=2 (serial=2)\n")

            session.q.qmp.side_effect = request
            good = Image.new("RGB", (800, 600), "teal")
            good.putpixel((1, 1), (0, 0, 0))
            good.putpixel((2, 1), (255, 255, 255))
            fallback = good.crop((0, 0, 640, 480))
            for first, second, passed in (
                    (good, good, True), (good, fallback, False),
                    (fallback, fallback, False), (Image.new("RGB", good.size), good, False)):
                session.shot.side_effect = [first, second]
                result = capture_modes.measure(session, "800x600")
                self.assertTrue(result["acknowledged"])
                self.assertEqual(result["passed"], passed)
            session.q.qmp.side_effect = None
            session.shot.side_effect = [good, good]
            self.assertFalse(capture_modes.measure(session, "800x600")["passed"])


class BoardTests(unittest.TestCase):
    @patch("check_boards.board")
    def test_counts_pixels_once_across_channels_and_rejects_stale_control(self, board):
        first = Image.new("RGB", (10, 10), "white")
        second = first.copy()
        second.putpixel((3, 5), (0, 0, 0))
        board.side_effect = [first, second]
        with self.assertRaisesRegex(ValueError, r"mismatch count 1 in \(3, 5, 4, 6\)"):
            check_boards.compare(Path("std"), Path("rv"), ["deal.png"])
        board.side_effect = [first, first, first, first]
        with patch("builtins.print"), self.assertRaisesRegex(ValueError, "no change"):
            check_boards.compare(Path("std"), Path("rv"), ["deal.png", "move.png"])

    def test_rejects_blank_or_fallback_and_excludes_taskbar(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "board.png"
            for size in [(800, 600), (1024, 768)]:
                Image.new("RGB", size).save(file)
                with self.assertRaises(ValueError):
                    check_boards.board(file)
            frame = Image.new("RGB", (1024, 768))
            frame.putpixel((0, 0), (0, 255, 0))
            frame.putpixel((991, 724), (255, 0, 0))
            frame.paste("white", (0, 725, 1024, 768))
            frame.save(file)
            result = check_boards.board(file)
            self.assertEqual(result.size, (992, 725))
            self.assertEqual(result.getpixel((991, 724)), (255, 0, 0))


class VGATests(unittest.TestCase):
    def test_scanout_doubles_the_half_line_palette_boundaries(self):
        frame = capture_vga.bars()
        self.assertEqual(frame.size, (640, 400))
        self.assertEqual([n for n, _ in frame.getcolors()], [16000] * 16)
        self.assertEqual(frame.getpixel((319, 25)), (0, 0, 168))
        self.assertEqual(frame.getpixel((320, 24)), (0, 168, 0))
        self.assertEqual(frame.getpixel((639, 49)), (0, 168, 0))
        self.assertEqual(frame.getpixel((0, 50)), (0, 168, 168))

    @patch("capture_vga.time.sleep")
    def test_text_requires_ordered_dos_markers_after_ready(self, sleep):
        with TemporaryDirectory() as tmp:
            session = Mock(out=Path(tmp))
            log = session.out / "dbg"
            for data in (b"GT", b"begin ready\nend\nG", b"begin ready\nend\nT"):
                log.write_bytes(data)
                with self.assertRaises(TimeoutError):
                    capture_vga.marker(session, b"GT")
                session.shot.assert_called_with("timeout-GT")
            session.shot.reset_mock()
            log.write_bytes(b"begin ready\nend\nGT")
            capture_vga.marker(session, b"GT")
            session.shot.assert_not_called()


class DesktopTests(unittest.TestCase):
    @patch("game_session.time.sleep")
    def test_optional_vga_trace_still_requires_ready(self, sleep):
        with TemporaryDirectory() as tmp:
            session = GameSession.__new__(GameSession)
            session.out = Path(tmp)
            session.q = nullcontext()
            session.wait_mode = Mock()
            ready = ["begin ready\n", "end\n"]
            for index in range(3):
                lines = ready.copy()
                lines.insert(index, "VGA ready\n")
                (session.out / "dbg").write_text("".join(lines))
                with session.desktop():
                    session.wait_mode.assert_called_with("desktop", (1024, 768))
            for bad in ("VGA ready\nend\n", "VGA ready\nVGA ready\nbegin ready\nend\n",
                        "unrelated\nbegin ready\nend\n", "failed test\nend\n"):
                (session.out / "dbg").write_text(bad)
                with self.assertRaises(ValueError), session.desktop():
                    self.fail("Expected a failed startup")

    @patch("game_session.time.sleep")
    def test_dos_frame_without_start_is_not_the_restored_desktop(self, sleep):
        with TemporaryDirectory() as tmp:
            session = GameSession.__new__(GameSession)
            session.out = Path(tmp)
            blank = Image.new("RGB", (1024, 768))
            blank.paste("gray", (160, 160, 800, 520))
            blank.paste("blue", (162, 162, 798, 180))
            desktop = blank.copy()
            desktop.paste("gray", (0, 740, 1024, 768))
            desktop.paste("white", (6, 746, 12, 762))
            desktop.paste("black", (14, 746, 30, 762))
            session.shot = Mock(side_effect=[blank, blank, desktop, blank, desktop, desktop])
            self.assertIs(session.wait_desktop("restored", blank.size, require_start=True), desktop)
            self.assertEqual(session.shot.call_count, 6)

    @patch("game_session.time.sleep")
    def test_resize_waits_past_black_and_reverted_frames(self, sleep):
        with TemporaryDirectory() as tmp:
            session = GameSession.__new__(GameSession)
            session.q = Mock()
            session.out = Path(tmp)
            size = (800, 600)
            black = Image.new("RGB", size)
            desktop = Image.new("RGB", size, "teal")
            desktop.paste("gray", (0, 570, 800, 600))
            desktop.paste("white", (0, 570, 60, 595))
            other = desktop.resize((1024, 768))
            session.shot = Mock(side_effect=[black, desktop, other, desktop, black,
                                             desktop, desktop])
            capture_dos.resize(session, size)
            self.assertEqual(session.shot.call_count, 7)
            with Image.open(session.out / "800x600-first.png") as image:
                self.assertIsNone(image.getbbox())

    @patch("game_session.time.sleep")
    def test_permanent_black_desktop_times_out(self, sleep):
        with TemporaryDirectory() as tmp:
            session = GameSession.__new__(GameSession)
            session.out = Path(tmp)
            session.shot = Mock(return_value=Image.new("RGB", (32, 24)))
            with self.assertRaises(TimeoutError):
                session.wait_desktop("back", (32, 24))


if __name__ == "__main__":
    unittest.main()
