"""Panel controller and the normal-mode screens.

Each screen renders one UI document and handles ``ui_action``/``ui_change``
events for its own document id.  Long operations run as jobs (the same jobs
the web API uses, so exclusivity is shared) and are shown with a progress
window.  Secure field values (Wi-Fi passwords) are never echoed back into a
document and never logged.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import re
import shutil
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..guest_words import guest_name, startup_machine
from ..battery import SHUTDOWN_SETTING, host_has_battery
from .. import __version__, catalogs as _catalogs, hostinfo, schema
from ..display import M68K_FAMILIES, SIZE_68K, osx_target, win311_geometry
from ..catalog import download_of
from ..jobs import Busy, FAILED, Job, SUCCEEDED
from ..machines import (BLANK_SIZES_GB, COMPACT_68K, FAMILY_LABELS, OLDWORLD_PPC, POWERMAC, QUADRA800,
                        MachineError)  # noqa: F401
from ..network import NetworkError
from ..security import qr_matrix
from ..settings import NothingToConfirm
from ..util import mono
from . import ui

if TYPE_CHECKING:
    from ..hostd import Hostd

log = logging.getLogger("retroboot.panel")


def _rom_kind_for_entry(entry: dict) -> str | None:
    fam = _catalogs.entry_family(entry)
    if fam == QUADRA800:
        return QUADRA800
    if fam == OLDWORLD_PPC:
        return "pmac-7500"
    if fam == COMPACT_68K:
        from .. import compact68k
        rs = entry.get("recommendedSettings") if isinstance(entry.get("recommendedSettings"), dict) else {}
        model = entry.get("compactModel") or rs.get("model") or entry.get("machineFamily")
        if model not in compact68k.MODELS:
            eid = str(entry.get("id") or "").lower()
            if "128k" in eid:
                model = "mac128k"
            elif "512k" in eid:
                model = "mac512k"
            elif "plus" in eid:
                model = "macplus"
            elif "se" in eid:
                model = "macse"
            else:
                model = "macclassic"
        return compact68k.MODELS[model]["rom_kind"]
    return None


def _rom_kind_for_machine(m) -> str | None:
    if m is None:
        return None
    fam = getattr(m, "family", None)
    if fam == QUADRA800:
        return QUADRA800
    if fam == OLDWORLD_PPC:
        return "pmac-7500"
    if fam == COMPACT_68K:
        from .. import compact68k
        try:
            model = compact68k.model_of(m)
        except Exception:
            model = compact68k.DEFAULT_MODEL
        return compact68k.MODELS[model]["rom_kind"]
    return None


def _missing_rom_kind(app, kind: str | None) -> str | None:
    if not kind:
        return None
    roms = getattr(app, "roms", None)
    avail = getattr(roms, "available", None) if roms is not None else None
    if not callable(avail):
        return None
    try:
        return None if avail(kind) else kind
    except Exception:
        return None


def _missing_rom_for_machine(app, m) -> str | None:
    kind = _rom_kind_for_machine(m)
    if not kind:
        return None
    rom_path = getattr(m, "rom", None)
    try:
        if rom_path is not None and rom_path.is_file():
            return None
    except OSError:
        pass
    return _missing_rom_kind(app, kind)


class Screen:
    doc_id = "screen"
    tick: float | None = None
    ui_theme: str | None = None
    guest_background_ok = True
    pairing_visible = False

    def __init__(self, panel: "Panel"):
        self.panel = panel
        self.app = panel.app

    def doc(self) -> dict:
        raise NotImplementedError

    def sync_from_settings(self) -> None:
        pass

    async def action(self, id: str, values: dict) -> None:
        pass

    async def change(self, id: str, value: Any) -> None:
        pass

    async def on_tick(self) -> None:
        await self.panel.refresh()


class Panel:
    def __init__(self, app: "Hostd"):
        self.app = app
        self.screen: Screen | None = None
        self.visible = False
        self.background: str | None = None
        self.last_doc: dict | None = None
        self._ticker: asyncio.Task | None = None
        self.return_to: Callable[[], Awaitable[None]] | None = None
        self.win_oobe_active = False

    # -- display plumbing ---------------------------------------------------------
    def _background(self, screen: Screen) -> str:
        sup = self.app.supervisor
        if screen.guest_background_ok and sup.state in ("running", "stopping") and sup.content_seen and not sup.paused:
            return "guest-dimmed"
        return "checkerboard"

    async def show(self, screen: Screen, background: str | None = None, reset: bool = True) -> None:
        self.screen = screen
        if getattr(screen, "ui_theme", None) == "platinum":
            self.win_oobe_active = False
        bg = background or self._background(screen)
        if not self.visible or bg != self.background:
            await self.app.show_scene("panel", background=bg)
            self.visible = True
            self.background = bg
            if self.screen is not screen:
                return
        doc = screen.doc()
        doc["theme"] = self._doc_theme(screen)
        if reset:
            doc["reset"] = True
        self.last_doc = doc
        await self.app.presenter.try_request("ui_show", doc=doc)
        self._restart_ticker()

    def _doc_theme(self, screen: Screen) -> str:
        explicit = getattr(screen, "ui_theme", None)
        if explicit:
            return explicit
        fn = getattr(self.app, "active_ui_theme", None)
        if callable(fn):
            return fn()
        from ..startup import active_ui_theme
        return active_ui_theme(self.app)

    async def refresh(self) -> None:
        if not self.screen or not self.visible:
            return
        doc = self.screen.doc()
        doc["theme"] = self._doc_theme(self.screen)
        self.last_doc = doc
        await self.app.presenter.try_request("ui_show", doc=doc)

    def _stop_ticker(self) -> None:
        # A screen's on_tick may close or replace the panel itself (an alert that
        # acts after N seconds). Never cancel the task running it: the rest of its
        # continuation would be lost. On the N5105 the low-battery alert's
        # auto-close cancelled the clean shutdown that followed it. That ticker's
        # loop ends by itself once its screen is no longer shown.
        t, self._ticker = self._ticker, None
        if t and not t.done() and t is not asyncio.current_task():
            t.cancel()

    def _restart_ticker(self) -> None:
        self._stop_ticker()
        if self.screen and self.screen.tick:
            self._ticker = self.app.loop.create_task(self._tick(self.screen))

    async def _tick(self, screen: Screen) -> None:
        me = asyncio.current_task()
        try:
            while self.screen is screen and self.visible and self._ticker is me:
                await asyncio.sleep(screen.tick)
                if self.screen is screen and self.visible and self._ticker is me:
                    await screen.on_tick()
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("panel tick failed")

    def forget(self) -> None:
        """Drop the panel without changing the scene (the supervisor sets it)."""
        self.screen = None
        self.visible = False
        self.background = None
        self._stop_ticker()

    async def close(self, to_guest: bool = True) -> None:
        was_visible = self.visible
        self.forget()
        if not was_visible or not to_guest:
            return
        sup = self.app.supervisor
        if sup.paused:
            await sup.resume()
        elif sup.active:
            await self.app.show_scene("guest", reveal="now" if sup.content_seen else "first-content")
        elif self.app.mode == "normal":
            await self.show_startup_options()

    async def repush(self) -> None:
        """Presenter reconnected: re-send the panel scene and document."""
        if self.visible and self.screen:
            self.visible = False
            await self.show(self.screen, reset=False)

    async def on_event(self, msg: dict) -> None:
        ev = msg.get("event")
        if not self.screen or msg.get("doc") != (self.last_doc or {}).get("id"):
            return
        try:
            if ev == "ui_action":
                await self.screen.action(msg.get("id"), msg.get("values") or {})
            elif ev == "ui_change":
                await self.screen.change(msg.get("id"), msg.get("value"))
        except Exception:
            log.exception("panel action failed")
            await self.message("caution", "Something went wrong.", "The action could not be completed.")

    # -- common flows ------------------------------------------------------------
    async def message(self, icon: str, message: str, detail: str | None = None,
                      then: Callable[[], Awaitable[None]] | None = None, button: str = "OK",
                      auto_seconds: float | None = None) -> MessageAlert:
        alert = MessageAlert(self, icon, message, detail, then, button, auto_seconds)
        await self.show(alert)
        return alert

    async def run_job(self, job: Job, title: str, then: Callable[[Job], Awaitable[None]],
                      allow_force: bool = False, allow_cancel: bool = False) -> None:
        """Show progress and call ``then`` when the job ends, even if the job's own flow
        dismissed the progress window (a clean shutdown switches to the guest scene).
        ``allow_cancel``: a Stop button while the job says it can stop (a download)."""
        screen = JobScreen(self, job, title, then, allow_force, allow_cancel)
        await self.show(screen)
        self.app.loop.create_task(self._watch(job, screen))

    async def _watch(self, job: Job, screen: "JobScreen") -> None:
        await job.done.wait()
        if screen.handled:
            return
        screen.handled = True
        try:
            await screen.then(job)
        except Exception:
            log.exception("panel job continuation failed")

    async def start_job(self, starter: Callable[[], Job], title: str, then: Callable[[Job], Awaitable[None]],
                        allow_force: bool = False, allow_cancel: bool = False) -> None:
        try:
            job = starter()
        except Busy as exc:
            await self.message("caution", "RetroBoot is busy.", f"Wait for “{exc.job.kind}” to finish, then try again.",
                               then=self.show_recovery)
            return
        await self.run_job(job, title, then, allow_force, allow_cancel)

    async def show_startup_options(self, notice: str | None = None) -> None:
        await self.show(RetroBootWindow(self, notice, kind="startup"))

    async def show_boot_options(self) -> None:
        await self.show(RetroBootWindow(self, kind="boot"))

    async def show_recovery(self) -> None:
        if self.app.mode == "installer":
            return
        await self.show(RetroBootWindow(self))

    async def show_setup(self) -> None:
        if callable(getattr(self.app, "oobe_pending", None)) and self.app.oobe_pending():
            await self.show_rpi_oobe()
        else:
            await self.show(SetupWelcome(self))

    async def show_rpi_oobe(self) -> None:
        from .oobe import OobeWelcome
        welcome = OobeWelcome(self)
        if getattr(self.app, "setup_timezone_confirmed", lambda: False)():
            await welcome.choose_system()
        else:
            await self.show(welcome)

    async def show_pippin_chooser(self, back=None) -> None:
        from .pippin_oobe import PippinGameChooser
        await self.show(PippinGameChooser(self, back=back))

    async def show_needs_cd(self, name: str, blank: bool) -> None:
        await self.show(NeedsCD(self, name, blank))

    async def show_failure(self, message: str, detail: str, evidence: str | None) -> None:
        await self.show(FailureAlert(self, message, detail, evidence))

    async def show_stopped(self, message: str) -> None:
        await self.show(Stopped(self, message))

    async def show_power_alert(self) -> None:
        await self.show(PowerAlert(self))

    def is_pairing_visible(self) -> bool:
        return bool(self.visible and self.screen is not None and getattr(self.screen, "pairing_visible", False))

    async def show_keep_setting(self, seconds: int) -> None:
        prev = self.screen if self.visible else None
        await self.show(KeepSetting(self, prev))

    async def on_setting_reverted(self, keys: list[str]) -> None:
        if isinstance(self.screen, KeepSetting):
            back = self.screen.previous
            if back is not None:
                back.sync_from_settings()
            await self.message("note", "The display setting was restored.",
                               "The new setting was not kept, so the previous one is back.",
                               then=(lambda: self.show(back)) if back else None)

    async def on_setting_confirmed(self) -> None:
        if isinstance(self.screen, KeepSetting):
            back = self.screen.previous
            if back is not None:
                back.sync_from_settings()
                await self.show(back)
            else:
                await self.close()

    async def show_software_update(self) -> None:
        from .update import SoftwareUpdate
        await self.show(SoftwareUpdate(self))

    async def show_update_progress(self, title: str, detail: str | None, progress: float | None) -> None:
        """Classic progress window over the checkerboard (Restart to Update, going back)."""
        from .update import UpdateProgress
        await self.show(UpdateProgress(self, title, detail, progress), background="checkerboard")

    async def show_settings_notice(self, notice: dict, then: Callable[[], Awaitable[None]]) -> None:
        await self.show(MessageAlert(self, "caution", "RetroBoot restored its settings.", notice["message"], then,
                                     "Continue", auto_seconds=15))

    async def show_corrupt_disk_recovery(self, info: dict) -> None:
        await self.show(CorruptDiskRecovery(self, info))


# --- generic screens -------------------------------------------------------------------

class MessageAlert(Screen):
    doc_id = "message"

    def __init__(self, panel, icon, message, detail, then, button="OK", auto_seconds: float | None = None):
        super().__init__(panel)
        self.icon, self.message, self.detail, self.then, self.button = icon, message, detail, then, button
        self.auto = auto_seconds
        self.tick = auto_seconds

    def doc(self):
        return ui.alert(self.doc_id, self.icon, self.message, self.detail,
                        ui.buttons(ui.btn("ok", self.button, default=True)))

    async def on_tick(self):
        await self.action("ok", {})

    async def action(self, id, values):
        if self.panel.screen is not self:
            return
        if self.then:
            await self.then()
        else:
            await self.panel.close()


class JobScreen(Screen):
    doc_id = "job-progress"
    tick = 0.5
    guest_background_ok = True

    def __init__(self, panel, job: Job, title: str, then, allow_force: bool, allow_cancel: bool = False):
        super().__init__(panel)
        self.job, self.title, self.then, self.allow_force = job, title, then, allow_force
        self.allow_cancel = allow_cancel
        self.handled = False

    def doc(self):
        j = self.job
        msg = ui.format_job_status(j.progress, j.message or "Working…")
        items = [ui.text(self.title, "emphasis"), ui.text(msg), ui.progress(j.progress)]
        if self.allow_force:
            noun = _guest_noun(self.app)
            items.append(ui.text(f"If {noun} is not responding, you can force it to stop. Unsaved changes may be lost.",
                                 "small"))
            items.append(ui.buttons(ui.btn("force", "Force Stop…")))
        if self.allow_cancel and j.cancellable and not j.done.is_set():
            items.append(ui.text("A stopped download continues where it left off next time.", "small"))
            items.append(ui.buttons(ui.btn("cancel", "Stop Download")))
        return ui.window(self.doc_id, "RetroBoot", items, width=500)

    async def on_tick(self):
        if not self.job.done.is_set():
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "force":
            await self.panel.show(ConfirmForce(self.panel, "restart", back=self))
        elif id == "cancel" and self.allow_cancel:
            self.app.jobs.cancel(self.job, "The download was stopped.")


# --- normal-mode screens ---------------------------------------------------------------

def _guest_noun(app, machine=None) -> str:
    sup = getattr(app, "supervisor", None)
    if machine is None and sup is not None:
        machine = getattr(sup, "machine", None) if sup.active else startup_machine(app)
    return guest_name(machine)


def guest_status_text(app) -> str:
    sup = app.supervisor
    noun = guest_name(sup.machine) if sup.machine else _guest_noun(app)
    if sup.state in ("running", "stopping") and sup.responsive is False:
        return f"{noun} is not responding."
    return {"running": f"{noun} is running.", "starting": f"{noun} is starting.", "paused": f"{noun} is paused.",
            "stopping": f"{noun} is shutting down.", "stopped": f"{noun} is not running."}.get(sup.state, "")


def unresponsive_detail(app) -> str | None:
    """One sentence for the recovery panel when the guest looks frozen."""
    sup = app.supervisor
    if sup.responsive is not False or sup.state not in ("running", "stopping"):
        return None
    if sup.unresponsive_reason == "display":
        return "The screen has stopped changing and the pointer does not move. If it stays this way, use Force Restart."
    return f"The emulator stopped answering. If {_guest_noun(app)} stays frozen, use Force Restart."


class RetroBootWindow(Screen):
    """The RetroBoot window: Control-Alt-Delete, Escape while Mac OS starts (Mac OS paused) and
    whenever Mac OS isn't running.  One status line, one list of panes in the manner of the
    Control Panels folder (each with a one-line summary; one click opens it, or select and
    Open), Shut Down… (Mac OS's own Restart / Cancel / Shut Down question) and the way back to
    Mac OS.  Force Restart and Force Shut Down appear when Mac OS is not responding (a stuck
    Restart or Shut Down offers Force Stop… too).  The buttons follow Mac OS's state (paused
    while starting: Start Mac OS and no Cancel button, so a second Escape never dismisses the
    window); the document id names how it was opened: ``recovery-main`` (Control-Alt-Delete,
    and coming back from a pane), ``boot-options`` (Escape while Mac OS starts) and
    ``startup-options`` (Mac OS not started)."""
    tick = 1.0          # the processor bars are live
    DOC_IDS = {"recovery": "recovery-main", "boot": "boot-options", "startup": "startup-options"}

    def __init__(self, panel: "Panel", notice: str | None = None, kind: str = "recovery"):
        super().__init__(panel)
        self.notice = notice
        self.kind = kind
        self.cpu = hostinfo.HostCpu()
        self.cpu.sample()
        self.selected: str | None = None
        self.address: str | None = None
        self._cups_printers: list[dict] = []
        # A Raspberry Pi card that keeps the installer beside RetroBoot (rpiboot.py): once
        # per window, not at every refresh (the boot partition is an automount).
        from .. import rpiboot
        try:
            self.installer = rpiboot.installer_beside(self.app.cfg.pi_boot_dir)
        except Exception:  # noqa: BLE001 -- an odd boot partition never breaks the window
            self.installer = None
        self.app.loop.create_task(self._load())

    async def _load(self):
        try:
            self.address = await self.app.network.primary_address()
        except Exception:  # noqa: BLE001 -- a summary line only
            self.address = None
        cups = getattr(self.app, "cups", None)
        avail, _ = _cups_available(cups)
        if avail and callable(getattr(cups, "list_printers", None)):
            try:
                got = await _maybe_await(cups.list_printers())
                self._cups_printers = [dict(p) for p in (got or []) if isinstance(p, dict)]
            except Exception:  # noqa: BLE001 -- a summary line only
                self._cups_printers = []
        if self.panel.screen is self:
            await self.panel.refresh()

    def mode(self) -> str:
        sup = self.app.supervisor
        if sup.paused:
            return "paused"
        return "running" if sup.active else "stopped"

    @property
    def doc_id(self):  # type: ignore[override]
        return self.DOC_IDS[self.kind]

    # -- summaries --------------------------------------------------------------------
    def _disk_summary(self) -> str:
        app, sup = self.app, self.app.supervisor
        desired = app.settings.desired.get("machine.active")
        m = app.machines.get(desired) if desired else None
        if m is None:
            return "Choose a machine" if app.machines.list() else "No machine yet"
        running = sup.machine.id if sup.active and sup.machine is not None else None
        return f"{m.name} · starts next" if running and running != m.id else m.name

    def _download_summary(self) -> str:
        sources = [sid for sid, _ in self.app.catalogs.clients()]
        if "lab" in sources:
            return "From RetroBoot downloads"
        return "From the Internet" if sources else "From a USB disk"

    def _update_summary(self) -> str:
        u = self.app.updates.public()
        if not u.get("available"):
            return "Not available"
        job = self.app.jobs.holder("update")
        st = u.get("staged") or {}
        found = (u.get("check") or {}).get("found")
        if job and job.kind == "update.install":
            return ui.clip_words(job.message, 60) if job.message else "Downloading…"
        if st.get("status") == "ready":
            return f"RetroBoot {st.get('version')} is ready to install"
        if found:
            return f"RetroBoot {found['version']} is available"
        return f"RetroBoot {(u.get('current') or {}).get('version') or __version__}"

    def _network_summary(self) -> str:
        if self.app.settings.applied.get("management.web") != "on":
            return "Web management off"
        return self.address or "Not connected"

    def _display_summary(self) -> str:
        mode = (self.app.presenter.display or {}).get("mode") or []
        return f"{mode[0]} × {mode[1]}" if len(mode) >= 2 else ""

    def _keyboard_summary(self) -> str:
        s = self.app.settings.applied
        bits = [str(s.get("input.keymap") or "us").upper()]
        if s.get("input.legacy_mouse", True):
            bits.append("classic mouse")
        return " · ".join(bits)

    def _webhelper_summary(self) -> str:
        s = self.app.settings.applied
        if s.get("network.web_proxy") != "on":
            return "Off"
        bypass = s.get("network.web_proxy_bypass")
        count = len(bypass) if isinstance(bypass, list) else 0
        view = s.get("network.web_proxy_view", "auto")
        mode = schema.BY_KEY["network.web_proxy_view"].choice_labels.get(view, "Automatic")
        return f"On · {mode} · {count} whitelisted" if count else f"On · {mode}"

    def _bluetooth_summary(self) -> str:
        bt = self.app.bluetooth
        try:
            word = bt.state_word()
            if word != "on":
                return {"off": "Off", "blocked": "Turned off by a switch", "turning-on": "Turning on…"}.get(word, "")
            n = sum(1 for d in bt.devices() if d.get("connected"))
            return f"{n} device{'s' if n != 1 else ''} connected" if n else "On"
        except Exception:  # noqa: BLE001 -- a summary line only
            return ""

    def _time_summary(self) -> str:
        return _city(self.app.settings.applied.get("system.timezone") or "UTC")

    def _diagnostics_summary(self) -> str:
        t = {e["event"]: e["t"] for e in self.app.supervisor.timeline()}
        if guest_name(self.app.supervisor.machine) == "Mac OS":
            for key in ("finder_detected", "osx_finder_visible"):
                if key in t:
                    return f"Finder detected at {t[key]:.0f} s"
        if "guest_content" in t:
            return f"First video at {t['guest_content']:.0f} s"
        return f"RetroBoot {__version__}"

    def _speed_summary(self) -> str:
        val = self.app.settings.applied.get("machine.cpu_limit", 100)
        if not isinstance(val, int) or isinstance(val, bool) or val >= 100:
            return "Full speed"
        return f"{val}% CPU"

    def _printer_summary(self) -> str:
        s = self.app.settings.applied
        if not s.get("printer.enabled", False):
            return "Off"
        target = str(s.get("printer.target") or "pdf")
        if target.startswith("cups:"):
            qname = target[5:]
            printers = self._cups_printers
            if not printers:
                cups = getattr(self.app, "cups", None)
                avail, _ = _cups_available(cups)
                if avail and callable(getattr(cups, "list_printers", None)):
                    try:
                        got = cups.list_printers()
                        if inspect.isawaitable(got):
                            got.close() if hasattr(got, "close") else None
                        elif got:
                            printers = got
                    except Exception:  # noqa: BLE001 -- a summary line only
                        pass
            hit = next((p for p in (printers or []) if p.get("name") == qname), None)
            if hit:
                return str(hit.get("description") or hit.get("name") or qname)
            return qname
        return "Save as PDF"

    def _cdrom_summary(self) -> str:
        sup = self.app.supervisor
        media = getattr(self.app, "media", None)
        cur = None
        if sup.active and media is not None and getattr(media, "inserted", None):
            cur = media.inserted
        else:
            val = self.app.settings.applied.get("media.cd", "none")
            cur = None if not val or val == "none" else val
        if not cur:
            return "Empty"
        if isinstance(cur, str) and cur.startswith("drive:"):
            opt = getattr(self.app, "optical", None)
            if opt is not None and hasattr(opt, "find"):
                drv = opt.find(cur)
                if drv and drv.get("label"):
                    return str(drv["label"])
            return "Physical disc"
        if media is not None and hasattr(media, "item"):
            it = media.item(cur)
            if it and it.get("label"):
                return str(it["label"])
        return str(cur)

    def _is_pippin(self) -> bool:
        sup = self.app.supervisor
        m = sup.machine if sup.active and sup.machine is not None else sup.active_machine()
        if m is not None and getattr(m, "family", None) == "pippin":
            return True
        return getattr(sup, "family", None) == "pippin"

    def _is_winpc(self) -> bool:
        sup = self.app.supervisor
        m = sup.machine if sup.active and sup.machine is not None else sup.active_machine()
        return guest_name(m) == "Windows"

    def panes(self) -> list[dict]:
        webproxy = getattr(self.app, "webproxy", None)
        usb = ui.row("usb", "Direct USB…", "Attach or release a device", "disk")
        battery = []
        if host_has_battery(getattr(getattr(self.app, "laptop", None), "power", None)):
            enabled = self.app.settings.applied.get(SHUTDOWN_SETTING, True)
            battery.append(ui.row("battery", "Battery", "Automatic shutdown " + ("on" if enabled else "off"), "battery"))
        if self._is_pippin():
            rows = [
                ui.row("pippin-switch", "Switch Game…", "Pippin Game Chooser", "pippin"),
                ui.row("pippin-controls", "Controller Mapping…", "AppleJack & stick mode", "keyboard"),
            ]
            if self.app.bluetooth.capable():
                rows.append(ui.row("bluetooth", "Bluetooth Controllers…", self._bluetooth_summary(), "bluetooth"))
            rows += [
                ui.row("pippin-settings", "Pippin Settings…", "NTSC / PAL / VGA · RAM", "pippin"),
                ui.row("disk", "Startup Disk", self._disk_summary(), "startup"),
                ui.row("display", "Display & Sound", self._display_summary(), "display"),
                ui.row("speed", "Speed Limit", self._speed_summary(), "chip"),
                *battery,
                ui.row("network", "Network & Web Access", self._network_summary(), "network"),
                ui.row("update", "Software Update", self._update_summary(), "update"),
                ui.row("timezone", "Date & Time", self._time_summary(), "clock"),
                ui.row("diagnostics", "Diagnostics", self._diagnostics_summary(), "profiler"),
            ]
            rows.append(usb)
            if self.installer:
                rows.append(ui.row("installer", "Start Installer", "RetroBoot's installer on this card", "cd"))
            return rows
        rows = [ui.row("disk", "Startup Disk", self._disk_summary(), "startup"),
                ui.row("cdrom", "CD-ROM Drive…", self._cdrom_summary(), "cd"),
                ui.row("display", "Display & Sound", self._display_summary(), "display"),
                ui.row("keyboard", "Keyboard & Mouse", self._keyboard_summary(), "keyboard"),
                ui.row("speed", "Speed Limit", self._speed_summary(), "chip"),
                *battery,
                ui.row("network", "Network & Web Access", self._network_summary(), "network"),
                ui.row("printers", "Printers…", self._printer_summary(), "printer")]
        if getattr(self.app.supervisor.active_machine(), "quadra", False):
            rows.insert(1, ui.row("states", "Save States", "Save or resume a running Mac", "disk"))
        if webproxy and webproxy.available():
            rows.append(ui.row("webhelper", "Modern Web Helper", self._webhelper_summary(), "web"))
        if self.app.bluetooth.capable():
            rows.append(ui.row("bluetooth", "Bluetooth", self._bluetooth_summary(), "bluetooth"))
        dl_label = "Install Windows" if self._is_winpc() else "Download a System"
        dl_icon = "winpc" if self._is_winpc() else "mac"
        rows += [ui.row("download", dl_label, self._download_summary(), dl_icon),
                 ui.row("update", "Software Update", self._update_summary(), "update"),
                 ui.row("timezone", "Date & Time", self._time_summary(), "clock"),
                 ui.row("diagnostics", "Diagnostics", self._diagnostics_summary(), "profiler")]
        rows.append(usb)
        if self.installer:
            rows.append(ui.row("installer", "Start Installer", "RetroBoot's installer on this card", "cd"))
        return rows

    # -- document ---------------------------------------------------------------------
    def about(self) -> list:
        """This computer as About This Computer shows a Mac: what it is, then how busy the Mac's
        processor and all of the computer's processors are (refreshed every second), then what
        is waiting (an update, a different Mac at the next restart)."""
        app, sup = self.app, self.app.supervisor
        cpu, cores = hostinfo.processor_name(), os.cpu_count()
        out = [ui.facts(("Version:", f"RetroBoot {__version__}"), ("Computer:", app.platform.model),
                        ("Processor:", f"{cpu}, {cores} cores" if cpu and cores else cpu),
                        ("Built-in Memory:", hostinfo.memory_text(hostinfo.memory_bytes())))]
        mac = None
        if sup.active and not sup.paused:
            try:
                mac = sup._guest_load().utilization(mono(), 2.0)
            except Exception:  # noqa: BLE001 -- a bar only
                mac = None
        host = self.cpu.sample()
        m = sup.machine if sup.active and sup.machine is not None else sup.active_machine()
        idle = "Paused" if sup.paused else "Not running" if not sup.active else None
        guest_icon = "winpc" if (m is not None and getattr(m, "winpc", False)) else "mac"
        out.append(ui.meters(
            ui.meter(m.name if m else _guest_noun(app), f"{round(mac * 100)}%" if mac is not None else idle, mac, guest_icon),
            ui.meter(f"All {cores} processors" if cores and cores > 1 else "Processor",
                     f"{round(host * 100)}%" if host is not None else None, host, "chip")))
        u = app.updates.public()
        st, found = u.get("staged") or {}, (u.get("check") or {}).get("found")
        if st.get("status") == "ready":
            out.append(ui.text(f"RetroBoot {st.get('version')} is ready to install: open Software Update.", "small"))
        elif found:
            out.append(ui.text(f"RetroBoot {found['version']} is available: open Software Update.", "small"))
        desired = app.settings.desired.get("machine.active")
        running = sup.machine.id if sup.active and sup.machine is not None else None
        if running and desired and desired != running and app.machines.get(desired) is not None:
            out.append(ui.text(f"“{app.machines.get(desired).name}” starts at the next restart.", "small"))
        return out

    def doc(self):
        app, sup = self.app, self.app.supervisor
        mode = self.mode()
        m = sup.machine if sup.active and sup.machine is not None else sup.active_machine()
        frozen = unresponsive_detail(app)
        rows = self.panes()
        if self.selected not in {r["id"] for r in rows}:
            self.selected = None
        guest_label = _guest_noun(app)
        state = guest_status_text(app).rstrip(".")
        items = []
        if frozen:
            items += [ui.columns(ui.icon("caution", 32), ui.stack(ui.text(f"{guest_label} is not responding.", "emphasis"),
                                                                  ui.text(frozen, "small"))),
                      ui.buttons(ui.btn("force-shutdown", "Force Shut Down…"),
                                 ui.btn("force-restart", "Force Restart…"))]
        elif mode == "paused":
            items.append(ui.text(f"{guest_label} is paused while you choose. Start {guest_label} to continue starting “{m.name}”."
                                 if m else "Startup is paused while you choose."))
        elif mode == "stopped" and (self.notice or sup.failure):
            items.append(ui.text(self.notice or f"Last problem: {sup.failure.get('message')} "
                                                f"Evidence {sup.failure.get('evidence')}."))
        is_pippin = self._is_pippin()
        items.append(ui.icon_view("pane", rows, self.selected, columns=4, header=f"{len(rows)} items, {state}"))
        items += self.about()
        chosen = self.selected is not None
        if mode == "running":
            main = ui.btn("cancel", f"Return to {guest_label}", default=not chosen)
        else:
            main = ui.btn("start", f"Start {guest_label}", default=not chosen,
                          disabled=mode == "stopped" and sup.active_machine() is None)
        items.append(ui.buttons(ui.btn("power", "Shut Down…", align="left"),
                                ui.btn("restart", f"Restart {guest_label}") if (is_pippin and mode == "running") else None,
                                ui.btn("force-reboot", "Force Reboot…", align="left"),
                                ui.btn("open", "Open", default=True) if chosen else None, main))
        return ui.window(self.doc_id, "Startup Options" if mode == "paused" else ("Apple Pippin" if is_pippin else "RetroBoot"),
                         items, width=560, focus="pane")

    async def change(self, id, value):
        if id == "pane":
            self.selected = value or None
            await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        if id == "pane":
            await self.open((values or {}).get("pane") or self.selected)
        elif id == "open":
            await self.open(self.selected)
        elif id in PANES:
            await self.open(id)
        elif id == "cancel":
            await p.close()
        elif id == "start":
            if self.app.supervisor.paused:
                await p.close()                      # Mac OS goes on starting
            else:
                m = self.app.machines.get(self.app.settings.desired.get("machine.active"))
                noun = _guest_noun(self.app, m)
                miss = _missing_rom_for_machine(self.app, m)
                if miss:
                    from .g5_oobe import RomDownloadScreen
                    await p.show(RomDownloadScreen(
                        p, kind=miss, back=p.show_recovery,
                        on_ready=lambda: p.start_job(lambda: self.app.lifecycle_job("start", origin="panel"),
                                                     f"Starting {noun}", self._after_start),
                        machine_name=m.name if m else None,
                    ))
                    return
                await p.start_job(lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {noun}",
                                  self._after_start)
        elif id in ("power", "poweroff"):
            await p.show(PowerAlert(p, back=p.show_recovery))
        elif id == "force-reboot":
            await p.show(ForceRebootAlert(p, back=self))
        elif id == "force-restart":
            await p.show(ConfirmForce(p, "restart", back=self))
        elif id == "force-shutdown":
            await p.show(ConfirmForce(p, "shutdown", back=self))
        elif id == "restart":                        # (older documents and tests)
            noun = _guest_noun(self.app)
            await p.start_job(lambda: self.app.lifecycle_job("restart", origin="panel"), f"Restarting {noun}",
                              self._after_clean, allow_force=True)
        elif id == "shutdown":
            await p.start_job(lambda: self.app.lifecycle_job("shutdown", poweroff=False, origin="panel"),
                              "Shutting down", self._after_clean, allow_force=True)
        elif id in ("recovery", "setup"):
            await p.show_recovery()

    async def open(self, pane: str | None) -> None:
        p = self.panel
        self.selected = None
        if pane == "disk":
            await p.show(StartupDisk(p, back=p.show_recovery))
        elif pane == "states":
            m = self.app.supervisor.active_machine()
            if m and m.quadra:
                await p.show(SaveStates(p, m))
        elif pane == "usb":
            from .usb import UsbDevices
            await UsbDevices(p, back=p.show_recovery).load()
        elif pane == "cdrom":
            screen = CdRomDrive(p, back=p.show_recovery)
            await screen._load()
            await p.show(screen)
        elif pane == "download":
            if self._is_winpc():
                from .win_oobe import WinWelcomeScreen
                await p.show(WinWelcomeScreen(p, back=p.show_recovery))
            else:
                await p.show(CatalogList(p, back=p.show_recovery, then=after_download))
        elif pane == "update":
            await p.show_software_update()
        elif pane == "network":
            await p.show(NetworkWeb(p))
        elif pane == "printers":
            await p.show(Printers(p, back=p.show_recovery))
        elif pane == "webhelper":
            await p.show(WebHelper(p, back=p.show_recovery))
        elif pane == "display":
            await p.show(DisplaySound(p))
        elif pane == "keyboard":
            await p.show(DisplaySound(p, page="keyboard"))
        elif pane == "speed":
            await p.show(SpeedLimit(p, back=p.show_recovery))
        elif pane == "battery":
            await p.show(BatterySettings(p))
        elif pane == "bluetooth":
            from .bluetooth import BluetoothDevices
            await p.show(BluetoothDevices(p))
        elif pane == "timezone":
            await p.show(TimeZone(p, back=p.show_recovery, title="Date & Time"))
        elif pane == "diagnostics":
            await p.show(Diagnostics(p))
        elif pane == "pippin-switch":
            from .pippin_oobe import PippinGameChooser
            await p.show(PippinGameChooser(p, back=p.show_recovery))
        elif pane == "pippin-controls":
            from .pippin_oobe import PippinControlsScreen
            await p.show(PippinControlsScreen(p, back=p.show_recovery))
        elif pane == "pippin-settings":
            from .pippin_oobe import PippinSettingsScreen
            await p.show(PippinSettingsScreen(p, back=p.show_recovery))
        elif pane == "installer" and self.installer:
            await p.show(StartInstaller(p))

    async def _after_clean(self, job: Job):
        if job.state == SUCCEEDED:
            if self.panel.screen is not None and isinstance(self.panel.screen, JobScreen):
                await self.panel.close()
            return
        await self.panel.show(Unresponsive(self.panel, job.message))

    async def _after_start(self, job: Job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            noun = _guest_noun(self.app)
            await self.panel.message("stop", f"{noun} could not start.", job.message, then=self.panel.show_recovery)


PANES = ("disk", "states", "cdrom", "usb", "display", "keyboard", "speed", "battery", "network", "printers", "webhelper", "bluetooth", "download", "update",
         "timezone", "diagnostics", "installer", "pippin-switch", "pippin-controls", "pippin-settings")


class StartInstaller(Screen):
    """Recovery → Start Installer… on a Raspberry Pi card that keeps the installer
    (rpiboot.py): the computer restarts once into the installer (tryboot)."""
    doc_id = "start-installer"

    def doc(self):
        active = self.app.supervisor.active
        noun = _guest_noun(self.app)
        return ui.alert(self.doc_id, "caution", "Start the RetroBoot Installer?",
                        (f"{noun} shuts down first, as if you chose Shut Down. " if active else "") +
                        "The computer then restarts once into the installer on this card, where you can install "
                        "RetroBoot again or choose other systems. If you don’t install, RetroBoot starts as before "
                        "the next time.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("restart", "Restart")))

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await p.show_recovery()
        elif id == "restart":
            await p.start_job(lambda: start_installer_job(self.app), "Starting the installer", self._after)

    async def _after(self, job: Job):
        if job.state != SUCCEEDED:
            await self.panel.message("stop", "The installer could not be started.", job.message,
                                     then=self.panel.show_recovery)


def start_installer_job(app: "Hostd") -> Job:
    """Shut Mac OS down cleanly, then ``systemctl reboot "0 tryboot"``."""
    from .. import rpiboot
    from ..jobs import JobFailed

    async def body(job: Job):
        info = rpiboot.installer_beside(app.cfg.pi_boot_dir)
        if not info:
            raise JobFailed("The installer is no longer on this card.", None, "no-installer")
        sup = app.supervisor
        if sup.active:
            noun = guest_name(sup.machine)
            job.update(0.1, f"Shutting down {noun}…")
            await sup.job_clean(job, "shutdown", poweroff=False, purpose="host-reboot")
        app.lifecycle.event("installer_tryboot", build=info.get("build"))
        job.update(0.95, "Restarting…")
        if not await sup.reboot_host("start installer", arg=rpiboot.TRYBOOT_ARG):
            raise JobFailed("The computer could not be restarted into the installer.", None, "reboot-failed")
        return {"build": info.get("build")}
    return app.jobs.start("installer.tryboot", body, resources=("guest", "host"), preemptible=True)


def _call_job(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except TypeError:
        return fn(*args)


class CorruptDiskRecovery(Screen):
    """Alert shown when disk repair fails before launch."""
    doc_id = "corrupt-disk-recovery"
    guest_background_ok = False

    def __init__(self, panel: "Panel", info: dict):
        super().__init__(panel)
        self.info = dict(info or {})

    def _machine_id(self) -> str | None:
        return self.info.get("machine") or self.app.settings.desired.get("machine.active")

    def doc(self):
        mid = self._machine_id()
        m = self.app.machines.get(mid) if mid else None
        is_win = m is not None and getattr(m, "winpc", False)
        unit = "PC" if is_win else "Mac"
        name = m.name if m else (mid or f"This {unit}")
        clean_cp = self.info.get("last_clean_checkpoint")
        fresh_cp = self.info.get("fresh_install_checkpoint")
        can_clean = bool(clean_cp) or callable(getattr(self.app, "restore_last_clean_checkpoint_job", None))
        can_fresh = bool(fresh_cp) or callable(getattr(self.app, "reset_to_fresh_install_job", None))
        detail = (
            f"The disk for “{name}” could not be repaired automatically. A backup snapshot was saved before "
            f"checking the disk. Restore the last clean checkpoint, reset to a fresh install, or choose another {unit}."
        )
        btns = []
        if can_clean:
            btns.append(ui.btn("restore-clean", "Restore Last Clean Checkpoint", default=True))
        if can_fresh:
            btns.append(ui.btn("reset-fresh", "Reset to Fresh Install", default=not can_clean))
        btns.append(ui.btn("disk", "Startup Disk…"))
        return ui.alert(self.doc_id, "stop", f"“{name}” disk needs recovery.", detail, ui.buttons(*btns), width=520)

    async def action(self, id, values):
        p, app = self.panel, self.app
        mid = self._machine_id()
        if id == "disk":
            await p.show(StartupDisk(p, back=p.show_startup_options))
            return
        if not mid:
            await p.show_startup_options()
            return
        if id == "restore-clean":
            fn = getattr(app, "restore_last_clean_checkpoint_job", None)
            cp = self.info.get("last_clean_checkpoint")
            if callable(fn):
                starter = lambda: _call_job(fn, mid, origin="panel")
            elif cp:
                starter = lambda: app.restore_job(mid, cp, origin="panel")
            else:
                await p.show_startup_options("No clean checkpoint is available.")
                return
            await p.start_job(starter, "Restoring last clean checkpoint", self._after)
        elif id == "reset-fresh":
            fn = getattr(app, "reset_to_fresh_install_job", None)
            cp = self.info.get("fresh_install_checkpoint")
            if callable(fn):
                starter = lambda: _call_job(fn, mid, origin="panel")
            elif cp:
                starter = lambda: app.restore_job(mid, cp, origin="panel")
            else:
                await p.show_startup_options("No fresh install checkpoint is available.")
                return
            await p.start_job(starter, "Resetting to fresh install", self._after)

    async def _after(self, job):
        p = self.panel
        if job.state != SUCCEEDED:
            await p.message("stop", "Recovery did not complete.", job.message,
                            then=lambda: p.show(CorruptDiskRecovery(p, self.info)))
            return
        mid = self._machine_id()
        m = self.app.machines.get(mid) if mid else None
        noun = _guest_noun(self.app, m)
        unit = "PC" if noun == "Windows" else "Mac"
        if self.app.settings.desired.get("startup.autostart"):
            await p.start_job(lambda: self.app.lifecycle_job("start", origin="panel"),
                              f"Starting {noun}", self._after_start)
        else:
            await p.show_startup_options(f"The {unit} disk was recovered.")

    async def _after_start(self, job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            await self.panel.show_startup_options(job.message)


class Unresponsive(Screen):
    doc_id = "unresponsive"

    def __init__(self, panel, detail: str):
        super().__init__(panel)
        self.detail = detail

    def doc(self):
        # Three buttons: wider than the default alert, or the first one is clipped.
        noun = _guest_noun(self.app)
        return ui.alert(self.doc_id, "caution", f"{noun} is not responding.", self.detail,
                        ui.buttons(ui.btn("force-shutdown", "Force Shut Down…"),
                                   ui.btn("force-restart", "Force Restart…"),
                                   ui.btn("cancel", f"Return to {noun}", default=True)),
                        extra=[ui.text(f"Unsaved changes may be lost if you force {noun} to stop.", "small")],
                        width=500)

    async def action(self, id, values):
        if id == "cancel":
            await self.panel.close()
        elif id == "force-restart":
            await self.panel.show(ConfirmForce(self.panel, "restart", back=self))
        elif id == "force-shutdown":
            await self.panel.show(ConfirmForce(self.panel, "shutdown", back=self))


class ConfirmForce(Screen):
    doc_id = "confirm-force"

    def __init__(self, panel, kind: str, back: Screen | None):
        super().__init__(panel)
        self.kind, self.back = kind, back

    def doc(self):
        noun = _guest_noun(self.app)
        if self.kind == "restart":
            msg, label = f"Force {noun} to restart?", "Force Restart"
        else:
            msg, label = f"Force {noun} to stop and shut down this computer?", "Force Shut Down"
        return ui.alert(self.doc_id, "stop", msg,
                        f"Unsaved changes may be lost. Use this only if {noun} is not responding.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("force", label)))

    async def action(self, id, values):
        if id == "cancel":
            if self.back:
                await self.panel.show(self.back)
            else:
                await self.panel.close()
            return
        noun = _guest_noun(self.app)
        if self.kind == "restart":
            await self.panel.start_job(lambda: self.app.lifecycle_job("force-restart", origin="panel"),
                                       f"Forcing {noun} to restart", self._after)
        else:
            await self.panel.start_job(lambda: self.app.lifecycle_job("force-stop", poweroff=True, origin="panel"),
                                       f"Forcing {noun} to stop", self._after)

    async def _after(self, job: Job):
        eid = (job.result or {}).get("evidence") if isinstance(job.result, dict) else None
        if job.state == SUCCEEDED:
            if self.kind == "restart":
                await self.panel.close()
            return
        await self.panel.message("stop", "The emulator could not be stopped.",
                                 f"{job.message} Evidence {eid}." if eid else job.message,
                                 then=self.panel.show_recovery)


class ForceRebootAlert(Screen):
    """Ctrl+Alt+Del → Force Reboot…: force restart Mac OS or force reboot the host."""
    doc_id = "force-reboot"

    def __init__(self, panel, back: Screen | None = None):
        super().__init__(panel)
        self.back = back

    def doc(self):
        active = bool(self.app.supervisor.active)
        noun = _guest_noun(self.app)
        return ui.alert(
            self.doc_id, "stop", "Force reboot or restart?",
            f"Unsaved changes in {noun} may be lost. Use Shut Down… first if {noun} is still responding.",
            ui.buttons(ui.btn("cancel", "Cancel", default=True),
                       ui.btn("force-restart-mac", f"Force Restart {noun}", disabled=not active),
                       ui.btn("force-reboot-host", "Force Reboot Computer")))

    async def action(self, id, values):
        if id == "cancel":
            if self.back:
                await self.panel.show(self.back)
            else:
                await self.panel.close()
            return
        noun = _guest_noun(self.app)
        if id == "force-restart-mac":
            await self.panel.start_job(lambda: self.app.lifecycle_job("force-restart", origin="panel"),
                                       f"Forcing {noun} to restart", self._after_mac)
        elif id == "force-reboot-host":
            await self.panel.start_job(lambda: self.app.host_job("reboot", force=True, origin="panel"),
                                       "Forcing computer to reboot", self._after_host)

    async def _after_mac(self, job: Job):
        eid = (job.result or {}).get("evidence") if isinstance(job.result, dict) else None
        if job.state == SUCCEEDED:
            await self.panel.close()
            return
        noun = _guest_noun(self.app)
        await self.panel.message("stop", f"{noun} could not be restarted.",
                                 f"{job.message} Evidence {eid}." if eid else job.message,
                                 then=self.panel.show_recovery)

    async def _after_host(self, job: Job):
        if job.state == SUCCEEDED:
            return
        await self.panel.message("stop", "The computer could not be rebooted.", job.message,
                                 then=self.panel.show_recovery)


class FailureAlert(Screen):
    doc_id = "failure"

    def __init__(self, panel, message, detail, evidence):
        super().__init__(panel)
        self.message, self.detail, self.evidence = message, detail, evidence

    def _missing_rom(self) -> tuple[str | None, Any]:
        sup = self.app.supervisor
        m = getattr(sup, "machine", None) or self.app.machines.get(self.app.settings.desired.get("machine.active"))
        return _missing_rom_for_machine(self.app, m), m

    def doc(self):
        extra = [ui.text(f"Evidence ID: {self.evidence}", "small")] if self.evidence else []
        miss, _ = self._missing_rom()
        if miss:
            buttons = ui.buttons(ui.btn("disk", "Startup Disk…"), ui.btn("get-rom", "Get ROM…", default=True))
        elif getattr(self.app.supervisor, "unavailable", None):
            # A Mac that can't start here (a 68k Mac without its emulator or ROM): another Mac,
            # or try again once the ROM was added on the web page.
            buttons = ui.buttons(ui.btn("disk", "Startup Disk…"), ui.btn("restart", "Try Again", default=True))
        else:
            buttons = ui.buttons(ui.btn("recovery", "Recovery…"), ui.btn("restart", "Restart", default=True))
        return ui.alert(self.doc_id, "stop", self.message, self.detail, buttons, extra=extra)

    async def action(self, id, values):
        if id == "recovery":
            await self.panel.show_recovery()
        elif id == "disk":
            await self.panel.show(StartupDisk(self.panel, back=self.panel.show_recovery))
        elif id == "get-rom":
            miss, m = self._missing_rom()
            if miss:
                from .g5_oobe import RomDownloadScreen
                await self.panel.show(RomDownloadScreen(
                    self.panel, kind=miss, back=lambda: self.panel.show(self),
                    on_ready=lambda: self.panel.start_job(
                        lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {_guest_noun(self.app, m)}", self._after),
                    machine_name=m.name if m else None,
                ))
        elif id == "restart":
            miss, m = self._missing_rom()
            if miss:
                from .g5_oobe import RomDownloadScreen
                await self.panel.show(RomDownloadScreen(
                    self.panel, kind=miss, back=lambda: self.panel.show(self),
                    on_ready=lambda: self.panel.start_job(
                        lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {_guest_noun(self.app, m)}", self._after),
                    machine_name=m.name if m else None,
                ))
                return
            await self.panel.start_job(lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {_guest_noun(self.app, m)}",
                                       self._after)

    async def _after(self, job: Job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            sup = self.app.supervisor
            if not isinstance(self.panel.screen, FailureAlert):
                f = sup.failure or {}
                await self.panel.show_failure(f"{_guest_noun(self.app)} could not start.", f.get("message") or job.message,
                                              f.get("evidence"))


class Stopped(Screen):
    doc_id = "stopped"

    def __init__(self, panel, message):
        super().__init__(panel)
        self.message = message

    def doc(self):
        noun = _guest_noun(self.app)
        return ui.alert(self.doc_id, "note", self.message, f"Start {noun} again, or power off this computer.",
                        ui.buttons(ui.btn("poweroff", "Power Off"), ui.btn("start", "Start Up", default=True)))

    async def action(self, id, values):
        noun = _guest_noun(self.app)
        if id == "start":
            m = self.app.machines.get(self.app.settings.desired.get("machine.active"))
            miss = _missing_rom_for_machine(self.app, m)
            if miss:
                from .g5_oobe import RomDownloadScreen
                await self.panel.show(RomDownloadScreen(
                    self.panel, kind=miss, back=lambda: self.panel.show(self),
                    on_ready=lambda: self.panel.start_job(
                        lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {noun}", self._after),
                    machine_name=m.name if m else None,
                ))
                return
            await self.panel.start_job(lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {noun}",
                                       self._after)
        elif id == "poweroff":
            await self.app.supervisor.poweroff("panel")
        elif id == "recovery":
            await self.panel.show_recovery()

    async def _after(self, job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            noun = _guest_noun(self.app)
            await self.panel.message("stop", f"{noun} could not start.", job.message, then=self.panel.show_recovery)


class PowerAlert(Screen):
    """The power question, as Mac OS asks it when you press the power key: Restart, Cancel or
    Shut Down (Mac OS shuts down cleanly first and the computer turns off).  ``back``: where
    Cancel goes (the RetroBoot window); without it Cancel closes the panel."""
    doc_id = "power"

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None):
        super().__init__(panel)
        self.back = back

    def doc(self):
        machine = getattr(self.app.supervisor, "machine", None)
        osx = bool(getattr(machine, "osx", False))
        winpc = bool(getattr(machine, "winpc", False))
        detail = None
        if self.app.supervisor.active:
            if winpc:
                detail = "Windows shuts down cleanly first."
            elif osx:
                detail = "Mac OS X shuts down first, as if you chose Shut Down from the Apple menu."
            elif guest_name(machine) == "Mac OS":
                detail = "Mac OS shuts down first, as if you chose Shut Down from the Special menu."
            else:
                detail = "The system shuts down first."
        return ui.alert(self.doc_id, "caution", "Do you want to shut down this computer?",
                        detail,
                        ui.buttons(ui.btn("restart", "Restart"), ui.btn("cancel", "Cancel"),
                                   ui.btn("shutdown", "Shut Down", default=True)))

    async def action(self, id, values):
        sup = self.app.supervisor
        if id == "cancel":
            await (self.back() if self.back else self.panel.close())
        elif sup.active or sup.launch_pending:
            # A running (or about to start) guest gets the ordinary clean path.
            kind = "restart" if id == "restart" else "shutdown"
            noun = _guest_noun(self.app)
            await self.panel.start_job(lambda: self.app.lifecycle_job(kind, poweroff=True, origin="panel"),
                                       "Shutting down" if kind == "shutdown" else f"Restarting {noun}",
                                       self._after, allow_force=True)
        elif id == "shutdown":
            await sup.poweroff("panel")
        elif id == "restart":
            await sup.reboot_host("panel")

    async def _after(self, job):
        if job.state != SUCCEEDED:
            await self.panel.show(Unresponsive(self.panel, job.message))


class KeepSetting(Screen):
    doc_id = "keep-setting"
    tick = 1.0
    guest_background_ok = False

    def __init__(self, panel, previous: Screen | None):
        super().__init__(panel)
        self.previous = previous

    def doc(self):
        pc = self.app.settings.pending_confirm_public()
        remaining = int(round(pc["remaining"])) if pc else 0
        # Revert is the default: if the new mode is unreadable, Return (or waiting) restores it.
        return ui.alert(self.doc_id, "caution", "Keep this display setting?",
                        f"The display returns to its previous setting in {remaining} seconds unless you click Keep.",
                        ui.buttons(ui.btn("keep", "Keep"), ui.btn("cancel", "Revert", default=True)))

    async def on_tick(self):
        if not self.app.settings.pending_confirm:
            return
        await self.panel.refresh()

    async def action(self, id, values):
        if id == "keep":
            try:
                await self.app.apply_engine.confirm("panel")
            except NothingToConfirm:
                if self.previous is not None:
                    self.previous.sync_from_settings()
                await self.panel.message(
                    "note", "The display setting was already restored.",
                    "Time ran out before Keep was clicked, so the previous setting is back.",
                    then=(lambda: self.panel.show(self.previous)) if self.previous else None,
                )
                return
            except Exception:
                log.exception("panel setting confirm failed")
                if self.previous is not None:
                    self.previous.sync_from_settings()
                    await self.panel.show(self.previous)
                else:
                    await self.panel.close()
        else:
            await self.app.apply_engine.revert_now("panel")
            if self.previous:
                self.previous.sync_from_settings()
                await self.panel.show(self.previous)
            else:
                await self.panel.close()


class Diagnostics(Screen):
    doc_id = "diagnostics"

    def __init__(self, panel):
        super().__init__(panel)
        self.addresses: list[str] = []
        self.app.loop.create_task(self._load())

    async def _load(self):
        self.addresses = await self.app.network.all_addresses()
        if self.panel.screen is self:
            await self.panel.refresh()

    def doc(self):
        from .g5_oobe import (
            format_3d_status_text,
            format_vram_label,
            get_host_graphics,
            sanitize_panel_text,
        )

        app = self.app
        sup = app.supervisor
        noun = guest_name(sup.machine)
        machine_label = {"Windows": "PC", "Mac OS": "Mac"}.get(noun, "Machine")
        windows = noun == "Windows"
        if windows:
            from ..machines import PackageCache
            from ..winpc import PACKAGE_BIN
            root = getattr(app.paths, "qemu_x86_package", None)
            pkg = PackageCache(root).summary() if root else {}
            binary = PACKAGE_BIN
        else:
            pkg = app.package.summary()
            binary = "bin/qemu-system-ppc"
        digest = (pkg.get("files") or {}).get(binary)
        hello = app.presenter.hello or {}
        timeline = {e["event"]: e["t"] for e in sup.timeline()}
        disp = app.presenter.display or {}
        mode = disp.get("mode") or []
        if not hello:
            display = "not connected"
        elif len(mode) >= 3:
            # Same wording as the installer's display check (the protocol version is not shown).
            display = f"{mode[0]} × {mode[1]} at {mode[2]} Hz, scale {disp.get('suggested_scale', 1)}×"
        else:
            display = "no display mode"
        sys_lines = [
            f"RetroBoot {__version__}",
            *(f"{k}: {v}" for k, v in app.computer_rows().items()),
            f"Emulator: QEMU {pkg.get('qemu') or 'not installed'}" + (f" ({digest[:12]})" if digest else ""),
            f"Display: {display}",
            f"{machine_label}: {sup.machine.name if sup.machine else 'none'} · {guest_status_text(app)}",
        ]
        if "guest_content" in timeline:
            name = guest_name(sup.machine, version=True)
            timing = f"{name} video at {timeline['guest_content']:.1f} s"
            finder = timeline.get("finder_detected", timeline.get("osx_finder_visible"))
            idle = timeline.get("guest_idle", timeline.get("mac_os_started"))
            if finder is not None and guest_name(sup.machine) == "Mac OS":
                timing += f", Finder detected at {finder:.1f} s"
            elif idle is not None:
                timing += f", idle at {idle:.1f} s"
            sys_lines.append("Startup: " + timing)
        sys_lines.append("Addresses: " + (", ".join(self.addresses) or "none"))
        last = app.diagnostics.last_evidence
        sys_lines.append(f"Last evidence ID: {last or 'none'}")

        host_gfx = get_host_graphics(app)
        cards = [c for c in (host_gfx.get("cards") or []) if isinstance(c, dict)]
        gfx_items: list = []
        if not cards:
            gfx_items.append(ui.text("Graphics card: Not detected"))
            gfx_items.append(ui.text("Graphics RAM: Not reported"))
        elif len(cards) == 1:
            card = cards[0]
            name = sanitize_panel_text(card.get("name")) or "Unknown graphics card"
            gfx_items.append(ui.text(f"Graphics card: {name}"))
            gfx_items.append(ui.text(f"Graphics RAM: {format_vram_label(card)}"))
        else:
            gfx_items.append(ui.text(f"Graphics cards ({len(cards)}):"))
            for idx, card in enumerate(cards, 1):
                name = sanitize_panel_text(card.get("name")) or f"Graphics card {idx}"
                gfx_items.append(ui.text(f"{idx}. {name} — Graphics RAM: {format_vram_label(card)}"))
        gfx_items.append(ui.text(format_3d_status_text(host_gfx=host_gfx)))

        items = [
            ui.group("System", [ui.text(l) for l in sys_lines]),
            ui.group("Graphics", gfx_items),
            ui.buttons(ui.btn("capture", "Capture Evidence"), ui.btn("cancel", "Done", default=True)),
        ]
        return ui.window(self.doc_id, "Diagnostics", items, width=520)

    async def action(self, id, values):
        if id == "cancel":
            await self.panel.show_recovery()
        elif id == "capture":
            await self.panel.start_job(lambda: self.app.bundle_job(origin="panel"), "Capturing evidence", self._after)

    async def _after(self, job):
        if job.state == SUCCEEDED:
            await self.panel.message("note", "Evidence captured.",
                                     f"Evidence ID {job.result['id']}. Download it from the web interface "
                                     "under Diagnostics.", then=lambda: self.panel.show(Diagnostics(self.panel)))
        else:
            await self.panel.message("caution", "Evidence could not be captured.", job.message,
                                     then=lambda: self.panel.show(Diagnostics(self.panel)))


class BatterySettings(Screen):
    doc_id = "battery"

    def __init__(self, panel):
        super().__init__(panel)
        self.caps = self.app.capabilities()
        self.values = {SHUTDOWN_SETTING: self.app.settings.applied.get(SHUTDOWN_SETTING, True)}
        if self.caps.get("lid_suspend"):
            for key in (*schema.LID_POWER_KEYS, schema.LID_EXTERNAL):
                self.values[key] = self.app.settings.applied.get(key, schema.BY_KEY[key].default)
        self.original = self.values.copy()

    def doc(self):
        setting = schema.BY_KEY[SHUTDOWN_SETTING]
        power = self.app.laptop.power
        pct = (power.get("battery") or {}).get("percent")
        reading = f"Battery gauge reads {pct}%." if pct is not None else "Battery level unavailable."
        lid = []
        if self.caps.get("lid_suspend"):
            for key, label in zip(schema.LID_POWER_KEYS, ("On battery:", "Plugged in:")):
                choices = schema.lid_choices(self.caps, self.original[key])
                lid.append(ui.popup(key, label, [(k, schema.LID_ACTIONS[k]) for k in choices], self.values[key]))
            ext = schema.LID_EXTERNAL
            lid.append(ui.checkbox(ext, schema.BY_KEY[ext].label, self.values[ext]))
            lid.append(ui.text("Sleep keeps your session in memory. Keep running turns off only the built-in display.", "small"))
            if self.caps.get("lid_mac_sleep") or "sleep" in self.original.values():
                lid.append(ui.text("Sleep Mac OS only leaves the computer awake. It requires a classic PowerBook guest.", "small"))
        return ui.window(self.doc_id, "Battery", [
            ui.text(reading),
            ui.group("When I close the lid", lid) if lid else None,
            ui.checkbox(SHUTDOWN_SETTING, setting.label, self.values[SHUTDOWN_SETTING]),
            ui.text(setting.help, "small"),
            ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)),
        ], width=490)

    async def change(self, id, value):
        if id in self.values:
            self.values[id] = value

    async def action(self, id, values):
        if id == "save":
            for key, value in values.items():
                await self.change(key, value)
            changes = {k: v for k, v in self.values.items() if v != self.original[k]}
            try:
                if changes:
                    await self.app.apply_engine.change_and_apply(changes)
            except schema.ValidationError as exc:
                await self.panel.message("caution", "Could not save battery settings.",
                                         " ".join(exc.fields.values()), then=self.panel.show_recovery)
                return
        await self.panel.show_recovery()


class SpeedLimit(Screen):
    """Live emulator CPU speed limiter (cpulimit.py)."""

    doc_id = "speed-limit"
    tick = 1.0

    def __init__(self, panel, back=None):
        super().__init__(panel)
        self.back = back
        self.cpu = hostinfo.HostCpu()
        self.cpu.sample()
        self.error: str | None = None

    def doc(self):
        app, sup = self.app, self.app.supervisor
        s = schema.BY_KEY["machine.cpu_limit"]
        cap_avail = bool(app.capabilities().get("cpu_limit"))
        cur = app.settings.desired.get("machine.cpu_limit", s.default)
        opts = [(str(c), s.choice_labels[c]) for c in s.choices]
        cores = os.cpu_count()
        mac = None
        if sup.active and not sup.paused:
            try:
                mac = sup._guest_load().utilization(mono(), 2.0)
            except Exception:  # noqa: BLE001 -- a bar only
                mac = None
        host = self.cpu.sample()
        m = sup.machine if sup.active and sup.machine is not None else sup.active_machine()
        idle = "Paused" if sup.paused else "Not running" if not sup.active else None
        noun = _guest_noun(app, m)
        items: list = [
            ui.text(s.help.replace("Mac OS", noun), "small"),
            ui.meters(
                ui.meter(m.name if m else noun, f"{round(mac * 100)}%" if mac is not None else idle, mac,
                         "winpc" if noun == "Windows" else "mac"),
                ui.meter(
                    f"All {cores} processors" if cores and cores > 1 else "Processor",
                    f"{round(host * 100)}%" if host is not None else None,
                    host,
                    "chip",
                ),
            ),
            ui.popup("machine.cpu_limit", "Emulator CPU limit:", opts, str(cur), disabled=not cap_avail),
        ]
        if not cap_avail:
            items.append(ui.text("CPU speed limiting is not available on this RetroBoot.", "small"))
        else:
            cpulim = getattr(app, "cpulimit", None)
            info = cpulim.public() if cpulim is not None and callable(getattr(cpulim, "public", None)) else {}
            if info.get("waiting_for_boot"):
                items.append(ui.text(f"{noun} is starting at full speed. The CPU limit engages after startup.", "small"))
            elif info.get("active") and info.get("effective_quota"):
                items.append(ui.text(f"Currently limiting emulator to {info['effective_quota']} CPU quota.", "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(ui.buttons(ui.btn("done", "Done", default=True)))
        return ui.window(self.doc_id, "Speed Limit", items, width=500)

    async def change(self, id, value):
        if id != "machine.cpu_limit":
            return
        if not self.app.capabilities().get("cpu_limit"):
            return
        try:
            pct = int(value)
        except (TypeError, ValueError):
            return
        self.error = None
        if pct != self.app.settings.desired.get("machine.cpu_limit"):
            try:
                await self.app.apply_engine.change_and_apply({"machine.cpu_limit": pct}, origin="panel")
            except schema.ValidationError as exc:
                self.error = "; ".join(exc.fields.values())
        if self.panel.screen is self:
            await self.panel.refresh()

    async def action(self, id, values):
        if "machine.cpu_limit" in (values or {}):
            await self.change("machine.cpu_limit", values["machine.cpu_limit"])
        if id in ("done", "cancel", "ok"):
            back = self.back or self.panel.show_recovery
            await back()


_VM_MODEL_TOKENS = (
    "virtualbox",
    "qemu",
    "kvm",
    "vmware",
    "parallels",
    "bochs",
    "virtual",
    "hyper-v",
    "xen",
)

VM_NAT_NOTE = (
    "Virtual machine NAT (10.0.2.15) blocks browser access and retroboot.local "
    "from the host. Switch the VM network to Bridged Adapter (or forward port 443) "
    "to open Web Access."
)


def is_vm_nat_only(primary: str | None, addresses: list[str] | None, model: str | None = None) -> bool:
    """Return True when the host only has a VM NAT address (10.0.2.15)."""
    if primary != "10.0.2.15":
        return False
    if not all(a.startswith("10.0.2.") for a in (addresses or [primary]) if a):
        return False
    if model and not any(tok in model.lower() for tok in _VM_MODEL_TOKENS):
        return False
    return True


class NetworkWeb(Screen):
    doc_id = "network-web"
    tick = 5.0
    pairing_visible = True

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None):
        super().__init__(panel)
        self.back = back
        self.addresses: list[str] = []
        self.primary: str | None = None
        self.wifi_hw: dict | None = None
        self.app.pairing.current_code()
        self.app.loop.create_task(self._load())

    async def _load(self):
        self.addresses = await self.app.network.all_addresses()
        self.primary = await self.app.network.primary_address()
        if self.addresses and callable(getattr(self.app, "prefetch_timezone", None)):
            self.app.prefetch_timezone()
        try:
            self.wifi_hw = await self.app.network.wifi_hardware()
        except Exception:
            self.wifi_hw = None
        if self.panel.screen is self:
            await self.panel.refresh()

    async def on_tick(self):
        await self._load()

    def doc(self):
        app = self.app
        web_on = app.settings.applied["management.web"] == "on"
        host = app.settings.applied["management.hostname"]
        url = app.web.url_for(self.primary) if self.primary else None
        items = []
        if not web_on:
            items.append(ui.text("Web management is off.", "emphasis"))
        elif not url:
            items.append(ui.text("This computer is not connected to a network.", "emphasis"))
            items.append(ui.text("Connect an Ethernet cable or join a Wi-Fi network."))
        else:
            code, left = app.pairing.current_code()
            mins = max(1, int(left // 60 + (1 if left % 60 else 0)))
            fp_lines = ui.format_fingerprint(app.web.fingerprint)
            info = [ui.text("On your phone or computer, open:"), ui.text(url, "emphasis"),
                    ui.text(f"or https://{app.mdns.display_name(host)}/", "small"),
                    ui.text("Pairing code:"), ui.text(" ".join(code), "large"),
                    ui.text(f"Valid for {mins} more {'minute' if mins == 1 else 'minutes'}.", "small")]
            if fp_lines:
                info.append(ui.text("Certificate SHA-256:", "small"))
                info += [ui.text(line, "small") for line in fp_lines]
            matrix = qr_matrix(url)
            items.append(ui.columns(ui.group("Web Access", info), ui.qr(matrix)) if matrix else ui.group("Web Access", info))
            if is_vm_nat_only(self.primary, self.addresses, getattr(getattr(app, "platform", None), "model", None)):
                items.append(ui.text(VM_NAT_NOTE, "small"))
            if len(self.addresses) > 1:
                items.append(ui.text("Other addresses: " + ", ".join(a for a in self.addresses if a != self.primary),
                                     "small"))
            items.append(ui.text(f"Paired devices: {len(app.pairing.devices())}", "small"))
        if self.wifi_hw or app.capabilities().get("wifi"):
            wifi_hint = ("Click Wi-Fi to choose the wireless network this computer uses."
                         if _guest_noun(app) != "Mac OS" else
                         "AirPort: Join Wi-Fi with Wi-Fi…; Mac OS AirPort shares this host connection.")
            items.append(ui.text(wifi_hint, "small"))
        webproxy = getattr(app, "webproxy", None)
        if webproxy and webproxy.available():
            on = app.settings.applied.get("network.web_proxy") == "on"
            bypass = app.settings.applied.get("network.web_proxy_bypass")
            n_bypass = len(bypass) if isinstance(bypass, list) else 0
            view = app.settings.applied.get("network.web_proxy_view", "auto")
            view_label = schema.BY_KEY["network.web_proxy_view"].choice_labels.get(view, "Automatic")
            summary = f"Modern Web Helper: On ({view_label}" + (f", {n_bypass} whitelisted)" if n_bypass else ")")
            items.append(ui.text(summary if on else "Modern Web Helper: Off", "small"))
        items.append(ui.checkbox("web", "Allow web management", web_on))
        items.append(ui.buttons(ui.btn("wifi", "Wi-Fi…"), ui.btn("webhelper", "Web Helper…"),
                                ui.btn("newcode", "New Code", disabled=not web_on),
                                ui.btn("cancel", "Done", default=True)))
        return ui.window(self.doc_id, "Network & Web Access", items, width=560)

    async def change(self, id, value):
        if id == "web":
            await self.app.apply_engine.change_and_apply({"management.web": "on" if value else "off"})
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await (self.back() if self.back else self.panel.show_recovery())
        elif id == "newcode":
            self.app.pairing.current_code(regenerate=True)
            await self.panel.refresh()
        elif id == "wifi":
            await self.panel.show(WiFi(self.panel, back=lambda: self.panel.show(NetworkWeb(self.panel, self.back))))
        elif id == "webhelper":
            await self.panel.show(WebHelper(self.panel, back=lambda: self.panel.show(NetworkWeb(self.panel, self.back))))


class WebHelper(Screen):
    """Modern Web Helper (retroboot/webproxy.py): on/off, view, old home pages, search,
    local network.  Everything applies at once; Mac OS keeps running.  The redirect list
    itself is edited on the web page (Network)."""

    doc_id = "web-helper"
    tick = 5.0
    KEYS = ("network.web_proxy", "network.web_proxy_view", "network.web_proxy_homepages",
            "network.web_proxy_search", "network.web_proxy_lan")

    def __init__(self, panel, back=None):
        super().__init__(panel)
        self.back = back
        self.values = {k: self.app.settings.desired.get(k) for k in self.KEYS}

    async def on_tick(self):
        await self.app.webproxy.refresh()
        if self.panel.screen is self:
            await self.panel.refresh()

    def status(self) -> list:
        wp = self.app.webproxy.public()
        state = wp.get("state")
        if not wp.get("available"):
            return [ui.text("This RetroBoot does not include the Modern Web Helper.", "emphasis")]
        if state == "running":
            pages = ((wp.get("stats") or {}).get("counts") or {}).get("pages") or 0
            detail = "Browsers can open secure sites through this computer."
            if pages:
                detail += f" {pages} {'page' if pages == 1 else 'pages'} so far."
            return [ui.text("Modern Web Helper is on.", "emphasis"), ui.text(detail, "small")]
        if state == "failed":
            return [ui.text("The Modern Web Helper is not working.", "emphasis"),
                    ui.text(wp.get("error") or "RetroBoot keeps trying to start it again.", "small")]
        if state in ("starting", "stopping"):
            return [ui.text("Modern Web Helper is starting…" if state == "starting" else "Modern Web Helper is stopping…",
                            "emphasis")]
        return [ui.text("Modern Web Helper is off.", "emphasis"),
                ui.text(f"{_guest_noun(self.app)} connects to web sites directly. Most of today's sites won't open in its browsers.",
                        "small")]

    def doc(self):
        v = self.values
        available = self.app.webproxy.available()
        on = v["network.web_proxy"] == "on"
        items = self.status() + [
            ui.checkbox("network.web_proxy", "Use the Modern Web Helper", on, disabled=not available),
            ui.group("Web Pages", [
                ui.popup("network.web_proxy_view", "Page view:",
                         list(schema.BY_KEY["network.web_proxy_view"].choice_labels.items()),
                         v["network.web_proxy_view"], disabled=not (available and on)),
                ui.checkbox("network.web_proxy_homepages", "Open old home pages at System 7 Today",
                            bool(v["network.web_proxy_homepages"]), disabled=not (available and on)),
                ui.popup("network.web_proxy_search", "Search page:",
                         list(schema.BY_KEY["network.web_proxy_search"].choice_labels.items()),
                         v["network.web_proxy_search"], disabled=not (available and on)),
                ui.checkbox("network.web_proxy_lan", "Allow pages on the local network",
                            bool(v["network.web_proxy_lan"]), disabled=not (available and on)),
            ]),
            ui.text("Changes take effect immediately. Sites on the whitelist open directly. "
                    "Manage redirects in Web Settings.", "small"),
            ui.buttons(ui.btn("bypass", "Whitelist…", disabled=not (available and on)),
                       ui.btn("cancel", "Cancel"), ui.btn("ok", "OK", default=True, disabled=not available)),
        ]
        return ui.window(self.doc_id, "Modern Web Helper", items, width=520)

    async def change(self, id, value):
        if id not in self.values:
            return
        if id == "network.web_proxy":
            value = "on" if value in (True, "on", "true", 1) else "off"
        elif id in ("network.web_proxy_homepages", "network.web_proxy_lan"):
            value = value in (True, "on", "true", 1)
        changed = self.values[id] != value
        self.values[id] = value
        if changed and id == "network.web_proxy":
            await self.panel.refresh()       # the other controls follow the switch

    async def action(self, id, values):
        back = self.back or self.panel.show_recovery
        if id == "cancel":
            await back()
            return
        if id == "bypass":
            await self.panel.show(WebHelperBypass(self.panel, back=lambda: self.panel.show(WebHelper(self.panel, self.back))))
            return
        for k, v in (values or {}).items():
            await self.change(k, v)
        changes = {k: v for k, v in self.values.items() if v != self.app.settings.desired.get(k)}
        if not changes:
            await back()
            return
        try:
            await self.app.apply_engine.change_and_apply(changes, origin="panel")
        except schema.ValidationError as exc:
            await self.panel.message("caution", "Some settings are not valid.", "; ".join(exc.fields.values()),
                                     then=lambda: self.panel.show(self))
            return
        await back()


class WebHelperBypass(Screen):
    """Manage sites the Modern Web Helper passes through untouched."""
    doc_id = "web-helper-bypass"

    def __init__(self, panel, back=None):
        super().__init__(panel)
        self.back = back
        self.selected: str | None = None
        self.draft = ""
        self.error: str | None = None

    def _hosts(self) -> list[str]:
        val = self.app.settings.desired.get("network.web_proxy_bypass")
        return list(val) if isinstance(val, list) else []

    def doc(self):
        hosts = self._hosts()
        if self.selected not in hosts:
            self.selected = None
        rows = [ui.row(h, h) for h in hosts]
        items = [
            ui.text("Sites on this whitelist pass straight through untouched: no page rewriting, "
                    "no image conversion, no HTTPS upgrade, and no home page redirect.", "small"),
            ui.lst("hosts", rows, self.selected, rows=6),
            ui.field("host", "Add site:", self.draft, placeholder="example.com", max_length=253),
            ui.buttons(ui.btn("add", "Add"),
                       ui.btn("remove", "Remove", disabled=self.selected is None),
                       ui.btn("defaults", "Use Defaults")),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(ui.buttons(ui.btn("done", "Done", default=True)))
        return ui.window(self.doc_id, "Web Helper Whitelist", items, width=520)

    async def change(self, id, value):
        if id == "hosts":
            self.selected = str(value) if value else None
            self.error = None
            await self.panel.refresh()
        elif id == "host":
            self.draft = str(value or "")

    async def action(self, id, values):
        if values and "host" in values:
            self.draft = str(values["host"] or "")
        if id == "done":
            await (self.back() if self.back else self.panel.show_recovery())
            return
        hosts = self._hosts()
        if id == "add":
            raw = self.draft.strip()
            if not raw:
                self.error = "Enter a site name such as example.com."
                await self.panel.refresh()
                return
            try:
                norm = schema.validate_bypass_hosts([raw])[0]
                updated = hosts if norm in hosts else hosts + [norm]
                await self.app.apply_engine.change_and_apply({"network.web_proxy_bypass": updated}, origin="panel")
            except (ValueError, schema.ValidationError) as exc:
                self.error = exc.fields.get("network.web_proxy_bypass") if isinstance(exc, schema.ValidationError) else str(exc)
                await self.panel.refresh()
                return
            self.draft = ""
            self.selected = norm
            self.error = None
            await self.panel.refresh()
        elif id == "remove":
            if self.selected not in hosts:
                return
            updated = [h for h in hosts if h != self.selected]
            await self.app.apply_engine.change_and_apply({"network.web_proxy_bypass": updated}, origin="panel")
            self.selected = None
            self.error = None
            await self.panel.refresh()
        elif id == "defaults":
            defaults = list(schema.BY_KEY["network.web_proxy_bypass"].default)
            await self.app.apply_engine.change_and_apply({"network.web_proxy_bypass": defaults}, origin="panel")
            self.selected = None
            self.error = None
            await self.panel.refresh()


async def _maybe_await(res: Any) -> Any:
    return await res if inspect.isawaitable(res) else res


def _cups_available(cups: Any) -> tuple[bool, str | None]:
    """Handle both ``(bool, reason)`` (real CupsManager) and plain ``bool``."""
    if cups is None or not callable(getattr(cups, "available", None)):
        return False, "CUPS is not installed on this computer."
    try:
        res = cups.available()
    except Exception as exc:
        return False, str(exc)
    if isinstance(res, tuple):
        ok = bool(res[0]) if res else False
        reason = str(res[1]) if len(res) > 1 and res[1] else None
        return ok, reason
    return bool(res), None


async def _apply_printer_settings(app: "Hostd", changes: dict[str, Any]) -> None:
    if not changes:
        return
    ctx = app.validation_context() if callable(getattr(app, "validation_context", None)) else None
    if hasattr(app.settings, "set_desired_and_applied"):
        try:
            app.settings.set_desired_and_applied(changes, ctx)
        except schema.ValidationError as exc:
            if all(v == "Unknown setting." for v in exc.fields.values()):
                app.settings.desired.update(changes)
                app.settings.applied.update(changes)
            else:
                raise
    else:
        app.settings.desired.update(changes)
        app.settings.applied.update(changes)
    engine = getattr(app, "apply_engine", None) or getattr(app, "apply", None)
    fn = getattr(engine, "apply_live_keys", None) if engine is not None else None
    if callable(fn):
        await _maybe_await(fn(list(changes)))


_RESERVED_PRINTER_NAMES = frozenset({"pdf", "print-to-pdf", "retroboot", "lp", "default", "raw", "all"})


def _sanitize_printer_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (raw or "").strip()).strip("_-")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = "Printer" + (("_" + cleaned) if cleaned else "")
    slug = cleaned[:48].rstrip("_-") or "Printer"
    if slug.lower() in _RESERVED_PRINTER_NAMES:
        slug = f"{slug[:40]}_printer"
    return slug


def _printer_uri(protocol: str, host: str) -> str:
    h = (host or "").strip()
    if "://" in h:
        return h
    proto = (protocol or "ipp").strip().lower()
    if proto == "socket":
        return f"socket://{h}:9100"
    if proto == "lpd":
        return f"lpd://{h}:515/auto"
    if proto == "ipps":
        return f"ipps://{h}:631/ipp/print"
    return f"ipp://{h}:631/ipp/print"


async def _cups_add_printer(cups: Any, *, name: str, uri: str, driver: str, description: str) -> str:
    kwargs = {"name": name, "uri": uri, "driver": driver, "description": description}
    fn = cups.add_printer
    try:
        sig = inspect.signature(fn)
        accepts_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        call_kw = kwargs if accepts_varkw else {k: v for k, v in kwargs.items() if k in sig.parameters}
        res = await _maybe_await(fn(**call_kw))
    except TypeError:
        res = await _maybe_await(fn(name, uri))
    if isinstance(res, dict) and res.get("name"):
        return str(res["name"])
    return name


class Printers(Screen):
    """Virtual LaserWriter output & Linux CUPS printers (RetroBootWindow -> Printers…)."""
    doc_id = "printers"
    tick = 5.0

    def __init__(self, panel: "Panel", back: Callable[[], Awaitable[None]] | None = None,
                 notice: str | None = None):
        super().__init__(panel)
        self.back = back
        self.notice = notice
        self.error: str | None = None
        self.printers: list[dict] = []
        self.cups_available = False
        self.cups_reason: str | None = None
        self.selected: str | None = str(self.app.settings.applied.get("printer.target") or "pdf")
        self._load_sync_or_schedule()

    def _load_sync_or_schedule(self) -> None:
        cups = getattr(self.app, "cups", None)
        self.cups_available, self.cups_reason = _cups_available(cups)
        if self.cups_available and callable(getattr(cups, "list_printers", None)):
            try:
                got = cups.list_printers()
                if inspect.isawaitable(got):
                    if getattr(self.app, "loop", None) is not None:
                        self.app.loop.create_task(self._finish_load(got))
                    return
                self.printers = [dict(p) for p in (got or []) if isinstance(p, dict) and p.get("name")]
            except Exception:
                self.printers = []
        else:
            self.printers = []

    async def _finish_load(self, awaitable) -> None:
        try:
            got = await awaitable
            self.printers = [dict(p) for p in (got or []) if isinstance(p, dict) and p.get("name")]
        except Exception:
            self.printers = []
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    async def _load(self) -> None:
        cups = getattr(self.app, "cups", None)
        self.cups_available, self.cups_reason = _cups_available(cups)
        if self.cups_available and callable(getattr(cups, "list_printers", None)):
            try:
                got = await _maybe_await(cups.list_printers())
                self.printers = [dict(p) for p in (got or []) if isinstance(p, dict) and p.get("name")]
            except Exception:
                self.printers = []
        else:
            self.printers = []

    async def on_tick(self) -> None:
        await self._load()
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def _active_output_label(self, target: str) -> str:
        if not target or target == "pdf":
            return "Save as PDF (RetroBoot Share)"
        if target.startswith("cups:"):
            qname = target[5:]
            hit = next((p for p in self.printers if p.get("name") == qname), None)
            if hit:
                return str(hit.get("description") or hit.get("name") or qname)
            return qname
        return target

    def _is_winpc(self) -> bool:
        return _guest_noun(self.app) == "Windows"

    def doc(self):
        s = self.app.settings.applied
        enabled = bool(s.get("printer.enabled", False))
        target = str(s.get("printer.target") or "pdf")
        keep_pdf = bool(s.get("printer.keep_pdf", False))
        winpc = self._is_winpc()
        printer_srv = getattr(self.app, "printer", None)
        pub = printer_srv.public() if printer_srv is not None and callable(getattr(printer_srv, "public", None)) else {}
        running = bool(pub.get("running", enabled))
        status_word = "Running" if (enabled and running) else ("Enabled" if enabled else "Off")
        active_label = self._active_output_label(target)

        rows = [ui.row("pdf", "Save as PDF (RetroBoot Share)",
                       "RetroBoot Share/Printed PDFs" if winpc else "Saves PDFs into RetroBoot Share/Printed PDFs",
                       "printer", checked=(target == "pdf"))]
        for p in self.printers:
            tid = f"cups:{p['name']}"
            label = str(p.get("description") or p["name"])
            state = p.get("state") or "idle"
            uri = p.get("uri") or ""
            detail = f"{state} · {uri}" if uri else str(state)
            rows.append(ui.row(tid, label, detail, "printer", checked=(target == tid)))

        valid_ids = {r["id"] for r in rows}
        if self.selected not in valid_ids:
            self.selected = target if target in valid_ids else "pdf"

        header_name = "RetroBoot Print to PDF" if winpc else "Color LaserWriter 12/600 PS"
        off_text = "Printing is turned off." if winpc else "Mac printing is turned off."
        if winpc:
            sup = self.app.supervisor
            machine = sup.machine if sup.active else startup_machine(self.app)
            hint_text = (("Windows prints via “RetroBoot Print to PDF” (10.0.2.2:9100)."
                          if guest_name(machine, version=True) == "Windows 98 SE" else
                          "Use a PostScript driver in Windows with the print service at 10.0.2.2:9100.") if enabled else
                         "Check “Enable printing” below to print to PDF or a configured printer.")
        else:
            hint_text = ("Mac OS 9 auto-adds “RetroBoot Printer” (10.0.2.2, AppleTalk off)." if enabled else
                         "Check “Enable Mac printing” below to print from Mac OS to PDF or a configured printer.")
        enable_label = "Enable printing" if winpc else "Enable Mac printing"
        use_label = "Use Printer" if winpc else "Use for Mac"

        items = [
            ui.columns(
                ui.icon("printer", 32),
                ui.stack(
                    ui.text(f"{header_name}: {status_word}", "emphasis"),
                    ui.text(f"Active output: {active_label}" if enabled else off_text, "small"),
                    ui.text(hint_text, "small"),
                ),
            ),
            ui.checkbox("enabled", enable_label, enabled),
            ui.lst("target", rows, self.selected, rows=5),
        ]
        if not self.cups_available:
            items.append(ui.text(self.cups_reason or
                                 "CUPS is not installed on this computer. Print to PDF in RetroBoot Share still works.",
                                 "small"))
        items.append(ui.checkbox("keep_pdf", "Also save PDF copy", keep_pdf, disabled=not enabled))
        if self.notice:
            items.append(ui.text(self.notice, "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        is_cups_sel = bool(self.selected and self.selected.startswith("cups:") and self.cups_available)
        items.append(ui.buttons(
            ui.btn("use", use_label, disabled=not self.selected or self.selected == target),
            ui.btn("test", "Test Page", disabled=(not self.selected) or (not enabled)),
            ui.btn("remove", "Remove…", disabled=not is_cups_sel),
        ))
        items.append(ui.buttons(
            ui.btn("discover", "Find Printers…", align="left", disabled=not self.cups_available),
            ui.btn("add", "Add by IP…", align="left", disabled=not self.cups_available),
            ui.btn("cancel", "Done", default=True),
        ))
        return ui.window(self.doc_id, "Printers", items, width=540)

    async def change(self, id, value):
        self.error = None
        winpc = self._is_winpc()
        if id == "target":
            self.selected = str(value) if value else None
            await self.panel.refresh()
        elif id == "keep_pdf":
            await _apply_printer_settings(self.app, {"printer.keep_pdf": bool(value)})
            self.notice = "PDF copy in RetroBoot Share enabled." if value else "PDF copy in RetroBoot Share turned off."
            await self.panel.refresh()
        elif id == "enabled":
            on = bool(value)
            await _apply_printer_settings(self.app, {"printer.enabled": on})
            if on:
                sup = getattr(self.app, "supervisor", None)
                running_guest = bool(sup and getattr(sup, "active", False))
                auto_setup = bool(self.app.settings.applied.get("printer.mac_auto_setup", True))
                if winpc:
                    self.notice = "Printing enabled."
                else:
                    self.notice = ("Mac printing enabled. Restart Mac OS to auto-add “RetroBoot Printer”."
                                   if running_guest and auto_setup else "Mac printing enabled.")
            else:
                self.notice = "Printing turned off." if winpc else "Mac printing turned off."
            await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        back = self.back or p.show_recovery
        self.error = None
        if id == "cancel":
            await back()
            return
        if values and "target" in values and values["target"]:
            self.selected = str(values["target"])
        sel = self.selected
        if id == "use" and sel:
            await _apply_printer_settings(self.app, {"printer.target": sel})
            noun = "Windows" if self._is_winpc() else "Mac OS"
            self.notice = f"{noun} now prints to {self._active_output_label(sel)}."
            await p.refresh()
        elif id == "test" and sel:
            await self._test_page(sel)
        elif id == "discover" and self.cups_available:
            await p.show(PrinterDiscover(p, back=lambda: p.show(Printers(p, self.back))))
        elif id == "add" and self.cups_available:
            await p.show(PrinterAddManual(p, back=lambda: p.show(Printers(p, self.back))))
        elif id == "remove" and sel and sel.startswith("cups:") and self.cups_available:
            qname = sel[5:]
            info = next((x for x in self.printers if x.get("name") == qname), {"name": qname})
            await p.show(PrinterConfirmRemove(p, info, back=lambda: p.show(Printers(p, self.back))))

    async def _test_page(self, sel: str) -> None:
        printer_srv = getattr(self.app, "printer", None)
        cups = getattr(self.app, "cups", None)
        qname = "pdf" if sel == "pdf" else sel[5:] if sel.startswith("cups:") else sel
        try:
            if printer_srv is not None and callable(getattr(printer_srv, "print_test_page", None)):
                await _maybe_await(printer_srv.print_test_page(qname, __version__))
            elif qname != "pdf" and cups is not None and callable(getattr(cups, "print_pdf", None)):
                await _maybe_await(cups.print_pdf(qname, b"%PDF-1.4\n%%EOF\n", "RetroBoot Test Page"))
            else:
                self.error = "Test page printing is not available."
                await self.panel.refresh()
                return
            self.notice = ("Test page saved to RetroBoot Share/Printed PDFs."
                           if qname == "pdf" else f"Test page sent to “{self._active_output_label(sel)}”.")
        except Exception as exc:
            self.error = f"Test page failed: {exc}"
        await self.panel.refresh()


class PrinterDiscover(Screen):
    """Discover nearby network/AirPrint and USB printers via CUPS."""
    doc_id = "printer-discover"

    def __init__(self, panel: "Panel", back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.back = back
        self.items: list[dict] | None = None
        self.selected: str | None = None
        self.scanning = True
        self.set_target = True
        self.error: str | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._scan())

    def _item_id(self, d: dict) -> str:
        return str(d.get("id") or d.get("uri") or d.get("name") or "")

    async def _scan(self) -> None:
        self.scanning = True
        self.error = None
        cups = getattr(self.app, "cups", None)
        try:
            if cups is None or not callable(getattr(cups, "discover", None)):
                self.items = []
            else:
                try:
                    found = await _maybe_await(cups.discover(timeout=8.0))
                except TypeError:
                    found = await _maybe_await(cups.discover())
                self.items = [dict(d) for d in (found or []) if isinstance(d, dict)]
        except Exception as exc:
            self.items = []
            self.error = f"Discovery failed: {exc}"
        self.scanning = False
        if self.items:
            avail = [d for d in self.items if not d.get("already_added")]
            pick = avail[0] if avail else self.items[0]
            self.selected = self._item_id(pick)
        else:
            self.selected = None
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def _find(self, item_id: str | None) -> dict | None:
        if not item_id or not self.items:
            return None
        return next((d for d in self.items if self._item_id(d) == item_id), None)

    def doc(self):
        items = [ui.text("Looking for nearby network and USB printers." if self.scanning else
                         "Choose a discovered printer to add to RetroBoot.")]
        if self.scanning and self.items is None:
            items += [ui.text("Searching…"), ui.progress(None)]
        elif self.items:
            rows = []
            for d in self.items:
                iid = self._item_id(d)
                name = str(d.get("name") or d.get("model") or d.get("address") or "Printer")
                parts = [str(d.get("transport") or "network").upper()]
                if d.get("address"):
                    parts.append(str(d["address"]))
                elif d.get("uri"):
                    parts.append(str(d["uri"]))
                if d.get("already_added"):
                    parts.append("Added")
                rows.append(ui.row(iid, name, " · ".join(parts), "printer", disabled=bool(d.get("already_added"))))
            items.append(ui.lst("printer", rows, self.selected, rows=5))
            items.append(ui.checkbox("set_target", f"Use as {_guest_noun(self.app)} default printer", self.set_target))
        else:
            items.append(ui.text("No printers were found. Try Rescan or Add by IP….", "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        sel = self._find(self.selected)
        can_add = bool(sel and not sel.get("already_added") and not self.scanning)
        items.append(ui.buttons(
            ui.btn("rescan", "Rescan", align="left", disabled=self.scanning),
            ui.btn("cancel", "Back"),
            ui.btn("add", "Add Printer", default=True, disabled=not can_add),
        ))
        return ui.window(self.doc_id, "Find Printers", items, width=520)

    async def change(self, id, value):
        if id == "printer":
            self.selected = str(value) if value else None
            self.error = None
            await self.panel.refresh()
        elif id == "set_target":
            self.set_target = bool(value)

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        if id == "rescan":
            self.items = None
            self.scanning = True
            await self.panel.refresh()
            await self._scan()
            return
        if id == "add":
            if values and "set_target" in values:
                self.set_target = bool(values["set_target"])
            sel = self._find((values or {}).get("printer") or self.selected)
            if not sel or sel.get("already_added"):
                return
            cups = getattr(self.app, "cups", None)
            if cups is None:
                self.error = "CUPS is not available."
                await self.panel.refresh()
                return
            qname = _sanitize_printer_name(str(sel.get("name") or sel.get("model") or "Printer"))
            try:
                added = await _cups_add_printer(
                    cups,
                    name=qname,
                    uri=str(sel.get("uri") or ""),
                    driver="auto",
                    description=str(sel.get("model") or sel.get("name") or qname),
                )
                if self.set_target:
                    await _apply_printer_settings(self.app, {"printer.target": f"cups:{added}"})
            except Exception as exc:
                self.error = f"Could not add printer: {exc}"
                await self.panel.refresh()
                return
            await self.back()


class PrinterAddManual(Screen):
    """Add a CUPS printer manually by IP address, hostname, or URI."""
    doc_id = "printer-add"

    def __init__(self, panel: "Panel", back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.back = back
        self.name = ""
        self.host = ""
        self.protocol = "ipp"
        self.driver = "auto"
        self.set_target = True
        self.error: str | None = None

    def doc(self):
        items = [
            ui.text("Enter the printer’s IP address, hostname, or full URI."),
            ui.field("name", "Printer Name:", self.name, placeholder="Office_LaserJet", max_length=64),
            ui.field("host", "IP / Hostname:", self.host, placeholder="192.168.1.50", max_length=253),
            ui.popup("protocol", "Protocol:", [
                ("ipp", "IPP (631)"),
                ("socket", "AppSocket / JetDirect (9100)"),
                ("lpd", "LPD (515)"),
                ("ipps", "IPPS (631)"),
            ], self.protocol),
            ui.popup("driver", "Driver:", [
                ("auto", "Automatic (Driverless)"),
                ("generic_ps", "Generic PostScript"),
                ("generic_pcl", "Generic PCL"),
                ("raw", "Raw Queue"),
            ], self.driver),
            ui.checkbox("set_target", f"Also set for {_guest_noun(self.app)}", self.set_target),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("add", "Add", default=True)))
        return ui.window(self.doc_id, "Add Printer by Address", items, width=480, focus="host")

    async def change(self, id, value):
        self.error = None
        if id == "name":
            self.name = str(value or "")
        elif id == "host":
            self.host = str(value or "")
        elif id == "protocol":
            self.protocol = str(value or "ipp")
        elif id == "driver":
            self.driver = str(value or "auto")
        elif id == "set_target":
            self.set_target = bool(value)

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        if id != "add":
            return
        if values:
            for k in ("name", "host", "protocol", "driver", "set_target"):
                if k in values:
                    await self.change(k, values[k])
        host = self.host.strip()
        if not host:
            self.error = "Enter an IP address, hostname, or URI."
            await self.panel.refresh()
            return
        cups = getattr(self.app, "cups", None)
        if cups is None:
            self.error = "CUPS is not available."
            await self.panel.refresh()
            return
        uri = _printer_uri(self.protocol, host)
        raw_name = self.name.strip() or host
        qname = _sanitize_printer_name(raw_name)
        try:
            added = await _cups_add_printer(
                cups,
                name=qname,
                uri=uri,
                driver=self.driver,
                description=raw_name,
            )
            if self.set_target:
                await _apply_printer_settings(self.app, {"printer.target": f"cups:{added}"})
        except Exception as exc:
            self.error = f"Could not add printer: {exc}"
            await self.panel.refresh()
            return
        await self.back()


class PrinterConfirmRemove(Screen):
    """Confirm removing a configured Linux CUPS printer."""
    doc_id = "printer-confirm-remove"

    def __init__(self, panel: "Panel", printer: dict, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.printer = dict(printer or {})
        self.back = back

    def doc(self):
        qname = str(self.printer.get("name") or "")
        label = str(self.printer.get("description") or qname)
        active = self.app.settings.applied.get("printer.target") == f"cups:{qname}"
        detail = (f"Queue “{qname}” will be removed. {_guest_noun(self.app)} printing will switch back to Save as PDF."
                  if active else f"Queue “{qname}” will be removed from RetroBoot.")
        return ui.alert(self.doc_id, "caution", f"Remove printer “{label}”?", detail,
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("remove", "Remove")))

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        if id != "remove":
            return
        qname = str(self.printer.get("name") or "")
        cups = getattr(self.app, "cups", None)
        if cups is not None and callable(getattr(cups, "remove_printer", None)):
            try:
                await _maybe_await(cups.remove_printer(qname))
            except Exception as exc:
                await self.panel.message("caution", "The printer could not be removed.", str(exc), then=self.back)
                return
        if self.app.settings.applied.get("printer.target") == f"cups:{qname}":
            await _apply_printer_settings(self.app, {"printer.target": "pdf"})
        await self.back()


def wifi_secured(net: dict) -> bool:
    return str(net.get("security") or "open").strip().lower() not in ("", "open", "--", "none")


def wifi_bars(signal: Any) -> int:
    """Signal bars as the web page shows them (1-4 for any network the scan saw)."""
    try:
        s = int(signal)
    except (TypeError, ValueError):
        return 0
    return 4 if s > 75 else 3 if s > 50 else 2 if s > 25 else 1


def _profile_ssid(ssid: str) -> str:
    """How network.py names RetroBoot's own profiles ("RetroBoot " + this), to recognise them."""
    return re.sub(r"[^A-Za-z0-9 _.-]", "_", ssid)[:40]


class WiFi(Screen):
    """Wi-Fi networks, AirPort-menu style: the joined network has a check mark and comes first,
    and one click on another network joins it (a password dialog for a secured one)."""
    doc_id = "wifi"

    def __init__(self, panel, back, joined: str | None = None, networks: list[dict] | None = None):
        super().__init__(panel)
        self.back = back
        self.state: dict | None = None
        self.networks: list[dict] = list(networks or [])
        self.selected: str | None = None   # chosen with the keyboard (or a join that was cancelled)
        self.joined = joined               # just joined: trust it until a scan says otherwise
        self.busy = True
        self.error: str | None = None
        self.app.loop.create_task(self._load(scan=True))

    async def _load(self, scan: bool):
        self.busy = True
        try:
            self.state = await self.app.network.wifi_state()
            if self.state["available"] and scan:
                self.networks = await self.app.network.scan()
                self.error = None
                if any(n.get("in_use") for n in self.networks):
                    self.joined = None
        except NetworkError as exc:
            self.error = str(exc)
        except (OSError, asyncio.TimeoutError):
            self.error = "Could not scan for Wi-Fi networks. Try again or use Ethernet."
        self.busy = False
        if self.panel.screen is self:
            await self.panel.refresh()

    def connected(self) -> str | None:
        """SSID of the network this computer is on now, if any."""
        if self.joined:
            return self.joined
        for n in self.networks:
            if n.get("in_use"):
                return n["ssid"]
        st = self.state or {}
        cur = st.get("ssid") if st.get("connected") else None
        if not cur:
            return None
        for n in self.networks:
            if n["ssid"] == cur or _profile_ssid(n["ssid"]) == cur:
                return n["ssid"]
        return cur

    def ordered(self) -> list[dict]:
        cur = self.connected()
        return sorted(self.networks, key=lambda n: (n["ssid"] != cur, -int(n.get("signal") or 0), n["ssid"].lower()))

    def find(self, net_id: str | None) -> dict | None:
        return next((n for n in self.networks if n["id"] == net_id), None)

    def pending(self) -> dict | None:
        """A selected network that is not the joined one: the default button joins it."""
        net = self.find(self.selected)
        return net if net and net["ssid"] != self.connected() else None

    def doc(self):
        items = []
        avail = bool(self.state and self.state["available"])
        if self.state is None and self.error:
            items.append(ui.text(self.error))
        elif self.state is None:
            items.append(ui.text("Looking for Wi-Fi networks…"))
            items.append(ui.progress(None))
        elif not avail:
            items.append(ui.text("No Wi-Fi hardware", "emphasis"))
            items.append(ui.text("No adapter detected. Click Scan Again after connecting an adapter, or use Ethernet."))
        else:
            cur = self.connected()
            status = f"Connected to “{cur}”." if cur else "Not connected to a Wi-Fi network."
            if self.networks:
                hint = "Click a network to join it."
            elif self.busy:
                hint = "Looking for networks…"
            else:
                hint = "No networks found. Click Scan Again to look again."
            items.append(ui.columns(ui.icon("wifi", 32), ui.stack(ui.text(status, "emphasis"), ui.text(hint))))
            rows = [ui.row(n["id"], n["ssid"], checked=n["ssid"] == cur, signal=wifi_bars(n.get("signal")),
                           lock=wifi_secured(n))
                    for n in self.ordered()]
            items.append(ui.lst("network", rows, self.selected if self.find(self.selected) else None, rows=6,
                                activate="click"))
            if self.busy:
                items.append(ui.progress(None))
            if self.error:
                items.append(ui.text(self.error, "small"))
        scan = ui.btn("scan", "Scan Again", disabled=self.busy, align="left")
        if self.pending():
            buttons = ui.buttons(scan, ui.btn("cancel", "Done"), ui.btn("join", "Join…", default=True))
        else:
            buttons = ui.buttons(scan, ui.btn("cancel", "Done", default=True))
        items.append(buttons)
        return ui.window(self.doc_id, "Wi-Fi", items, width=480)

    async def change(self, id, value):
        if id == "network":
            had = self.pending()
            self.selected = value
            if bool(had) != bool(self.pending()):
                await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
        elif id == "scan":
            self.app.loop.create_task(self._load(scan=True))
            await self.panel.refresh()
        elif id in ("network", "join"):
            # "network": one click on a row; "join": Return or the Join… button.
            net = self.find(values.get("network") or self.selected)
            if not net:
                return
            if net["ssid"] == self.connected():
                self.selected = None   # already joined: nothing to do
                await self.panel.refresh()
                return
            self.selected = net["id"]
            if wifi_secured(net):
                await self.panel.show(WiFiJoin(self.panel, net, self))
            else:
                await join_wifi(self, net, None)

    async def reopen(self, joined: str | None = None) -> None:
        """Back to a freshly scanned list (after a join, so the check mark moves)."""
        fresh = WiFi(self.panel, self.back, joined=joined, networks=self.networks)
        fresh.state = fresh.state or self.state
        await self.panel.show(fresh)


async def join_wifi(wifi: WiFi, net: dict, psk: str | None) -> None:
    """Join with progress, then say how it went before returning to the list."""
    panel, app, ssid = wifi.panel, wifi.app, net["ssid"]
    app.redactor.add(psk)

    async def after(job):
        if job.state == SUCCEEDED:
            if callable(getattr(app, "prefetch_timezone", None)):
                app.prefetch_timezone()
            await panel.message("note", f"Connected to “{ssid}”.",
                                "RetroBoot will join this network automatically from now on.",
                                then=lambda: wifi.reopen(joined=ssid))
            return
        detail = job.message if job.message and job.message != "Could not join the network." else None
        if wifi_secured(net):
            retry = lambda: panel.show(WiFiJoin(panel, net, wifi))  # noqa: E731 - try the password again
        else:
            retry = lambda: panel.show(wifi)  # noqa: E731
        await panel.message("caution", f"Could not join “{ssid}”.", detail, then=retry)

    await panel.start_job(lambda: app.wifi_job("connect", ssid=ssid, psk=psk, origin="panel"),
                          f"Joining “{ssid}”…", after)


class WiFiJoin(Screen):
    """The password dialog. The password is never put back into a document: "Show password"
    is drawn by the panel itself (checkbox "reveals"), and hostd only reads it on Join."""
    doc_id = "wifi-join"

    def __init__(self, panel, net: dict, wifi: WiFi):
        super().__init__(panel)
        self.net, self.wifi = net, wifi
        self.error: str | None = None

    def doc(self):
        ssid = self.net["ssid"]
        items = [ui.columns(ui.icon("wifi", 32),
                            ui.stack(ui.text(f"The network “{ssid}” requires a password.", "emphasis"),
                                     ui.text("Type the password, then click Join."))),
                 ui.field("psk", "Password:", "", secure=True, max_length=64),
                 ui.checkbox("show", "Show password", False, reveals="psk")]
        if self.error:
            items.append(ui.text(self.error, "small"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("join", "Join", default=True)))
        return ui.window(self.doc_id, "Wi-Fi", items, width=440, focus="psk")

    async def action(self, id, values):
        if id == "cancel":
            await self.panel.show(self.wifi)
            return
        if id != "join":
            return
        psk = values.get("psk") or ""
        if not psk:
            self.error = "Type the password for this network."
        elif not (8 <= len(psk) <= 63 or len(psk) == 64):
            self.error = "Wi-Fi passwords are 8 to 63 characters."
        else:
            self.error = None
        if self.error:
            await self.panel.refresh()   # same document: the panel keeps what was typed
            return
        await join_wifi(self.wifi, self.net, psk)


SIZE_LABELS = {"auto": "Best for this display"}
STARTUP_CHIME_LABELS = {
    "auto": "Automatic (by Mac model)",
    "os9": "Mac OS 9",
    "quadra": "Quadra",
    "powermac": "Power Mac",
    "macii": "Mac II",
    "se": "Macintosh SE",
    "off": "Off",
}
GAMEPAD_MODE_LABELS = {
    "arrows": "Arrow keys",
    "wasd": "WASD",
    "pippin": "AppleJack (Pippin)",
    "off": "Off",
}
_OPTIONAL_SETTING_TYPES = {
    "audio.startup_chime": str,
    "audio.output": str,
    "display.g5_graphics": str,
    "display.g5_gl_mode": str,
    "input.gamepad_mode": str,
    "input.pippin_stick_mode": str,
    "input.pippin_keyboard_mode": bool,
    "input.natural_scroll": bool,
}


def _choice_items(key: str, fallback: dict[str, str]) -> list[tuple[str, str]]:
    s = schema.BY_KEY.get(key)
    if s and s.choice_labels:
        return [(str(k), str(v)) for k, v in s.choice_labels.items()]
    if s and s.choices:
        return [(str(c), fallback.get(str(c), str(c))) for c in s.choices]
    return list(fallback.items())


class DisplaySound(Screen):
    """Display & Sound, laid out like Mac OS 9's Monitors control panel (D051, phase 2): its
    display picture and bevel buttons across the top (Monitor, Sound, Keyboard pages), and
    Sound's Main Volume along the bottom.  The volume and Mute apply at once, as in Mac OS;
    everything else waits for Apply (and the 15-second question for a new display mode).
    Apply keeps the window open so settings can be tried one after another;
    Close leaves it, and reads Cancel while there are changes Apply hasn't saved."""
    doc_id = "display-sound"
    PAGES = ("monitor", "sound", "keyboard", "pi-display", "screens")
    HEIGHT = 415   # the Monitor page on a desktop (laptops and tilt sensors add rows and grow it)

    def __init__(self, panel, back=None, page: str = "monitor"):
        super().__init__(panel)
        self.back = back
        self.page = page if page in self.PAGES else "monitor"
        self.values = dict(self.app.settings.desired)
        self.pi_display = self.app.rpi_display.public()
        self.pi_profile = self.pi_display.get("pending") or self.pi_display.get("trial") or self.pi_display.get("profile") or "auto"
        speakers = getattr(self.app, "speakers", None)
        # Gemini PDA: speakers or headphones only (a hostd state, not a setting: speakers.py)
        self.speaker_output = speakers.output if speakers is not None and speakers.enabled else None
        self.error: str | None = None
        self.notice: str | None = None     # "Changes applied.", until the next change
        self._refreshed = False

    def sync_from_settings(self) -> None:
        for key in ("display.host_mode", "display.second_mode", "display.main_port"):
            self.values[key] = self.app.settings.desired.get(key, "auto")

    def _reload(self) -> None:
        """After Apply: the window shows what is now saved (on the same page)."""
        self.values = dict(self.app.settings.desired)
        self.pi_display = self.app.rpi_display.public()
        self.pi_profile = self.pi_display.get("pending") or self.pi_display.get("trial") or self.pi_display.get("profile") or "auto"
        speakers = getattr(self.app, "speakers", None)
        self.speaker_output = speakers.output if speakers is not None and speakers.enabled else None

    def _changes(self) -> dict:
        return {k: v for k, v in self.values.items()
                if k in schema.BY_KEY and v != self.app.settings.desired.get(k)}

    def _unapplied(self) -> bool:
        """Changes made in this window that Apply hasn't saved (the volume and Mute apply at once)."""
        speakers = getattr(self.app, "speakers", None)
        return bool(self._changes()) or bool(self.speaker_output and speakers is not None and
                                             self.speaker_output != speakers.output)

    def _sound_outputs(self) -> list[tuple[str, str]]:
        cur = str(self.values.get("audio.output") or "auto")
        fn = getattr(self.app, "list_audio_outputs", None)
        items: list[dict] = []
        try:
            if callable(fn):
                items = list(fn() or [])
            else:
                from .. import audio
                if hasattr(audio, "list_outputs"):
                    items = list(audio.list_outputs(active_output=cur) or [])
        except Exception:
            items = []
        opts: list[tuple[str, str]] = []
        seen: set[str] = set()
        for o in items:
            if not isinstance(o, dict):
                continue
            oid = str(o.get("id") or "")
            if not oid or (not o.get("available", True) and oid != cur) or oid in seen:
                continue
            seen.add(oid)
            opts.append((oid, str(o.get("label") or oid)))
        if "auto" not in seen:
            opts.insert(0, ("auto", "Automatic"))
            seen.add("auto")
        if cur not in seen:
            opts.append((cur, cur))
        return opts

    async def _test_sound(self) -> None:
        output = str(self.values.get("audio.output") or "auto")
        chime = str(self.values.get("audio.startup_chime") or "auto")
        vol = self.app.settings.applied.get("audio.volume", 70)
        laptop = getattr(self.app, "laptop", None)
        muted = bool(laptop.muted) if laptop is not None and getattr(laptop, "can_mute", False) else False
        sup = self.app.supervisor
        m = self.app.machines.get(self.values.get("machine.active"))
        family = "quadra800" if m is not None and m.quadra else "powermac"
        res: dict | None = None
        try:
            if callable(getattr(self.app, "test_sound", None)):
                got = self.app.test_sound(output=output)
                res = await got if inspect.isawaitable(got) else got
            elif callable(getattr(sup, "test_sound", None)):
                got = sup.test_sound(output=output)
                res = await got if inspect.isawaitable(got) else got
            else:
                from .. import audio
                if hasattr(audio, "test_sound"):
                    res = await asyncio.to_thread(
                        audio.test_sound, output=output, chime_setting=chime, family=family, volume=vol, muted=muted
                    )
        except Exception as exc:
            self.error = f"Sound test failed: {exc}"
            await self.panel.refresh()
            return
        if isinstance(res, dict) and res.get("ok") is False:
            self.error = res.get("error") or "The sound test could not play on this output."
        else:
            self.error = None
        await self.panel.refresh()

    def _display_family(self) -> str | None:
        """The family of the Mac whose screen these settings shape (the applied startup
        Mac): a 68k Mac's can be 512 x 384 (display.py)."""
        try:
            m = self.app.supervisor.active_machine()
        except Exception:  # noqa: BLE001 - no machine yet
            m = None
        return getattr(m, "family", None) or ("quadra800" if getattr(m, "quadra", False) else None)

    def _monitor_page(self, v: dict, caps: dict) -> list:
        app = self.app
        mode = app.display_mode()
        family = self._display_family()
        from .. import winpc
        windows = family == "winpc"
        current = getattr(app.supervisor, "machine", None) if app.supervisor.active else None
        pc = (current or app.supervisor.active_machine()) if windows else None
        native_size = winpc.resize_note(pc)
        desktop = None
        if winpc.native_311(pc):
            key = "display.win311_size"
            desktop = ui.lst(key, [ui.row(k, label) for k, label in schema.BY_KEY[key].choice_labels.items()],
                             v.get(key, "auto"), rows=6, scrollbar=True)
        # Monitors' Color Depth group: Sharp/Smooth beside the pixel sizes (each with the Mac
        # screen it gives on this display; sizes the display can't use are dimmed, and the
        # note under them says why).
        gfx = app.graphics.ui_context()
        running_radeon = getattr(app.graphics, "running_winpc_radeon", None) if current else None
        scale_ctx = schema.ValidationContext(display_mode=mode, display_family=family, values=v, graphics=gfx,
                                             win311_native=winpc.native_311(pc),
                                             radeon_panel_modes=winpc.panel_modes(pc, radeon=running_radeon))
        choices = schema.pixel_scale_choices(scale_ctx)
        match = scale_ctx.win311_native and v.get("display.win311_size", "auto") == "auto"
        sizes = [ui.row(c["value"], "Automatic" if c["value"] == "auto" else c["label"].split(" — ")[0] +
                        (f"  {c['size'][0]} × {c['size'][1]}" if (not windows or match) and c.get("size") and not c.get("disabled") else ""),
                        disabled=bool(c.get("disabled"))) for c in choices]
        auto = next((c["label"] for c in choices if c["value"] == "auto"), "")
        note = schema.fixed_size_note(v, mode, family=family) or (
            auto.replace("Automatic (", "Automatic: ").rstrip(")")
            if v["display.pixel_scale"] == "auto" and "(" in auto else None)
        startup_mac = app.machines.get(v.get("machine.active"))
        target = osx_target(startup_mac, {"mode": mode}, v)
        if target and mode:
            note = f"Request {target[0]} × {target[1]} for OS X"
        if windows:
            surface = getattr(app.supervisor, "guest_surface", None) if app.supervisor.active else None
            note = f"Windows is using {surface[0]} × {surface[1]}." if surface else None
            if scale_ctx.win311_native:
                target = win311_geometry({"mode": mode}, v.get("display.win311_size", "auto"), v["display.pixel_scale"])
                if not surface or tuple(surface) != target:
                    note = (f"Now {surface[0]} × {surface[1]}. " if surface else "") + f"Next start {target[0]} × {target[1]}."
        why = schema.pixel_scale_reason(mode, schema.pixel_scale_family(scale_ctx),
                                        panel_modes=scale_ctx.radeon_panel_modes)
        pixel = ui.group("Pixel Size", [
            ui.columns(dict(ui.radio("display.scaling", "", [("integer", "Sharp"), ("fit", "Smooth")], v["display.scaling"]),
                            width=84),
                       ui.lst("display.pixel_scale", sizes, v["display.pixel_scale"], rows=5, scrollbar=False)),
            ui.text(note, "small") if note else None,
            ui.text(why, "small") if why else None])
        # Monitors' Resolution group: "Show:" becomes this computer's display mode, above
        # the Mac screen sizes.
        modes = app.host_modes()
        mode_opts = [("auto", "Automatic")] + [(m, m.replace("x", " × ").replace("@", " @ ") + " Hz") for m in modes]
        if v["display.host_mode"] not in dict(mode_opts):
            mode_opts.append((v["display.host_mode"], v["display.host_mode"]))
        main_display = None
        if caps.get("internal_display"):
            # Laptops: which display Mac OS takes its screen size from (the other mirrors it).
            outputs = (app.presenter.display or {}).get("outputs") or []
            external = any(not o.get("internal") for o in outputs)
            main_display = ui.popup("display.primary", "Main:", list(schema.BY_KEY["display.primary"].choice_labels.items()),
                                    v.get("display.primary", "internal"), disabled=not external)
        # 512 x 384 (the 12" RGB display's) only for a 68k Mac; shown dimmed while another Mac
        # still has it stored (it uses 640 x 480; the note above says so).
        screens = [ui.row(s, SIZE_LABELS.get(s, s.replace("x", " × ")),
                          disabled=s == SIZE_68K and family not in M68K_FAMILIES)
                   for s in schema.guest_size_choices(family, v["display.guest_size"])]
        resolution = ui.group("Resolution", [
            main_display,
            ui.text("Connect an external display to choose it.", "small")
            if main_display is not None and main_display.get("disabled") else None,
            ui.popup("display.host_mode", "Display:", mode_opts, v["display.host_mode"],
                     disabled=not caps.get("display_modes")),
            desktop if desktop else ui.text(native_size, "small") if native_size else
            ui.lst("display.guest_size", screens, v["display.guest_size"], rows=len(screens), scrollbar=False)])
        # 3D acceleration (ARCHITECTURE 4.9): offered only when this computer, the emulator and
        # this Mac's disk can use it; otherwise disabled with the reason.  A 68k startup Mac
        # (quadra.py) never has the card: the choice is left out.
        quadra = startup_mac is not None and startup_mac.quadra
        is_winpc = startup_mac is not None and getattr(startup_mac, "winpc", False)
        is_g5 = startup_mac is not None and getattr(startup_mac, "family", None) == "powermac-g5"
        from .g5_oobe import (
            CARD_TO_ROM_KIND,
            format_3d_status_text,
            g5_host_gl_status,
            g5_wizard_eligible,
            get_host_graphics,
            rom_available,
            sanitize_panel_text,
        )
        osx_g5_ready = is_g5 or (
            startup_mac is not None and getattr(startup_mac, "osx", False)
            and g5_wizard_eligible(app, guest_os=(startup_mac.meta or {}).get("guest_os"),
                                   os_version=(startup_mac.meta or {}).get("os_version"))
        )
        rotation = [ui.popup("display.rotation", "Rotation:", list(schema.ROTATION_LABELS.items()),
                             str(v.get("display.rotation", "auto")))]
        if caps.get("accelerometer"):   # rotation (ARCHITECTURE 4.5): Rotation Lock only with a tilt sensor
            rotation.append(ui.checkbox("display.rotation_lock", "Rotation Lock", bool(v.get("display.rotation_lock")),
                                        disabled=v.get("display.rotation", "auto") != "auto"))
        if is_g5:
            g5_card = str(v.get("display.g5_graphics", "ati-radeon9800"))
            g5_gl = str(v.get("display.g5_gl_mode", "on"))
            gl_st = g5_host_gl_status(app)
            rom_kind = CARD_TO_ROM_KIND.get(g5_card)
            rom_ok = rom_available(app, rom_kind) if rom_kind else True
            g5_note = format_3d_status_text(gl_st, host_gfx=get_host_graphics(app))
            graphics = ui.stack(
                ui.popup("display.g5_graphics", "G5 Graphics:", [
                    ("ati-radeon9800", "ATI Radeon 9800 (Recommended)"),
                    ("ati-radeon7000", "ATI Radeon 7000"),
                    ("standard", "Standard VGA"),
                ], g5_card),
                ui.popup("display.g5_gl_mode", "3D Mode:", [
                    ("on", "Full GL (Recommended)"),
                    ("fast", "Fast"),
                    ("off", "Software (Off)"),
                ], g5_gl, disabled=g5_card == "standard"),
                ui.text(g5_note, "small"),
                ui.buttons(ui.btn("g5-download-rom", "ROM Setup…" if rom_ok else "Download ROM…", align="left"))
                if rom_kind else None,
            )
        else:
            ati_on = v.get("display.graphics", "standard") == "ati-radeon"
            if not gfx.get("available"):
                gfx_note = sanitize_panel_text(gfx.get("message")) or gfx.get("message")
            elif getattr(startup_mac, "osx", False):
                gfx_note = "Quartz Extreme and OpenGL. Choose the desktop size in Mac OS X Displays."
            elif ati_on and (app.presenter.display or {}).get("mode"):
                from .. import graphics as gfxpolicy
                w, h = gfxpolicy.mac_screen(app.presenter.display, v, app.graphics.exact())   # with the sizes chosen here
                gfx_note = f"Mac OS uses {w} × {h} with the ATI Radeon. Takes effect when Mac OS restarts."
            else:
                gfx_note = "For 3D games and programs. Takes effect when Mac OS restarts."
            graphics = None if (quadra or is_winpc) else ui.stack(
                ui.checkbox("display.graphics", "3D acceleration (ATI Radeon)", ati_on,
                            disabled=not gfx.get("available") and not ati_on),
                ui.text(gfx_note, "small") if gfx_note else None,
                ui.buttons(ui.btn("g5-download-rom", "Radeon 9800 ROM…", align="left"))
                if osx_g5_ready else None)
        if desktop:
            graphics = ui.text(native_size, "small")
        elif windows and not native_size:
            graphics = ui.text("Live resizing needs RBDISP9X in Windows. Games can use their own resolution.", "small")
        return [ui.columns(pixel, resolution), ui.columns(ui.stack(*rotation), graphics)]

    def _screens_page(self, v: dict, caps: dict) -> list:
        ctx = self.app.validation_context()

        def menu(key, label):
            spec = schema.BY_KEY[key].describe(ctx)
            opts = [(c["value"], c["label"]) for c in spec["choices"]]
            if v[key] not in dict(opts):
                opts.append((v[key], f'{v[key]} (disconnected)'))
            return ui.popup(key, label, opts, v[key], disabled=not spec["available"])

        items = [menu("display.main_port", "Main connector:"),
                 menu("display.second_mode", "Second display:")]
        if self._display_family() == "quadra800" and schema.BY_KEY["display.desktop"].describe(ctx)["available"]:
            items.extend([menu("display.desktop", "Two displays:"),
                          menu("display.second_size", "Second Mac screen:"),
                          menu("display.second_scaling", "Scaling:"),
                          menu("display.arrangement", "Position:"),
                          ui.text("Extend requires System 7.5.5 or Mac OS 8.1. Connect both displays before "
                                  "starting the Mac. Match Position to the Mac’s Monitors layout.", "small")])
        else:
            items.append(ui.text("Connected displays mirror this system.", "small"))
        return items

    def _pi_display_page(self, v: dict, caps: dict) -> list:
        d = self.app.rpi_display.public()
        if not d.get("available"):
            return [ui.text(d.get("message") or "Display presets are unavailable on this startup card.")]
        labels = {p["id"]: p["label"] for p in d.get("profiles", [])}
        note = next((p.get("note") for p in d.get("profiles", []) if p["id"] == self.pi_profile), "")
        items = [ui.popup("pi-display.profile", "Display:", list(labels.items()), self.pi_profile,
                          disabled=bool(d.get("trial"))),
                 ui.text(note, "small") if note else None]
        if d.get("trial"):
            items += [ui.text("Trying " + labels.get(d["trial"], d["trial"]) + "."),
                      ui.text("Click Keep Display to use it at every start. Otherwise the next start uses the previous display.", "small"),
                      ui.buttons(ui.btn("pi-display.previous", "Use Previous Next Start"),
                                 ui.btn("pi-display.keep", "Keep Display", default=True))]
        else:
            items += [ui.text("Choose a display and click Try Next Start. Restart Computer to try it.", "small"),
                      ui.buttons(ui.btn("pi-display.try", "Try Next Start"),
                                 ui.btn("pi-display.restart", "Restart Computer", disabled=not d.get("restart_required")))]
        if d.get("restart_required"):
            items.append(ui.text("A computer restart is required. Restarting the guest alone does not change the display.", "small"))
        items.append(ui.text("If startup stops before RetroBoot opens, use another computer to copy auto.txt from retroboot/displays to retroboot/display.txt on the SD card.", "small"))
        return [ui.group("Raspberry Pi Display", items)]

    def _sound_page(self, v: dict, caps: dict) -> list:
        chime_opts = _choice_items("audio.startup_chime", STARTUP_CHIME_LABELS)
        output_opts = self._sound_outputs()
        noun = _guest_noun(self.app)
        return [ui.group("Sound Output", [
            ui.checkbox("audio.enabled", f"Play {noun} sound", v["audio.enabled"]),
            ui.text(f"Takes effect when {noun} restarts.", "small"),
            ui.popup("audio.startup_chime", "Startup chime:", chime_opts, str(v.get("audio.startup_chime", "auto")))
            if noun != "Windows" else None,
            ui.popup("audio.output", "Sound output:", output_opts, str(v.get("audio.output", "auto"))),
            ui.popup("speakers.output", "Output:", [("speaker", "Speakers and headphones"),
                                                    ("headphones", "Headphones only")], self.speaker_output)
            if self.speaker_output else None,
            ui.buttons(ui.btn("test-sound", "Test Sound", align="left"))])]

    def _touch_devices_text(self) -> str | None:
        presenter = getattr(self.app, "presenter", None)
        inp = getattr(presenter, "input", None) or {}
        devs = inp.get("touch_devices") or []
        parts = []
        for t in devs:
            if not isinstance(t, dict):
                continue
            name = str(t.get("name") or "").strip()
            kind = ("Display pen" if t.get("direct") else "Graphics tablet") if t.get("kind") == "pen" else "Touchscreen"
            label = f"{name} ({kind})" if name else kind
            if t.get("output"):
                label += f" on {t['output']}"
            parts.append(label)
        return "Detected: " + ", ".join(parts) if parts else None

    def _keyboard_page(self, v: dict, caps: dict) -> list:
        speed = schema.BY_KEY["input.pointer_speed"]
        swap = bool(v.get("input.swap_command_option"))
        gamepad_opts = _choice_items("input.gamepad_mode", GAMEPAD_MODE_LABELS)
        touch_items: list = []
        if caps.get("touch"):
            touch_text = self._touch_devices_text()
            if touch_text:
                touch_items.append(ui.text(touch_text, "small"))
            touch_items += [
                ui.checkbox("input.touch_gestures", "Touch gestures",
                            bool(v.get("input.touch_gestures", True))),
                ui.text("Hold or 2-finger tap for menus, 2-finger scroll, 3-finger tap for RetroBoot menu.", "small"),
                ui.popup("input.touch_transform", "Touchscreen orientation:",
                         _choice_items("input.touch_transform", schema.TOUCH_TRANSFORM_LABELS),
                         str(v.get("input.touch_transform", "none"))),
            ]
        noun = _guest_noun(self.app)
        mac_keys = [] if noun == "Windows" else [
            ui.popup("input.swap_command_option", "Command key:",
                     [("mac", "Mac-style (Win = Command)"), ("pc", "PC-style (Alt = Command)")],
                     "pc" if swap else "mac"),
            ui.text("Press Alt+Q to quit or Alt+S to save (Windows key = Option)." if swap else
                    "Press Windows+Q to quit or Windows+S to save (Alt = Option).", "small"),
        ]
        return [ui.group("Keyboard and Mouse", [
            *mac_keys,
            ui.popup("input.recovery_chord", "Recovery keys:",
                     list(schema.BY_KEY["input.recovery_chord"].choice_labels.items()), v["input.recovery_chord"]),
            ui.text(schema.RECOVERY_KEY_NOTES[v["input.recovery_chord"]].replace("Mac OS", noun), "small")
            if v["input.recovery_chord"] in schema.RECOVERY_KEY_NOTES else None,
            ui.slider(speed.key, "Pointer speed:", float(v[speed.key]), *speed.range, speed.step, unit="×"),
            ui.popup("input.gamepad_mode", "Game controller:", gamepad_opts, str(v.get("input.gamepad_mode", "arrows"))),
            # Leave room for Tap to click even when touch controls add a scrollbar.
            ui.columns(
                dict(ui.checkbox("input.legacy_mouse", "Legacy mouse tracking", v["input.legacy_mouse"]), width=168),
                dict(ui.checkbox("input.natural_scroll", "Natural scrolling", bool(v.get("input.natural_scroll"))), width=133),
                ui.checkbox("input.tap_to_click", "Tap to click", bool(v.get("input.tap_to_click", True))),
            ),
            ui.columns(
                dict(ui.text("Mouse DPI:"), width=100),
                ui.field("input.mouse_dpi", "", str(v["input.mouse_dpi"]), max_length=6, width=80),
                ui.text("0 = automatic", "small"),
            ),
            ui.checkbox("input.pen_pressure", "Drawing tablet pressure (requires Mac OS 9 Wacom driver)",
                        bool(v.get("input.pen_pressure")))
            if self._display_family() == "powermac" and not self.app.supervisor.active_machine().osx else None,
            *touch_items])]

    def doc(self):
        app = self.app
        v = self.values
        caps = app.capabilities()
        pages = [("monitor", "Monitor", "monitor_page"), ("sound", "Sound", "sound_page"),
                 ("keyboard", "Keyboard", "keyboard")]
        if (len((app.presenter.display or {}).get("outputs") or []) > 1 or self._display_family() == "quadra800"
                or v.get("display.main_port", "auto") != "auto" or self.page == "screens"):
            pages.append(("screens", "Displays", "display"))
        if self.app.rpi_display.enabled:
            pages.append(("pi-display", "Pi Display", "display"))
        win98 = getattr(app, "active_ui_theme", lambda: "platinum")() == "win98"
        tabs = ui.bevels("page", pages, self.page)
        if win98:
            items = [ui.band([ui.at(tabs, 8, 8)], 33, rule="bottom")]
        else:
            items = [ui.band([ui.at(ui.icon("display", 64), 10, 4),
                              ui.at(tabs, 89, 10)], 76, rule="bottom")]
        items += {"monitor": self._monitor_page, "sound": self._sound_page, "screens": self._screens_page,
                  "keyboard": self._keyboard_page, "pi-display": self._pi_display_page}[self.page](v, caps)
        from .. import winpc
        native311 = winpc.native_311(app.machines.get(app.settings.applied.get("machine.active")))
        pending = app.settings.pending_by_policy(win311_native=native311)[schema.GUEST_RESTART]
        # restart-class changes made in this window (3D acceleration, sound) count too, so
        # "Apply and Restart" is offered as soon as one is ticked
        pending = pending or [k for k, val in v.items() if k in schema.BY_KEY and
                              schema.apply_policy(k, v, native311) == schema.GUEST_RESTART and val != app.settings.desired.get(k)]
        noun = _guest_noun(app)
        if self.notice and not self.error:
            items.append(ui.text(self.notice + (f" Some take effect when {noun} restarts."
                                                if pending and app.supervisor.active else ""), "small"))
        elif pending and app.supervisor.active:
            items.append(ui.text(f"Some changes take effect when {noun} restarts.", "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        # Sound's Main Volume, applied as it moves; Mute where the mixer has a switch.
        laptop = getattr(app, "laptop", None)
        items.append(ui.band([
            ui.at(ui.slider("audio.volume", "Main Volume:", int(app.settings.applied.get("audio.volume", 70)), 0, 100, 1,
                            ("speaker_low", "speaker_high"), disabled=not caps.get("audio")), 13, 10),
            ui.at(ui.checkbox("audio.mute", "Mute", bool(laptop.muted)), 318, 9)
            if laptop is not None and laptop.can_mute else None], 33, rule="top", pin=True))
        # Apply keeps the window open.  Close leaves it; while this window holds changes
        # Apply hasn't saved it reads Cancel (they are dropped) and Apply is the default button.
        unapplied = self._unapplied()
        close = ui.btn("cancel", "Cancel" if unapplied else "Close", default=not unapplied)
        if self.page == "pi-display" and not unapplied:
            items.append(ui.buttons(close))      # the page's own buttons choose the display
        else:
            items.append(ui.buttons(close,
                                    ui.btn("restart", "Apply and Restart", disabled=not (pending and app.supervisor.active)),
                                    ui.btn("apply", "Apply", default=unapplied, disabled=win98 and not unapplied)))
        titles = {"keyboard": "Keyboard & Mouse", "sound": "Sound"}
        title = titles.get(self.page, "Display & Sound")
        # One size for every page, as Monitors keeps (the Monitor page's height on a desktop).
        return ui.window(self.doc_id, title, items, width=507, height=370 if win98 else self.HEIGHT)

    async def _refresh(self) -> None:
        self._refreshed = True
        await self.panel.refresh()

    async def change(self, id, value):
        before = (self._unapplied(), self.notice)
        if id not in ("audio.volume", "audio.mute"):
            self.notice = None
        self._refreshed = False
        await self._change(id, value)
        if not self._refreshed and (self._unapplied(), self.notice) != before:
            await self.panel.refresh()       # Close <-> Cancel and the default button; the notice goes

    async def _change(self, id, value) -> None:
        if id == "pi-display.profile":
            if value in {p["id"] for p in self.pi_display.get("profiles", [])}:
                self.pi_profile = value
                await self._refresh()
            return
        if id == "page":
            if value in self.PAGES and value != self.page:
                self.page = value
                self.error = None
                await self._refresh()
            return
        self.error = None
        if id == "audio.volume":   # live, as Sound's Main Volume (and the volume keys)
            try:
                vol = max(0, min(100, int(round(float(value)))))
            except (TypeError, ValueError):
                return
            if not self.app.capabilities().get("audio"):
                return                                   # the slider is dimmed without sound
            self.values["audio.volume"] = vol
            if vol != self.app.settings.applied.get("audio.volume"):
                try:
                    self.app.settings.set_desired_and_applied({"audio.volume": vol}, self.app.validation_context())
                except schema.ValidationError:
                    return
                laptop = getattr(self.app, "laptop", None)
                was_muted = bool(getattr(laptop, "muted", False))
                await self.app.apply_engine.push_volume()
                if was_muted and not getattr(laptop, "muted", False):
                    await self._refresh()
            return
        if id == "audio.mute":
            laptop = getattr(self.app, "laptop", None)
            if laptop is not None and laptop.can_mute:
                await laptop.set_mute(bool(value))
            return
        if id == "speakers.output":
            if self.speaker_output and value in ("speaker", "headphones"):
                self.speaker_output = value
            return
        s = schema.BY_KEY.get(id)
        opt_type = _OPTIONAL_SETTING_TYPES.get(id)
        if not s and not opt_type:
            return
        if id == "input.swap_command_option":
            swap = (value == "pc") if isinstance(value, str) else bool(value)
            changed = self.values.get(id) != swap
            self.values[id] = swap
            if changed:
                await self._refresh()
            return
        if id == "input.recovery_chord":   # a single key shows that Mac OS loses it
            changed = self.values.get(id) != value
            self.values[id] = value
            if changed:
                await self.panel.refresh()
            return
        if id == "input.mouse_dpi" and isinstance(value, str):
            raw = value.strip()
            if raw == "":
                self.values[id] = 0
            elif raw.isascii() and raw.isdecimal() and len(raw) <= 6:
                self.values[id] = int(raw)
            else:
                self.values[id] = raw
            return
        if id == "display.graphics" and isinstance(value, bool):   # the 3D acceleration checkbox
            value = "ati-radeon" if value else "standard"
        kind = s.type if s else ("bool" if opt_type is bool else "str")
        try:
            if kind == "int" or id == "machine.ram_mb":
                value = int(value)
            elif kind == "float":
                value = float(value)
            elif kind == "bool":
                value = bool(value)
        except (TypeError, ValueError):
            return
        changed = self.values.get(id) != value
        self.values[id] = value
        if changed and id in ("display.pixel_scale", "display.win311_size", "display.guest_size", "display.scaling", "display.rotation",
                              "display.desktop", "display.second_size",
                              "display.graphics", "display.g5_graphics", "display.g5_gl_mode",
                              "audio.enabled", "audio.output", "input.legacy_mouse", "input.pen_pressure"):
            await self._refresh()  # the note on how a fixed size is drawn; Rotation Lock; 3D note

    async def action(self, id, values):
        if id == "g5-download-rom":
            from .g5_oobe import CARD_TO_ROM_KIND, RomDownloadScreen
            card = str(self.values.get("display.g5_graphics") or "ati-radeon9800")
            kind = CARD_TO_ROM_KIND.get(card, "ati-radeon-9800")
            await self.panel.show(RomDownloadScreen(self.panel, kind=kind, back=lambda: self.panel.show(self)))
            return
        if id.startswith("pi-display."):
            from ..rpidisplay import DisplayError
            if id == "pi-display.restart":
                await self.panel.start_job(lambda: self.app.host_job("reboot", origin="panel"),
                                           "Restarting RetroBoot", self._after_pi_reboot)
                return
            try:
                if id == "pi-display.try":
                    profile = values.get("pi-display.profile", self.pi_profile)
                    self.app.rpi_display.select(profile, self.pi_display.get("revision"))
                elif id in ("pi-display.keep", "pi-display.previous"):
                    self.app.rpi_display.confirm(id == "pi-display.keep", self.pi_display.get("revision"))
                else:
                    return
            except (DisplayError, OSError) as exc:
                text = str(exc) if isinstance(exc, DisplayError) else "The startup card could not save the display. Check that it is writable."
                await self.panel.message("caution", "The display could not be saved.", text,
                                         then=lambda: self.panel.show(DisplaySound(self.panel, self.back, "pi-display")))
                return
            self.pi_display = self.app.rpi_display.public()
            self.pi_profile = self.pi_display.get("trial") or self.pi_display.get("profile") or "auto"
            await self.panel.refresh()
            return
        if id == "cancel":
            await (self.back() if self.back else self.panel.show_recovery())
            return
        for k, v in values.items():
            await self.change(k, v)
        if id == "test-sound":
            await self._test_sound()
            return
        speakers = getattr(self.app, "speakers", None)
        if self.speaker_output and speakers is not None and self.speaker_output != speakers.output:
            await speakers.set_output(self.speaker_output, origin="panel")   # at once, no restart
        changes = {k: v for k, v in self.values.items()
                   if k in schema.BY_KEY and v != self.app.settings.desired.get(k)}
        try:
            if changes:
                self.app.settings.patch(self.app.settings.revision, changes, self.app.validation_context())
        except schema.ValidationError as exc:
            # Keep Display & Sound open on validation errors rather than hiding it behind an alert.
            self.error = "; ".join(exc.fields.values())
            await self.panel.refresh()
            return
        restart = id == "restart"
        await self.panel.start_job(lambda: self.app.apply_job(self.app.settings.revision, restart, origin="panel"),
                                   "Applying settings", self._after)

    async def _after_pi_reboot(self, job):
        if job.state != SUCCEEDED:
            await self.panel.message("caution", "The computer did not restart.", job.message,
                                     then=lambda: self.panel.show(DisplaySound(self.panel, self.back, "pi-display")))
        else:
            await self.panel.close()

    async def _after(self, job):
        """Apply stays in Display & Sound: back to this window with what is now saved,
        after the 15-second Keep question for a new display mode.  Apply and Restart closes
        the panel while Mac OS restarts."""
        self._reload()
        self.error = None
        self.notice = None
        if job.state != SUCCEEDED:
            await self.panel.message("caution", "The settings could not be applied.", job.message,
                                     then=lambda: self.panel.show(self))
            return
        if job.result and job.result.get("confirm"):
            await self.panel.show(KeepSetting(self.panel, self))   # Keep or Revert comes back here
        elif job.result and job.result.get("restarting"):
            await self.panel.close()
        else:
            self.notice = "Changes applied."
            await self.panel.show(self)


class StartupDisk(Screen):
    """Startup Disk: the Macs on this computer.  The selection starts as the Mac chosen to
    start next (desired ``machine.active``): a choice made while Mac OS runs waits for Mac
    OS's restart and is shown as such, with Restart Now, instead of snapping back to the
    running Mac.  Under the list: Download a System, New Blank Disk and Start Up from CD (Macs
    in, Mac OS onto a blank disk); below, how this computer starts; Delete and Checkpoints at
    the left of the bottom row, Use This Mac the default once another Mac is selected."""
    doc_id = "startup-disk"
    tick = 3.0          # a Mac removed or added from the web, Mac OS started or stopped

    def __init__(self, panel, back, selected: str | None = None):
        super().__init__(panel)
        self.back = back
        self.selected = selected or self.app.settings.desired.get("machine.active")
        self.usb_drives: list[dict] = []
        self.usb_selected: str | None = None
        self.usb_notice: str | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load_usb())

    def reopen(self, selected: str | None = None):
        return self.panel.show(StartupDisk(self.panel, self.back, selected or self.selected))

    async def _load_usb(self) -> None:
        usbshare = getattr(self.app, "usbshare", None)
        fn = getattr(usbshare, "list_drives", None) if usbshare is not None else None
        drives: list[dict] = []
        if callable(fn):
            try:
                got = fn()
                if inspect.isawaitable(got):
                    got = await got
                drives = [d for d in (got or []) if isinstance(d, dict) and d.get("device")]
            except Exception:
                drives = []
        changed = drives != self.usb_drives
        self.usb_drives = drives
        devices = {d["device"] for d in drives}
        if self.usb_selected not in devices:
            self.usb_selected = drives[0]["device"] if drives else None
        if changed and self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    async def on_tick(self):
        await self._load_usb()
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def _usb_label(self, d: dict) -> str:
        name = d.get("label") or d.get("name") or d.get("device") or "USB Drive"
        size = d.get("bytes")
        return f"{name} ({ui.human_bytes(size)})" if size else str(name)

    def doc(self):
        app = self.app
        sup = app.supervisor
        machines = app.machines.list()
        ids = {m.id for m in machines}
        desired = app.settings.desired.get("machine.active")
        if self.selected not in ids:
            # removed from the web meanwhile (DELETE /api/v1/machines/{id})
            self.selected = desired if desired in ids else (machines[0].id if machines else None)
        running = sup.machine.id if sup.active and sup.machine is not None else None
        rows = []
        for m in machines:
            parts = []
            if m.needs_cd():
                size = (m.meta.get("source") or {}).get("size_bytes")
                empty_lbl = "No Windows yet" if getattr(m, "winpc", False) else ("No Mac OS X yet" if m.osx else "No Mac OS yet")
                parts.append(empty_lbl + (f" · {ui.human_bytes(size)} disk" if size else ""))
            else:
                from ..catalogs import os_label
                parts.append(os_label(m.meta.get("os_version")) or ("Windows" if getattr(m, "winpc", False) else "Mac OS"))    # "8.1" reads "Mac OS 8.1"
            if getattr(m, "winpc", False):
                parts.append("Windows PC")
            elif m.quadra:
                parts.append(FAMILY_LABELS[QUADRA800])          # "Mac OS 8.1 · 68k"
            elif getattr(m, "compact68k", False):
                from .. import compact68k
                try:
                    cmodel = compact68k.model_of(m)
                    parts.append(compact68k.MODELS[cmodel]["label"])
                except Exception:
                    parts.append(FAMILY_LABELS[COMPACT_68K])
            elif getattr(m, "oldworld", False):
                parts.append("Power Mac 7500")
            elif getattr(m, "family", None) == "powermac-g5":
                parts.append("Power Mac G5")
            elif getattr(m, "family", None) == "pippin":
                parts.append("Apple Pippin")
            # The startup Mac has the check mark (as the current item of a menu), so its detail
            # stays short: "Mac OS 7.5.5 · 68k · Running" fits beside a long name.
            if m.id == running:
                parts.append("Running")
            elif m.id == desired and running:
                parts.append("Starts next")
            icon_name = "pippin" if getattr(m, "family", None) == "pippin" else (
                "powermac_g5" if getattr(m, "family", None) == "powermac-g5" else (
                    "winpc" if getattr(m, "family", None) == "winpc" else "disk"
                )
            )
            rows.append(ui.row(m.id, m.name, " · ".join(parts), icon_name, checked=m.id == desired))
        sel = app.machines.get(self.selected) if self.selected else None
        is_win_theme = getattr(app, "active_ui_theme", lambda: "platinum")() == "win98"
        items = [ui.text("Choose the system that starts with this computer."),
                 ui.lst("machine", rows, self.selected, rows=5),
                 ui.buttons(ui.btn("setup-system", "Set Up a System…", align="left"),
                            ui.btn("download", "Install Windows…" if is_win_theme else "Download a System…", align="left"),
                            ui.btn("new", "New Blank Disk…", align="left"),
                            ui.btn("cd", "Start Up from Disc…" if sel and (sel.osx or getattr(sel, "winpc", False)) else "Start Up from CD…",
                                   align="left", disabled=sel is None))]
        if running and desired and desired != running and desired in ids:
            name = app.machines.get(desired).name
            items.append(ui.text(f"“{name}” starts at the next restart.", "small"))
            items.append(ui.buttons(ui.btn("restart", "Restart Now")))
        startup = app.machines.get(desired) if desired else None
        osx = bool(startup and startup.osx)
        winpc_s = bool(startup and getattr(startup, "winpc", False))
        items.append(ui.group("When This Computer Starts", [
            ui.checkbox("autostart", f"Start {guest_name(startup)} automatically",
                        app.settings.desired["startup.autostart"]),
            ui.checkbox("progress", "Show BIOS splash while Windows starts" if winpc_s else f"Show progress while {guest_name(startup)} starts",
                        app.settings.desired.get("startup.progress_indicator", True), disabled=osx),
            ui.text("Mac OS X shows its own startup screen and progress.", "small") if osx else None]))
        if self.usb_drives:
            sel_usb = next((d for d in self.usb_drives if d["device"] == self.usb_selected), self.usb_drives[0])
            usb_items = []
            if len(self.usb_drives) == 1:
                usb_items.append(ui.text(f"Mounted drive: {self._usb_label(sel_usb)}", "small"))
            else:
                usb_items.append(ui.popup("usb_drive", "Drive:",
                                          [(d["device"], self._usb_label(d)) for d in self.usb_drives],
                                          sel_usb["device"]))
            btn_label = f"Eject “{sel_usb.get('label') or sel_usb.get('name') or 'USB Drive'}”" if len(self.usb_drives) == 1 else "Eject USB Drive"
            usb_items.append(ui.buttons(ui.btn("eject-usb", btn_label, align="left")))
            items.append(ui.group("USB Share Drives", usb_items))
        if self.usb_notice:
            items.append(ui.text(self.usb_notice, "small"))
        use = bool(self.selected) and self.selected != desired
        items.append(ui.buttons(ui.btn("delete", "Delete…", align="left",
                                       disabled=sel is None or app.remove_blocked(sel) is not None),
                                ui.btn("options", "Options…", align="left", disabled=sel is None),
                                ui.btn("checkpoints", "Checkpoints…", align="left", disabled=sel is None),
                                ui.btn("cancel", "Done", default=not use),
                                ui.btn("use", "Use This PC" if (sel and getattr(sel, "winpc", False)) else "Use This Mac",
                                       default=use, disabled=not use)))
        return ui.window(self.doc_id, "Startup Disk", items, width=540)

    async def change(self, id, value):
        if id == "machine":
            self.selected = value
            self.usb_notice = None
            await self.panel.refresh()
        elif id == "usb_drive":
            self.usb_selected = value
            self.usb_notice = None
            await self.panel.refresh()
        elif id == "autostart":
            await self.app.apply_engine.change_and_apply({"startup.autostart": bool(value)})
        elif id == "progress":
            await self.app.apply_engine.change_and_apply({"startup.progress_indicator": bool(value)})

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.back()
        elif id == "setup-system":
            from .oobe import ChooseSystemScreen
            await p.show(ChooseSystemScreen(p, back=lambda: self.reopen()))
        elif id in ("download", "install"):
            if getattr(self.app, "active_ui_theme", lambda: "platinum")() == "win98":
                from .win_oobe import WinWelcomeScreen
                await p.show(WinWelcomeScreen(p, back=self.reopen))
            else:
                await p.show(CatalogList(p, back=lambda: self.reopen(), then=after_download))
        elif id == "use" and self.selected:
            sel = self.app.machines.get(self.selected)
            miss = _missing_rom_for_machine(self.app, sel)
            if miss:
                from .g5_oobe import RomDownloadScreen
                await p.show(RomDownloadScreen(
                    p, kind=miss, back=lambda: self.reopen(self.selected),
                    on_ready=lambda: p.start_job(
                        lambda: self.app.select_machine_job(self.selected, origin="panel"),
                        "Changing the startup Mac", self._after_use),
                    machine_name=sel.name if sel else None,
                ))
                return
            target = "PC" if getattr(sel, "winpc", False) else "Mac"
            await p.start_job(lambda: self.app.select_machine_job(self.selected, origin="panel"),
                              f"Changing the startup {target}", self._after_use)
        elif id == "restart":
            desired_m = self.app.machines.get(self.app.settings.desired.get("machine.active"))
            miss = _missing_rom_for_machine(self.app, desired_m)
            if miss:
                from .g5_oobe import RomDownloadScreen
                await p.show(RomDownloadScreen(
                    p, kind=miss, back=lambda: self.reopen(self.selected),
                    on_ready=lambda: p.start_job(
                        lambda: self.app.lifecycle_job("restart", origin="panel"),
                        f"Restarting {_guest_noun(self.app)}", self._after_restart, allow_force=True),
                    machine_name=desired_m.name if desired_m else None,
                ))
                return
            await p.start_job(lambda: self.app.lifecycle_job("restart", origin="panel"), f"Restarting {_guest_noun(self.app)}",
                              self._after_restart, allow_force=True)
        elif id == "options" and self.selected:
            await p.show(MacOptions(p, self.selected, self))
        elif id == "checkpoints" and self.selected:
            await p.show(Checkpoints(p, self.selected, self))
        elif id == "eject-usb" and self.usb_drives:
            dev = values.get("usb_drive") or self.usb_selected or self.usb_drives[0]["device"]
            drv = next((d for d in self.usb_drives if d["device"] == dev), None)
            label = (drv.get("label") or drv.get("name") or dev) if drv else dev
            usbshare = getattr(self.app, "usbshare", None)
            fn = getattr(usbshare, "eject", None) if usbshare is not None else None
            if callable(fn):
                try:
                    got = fn(dev)
                    if inspect.isawaitable(got):
                        await got
                    self.usb_notice = f"Safe to unplug “{label}”."
                except Exception as exc:
                    self.usb_notice = f"Could not eject “{label}”: {exc}"
                await self._load_usb()
                await p.refresh()
        elif id == "new":
            await p.show(NewBlankDisk(p, self))
        elif id == "delete" and self.selected:
            m = self.app.machines.get(self.selected)
            if m is not None:
                await p.show(ConfirmDelete(p, m, self))
        elif id == "cd" and self.selected:
            screen = StartFromCD(p, self.selected, self)
            await screen._load()          # the drives first: a disc may spin up for a moment
            await p.show(screen)

    async def _after_use(self, job):
        p = self.panel
        m = self.app.machines.get(self.selected)
        target = "PC" if getattr(m, "winpc", False) else "Mac"
        if job.state != SUCCEEDED:
            await p.message("caution", f"The startup {target} was not changed.", job.message, then=lambda: self.reopen())
            return
        name = m.name if m else f"The {target}"
        if job.result and job.result.get("pending_restart"):
            await p.show(RestartForMac(p, name, self))
        else:
            await p.message("note", f"“{name}” is the startup {target}.", None, then=lambda: self.reopen())

    async def _after_restart(self, job):
        if job.state == SUCCEEDED:
            if isinstance(self.panel.screen, JobScreen):
                await self.panel.close()
            return
        await self.panel.show(Unresponsive(self.panel, job.message))


class MacOptions(Screen):
    """Per-machine options shared with Web Settings."""
    doc_id = "mac-options"

    def __init__(self, panel: "Panel", machine_id: str, disk: StartupDisk):
        super().__init__(panel)
        self.machine_id, self.disk = machine_id, disk
        self.error: str | None = None
        cur = self._load_settings()
        m = self.app.machines.get(machine_id)
        self.family = str(getattr(m, "family", POWERMAC) or POWERMAC) if m is not None else POWERMAC
        self.ram_key = "osx_ram_mb" if (m is not None and m.osx) else "ram_mb"
        raw_ram = cur.get(self.ram_key)
        if raw_ram is None and self.ram_key == "ram_mb":
            raw_ram = cur.get("quadra_ram_mb")
        if raw_ram is None:
            raw_ram = (
                self.app.settings.desired.get("machine.osx_ram_mb", "auto")
                if self.ram_key == "osx_ram_mb" else
                self.app.settings.desired.get("machine.quadra_ram_mb" if m is not None and m.quadra else "machine.ram_mb",
                                              128 if m is not None and m.quadra else 512)
            )
        self.ram = str(raw_ram)
        self.graphics = str(cur.get("graphics") or self.app.settings.desired.get("display.graphics", "standard"))
        if self.graphics == "vga":
            self.graphics = "standard"
        self.g5_cpus = str(cur.get("g5_cpus") or self.app.settings.desired.get("machine.g5_cpus", 2))
        self.g5_ram_mb = str(cur.get("g5_ram_mb") or self.app.settings.desired.get("machine.g5_ram_mb", 2048))
        self.g5_graphics = str(cur.get("g5_graphics") or self.app.settings.desired.get("display.g5_graphics", "ati-radeon9800"))
        self.g5_gl_mode = str(cur.get("g5_gl_mode") or self.app.settings.desired.get("display.g5_gl_mode", "on"))
        self.pippin_ram_mb = str(cur.get("ram_mb") or self.app.settings.desired.get("pippin.ram_mb", 13))
        self.pippin_video = str(cur.get("video_out") or self.app.settings.desired.get("pippin.video_out", "ntsc"))
        self.winpc_ram_mb = str(cur.get("winpc_ram_mb") or self.app.settings.desired.get("machine.winpc_ram_mb", "auto"))
        self.winpc_accel = str(cur.get("winpc_accel") or "auto")
        self.winpc_3d = str(cur.get("winpc_3d") or self.app.settings.desired.get("display.winpc_3d", "auto"))
        self.saved_winpc_3d = self.winpc_3d
        if m is not None and getattr(m, "compact68k", False):
            from .. import compact68k
            self.compact_model = compact68k.model_of(m)
            spec = compact68k.MODELS[self.compact_model]
            self.compact_ram_kb = str(cur.get("ram_kb") or spec["default_ram_kb"])
            tpl = m.meta.get("template") if isinstance(m.meta.get("template"), dict) else {}
            self.compact_rom_disk = bool(cur["rom_disk"] if isinstance(cur.get("rom_disk"), bool) else tpl.get("romDisk", False))
        else:
            self.compact_model = "macclassic"
            self.compact_ram_kb = "4096"
            self.compact_rom_disk = False
        if m is not None and getattr(m, "oldworld", False):
            self.ram = str(cur.get("ram_mb") or 128)

    def _load_settings(self) -> dict:
        fn = getattr(self.app, "machine_settings", None)
        if callable(fn):
            try:
                got = fn(self.machine_id)
                if isinstance(got, dict):
                    return dict(got)
            except Exception:
                pass
        m = self.app.machines.get(self.machine_id)
        return dict(m.meta.get("settings") or {}) if m is not None else {}

    def _ram_choices(self, m) -> list[tuple[str, str]]:
        if m is not None and getattr(m, "oldworld", False):
            from .. import oldworld
            opts = [(str(v), f"{v} MB") for v in oldworld.RAM_CHOICES]
        elif m is not None and m.quadra:
            base = list(schema.BY_KEY["machine.quadra_ram_mb"].choices)
            opts = [(str(v), f"{v} MB") for v in base]
        elif m is not None and m.osx:
            profile = (m.meta.get("guest_os") or "")
            base = [v for v in schema.BY_KEY["machine.osx_ram_mb"].choices if not (profile == "macosx-10.4" and v == 128)]
            opts = [(str(v), "Automatic" if v == "auto" else f"{v} MB") for v in base]
        else:
            base = list(schema.BY_KEY["machine.ram_mb"].choices)
            opts = [(str(v), f"{v} MB") for v in base]
        if self.ram and self.ram not in dict(opts):
            opts.append((self.ram, "Automatic" if self.ram == "auto" else f"{self.ram} MB"))
        return opts

    def _g5_eligible(self, m) -> bool:
        from .g5_oobe import g5_wizard_eligible
        return m is not None and (
            self.family == "powermac-g5"
            or (getattr(m, "osx", False) and g5_wizard_eligible(
                self.app,
                guest_os=(m.meta or {}).get("guest_os"),
                os_version=(m.meta or {}).get("os_version"),
            ))
        )

    def doc(self):
        m = self.app.machines.get(self.machine_id)
        if m is None:
            return ui.alert(self.doc_id, "caution", "That machine is no longer available.", None,
                            ui.buttons(ui.btn("cancel", "OK", default=True)))
        if getattr(m, "family", None) == "winpc":
            from .. import winpc

            max_ram = getattr(getattr(self.app, "platform", None), "winpc_ram_max_mb", 512)
            ram_vals = [c for c in schema.BY_KEY["machine.winpc_ram_mb"].choices
                        if c == "auto" or (isinstance(c, int) and c <= max_ram)]
            ram_opts = [(str(v), "Automatic" if v == "auto" else f"{v} MB") for v in ram_vals]
            is_311 = getattr(m, "guest_os", "") == "win311"
            items = [
                ui.columns(
                    ui.icon("winpc", 32),
                    ui.stack(
                        ui.text(f"Options for “{m.name}”", "emphasis"),
                        ui.text("Changes take effect the next time this Windows PC starts.", "small"),
                    ),
                ),
                ui.popup("winpc_ram_mb", "Memory (RAM):", ram_opts, self.winpc_ram_mb),
            ]
            if is_311:
                items.append(ui.text("Windows 3.11 uses 2D graphics.", "small"))
            else:
                prepared = winpc.radeon_prepared(m)
                # Keep a disk's old Voodoo2 switch intact when saving RAM or processor changes.
                choices = schema.BY_KEY["display.winpc_3d"]
                cards = [(key, choices.choice_labels[key]) for key in choices.choices
                         if key == self.saved_winpc_3d or key in ("auto", "voodoo", "none")
                         or (key == "ati" and prepared)]
                items.append(ui.popup("winpc_3d", "Graphics card:", cards, self.winpc_3d))
                items.append(ui.text(
                    "Automatic uses Radeon and Voodoo2. Radeon needs the PC video BIOS."
                    if prepared else "This disk uses standard VGA. Radeon needs a Windows edition with the ATI driver.",
                    "small"))
            if getattr(m, "guest_os", "") == "win98":
                modes = [("auto", "Automatic"), ("tcg", "Compatibility"),
                         ("kvm", "Prefer hardware virtualization")]
                items.append(ui.popup("winpc_accel", "Processor mode:", modes, self.winpc_accel))
                items.append(ui.text("If hardware virtualization is unavailable, RetroBoot uses Compatibility.", "small"))
            if self.error:
                items.append(ui.text(self.error, "emphasis"))
            items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)))
            return ui.window(self.doc_id, "Windows PC Options", items, width=480)
        if getattr(m, "family", None) == "pippin":
            items = [
                ui.columns(
                    ui.icon("pippin", 32),
                    ui.stack(
                        ui.text(f"Options for “{m.name}”", "emphasis"),
                        ui.text("Shared with Web Settings. Changes take effect on restart.", "small"),
                    ),
                ),
                ui.popup("pippin_ram_mb", "Memory (RAM):", [("5", "5 MB"), ("8", "8 MB"), ("13", "13 MB (Default)"), ("16", "16 MB")], self.pippin_ram_mb),
                ui.popup("pippin_video", "Video Output:", [("ntsc", "NTSC"), ("pal", "PAL"), ("vga", "VGA")], self.pippin_video),
            ]
            if self.error:
                items.append(ui.text(self.error, "emphasis"))
            items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)))
            return ui.window(self.doc_id, "Pippin Options", items, width=460)
        if getattr(m, "compact68k", False):
            from .. import compact68k
            from .g5_oobe import rom_available
            spec = compact68k.MODELS[self.compact_model]
            ram_opts = [(str(kb), f"{kb} KB" if kb < 1024 else f"{kb // 1024} MB") for kb in spec["ram_choices_kb"]]
            rom_ok = rom_available(self.app, spec["rom_kind"])
            items = [
                ui.columns(
                    ui.icon("mac", 32),
                    ui.stack(
                        ui.text(f"Options for “{m.name}”", "emphasis"),
                        ui.text(f"{spec['label']} · Changes take effect the next time this Mac starts.", "small"),
                    ),
                ),
                ui.popup("compact_ram_kb", "Memory (RAM):", ram_opts, self.compact_ram_kb),
            ]
            if spec["has_rom_disk"]:
                items.append(ui.checkbox("compact_rom_disk", "Boot built-in System 6.0.3 ROM disk", self.compact_rom_disk))
            items.append(ui.text("Mac ROM: Installed" if rom_ok else "Mac ROM: Not installed — click Download ROM…", "small"))
            if self.error:
                items.append(ui.text(self.error, "emphasis"))
            btns = [ui.btn("download-rom", "Download ROM…", align="left")] if not rom_ok else []
            btns += [ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)]
            items.append(ui.buttons(*btns))
            return ui.window(self.doc_id, "Mac Options", items, width=480)
        gfx = self.app.graphics.ui_context()
        gfx_ok = bool(gfx.get("available"))
        ram_opts = self._ram_choices(m)
        g5_eligible = self._g5_eligible(m)
        icon_name = "powermac_g5" if self.family == "powermac-g5" else "disk"
        items = [
            ui.columns(
                ui.icon(icon_name, 32),
                ui.stack(
                    ui.text(f"Options for “{m.name}”", "emphasis"),
                    ui.text("Shared with Web Settings. Changes take effect the next time this Mac starts.", "small"),
                ),
            ),
        ]
        if g5_eligible:
            items.append(ui.popup("family", "Mac Hardware:", [
                ("powermac-g5", "Power Mac G5 (PowerMac7,3)"),
                ("powermac", "Power Mac G4"),
            ], self.family))
        if g5_eligible and self.family == "powermac-g5":
            from .g5_oobe import (
                CARD_TO_ROM_KIND,
                format_3d_status_text,
                g5_host_gl_status,
                get_host_graphics,
                rom_available,
            )
            gl_st = g5_host_gl_status(self.app)
            rom_kind = CARD_TO_ROM_KIND.get(self.g5_graphics)
            rom_ok = rom_available(self.app, rom_kind) if rom_kind else True
            items += [
                ui.popup("g5_cpus", "Processors:", [("1", "1 CPU"), ("2", "2 CPUs (Default)"), ("4", "4 CPUs")], self.g5_cpus),
                ui.popup("g5_ram_mb", "Memory (RAM):", [("1024", "1024 MB"), ("2048", "2048 MB (Default)"), ("4096", "4096 MB")], self.g5_ram_mb),
                ui.popup("g5_graphics", "Graphics:", [
                    ("ati-radeon9800", "ATI Radeon 9800 (3D)"),
                    ("ati-radeon7000", "ATI Radeon 7000 (3D)"),
                    ("standard", "Standard VGA"),
                ], self.g5_graphics),
                ui.popup("g5_gl_mode", "3D Acceleration:", [
                    ("on", "Full GL (Recommended)"),
                    ("fast", "Fast"),
                    ("off", "Software (Off)"),
                ], self.g5_gl_mode, disabled=self.g5_graphics == "standard"),
                ui.text(format_3d_status_text(gl_st, host_gfx=get_host_graphics(self.app)), "small"),
            ]
            if rom_kind:
                items.append(ui.text(
                    "128 KB FCode ROM: Installed" if rom_ok else "128 KB FCode ROM: Not installed — click Download ROM…",
                    "small",
                ))
        else:
            items.append(ui.popup("ram", "Memory (RAM):", ram_opts, self.ram))
            if getattr(m, "oldworld", False):
                from .g5_oobe import rom_available
                rom_ok = rom_available(self.app, "pmac-7500")
                items.append(ui.text("Graphics: Built-in Control display", "small"))
                items.append(ui.text("Power Mac 7500 ROM: Installed" if rom_ok else "Power Mac 7500 ROM: Not installed — click Download ROM…", "small"))
            elif m.quadra:
                items.append(ui.text("Graphics: Built-in 68k display", "small"))
            else:
                gfx_opts = [("standard", "Standard VGA"), ("ati-radeon", "ATI Radeon (3D)")]
                items.append(ui.popup("graphics", "Graphics:", gfx_opts, self.graphics,
                                      disabled=not gfx_ok and self.graphics == "standard"))
                if not gfx_ok and gfx.get("message"):
                    items.append(ui.text(gfx["message"], "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        btns = []
        if g5_eligible and self.family == "powermac-g5" and self.g5_graphics in ("ati-radeon9800", "ati-radeon7000"):
            btns.append(ui.btn("download-rom", "Download ROM…", align="left"))
        elif getattr(m, "oldworld", False):
            from .g5_oobe import rom_available
            if not rom_available(self.app, "pmac-7500"):
                btns.append(ui.btn("download-rom", "Download ROM…", align="left"))
        btns += [ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)]
        items.append(ui.buttons(*btns))
        return ui.window(self.doc_id, "Mac Options", items, width=480)

    async def change(self, id, value):
        self.error = None
        if id == "ram":
            self.ram = str(value)
        elif id == "graphics":
            self.graphics = str(value)
        elif id == "family" and value in ("powermac", "powermac-g5"):
            self.family = str(value)
            await self.panel.refresh()
        elif id == "g5_cpus":
            self.g5_cpus = str(value)
        elif id == "g5_ram_mb":
            self.g5_ram_mb = str(value)
        elif id == "g5_graphics":
            self.g5_graphics = str(value)
            await self.panel.refresh()
        elif id == "g5_gl_mode":
            self.g5_gl_mode = str(value)
        elif id == "pippin_ram_mb":
            self.pippin_ram_mb = str(value)
        elif id == "pippin_video":
            self.pippin_video = str(value)
        elif id == "compact_ram_kb":
            self.compact_ram_kb = str(value)
        elif id == "compact_rom_disk":
            self.compact_rom_disk = bool(value)
        elif id == "winpc_ram_mb":
            self.winpc_ram_mb = str(value)
        elif id == "winpc_3d":
            self.winpc_3d = str(value)
        elif id == "winpc_accel":
            self.winpc_accel = str(value)

    async def action(self, id, values):
        if id == "cancel":
            await self.disk.reopen(self.machine_id)
            return
        if id == "download-rom":
            from .g5_oobe import CARD_TO_ROM_KIND, RomDownloadScreen
            m = self.app.machines.get(self.machine_id)
            if m is not None and getattr(m, "compact68k", False):
                from .. import compact68k
                kind = compact68k.MODELS[self.compact_model]["rom_kind"]
            elif m is not None and getattr(m, "oldworld", False):
                kind = "pmac-7500"
            else:
                kind = CARD_TO_ROM_KIND.get(self.g5_graphics, "ati-radeon-9800")
            await self.panel.show(RomDownloadScreen(
                self.panel,
                kind=kind,
                back=lambda: self.panel.show(self),
                machine_name=m.name if m else None,
            ))
            return
        if id != "save":
            return
        m = self.app.machines.get(self.machine_id)
        if m is None:
            await self.disk.reopen()
            return
        if getattr(m, "compact68k", False):
            from .. import compact68k
            changes = {"ram_kb": int(values.get("compact_ram_kb", self.compact_ram_kb))}
            if compact68k.MODELS[self.compact_model]["has_rom_disk"]:
                changes["rom_disk"] = bool(values.get("compact_rom_disk", self.compact_rom_disk))
        elif getattr(m, "oldworld", False):
            changes = {"ram_mb": int(values.get("ram", self.ram))}
        elif getattr(m, "family", None) == "winpc":
            rstr = str(values.get("winpc_ram_mb", self.winpc_ram_mb))
            rval: Any = "auto" if rstr == "auto" else (int(rstr) if rstr.isdecimal() else rstr)
            changes = {"winpc_ram_mb": rval}
            if getattr(m, "guest_os", "") in ("win95", "win98"):
                changes["winpc_3d"] = str(values.get("winpc_3d", self.winpc_3d))
            if getattr(m, "guest_os", "") == "win98":
                changes["winpc_accel"] = values.get("winpc_accel", self.winpc_accel)
        elif getattr(m, "family", None) == "pippin":
            changes = {
                "ram_mb": int(values.get("pippin_ram_mb", self.pippin_ram_mb)),
                "video_out": str(values.get("pippin_video", self.pippin_video)),
            }
        elif self._g5_eligible(m):
            target_family = str(values.get("family", self.family))
            if target_family != getattr(m, "family", POWERMAC):
                switcher = getattr(self.app, "set_machine_family", None)
                if callable(switcher):
                    try:
                        res = switcher(self.machine_id, target_family, origin="panel")
                        if inspect.isawaitable(res):
                            await res
                    except Exception as exc:
                        self.error = str(exc)
                        await self.panel.refresh()
                        return
            if target_family == "powermac-g5":
                from .g5_oobe import g5_host_gl_status
                gl_ready = bool(g5_host_gl_status(self.app).get("hardware_ready"))
                cur_gl = (m.settings() or {}).get("g5_gl_mode")
                chosen_gl = str(values.get("g5_gl_mode", self.g5_gl_mode))
                changes = {
                    "g5_cpus": int(values.get("g5_cpus", self.g5_cpus)),
                    "g5_ram_mb": int(values.get("g5_ram_mb", self.g5_ram_mb)),
                    "g5_graphics": str(values.get("g5_graphics", self.g5_graphics)),
                }
                if chosen_gl == "off":
                    if gl_ready or cur_gl is not None or chosen_gl != self.g5_gl_mode:
                        changes["g5_gl_mode"] = chosen_gl
                elif gl_ready:
                    changes["g5_gl_mode"] = chosen_gl
            else:
                ram_str = str(values.get("ram", self.ram))
                ram_val: Any = "auto" if ram_str == "auto" else (int(ram_str) if ram_str.isdecimal() else ram_str)
                changes = {self.ram_key: ram_val, "graphics": str(values.get("graphics", self.graphics))}
        else:
            ram_str = str(values.get("ram", self.ram))
            gfx_val = str(values.get("graphics", self.graphics))
            ram_val: Any = "auto" if ram_str == "auto" else (int(ram_str) if ram_str.isdecimal() else ram_str)
            changes = {self.ram_key: ram_val}
            if not m.quadra:
                changes["graphics"] = gfx_val
        updater = getattr(self.app, "update_machine_settings", None)
        try:
            if callable(updater):
                res = updater(self.machine_id, changes)
                if inspect.isawaitable(res):
                    await res
            else:
                meta = dict(m.meta)
                settings = dict(meta.get("settings") or {})
                settings.update(changes)
                meta["settings"] = settings
                m.meta = meta
        except (ValueError, MachineError, schema.ValidationError) as exc:
            self.error = str(exc)
            await self.panel.refresh()
            return
        await self.disk.reopen(self.machine_id)


class Checkpoints(Screen):
    """A Mac's checkpoints (Startup Disk → Checkpoints…): save one now, or restore one."""
    doc_id = "checkpoints"

    def __init__(self, panel, machine_id: str, disk: StartupDisk):
        super().__init__(panel)
        self.machine_id, self.disk = machine_id, disk
        self.checkpoint: str | None = None

    def doc(self):
        m = self.app.machines.get(self.machine_id)
        cps = self.app.checkpoints.list(self.machine_id) if m else []
        rows = [ui.row(c["id"], c["label"], c["created"][:19].replace("T", " "), "disk") for c in cps]
        if self.checkpoint not in {r["id"] for r in rows}:
            self.checkpoint = None
        items = [ui.columns(ui.icon("disk", 32), ui.stack(
            ui.text(f"Checkpoints of “{m.name if m else self.machine_id}”", "emphasis"),
            ui.text(("A checkpoint keeps this Mac's disk and startup memory together; restoring brings both back. "
                     "Mac OS X shuts down cleanly first." if m is not None and m.osx else
                     "A checkpoint saves the disk as it is now. Restoring it replaces later changes. "
                     "Shut down the machine cleanly first."), "small")))]
        items.append(ui.lst("checkpoint", rows, self.checkpoint, rows=4) if rows else ui.text("No checkpoints yet."))
        items.append(ui.buttons(ui.btn("restore", "Restore…", align="left", disabled=not self.checkpoint),
                                ui.btn("save", "Save Checkpoint", disabled=m is None),
                                ui.btn("cancel", "Done", default=True)))
        return ui.window(self.doc_id, "Checkpoints", items, width=500)

    async def change(self, id, value):
        if id == "checkpoint":
            self.checkpoint = value
            await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.disk.reopen(self.machine_id)
        elif id == "save":
            await p.start_job(lambda: self.app.checkpoint_job(self.machine_id, "Saved from Recovery", origin="panel"),
                              "Saving a checkpoint", self._after_save, allow_force=False)
        elif id == "restore" and self.checkpoint:
            await p.show(ConfirmRestore(p, self.machine_id, self.checkpoint, back=lambda: p.show(self)))

    async def _after_save(self, job):
        await self.panel.message("note" if job.state == SUCCEEDED else "caution",
                                 "Checkpoint saved." if job.state == SUCCEEDED else "The checkpoint was not saved.",
                                 job.message, then=lambda: self.panel.show(self))


class RestartForMac(Screen):
    """After Use This Mac while Mac OS runs: the new Mac starts at Mac OS's restart; offer it now."""
    doc_id = "restart-for-mac"

    def __init__(self, panel, name: str, disk: StartupDisk):
        super().__init__(panel)
        self.name, self.disk = name, disk

    def doc(self):
        noun = _guest_noun(self.app)
        return ui.alert(self.doc_id, "note", f"“{self.name}” starts the next time {noun} restarts.",
                        f"Restart {noun} now? Save your work in {noun} first.",
                        ui.buttons(ui.btn("later", "Later"), ui.btn("restart", "Restart Now", default=True)))

    async def action(self, id, values):
        if id == "later":
            await self.disk.reopen()
        elif id == "restart":
            await self.panel.start_job(lambda: self.app.lifecycle_job("restart", origin="panel"),
                                       f"Restarting {_guest_noun(self.app)}", self.disk._after_restart, allow_force=True)


class NewBlankDisk(Screen):
    """New Blank Disk: a new Mac with an empty disk; Mac OS is installed on it from a CD."""
    doc_id = "new-blank-disk"

    def __init__(self, panel, disk: StartupDisk):
        super().__init__(panel)
        self.disk = disk
        self.name = self._default_name()
        kinds = self.kinds()
        default_kind = next((k for k in kinds if k.get("available")), kinds[0])
        self.family = default_kind["family"]
        self.guest_os = "classic"
        self.compact_model = "macclassic"
        self.size = str(default_kind["default_gb"])
        self.error: str | None = None

    def _default_name(self) -> str:
        names = {m.name for m in self.app.machines.list()}
        name, n = "Untitled Machine", 2
        while name in names:
            name, n = f"Untitled Machine {n}", n + 1
        return name

    def kinds(self) -> list[dict]:
        all_kinds = self.app.blank_kinds()
        supported = [k for k in all_kinds if k.get("supported", True)]
        return supported or all_kinds

    def kind(self) -> dict:
        kinds = self.kinds()
        return next((k for k in kinds if k["family"] == self.family), kinds[0])

    def _missing_quadra_rom(self, kinds: list[dict]) -> bool:
        q_kind = next((k for k in kinds if k["family"] == "quadra800"), None)
        if q_kind is None or q_kind["available"] or not q_kind.get("supported", True):
            return False
        roms = getattr(self.app, "roms", None)
        paths = getattr(self.app, "paths", None)
        if roms is not None and paths is not None:
            from .. import quadra
            return quadra.package_present(paths) and not roms.available("quadra800")
        return "Quadra 800 ROM" in (q_kind.get("reason") or "")

    def _compact_model_info(self, kind: dict) -> dict | None:
        models = kind.get("compact_models") or []
        if not models:
            return None
        return next((m for m in models if m["value"] == self.compact_model), models[-1])

    def _selected_missing_rom(self, kind: dict) -> str | None:
        if kind["family"] == COMPACT_68K:
            cm = self._compact_model_info(kind)
            if cm and not cm.get("rom_available"):
                return cm["rom_kind"]
        elif kind["family"] == OLDWORLD_PPC and not kind.get("rom_available"):
            return kind.get("rom_kind") or "pmac-7500"
        return None

    def doc(self):
        try:
            free = shutil.disk_usage(self.app.paths.machines).free
        except OSError:
            free = None
        kinds = self.kinds()
        kind = self.kind()
        if self.family != kind["family"]:
            self.family = kind["family"]
        if self.size not in [str(g) for g in kind["sizes_gb"]]:
            self.size = str(kind["default_gb"])
        compact_models = kind.get("compact_models") or []
        cm_info = self._compact_model_info(kind) if self.family == COMPACT_68K else None
        if cm_info:
            self.compact_model = cm_info["value"]
        has_scsi = cm_info["has_scsi"] if cm_info else True
        sel_miss_rom = self._selected_missing_rom(kind)
        from .g5_oobe import ROM_INFO
        rom_btn_label = f"Download {ROM_INFO[sel_miss_rom]['card_label']} ROM…" if sel_miss_rom in ROM_INFO else None
        if self.family == COMPACT_68K:
            reason_text = (
                f"{cm_info['label']} needs its Mac ROM to start. Download or copy it below."
                if sel_miss_rom and cm_info else None
            )
        elif self.family == OLDWORLD_PPC:
            reason_text = (
                kind.get("reason") or "Power Mac 7500 needs a 4 MB Power Mac 7500 ROM."
                if sel_miss_rom else None
            )
        else:
            unavailable = next(
                (k for k in kinds
                 if k["family"] not in (COMPACT_68K, OLDWORLD_PPC) and not k["available"] and k.get("reason")),
                None,
            )
            reason_text = unavailable["reason"] if unavailable else None
        family_opts = [
            (k["family"], k["label"], False if k["family"] in (COMPACT_68K, OLDWORLD_PPC) else not k["available"])
            for k in kinds
        ]
        family_item = (ui.radio("family", "Kind of Computer:", family_opts, self.family)
                       if len(kinds) > 1 else ui.text(f"Kind of Computer: {kind['label']}", "small"))
        items = [ui.columns(ui.icon("winpc" if self.family == "winpc" else "disk", 32),
                            ui.stack(ui.text("Make an empty disk for a new system." if self.family == "winpc"
                                             else "Make an empty disk for a new Mac.", "emphasis"),
                                     ui.text("To install Windows on it, start it up from a Windows CD or ISO."
                                             if self.family == "winpc" else
                                             "To install Mac OS X on it, start it up from an install disc."
                                             if self.guest_os != "classic" else
                                             "To install Mac OS on it, start it up from a Mac OS CD."))),
                 ui.field("name", "Name:", self.name, max_length=63),
                 family_item,
                 ui.text(reason_text, "small") if reason_text else None,
                 ui.buttons(ui.btn("download-quadra-rom", "Download Quadra 800 ROM…"))
                 if self._missing_quadra_rom(kinds) and self.family not in (COMPACT_68K, OLDWORLD_PPC) else None,
                 ui.popup("compact_model", "Model:",
                          [(m["value"], m["label"]) for m in compact_models], self.compact_model)
                 if self.family == COMPACT_68K and compact_models else None,
                 ui.buttons(ui.btn("download-selected-rom", rom_btn_label))
                 if rom_btn_label else None,
                 ui.popup("guest_os", "Operating system:",
                          [(c["value"], c["label"]) for c in kind["guest_os_choices"]], self.guest_os)
                 if kind.get("guest_os_choices") else None,
                 ui.popup("size", "Size:", [(str(g), f"{g} GB") for g in kind["sizes_gb"]], self.size)
                 if has_scsi else ui.text("This Compact Mac uses floppy disks (no SCSI hard disk).", "small"),
                 ui.text(kind["note"], "small") if kind.get("note") else None,
                 ui.text("The disk takes space on this computer only as you fill it."
                         + (f" {ui.human_bytes(free)} available." if free is not None else ""), "small")]
        if self.error:
            items.append(ui.text(self.error, "small"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("create", "Create", default=True)))
        return ui.window(self.doc_id, "New Blank Disk", items, width=480, focus="name")

    async def change(self, id, value):
        if id == "name":
            self.name = str(value or "")
        elif id == "size":
            self.size = str(value)
            await self.panel.refresh()
        elif id == "compact_model":
            models = self.kind().get("compact_models") or []
            if value in [m["value"] for m in models]:
                self.compact_model = str(value)
                self.error = None
            await self.panel.refresh()
        elif id == "family" and value in [
            k["family"] for k in self.kinds()
            if k["available"] or k["family"] in (COMPACT_68K, OLDWORLD_PPC)
        ]:
            if value != self.family:
                self.family = str(value)
                new_kind = self.kind()
                if self.family == "winpc" and new_kind.get("guest_os_choices"):
                    self.guest_os = new_kind["guest_os_choices"][0]["value"]
                else:
                    self.guest_os = "classic"
                self.size = str(new_kind["default_gb"])
                self.error = None
            await self.panel.refresh()
        elif id == "guest_os" and value in [c["value"] for c in self.kind().get("guest_os_choices", [])]:
            self.guest_os = value
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.disk.reopen()
            return
        if id == "download-quadra-rom":
            from .g5_oobe import RomDownloadScreen

            async def on_ready():
                self.family = "quadra800"
                self.guest_os = "classic"
                self.size = str(self.kind()["default_gb"])
                await self.panel.show(self)

            await self.panel.show(RomDownloadScreen(
                self.panel,
                kind="quadra800",
                back=lambda: self.panel.show(self),
                on_ready=on_ready,
            ))
            return
        if id == "download-selected-rom":
            miss = self._selected_missing_rom(self.kind())
            if miss:
                from .g5_oobe import RomDownloadScreen
                await self.panel.show(RomDownloadScreen(
                    self.panel,
                    kind=miss,
                    back=lambda: self.panel.show(self),
                    on_ready=lambda: self.panel.show(self),
                ))
            return
        if id != "create":
            return
        name = values.get("name", self.name)
        miss = self._selected_missing_rom(self.kind())
        if miss:
            from .g5_oobe import RomDownloadScreen

            async def create_after_rom():
                await self.panel.show(self)
                await self.action("create", {"name": name})

            await self.panel.show(RomDownloadScreen(
                self.panel,
                kind=miss,
                back=lambda: self.panel.show(self),
                on_ready=create_after_rom,
                machine_name=str(name or "").strip() or None,
            ))
            return
        try:
            kwargs = {"origin": "panel", "family": self.family, "guest_os": self.guest_os}
            if self.family == COMPACT_68K:
                kwargs["compact_model"] = self.compact_model
            m = self.app.create_blank_machine(name, int(self.size), **kwargs)
        except (MachineError, ValueError) as exc:
            self.name, self.error = str(name or ""), str(exc)
            await self.panel.refresh()
            return
        await self.panel.message(
            "note", f"“{m['name']}” is ready.",
            ("To install Windows on it, attach a Windows CD/ISO in Media Library, then choose Start Up from Disc."
             if self.family == "winpc" else
             "To install Mac OS X on it, connect an install CD or DVD (or add a disc image), "
             "then choose Start Up from Disc." if self.guest_os != "classic" else
             "To install Mac OS on it, put a Mac OS CD in this computer's CD-ROM drive (or add a CD image), "
             "then choose Start Up from CD."), then=lambda: self.disk.reopen(m["id"]))


class ConfirmDelete(Screen):
    doc_id = "confirm-delete"

    def __init__(self, panel, machine, disk: StartupDisk):
        super().__init__(panel)
        self.machine, self.disk = machine, disk

    def doc(self):
        n = len(self.app.checkpoints.list(self.machine.id))
        extra = f" and its {n} checkpoint{'s' if n != 1 else ''}" if n else ""
        if self.machine.quadra:
            from ..savestate import Slot
            if Slot(self.app, self.machine).info():
                extra += " and its saved state"
        return ui.alert(self.doc_id, "caution", f"Delete “{self.machine.name}”?",
                        f"Its disk{extra} will be deleted from this computer. This can't be undone.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("delete", "Delete")))

    async def action(self, id, values):
        if id == "cancel":
            await self.disk.reopen()
            return
        await self.panel.start_job(lambda: self.app.remove_machine_job(self.machine.id, origin="panel"),
                                   f"Deleting “{self.machine.name}”", self._after, allow_force=False)

    async def _after(self, job):
        if job.state == SUCCEEDED:
            await self.panel.message("note", f"“{self.machine.name}” was deleted.", None,
                                     then=lambda: self.disk.reopen(self.app.settings.desired.get("machine.active")))
        else:
            await self.panel.message("caution", f"“{self.machine.name}” was not deleted.", job.message,
                                     then=lambda: self.disk.reopen())


class CdRomDrive(Screen):
    """Live CD-ROM / DVD-ROM drive controls: insert, swap, eject, and Force Eject on lock."""
    doc_id = "cdrom-drive"
    tick = 2.0

    def __init__(self, panel, back):
        super().__init__(panel)
        self.back = back
        self.cdrom: dict = {
            "inserted": None,
            "label": None,
            "tray_open": False,
            "tray_locked": False,
            "live_supported": False,
            "active_device": None,
            "guest_active": False,
            "paused": False,
        }
        self.sources: list[dict] = []
        self.selected: str = "none"
        self.notice: str | None = None
        self.locked_action: tuple[str, str | None] | None = None  # ("eject", None) | ("change", cd_id)

    async def on_tick(self):
        await self._load()
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    async def _load(self):
        app = self.app
        opt = getattr(app, "optical", None)
        drives = await asyncio.to_thread(opt.list) if (opt is not None and opt.present()) else []
        sup = app.supervisor
        if hasattr(sup, "cd_sources"):
            self.sources = sup.cd_sources(drives)
        else:
            self.sources = []
        if callable(getattr(app, "live_cd_state", None)):
            try:
                self.cdrom = await app.live_cd_state()
            except Exception:  # noqa: BLE001
                pass
        valid_ids = {"none"} | {s["id"] for s in self.sources}
        if self.selected not in valid_ids:
            cur = self.cdrom.get("inserted") if sup.active else app.settings.applied.get("media.cd", "none")
            self.selected = cur if cur in valid_ids else "none"

    def _current_id(self) -> str:
        sup = self.app.supervisor
        if sup.active:
            return self.cdrom.get("inserted") or "none"
        val = self.app.settings.applied.get("media.cd", "none")
        return val or "none"

    def doc(self):
        sup = self.app.supervisor
        cur = self._current_id()
        cur_label = self.cdrom.get("label") if sup.active else None
        if not cur_label and cur != "none":
            hit = next((s for s in self.sources if s["id"] == cur), None)
            cur_label = hit["label"] if hit else cur
        status_parts = []
        if cur != "none":
            status_parts.append(f"Inserted: {cur_label}")
        else:
            status_parts.append("No disc inserted")
        if sup.active:
            if self.cdrom.get("paused"):
                status_parts.append("Guest paused")
            elif self.cdrom.get("tray_locked"):
                status_parts.append("In use by guest (tray locked)")
            elif self.cdrom.get("tray_open"):
                status_parts.append("Tray open")
            elif self.cdrom.get("live_supported"):
                status_parts.append("Live swap ready")
            else:
                status_parts.append("Changes apply on restart")
        else:
            status_parts.append("Applies at next startup")

        items = [
            ui.columns(
                ui.icon("cd", 32),
                ui.stack(
                    ui.text("CD-ROM Drive", "emphasis"),
                    ui.text(" · ".join(status_parts)),
                ),
            )
        ]
        rows = [ui.row("none", "No disc (Empty)", "Eject or leave drive empty", "cd", checked=cur == "none")]
        for s in self.sources:
            rows.append(ui.row(s["id"], s["title"], s["where"], "cd", checked=cur == s["id"]))
        items.append(ui.lst("cd", rows, self.selected, rows=5))
        if self.notice:
            items.append(ui.text(self.notice, "small"))

        force_btn = None
        if self.locked_action is not None:
            action_kind, _ = self.locked_action
            force_label = "Force Eject" if action_kind == "eject" else "Force Replace"
            force_btn = ui.btn("force", force_label, align="left")

        can_eject = cur != "none" and not self.cdrom.get("paused")
        can_swap = self.selected != cur and not self.cdrom.get("paused")
        swap_label = "Eject" if self.selected == "none" else ("Swap Disc" if cur != "none" else "Insert Disc")
        items.append(ui.buttons(
            ui.btn("eject", "Eject", align="left", disabled=not can_eject),
            force_btn,
            ui.btn("swap", swap_label, disabled=not can_swap),
            ui.btn("cancel", "Done", default=True),
        ))
        return ui.window(self.doc_id, "CD-ROM Drive", items, width=520)

    async def change(self, id, value):
        if id == "cd":
            self.selected = value or "none"
            self.notice = None
            self.locked_action = None
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        from ..media import MediaError
        if id == "eject":
            await self._run_eject(force=False)
        elif id == "swap":
            target = (values or {}).get("cd") or self.selected
            if target == "none":
                await self._run_eject(force=False)
            else:
                await self._run_change(target, force=False)
        elif id == "force" and self.locked_action is not None:
            kind, target = self.locked_action
            if kind == "eject":
                await self._run_eject(force=True)
            elif target:
                await self._run_change(target, force=True)

    async def _run_eject(self, *, force: bool):
        from ..media import MediaError
        try:
            res = await self.app.live_cd_eject(force=force, origin="panel")
            self.cdrom = res["cdrom"]
            self.selected = "none"
            self.locked_action = None
            self.notice = "Disc ejected."
        except MediaError as exc:
            if exc.code == "tray-locked":
                self.locked_action = ("eject", None)
                self.cdrom["tray_locked"] = True
            else:
                self.locked_action = None
            self.notice = exc.message
        await self._load()
        await self.panel.refresh()

    async def _run_change(self, target: str, *, force: bool):
        from ..media import MediaError
        try:
            res = await self.app.live_cd_change(target, force=force, origin="panel")
            self.cdrom = res["cdrom"]
            self.selected = target
            self.locked_action = None
            self.notice = f"Inserted {self.cdrom.get('label') or target}."
        except MediaError as exc:
            if exc.code == "tray-locked":
                self.locked_action = ("change", target)
                self.cdrom["tray_locked"] = True
            else:
                self.locked_action = None
            self.notice = exc.message
        await self._load()
        await self.panel.refresh()


class StartFromCD(Screen):
    """Start Up from CD: the chosen Mac starts up from a CD once (a disc in this computer's
    CD-ROM drive, or a CD image), with its own disk attached, e.g. to install Mac OS."""
    doc_id = "start-from-cd"
    tick = 2.0          # a disc put in the drive appears

    def __init__(self, panel, machine_id: str, disk: StartupDisk):
        super().__init__(panel)
        self.machine_id, self.disk = machine_id, disk
        self.selected: str | None = None
        self.cds: list[dict] = []
        self.drives: list[dict] = []

    async def on_tick(self):
        await self._load()
        await self.panel.refresh()

    async def _load(self):
        drives = await asyncio.to_thread(self.app.optical.list) if self.app.optical.present() else []
        self.drives = drives
        self.cds = self.app.supervisor.cd_sources(drives)
        if self.selected not in {c["id"] for c in self.cds}:
            self.selected = self.cds[0]["id"] if self.cds else None

    def doc(self):
        m = self.app.machines.get(self.machine_id)
        if m is None:
            return ui.alert(self.doc_id, "caution", "That system isn't on this computer anymore.", None,
                            ui.buttons(ui.btn("cancel", "OK", default=True)))
        sup = self.app.supervisor
        blank = m.needs_cd()
        is_win = getattr(m, "winpc", False)
        disc = "disc" if (m.osx or is_win) else "CD"
        system = "Windows" if is_win else ("Mac OS X" if m.osx else "Mac OS")
        if blank:
            lead = f"“{m.name}” starts up from the {disc} you choose. Its installer can install {system} on the empty disk."
        else:
            lead = f"“{m.name}” starts up from the {disc} you choose, once. Its own disk stays available."
        items = [ui.columns(ui.icon("cd", 32), ui.stack(ui.text(f"Start up from a {disc}", "emphasis"), ui.text(lead)))]
        if self.cds:
            rows = [ui.row(c["id"], c["title"], c["where"], "cd") for c in self.cds]
            items.append(ui.lst("cd", rows, self.selected, rows=4))
        else:
            if m.osx:
                what = ("The disc drive is empty. Put a Mac OS X install disc in it." if self.drives else
                        "Connect a USB CD or DVD drive with a Mac OS X install disc, or add a disc image to Files on the web page.")
            elif is_win:
                what = ("The disc drive is empty. Put a Windows CD in it." if self.drives else
                        "Connect a USB CD or DVD drive with a Windows CD, or add a disc image to Files on the web page.")
            elif self.drives:
                what = "The CD-ROM drive is empty. Put a Mac OS CD in it."
            else:
                what = "Connect a CD-ROM drive (USB) with a Mac OS CD in it, or add a CD image to Files on the web page."
            items.append(ui.text(what))
        if sup.active:
            items.append(ui.text(f"Save your work in {_guest_noun(self.app)} before restarting.", "small"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"),
                                ui.btn("start", "Restart" if sup.active else "Start Up", default=True,
                                       disabled=not self.selected)))
        return ui.window(self.doc_id, "Start Up from Disc" if (m.osx or is_win) else "Start Up from CD", items, width=480)

    async def change(self, id, value):
        if id == "cd":
            self.selected = value
            await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.disk.reopen()
            return
        if id == "start" and self.selected:
            src = self.selected
            m = self.app.machines.get(self.machine_id)
            disc = "disc" if (m is not None and (m.osx or getattr(m, "winpc", False))) else "CD"
            await self.panel.start_job(lambda: self.app.cd_start_job(self.machine_id, src, origin="panel"),
                                       f"Starting up from the {disc}", self._after, allow_force=True)

    async def _after(self, job):
        if job.state == SUCCEEDED:
            if isinstance(self.panel.screen, JobScreen):
                await self.panel.close()
            return
        m = self.app.machines.get(self.machine_id)
        is_win = m is not None and getattr(m, "winpc", False)
        noun = guest_name(m)
        disc = "disc" if (m is not None and (m.osx or is_win)) else "CD"
        await self.panel.message("caution", f"{noun} could not start up from the {disc}.", job.message,
                                 then=lambda: self.disk.reopen())


class NeedsCD(Screen):
    """A start was refused: a blank disk without an OS and no CD to install it from."""
    doc_id = "needs-cd"

    def __init__(self, panel, name: str, blank: bool):
        super().__init__(panel)
        self.name, self.blank = name, blank

    def doc(self):
        from ..supervisor import needs_cd_parts
        machine = startup_machine(self.app)
        osx = bool(machine and machine.osx)
        winpc = bool(machine and getattr(machine, "winpc", False)) or _guest_noun(self.app) == "Windows"
        lead, detail = needs_cd_parts(self.name, self.blank, osx, winpc=winpc)
        msg = (lead if (osx or winpc) else
               f"There's no Mac OS on “{self.name}” yet." if self.blank else "The CD isn't available anymore.")
        return ui.alert(self.doc_id, "note", msg, detail,
                        ui.buttons(ui.btn("options", "Startup Options…"),
                                   ui.btn("disk", "Startup Disk…", default=True)))

    async def action(self, id, values):
        p = self.panel
        if id == "disk":
            await p.show(StartupDisk(p, back=p.show_startup_options))
        else:
            await p.show_startup_options()


class SaveStates(Screen):
    doc_id = "save-states"

    def __init__(self, panel, machine):
        super().__init__(panel)
        from ..savestate import Slot
        self.machine = machine
        self.session = self.app.supervisor.session
        self.info = Slot(self.app, machine).info()
        self.confirm = None

    def doc(self):
        sup = self.app.supervisor
        if self.confirm:
            title, detail, button = {
                "save": ("Replace the saved state?", "The previous game position will be lost.", "Replace"),
                "restore": ("Restore the saved state?",
                            "Mac OS shuts down first. Your current disk will be kept in Checkpoints "
                            "as “Before Restore State”. Unsaved work in open applications may be lost.",
                            "Restore State"),
                "delete": ("Delete the saved state?", "This leaves the current disk and checkpoints in place.",
                           "Delete"),
                "share": ("Turn off Shared volume?",
                          "Save your work first. Mac OS will restart. This turns off the shared folder "
                          "for all systems. Your shared files stay on this computer.", "Turn Off and Restart"),
            }[self.confirm]
            return ui.alert("confirm-state", "caution", title, detail,
                            ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("confirm", button)))
        created = (self.info or {}).get("created")
        when = created.replace("T", " ").split(".")[0] + " UTC" if created and created.endswith("Z") else created
        items = [ui.facts(("Mac", self.machine.name), ("Saved", when or "No saved state"))]
        blocked = self.app.settings.applied.get("share.enabled")
        if blocked:
            items += [ui.text("Save states need Shared volume turned off. Quit your game before restarting."),
                      ui.buttons(ui.btn("share", "Turn Off Shared Volume…"))]
        else:
            items.append(ui.text("Save State pauses the Mac briefly to copy its disk and memory. "
                                 "Restore State returns to that point, even after you turn off the computer."))
        ready = sup.state == "running" and sup.mac_os_up and not sup.paused
        items.append(ui.buttons(ui.btn("delete", "Delete…", align="left") if self.info else None,
                                ui.btn("save", "Save State", disabled=blocked or not ready),
                                ui.btn("restore", "Restore State…", disabled=blocked or not self.info
                                       or (sup.active and not ready)), ui.btn("cancel", "Done", default=True)))
        return ui.window(self.doc_id, "Save States", items, width=488)

    async def action(self, id, values):
        from ..savestate import start_job
        p = self.panel
        if id == "cancel":
            if self.confirm:
                self.confirm = None
                await p.show(self)
            else:
                await p.show_recovery()
            return
        if self.confirm:
            if id != "confirm":
                return
            id, self.confirm = self.confirm, None
        elif id in ("restore", "delete", "share") or (id == "save" and self.info):
            self.confirm = id
            await p.show(self)
            return
        elif id != "save":
            return
        if id == "share":
            settings = self.app.settings
            if settings.pending_keys() or self.session != self.app.supervisor.session:
                await p.message("caution", "Review pending settings before restarting.",
                                then=p.show_recovery)
                return
            rev = settings.patch(settings.revision, {"share.enabled": False}, self.app.validation_context())
            await p.start_job(lambda: self.app.apply_job(rev, True, origin="panel"),
                              "Turning off Shared volume", self._after)
            return
        title = {"restore": "Restoring state", "save": "Saving state", "delete": "Deleting state"}[id]
        await p.start_job(lambda: start_job(self.app, self.machine.id, self.session,
                                            (self.info or {}).get("created"), id), title, self._after)

    async def _after(self, job):
        if job.state != SUCCEEDED:
            await self.panel.message("caution", "Could not finish the operation.", job.message,
                                     then=self.panel.show_recovery)
        elif job.kind == "state.delete":
            await self.panel.show(SaveStates(self.panel, self.machine))
        else:
            await self.panel.close()


class ConfirmRestore(Screen):
    doc_id = "confirm-restore"

    def __init__(self, panel, machine_id, cp_id, back):
        super().__init__(panel)
        self.machine_id, self.cp_id, self.back = machine_id, cp_id, back

    def doc(self):
        machine = self.app.machines.get(self.machine_id)
        detail = ("Mac OS X shuts down first. Its disk and startup memory return to this checkpoint; "
                  "changes made since then will be replaced." if machine is not None and machine.osx else
                  "Windows shuts down first. Everything changed on its disk since the checkpoint will be replaced."
                  if machine is not None and getattr(machine, "winpc", False) else
                  "Mac OS shuts down first. Everything changed on its disk since the checkpoint will be replaced.")
        return ui.alert(self.doc_id, "caution", "Restore this checkpoint?", detail,
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("restore", "Restore")))

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        await self.panel.start_job(lambda: self.app.restore_job(self.machine_id, self.cp_id, origin="panel"),
                                   "Restoring the checkpoint", self._after)

    async def _after(self, job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            await self.panel.message("caution", "The checkpoint was not restored.", job.message,
                                     then=self.panel.show_recovery)


# --- first-time setup and import -------------------------------------------------------

class SetupWelcome(Screen):
    doc_id = "setup-welcome"

    def __init__(self, panel, back=None, skip_timezone: bool = False):
        super().__init__(panel)
        self.back = back
        self.skip_timezone = skip_timezone
        self.source = "catalog"
        if (not skip_timezone and self.app.settings.desired.get("system.timezone", "UTC") == "UTC"
                and callable(getattr(self.app, "prefetch_timezone", None))):
            self.app.prefetch_timezone()

    def doc(self):
        first = not self.app.machines.list()
        swap = bool(self.app.settings.desired.get("input.swap_command_option"))
        items = [ui.text("Welcome to RetroBoot" if first else "Install a Mac", "emphasis"),
                 ui.text("RetroBoot needs a Mac OS system to start. Choose where to get one."),
                 ui.radio("source", "Install from:", [("catalog", "RetroBoot downloads or the Internet"
                                                      if self.app.lab_auth is not None else
                                                      "The Internet (RetroBoot Mac library)"),
                                                      ("usb", "A USB disk")], self.source),
                 ui.popup("input.swap_command_option", "Command key:",
                          [("mac", "Mac-style (Win = Command)"), ("pc", "PC-style (Alt = Command)")],
                          "pc" if swap else "mac"),
                 ui.text("Press Alt+Q to quit or Alt+S to save (Windows key = Option)." if swap else
                         "Press Windows+Q to quit or Windows+S to save (Alt = Option).", "small"),
                 ui.buttons(ui.btn("bluetooth", "Bluetooth…")) if self.app.bluetooth.capable() else None,
                 ui.buttons(ui.btn("network", "Network…"),
                            ui.btn("cancel", "Back") if self.back else ui.btn("poweroff", "Shut Down"),
                            ui.btn("continue", "Continue", default=True))]
        return ui.window(self.doc_id, "RetroBoot Setup", items, width=480)

    async def change(self, id, value):
        if id == "source":
            self.source = value
        elif id == "input.swap_command_option":
            swap = (value == "pc") if isinstance(value, str) else bool(value)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap})
            await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        me = lambda: p.show(self)
        if "input.swap_command_option" in values:
            val = values["input.swap_command_option"]
            swap = (val == "pc") if isinstance(val, str) else bool(val)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap})
        if id == "continue":
            src = values.get("source") or self.source
            nxt = lambda: p.show(CatalogList(p, back=me) if src == "catalog" else UsbList(p, back=me))
            if not self.skip_timezone and not self.app.machines.list() and self.app.settings.desired.get("system.timezone", "UTC") == "UTC":
                # A new computer whose clock zone nobody chose yet; the installer's Time Zone
                # step (or an earlier visit) already set one otherwise.
                await p.show(TimeZone(p, back=me, next_=nxt))
            else:
                await nxt()
        elif id == "network":
            await p.show(NetworkWeb(p, back=me))
        elif id == "bluetooth":
            from .bluetooth import BluetoothDevices
            await p.show(BluetoothDevices(p, back=me))
        elif id == "cancel" and self.back:
            await self.back()
        elif id == "poweroff":
            await p.show_power_alert()


class ImageServers(Screen):
    doc_id = "image-servers"
    key = "catalog.urls"

    def __init__(self, panel, back):
        super().__init__(panel)
        self.back = back
        self.urls = self.app.settings.desired.get(self.key, []).copy()
        self.initial = self.urls.copy()
        self.selected: str | None = None
        self.address = ""
        self.error = ""

    def doc(self):
        rows = [ui.row(str(index), url, None, "web") for index, url in enumerate(self.urls)]
        items = [
            ui.text("Add the HTTPS address of a machine catalog."),
            ui.lst("servers", rows, self.selected, rows=4),
            ui.field("url", "Catalog URL", self.address, placeholder="https://example.com/catalog.json",
                     max_length=2048),
            ui.buttons(ui.btn("add", "Add"), ui.btn("remove", "Remove", disabled=self.selected is None)),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("save", "Save", default=True)))
        return ui.window(self.doc_id, "Image Servers", items, width=540)

    async def change(self, id, value):
        if id == "servers":
            self.selected = value
            await self.panel.refresh()
        elif id == "url" and isinstance(value, str):
            self.address = value

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        address = values.get("url", self.address)
        self.address = address.strip() if isinstance(address, str) else ""
        self.error = ""
        try:
            if id == "add" or (id == "save" and self.address):
                if not self.address:
                    raise ValueError("Enter a catalog URL.")
                self.urls = schema.validate_catalog_urls(self.urls + [self.address])
                self.address = ""
            elif id == "remove" and self.selected is not None:
                self.urls.pop(int(self.selected))
                self.selected = None
            if id == "save":
                if self.app.settings.desired.get(self.key, []) != self.initial:
                    self.error = "Image servers changed in another window. Reopen Image Servers to edit the current list."
                elif self.urls != self.initial:
                    await self.app.apply_engine.change_and_apply({self.key: self.urls})
                if not self.error:
                    await self.back()
                    return
        except (ValueError, IndexError) as exc:
            self.error = str(exc)
        await self.panel.refresh()


def _catalog_hero_picks(items: list) -> tuple[Any, Any]:
    """Return ``(featured_deluxe, featured_base)`` for Download a Mac hero choice."""
    fn = getattr(_catalogs, "first_boot_picks", None)
    if callable(fn):
        try:
            got = fn(items)
            if isinstance(got, tuple) and len(got) == 2 and all(got):
                return got
        except Exception:
            pass
    deluxe = next((it for it in items if not getattr(it, "older", False) and (
        "os922-mega-deluxe" in str(it.entry.get("id") or "").lower()
        or "mega-deluxe" in str(it.entry.get("id") or "").lower()
    )), None)
    base = next((it for it in items if not getattr(it, "older", False) and (
        "os922-full" in str(it.entry.get("id") or "").lower()
        or (it.entry.get("osVersion") == "9.2.2"
            and "deluxe" not in str(it.entry.get("id") or "").lower()
            and "deluxe" not in str(it.entry.get("name") or "").lower())
    )), None)
    if deluxe is not None and base is not None and deluxe.key != base.key:
        return deluxe, base
    return None, None


PIPPIN_CATALOG_KEY = "__pippin_console__"


def space_for_download(app, item):
    if item is not None and callable(getattr(app, "import_space", None)):
        return app.import_space(item.entry)
    return None


def download_fits(app, item):
    space = space_for_download(app, item)
    return space is None or space[0] <= space[1]


class CatalogList(Screen):
    """Download a System: RetroBoot downloads (with a stored sign-in) and the Internet catalog in
    one list (catalogs.arrange: one row per Mac, a family's older versions after "Show older
    versions", Macs this computer already has marked Installed); also includes Apple / Bandai Pippin
    when the host runtime supports it so users can install or switch to Pippin from an existing Mac
    setup; From a USB Disk… for machine archives.  ``then(panel, job, back)`` follows a download
    (after_download: start up with the new Mac?); without it, first-time setup's Installed."""
    doc_id = "setup-catalog"

    def __init__(self, panel, back, on_installed=None, then=None):
        super().__init__(panel)
        self.back = back
        self.items: list | None = None          # catalogs.Listed
        self.errors: dict[str, str] = {}
        self.sources: list[str] = []
        self.error: str | None = None           # every catalog failed
        self.selected: str | None = None
        self.folder_selected: str | None = None
        self.show_older = False
        self.group: str | None = None
        self.show_library: bool | None = None
        self.on_installed = on_installed
        self.then = then
        self.recommended = None
        self.loading = self.app.loop.create_task(self._load())

    async def _reload(self):
        if not self.loading.done():
            self.loading.cancel()
        self.items, self.error, self.errors = None, None, {}
        self.loading = self.app.loop.create_task(self._load())
        await self.panel.show(self)

    async def _load(self):
        cats = self.app.catalogs
        try:
            results, self.errors = await cats.fetch_all()
            self.sources = [sid for sid, _ in results]
            self.items = cats.listing(results)
            self.error = next(iter(self.errors.values())) if self.errors and len(self.errors) == len(results) else None
            from ..catalogs import recommended
            items = self.items or []
            rec = recommended(items)
            # Never recommend downgrading to 9.2.1 when any 9.2.2 Mac is already installed.
            has_922 = any(
                str((getattr(m, "meta", None) or {}).get("os_version") or "").startswith("9.2.2")
                for m in self.app.machines.list()
            ) or any(
                it.known and str(it.entry.get("osVersion") or "").startswith("9.2.2") for it in items
            )
            if rec is not None and has_922 and str(rec.entry.get("osVersion") or "").startswith("9.2.1"):
                rec = None
            self.recommended = rec
            deluxe, base = _catalog_hero_picks(items)
            d_id = str((deluxe.entry.get("id") if deluxe else "") or "").lower()
            prefer_hero = deluxe is not None and not deluxe.known and (
                "mega-deluxe" in d_id or not any(str(it.entry.get("osVersion") or "").startswith("9.2.2") for it in items)
            )
            first = (deluxe if prefer_hero else None) or (
                self.recommended or next((it for it in self.visible() if not it.known), None)
                or next(iter(self.visible()), None)
            )
            if first is deluxe and base and not download_fits(self.app, deluxe):
                first = base
            if not self.error and not self.find(self.selected):
                self.selected = first.key if first else None
            groups = self._available_groups()
            self.folder_selected = f"group:{groups[0][0]}" if groups else None
        except Exception:  # noqa: BLE001 -- shown as a catalog error, never a stuck progress bar
            log.exception("catalog listing failed")
            self.items, self.errors, self.error = [], {}, "The catalog could not be loaded."
            self.recommended = None
            self.folder_selected = None
        finally:
            if self.items is None:
                self.items = []
            if self.panel.screen is self:
                await self.panel.refresh()

    def _available_groups(self) -> list[tuple[str, str, str, list]]:
        items = self.items or []
        out = []
        for gid, title, subtitle in _catalogs.OS_GROUPS:
            if gid == "pippin":
                continue
            gitems = [
                it for it in items
                if _catalogs.os_group(it.entry) == gid and (self.show_older or not it.older or it.key == self.selected)
            ]
            if gitems:
                out.append((gid, title, subtitle, gitems))
        return out

    def _folder_mode(self) -> bool:
        return len(self._available_groups()) > 1

    def visible(self) -> list:
        out = [it for it in self.items or [] if self.show_older or not it.older or it.key == self.selected]
        if self._folder_mode() and self.group is not None:
            out = [it for it in out if _catalogs.os_group(it.entry) == self.group]
        return out

    def find(self, key: str | None):
        return next((it for it in self.items or [] if it.key == key), None)

    def _pippin_available(self) -> bool:
        try:
            from .oobe import pippin_supported
            if not pippin_supported(self.app)[0]:
                return False
            caps = self.app.capabilities() if callable(getattr(self.app, "capabilities", None)) else {}
            if isinstance(caps, dict) and "emulator_pippin" in caps and not caps.get("emulator_pippin"):
                return False
            return True
        except Exception:
            return False

    def _pippin_installed(self) -> bool:
        try:
            return any(getattr(m, "pippin", False) for m in self.app.machines.list())
        except Exception:
            return False

    def _pippin_row(self) -> dict:
        detail = "Classic game console · Archive.org & USB games"
        if self._pippin_installed():
            detail += " · Installed"
        return ui.row(PIPPIN_CATALOG_KEY, "Apple / Bandai Pippin", detail, "pippin")

    def _folder_rows(self, groups: list[tuple[str, str, str, list]], pippin_ok: bool) -> list[dict]:
        rows = []
        for gid, title, subtitle, gitems in groups:
            count = len(gitems)
            installed_n = sum(1 for it in gitems if it.known)
            count_text = f"{count} edition{'s' if count != 1 else ''}"
            if installed_n:
                count_text += f" ({installed_n} installed)"
            rows.append(ui.row(f"group:{gid}", title, f"{count_text} · {subtitle}", "folder"))
        if pippin_ok:
            rows.append(self._pippin_row())
        return rows

    def _pick_default_in_group(self, gid: str) -> str | None:
        items = [
            it for it in (self.items or [])
            if _catalogs.os_group(it.entry) == gid and (self.show_older or not it.older)
        ]
        if not items:
            items = [it for it in (self.items or []) if _catalogs.os_group(it.entry) == gid]
        pick = (
            next((it for it in items if it is self.recommended and not it.known), None)
            or next((it for it in items if not it.known), None)
            or (items[0] if items else None)
        )
        return pick.key if pick else None

    def _partial_info(self, it) -> tuple[int, int]:
        if it is None:
            return 0, 0
        dl = download_of(it.entry)
        total = int(dl.get("archiveBytes") or 0)
        partial = it.entry.get("partial_bytes")
        if isinstance(partial, int) and 0 < partial < total:
            return partial, total
        sha = dl.get("sha256")
        dl_dir = getattr(self.app.paths, "downloads", None)
        if sha and dl_dir:
            try:
                part = dl_dir / f"{sha}.part"
                if part.is_file():
                    have = part.stat().st_size
                    if 0 < have < total:
                        return have, total
            except OSError:
                pass
        return 0, total

    def _paused_text(self, have: int, total: int) -> str:
        mib = 1024 * 1024
        if total >= mib:
            return f"Paused · {have // mib} of {total // mib} MB"
        return f"Paused · {ui.human_bytes(have)} of {ui.human_bytes(total)}"

    def detail(self, it) -> str:
        """"Mac OS 8.1 · Color 68k · 58 MB" (the OS when the name doesn't say it), "Internet" for a
        Mac from the Internet catalog beside RetroBoot downloads, "Installed" when it's here."""
        from ..catalogs import CUSTOM_PREFIX, entry_family, friendly_family_label, os_label
        e = it.entry
        labelled = it.source.startswith(CUSTOM_PREFIX) or (it.source == "internet" and "lab" in self.sources)
        parts = [self.app.catalogs.label(it.source)] if labelled else []
        osl = os_label(e["osVersion"])
        if osl and osl.lower() not in e["name"].lower():
            parts.append(osl)
        hw_label = friendly_family_label(entry_family(e))
        if hw_label:
            parts.append(hw_label)
        if _missing_rom_kind(self.app, _rom_kind_for_entry(e)):
            parts.append("Needs ROM")
        if it is self.recommended:
            parts.append("Recommended")
        have, total = self._partial_info(it)
        if have > 0:
            parts.append(self._paused_text(have, total))
        else:
            parts.append(ui.human_bytes(download_of(e)['archiveBytes']) + " download")
        if it.known:
            parts.append("Installed")
        return " · ".join(parts)

    def doc(self):
        items = [ui.text("Choose a system to download. It appears in Startup Disk." if self.app.machines.list() else
                         "Choose a system to download and install.")]
        pippin_ok = self._pippin_available()
        groups = self._available_groups() if self.items is not None else []
        folder_mode = self._folder_mode()
        if folder_mode and self.group is not None and not any(g[0] == self.group for g in groups):
            self.group = None
        in_folder_view = folder_mode and self.group is None
        in_group_view = folder_mode and self.group is not None
        folder_rows: list[dict] = []
        show_lib = False

        if self.items is None:
            items += [ui.text("Loading the system library…"), ui.progress(None)]
        elif self.error:
            items.append(ui.text(self.error, "emphasis"))
            if "network" not in self.error.lower():
                items.append(ui.text("Check your network connection, then try again."))
            if pippin_ok:
                items.append(ui.lst("entry", [self._pippin_row()], self.selected, rows=2))
                if self.selected == PIPPIN_CATALOG_KEY:
                    items.append(ui.text(
                        "Turn RetroBoot into an Apple / Bandai Pippin console with Archive.org or USB games. "
                        "Switch systems in Startup Disk.",
                        "small",
                    ))
        else:
            deluxe, base = _catalog_hero_picks(self.items)
            d_id = (deluxe.entry.get("id", "") if deluxe else "").lower()
            has_922 = any(str(it.entry.get("osVersion") or "").startswith("9.2.2") for it in self.items)
            hero_shown = (
                deluxe is not None and base is not None and not getattr(deluxe, "known", False)
                and ("mega-deluxe" in d_id or not has_922)
            )
            show_lib = (not hero_shown) or bool(self.show_library) or in_group_view or (
                self.selected not in {None, deluxe.key if deluxe else None, base.key if base else None}
            )
            if hero_shown and not show_lib:
                hero_val = self.selected if self.selected in (deluxe.key, base.key) else ""
                is_mega = d_id.startswith("os922-mega-deluxe")
                d_label = "Mac OS 9.2.2 Mega Deluxe — Recommended" if is_mega else f"{deluxe.entry['name']} — Recommended"
                b_label = "Mac OS 9.2.2 — Classic Clean desktop" if is_mega else f"{base.entry['name']} — Classic Clean desktop"
                if not download_fits(self.app, deluxe):
                    d_label = d_label.replace(" — Recommended", " — Needs more space")
                    if download_fits(self.app, base):
                        b_label += " — Recommended"
                d_desc = ("Mega Deluxe includes Kid Pix Studio Deluxe and games · "
                          if is_mega else f"{deluxe.entry['name']}: {ui.clip_words(deluxe.entry.get('summary') or '', 110)} · ")
                b_desc = ("Mac OS 9.2.2: Classic Clean Mac OS 9 desktop · "
                          if is_mega else f"{base.entry['name']}: Classic Clean desktop · ")
                items.append(ui.group("Recommended Picks", [
                    ui.radio("hero_pick", "", [
                        (deluxe.key, d_label),
                        (base.key, b_label),
                    ], hero_val),
                    ui.text(d_desc + ui.human_bytes(download_of(deluxe.entry)["archiveBytes"]) + " download", "small"),
                    ui.text(b_desc + ui.human_bytes(download_of(base.entry)["archiveBytes"]) + " download", "small"),
                ]))
                items.append(ui.checkbox("library", f"Browse all {len(self.items)} systems", show_lib))
            elif hero_shown:
                items.append(ui.checkbox("library", f"Browse all {len(self.items)} systems", True))
            if show_lib:
                if in_folder_view:
                    folder_rows = self._folder_rows(groups, pippin_ok)
                    valid_fids = {r["id"] for r in folder_rows}
                    if self.folder_selected not in valid_fids:
                        self.folder_selected = folder_rows[0]["id"] if folder_rows else None
                    items.append(ui.text("Choose an operating system to see available editions.", "small"))
                    items.append(ui.lst(
                        "entry",
                        folder_rows,
                        self.folder_selected,
                        rows=min(7, max(4, len(folder_rows))),
                        activate="click",
                    ))
                    if any(it.older for it in self.items):
                        items.append(ui.checkbox("older", "Show older versions", self.show_older))
                else:
                    if in_group_view:
                        group_choices = [(gid, f"{title} ({len(gitems)})") for gid, title, _sub, gitems in groups]
                        items.append(ui.columns(
                            ui.popup("os_group", "OS Version:", group_choices, self.group),
                            ui.buttons(ui.btn("folders", "Back")),
                        ))
                    vis = self.visible()
                    if not self.find(self.selected) and not (not folder_mode and pippin_ok and self.selected == PIPPIN_CATALOG_KEY):
                        self.selected = vis[0].key if vis else None
                    elif in_group_view and self.find(self.selected) and _catalogs.os_group(self.find(self.selected).entry) != self.group:
                        self.selected = vis[0].key if vis else None
                    rows = [ui.row(it.key, it.entry["name"], self.detail(it), "mac") for it in vis]
                    if pippin_ok and not folder_mode:
                        rows.append(self._pippin_row())
                    items.append(ui.lst("entry", rows, self.selected, rows=5 if hero_shown else 7))
                    if any(it.older for it in self.items):
                        items.append(ui.checkbox("older", "Show older versions", self.show_older))
            sel = self.find(self.selected)
            if sel and (not show_lib or not in_folder_view):
                if show_lib:
                    items.append(ui.text(ui.clip_words(sel.entry["summary"], 300), "small"))
            elif (
                pippin_ok
                and show_lib
                and (
                    (in_folder_view and self.folder_selected == PIPPIN_CATALOG_KEY)
                    or (not folder_mode and self.selected == PIPPIN_CATALOG_KEY)
                )
            ):
                items.append(ui.text(
                    "Set up Apple / Bandai Pippin with Bluetooth or USB controllers and Archive.org or USB games. "
                    "Switch systems in Startup Disk.",
                    "small",
                ))
            for sid, why in self.errors.items():
                items.append(ui.text(f"{self.app.catalogs.label(sid)}: {why}", "small"))

        folders = in_folder_view and show_lib
        sel = None if folders else self.find(self.selected)
        space = space_for_download(self.app, sel)
        full = bool(space and space[0] > space[1])
        if space:
            need, free = space
            items.append(ui.text(f"Needs {ui.human_bytes(need)} of {ui.human_bytes(free)} free."
                                 + (" Choose a smaller system." if full else ""), "emphasis" if full else "small"))
        pippin_sel = pippin_ok and (
            self.selected == PIPPIN_CATALOG_KEY
            or (in_folder_view and self.folder_selected == PIPPIN_CATALOG_KEY and sel is None)
        )
        folder_open_ready = folders and bool(self.folder_selected) and not pippin_sel
        have, _ = self._partial_info(sel)
        if pippin_sel:
            install_label = "Set Up…"
        elif folder_open_ready:
            install_label = "Open"
        elif have > 0:
            install_label = "Resume"
        else:
            install_label = "Download"
        cancel_label = "Cancel" if self.then else ("Close" if in_group_view else "Back")
        items.append(ui.buttons(ui.btn("servers", "Image Servers…", align="left"),
                                ui.btn("network", "Network…") if self.error or self.errors else None))
        items.append(ui.buttons(ui.btn("usb", "From a USB Disk…", align="left"),
                                ui.btn("retry", "Try Again") if self.error or self.errors else None,
                                ui.btn("cancel", cancel_label),
                                ui.btn("install", install_label, default=True,
                                       disabled=full or not (sel or pippin_sel or folder_open_ready))))
        # A new focus hint after loading makes the first arrow key change the
        # edition, even when the presenter kept this window open during fetch.
        focus = None if self.items is None else ("retry" if self.error else "entry" if show_lib else "hero_pick")
        return ui.window(self.doc_id, "Download a System", items, width=580, focus=focus)

    async def change(self, id, value):
        if id == "hero_pick" and self.find(value):
            self.selected = value
            await self.panel.refresh()
        elif id == "library":
            self.show_library = bool(value)
            if not self.show_library:
                self.group = None
                deluxe, base = _catalog_hero_picks(self.items or [])
                if deluxe and base and self.selected not in (deluxe.key, base.key):
                    self.selected = deluxe.key if download_fits(self.app, deluxe) else base.key
            await self.panel.refresh()
        elif id == "entry" and isinstance(value, str):
            if value.startswith("group:"):
                self.folder_selected = value
                self.selected = None
            elif value == PIPPIN_CATALOG_KEY:
                self.folder_selected = value
                self.selected = value
            else:
                self.selected = value
            await self.panel.refresh()
        elif id == "older":
            self.show_older = bool(value)
            await self.panel.refresh()
        elif id == "os_group" and isinstance(value, str):
            if any(g[0] == value for g in self._available_groups()):
                self.group = value
                self.selected = self._pick_default_in_group(value)
                await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.back()
        elif id == "folders":
            self.group = None
            self.show_library = True
            await p.refresh()
        elif id == "usb":
            await p.show(UsbList(p, back=lambda: p.show(self), on_installed=self.on_installed, then=self.then))
        elif id == "servers":
            await p.show(ImageServers(p, self._reload))
        elif id == "retry":
            await self._reload()
        elif id == "network":
            await p.show(NetworkWeb(p, back=self._reload))
        elif id in ("install", "entry"):
            val_entry = values.get("entry")
            if not self.show_library and self.find(values.get("hero_pick")):
                self.selected = values["hero_pick"]
            if self._folder_mode() and self.group is None and (self.show_library or not self.find(self.selected)):
                chosen = val_entry or self.folder_selected
            elif id == "entry":
                chosen = val_entry or self.folder_selected or self.selected
            else:
                chosen = val_entry if (isinstance(val_entry, str) and self.find(val_entry)) else (
                    self.selected or val_entry or (self.folder_selected if self._folder_mode() and self.group is None else None)
                )
            if isinstance(chosen, str) and chosen.startswith("group:"):
                gid = chosen.split(":", 1)[1]
                if any(g[0] == gid for g in self._available_groups()):
                    self.folder_selected = chosen
                    self.group = gid
                    self.selected = self._pick_default_in_group(gid)
                    await p.refresh()
                return
            if chosen == PIPPIN_CATALOG_KEY and self._pippin_available():
                from .pippin_oobe import PippinWelcomeScreen
                await p.show(PippinWelcomeScreen(p, back=lambda: p.show(self)))
                return
            it = self.find(chosen)
            if not it:
                return
            spec = {"source": "catalog", "id": it.entry["id"], "catalog": it.source}
            then = self.then
            # A failed or stopped download comes back to this list (Try Again, another Mac);
            # after a download that worked, Not Now goes where the list came from.
            back = lambda job: self.back if job.state == SUCCEEDED else (lambda: p.show(self))

            async def start_import(extra_spec: dict | None = None) -> None:
                full_spec = {**spec, **(extra_spec or {})}
                await p.start_job(lambda: self.app.import_job(full_spec, origin="panel"),
                                  f"Downloading “{it.entry['name']}”",
                                  (lambda job: then(p, job, back(job))) if then else
                                  (lambda job: after_import(p, job, back(job), self.on_installed)),
                                  allow_cancel=True)

            from ..catalogs import entry_family
            from ..machines import WINPC
            if entry_family(it.entry) == WINPC:
                from .win_oobe import WinWelcomeScreen
                await p.show(WinWelcomeScreen(
                    p, back=lambda: p.show(self),
                    on_accepted=lambda: start_import({"copyright_accepted": True}),
                ))
                return
            from .g5_oobe import G5HardwareGraphicsScreen, RomDownloadScreen, g5_wizard_eligible
            if g5_wizard_eligible(self.app, entry_id=it.entry.get("id"), name=it.entry.get("name"),
                                  os_version=it.entry.get("osVersion"), guest_os=it.entry.get("guestOS")):
                await p.show(G5HardwareGraphicsScreen(
                    p,
                    it.entry["name"],
                    back=lambda: p.show(self),
                    on_selected=lambda fam, g5_settings: start_import({"family": fam, "settings": g5_settings}),
                    os_version=it.entry.get("osVersion"),
                ))
                return
            miss_rom = _missing_rom_kind(self.app, _rom_kind_for_entry(it.entry))
            if miss_rom:
                await p.show(RomDownloadScreen(
                    p,
                    kind=miss_rom,
                    back=lambda: p.show(self),
                    on_ready=lambda: start_import(),
                    machine_name=it.entry["name"],
                ))
                return
            await start_import()


class UsbList(Screen):
    doc_id = "setup-usb"

    def __init__(self, panel, back, on_installed=None, then=None):
        super().__init__(panel)
        self.back = back
        self.items: list[dict] | None = None
        self.selected: str | None = None
        self.on_installed = on_installed
        self.then = then
        self.app.loop.create_task(self._load())

    async def _load(self):
        try:
            self.items = await self.app.archives.list()
        except Exception:
            log.exception("USB archive scan failed")
            self.items = []
        self.selected = self.items[0]["id"] if self.items else None
        if self.panel.screen is self:
            await self.panel.refresh()

    def doc(self):
        items = []
        if self.items is None:
            items += [ui.text("Looking for machine archives…"), ui.progress(None)]
        elif not self.items:
            items += [ui.text("No machine archives found.", "emphasis"),
                      ui.text("Insert a USB disk containing a RetroBoot machine archive (.tar.gz), "
                              "then click Look Again.")]
        else:
            rows = [ui.row(a["id"], a["name"], f"{ui.human_bytes(a['bytes'])} · {archive_origin(a['origin'])}", "disk")
                    for a in self.items]
            items.append(ui.lst("archive", rows, self.selected, rows=5))
        items.append(ui.buttons(ui.btn("rescan", "Look Again", disabled=self.items is None), ui.btn("cancel", "Back"),
                                ui.btn("install", "Install", default=True, disabled=not self.selected)))
        return ui.window(self.doc_id, "Install from a Disk", items, width=520,
                         focus="archive" if self.items else "rescan" if self.items == [] else None)

    async def change(self, id, value):
        if id == "archive":
            self.selected = value

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.back()
        elif id == "rescan" and self.items is not None:
            self.items = self.selected = None
            await p.refresh()
            self.app.loop.create_task(self._load())
        elif id == "install" and self.selected:
            archive = values.get("archive") or self.selected
            if not any(item["id"] == archive for item in self.items or []):
                return
            then = self.then
            await p.start_job(lambda: self.app.import_job({"source": "archive", "id": archive}, origin="panel"),
                              "Installing the system", (lambda job: then(p, job, self.back)) if then else
                              (lambda job: after_import(p, job, self.back, self.on_installed)))


def archive_origin(origin: str) -> str:
    """"usb:STICK" -> "USB disk “STICK”"; "embedded" -> "the installer"."""
    kind, _, label = str(origin or "").partition(":")
    if kind == "usb":
        return f"USB disk “{label[:24]}”" if label else "USB disk"
    return {"embedded": "the installer", "upload": "uploaded"}.get(kind, kind or "disk")


def stopped_by_user(job: Job) -> bool:
    return (job.error or {}).get("code") == "cancelled"


async def after_import(panel: Panel, job: Job, back, on_installed=None):
    if stopped_by_user(job):
        await back()
        return
    if job.state != SUCCEEDED:
        await panel.message("stop", "The system could not be installed.", job.message, then=back)
        return
    if on_installed:
        await on_installed(job)
        return
    app = panel.app
    if callable(getattr(app, "complete_oobe", None)):
        app.complete_oobe()
    mid = job.result["machine"]
    if app.supervisor.active:
        await panel.show(StartUpWithNew(panel, mid, back))
    else:
        await panel.show(Installed(panel, mid))


async def after_download(panel: Panel, job: Job, back) -> None:
    """Offer to switch to a system added from Startup Disk."""
    if stopped_by_user(job):
        await back()
        return
    if job.state != SUCCEEDED:
        await panel.message("stop", "The system could not be downloaded.", job.message, then=back)
        return
    mid = job.result["machine"]
    await panel.show(StartUpWithNew(panel, mid, back))


class StartUpWithNew(Screen):
    """Offer to switch now or leave the new system in Startup Disk for later."""
    doc_id = "downloaded"

    def __init__(self, panel, machine_id: str, back):
        super().__init__(panel)
        self.machine_id, self.back = machine_id, back

    def doc(self):
        m = self.app.machines.get(self.machine_id)
        name = m.name if m else self.machine_id
        sup = self.app.supervisor
        if sup.active:
            running = f"“{sup.machine.name}”" if sup.machine is not None else "The current system"
            detail = (f"Start up with it now? {running} restarts, so save your work first. "
                      "You can also choose it later in Startup Disk.")
            go = "Restart"
        else:
            detail = "Start up with it now? You can also choose it later in Startup Disk."
            go = f"Start {_guest_noun(self.app, m)}" if m else "Start"
        return ui.alert(self.doc_id, "note", f"“{name}” is on this computer.", detail,
                        ui.buttons(ui.btn("cancel", "Not Now"), ui.btn("go", go, default=True, disabled=m is None)))

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.back()
        elif id == "go":
            await p.start_job(lambda: self.app.select_machine_job(self.machine_id, origin="panel"),
                              "Changing the startup disk", self._after_select)

    async def _after_select(self, job: Job):
        p = self.panel
        m = self.app.machines.get(self.machine_id)
        if job.state != SUCCEEDED or not m or self.app.settings.desired.get("machine.active") != self.machine_id:
            await p.message("caution", "The startup disk was not changed.", job.message, then=self.back)
            return
        noun = _guest_noun(self.app, m)
        if self.app.supervisor.active:
            await p.start_job(lambda: self.app.lifecycle_job("restart", origin="panel"), f"Restarting into {noun}",
                              self._after_start, allow_force=True)
        else:
            await p.start_job(lambda: self.app.lifecycle_job("start", origin="panel"), f"Starting {noun}",
                              self._after_start)

    async def _after_start(self, job: Job):
        if job.state == SUCCEEDED:
            if self.panel.screen is None or isinstance(self.panel.screen, JobScreen):
                await self.panel.close()
            return
        noun = _guest_noun(self.app, self.app.machines.get(self.machine_id))
        await self.panel.message("stop", f"{noun} could not start.", job.message, then=self.panel.show_recovery)


class _SetupStart(Screen):
    """Start the displayed selection. Import only sets machine.active for the first disk."""

    def __init__(self, panel, selected: str | None):
        super().__init__(panel)
        self.selected = selected

    @property
    def ui_theme(self) -> str:
        machine = self.app.machines.get(self.selected)
        return "win98" if getattr(machine, "winpc", False) else "platinum"

    def _noun(self, machine) -> str | None:
        if getattr(machine, "pippin", False):
            return "Pippin"
        return _guest_noun(self.app, machine) if machine else None

    @staticmethod
    def _start_button(noun: str | None):
        return ui.btn("start", f"Start {noun}" if noun else "Start", default=True, disabled=not noun)

    def _is_startup_disk(self) -> bool:
        settings = self.app.settings
        return self.selected == settings.desired.get("machine.active") == settings.applied.get("machine.active")

    async def _start(self):
        p = self.panel
        if not self.app.machines.get(self.selected):
            await p.refresh()
            return
        if self.app.supervisor.active:
            await p.show(StartUpWithNew(p, self.selected, p.show_recovery))
            return
        if not self._is_startup_disk():
            await p.start_job(lambda: self.app.select_machine_job(self.selected, origin="panel"),
                              "Changing the startup disk", self._after_select)
        else:
            await self._launch()

    async def _after_select(self, job):
        if job.state != SUCCEEDED:
            await self.panel.message("caution", "The startup disk was not changed.", job.message,
                                     then=lambda: self.panel.show(self))
            return
        await self._launch()

    async def _launch(self):
        noun = self._noun(self.app.machines.get(self.selected))
        if not noun or not self._is_startup_disk():
            await self.panel.show(self)
            return
        self.app.complete_oobe()
        await self.panel.start_job(lambda: self.app.lifecycle_job("start", origin="panel"),
                                   f"Starting {noun}", self._after)

    async def _after(self, job):
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            noun = self._noun(self.app.machines.get(self.selected)) or "The system"
            await self.panel.message("stop", f"{noun} could not start.", job.message, then=self.panel.show_recovery)


class Installed(_SetupStart):
    doc_id = "setup-done"

    def doc(self):
        machine = self.app.machines.get(self.selected)
        if not machine:
            return ui.alert(self.doc_id, "caution", "The installed system is unavailable.",
                            "Choose another system in Startup Disk.",
                            ui.buttons(ui.btn("setup", "More Setup…", default=True)))
        noun = self._noun(machine)
        if not self._is_startup_disk():
            detail = "Starting this system makes it your startup disk."
        elif self.app.settings.desired.get("startup.autostart", True):
            detail = f"{noun} starts automatically when you turn on this computer."
        else:
            detail = "Automatic startup is off. You can change it in Startup Disk."
        return ui.alert(self.doc_id, "note", f"{machine.name} is installed.", detail,
                        ui.buttons(ui.btn("setup", "More Setup…"), self._start_button(noun)))

    async def action(self, id, values):
        if id == "setup":
            await self.panel.show_recovery()
        elif id == "start":
            await self._start()


# --- time zone ---------------------------------------------------------------------------

def _utc_offset(zone: str) -> str:
    try:
        import datetime as _dt
        import zoneinfo
        off = _dt.datetime.now(zoneinfo.ZoneInfo(zone)).utcoffset()
        mins = int(off.total_seconds() // 60) if off is not None else 0
    except Exception:
        return ""
    sign = "+" if mins >= 0 else "-"
    mins = abs(mins)
    return f"UTC{sign}{mins // 60:02d}:{mins % 60:02d}"


def _local_clock(zone: str) -> str:
    try:
        import datetime as _dt
        import zoneinfo
        return _dt.datetime.now(zoneinfo.ZoneInfo(zone)).strftime("%I:%M %p").lstrip("0")
    except Exception:
        return ""


def _city(zone: str) -> str:
    if "/" not in zone or zone.startswith("Etc/"):
        return zone
    return zone.split("/", 1)[1].replace("_", " ").replace("/", " – ")


class TimeZone(Screen):
    """Region popup + search field + zone list (searchable, region-grouped, network-assisted)."""
    doc_id = "timezone"
    MAX_ROWS = 150

    def __init__(self, panel, back, next_=None, title: str = "Time Zone"):
        super().__init__(panel)
        self.back, self.next_, self.title = back, next_, title
        cur = self.app.settings.desired.get("system.timezone", "UTC")
        # Real places only (no "ROK", "UCT" or "US/Eastern"); a current alias stays listed.
        self.regions = schema.timezone_regions(schema.listed_timezones() | {cur})
        self.selected = cur
        self.region = cur.split("/", 1)[0] if "/" in cur and cur.split("/", 1)[0] in self.regions else "Other"
        self.search = ""
        self.user_touched = False
        self.guessed: str | None = None
        self.guessing = False
        self.guess_note: str | None = None
        if cur == "UTC" and not getattr(self.app, "setup_timezone_confirmed", lambda: False)():
            cached = getattr(self.app, "guessed_timezone", None)
            if isinstance(cached, str) and cached:
                self._apply_guess(cached)
            elif (callable(getattr(self.app, "guess_timezone", None))
                  and getattr(self.app, "loop", None) is not None
                  and getattr(getattr(self.app, "cfg", None), "timezone_guess_urls", None) != []):
                self.guessing = True
                self.app.loop.create_task(self._auto_guess())

    def _apply_guess(self, zone: str) -> None:
        reg = zone.split("/", 1)[0] if "/" in zone else "Other"
        if reg not in self.regions:
            reg = "Other"
        self.regions.setdefault(reg, [])
        if zone not in self.regions[reg]:
            self.regions[reg] = sorted(self.regions[reg] + [zone])
        self.selected = zone
        self.region = reg
        self.guessed = zone
        self.guess_note = f"Suggested from your network: {_city(zone)} ({_utc_offset(zone)})"

    async def _auto_guess(self) -> None:
        zone: str | None = None
        try:
            zone = await self.app.guess_timezone()
        except Exception:
            zone = None
        self.guessing = False
        if zone and not self.user_touched:
            self._apply_guess(zone)
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    async def _detect_now(self) -> None:
        zone: str | None = None
        if callable(getattr(self.app, "guess_timezone", None)):
            try:
                zone = await self.app.guess_timezone(force=True)
            except Exception:
                zone = None
        self.guessing = False
        if not self.user_touched:
            if zone:
                self.search = ""
                self._apply_guess(zone)
            else:
                self.guess_note = "Could not detect your time zone from the network. Choose one above."
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def zones(self) -> list[str]:
        if self.search.strip():
            q = self.search.strip().lower().replace(" ", "_")
            allz = [z for zs in self.regions.values() for z in zs]
            return [z for z in allz if q in z.lower()][: self.MAX_ROWS]
        return self.regions.get(self.region, [])[: self.MAX_ROWS * 4]

    def doc(self):
        zones = self.zones()
        rows = [ui.row(z, _city(z) if not self.search.strip() else z.replace("_", " "), _utc_offset(z)) for z in zones]
        sel = self.selected if self.selected in zones else None
        machine = self.app.machines.get(self.app.settings.desired.get("machine.active"))
        osx = (machine is not None and machine.osx) or (getattr(self.app, "mode", None) == "installer"
                                                       and self.app.startup.style() == "macosx")
        computer = "PC" if _guest_noun(self.app, machine) == "Windows" else "Mac"
        intro = ("Choose RetroBoot's time zone. Mac OS X keeps its own time zone in "
                 "System Preferences → Date & Time." if osx else
                 "Check the local time. Type a city or choose a region." if self.next_ else
                 f"Choose the time zone for the {computer} clock. Type a city, or choose a region.")
        clock = _local_clock(self.selected)
        off = _utc_offset(self.selected)
        meta = f"{off} · {clock}" if off and clock else (off or clock)
        sel_line = f"Selected: {self.selected.replace('_', ' ')}" + (f" ({meta})" if meta else "")
        items = [ui.text(intro),
                 ui.columns(ui.popup("region", "Region:", [(r, r) for r in self.regions], self.region,
                                     disabled=bool(self.search.strip())),
                            ui.field("search", "Search:", self.search, placeholder="City")),
                 ui.lst("zone", rows, sel, rows=6)]
        if sel:
            items.append(ui.text(sel_line, "small"))
        if not zones:
            items.append(ui.text("No matching city. Try a different spelling or clear Search.", "small"))
        elif self.guessing:
            items.append(ui.text("Detecting time zone from your network…", "small"))
        elif self.guess_note:
            items.append(ui.text(self.guess_note, "small"))
        if not self.next_ and self.app.supervisor.active and not osx:
            items.append(ui.text(f"The {computer} clock changes the next time {_guest_noun(self.app)} restarts.", "small"))
        detect_btn = (
            ui.btn("detect", "Detecting…" if self.guessing else "Detect", align="left", disabled=self.guessing)
            if callable(getattr(self.app, "guess_timezone", None)) else None
        )
        items.append(ui.buttons(detect_btn, *self.options(), ui.btn("cancel", "Back"),
                                ui.btn("set", "Continue" if self.next_ else "Set Time Zone", default=True, disabled=not sel)))
        return ui.window(self.doc_id, self.title, items, width=520)

    def options(self):
        return ()

    async def change(self, id, value):
        if id == "region" and value in self.regions:
            self.user_touched = True
            self.region = value
            if self.selected not in self.zones() and self.zones():
                self.selected = self.zones()[0]
        elif id == "search":
            self.user_touched = True
            self.search = str(value or "")[:40]
            zones = self.zones()
            if self.search.strip() and zones and self.selected not in zones:
                # The first match is the choice, so Return after typing a city sets it.
                self.selected = zones[0]
        elif id == "zone" and isinstance(value, str):
            self.user_touched = True
            if value == self.selected:
                return
            self.selected = value
        else:
            return
        self.guess_note = None
        if id in ("zone", "search"):
            self.region = next((r for r, zs in self.regions.items() if self.selected in zs), "Other")
        await self.panel.refresh()

    async def action(self, id, values):
        if id == "cancel":
            await self.back()
            return
        if id == "detect":
            if not self.guessing:
                self.user_touched = False
                self.guessing = True
                self.guess_note = None
                await self.panel.refresh()
                asyncio.create_task(self._detect_now())
            return
        zone = values.get("zone") or self.selected
        if not self.zones() or (self.search.strip() and zone not in self.zones()):
            return
        self.selected = zone
        self.user_touched = True
        if zone != self.app.settings.desired.get("system.timezone"):
            try:
                await self.app.apply_engine.change_and_apply({"system.timezone": zone})
            except schema.ValidationError as exc:
                await self.panel.message("caution", "That time zone is not available.", "; ".join(exc.fields.values()),
                                         then=lambda: self.panel.show(self))
                return
        await (self.next_() if self.next_ else self.back())


from .oobe import OobeWelcome as RpiOobeWelcome  # noqa: E402,F401


class RpiOobeStartupMac(_SetupStart):
    """Choose which preloaded or newly downloaded system to start after setup."""
    doc_id = "oobe-startup-mac"
    guest_background_ok = False

    def __init__(self, panel, back, selected: str | None = None):
        super().__init__(panel, selected or panel.app.settings.desired.get("machine.active"))
        self.back = back

    def doc(self):
        machines = self.app.machines.list()
        ids = {m.id for m in machines}
        desired = self.app.settings.desired.get("machine.active")
        if self.selected not in ids:
            self.selected = desired if desired in ids else (machines[0].id if machines else None)
        selected = next((m for m in machines if m.id == self.selected), None)
        rows = []
        for m in machines:
            if getattr(m, "pippin", False):
                detail, icon_name = "Apple Pippin", "pippin"
            else:
                detail = _catalogs.os_label(m.meta.get("os_version")) or _guest_noun(self.app, m)
                if m.quadra:
                    detail += f" · {FAMILY_LABELS[QUADRA800]}"
                icon_name = "winpc" if getattr(m, "winpc", False) else (
                    "powermac_g5" if getattr(m, "family", None) == "powermac-g5" else "mac")
            rows.append(ui.row(m.id, m.name, detail, icon_name, checked=(m.id == self.selected)))
        items = [
            ui.text("Choose your startup system", "emphasis"),
            ui.text("You can switch systems later in Startup Disk (Control-Alt-Delete).", "small"),
            ui.lst("machine", rows, self.selected, rows=4),
            ui.buttons(ui.btn("download", "Download a System…", align="left"),
                       ui.btn("setup-system", "Set Up a System…", align="left"),
                       ui.btn("cancel", "Back"), self._start_button(self._noun(selected))),
        ]
        return ui.window(self.doc_id, "RetroBoot Setup", items, width=540)

    async def change(self, id, value):
        if id == "machine" and isinstance(value, str) and self.app.machines.get(value):
            self.selected = value
            await self.panel.refresh()

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await self.back()
        elif id == "setup-system":
            from .oobe import ChooseSystemScreen
            await p.show(ChooseSystemScreen(p, back=lambda: p.show(self)))
        elif id == "download":
            await p.show(CatalogList(p, back=lambda: p.show(self), then=self._after_download))
        elif id == "start":
            mid = values.get("machine") or self.selected
            if isinstance(mid, str):
                self.selected = mid
                await self._start()

    async def _after_download(self, panel: Panel, job: Job, back) -> None:
        if stopped_by_user(job):
            await back()
            return
        if job.state != SUCCEEDED:
            await panel.message("stop", "The system could not be downloaded.", job.message, then=back)
            return
        mid = job.result["machine"]
        await panel.show(RpiOobeStartupMac(panel, self.back, selected=mid))
