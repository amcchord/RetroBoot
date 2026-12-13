"""Media library: identification, the media.cd setting, the CD in QEMU's argv,
the /api/v1/media endpoints and the media.install job (fake rbapps/rbguestprep)."""
import asyncio
import json
import os
import struct
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

import helpers
from retroboot import schema
from retroboot.hostd import Hostd
from retroboot.machines import LaunchOptions, MachineError, build_argv
from retroboot.media import MediaError, MediaLibrary, identify


def write_cd(path: Path, name: bytes = b"Myst", size: int = 5 * 1024 * 1024) -> Path:
    """A partitioned (Apple Partition Map) HFS CD image."""
    with open(path, "wb") as f:
        f.truncate(size)
        f.seek(0)
        f.write(b"ER" + struct.pack(">HI", 512, size // 512))
        for i, (ptype, start, count) in enumerate(((b"Apple_partition_map", 1, 63),
                                                   (b"Apple_HFS", 64, size // 512 - 64)), start=1):
            f.seek(512 * i)
            f.write(b"PM\0\0" + struct.pack(">III", 2, start, count) + b"x".ljust(32, b"\0")
                    + ptype.ljust(32, b"\0"))
        f.seek(64 * 512 + 1024)
        f.write(b"BD" + bytes(0x22) + bytes([len(name)]) + name)
    return path


class FakeApps:
    RETROBOOT_TEST_FAKE = True

    def __init__(self):
        self.calls = []

    def expand(self, source, out, images="extract", work_dir=None):
        self.calls.append(str(source))
        Path(out).mkdir(parents=True)
        if Path(source).read_bytes()[:4] != b"SIT!":
            raise ValueError("not a supported archive")
        return {"source": {"sha256": "ab" * 32}, "top": ["SimCity"]}


class FakeInstall:
    RETROBOOT_TEST_FAKE = True

    class InstallError(Exception):
        def __init__(self, code, message):
            super().__init__(message)
            self.code = code

    def __init__(self, fail=None):
        self.fail = fail
        self.calls = []

    def install_tree(self, image, dest, tree, replace=False):
        self.calls.append((image, dest, tree, replace))
        if self.fail:
            raise self.InstallError(*self.fail)
        with open(image, "r+b") as f:
            f.seek(8192)
            f.write(b"INSTALLED")
        return {"image": image, "top": ["SimCity"], "dest": [dest or "Applications (Mac OS 9)"],
                "files": 41, "bytes": 14203148, "fsck_after": "ok"}


class IdentifyTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)

    def test_kinds_by_content(self):
        cd = identify(write_cd(self.root / "x.bin"))
        self.assertEqual((cd["kind"], cd["format"], cd["volume_name"]), ("cd-image", "apple-partition-map", "Myst"))
        iso = self.root / "a.iso"
        with open(iso, "wb") as f:
            f.truncate(6 * 1024 * 1024)
            f.seek(0x8001)
            f.write(b"CD001\x01\x00" + b" " * 33 + b"DEMO_DISC".ljust(32))
        self.assertEqual(identify(iso)["kind"], "cd-image")
        self.assertEqual(identify(iso)["volume_name"], "DEMO_DISC")
        sit = self.root / "a.img"     # extension does not matter
        sit.write_bytes(b"SIT!" + bytes(2000))
        self.assertEqual(identify(sit)["kind"], "archive")
        dc42 = self.root / "floppy"
        data = bytes(819200)
        dc42.write_bytes(b"\x05Speed".ljust(64, b"\0") + struct.pack(">IIII", len(data), 0, 0, 0) + b"\x01\x22\x01\x00"
                         + data)
        self.assertEqual((identify(dc42)["kind"], identify(dc42)["format"]), ("disk-image", "dc42"))
        junk = self.root / "junk.iso"
        junk.write_bytes(os.urandom(4096))
        self.assertEqual(identify(junk)["kind"], "unknown")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.paths = helpers.make_config(self.root).paths
        self.paths.ensure()
        self.lib = MediaLibrary(self.paths, apps_module=FakeApps(), install_module=FakeInstall())
        write_cd(self.paths.media_library / "Myst.iso")
        (self.paths.media_library / "Simcity_Classic.sit").write_bytes(b"SIT!" + bytes(4000))

    def test_list_and_cd_choices(self):
        items = {i["id"]: i for i in self.lib.list()}
        self.assertEqual(items["Myst.iso"]["kind"], "cd-image")
        self.assertTrue(items["Myst.iso"]["can_insert"])
        self.assertTrue(items["Simcity_Classic.sit"]["can_install"])
        self.assertEqual(self.lib.cd_choices(), {"Myst.iso": "Myst (Myst.iso)"})

    def test_only_registered_regular_files(self):
        outside = self.root / "secret.iso"
        write_cd(outside)
        os.symlink(outside, self.paths.media_library / "link.iso")
        self.assertIsNone(self.lib.path("link.iso"))
        for bad in ("../secret.iso", "/etc/passwd", ".hidden", "a/b", "", None):
            self.assertIsNone(self.lib.path(bad), bad)
        self.assertNotIn("link.iso", {i["id"] for i in self.lib.list()})

    def test_cd_for_launch(self):
        events = []
        log = lambda kind, **kw: events.append((kind, kw))
        self.assertIsNone(self.lib.cd_for_launch({"media.cd": "none"}, log))
        p = self.lib.cd_for_launch({"media.cd": "Myst.iso"}, log)
        self.assertEqual(p, self.paths.media_library / "Myst.iso")
        self.assertEqual(self.lib.inserted, "Myst.iso")
        # a removed disc (or an archive) leaves the drive empty and never blocks startup
        self.assertIsNone(self.lib.cd_for_launch({"media.cd": "Gone.iso"}, log))
        self.assertIsNone(self.lib.cd_for_launch({"media.cd": "Simcity_Classic.sit"}, log))
        self.assertEqual([e[0] for e in events], ["media_missing", "media_missing"])

    def test_delete_refuses_the_chosen_disc(self):
        with self.assertRaises(MediaError) as cm:
            self.lib.delete("Myst.iso", {"Myst.iso"})
        self.assertEqual(cm.exception.code, "media-in-use")
        self.lib.delete("Simcity_Classic.sit", {"Myst.iso"})
        self.assertFalse((self.paths.media_library / "Simcity_Classic.sit").exists())

    def test_unique_names(self):
        self.assertEqual(self.lib.unique_name("Myst.iso"), "Myst 2.iso")
        self.assertEqual(self.lib.unique_name("../../etc/pass wd"), "pass wd")
        self.assertEqual(self.lib.unique_name("Quake III: Demo?.sit"), "Quake III_ Demo_.sit")


class SettingAndArgvTests(unittest.TestCase):
    def test_media_cd_setting(self):
        ctx = schema.ValidationContext(media_cds={"Myst.iso": "Myst (Myst.iso)"})
        s = schema.BY_KEY["media.cd"]
        self.assertEqual(s.apply, schema.LIVE)
        self.assertEqual(s.validate("none", ctx), "none")
        self.assertEqual(s.validate("Myst.iso", ctx), "Myst.iso")
        for bad in ("Other.iso", "/srv/x.iso", "../x", 7, None):
            with self.assertRaises(ValueError):
                s.validate(bad, ctx)
        d = s.describe(ctx)
        self.assertEqual(d["type"], "enum")
        self.assertEqual(d["choices"], [{"value": "none", "label": "No disc"},
                                        {"value": "Myst.iso", "label": "Myst (Myst.iso)"}])
        self.assertEqual(schema.defaults()["media.cd"], "none")

    def test_cd_image_in_argv(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        helpers.make_package(root)
        cfg = helpers.make_config(root)
        paths = cfg.paths
        paths.ensure()
        helpers.make_machine(root)
        from retroboot.machines import MachineRegistry
        m = MachineRegistry(paths).get("mac-os-9")
        cd = write_cd(paths.media_library / "Myst.iso")
        settings = schema.defaults()
        argv = build_argv(m, settings, paths, None, LaunchOptions(cd_image=cd))
        drives = [argv[i + 1] for i, a in enumerate(argv) if a == "-drive"]
        self.assertIn(f"if=ide,index=3,media=cdrom,id=cd0,readonly=on,file={cd},format=raw", drives)
        self.assertIn("-global", argv)
        self.assertIn("macio-ide.pio-status-drain=on", argv)   # still a disk boot
        empty = build_argv(m, settings, paths, None, LaunchOptions())
        self.assertIn("if=ide,index=3,media=cdrom,id=cd0,readonly=on", empty)
        bad = paths.media_library / "a,b.iso"
        write_cd(bad)
        with self.assertRaises(MachineError):
            build_argv(m, settings, paths, None, LaunchOptions(cd_image=bad))


class MediaApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        helpers.make_machine(self.root)
        self.cfg = helpers.make_config(self.root)
        self.app = Hostd(self.cfg)
        self.app.loop = asyncio.get_running_loop()
        self.app.settings.store.load()
        helpers.install_fake_prep(self.app)
        self.apps, self.inst = FakeApps(), FakeInstall()
        self.app.media = MediaLibrary(self.app.paths, apps_module=self.apps, install_module=self.inst)
        self.app.settings.set_desired_and_applied({"machine.active": "mac-os-9"},
                                                  schema.ValidationContext(machines={"mac-os-9"},
                                                                           check_capabilities=False))
        self.app.web.tls()
        self.client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        code, _ = self.app.pairing.current_code()
        r = await self.client.post("/api/v1/pair", json={"code": code, "device_name": "t"})
        self.cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        self.csrf = (await r.json())["csrf"]

    def h(self, **extra):
        return {"Cookie": f"rb_session={self.cookie}", "X-RetroBoot-CSRF": self.csrf, **extra}

    async def upload(self, name, data, ctype="application/octet-stream"):
        return await self.client.post(f"/api/v1/media?name={name}", data=data, headers=self.h(**{"Content-Type": ctype}))

    async def wait_job(self, job_id, timeout=20):
        async def done():
            j = await (await self.client.get(f"/api/v1/jobs/{job_id}", headers=self.h())).json()
            return j if j["state"] in ("succeeded", "failed") else None
        return await helpers.wait_for(done, timeout, 0.05, f"job {job_id}")

    async def test_upload_list_select_delete(self):
        cd = write_cd(self.root / "src.iso").read_bytes()
        r = await self.upload("Myst.iso", cd)
        self.assertEqual(r.status, 201, await r.text())
        self.assertEqual((await r.json())["item"]["kind"], "cd-image")
        r = await self.upload("noise.iso", os.urandom(4096))
        self.assertEqual(r.status, 415)
        self.assertEqual((await r.json())["error"]["code"], "unsupported-media")
        self.assertFalse(any(p.name.startswith(".upload") for p in self.app.paths.media_library.iterdir()))
        r = await self.client.post("/api/v1/media?name=x.iso", json={"a": 1}, headers=self.h())
        self.assertEqual(r.status, 415)
        lst = await (await self.client.get("/api/v1/media", headers=self.h())).json()
        self.assertEqual([m["id"] for m in lst["media"]], ["Myst.iso"])
        self.assertEqual(lst["cd"], {"desired": "none", "applied": "none", "inserted": None})
        # media.cd is live-capable and limited to registered CD images
        st = await (await self.client.get("/api/v1/settings", headers=self.h())).json()
        spec = next(s for s in st["schema"] if s["key"] == "media.cd")
        self.assertEqual([c["value"] for c in spec["choices"]], ["none", "Myst.iso"])
        self.assertEqual(spec["apply"], "live")
        self.assertEqual(lst["cdrom"]["inserted"], None)
        self.assertIn("cd_drives", lst)
        r = await self.client.patch("/api/v1/settings", json={"revision": st["revision"],
                                                              "changes": {"media.cd": "/etc/passwd"}}, headers=self.h())
        self.assertEqual(r.status, 422)
        r = await self.client.patch("/api/v1/settings", json={"revision": st["revision"],
                                                              "changes": {"media.cd": "Myst.iso"}}, headers=self.h())
        self.assertEqual(r.status, 200, await r.text())
        r = await self.client.delete("/api/v1/media/Myst.iso", headers=self.h())
        self.assertEqual(r.status, 409)
        self.assertEqual((await r.json())["error"]["code"], "media-in-use")
        r = await self.client.delete("/api/v1/media/..%2Fsecret", headers=self.h())
        self.assertEqual(r.status, 404)

    async def test_install_job(self):
        (self.app.paths.media_library / "Simcity_Classic.sit").write_bytes(b"SIT!" + bytes(4000))
        write_cd(self.app.paths.media_library / "Myst.iso")
        disk = self.root / "var/lib/retroboot/machines/mac-os-9/disk.img"
        r = await self.client.post("/api/v1/media/Myst.iso/install", json={}, headers=self.h())
        self.assertEqual(r.status, 422)
        r = await self.client.post("/api/v1/media/Simcity_Classic.sit/install", json={"dest": "a/b"}, headers=self.h())
        self.assertEqual(r.status, 422)
        r = await self.client.post("/api/v1/media/Simcity_Classic.sit/install", json={}, headers=self.h())
        self.assertEqual(r.status, 202, await r.text())
        job = await self.wait_job((await r.json())["id"])
        self.assertEqual(job["state"], "succeeded", job)
        self.assertEqual(job["kind"], "media.install")
        self.assertIn("SimCity is installed in Applications (Mac OS 9).", job["message"])
        with open(disk, "rb") as f:
            f.seek(8192)
            self.assertEqual(f.read(9), b"INSTALLED")   # the verified copy replaced the disk
        meta = json.loads((disk.parent / "machine.json").read_text())
        self.assertEqual(meta["installed"][-1]["media"], "Simcity_Classic.sit")
        self.assertFalse(list(disk.parent.glob(".disk.img.install")))
        self.assertFalse([p for p in self.app.paths.media_library.iterdir() if p.name.startswith(".install-")])
        # a failed install leaves the disk untouched and says why
        self.inst.fail = ("already-installed", "“SimCity” is already in Applications (Mac OS 9).")
        before = disk.read_bytes()
        r = await self.client.post("/api/v1/media/Simcity_Classic.sit/install", json={}, headers=self.h())
        job = await self.wait_job((await r.json())["id"])
        self.assertEqual(job["state"], "failed")
        self.assertEqual(job["error"]["code"], "already-installed")
        self.assertEqual(disk.read_bytes(), before)
        self.assertTrue(helpers.events(self.app, "media_install_failed"))

    async def test_install_refused_while_mac_os_runs(self):
        (self.app.paths.media_library / "Simcity_Classic.sit").write_bytes(b"SIT!" + bytes(4000))
        sup = self.app.supervisor
        sup.machine = self.app.machines.get("mac-os-9")
        sup.handle = object()
        sup.state = "running"
        self.addCleanup(lambda: setattr(sup, "handle", None))
        if not sup.active:
            self.skipTest("supervisor.active needs a live guest handle")
        r = await self.client.post("/api/v1/media/Simcity_Classic.sit/install", json={}, headers=self.h())
        self.assertEqual(r.status, 409)
        body = await r.json()
        self.assertEqual(body["error"]["code"], "guest-running")
        self.assertIn("blocked_reason", body["error"])

    async def test_osx_media_install_never_stops_or_writes_the_guest(self):
        from unittest.mock import AsyncMock
        from retroboot.machines import family_fields
        machine = self.app.machines.get("mac-os-9")
        template = {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"}
        machine.update_meta(template=template, os_version="10.4.6", os_build="8I128",
                            **family_fields(template))
        before = machine.disk.read_bytes()
        (self.app.paths.media_library / "Simcity_Classic.sit").write_bytes(b"SIT!" + bytes(4000))
        sup = self.app.supervisor
        sup.machine, sup.handle, sup.state = machine, object(), "running"
        sup.ensure_stopped_clean = AsyncMock(side_effect=AssertionError("must not stop OS X"))
        self.addCleanup(lambda: setattr(sup, "handle", None))
        listed = await (await self.client.get("/api/v1/media", headers=self.h())).json()
        self.assertFalse(listed["install"]["available"])
        response = await self.client.post("/api/v1/media/Simcity_Classic.sit/install",
                                          json={"restart": True}, headers=self.h())
        self.assertEqual(response.status, 409, await response.text())
        job = self.app.media_install_job("Simcity_Classic.sit", None, False, True)
        outcome = await self.wait_job(job.id)
        self.assertEqual(outcome["state"], "failed")
        self.assertEqual(outcome["error"]["code"], "capability-missing")
        with self.assertRaises(MediaError):
            await self.app.media.install(machine, "Simcity_Classic.sit", None, False, lambda *a: None)
        sup.ensure_stopped_clean.assert_not_called()
        self.assertEqual(self.apps.calls, [])
        self.assertEqual(self.inst.calls, [])
        self.assertEqual(machine.disk.read_bytes(), before)


from test_lifecycle import Base as LifecycleBase  # noqa: E402


class CdThroughLifecycle(LifecycleBase):
    """media.cd reaches QEMU through the supervisor at start, and changes wait for a restart."""

    def before_start(self):
        write_cd(self.app.paths.media_library / "Myst.iso")
        self.app.settings.set_desired_and_applied(
            {"media.cd": "Myst.iso"}, schema.ValidationContext(media_cds={"Myst.iso": "Myst"},
                                                               check_capabilities=False))

    async def test_disc_in_argv_and_restart_class(self):
        await self.running()
        argv = json.loads(self.app.paths.argv_json.read_text())["argv"]
        cd = str((self.app.paths.media_library / "Myst.iso").resolve())
        self.assertIn(f"if=ide,index=3,media=cdrom,id=cd0,readonly=on,file={cd},format=raw", argv)
        self.assertEqual(self.ev("guest_start")[-1]["cd"], "Myst.iso")
        self.assertEqual(self.app.media.inserted, "Myst.iso")
        s = self.app.settings
        rev = s.patch(s.revision, {"media.cd": "none"}, self.app.validation_context())
        job = await self.job(self.app.apply_job(rev, False, origin="test"))
        self.assertEqual(job.result["pending_restart"], [])
        self.assertIsNone(self.app.media.inserted)
        self.assertEqual(s.applied["media.cd"], "none")
        await self.until_event("finder_detected")
        job = await self.job(self.app.lifecycle_job("restart", origin="test"), 60)
        self.assertEqual(job.state, "succeeded", job.public())
        argv = json.loads(self.app.paths.argv_json.read_text())["argv"]
        self.assertIn("if=ide,index=3,media=cdrom,id=cd0,readonly=on", argv)
        self.assertFalse(any("Myst.iso" in a for a in argv))


class LiveCdQmpAndApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        helpers.make_machine(self.root)
        self.cfg = helpers.make_config(self.root)
        self.app = Hostd(self.cfg)
        self.app.loop = asyncio.get_running_loop()
        self.app.settings.store.load()
        helpers.install_fake_prep(self.app)
        self.app.settings.set_desired_and_applied(
            {"machine.active": "mac-os-9"},
            schema.ValidationContext(machines={"mac-os-9"}, check_capabilities=False),
        )
        self.app.web.tls()
        self.client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        code, _ = self.app.pairing.current_code()
        r = await self.client.post("/api/v1/pair", json={"code": code, "device_name": "t"})
        self.cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        self.csrf = (await r.json())["csrf"]

    def h(self, **extra):
        return {"Cookie": f"rb_session={self.cookie}", "X-RetroBoot-CSRF": self.csrf, **extra}

    async def test_qmp_tray_events_and_media_commands(self):
        from retroboot.qmp import QMPClient

        sock_path = self.root / "run/qmp-test.sock"
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        seen_cmds: list[tuple[str, dict]] = []
        writer_ref: list[asyncio.StreamWriter] = []

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            writer_ref.append(writer)
            writer.write(json.dumps({"QMP": {"version": {"qemu": {}}, "capabilities": []}}).encode() + b"\n")
            await writer.drain()
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line.decode())
                cmd = msg.get("execute")
                args = msg.get("arguments") or {}
                req_id = msg.get("id")
                seen_cmds.append((cmd, args))
                if cmd == "query-block":
                    res = [{"device": "cd0", "tray_open": False, "locked": True,
                            "inserted": {"file": "/media/Myst.iso", "ro": True}}]
                else:
                    res = {}
                writer.write(json.dumps({"return": res, "id": req_id}).encode() + b"\n")
                await writer.drain()

        srv = await asyncio.start_unix_server(handle, path=str(sock_path))
        self.addAsyncCleanup(srv.close)
        qmp = QMPClient(sock_path)
        await qmp.connect(timeout=2.0)
        self.addAsyncCleanup(qmp.close)
        self.assertTrue(qmp.connected)

        # Simulate DEVICE_TRAY_MOVED event
        writer_ref[0].write(json.dumps({
            "event": "DEVICE_TRAY_MOVED",
            "data": {"device": "cd0", "tray-open": True},
        }).encode() + b"\n")
        await writer_ref[0].drain()
        await asyncio.sleep(0.05)
        self.assertEqual(qmp.tray_state["cd0"], True)

        info = await qmp.query_cdrom("cd0")
        self.assertTrue(info["locked"])
        self.assertTrue(info["inserted"])

        await qmp.open_tray("cd0", force=True)
        await qmp.eject_medium("cd0")
        await qmp.change_medium("cd0", "/tmp/New.iso", read_only=True)
        self.assertEqual(
            seen_cmds[-3:],
            [
                ("blockdev-open-tray", {"device": "cd0", "force": True}),
                ("eject", {"device": "cd0", "force": False}),
                ("blockdev-change-medium", {"device": "cd0", "filename": "/tmp/New.iso", "format": "raw", "force": False, "read-only-mode": "read-only"}),
            ],
        )

        # A guest restart closes the socket from QEMU's end first.
        writer_ref[0].write_eof()
        await writer_ref[0].drain()
        await asyncio.wait_for(qmp.closed.wait(), 2)
        self.assertTrue(qmp.writer.is_closing())
        self.assertFalse(qmp.connected)
        writer_ref[0].close()
        await writer_ref[0].wait_closed()

    async def test_live_cd_api_eject_change_and_tray_locked_409(self):
        from retroboot.qmp import QMPError

        iso1 = write_cd(self.app.paths.media_library / "Myst.iso")
        iso2 = write_cd(self.app.paths.media_library / "Riven.iso", name=b"Riven")
        sup = self.app.supervisor
        sup.machine = self.app.machines.get("mac-os-9")
        sup.handle = object()
        sup.state = "running"
        self.addCleanup(lambda: setattr(sup, "handle", None))

        qmp_calls: list[tuple[str, tuple]] = []

        class FakeQmp:
            connected = True

            def __init__(self):
                self.locked = True
                self.inserted_file = str(iso1)
                self.tray_open = False

            def tray_state(self, device):
                return self.tray_open

            async def query_cdrom(self, device):
                return {"device": device, "removable": True, "tray_open": self.tray_open,
                        "locked": self.locked, "inserted": bool(self.inserted_file)}

            async def open_tray(self, device, *, force=False):
                qmp_calls.append(("open_tray", (device, force)))
                if self.locked and not force:
                    raise QMPError({"class": "GenericError", "desc": "Tray is locked"})
                self.tray_open = True
                self.locked = False

            async def eject_medium(self, device, *, force=False):
                qmp_calls.append(("eject_medium", (device, force)))
                if self.locked and not force:
                    raise QMPError({"class": "GenericError", "desc": "Tray is locked"})
                self.inserted_file = None

            async def change_medium(self, device, filename, *, fmt="raw", force=False, read_only=True):
                qmp_calls.append(("change_medium", (device, filename, fmt, force, read_only)))
                if self.locked and not force:
                    raise QMPError({"class": "GenericError", "desc": "Tray is locked"})
                self.locked = False
                self.inserted_file = filename
                self.tray_open = False

        sup.qmp = FakeQmp()
        self.addCleanup(lambda: setattr(sup, "qmp", None))
        sup.cd_device = "cd0"
        self.app.media.inserted = "Myst.iso"

        r = await self.client.get("/api/v1/media", headers=self.h())
        self.assertEqual(r.status, 200)
        body = await r.json()
        self.assertTrue(body["cdrom"]["live_supported"])
        self.assertTrue(body["cdrom"]["tray_locked"])
        self.assertEqual(body["cdrom"]["inserted"], "Myst.iso")

        # Locked disc refuses non-forced eject with 409 tray-locked
        r = await self.client.post("/api/v1/media/cd/eject", json={}, headers=self.h())
        self.assertEqual(r.status, 409)
        err = (await r.json())["error"]
        self.assertEqual(err["code"], "tray-locked")
        self.assertTrue(err["tray_locked"])

        # Locked disc refuses non-forced swap with 409 tray-locked
        r = await self.client.post("/api/v1/media/cd/change", json={"cd": "Riven.iso"}, headers=self.h())
        self.assertEqual(r.status, 409)
        self.assertEqual((await r.json())["error"]["code"], "tray-locked")

        # Force swap succeeds and syncs media.cd
        r = await self.client.post("/api/v1/media/cd/change", json={"cd": "Riven.iso", "force": True}, headers=self.h())
        self.assertEqual(r.status, 200, await r.text())
        res = await r.json()
        self.assertEqual(res["cdrom"]["inserted"], "Riven.iso")
        self.assertEqual(self.app.settings.applied["media.cd"], "Riven.iso")
        self.assertIn(("change_medium", ("cd0", str(iso2), "raw", True, True)), qmp_calls)

        # Unforced eject succeeds now that tray is unlocked
        r = await self.client.post("/api/v1/media/cd/eject", json={}, headers=self.h())
        self.assertEqual(r.status, 200, await r.text())
        self.assertIsNone((await r.json())["cdrom"]["inserted"])
        self.assertEqual(self.app.settings.applied["media.cd"], "none")

        # Invalid CD returns 422
        r = await self.client.post("/api/v1/media/cd/change", json={"cd": "/etc/passwd"}, headers=self.h())
        self.assertEqual(r.status, 422)

    async def test_apply_defers_media_cd_to_pending_restart_when_live_not_supported(self):
        write_cd(self.app.paths.media_library / "Myst.iso")
        sup = self.app.supervisor
        sup.machine = self.app.machines.get("mac-os-9")
        sup.handle = object()
        sup.state = "running"
        self.addCleanup(lambda: setattr(sup, "handle", None))
        # Connected QMP that reports no removable cd0 -> not-supported
        class NoCdQmp:
            connected = True
            tray_state: dict[str, bool] = {}

            async def query_cdrom(self, device):
                return None

        sup.qmp = NoCdQmp()
        self.addCleanup(lambda: setattr(sup, "qmp", None))
        s = self.app.settings
        rev = s.patch(s.revision, {"media.cd": "Myst.iso"}, self.app.validation_context())
        res = await self.app.apply_engine.apply(rev, False, None, origin="test")
        self.assertEqual(res["pending_restart"], ["media.cd"])
        self.assertEqual(s.applied["media.cd"], "none")
        self.assertEqual(s.desired["media.cd"], "Myst.iso")

    def test_empty_cd0_attached_across_launchers_when_no_disc(self):
        from retroboot import compact68k, g5, oldworld, osx, quadra, winpc
        from retroboot.machines import G5_SCHEMA, OSX_SCHEMA, WIN_SCHEMA, Machine, MachineRegistry, family_fields

        reg = MachineRegistry(self.app.paths)
        settings = schema.defaults()
        base = reg.get("mac-os-9")

        # Quadra 800
        q_pkg = self.root / "usr/lib/retroboot/qemu-m68k"
        (q_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (q_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (q_pkg / "bin/qemu-system-m68k").write_text("#!/bin/sh\n")
        (q_pkg / "share/qemu/classicvirtio-68k.rom").write_bytes(b"rom")
        (q_pkg / "share/qemu/mac_qfb.rom").write_bytes(b"rom")
        t_q = {"machineFamily": "quadra800"}
        q_m = Machine("mac-os-9", base.dir, {**base.meta, "template": t_q, **family_fields(t_q)})
        (q_m.dir / "Quadra800.rom").write_bytes(b"\x00" * 1024 * 1024)
        (q_m.dir / "pram.img").write_bytes(b"\x00" * 256)
        with unittest.mock.patch.object(quadra, "check_rom", return_value=None):
            argv_q = quadra.build_argv(q_m, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=none,id=cd0,media=cdrom,readonly=on", argv_q)

        # Compact 68k (Macintosh SE/30 has SCSI)
        t_c = {"machineFamily": "compact68k"}
        (q_pkg / "share/qemu/adb.rom").write_bytes(b"rom")
        c_m = Machine("mac-os-9", base.dir, {**base.meta, "template": t_c, "profile": "se30", **family_fields(t_c)})
        (c_m.dir / "SE30.rom").write_bytes(b"\x00" * 512 * 1024)
        with unittest.mock.patch.object(compact68k, "supply_rom", return_value=c_m.dir / "SE30.rom"), \
             unittest.mock.patch.object(compact68k, "package_capable", return_value=True):
            argv_c = compact68k.build_argv(c_m, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=none,id=cd0,media=cdrom,readonly=on", argv_c)

        # OldWorld PPC
        t_ow = {"machineFamily": "oldworld-ppc"}
        ow_m = Machine("mac-os-9", base.dir, {**base.meta, "template": t_ow, **family_fields(t_ow)})
        (ow_m.dir / "oldworld.rom").write_bytes(b"\x00" * 4 * 1024 * 1024)
        (ow_m.dir / "nvram.img").write_bytes(b"\x00" * 8192)
        with unittest.mock.patch.object(oldworld, "supply_rom", return_value=ow_m.dir / "oldworld.rom"), \
             unittest.mock.patch.object(oldworld, "package_capable", return_value=True):
            argv_ow = oldworld.build_argv(ow_m, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=none,id=cd0,media=cdrom,readonly=on", argv_ow)

        # OS X PowerPC
        osx_pkg = Path(self.app.paths.qemu_osx_package)
        (osx_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "bin/qemu-system-ppc").write_text("#!/bin/sh\n")
        (osx_pkg / "share/qemu/openbios-ppc-osx").write_bytes(b"fw")
        (osx_pkg / "manifest.json").write_text(json.dumps({"features": [osx.FEATURE, osx.QEMU_FEATURE, osx.NVRAM_FEATURE]}))
        t_ox = {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"}
        ox_m = Machine("mac-os-9", base.dir, {**base.meta, "schema_version": OSX_SCHEMA, "template": t_ox,
                                            "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_ox)})
        (ox_m.dir / "nvram.img").write_bytes(b"\x00" * 16384)
        with unittest.mock.patch.object(osx, "package_capable", return_value=True), \
             unittest.mock.patch.object(osx, "read_nvram", return_value=b"\x00" * 16384), \
             unittest.mock.patch.object(osx, "rtc_base", return_value="base=utc"):
            argv_ox = osx.build_argv(ox_m, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=ide,index=2,media=cdrom,id=cd0,readonly=on", argv_ox)

        # G5 PowerPC
        g5_pkg = self.root / "usr/lib/retroboot/qemu-g5"
        (g5_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "bin/qemu-system-ppc64").write_text("#!/bin/sh\n")
        (g5_pkg / "share/qemu/openbios-ppc64-g5").write_bytes(b"fw")
        (g5_pkg / "share/qemu/openbios-ppc32").write_bytes(b"fw")
        t_g5 = {"machineFamily": "powerMacG5", "guestOS": "macosx-10.4"}
        g5_m = Machine("mac-os-9", base.dir, {**base.meta, "schema_version": G5_SCHEMA, "template": t_g5,
                                            "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_g5)})
        with unittest.mock.patch.object(g5, "package_capable", return_value=True), \
             unittest.mock.patch.object(g5, "rtc_base_for_nvram", return_value="base=utc"):
            argv_g5 = g5.build_argv(g5_m, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=ide,index=0,media=cdrom,id=cd0,readonly=on", argv_g5)

        # WinPC
        x86_pkg = self.root / "usr/lib/retroboot/qemu-x86"
        (x86_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "bin/qemu-system-i386").write_text("#!/bin/sh\n")
        (x86_pkg / "share/qemu/bios-256k.bin").write_bytes(b"bios")
        t_w = {"machineFamily": "winpc", "guestOS": "win98"}
        m_w_meta = {k: v for k, v in base.meta.items() if k not in ("nvram", "os_version", "os_build")}
        m_w_meta.update(template=t_w, **family_fields(t_w))
        m_w = Machine("mac-os-9", base.dir, m_w_meta)
        with unittest.mock.patch.object(winpc, "package_features", return_value=set()):
            argv_w = winpc.build_argv(m_w, settings, self.app.paths, None, LaunchOptions())
            self.assertIn("if=ide,index=2,media=cdrom,id=cd0,readonly=on", argv_w)
