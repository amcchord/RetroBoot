"""Running states on synthetic Quadra files. No guest software is needed."""
import asyncio
import errno
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import helpers
from retroboot import quadra, savestate as state, schema
from retroboot.hostd import Hostd
from retroboot.jobs import Busy, JobFailed
from retroboot.panel.controller import SaveStates
from retroboot.qmp import QMPError
from retroboot.util import atomic_write_json, read_json
from test_lifecycle import find_item


class Monitor:
    connected = True
    status = "running"
    transfer = None
    extra = False
    fail = False

    def __init__(self, machine):
        self.m = machine
        self.calls = []

    async def query_status(self):
        return {"status": self.status, "running": self.status == "running"}

    async def query_block(self):
        blocks = [{"device": device, "inserted": {"file": str(path), "drv": "raw"}}
                  for device, path in (("hd0", self.m.disk), ("mtd0", self.m.pram))]
        if self.extra:
            blocks.append({"device": "cd0", "inserted": {"file": "disc"}})
        return blocks

    async def stop(self):
        self.calls.append("stop")
        self.status = "paused"

    async def cont(self):
        self.calls.append("cont")
        self.status = "running"

    async def execute(self, command, args=None, *, fd=None):
        self.calls.append(command)
        if command == "add-fd":
            self.fd = fd
            return {"fdset-id": 42}
        if command in ("migrate", "migrate-incoming"):
            assert args == {"uri": "file:/dev/fdset/42"}
            if command == "migrate":
                assert self.status == "paused"
                os.write(self.fd, b"memory")
                self.status = "postmigrate"
            else:
                assert self.status == "inmigrate"
                assert os.read(self.fd, 16) == b"memory"
                self.status = "paused"
            self.transfer = "failed" if self.fail else "completed"
        elif command == "query-migrate":
            return {"status": self.transfer}
        elif command == "migrate_cancel":
            self.transfer = "cancelled"
        elif command != "remove-fd":
            raise AssertionError(command)


class SaveStatesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        rom = helpers.test_rom()
        rom.start()
        self.addCleanup(rom.stop)
        pkg = helpers.make_m68k_package(root)
        self.manifest = pkg / "manifest.json"
        atomic_write_json(self.manifest, dict(read_json(self.manifest), features=["asc-resume-volume"]))
        helpers.make_quadra_machine(root, "quadra", os_version="7.5.5")
        app = self.app = Hostd(helpers.make_config(root))
        app.paths.ensure()
        app.settings.store.load()
        app.settings.set_desired_and_applied(
            {"machine.active": "quadra", "share.enabled": False},
            schema.ValidationContext(machines={"quadra"}, check_capabilities=False))
        m = self.m = app.machines.get("quadra")
        quadra.prepare(m, pkg, None)
        self.slot = state.Slot(app, m)
        sup = self.sup = app.supervisor
        sup.state = "running"
        sup.machine = m
        sup.session = "first"
        sup.finder_seen = True
        sup.qmp = self.q = Monitor(m)
        self.argv = quadra.build_argv(m, app.settings.applied, app.paths, None,
                                      state.LaunchOptions(tb_size_mb=app.platform.tcg_tb_size_mb))
        self.pkg = app.package_m68k.verify()
        atomic_write_json(app.paths.argv_json, {"argv": self.argv, "machine": m.id,
                                               "session": "first", "state_package": self.pkg})
        m.set_state(clean=False, running_session="first")

    def start(self, action):
        return state.start_job(self.app, self.m.id, self.sup.session, (self.slot.info() or {}).get("created"), action)

    async def run_job(self, action, code=None):
        job = self.start(action)
        await asyncio.wait_for(job.done.wait(), 8)
        self.assertEqual(job.state, "failed" if code else "succeeded", job.public())
        if code:
            self.assertEqual(job.error["code"], code, job.public())
        return job.result

    async def stopped(self):
        await self.run_job("save")
        self.sup.state = "stopped"
        self.m.set_state(clean=True, running_session=None)
        with self.m.disk.open("r+b") as f:
            f.write(b"newer")
        self.m.pram.write_bytes(b"n" * 256)

    async def test_saved_disk_and_pram_survive_new_session_and_remain_private(self):
        orig = self.m.pram.read_bytes()
        await self.stopped()
        self.assertEqual(self.q.calls[0], "stop")
        self.assertEqual(self.q.calls[-1], "cont")
        self.assertEqual(self.app.checkpoints.list("quadra"), [])
        self.assertEqual(self.slot.root.stat().st_mode & 0o077, 0)
        self.assertIsNone(self.app.checkpoints.get("quadra", ".state/current"))
        self.sup.session = None

        async def launch(reason, resume):
            self.assertEqual(reason, "restore")
            self.assertEqual(self.m.disk.read_bytes()[:5], bytes(5))
            self.assertEqual(self.m.pram.read_bytes(), orig)
            self.assertFalse(self.m.state()["clean"])
            argv = list(self.argv)
            resume.launch(self.m, argv, self.pkg)
            self.assertEqual(argv[-3:], ["-incoming", "defer", "-S"])
            self.q.status = "inmigrate"
            await resume.load(self.q)
            return True

        self.sup._start_locked = launch
        restored = await self.run_job("restore")
        cp = self.app.checkpoints.get("quadra", restored["checkpoint"])
        self.assertEqual((cp / "disk.img").read_bytes()[:5], b"newer")
        self.assertEqual((cp / "pram.img").read_bytes(), b"n" * 256)
        self.assertEqual(self.q.status, "running")
        await self.run_job("delete")
        self.assertFalse(self.slot.saved.exists())
        self.assertTrue(cp.is_dir())

    async def test_clean_checkpoints_remain_usable_after_failed_launch(self):
        await self.stopped()
        existing = await self.app.checkpoints.create(self.m, "Earlier", {}, 1, self.pkg)
        with self.m.disk.open("r+b") as f:
            f.write(b"later")
        self.sup._start_locked = AsyncMock(return_value=False)
        await self.run_job("restore", "state_launch")
        checkpoints = self.app.checkpoints.list(self.m.id)
        self.assertEqual(len(checkpoints), 2)
        backup = next(cp for cp in checkpoints if cp["kind"] == "before-state")
        self.assertEqual(backup["label"], "Before Restore State")
        await self.app.checkpoints.restore(self.m, existing["id"])
        self.assertEqual(self.m.disk.read_bytes()[:5], b"newer")
        self.m.pram.write_bytes(b"p" * 256)
        await self.app.checkpoints.restore(self.m, backup["id"])
        self.assertEqual(self.m.disk.read_bytes()[:5], b"later")
        self.assertEqual(self.m.pram.read_bytes(), b"n" * 256)
        self.assertTrue(self.slot.info())

    async def test_dirty_disk_refuses_restore_before_exchange(self):
        await self.stopped()
        self.m.set_state(clean=False)
        await self.run_job("restore", "state_incompatible")
        self.assertEqual(self.app.checkpoints.list(self.m.id), [])
        self.assertFalse(self.slot.pending.exists())
        self.assertEqual(self.m.disk.read_bytes()[:5], b"newer")

    async def test_failed_replacement_keeps_last_save_and_resumes(self):
        await self.run_job("save")
        first = self.slot.info()
        self.q.fail = True
        await self.run_job("save", "state_failed")
        self.assertEqual(self.q.status, "running")
        self.q.fail = False
        with patch.object(state, "copy_disk", side_effect=OSError(errno.ENOSPC, "full")):
            await self.run_job("save", "state_space")
        self.assertEqual(self.q.status, "running")
        with patch.object(state, "exchange_directories", side_effect=OSError(errno.EIO, "error")):
            await self.run_job("save", "state_io")
        self.assertEqual(self.slot.info(), first)
        self.assertFalse(self.slot.writing.exists())

    async def test_interrupted_source_only_keeps_recovery_marker(self):
        await self.run_job("save")
        original = self.slot.info()
        with patch.object(self.q, "cont", side_effect=QMPError("disconnected")):
            await self.run_job("save", "state_paused")
        self.assertTrue(self.slot.source.exists())
        self.assertFalse((self.slot.writing / "memory").exists())
        self.assertEqual(self.slot.info(), original)
        await state.continue_guest(self.q)
        self.assertEqual(self.q.status, "running")
        self.slot.before_boot()
        self.assertFalse(self.slot.writing.exists())
        self.assertEqual(self.slot.info(), original)

    async def test_backup_error_before_swap_preserves_old_and_new_disks(self):
        await self.stopped()
        original = self.slot.info()
        with patch.object(self.app.checkpoints, "create", side_effect=OSError(errno.ENOSPC, "full")):
            await self.run_job("restore", "state_space")
        self.assertEqual(self.m.disk.read_bytes()[:5], b"newer")
        self.assertEqual(self.slot.info(), original)
        self.assertFalse(self.slot.pending.exists())

    async def test_interrupted_save_and_stale_confirmation(self):
        await self.run_job("save")
        old = self.slot.info()["created"]
        self.slot.writing.mkdir()
        (self.slot.writing / "memory").write_bytes(b"partial")
        self.assertEqual(self.slot.info()["created"], old)
        await self.run_job("save")
        stale = state.start_job(self.app, self.m.id, self.sup.session, old, "delete")
        await stale.done.wait()
        self.assertEqual(stale.state, "failed")
        self.assertTrue(self.slot.saved.is_dir())

    async def test_incompatible_settings_or_corruption_leave_guest_running(self):
        await self.run_job("save")
        self.sup.ensure_stopped_clean = AsyncMock()
        self.app.settings.applied["machine.quadra_ram_mb"] = 64
        await self.run_job("restore", "state_incompatible")
        self.app.settings.applied["machine.quadra_ram_mb"] = 128
        for name in state.FILES:
            with self.subTest(name=name):
                path = self.slot.saved / name
                data = path.read_bytes()
                path.write_bytes(b"x" + data[1:])
                await self.run_job("restore", "state_corrupt")
                path.write_bytes(data)
        self.sup.ensure_stopped_clean.assert_not_awaited()

    async def test_old_emulator_and_live_disc_rejected_before_shutdown(self):
        await self.run_job("save")
        self.sup.ensure_stopped_clean = AsyncMock()
        self.q.extra = True
        await self.run_job("restore", "state_incompatible")
        self.q.extra = False
        atomic_write_json(self.manifest, dict(read_json(self.manifest), features=[]))
        await self.run_job("restore", "state_incompatible")
        await self.run_job("save", "state_incompatible")
        self.assertEqual(self.q.calls.count("stop"), 1)
        self.sup.ensure_stopped_clean.assert_not_awaited()

    async def test_busy_mac_does_not_force_shutdown(self):
        await self.run_job("save")
        self.sup.ensure_stopped_clean = AsyncMock(side_effect=JobFailed("Busy", code="guest_busy"))
        await self.run_job("restore", "guest_busy")
        self.assertEqual(self.app.checkpoints.list(self.m.id), [])
        self.assertFalse(self.slot.swap.exists())

    async def test_incoming_error_rolls_back_disk_pair(self):
        await self.stopped()
        self.q.fail = True
        self.q.status = "inmigrate"

        async def launch(reason, resume):
            await resume.load(self.q)

        self.sup._start_locked = launch
        await self.run_job("restore", "state_failed")
        self.assertEqual(self.m.disk.read_bytes()[:5], b"newer")
        self.assertEqual(self.m.pram.read_bytes(), b"n" * 256)
        self.assertTrue(self.m.state()["clean"])
        self.assertEqual(self.q.calls.count("migrate-incoming"), 1)
        self.assertNotIn("cont", self.q.calls[self.q.calls.index("migrate-incoming"):])
        self.assertFalse(self.slot.pending.exists())

    async def test_interrupted_exchange_is_recovered_once(self):
        await self.stopped()
        self.slot.stage()
        await state.copy_disk(self.slot.saved / "disk.img", self.slot.swap / "disk.img")
        self.slot.install()
        self.assertFalse(self.m.state()["clean"])
        for _ in range(2):
            state.Slot(self.app, self.m).recover()
            self.assertEqual(self.m.disk.read_bytes()[:5], b"newer")
            self.assertEqual(self.m.pram.read_bytes(), b"n" * 256)

    async def test_reject_live_media_and_low_space_before_pausing(self):
        self.q.extra = True
        await self.run_job("save", "state_incompatible")
        self.q.extra = False
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=1)):
            await self.run_job("save", "state_space")
        self.assertFalse(self.q.calls)

    async def test_reject_unqualified_devices_package_and_links(self):
        for pair in (["-fsdev", "share"], ["-device", "voodoo2"], ["-device", "rb-wifi-pci"],
                     ["-device", "usb-host"], ["-drive", "extra"], ["-device", "nubus-qfb"]):
            with self.assertRaises(JobFailed):
                state.profile(self.m, self.argv + pair, self.pkg)
        await self.run_job("save")
        self.slot.verify(self.slot.info())
        with self.assertRaises(JobFailed):
            self.slot.launch(self.m, self.argv, {})
        path = self.slot.saved / "memory"
        path.unlink()
        path.symlink_to(self.m.pram)
        await self.run_job("restore", "state_incompatible")

    async def test_lock_and_stale_session(self):
        job = self.start("save")
        with self.assertRaises(Busy):
            self.app.lifecycle_job("force-stop")
        self.sup.session = "different"
        await job.done.wait()
        self.assertEqual(job.state, "failed")
        self.assertFalse(self.q.calls)

    async def test_cancel_pending_migration_before_cont(self):
        self.q.transfer, self.q.status = "active", "paused"
        await state.continue_guest(self.q)
        self.assertLess(self.q.calls.index("migrate_cancel"), self.q.calls.index("cont"))

    async def test_panel_confirms_replace_restore_and_delete(self):
        panel = self.app.panel
        screen = SaveStates(panel, self.m)
        self.assertTrue(find_item(screen.doc(), "restore")["disabled"])
        await self.run_job("save")
        panel.show = AsyncMock()
        for action in ("save", "restore", "delete"):
            screen = SaveStates(panel, self.m)
            await screen.action(action, {})
            self.assertEqual(screen.doc()["id"], "confirm-state")
            self.assertTrue(find_item(screen.doc(), "cancel")["default"])
            await screen.action("cancel", {})
            self.assertFalse(self.app.jobs.active())
        self.app.settings.applied["share.enabled"] = True
        self.assertTrue(find_item(screen.doc(), "save")["disabled"])
        self.assertTrue(find_item(screen.doc(), "share"))
