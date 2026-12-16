"""Session-only QMP USB hotplug. Never install a USB matching filter."""
from __future__ import annotations

import asyncio
import contextlib
import os
import re

from . import usbdevices
from .machines import POWERMAC
from .qmp import QMPError
from .usbdevices import UsbError

PREFIX = "rb-usb-"
IDENTITY = re.compile(r"[0-9a-f]{32}")
CHANGED = "The device or running system changed. Refresh and select it again."


def profile(machine) -> tuple[str | None, str]:
    """The bus names are part of the launch contract, never client input."""
    if not machine:
        return None, "Start a system to use direct USB."
    if machine.pippin:
        return None, "Pippin has no USB controller. Use Controller Mapping for AppleJack input."
    if machine.compact68k or machine.quadra:
        return None, "This 68k Mac has no USB controller or guest USB driver."
    if machine.oldworld:
        if not machine.optional_usb:
            return None, "This Power Mac 7500 system lacks USB card support. Mac OS 8.6 is required."
        return "direct-usb.0", "Mac OS 8.6 needs USB Adapter Card Support and a device driver (OHCI)."
    if machine.winpc:
        if machine.guest_os == "win95":
            return "direct-usb.0", "Windows 95 needs the OSR2 USB Supplement and a device driver (UHCI)."
        if machine.guest_os == "win98":
            return "usb-bus.0", "Windows 98 SE uses UHCI. Drives usually need a separate Windows 98 driver."
        return None, "Windows 3.11 has no USB controller or native USB stack."
    if machine.g5:
        return "usb-bus.2", "Power Mac G5 uses EHCI with OHCI companions. Check the Mac OS X driver."
    if machine.family == POWERMAC:
        if machine.osx:
            return "osx-usb.0", "Mac OS X uses OHCI. The device must work at USB 1.1 speed."
        return "usb-bus.0", "This Mac needs the USB extensions and a compatible USB 1.1 device driver (OHCI)."
    return None, "This system does not support direct USB."


async def _attached(qmp) -> set[str]:
    rows = await qmp.execute("qom-list", {"path": "/machine/peripheral"}, timeout=4)
    return {r["name"][len(PREFIX):] for r in rows
            if r["type"] == "child<usb-host>" and r["name"].startswith(PREFIX)
            and IDENTITY.fullmatch(r["name"][len(PREFIX):])}


async def _remove(qmp, token):
    await qmp.execute("device_del", {"id": PREFIX + token}, timeout=5)
    # device_del acknowledges the request before unrealize may have finished.
    for _ in range(20):
        if token not in await _attached(qmp):
            return
        await asyncio.sleep(.1)
    raise UsbError("Release is still pending. Refresh before unplugging.")


async def _add(qmp, device, bus):
    # hostd is privileged, the guest emulator is not. Transfer only the
    # verified open file, never USB bus access, a pathname or a VID/PID rule.
    with contextlib.ExitStack() as handles:
        for disk in device.disks:
            block = os.open("/dev/" + disk, os.O_RDONLY | os.O_EXCL | os.O_NOFOLLOW)
            handles.callback(os.close, block)
        fd = device.open()
        handles.callback(os.close, fd)
        name = PREFIX + device.token
        info = await qmp.execute("add-fd", {"opaque": name}, fd=fd, timeout=5)
        try:
            await qmp.execute("device_add", {
                "driver": "usb-host", "id": name, "bus": bus,
                "hostdevice": f"/dev/fdset/{info['fdset-id']}",
            }, timeout=10)
        finally:
            await qmp.execute("remove-fd", {"fdset-id": info["fdset-id"], "fd": info["fd"]}, timeout=5)
        if device.token not in await _attached(qmp):
            raise UsbError("The device disconnected. Refresh and select it again.")


class GuestUSB:
    def __init__(self, app):
        self.app = app
        # One owner at a time, including during Share's scan/mount window.
        self.lock = app.usbshare.ownership_lock
        self._changed = asyncio.Event()

    def _target(self):
        sup = self.app.supervisor
        machine = sup.machine if sup.active else sup.active_machine()
        bus, note = profile(machine)
        ready = (self.app.mode == "normal" and self.app.cfg.allow_network_tools
                 and sup.state == "running" and not self.app.stopping and not sup.intent
                 and sup.qmp and sup.qmp.connected and sup.session)
        return machine, bus, note, sup.qmp if ready else None, sup.session

    async def status(self):
        async with self.lock:
            machine, bus, note, q, session = self._target()
            result = {"machine": machine.id if machine else None, "name": machine.name if machine else "",
                      "note": note, "devices": [], "reason": ""}
            if not bus:
                return result
            if machine.optional_usb:
                # The supervisor keeps the launch snapshot until reboot.
                saved = self.app.machines.get(machine.id)
                result["controller"] = bool(saved and saved.settings().get("usb_controller") is True)
            if not q:
                result["reason"] = "Start the system and wait for its desktop."
                return result
            try:
                if machine.optional_usb and not await self._controller(q):
                    result["reason"] = ("Restart the guest to use the USB controller." if result["controller"]
                                        else "Enable the USB controller and restart the guest.")
                    return result
                props = await q.execute("device-list-properties", {"typename": "usb-host"}, timeout=4)
                if not any(p["name"] == "hostdevice" for p in props):
                    raise QMPError("Missing USB backend")
                attached = await _attached(q)
                devices = await asyncio.to_thread(usbdevices.scan, session)
            except (QMPError, OSError):
                result["reason"] = "Direct USB is unavailable in this emulator build or session."
                return result
            for d in devices:
                owned = d.token in attached
                result["devices"].append({"id": d.token, "name": d.name, "attached": owned,
                                          "reason": "" if owned else d.reason})
            if not devices:
                result["reason"] = "No USB devices connected."
            return result

    async def _controller(self, q):
        rows = await q.execute("qom-list", {"path": "/machine/peripheral"}, timeout=4)
        return any(row["name"] == "direct-usb" for row in rows)

    async def change(self, token, *, release=False, ejected=False):
        if not isinstance(token, str) or not IDENTITY.fullmatch(token):
            raise UsbError("Select one USB device.")
        async with self.lock:
            machine, bus, _, q, session = self._target()
            if not bus or not q:
                raise UsbError(CHANGED)
            try:
                attached = await _attached(q)
                if release:
                    if token not in attached:
                        raise UsbError(CHANGED)
                    if ejected is not True:
                        raise UsbError("Stop using the device and eject its volumes in the guest first.")
                    await _remove(q, token)
                    return
                if token in attached:
                    raise UsbError("Already attached to this system.")
                if machine.optional_usb and not await self._controller(q):
                    raise UsbError("Enable the USB controller and restart the guest.")
                devices = await asyncio.to_thread(usbdevices.scan, session)
                device = next((d for d in devices if d.token == token), None)
                if not device or self._target()[3:] != (q, session):
                    raise UsbError(CHANGED)
                if device.reason:
                    raise UsbError(device.reason)
                self._changed.set()
                await _add(q, device, bus)
            except (OSError, QMPError) as exc:
                raise UsbError("USB change failed. Check the device, guest controller and free ports, then refresh.") from exc

    async def watch(self, q, session):
        """Reap unplugged devices, including after adoption of a running guest."""
        if not self.app.cfg.allow_network_tools or not profile(self.app.supervisor.machine)[0]:
            return
        while q.connected and self.app.supervisor.session == session:
            try:
                async with self.lock:
                    self._changed.clear()
                    # On adoption or interrupted add-fd, the monitor may
                    # still hold our staging descriptor. The device has its
                    # own duplicate. Never close other services' fdsets.
                    sets = await q.execute("query-fdsets", {}, timeout=4)
                    for group in sets:
                        for entry in group["fds"]:
                            tag = entry.get("opaque", "")
                            if tag.startswith(PREFIX) and IDENTITY.fullmatch(tag[len(PREFIX):]):
                                await q.execute("remove-fd", {"fdset-id": group["fdset-id"], "fd": entry["fd"]})
                    attached = await _attached(q)
                    if attached:
                        devices = await asyncio.to_thread(usbdevices.scan, session, inventory_only=True)
                        for token in attached - {d.token for d in devices}:
                            await _remove(q, token)
                if not attached:
                    # No recurring USB work for users who never attach.
                    await self._changed.wait()
                    continue
            except (OSError, QMPError, UsbError):
                pass
            await asyncio.sleep(2)
