"""Direct USB panel. Every action refers to the last displayed selection."""
from . import ui
from .controller import Screen
from ..usbdevices import UsbError


class UsbDevices(Screen):
    doc_id = "usb-devices"

    def __init__(self, panel, back):
        super().__init__(panel)
        self.back = back
        self.state = {}
        self.selected = None
        self.notice = ""

    async def load(self):
        self.state = await self.app.guest_usb.status()
        if not self._selection():
            self.selected = None
        await self.panel.show(self)

    def _selection(self):
        return next((d for d in self.state["devices"] if d["id"] == self.selected), None)

    def doc(self):
        s = self.state
        items = [ui.text(s["name"] or "Direct USB"), ui.text(s["note"], "small")]
        if "controller" in s:
            title = "Disable Controller" if s["controller"] else "Enable Controller"
            items.append(ui.buttons(ui.btn("controller", title, align="left")))
            items.append(ui.text("Controller changes take effect after a guest restart.", "small"))
        if s["devices"]:
            items.append(ui.text("Attach gives this system exclusive access. Shared files and mapped input stay separate.", "small"))
            rows = [ui.row(d["id"], d["name"], "Attached" if d["attached"] else "Reserved" if d["reason"] else "Available",
                           "disk", checked=d["attached"]) for d in s["devices"]]
            items.append(ui.lst("device", rows, self.selected, rows=4))
        if s["reason"]:
            items.append(ui.text(s["reason"], "small"))
        if self.notice:
            items.append(ui.text(self.notice, "small"))
        d = self._selection()
        if d and d["reason"]:
            items.append(ui.text(d["reason"], "small"))
        items.append(ui.buttons(ui.btn("refresh", "Refresh", align="left"),
                                ui.btn("cancel", "Done", default=True),
                                ui.btn("release", "Release…", disabled=not d or not d["attached"]),
                                ui.btn("attach", "Attach…", disabled=not d or d["attached"] or bool(d["reason"]))))
        return ui.window(self.doc_id, "Direct USB", items, width=530)

    async def change(self, id, value):
        if id == "device":
            self.selected = value
            self.notice = ""
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        self.notice = ""
        if id == "controller" and "controller" in self.state:
            try:
                await self.app.update_machine_settings(
                    self.state["machine"], {"usb_controller": not self.state["controller"]}, origin="panel")
                self.notice = "Restart the guest to apply this change."
            except ValueError as exc:
                self.notice = str(exc)
        if id in ("attach", "release"):
            d = self._selection()
            if d and not d["reason"] and d["attached"] == (id == "release"):
                await self.panel.show(ConfirmUSB(self, d))
                return
        await self.load()


class ConfirmUSB(Screen):
    doc_id = "confirm-usb"

    def __init__(self, parent, device):
        super().__init__(parent.panel)
        self.parent = parent
        self.device = device

    def doc(self):
        release = self.device["attached"]
        verb = "Release" if release else "Attach"
        name = self.parent.state["name"]
        text = (f"Stop using this device and eject all its volumes in {name} before releasing it."
                if release else f"{name} will control this device and can change its contents. "
                "After disconnecting or restarting, select the device again.")
        return ui.alert(self.doc_id, "caution", f"{verb} {self.device['name']}?", text,
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("confirm", verb)))

    async def action(self, id, values):
        if id == "confirm":
            release = self.device["attached"]
            try:
                await self.app.guest_usb.change(self.device["id"], release=release, ejected=release)
                self.parent.notice = ("Released." if release else "Attached. Check for a driver in the guest.")
            except UsbError as exc:
                self.parent.notice = str(exc)
        await self.parent.load()
