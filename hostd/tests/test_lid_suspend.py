"""PC lid choices and suspend evidence. All power actions are mocked."""
import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

import helpers
from retroboot import platform, schema
from retroboot.laptop import Laptop
from retroboot.lidsleep import LidSleep
from test_laptop import FakeApp, make_battery, _w


class LidSuspend(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        self.root = root
        self.app = app = FakeApp(root, [])
        app.platform = platform.Platform()
        app.cfg.sysfs_path = str(root / "sys")
        app.cfg.lid_sleep_delay_s = 0
        _w(root / "sys/power/state", "freeze mem disk")
        _w(root / "proc/acpi/button/lid/LID0/state", "state: open")
        make_battery(root)
        app.laptop = self.lap = Laptop(app)
        self.lap._read_power()
        self.lap.physical_lid = Mock(return_value=False)
        app.cfg.root = "/"  # only after replacing all device access
        app.jobs = Mock()
        app.jobs.active.return_value = []
        app.supervisor.intent = None
        app.supervisor.power_pending = False
        app.supervisor.session = "test"
        app.stopping = False
        app.presenter.display = {"outputs": [{"internal": True}]}
        app.battery = Mock(asleep=False)
        app.battery.passthrough_active.return_value = False
        app.settings.applied.update({"system.lid_battery": "suspend", "system.lid_ac": "blank"})
        app.lidsleep = self.ls = LidSleep(app)
        self.ls.POLL_S = .001
        self.ls._counter = Mock(side_effect=[1, 2, 8700000])
        command = patch("retroboot.lidsleep.run", new_callable=AsyncMock)
        self.run_cmd = command.start()
        self.addCleanup(command.stop)
        self.run_cmd.return_value = (0, "", "")

    async def asyncTearDown(self):
        await self.ls.stop()

    async def close(self):
        await self.lap.on_lid(False)
        if self.ls.suspend_task:
            await self.ls.suspend_task

    async def test_confirmed_resume_with_panel_and_no_open_event(self):
        self.app.panel.visible = True
        self.lap.physical_lid.side_effect = [False, True]
        await self.close()
        self.run_cmd.assert_awaited_once_with(["systemctl", "--check-inhibitors=yes", "suspend"], timeout=15)
        self.assertTrue(self.lap.lid_open)
        self.assertEqual(self.app.requests[-1], ("display_power", {"output": "internal", "on": True}))
        self.assertEqual(self.ls.last["hardware_sleep_us"], 8700000)
        self.assertEqual(self.ls.last["outcome"], "lid_resume")

    async def test_ac_is_sampled_at_close(self):
        make_battery(self.root, ac=True, status="Charging")
        await self.close()
        self.assertEqual(self.ls.action, "blank")
        self.run_cmd.assert_not_awaited()
        await self.lap.on_lid(True)
        make_battery(self.root, ac=False)
        await self.close()
        self.run_cmd.assert_awaited_once()

    async def test_reopen_during_job_and_old_close_cannot_trigger(self):
        self.app.jobs.active.return_value = [object()]
        await self.lap.on_lid(False)
        await asyncio.sleep(.01)
        self.run_cmd.assert_not_awaited()
        await self.lap.on_lid(True)
        self.app.jobs.active.return_value = []
        await self.ls.suspend_task
        self.run_cmd.assert_not_awaited()
        await self.close()
        await self.close()
        self.run_cmd.assert_awaited_once()

    async def test_external_override(self):
        self.app.presenter.display["outputs"].append({"internal": False})
        await self.close()
        self.assertEqual(self.ls.last["reason"], "external display")
        self.run_cmd.assert_not_awaited()
        await self.lap.on_lid(True)
        self.app.settings.applied["system.lid_external"] = False
        await self.close()
        self.run_cmd.assert_awaited_once()

    async def test_spurious_close_critical_battery_and_dev(self):
        self.lap.physical_lid.return_value = True
        await self.close()
        await self.lap.on_lid(True)
        self.lap.physical_lid.return_value = False
        make_battery(self.root, pct=2)
        await self.close()
        self.assertEqual(self.ls.last["reason"], "low battery")
        await self.lap.on_lid(True)
        make_battery(self.root)
        self.app.cfg.dev = True
        await self.close()
        self.run_cmd.assert_not_awaited()

    async def test_refused_suspend(self):
        self.run_cmd.return_value = (1, "", "inhibited")
        await self.close()
        self.assertEqual(self.ls.last["outcome"], "lid_suspend_failed")
        self.run_cmd.assert_awaited_once()

    async def test_enqueued_is_not_resume(self):
        self.ls._counter = Mock(return_value=3)
        with patch("retroboot.lidsleep.mono", side_effect=[0, 13]):
            await self.close()
        self.assertEqual(self.ls.last["outcome"], "lid_suspend_failed")

    def test_capabilities(self):
        self.assertTrue(self.lap.can_suspend_on_lid())
        self.app.mode = "installer"
        self.assertFalse(self.lap.can_suspend_on_lid())
        self.app.mode = "normal"
        self.app.cfg.lid_action = "blank"
        self.assertFalse(self.lap.can_suspend_on_lid())
        self.app.cfg.lid_action = "auto"
        _w(self.root / "sys/power/state", "disk")
        self.assertFalse(self.lap.can_suspend_on_lid())

    def test_model_defaults_and_guest_choice(self):
        _w(self.root / "sys_vendor", "Microsoft Corporation")
        _w(self.root / "product_sku", "Surface_Laptop_3_1872")
        def defaults():
            p = platform.detect(self.root, self.root, self.root)
            return schema.defaults(p.setting_defaults)
        cfg = defaults()
        self.assertEqual([cfg[k] for k in schema.LID_POWER_KEYS], ["suspend", "suspend"])
        _w(self.root / "product_sku", "other")
        self.assertEqual(defaults()["system.lid_battery"], "blank")
        ctx = schema.ValidationContext(capabilities={"lid_suspend": True})
        for key in schema.LID_POWER_KEYS:
            with self.assertRaises(schema.ValidationError):
                schema.validate_changes(cfg, {key: "sleep"}, ctx)
        ctx.capabilities["lid_mac_sleep"] = True
        self.assertEqual(schema.validate_changes(cfg, {"system.lid_ac": "sleep"}, ctx)["system.lid_ac"], "sleep")
