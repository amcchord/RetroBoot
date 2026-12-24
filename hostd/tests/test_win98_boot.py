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
