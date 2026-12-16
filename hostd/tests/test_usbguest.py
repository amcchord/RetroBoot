"""No test opens a real USB node or changes any host driver."""
import array
import asyncio
from collections import Counter
from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
import socket
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import pytest

from retroboot import usbdevices as usb
from retroboot.machines import Machine, family_fields, validate_machine_settings
from retroboot.panel.usb import UsbDevices, ConfirmUSB
from retroboot.qmp import QMPClient, QMPError
from retroboot.usbguest import GuestUSB, PREFIX, profile


def test_entire_catalog():
    catalog = Path(__file__).parent / "data/retroboot-public.json"
    seen = Counter()
    for item in json.loads(catalog.read_text())["machines"]:
        m = Machine(item["id"], Path("."), {**family_fields(item), "os_version": item["osVersion"]})
        bus, note = profile(m)
        assert note
        seen[bus] += 1
        if m.optional_usb:
            assert bus == "direct-usb.0"
            assert validate_machine_settings(m, {"usb_controller": True})["usb_controller"]
            with pytest.raises(ValueError):
                validate_machine_settings(m, {"usb_controller": 1})
        else:
            with pytest.raises(ValueError):
                validate_machine_settings(m, {"usb_controller": False})
    assert seen == {None: 20, "direct-usb.0": 4, "usb-bus.0": 7, "osx-usb.0": 4}
    assert profile(Machine("p", Path("."), {"family": "pippin"}))[0] is None
    for osx in ("macosx-10.4", "macosx-10.5"):
        assert profile(Machine("g", Path("."), {"family": "powermac-g5", "guest_os": osx}))[0] == "usb-bus.2"


@pytest.fixture
def port(tmp_path, monkeypatch):
    root = tmp_path / "usb" / "3-1.2"
    root.mkdir(parents=True)
    for key, value in dict(authorized=1, bNumConfigurations=1, bNumInterfaces=1, busnum=3,
                           devnum=4, idVendor="0123", idProduct="4567", product="Test").items():
        (root / key).write_text(str(value))
    interface = root / "3-1.2:1.0"
    interface.mkdir()
    (interface / "bInterfaceClass").write_text("ff")
    for d in ("proc", "block", "bus/003"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "bus/003/004").touch()
    for attr in ("USB", "BLOCK", "BUS", "PROC"):
        monkeypatch.setattr(usb, attr, tmp_path / attr.lower())
    return interface


def test_enumeration_identity_and_stale_node(port):
    d, = usb.scan("a")
    assert d.reason == ""
    assert usb.scan("b")[0].token != d.token
    with pytest.raises(usb.UsbError):
        d.open()  # regular file
    d.node.rename(d.node.with_suffix(".old"))
    d.node.touch()
    assert usb.scan("a")[0].token != d.token
    d.node.unlink()
    assert usb.scan("a") == []


@pytest.mark.parametrize("kind", ["09", "03", "02", "e0", "01"])
def test_hub_input_network_bluetooth_and_audio(port, kind):
    (port / "bInterfaceClass").write_text(kind)
    (port / "bInterfaceProtocol").write_text("01")
    assert usb.scan("s")[0].reason
    (port.parent / "bNumInterfaces").write_text("2")
    interface = port.parent / "3-1.2:1.1"
    interface.mkdir()
    (interface / "bInterfaceClass").write_text("ff")
    assert usb.scan("s")[0].reason


def test_vendor_input_and_userspace_claims_are_reserved(port):
    (port / "input").mkdir()
    assert "recovery" in usb.scan("s")[0].reason
    (port / "input").rmdir()
    fd = usb.PROC / "141" / "fd" / "5"
    fd.parent.mkdir(parents=True)
    fd.symlink_to(usb.scan("s")[0].node)
    assert usb.scan("s")[0].reason == usb.BUSY
    fd.unlink()
    assert not usb.scan("s")[0].reason


def test_storage_whole_device_or_nothing(port, monkeypatch):
    (port / "bInterfaceClass").write_text("08")
    driver = usb.USB / "usb-storage"
    driver.mkdir()
    (port / "driver").symlink_to(driver)
    disk = port / "block/sda"
    (disk / "device").mkdir(parents=True)
    (disk / "device/type").write_text("0")
    (disk / "holders").mkdir()
    (usb.BLOCK / "sda").symlink_to(disk)
    part = disk / "sda2"
    (part / "holders").mkdir(parents=True)
    (part / "partition").touch()
    (usb.BLOCK / "sda2").symlink_to(part)
    child = dict(name="sda2", type="part", label="", partlabel="", fstype="vfat", mountpoints=[None])
    data = {"blockdevices": [dict(child, name="sda", type="disk", children=[child])]}
    monkeypatch.setattr(usb.subprocess, "run", lambda *a, **k: NS(stdout=json.dumps(data)))
    assert not usb.scan("s")[0].reason
    for key, value in [("label", "RBDATA"), ("partlabel", "rbroot_a"), ("mountpoints", ["/"]),
                       ("mountpoints", ["/mnt/Share"]), ("fstype", "swap"), ("type", "crypt")]:
        before = child[key]
        child[key] = value
        assert usb.scan("s")[0].reason
        child[key] = before
    (disk / "holders/dm-0").touch()
    assert usb.scan("s")[0].reason
    (disk / "holders/dm-0").unlink()
    del child["mountpoints"]
    assert usb.scan("s")[0].reason


class QMP:
    connected = True

    def __init__(self):
        self.devices = set()
        self.calls = []
        self.fail = False

    async def execute(self, command, args, **kwargs):
        self.calls.append((command, args))
        if command == "query-fdsets":
            return []
        if command == "qom-list":
            return [{"name": n, "type": "child<usb-host>"} for n in self.devices]
        if command == "device-list-properties":
            return [{"name": "hostdevice"}]
        if command == "add-fd":
            self.opaque = args["opaque"]
            os.fstat(kwargs["fd"])
            return {"fdset-id": 42, "fd": 5}
        if command == "device_add":
            if self.fail:
                raise QMPError("no port")
            assert args == {"driver": "usb-host", "id": self.opaque,
                            "bus": "usb-bus.0", "hostdevice": "/dev/fdset/42"}
            self.devices.add(args["id"])
        if command == "device_del":
            self.devices.remove(args["id"])


class GuestUSBTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        device = usb.Device("a" * 32, "Test", "1-2", Path("/no/usb"), 1, False, "", ())
        self.enterContext(patch.object(usb.Device, "open", lambda self: os.open(os.devnull, os.O_RDWR)))
        items = [device]
        self.enterContext(patch.object(usb, "scan", lambda *a, **kw: items[:]))
        sup = NS(qmp=QMP(), machine=Machine("mac", Path("."), {}), session="x", intent=None,
                 state="running", active=True)
        app = NS(supervisor=sup, mode="normal", stopping=False, cfg=NS(allow_network_tools=True),
                 usbshare=NS(ownership_lock=asyncio.Lock()))
        app.guest_usb = GuestUSB(app)
        self.fixture = app, items

    async def test_explicit_session_and_adoption(self):
        app, items = self.fixture
        ctl, q, token = app.guest_usb, app.supervisor.qmp, items[0].token
        assert not (await ctl.status())["devices"][0]["attached"]
        assert not q.devices
        await ctl.change(token)
        assert (await GuestUSB(app).status())["devices"][0]["attached"]
        for kwargs in ({}, {"release": True}, {"release": True, "ejected": "yes"}):
            with pytest.raises(usb.UsbError):
                await ctl.change(token, **kwargs)
        await ctl.change(token, release=True, ejected=True)
        assert not q.devices
        q.fail = True
        with pytest.raises(usb.UsbError):
            await ctl.change(token)
        assert q.calls[-1] == ("remove-fd", {"fdset-id": 42, "fd": 5})

    async def test_unplug_reconnect_no_recapture(self):
        app, items = self.fixture
        ctl, q, token = app.guest_usb, app.supervisor.qmp, items[0].token
        await ctl.change(token)
        items[0] = replace(items[0], token="b" * 32)
        watch = asyncio.create_task(ctl.watch(q, "x"))
        try:
            for _ in range(100):
                if not q.devices:
                    break
                await asyncio.sleep(.01)
            assert not q.devices
            with pytest.raises(usb.UsbError):
                await ctl.change(token)
            await ctl.change(items[0].token)
            app.supervisor.qmp = QMP()
            app.supervisor.session = "new"
            assert not (await ctl.status())["devices"][0]["attached"]
        finally:
            watch.cancel()
            await asyncio.gather(watch, return_exceptions=True)

    async def test_stale_blocked_and_recovery(self):
        app, items = self.fixture
        ctl, token = app.guest_usb, items[0].token
        for bad in ("", None, "0123:4567", "/dev/bus/usb/001/002", "f" * 32):
            with pytest.raises(usb.UsbError):
                await ctl.change(bad)
        items[0] = replace(items[0], reason=usb.BUSY)
        with pytest.raises(usb.UsbError):
            await ctl.change(token)
        items[0] = replace(items[0], reason="")
        app.mode = "recovery"
        with pytest.raises(usb.UsbError):
            await ctl.change(token)
        assert all(name != "add-fd" for name, _ in app.supervisor.qmp.calls)

    async def test_panel_needs_selection_and_confirmation(self):
        app, items = self.fixture
        panel = NS(app=app, show=AsyncMock(), refresh=AsyncMock())
        screen = UsbDevices(panel, AsyncMock())
        await screen.load()
        assert screen.selected is None
        assert screen.doc()["title"] == "Direct USB"
        await screen.change("device", items[0].token)
        for action in ("attach", "release"):
            await screen.action(action, {})
            dialog = panel.show.call_args.args[0]
            assert isinstance(dialog, ConfirmUSB)
            assert bool(app.supervisor.qmp.devices) == (action == "release")
            await dialog.action("confirm", {})
            assert bool(app.supervisor.qmp.devices) == (action == "attach")

    async def test_optional_controller_uses_saved_setting_and_running_hardware(self):
        app, items = self.fixture
        ctl = app.guest_usb
        launch = Machine("pc", Path("."), {"family": "winpc", "guest_os": "win95"})
        saved = Machine("pc", Path("."), {**launch.meta, "settings": {"usb_controller": True}})
        app.supervisor.machine = launch
        app.machines = {"pc": saved}
        s = await ctl.status()
        assert s["controller"] and "Restart" in s["reason"] and not s["devices"]
        with pytest.raises(usb.UsbError):
            await ctl.change(items[0].token)
        app.supervisor.qmp.devices.add("direct-usb")
        assert (await ctl.status())["devices"]
        saved.meta["settings"]["usb_controller"] = False
        s = await ctl.status()
        assert not s["controller"] and s["devices"]  # still present until restart

    async def test_recover_only_our_interrupted_transfers_on_adoption(self):
        app, items = self.fixture
        q = app.supervisor.qmp
        execute = q.execute

        async def query(command, args, **kwargs):
            if command == "query-fdsets":
                return [{"fdset-id": 2, "fds": [{"fd": 1, "opaque": "other"},
                                                 {"fd": 2, "opaque": PREFIX + items[0].token},
                                                 {"fd": 3, "opaque": PREFIX + "other"}]}]
            if command == "qom-list":
                app.supervisor.session = "finished"
            return await execute(command, args, **kwargs)

        q.execute = query
        task = asyncio.create_task(app.guest_usb.watch(q, "x"))
        try:
            await asyncio.sleep(0)
            assert [a for op, a in q.calls if op == "remove-fd"] == [{"fdset-id": 2, "fd": 2}]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class DescriptorTests(IsolatedAsyncioTestCase):
    async def test_qmp_passes_one_open_file_only_with_add_fd(self):
        client = QMPClient("unused")
        local, remote = socket.socketpair()
        self.addCleanup(remote.close)
        remote.settimeout(3)
        client.reader, client.writer = await asyncio.open_unix_connection(sock=local)
        client._task = asyncio.create_task(client._read_loop())
        self.addAsyncCleanup(client.close)
        with open(os.devnull, "rb") as source:
            with self.assertRaises(QMPError):
                await client.execute("query-status", fd=source.fileno())
            request = asyncio.create_task(client.execute("add-fd", fd=source.fileno()))
            desc = array.array("i")
            packet, ancillary, _, _ = await asyncio.to_thread(
                remote.recvmsg, 4096, socket.CMSG_SPACE(desc.itemsize))
            (level, kind, data), = ancillary
            self.assertEqual((level, kind), (socket.SOL_SOCKET, socket.SCM_RIGHTS))
            desc.frombytes(data)
            fd, = desc
            self.addCleanup(os.close, fd)
            self.assertNotEqual(fd, source.fileno())
            self.assertEqual(os.fstat(fd).st_rdev, os.fstat(source.fileno()).st_rdev)
            msg = json.loads(packet)
            self.assertEqual(msg["execute"], "add-fd")
            remote.sendall((json.dumps({"id": msg["id"], "return": {"fd": 17}}) + "\n").encode())
            self.assertEqual(await request, {"fd": 17})
            self.assertFalse(client._pending)
