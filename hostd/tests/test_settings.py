"""Schema validation, atomic store, revisions, corruption recovery, timed confirmation."""
import asyncio
import json
import os
import unittest
from dataclasses import replace
from pathlib import Path

import helpers  # noqa: F401  (sys.path)
from retroboot import schema
from retroboot.settings import NothingToConfirm, SettingsService, SettingsStore, StaleRevision


class SchemaTests(unittest.TestCase):
    def test_share_controls_follow_the_selected_startup_machine(self):
        families = {"ppc8": "oldworld-ppc", "quadra": "quadra800", "mac99": "powermac"}
        values = {"share.enabled": True, "share.volume_name": "Exchange"}
        for selected in families:
            ctx = schema.ValidationContext(machine_families=families,
                                           display_family="quadra800" if selected == "ppc8" else "oldworld-ppc",
                                           values={**values, "machine.active": selected})
            for key in values:
                with self.subTest(machine=selected, key=key):
                    field = schema.BY_KEY[key].describe(ctx)
                    self.assertEqual(field["available"], selected != "ppc8")
                    if selected == "ppc8":
                        self.assertIn("Power Mac 7500", field["unavailable_reason"])
                        self.assertIn("Mount as CD", field["help"])
            self.assertEqual(ctx.values, {**values, "machine.active": selected})


    def test_osx_memory_is_separate_from_classic_and_round_trips(self):
        ctx = schema.ValidationContext(machines={"classic", "tiger"},
                                       machine_guest_os={"classic": "classic", "tiger": "macosx-10.4"},
                                       machine_families={"classic": "powermac", "tiger": "powermac"},
                                       values={"machine.active": "classic"})
        choices = schema.BY_KEY["machine.active"].describe(ctx)["choices"]
        self.assertEqual({c["value"]: c["guest_os"] for c in choices}, ctx.machine_guest_os)
        cur = schema.defaults({"machine.cpu": "g3", "machine.ram_mb": 768})
        # Deliberately put memory first: selection must use the complete candidate.
        changed = schema.validate_changes(cur, {"machine.osx_ram_mb": 2048, "machine.active": "tiger"}, ctx)
        self.assertEqual(changed["machine.ram_mb"], 768)
        self.assertEqual(changed["machine.cpu"], "g3")
        self.assertEqual(ctx.values, {"machine.active": "classic"})
        classic = schema.validate_changes(changed, {"machine.active": "classic"}, ctx)
        self.assertEqual(classic["machine.ram_mb"], 768)
        self.assertEqual(classic["machine.osx_ram_mb"], 2048)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp)/"settings.json", Path(tmp)/"good.json")
            store.load()
            SettingsService(store).set_desired_and_applied({"machine.active": "tiger", "machine.osx_ram_mb": 2048,
                                                          "machine.ram_mb": 768, "machine.cpu": "g3"}, ctx)
            loaded = SettingsStore(store.path, store.known_good_path)
            loaded.load()
            self.assertIsNone(loaded.notice)
            self.assertEqual(loaded.state["applied"]["machine.osx_ram_mb"], 2048)
            self.assertEqual(loaded.state["applied"]["machine.ram_mb"], 768)

    def test_only_one_memory_control_is_described_for_each_system(self):
        for profile, key, hidden in (("classic", "machine.ram_mb", "machine.osx_ram_mb"),
                                     ("macosx-10.4", "machine.osx_ram_mb", "machine.ram_mb")):
            ctx = schema.ValidationContext(values={"machine.active": "mac"}, machine_guest_os={"mac": profile})
            fields = {v["key"]: v for v in schema.describe(ctx)}
            self.assertIn(key, fields)
            self.assertNotIn(hidden, fields)
            if profile == "classic":
                self.assertNotIn(2048, [v["value"] for v in fields[key]["choices"]])
            else:
                self.assertIn({"value": 2048, "label": "2048 MB"}, fields[key]["choices"])
                self.assertNotIn(128, [v["value"] for v in fields[key]["choices"]])
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(schema.defaults(), {"machine.active": "mac", "machine.osx_ram_mb": 128},
                                    schema.ValidationContext(machine_guest_os={"mac": "macosx-10.4"}))

    def test_osx_memory_type_and_system_switch_floor(self):
        ctx = schema.ValidationContext(machines={"jaguar", "tiger"},
                                       machine_guest_os={"jaguar": "macosx-10.2", "tiger": "macosx-10.4"})
        old = schema.defaults({"machine.active": "jaguar", "machine.osx_ram_mb": 128})
        with self.assertRaises(schema.ValidationError) as error:
            schema.validate_changes(old, {"machine.active": "tiger"}, ctx)
        self.assertIn("machine.osx_ram_mb", error.exception.fields)
        good = schema.validate_changes(old, {"machine.active": "tiger", "machine.osx_ram_mb": 256}, ctx)
        self.assertEqual(good["machine.osx_ram_mb"], 256)
        for invalid in (2048.0, "2048", True, None):
            with self.subTest(invalid=invalid), self.assertRaises(schema.ValidationError):
                schema.validate_changes(good, {"machine.osx_ram_mb": invalid}, ctx)

    def test_every_setting_declares_contract(self):
        for s in schema.SETTINGS:
            with self.subTest(key=s.key):
                self.assertIn(s.apply, schema.APPLY_POLICIES)
                self.assertTrue(s.label and s.help and s.group)
                self.assertEqual(s.validate(s.default) if s.default is not None else None, s.default)
        keys = {s.key for s in schema.SETTINGS}
        for k in ("machine.active", "machine.ram_mb", "machine.cpu", "machine.boot_speed", "startup.autostart",
                  "display.pixel_scale", "display.guest_size", "display.scaling", "display.host_mode", "input.swap_command_option",
                  "input.recovery_chord", "input.pointer_speed", "audio.enabled", "audio.volume", "network.guest",
                  "share.enabled", "share.volume_name", "management.web", "management.hostname", "system.timezone"):
            self.assertIn(k, keys)
        self.assertEqual(schema.BY_KEY["display.host_mode"].confirm, 15)
        self.assertEqual(schema.BY_KEY["system.timezone"].apply, schema.GUEST_RESTART)

    def test_rejections(self):
        cur = schema.defaults()
        bad = {"machine.ram_mb": 300, "machine.cpu": "g5", "audio.volume": 101, "input.pointer_speed": 9,
               "share.volume_name": "x" * 28, "management.hostname": "Bad_Name", "display.host_mode": "huge",
               "startup.autostart": "yes", "system.timezone": "Mars/Olympus", "nonsense.key": 1}
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, bad, schema.ValidationContext())
        self.assertEqual(set(cm.exception.fields), set(bad))

    def test_dynamic_choices_and_capabilities(self):
        ctx = schema.ValidationContext(machines={"mac-1"}, host_modes=["1024x768@60"],
                                       capabilities={"display_modes": True, "audio": False})
        cur = schema.defaults()
        out = schema.validate_changes(cur, {"machine.active": "mac-1", "display.host_mode": "1024x768@60"}, ctx)
        self.assertEqual(out["machine.active"], "mac-1")
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"machine.active": "other", "display.host_mode": "800x600@60"}, ctx)
        self.assertIn("machine.active", cm.exception.fields)
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"audio.volume": 10}, ctx)
        self.assertIn("Not available", cm.exception.fields["audio.volume"])

    def test_recovery_keys_choices(self):
        # #12: Control-Alt-Delete stays the default; the new choices avoid Control-Alt.
        setting = schema.BY_KEY["input.recovery_chord"]
        self.assertEqual(setting.default, "ctrl+alt+delete")
        self.assertEqual(setting.apply, schema.LIVE)
        self.assertEqual(set(setting.choice_labels), set(schema.RECOVERY_CHORDS))
        for chord in ("ctrl+shift+delete", "f12", "f13", "pause"):
            out = schema.validate_changes(schema.defaults(), {"input.recovery_chord": chord}, None)
            self.assertEqual(out["input.recovery_chord"], chord)
        self.assertEqual(set(schema.RECOVERY_KEY_NOTES), {"f12", "f13", "pause"})
        for bad in ("F12", "ctrl+alt+f12", "", 12, None):
            with self.assertRaises(schema.ValidationError):
                schema.validate_changes(schema.defaults(), {"input.recovery_chord": bad}, None)

    def test_cross_validation(self):
        cur = schema.defaults()
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(cur, {"machine.cpu": "g3", "machine.ram_mb": 896}, None)

    def test_pixel_scale_choices(self):
        """display.pixel_scale: offered sizes with their Mac screens (ARCHITECTURE 4.5)."""
        def choices(w, h):
            d = schema.BY_KEY["display.pixel_scale"].describe(schema.ValidationContext(display_mode=(w, h)))
            self.assertEqual(d["type"], "enum")
            return {c["value"]: c for c in d["choices"]}
        examples = {(1920, 1080): {"1": "1920 × 1080", "2": "960 × 540"},
                    (2560, 1440): {"1": "2560 × 1440", "2": "1280 × 720", "3": "848 × 480"},
                    (3840, 2160): {"1": "3840 × 2160", "2": "1920 × 1080", "3": "1280 × 720", "4": "960 × 540"},
                    (1280, 800): {"1": "1280 × 800"}}
        for (w, h), offered in examples.items():
            with self.subTest(mode=(w, h)):
                c = choices(w, h)
                self.assertEqual(list(c), ["auto", "1", "2", "3", "4"])
                enabled = {v: x["label"] for v, x in c.items() if v != "auto" and not x.get("disabled")}
                self.assertEqual(set(enabled), set(offered))
                for v, size in offered.items():
                    self.assertEqual(enabled[v], f"{v}× — {size}")
                for v, x in c.items():
                    if x.get("disabled"):
                        need = f"{640 * int(v)} × {480 * int(v)}"
                        self.assertEqual(x["label"], f"{v}× — needs a larger display ({need})")
                        # #10: the reason names the display the size needs and this one
                        self.assertEqual(x["reason"], f"{v}× needs a display of at least {need}; "
                                                      f"this display is {w} × {h}.")
        self.assertEqual(choices(1920, 1080)["auto"]["label"], "Automatic (2× — 960 × 540)")
        self.assertEqual(choices(3840, 2160)["auto"]["label"], "Automatic (4× — 960 × 540)")
        big = choices(5120, 2880)
        self.assertTrue(big["1"]["disabled"])
        self.assertIn("up to 3840 × 2160", big["1"]["reason"])
        self.assertFalse(big["2"].get("disabled"))
        # Without a display every value is offered with a plain label.
        d = schema.BY_KEY["display.pixel_scale"].describe(None)
        self.assertEqual([c["label"] for c in d["choices"]], ["Automatic", "1×", "2×", "3×", "4×"])

    def test_pixel_scale_reason_and_68k_sizes(self):
        """#10: why 2×, 3× and 4× are dimmed, and the 68k Macs' 512 × 384 (2× on 1024 × 768)."""
        ppc = schema.ValidationContext(display_mode=(1024, 768), values=schema.defaults())
        m68k = replace(ppc, display_family="quadra800")
        self.assertEqual(schema.pixel_scale_reason((1024, 768)),
                         "2× needs a display of at least 1280 × 960; this display is 1024 × 768.")
        self.assertEqual(schema.pixel_scale_reason((1024, 768), "quadra800"),
                         "3× needs a display of at least 1536 × 1152; this display is 1024 × 768.")
        self.assertIsNone(schema.pixel_scale_reason((3840, 2160)))
        self.assertIn("up to 3840 × 2160", schema.pixel_scale_reason((5120, 2880)))
        ps = schema.BY_KEY["display.pixel_scale"]
        self.assertIn("2× needs a display of at least 1280 × 960", ps.describe(ppc)["help"])
        got = {c["value"]: (c["label"], c.get("disabled", False)) for c in ps.describe(m68k)["choices"]}
        self.assertEqual(got["2"], ("2× — 512 × 384", False))
        self.assertEqual(got["3"], ("3× — needs a larger display (1536 × 1152)", True))
        cur = schema.defaults()
        self.assertEqual(schema.validate_changes(cur, {"display.pixel_scale": "2"}, m68k)["display.pixel_scale"], "2")
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"display.pixel_scale": "2"}, ppc)
        self.assertIn("needs a display of at least 1280 × 960", cm.exception.fields["display.pixel_scale"])
        # 512 × 384: offered and accepted for a 68k Mac only
        gs = schema.BY_KEY["display.guest_size"]
        self.assertNotIn("512x384", [c["value"] for c in gs.describe(ppc)["choices"]])
        self.assertEqual(next(c for c in gs.describe(m68k)["choices"] if c["value"] == "512x384")["label"],
                         "512 × 384 (68k Macs)")
        self.assertEqual(schema.validate_changes(cur, {"display.guest_size": "512x384"}, m68k)["display.guest_size"],
                         "512x384")
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"display.guest_size": "512x384"}, ppc)
        self.assertIn("68k Macs", cm.exception.fields["display.guest_size"])
        # judged for the Mac that will start when the same change picks it
        fams = replace(ppc, machine_families={"q": "quadra800", "p": "powermac"}, machines={"q", "p"})
        out = schema.validate_changes(cur, {"machine.active": "q", "display.guest_size": "512x384"}, fams)
        self.assertEqual(out["display.guest_size"], "512x384")
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(dict(cur, **{"machine.active": "q"}),
                                    {"machine.active": "p", "display.guest_size": "512x384"}, fams)
        # a stored 512 × 384 under a PowerPC Mac: kept (and shown dimmed), it gives 640 × 480
        stored = replace(ppc, values=dict(cur, **{"display.guest_size": "512x384"}))
        c512 = next(c for c in gs.describe(stored)["choices"] if c["value"] == "512x384")
        self.assertTrue(c512["disabled"])
        self.assertIn("this Mac uses 640 × 480", gs.describe(stored)["help"])
        schema.validate_complete(dict(cur, **{"display.guest_size": "512x384"}))

    def test_pixel_scale_validation(self):
        cur = schema.defaults()
        self.assertEqual(cur["display.pixel_scale"], "auto")
        ctx = schema.ValidationContext(display_mode=(1920, 1080))
        out = schema.validate_changes(cur, {"display.pixel_scale": "1"}, ctx)
        self.assertEqual(out["display.pixel_scale"], "1")
        self.assertEqual(schema.validate_changes(cur, {"display.pixel_scale": 2}, ctx)["display.pixel_scale"], "2")
        for bad in ("3", "4", "5", "0", "2x", None, True, 2.0):
            with self.subTest(value=bad), self.assertRaises(schema.ValidationError) as cm:
                schema.validate_changes(cur, {"display.pixel_scale": bad}, ctx)
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"display.pixel_scale": "3"}, ctx)
        self.assertIn("isn't available on this display", cm.exception.fields["display.pixel_scale"])
        # Without a known display (and in a stored configuration) any size is kept:
        # the presenter falls back to the nearest size the display offers.
        self.assertEqual(schema.validate_changes(cur, {"display.pixel_scale": "4"}, None)["display.pixel_scale"], "4")
        schema.validate_complete(dict(cur, **{"display.pixel_scale": "3"}))

    def test_pixel_scale_with_fixed_sizes(self):
        """A fixed Mac screen is drawn at the pixel size when it fits, else at the
        largest integer that fits, and the panel/web say so."""
        v = dict(schema.defaults(), **{"display.pixel_scale": "2", "display.guest_size": "1280x1024"})
        self.assertEqual(schema.fixed_size_note(v, (1920, 1080)),
                         "1280 × 1024 doesn't fit at 2× on this display, so it is shown at 1×.")
        self.assertIsNone(schema.fixed_size_note(dict(v, **{"display.guest_size": "640x480"}), (1920, 1080)))
        self.assertIsNone(schema.fixed_size_note(dict(v, **{"display.scaling": "fit"}), (1920, 1080)))
        self.assertIsNone(schema.fixed_size_note(dict(v, **{"display.pixel_scale": "auto"}), (1920, 1080)))
        self.assertIn("reduced smoothly", schema.fixed_size_note(v, (1280, 800)))
        v3 = dict(v, **{"display.pixel_scale": "3", "display.guest_size": "800x600"})
        self.assertEqual(schema.fixed_size_note(v3, (2560, 1440)),
                         "800 × 600 doesn't fit at 3× on this display, so it is shown at 2×.")
        ctx = schema.ValidationContext(display_mode=(1920, 1080), values=v)
        gs = schema.BY_KEY["display.guest_size"].describe(ctx)
        self.assertIn("shown at 1×", gs["help"])
        self.assertIn("1280x1024", gs["warning_values"])
        self.assertNotIn("640x480", gs["warning_values"])
        ps = schema.BY_KEY["display.pixel_scale"].describe(ctx)
        self.assertIn("shown at 1×", ps["help"])
        self.assertEqual(set(ps["warning_values"]), {"2"})
        # Nothing to say for the automatic size.
        ctx = schema.ValidationContext(display_mode=(1920, 1080), values=schema.defaults())
        self.assertNotIn("warning_values", schema.BY_KEY["display.guest_size"].describe(ctx))

    def test_timezone_regions(self):
        regions = schema.timezone_regions()
        self.assertIn("Europe", regions)
        self.assertIn("Europe/Berlin", regions["Europe"])
        self.assertIn("UTC", regions["Other"])
        desc = schema.BY_KEY["system.timezone"].describe(None)
        self.assertIn("America/New_York", [c["value"] for c in desc["choices"]])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.path = self.root / "config/settings.json"
        self.kg = self.root / "state/known-good.json"

    def svc(self) -> SettingsService:
        st = SettingsStore(self.path, self.kg)
        st.load()
        return SettingsService(st)

    def test_fresh_store_and_atomic_layout(self):
        s = self.svc()
        self.assertTrue(s.store.fresh)
        data = json.loads(self.path.read_text())
        self.assertEqual(data["schema"], 1)
        for k in ("revision", "desired", "applied", "applied_revision", "known_good", "pending_confirm"):
            self.assertIn(k, data)
        self.assertEqual([p.name for p in self.path.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_revisions_and_stale_conflict(self):
        s = self.svc()
        r1 = s.patch(0, {"audio.volume": 30}, None)
        self.assertEqual(r1, 1)
        self.assertEqual(s.pending_keys(), ["audio.volume"])
        with self.assertRaises(StaleRevision) as cm:
            s.patch(0, {"audio.volume": 40}, None)
        self.assertEqual(cm.exception.current, 1)
        self.assertTrue(self.path.with_name("settings.json.bak").exists())
        # Persistence across reloads
        s2 = self.svc()
        self.assertEqual(s2.revision, 1)
        self.assertEqual(s2.desired["audio.volume"], 30)
        self.assertEqual(s2.applied["audio.volume"], 70)

    def test_invalid_candidate_never_stored(self):
        s = self.svc()
        before = self.path.read_text()
        with self.assertRaises(schema.ValidationError):
            s.patch(0, {"audio.volume": 30, "machine.ram_mb": 3}, None)
        self.assertEqual(self.path.read_text(), before)

    def test_corruption_recovers_from_bak(self):
        s = self.svc()
        s.patch(0, {"audio.volume": 30}, None)
        s.patch(1, {"audio.volume": 35}, None)
        self.path.write_text("{ not json")
        s2 = self.svc()
        self.assertEqual(s2.store.notice["source"], "bak")
        self.assertEqual(s2.desired["audio.volume"], 30)
        self.assertGreater(s2.revision, 1)
        self.assertTrue(any(p.name.startswith("settings.json.corrupt-") for p in self.path.parent.iterdir()))

    def test_corruption_falls_back_to_known_good_then_defaults(self):
        s = self.svc()
        s.patch(0, {"audio.volume": 20}, None)
        s.mark_applied(["audio.volume"])
        self.assertTrue(s.mark_known_good())
        s.patch(s.revision, {"audio.volume": 90}, None)
        s.mark_applied(["audio.volume"])
        self.path.write_text("garbage")
        self.path.with_name("settings.json.bak").write_text("garbage")
        s2 = self.svc()
        self.assertEqual(s2.store.notice["source"], "known_good")
        self.assertEqual(s2.applied["audio.volume"], 20)
        self.path.write_text("garbage")
        self.path.with_name("settings.json.bak").write_text("garbage")
        self.kg.write_text("garbage")
        s3 = self.svc()
        self.assertEqual(s3.store.notice["source"], "defaults")
        self.assertEqual(s3.applied["audio.volume"], 70)

    def test_schema_migration_fills_new_keys(self):
        s = self.svc()
        data = json.loads(self.path.read_text())
        del data["desired"]["system.timezone"]
        del data["applied"]["system.timezone"]
        data["desired"]["removed.key"] = 1
        self.path.write_text(json.dumps(data))
        s2 = self.svc()
        self.assertIsNone(s2.store.notice)
        self.assertEqual(s2.desired["system.timezone"], "UTC")
        self.assertNotIn("removed.key", s2.desired)

    def test_unknown_choice_from_a_newer_build_reads_as_the_default(self):
        # Going back to an older RetroBoot after choosing a recovery key it lacks (#12): the
        # value falls back to that build's default, and the rest of the store is kept.
        s = self.svc()
        s.patch(0, {"audio.volume": 30}, None)
        s.mark_applied(["audio.volume"])
        self.assertTrue(s.mark_known_good())
        data = json.loads(self.path.read_text())
        for values in (data["desired"], data["applied"], data["known_good"]["values"]):
            values["input.recovery_chord"] = "ctrl+alt+f9"      # a choice this build does not know
        self.path.write_text(json.dumps(data))
        s2 = self.svc()
        self.assertIsNone(s2.store.notice)
        self.assertEqual(s2.desired["input.recovery_chord"], "ctrl+alt+delete")
        self.assertEqual(s2.applied["input.recovery_chord"], "ctrl+alt+delete")
        self.assertEqual(s2.desired["audio.volume"], 30)

    def test_extend_depends_on_selected_disk(self):
        ctx = schema.ValidationContext(extend_machines={"quadra81"}, machines={"quadra81", "quadra71"},
                                       values={**schema.defaults(), "machine.active": "quadra71"})
        self.assertFalse(schema.BY_KEY["display.desktop"].describe(ctx)["available"])
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(ctx.values, {"display.desktop": "extend"}, ctx)
        candidate = schema.validate_changes(ctx.values, {"machine.active": "quadra81", "display.desktop": "extend"}, ctx)
        self.assertEqual(candidate["display.desktop"], "extend")

    def test_two_monitors_confirm_revert_and_undock(self):
        ctx = schema.ValidationContext(host_modes=["1920x1080@60"], second_modes=["1024x768@60"],
                                       capabilities={"display_modes": True, "second_display": True},
                                       display_ports=("eDP-1", "HDMI-A-1"))
        s = self.svc()
        for key, value in (("display.main_port", "DP-4"), ("display.main_port", "../bad"),
                           ("display.second_mode", "1920x1080@60"), ("display.host_mode", "1024x768@60")):
            with self.subTest(key=key), self.assertRaises(schema.ValidationError):
                s.patch(s.revision, {key: value}, ctx)
        change = {"display.main_port": "HDMI-A-1", "display.second_mode": "1024x768@60"}
        previous = {k: "auto" for k in change}
        for confirm in (False, True):
            s.patch(s.revision, change, ctx)
            s.mark_applied(list(change))
            s.begin_confirm(previous, 15)
            if confirm:
                s.confirm()
            s = self.svc()
            if not confirm:
                self.assertEqual(s.revert_pending_confirm(), previous)
            for key, value in (change if confirm else previous).items():
                self.assertEqual(s.desired[key], value)
                self.assertEqual(s.applied[key], value)
        s.patch(s.revision, {"display.main_port": "auto"}, schema.ValidationContext())

    def test_confirm_and_revert(self):
        s = self.svc()
        r = s.patch(0, {"display.host_mode": "1280x800@60"}, None)
        s.mark_applied(["display.host_mode"])
        s.begin_confirm({"display.host_mode": "auto"}, 15)
        self.assertIsNotNone(s.pending_confirm)
        prev = s.revert_pending_confirm()
        self.assertEqual(prev, {"display.host_mode": "auto"})
        self.assertEqual(s.applied["display.host_mode"], "auto")
        self.assertEqual(s.desired["display.host_mode"], "auto")
        self.assertGreater(s.revision, r)
        with self.assertRaises(NothingToConfirm):
            s.confirm()
        s.patch(s.revision, {"display.host_mode": "1280x800@60"}, None)
        s.mark_applied(["display.host_mode"])
        s.begin_confirm({"display.host_mode": "auto"}, 15)
        self.assertFalse(s.mark_known_good())  # never while unconfirmed
        s.confirm()
        self.assertEqual(s.state["known_good"]["values"]["display.host_mode"], "1280x800@60")
        self.assertTrue(self.kg.exists())
        self.assertEqual(oct(self.kg.stat().st_mode & 0o777), "0o600")

    def test_image_defaults(self):
        st = SettingsStore(self.path, self.kg, {"machine.boot_speed": "accelerated", "audio.volume": 999})
        st.load()
        self.assertEqual(st.state["applied"]["machine.boot_speed"], "accelerated")
        self.assertEqual(st.state["applied"]["audio.volume"], 70)


class PortForwardTests(unittest.TestCase):
    def test_schema_validation_and_describe(self):
        s = schema.BY_KEY["network.port_forwards"]
        self.assertEqual(s.apply, schema.GUEST_RESTART)
        self.assertEqual(schema.defaults()["network.port_forwards"], [])
        desc = s.describe()
        self.assertEqual(desc["type"], "list")
        self.assertEqual(desc["kind"], "port_forwards")
        self.assertEqual(desc["max_items"], 16)
        self.assertEqual(desc["reserved_ports"], [631, 5353, 8443])

        valid = [
            {"proto": "TCP", "host_port": 8080, "guest_port": 80},
            {"proto": "udp", "host_port": 8080, "guest_port": 80},
        ]
        out = s.validate(valid)
        self.assertEqual(
            out,
            [
                {"proto": "tcp", "host_port": 8080, "guest_port": 80},
                {"proto": "udp", "host_port": 8080, "guest_port": 80},
            ],
        )

        # Reject invalid entries: <1024, >65535, reserved ports, duplicates, bad proto, >16 items
        for bad in (
            [{"proto": "tcp", "host_port": 80, "guest_port": 80}],
            [{"proto": "tcp", "host_port": 631, "guest_port": 631}],
            [{"proto": "tcp", "host_port": 5353, "guest_port": 5353}],
            [{"proto": "tcp", "host_port": 8443, "guest_port": 443}],
            [{"proto": "tcp", "host_port": 65536, "guest_port": 80}],
            [{"proto": "tcp", "host_port": 2000, "guest_port": 0}],
            [{"proto": "icmp", "host_port": 2000, "guest_port": 80}],
            [{"proto": "tcp", "host_port": 2000, "guest_port": 80, "extra": 1}],
            [
                {"proto": "tcp", "host_port": 2000, "guest_port": 80},
                {"proto": "tcp", "host_port": 2000, "guest_port": 81},
            ],
            [{"proto": "tcp", "host_port": 2000 + i, "guest_port": 80} for i in range(17)],
        ):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.validate(bad)

    def test_guestnet_suffix_and_launchers(self):
        from retroboot import g5, guestnet, osx, quadra, winpc
        from retroboot.machines import G5_SCHEMA, OSX_SCHEMA, WIN_SCHEMA, LaunchOptions, Machine, MachineRegistry, family_fields, build_argv

        settings = {
            **schema.defaults(),
            "network.guest": "nat",
            "network.port_forwards": [
                {"proto": "tcp", "host_port": 8081, "guest_port": 80},
                {"proto": "udp", "host_port": 9000, "guest_port": 9000},
            ],
        }
        expected = ",hostfwd=tcp::8081-:80,hostfwd=udp::9000-:9000"
        self.assertEqual(guestnet.slirp_hostfwd_suffix(settings), expected)
        self.assertEqual(guestnet.slirp_hostfwd_suffix({}), "")

        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        helpers.make_package(root)
        cfg = helpers.make_config(root)
        paths = cfg.paths
        paths.ensure()
        helpers.make_machine(root)
        reg = MachineRegistry(paths)
        m = reg.get("mac-os-9")

        # PowerMac (mac99 ethernet)
        argv_pm = build_argv(m, settings, paths, None, LaunchOptions())
        self.assertIn(f"user,model=sungem{expected}", argv_pm)

        # Quadra 800
        q_pkg = root / "usr/lib/retroboot/qemu-m68k"
        (q_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (q_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (q_pkg / "bin/qemu-system-m68k").write_text("#!/bin/sh\n")
        (q_pkg / "share/qemu/classicvirtio-68k.rom").write_bytes(b"rom")
        (q_pkg / "share/qemu/mac_qfb.rom").write_bytes(b"rom")
        t_q = {"machineFamily": "quadra800"}
        m_q = Machine("mac-os-9", m.dir, {**m.meta, "template": t_q, **family_fields(t_q)})
        (m.dir / "Quadra800.rom").write_bytes(b"\x00" * 1024 * 1024)
        (m.dir / "pram.img").write_bytes(b"\x00" * 256)
        from unittest import mock
        with mock.patch.object(quadra, "check_rom", return_value=None):
            argv_q = quadra.build_argv(m_q, settings, paths, None, LaunchOptions())
            self.assertIn(f"user,model=dp83932{expected}", argv_q)

        # OS X PowerPC
        osx_pkg = Path(paths.qemu_osx_package)
        (osx_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "bin/qemu-system-ppc").write_text("#!/bin/sh\n")
        (osx_pkg / "share/qemu/openbios-ppc-osx").write_bytes(b"fw")
        (osx_pkg / "manifest.json").write_text(json.dumps({"features": [osx.FEATURE, osx.QEMU_FEATURE, osx.NVRAM_FEATURE]}))
        t_ox = {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"}
        m_ox = Machine("mac-os-9", m.dir, {**m.meta, "schema_version": OSX_SCHEMA, "template": t_ox,
                                          "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_ox)})
        (m.dir / "nvram.img").write_bytes(b"\x00" * 16384)
        with mock.patch.object(osx, "package_capable", return_value=True), \
             mock.patch.object(osx, "read_nvram", return_value=b"\x00" * 16384), \
             mock.patch.object(osx, "rtc_base", return_value="base=utc"):
            argv_ox = osx.build_argv(m_ox, settings, paths, None, LaunchOptions())
            self.assertIn(f"user,model=sungem{expected}", argv_ox)

        # G5 PowerPC
        g5_pkg = root / "usr/lib/retroboot/qemu-g5"
        (g5_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "bin/qemu-system-ppc64").write_text("#!/bin/sh\n")
        (g5_pkg / "share/qemu/openbios-ppc64-g5").write_bytes(b"fw")
        (g5_pkg / "share/qemu/openbios-ppc32").write_bytes(b"fw")
        t_g5 = {"machineFamily": "powerMacG5", "guestOS": "macosx-10.4"}
        m_g5 = Machine("mac-os-9", m.dir, {**m.meta, "schema_version": G5_SCHEMA, "template": t_g5,
                                          "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_g5)})
        with mock.patch.object(g5, "package_capable", return_value=True), \
             mock.patch.object(g5, "rtc_base_for_nvram", return_value="base=utc"):
            argv_g5 = g5.build_argv(m_g5, settings, paths, None, LaunchOptions())
            self.assertIn(f"user,model=sungem{expected}", argv_g5)

        # WinPC
        x86_pkg = root / "usr/lib/retroboot/qemu-x86"
        (x86_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "bin/qemu-system-i386").write_text("#!/bin/sh\n")
        (x86_pkg / "share/qemu/bios-256k.bin").write_bytes(b"bios")
        t_w = {"machineFamily": "winpc", "guestOS": "win98"}
        m_w_meta = {k: v for k, v in m.meta.items() if k not in ("nvram", "os_version", "os_build")}
        m_w_meta.update(template=t_w, **family_fields(t_w))
        m_w = Machine("mac-os-9", m.dir, m_w_meta)
        with mock.patch.object(winpc, "package_features", return_value=set()):
            argv_w = winpc.build_argv(m_w, settings, paths, None, LaunchOptions())
            self.assertIn(f"user,id=net0{expected}", argv_w)
            argv_w_off = winpc.build_argv(m_w, {**settings, "network.guest": "off"}, paths, None, LaunchOptions())
            self.assertFalse(any("hostfwd=" in a for a in argv_w_off))


if __name__ == "__main__":
    unittest.main()
