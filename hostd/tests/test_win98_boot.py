"""Boot timeout is specific to a live, hardware-virtualized Windows 98 launch."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import helpers
from retroboot.supervisor import Supervisor, STARTING, RUNNING, WIN98_KVM_TIMEOUT


class Win98BootTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sup = object.__new__(Supervisor)
        self.sup.machine = SimpleNamespace(guest_os="win98")
        self.sup.state = STARTING
        self.sup.session = "now"
        self.sup.content_seen = False
        self.sup.content_deadline = 21.0
        self.sup._arm_content_timer = Mock()
        self.sup.log = Mock()
        self.q = SimpleNamespace(execute=AsyncMock(return_value={"enabled": True}))

    async def test_translated_history_does_not_cut_short_kvm(self):
        await self.sup._win98_boot_timer("now", self.q)
        self.q.execute.assert_awaited_once_with("query-kvm", timeout=1.0)
        self.assertEqual(self.sup.content_deadline, WIN98_KVM_TIMEOUT)
        self.sup._arm_content_timer.assert_called_once()
        await self.sup._win98_boot_timer("now", self.q)
        self.sup._arm_content_timer.assert_called_once()

    async def test_no_extension_for_fallback_disconnected_or_other_guest(self):
        self.q.execute.return_value = {"present": True, "enabled": False}
        await self.sup._win98_boot_timer("now", self.q)
        self.q.execute.side_effect = OSError()
        await self.sup._win98_boot_timer("now", self.q)
        self.sup.machine.guest_os = "win95"
        await self.sup._win98_boot_timer("now", self.q)
        self.assertEqual(self.q.execute.await_count, 2)
        self.sup._arm_content_timer.assert_not_called()

    async def test_old_or_completed_sessions_and_longer_deadlines(self):
        await self.sup._win98_boot_timer("old", self.q)
        self.sup.content_seen = True
        await self.sup._win98_boot_timer("now", self.q)
        self.sup.content_seen = False
        self.sup.content_deadline = 240
        await self.sup._win98_boot_timer("now", self.q)
        self.sup.state = RUNNING
        await self.sup._win98_boot_timer("now", self.q)
        self.sup._arm_content_timer.assert_not_called()

    async def test_kvm_timeout_retries_once_in_compatibility_on_same_disk(self):
        s = self.sup
        s.machine.id = "disk"
        s.app = SimpleNamespace(diagnostics=SimpleNamespace(capture_evidence=AsyncMock(return_value="proof")),
                                startup=Mock())
        s.handle = SimpleNamespace(stop=AsyncMock())
        s.attempts = 1
        await s._win98_boot_timer("now", self.q)
        await s._content_timeout("now")
        self.assertEqual(s.intent, "retry")
        s.handle.stop.assert_awaited_once()
        spec = dict(session="next", machine="disk", guest_os="win98", winpc_accel="kvm")
        self.assertTrue(s._win98_retry_spec("retry", spec))
        self.assertEqual(spec["winpc_accel"], "tcg")
        self.assertFalse(s._win98_retry_spec("retry", spec))
        for reason, other in (("retry", dict(machine="other")), ("user", {}), ("retry", dict(guest_os="win95"))):
            s._win98_retry = ("now", "disk")
            candidate = {**spec, "winpc_accel": "auto", **other}
            self.assertFalse(s._win98_retry_spec(reason, candidate))
            self.assertEqual(candidate["winpc_accel"], "auto")
        s.attempts = 2
        await s._content_timeout("now")
        self.assertEqual(s.intent, "failed")
        self.assertIsNone(s._win98_retry)
