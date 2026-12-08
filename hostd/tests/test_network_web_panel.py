"""Unit tests for VM NAT-only detection and NetworkWeb/NetworkStep panel hints."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
import unittest

from retroboot import schema
from retroboot.panel.controller import NetworkWeb, Panel, VM_NAT_NOTE, is_vm_nat_only
from retroboot.panel.installer import InstallerPanel, NetworkStep


def _walk_texts(node) -> list[str]:
    out: list[str] = []
    if isinstance(node, dict):
        for key in ("text", "label", "title", "message", "detail"):
            val = node.get(key)
            if isinstance(val, str):
                out.append(val)
        for val in node.values():
            out.extend(_walk_texts(val))
    elif isinstance(node, list):
        for item in node:
            out.extend(_walk_texts(item))
    return out


class _FakeNetworkPanelApp:
    def __init__(self, primary: str | None, addresses: list[str], model: str | None, left: float = 300.0):
        self.loop = asyncio.get_running_loop()
        defaults = schema.defaults()
        self.settings = SimpleNamespace(desired=dict(defaults), applied=dict(defaults))
        self.platform = SimpleNamespace(model=model, is_zero2w=False)
        self.addrs = list(addresses)
        self.primary = primary
        self.left = left
        self.network = SimpleNamespace(
            all_addresses=self._all_addresses,
            primary_address=self._primary_address,
            wifi_hardware=self._wifi_hardware,
        )
        self.web = SimpleNamespace(
            url_for=lambda host: f"https://{host}/" if host else None,
            fingerprint=":".join(f"{i:02X}" for i in range(32)),
        )
        self.mdns = SimpleNamespace(display_name=lambda host: f"{host}.local")
        self.pairing = SimpleNamespace(
            current_code=lambda regenerate=False: ("246810", self.left),
            devices=lambda: [],
        )
        self.webproxy = SimpleNamespace(available=lambda: False)
        self.supervisor = SimpleNamespace(state="stopped", active=False, paused=False, content_seen=False)
        self.presenter = SimpleNamespace(try_request=self._try_request)

    async def _all_addresses(self):
        return list(self.addrs)

    async def _primary_address(self):
        return self.primary

    async def _wifi_hardware(self):
        return None

    async def _try_request(self, *args, **kwargs):
        return {"ok": True}

    def capabilities(self):
        return {"wifi": False}


class TestIsVmNatOnly(unittest.TestCase):
    def test_virtualbox_nat_only(self):
        self.assertTrue(is_vm_nat_only("10.0.2.15", ["10.0.2.15"], "innotek GmbH VirtualBox"))

    def test_qemu_nat_only(self):
        self.assertTrue(is_vm_nat_only("10.0.2.15", ["10.0.2.15"], "QEMU Standard PC (Q35 + ICH9, 2009)"))

    def test_missing_dmi_nat_only(self):
        self.assertTrue(is_vm_nat_only("10.0.2.15", ["10.0.2.15"], None))
        self.assertTrue(is_vm_nat_only("10.0.2.15", None, ""))

    def test_dual_nic_vm_is_false(self):
        self.assertFalse(
            is_vm_nat_only("10.0.2.15", ["10.0.2.15", "192.168.56.101"], "innotek GmbH VirtualBox")
        )

    def test_physical_pc_dmi_is_false(self):
        self.assertFalse(is_vm_nat_only("10.0.2.15", ["10.0.2.15"], "Dell XPS"))

    def test_normal_lan_ip_is_false(self):
        self.assertFalse(is_vm_nat_only("192.168.1.40", ["192.168.1.40"], "innotek GmbH VirtualBox"))
        self.assertFalse(is_vm_nat_only("192.168.1.40", ["192.168.1.40"], None))


class TestNetworkWebAndStepDocs(unittest.IsolatedAsyncioTestCase):
    async def test_network_web_shows_nat_hint_for_virtualbox(self):
        app = _FakeNetworkPanelApp("10.0.2.15", ["10.0.2.15"], "innotek GmbH VirtualBox", left=300)
        nw = NetworkWeb(Panel(app))
        await nw._load()
        texts = "\n".join(_walk_texts(nw.doc()))
        self.assertIn(VM_NAT_NOTE, texts)

    async def test_network_web_omits_nat_hint_for_lan_ip(self):
        app = _FakeNetworkPanelApp("192.168.1.40", ["192.168.1.40"], "innotek GmbH VirtualBox", left=300)
        nw = NetworkWeb(Panel(app))
        await nw._load()
        texts = "\n".join(_walk_texts(nw.doc()))
        self.assertNotIn(VM_NAT_NOTE, texts)
        self.assertNotIn("Virtual machine NAT", texts)

    async def test_network_step_shows_nat_hint_for_virtualbox(self):
        app = _FakeNetworkPanelApp("10.0.2.15", ["10.0.2.15"], "innotek GmbH VirtualBox")
        ns = NetworkStep(InstallerPanel(app))
        await ns._load()
        texts = "\n".join(_walk_texts(ns.doc()))
        self.assertIn(VM_NAT_NOTE, texts)

    async def test_network_step_omits_nat_hint_for_lan_ip(self):
        app = _FakeNetworkPanelApp("192.168.1.40", ["192.168.1.40"], "innotek GmbH VirtualBox")
        ns = NetworkStep(InstallerPanel(app))
        await ns._load()
        texts = "\n".join(_walk_texts(ns.doc()))
        self.assertNotIn(VM_NAT_NOTE, texts)
        self.assertNotIn("Virtual machine NAT", texts)

    async def test_network_web_valid_for_singular_and_plural(self):
        app_one = _FakeNetworkPanelApp("192.168.1.40", ["192.168.1.40"], "Test PC", left=30)
        nw_one = NetworkWeb(Panel(app_one))
        await nw_one._load()
        texts_one = _walk_texts(nw_one.doc())
        self.assertIn("Valid for 1 more minute.", texts_one)
        self.assertNotIn("Valid for 1 more minutes.", texts_one)

        app_two = _FakeNetworkPanelApp("192.168.1.40", ["192.168.1.40"], "Test PC", left=120)
        nw_two = NetworkWeb(Panel(app_two))
        await nw_two._load()
        texts_two = _walk_texts(nw_two.doc())
        self.assertIn("Valid for 2 more minutes.", texts_two)


if __name__ == "__main__":
    unittest.main()
