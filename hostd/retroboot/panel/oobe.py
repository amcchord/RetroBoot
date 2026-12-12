"""RetroBoot 4.0 unified first-boot OOBE screens.

Unified flow for fresh PC host-only installs and Raspberry Pi 4/5:
``oobe-welcome`` -> ``TimeZone`` -> ``oobe-choose-system`` (Classic Mac vs
Apple / Bandai Pippin). Raspberry Pi Zero 2 W preserves its fast 68k Mac
onboarding while honestly explaining why Power Mac G5 and Pippin require
x86_64 or Raspberry Pi 4/5.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

from . import ui
from .controller import NetworkWeb, Screen, TimeZone, WiFi

log = logging.getLogger("retroboot.panel")


def pippin_supported(app) -> tuple[bool, str | None]:
    """Return ``(supported, reason)`` for Apple / Bandai Pippin on this host."""
    plat = getattr(app, "platform", None)
    if plat is not None and getattr(plat, "is_zero2w", False):
        return (
            False,
            "Apple / Bandai Pippin requires an x86_64 PC or Raspberry Pi 4 / 5 "
            "(Raspberry Pi Zero 2 W has 512 MB RAM and runs 68k Classic Macs).",
        )
    if plat is not None and getattr(plat, "is_gemini", False):
        return (
            False,
            "Apple / Bandai Pippin is supported on x86_64 PCs and Raspberry Pi 4 / 5.",
        )
    caps = app.capabilities() if callable(getattr(app, "capabilities", None)) else {}
    if caps.get("pippin") is False and not getattr(app.cfg, "dev", False):
        return False, "This RetroBoot build does not include the Pippin emulator."
    return True, None


def winpc_supported(app) -> tuple[bool, str | None]:
    """Return ``(supported, reason)`` for Classic Windows PC on this host."""
    plat = getattr(app, "platform", None)
    if plat is not None:
        fams = getattr(plat, "machine_families", None)
        if fams is not None and "winpc" not in fams and not getattr(plat, "is_zero2w", False):
            return False, "Classic Windows PC is not supported on this hardware."
    caps = app.capabilities() if callable(getattr(app, "capabilities", None)) else {}
    if isinstance(caps, dict) and caps.get("emulator_x86") is False and not getattr(getattr(app, "cfg", None), "dev", False):
        return False, "This RetroBoot build does not include the x86 PC emulator."
    return True, None


def g5_supported(app) -> tuple[bool, str | None]:
    """Return ``(supported, reason)`` for Power Mac G5 on this host."""
    plat = getattr(app, "platform", None)
    machine = str(getattr(plat, "machine", "x86_64") or "x86_64").lower() if plat else "x86_64"
    if (plat is not None and (getattr(plat, "is_raspberry_pi", False) or getattr(plat, "is_gemini", False))) or (
        machine not in ("x86_64", "amd64", "")
    ):
        return False, "Power Mac G5 (Mac OS X 10.4 Tiger with 3D graphics) requires an x86_64 PC."
    return True, None


class OobeWelcome(Screen):
    """First-start RetroBoot 4.0 onboarding: Network, Command key, Bluetooth -> Time Zone."""

    doc_id = "oobe-welcome"
    tick = 3.0
    guest_background_ok = False

    def __init__(self, panel):
        super().__init__(panel)
        self.addresses: list[str] | None = None
        self.wifi: dict | None = None
        self.wifi_state: dict | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load())

    async def _load(self) -> None:
        try:
            self.addresses = await self.app.network.all_addresses()
        except Exception:
            self.addresses = []
        try:
            self.wifi = await self.app.network.wifi_hardware()
        except Exception:
            self.wifi = None
        try:
            self.wifi_state = await self.app.network.wifi_state()
        except Exception:
            self.wifi_state = None
        if self.addresses and callable(getattr(self.app, "prefetch_timezone", None)):
            self.app.prefetch_timezone()
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    async def on_tick(self) -> None:
        await self._load()

    def doc(self) -> dict:
        plat = self.app.platform
        subtitle = plat.model or "Set up your network, time zone, and pick Classic Mac or Apple / Bandai Pippin."
        if self.addresses is None:
            net_line = "Network: Checking…"
        elif self.addresses:
            ws = self.wifi_state or {}
            ssid = ws.get("ssid") if ws.get("connected") else None
            net_line = (
                f"Network: Connected to “{ssid}” ({self.addresses[0]})"
                if ssid
                else f"Network: Connected ({self.addresses[0]})"
            )
        else:
            net_line = "Network: Not connected"
        swap = bool(self.app.settings.desired.get("input.swap_command_option"))
        items = [
            ui.columns(
                ui.icon("mac", 32),
                ui.stack(
                    ui.text("Welcome to RetroBoot", "emphasis"),
                    ui.text(subtitle, "small"),
                ),
            ),
            ui.text(net_line),
            ui.text(
                "Connect to Wi-Fi or Ethernet to set your time zone automatically, download Macs or Pippin games, "
                "or open Web Management.",
                "small",
            ),
            ui.popup(
                "input.swap_command_option",
                "Command key:",
                [("mac", "Mac-style (Win = Command)"), ("pc", "PC-style (Alt = Command)")],
                "pc" if swap else "mac",
            ),
            ui.text(
                "Press Alt+Q to quit or Alt+S to save (Windows key = Option)."
                if swap
                else "Press Windows+Q to quit or Windows+S to save (Alt = Option).",
                "small",
            ),
        ]
        util_btns = []
        has_wifi = bool(
            self.wifi or (self.wifi_state or {}).get("available") or self.app.capabilities().get("wifi")
        )
        util_btns.append(ui.btn("wifi", "Wi-Fi…") if has_wifi else ui.btn("network", "Network…"))
        if self.app.bluetooth.capable():
            util_btns.append(ui.btn("bluetooth", "Bluetooth…"))
        if util_btns:
            items.append(ui.buttons(*util_btns))
        cont_label = "Continue" if self.addresses else "Continue Offline"
        items.append(ui.buttons(ui.btn("poweroff", "Shut Down"), ui.btn("continue", cont_label, default=True)))
        return ui.window(self.doc_id, "RetroBoot Setup", items, width=500)

    async def change(self, id: str, value) -> None:
        if id == "input.swap_command_option":
            swap = (value == "pc") if isinstance(value, str) else bool(value)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap})
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        me = lambda: p.show(self)
        if "input.swap_command_option" in values:
            val = values["input.swap_command_option"]
            swap = (val == "pc") if isinstance(val, str) else bool(val)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap})
        if id == "wifi":
            await p.show(WiFi(p, back=me))
        elif id == "network":
            await p.show(NetworkWeb(p, back=me))
        elif id == "bluetooth":
            from .bluetooth import BluetoothDevices

            await p.show(BluetoothDevices(p, back=me))
        elif id == "poweroff":
            await p.show_power_alert()
        elif id == "continue":
            from .controller import RpiOobeStartupMac, SetupWelcome

            plat = self.app.platform

            async def after_tz() -> None:
                tz_back = lambda: p.show(TimeZone(p, back=me, next_=after_tz, title="Time Zone"))
                if plat.is_zero2w:
                    if self.app.machines.list():
                        await p.show(RpiOobeStartupMac(p, back=tz_back))
                    else:
                        await p.show(SetupWelcome(p, back=tz_back, skip_timezone=True))
                elif self.app.machines.list():
                    await p.show(RpiOobeStartupMac(p, back=tz_back))
                else:
                    await p.show(ChooseSystemScreen(p, back=tz_back))

            await p.show(TimeZone(p, back=me, next_=after_tz, title="Time Zone"))


class ChooseSystemScreen(Screen):
    """Unified RetroBoot system picker: Classic Mac, Classic Windows PC, or Apple / Bandai Pippin."""

    doc_id = "oobe-choose-system"
    ui_theme = "platinum"
    guest_background_ok = False

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None, selected: str = "mac"):
        super().__init__(panel)
        self.back = back
        self.panel.win_oobe_active = False
        pip_ok, _ = pippin_supported(self.app)
        win_ok, _ = winpc_supported(self.app)
        if selected == "pippin" and not pip_ok:
            selected = "mac"
        elif selected == "winpc" and not win_ok:
            selected = "mac"
        elif selected not in ("mac", "winpc", "pippin"):
            selected = "mac"
        self.selected = selected

    def doc(self) -> dict:
        pip_ok, pip_reason = pippin_supported(self.app)
        win_ok, win_reason = winpc_supported(self.app)
        g5_ok, g5_reason = g5_supported(self.app)
        is_zero = bool(getattr(getattr(self.app, "platform", None), "is_zero2w", False))
        mac_detail = (
            "System 1–9 & Mac OS X 10.2–10.4"
            if g5_ok
            else "Color 68k Mac (System 7.5.5–8.1)"
            if is_zero
            else "System 1–9 & Mac OS X 10.2–10.4 (No G5)"
        )
        win_detail = (
            "Windows 3.11 & Windows 95 (Zero 2 W)"
            if (win_ok and is_zero)
            else "Windows 3.11, 95 & 98 SE · 3dfx Voodoo2"
            if win_ok
            else (win_reason or "Requires x86 emulator package")
        )
        pip_detail = (
            "Pippin @WORLD / Atmark CD games"
            if pip_ok
            else (pip_reason or "Requires x86_64 PC or Raspberry Pi 4 / 5")
        )
        rows = [
            ui.row("mac", "Classic Mac & Mac OS X", mac_detail, "mac", checked=(self.selected == "mac")),
            ui.row(
                "winpc",
                "Classic Windows PC",
                win_detail,
                "winpc",
                checked=(self.selected == "winpc"),
                disabled=not win_ok,
            ),
            ui.row(
                "pippin",
                "Apple / Bandai Pippin",
                pip_detail,
                "pippin",
                checked=(self.selected == "pippin"),
                disabled=not pip_ok,
            ),
        ]
        icon_name = "winpc" if self.selected == "winpc" else ("pippin" if self.selected == "pippin" else "mac")
        items = [
            ui.columns(
                ui.icon(icon_name, 32),
                ui.stack(
                    ui.text("Choose what to set up", "emphasis"),
                    ui.text("You can add more Classic Macs, Windows PCs, or a Pippin console anytime in Startup Disk.", "small"),
                ),
            ),
            ui.lst("system", rows, self.selected, rows=3, scrollbar=False),
        ]
        if not g5_ok and g5_reason:
            items.append(ui.text(g5_reason, "small"))
        if not pip_ok and pip_reason:
            items.append(ui.text(pip_reason, "small"))
        if self.selected == "winpc" and win_ok:
            items.append(
                ui.text(
                    ("Guided Windows setup covers Windows 3.11 and Windows 95 (Base/Deluxe, USB archives, or blank disk) "
                     "with isolated Shared Folder access.") if is_zero else
                    ("Guided Windows setup switches to Windows 98 Classic chrome and installs Windows 3.11, 95, or 98 SE "
                     "(Base/Deluxe, USB archives, or blank disk) with optional 3dfx Voodoo2 3D."),
                    "small",
                )
            )
        elif self.selected == "pippin" and pip_ok:
            items.append(
                ui.text(
                    "Guided setup downloads the Pippin startup ROM, helps pair Bluetooth or USB game controllers, "
                    "and fetches Pippin CD games from Archive.org or a USB disk.",
                    "small",
                )
            )
        elif g5_ok:
            items.append(
                ui.text(
                    "Includes Early Macs (System 1–7.5), Color 68k Macs, Power Macs, and Power Mac G5 (with 3D graphics for Mac OS X 10.4 Tiger).",
                    "small",
                )
            )
        left_btn = ui.btn("cancel", "Back") if self.back else ui.btn("poweroff", "Shut Down")
        items.append(
            ui.buttons(
                ui.btn("network", "Network…", align="left"),
                left_btn,
                ui.btn("continue", "Continue", default=True),
            )
        )
        return ui.window(self.doc_id, "Set Up Mac, PC or Pippin", items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "system" and value in ("mac", "winpc", "pippin"):
            if value == "pippin" and not pippin_supported(self.app)[0]:
                return
            if value == "winpc" and not winpc_supported(self.app)[0]:
                return
            self.selected = value
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        me = lambda: p.show(self)
        if id == "cancel" and self.back:
            await self.back()
            return
        if id == "poweroff":
            await p.show_power_alert()
            return
        if id == "network":
            await p.show(NetworkWeb(p, back=me))
            return
        if id in ("continue", "system"):
            choice = values.get("system") or self.selected
            if choice == "winpc":
                if not winpc_supported(self.app)[0]:
                    await p.refresh()
                    return
                from .win_oobe import WinWelcomeScreen

                await p.show(WinWelcomeScreen(p, back=me))
                return
            if choice == "pippin":
                if not pippin_supported(self.app)[0]:
                    await p.refresh()
                    return
                from .pippin_oobe import PippinWelcomeScreen

                await p.show(PippinWelcomeScreen(p, back=me))
                return
            from .controller import SetupWelcome

            await p.show(SetupWelcome(p, back=me, skip_timezone=True))
