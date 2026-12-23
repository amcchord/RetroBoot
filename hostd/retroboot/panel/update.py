"""Software Update in the classic panel (the RetroBoot window → Software Update; ARCHITECTURE 13).

Same jobs as the web page: install from a USB disk or the update server, Restart to
Update, Go Back to the Previous Version.  Mac OS keeps running while an update is
written; it shuts down cleanly only for the restart.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..jobs import SUCCEEDED, Job
from . import ui
from .controller import Screen, _guest_noun

if TYPE_CHECKING:  # pragma: no cover
    from .controller import Panel


_CLEAN_LABEL = "Clean Update (erase all machines and settings, keep Wi-Fi)"
_ERASE_WARNING = ("This erases all machines, disk images, shared files, checkpoints and settings. "
                  "Saved Wi-Fi networks are kept.")


def _when(at: str, zone: str | None) -> str:
    """A check's UTC time in this computer's time zone: "today at 5:35 PM", "October 23 at
    9:02 AM"."""
    import datetime as _dt
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(zone or "UTC")
        t = _dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(tz)
        now = _dt.datetime.now(tz)
    except Exception:  # noqa: BLE001 -- an odd stored time or zone: the raw time
        return at[:16].replace("T", " at ")
    clock = t.strftime("%I:%M %p").lstrip("0")
    if t.date() == now.date():
        return f"today at {clock}"
    if t.date() == now.date() - _dt.timedelta(days=1):
        return f"yesterday at {clock}"
    return f"{t.strftime('%B')} {t.day} at {clock}"


def _short(text: str, n: int = 160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


class SoftwareUpdate(Screen):
    """One status and one main button.  Opening the window checks the automatic mcchord.net
    update feed (or custom update.url setting) unless checked in the last CHECK_AGE_S, and
    looks on USB disks for .rbu update files; then it shows what is ready: Restart to Update,
    Download and Install, a USB update, or up to date.  Go Back sits at the left."""
    doc_id = "software-update"
    tick = 1.0
    CHECK_AGE_S = 600.0

    def __init__(self, panel: "Panel"):
        super().__init__(panel)
        self.scanning = True
        self.check: Job | None = None
        self.clean = False
        self._shown_restart_id: str | None = None
        self.app.loop.create_task(self._scan())
        self._auto_check()

    def _auto_check(self) -> None:
        u = self.app.updates
        p = u.public()
        st = p.get("staged") or {}
        if not p.get("available") or not p.get("url") or self._job() or st.get("status") == "ready":
            return
        at = (p.get("check") or {}).get("at")
        if at:
            import datetime as _dt
            try:
                age = (_dt.datetime.now(_dt.timezone.utc) -
                       _dt.datetime.fromisoformat(at.replace("Z", "+00:00"))).total_seconds()
            except ValueError:
                age = None
            if age is not None and 0 <= age < self.CHECK_AGE_S:
                return
        try:
            self.check = u.check_job(origin="panel")
        except Exception:  # noqa: BLE001 -- busy: the window shows what it knows
            self.check = None

    async def _scan(self):
        try:
            await self.app.updates.scan_usb()
        finally:
            self.scanning = False
            if self.panel.screen is self:
                await self.panel.refresh()

    def _job(self) -> Job | None:
        return self.app.jobs.holder("update")

    def doc(self):
        u = self.app.updates
        p = u.public()
        cur = p["current"]
        head = ui.columns(ui.icon("update", 32), ui.stack(
            ui.text(f"RetroBoot {cur.get('version') or ''}", "emphasis"),
            ui.text(f"This computer has RetroBoot {cur['label']}.", "small")))
        items = [head]
        if not p["available"]:
            items.append(ui.text(p["reason"] or "Software Update isn't available."))
            items.append(ui.buttons(ui.btn("cancel", "Done", default=True)))
            return ui.window(self.doc_id, "Software Update", items, width=500)
        if p.get("portable"):
            items.append(ui.text("Keep this USB stick connected while updating.", "small"))
        job = self._job()
        last = p.get("last_result") or {}
        st = p.get("staged") or {}
        self._shown_restart_id = st.get("restart_id")
        check = p.get("check") or {}
        found = check.get("found")
        latest = check.get("latest")
        usb = p.get("usb") or []
        action = None                   # the main button, the default one
        discard = None                  # Don't Install, at the left of the bottom row
        if job and job.kind == "update.install":
            items += [ui.text(ui.format_job_status(job.progress, job.message or "Downloading…"), "emphasis"),
                      ui.progress(job.progress)]
        elif st.get("status") in ("ready", "failed"):
            again = st.get("status") == "failed"
            clean_mode = bool(st.get("clean"))
            if again:
                heading = f"RetroBoot {st['version']} didn't finish starting last time."
            elif clean_mode:
                heading = f"RetroBoot {st['version']} is ready for a Clean Update."
            else:
                heading = f"RetroBoot {st['version']} is ready to install."
            items.append(ui.text(heading, "emphasis"))
            if st.get("notes"):
                items.append(ui.text(_short(st["notes"], 300), "small"))
            items.append(ui.text(
                _ERASE_WARNING if clean_mode else
                f"{_guest_noun(self.app)} shuts down first. Your machines, documents and settings are kept.",
                "small"))
            if not p.get("portable"):
                items.append(ui.checkbox("clean", _CLEAN_LABEL, clean_mode))
            discard = ui.btn("discard", "Don't Install", align="left")
            if clean_mode:
                label = "Try Clean Update Again" if again else "Restart for Clean Update"
            else:
                label = "Try Again" if again else "Restart to Update"
            action = ui.btn("restart", label, default=True)
        elif job and job.kind == "update.check":
            items += [ui.text("Checking for updates…", "emphasis"), ui.progress(None)]
        elif found:
            items.append(ui.text(f"RetroBoot {found['version']} is available.", "emphasis"))
            if found.get("notes"):
                items.append(ui.text(_short(found["notes"], 300), "small"))
            items.append(ui.text(f"You can use {_guest_noun(self.app)} during the download "
                                 f"({ui.human_bytes(found.get('bytes'))}). RetroBoot then asks to restart.", "small"))
            if not p.get("portable"):
                items.append(ui.checkbox("clean", _CLEAN_LABEL, self.clean))
            action = ui.btn("download", "Download Clean Update" if self.clean else "Download and Install", default=True)
        elif usb:
            b = usb[0]
            items.append(ui.text(f"RetroBoot {b['label']} is on {b.get('disk', 'a USB disk')}.", "emphasis"))
            if not p.get("portable"):
                items.append(ui.checkbox("clean", _CLEAN_LABEL, self.clean))
            action = ui.btn("usb", "Clean Install from USB" if self.clean else "Install from USB Disk", default=True)
        elif p.get("url"):
            failed = self.check is not None and self.check.state == "failed"
            if failed:
                items.append(ui.text("RetroBoot couldn't check for updates.", "emphasis"))
                items.append(ui.text(self.check.message or "", "small"))
            elif check.get("at"):
                items.append(ui.text("RetroBoot is up to date.", "emphasis"))
                items.append(ui.text(f"Checked {_when(check['at'], self.app.settings.applied.get('system.timezone'))}.",
                                     "small"))
            else:
                items.append(ui.text("RetroBoot hasn't checked for updates yet.", "emphasis"))
            action = ui.btn("check", "Check Again" if check.get("at") or failed else "Check for Updates")
            if not failed and latest and not p.get("portable"):
                items.append(ui.sep())
                items.append(ui.text(_ERASE_WARNING, "small"))
                items.append(ui.buttons(ui.btn("clean-reinstall", f"Clean Update ({latest['version']})…")))
        elif self.scanning:
            items.append(ui.text("Looking for updates on USB disks…"))
        else:
            items.append(ui.text("No update server is configured, and no USB disk has an update.", "emphasis"))
            items.append(ui.text("RetroBoot checks the automatic mcchord.net update feed when online, or you can "
                                 "put a .rbu update file on a USB disk and connect it. Software Update on the web page "
                                 "works too.", "small"))
        if last.get("message") and last.get("result") in ("failed", "rolled-back") and not job \
                and st.get("status") != "ready":
            items.append(ui.text(_short(last["message"], 220), "small"))
        prev = p.get("previous")
        goback = None
        if prev and not (job and job.kind == "update.install"):
            word = "Switch to" if prev.get("newer") else "Go Back to"
            goback = ui.btn("goback", f"{word} {prev['version']}…", align="left", disabled=bool(job))
        items.append(ui.buttons(discard, goback, ui.btn("cancel", "Done", default=action is None or
                                                            not action.get("default")), action))
        return ui.window(self.doc_id, "Software Update", items, width=520)

    async def on_tick(self):
        await self.panel.refresh()

    async def change(self, id, value):
        if id == "clean":
            u = self.app.updates
            if self._shown_restart_id or u.staged():
                if not u.set_staged_mode(self._shown_restart_id, bool(value)):
                    await self.panel.message("caution", "Couldn’t save the choice.", "Check Software Update again.",
                                             then=lambda: self.panel.show(SoftwareUpdate(self.panel)))
                    return
            else:
                self.clean = bool(value)
            await self.panel.refresh()

    async def action(self, id, values):
        p, u = self.panel, self.app.updates
        if id == "cancel":
            await p.show_recovery()
        elif id == "usb":
            items = u.public().get("usb") or []
            if items:
                clean = bool(values.get("clean")) if "clean" in values else self.clean
                await p.start_job(lambda: u.install_job({"kind": "usb", "id": items[0]["id"]}, origin="panel",
                                                        clean=clean),
                                  "Software Update", self._after_install)
        elif id == "check":
            try:
                self.check = u.check_job(origin="panel")
            except Exception:  # noqa: BLE001 -- another update job runs: the window shows it
                self.check = None
            await p.refresh()
        elif id == "download":
            clean = bool(values.get("clean")) if "clean" in values else self.clean
            await p.start_job(lambda: u.install_job({"kind": "feed"}, origin="panel", clean=clean), "Software Update",
                              self._after_install)
        elif id == "clean-reinstall":
            await p.start_job(lambda: u.install_job({"kind": "feed"}, origin="panel", clean=True), "Software Update",
                              self._after_install)
        elif id == "restart":
            st = u.staged() or {}
            clean_mode = bool(st.get("clean"))
            if (u.restart_id() != self._shown_restart_id or
                    ("clean" in values and bool(values["clean"]) != clean_mode)):
                await p.refresh()
                return
            await p.show(ConfirmRestartUpdate(p, st.get("label") or st.get("version") or "", clean=clean_mode))
        elif id == "discard":
            u.discard_staged()
            self._shown_restart_id = None
            await p.refresh()
        elif id == "goback":
            prev = u.public().get("previous")
            if prev:
                await p.show(ConfirmGoBack(p, prev))

    async def _after_install(self, job: Job):
        if job.state == SUCCEEDED:
            await self.panel.show(SoftwareUpdate(self.panel))
        else:
            await self.panel.message("caution", "The update couldn't be installed.", job.message,
                                     then=lambda: self.panel.show(SoftwareUpdate(self.panel)))


class ConfirmRestartUpdate(Screen):
    doc_id = "confirm-update-restart"

    def __init__(self, panel, label: str, *, clean: bool = False):
        super().__init__(panel)
        self.label = label
        self.clean = bool(clean)
        self.restart_id = self.app.updates.restart_id()

    def doc(self):
        if self.clean:
            return ui.alert(self.doc_id, "caution", f"Clean Update to RetroBoot {self.label}?",
                            f"{_guest_noun(self.app)} shuts down first. {_ERASE_WARNING} This cannot be undone.",
                            ui.buttons(ui.btn("cancel", "Cancel", default=True),
                                       ui.btn("restart", "Erase and Update")),
                            width=480)
        return ui.alert(self.doc_id, "note", f"Restart to install RetroBoot {self.label}?",
                        f"{_guest_noun(self.app)} shuts down first. Applications may ask you to save your work. "
                        "Your machines, documents and settings are kept.",
                        ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("restart", "Restart to Update", default=True)),
                        width=460)

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await p.show(SoftwareUpdate(p))
        elif id == "restart":
            await self.start()

    async def start(self, token=None):
        await self.panel.start_job(lambda: self.app.updates.restart_job(
            origin="panel", clean=self.clean, restart_id=self.restart_id, confirm_force=token),
            "Restart to Update", self._after)

    async def _after(self, job: Job):
        if job.state == SUCCEEDED:
            return
        offer = (job.result or {}).get("shutdown")
        if offer:
            await self.panel.show(UpdateBlocked(self.panel, self, offer))
        else:
            await self.panel.message("caution", "RetroBoot didn't restart to update.", job.message,
                                     then=lambda: self.panel.show(SoftwareUpdate(self.panel)))


class UpdateBlocked(Screen):
    def __init__(self, panel, request, offer, *, confirming=False):
        super().__init__(panel)
        self.request = request
        self.offer = offer
        self.confirming = confirming
        self.doc_id = ("confirm-update-force" if confirming else "update-blocked") + "-" + offer["token"][:10]

    def doc(self):
        name = self.offer["guest"]
        effect = _ERASE_WARNING if self.request.clean else "The update keeps your machines and saved files."
        cancel = ui.btn("cancel", "Cancel", default=True)
        if self.confirming:
            label = "Force Shut Down and Erase" if self.request.clean else "Force Shut Down"
            restart = ("RetroBoot will restart. " + _ERASE_WARNING if self.request.clean else
                       "RetroBoot will restart to update without erasing your machines.")
            return ui.alert(self.doc_id, "caution", f"Force {name} to shut down?",
                            "Unsaved work will be lost. Even recently saved changes can be lost. "
                            f"The disk may be damaged. {restart}", ui.buttons(cancel, ui.btn("confirm", label)), width=500)
        return ui.alert(self.doc_id, "caution", f"{name} hasn’t shut down.",
                        "Check for messages or unsaved files. Cancel leaves the update ready for later. "
                        f"{effect}", ui.buttons(cancel, ui.btn("retry", "Try Again"),
                                                ui.btn("force", "Force Shut Down…")), width=500)

    async def action(self, id, values):
        if id == "cancel":
            self.app.updates.cancel_force(self.offer["token"])
            await self.panel.close(to_guest=True)
        elif not self.confirming and id == "retry":
            await self.request.start()
        elif not self.confirming and id == "force":
            await self.panel.show(UpdateBlocked(self.panel, self.request, self.offer, confirming=True))
        elif self.confirming and id == "confirm":
            await self.request.start(self.offer["token"])


class ConfirmGoBack(Screen):
    doc_id = "confirm-update-goback"

    def __init__(self, panel, prev: dict):
        super().__init__(panel)
        self.prev = prev

    def doc(self):
        v = self.prev["version"]
        word = "Switch to" if self.prev.get("newer") else "Go back to"
        extra = []
        if not self.prev.get("update_capable", True):
            extra.append(ui.text(f"RetroBoot {v} can't install updates itself. To update again later, use the "
                                 "RetroBoot installer USB disk.", "small"))
        return ui.alert(self.doc_id, "caution", f"{word} RetroBoot {v}?",
                        f"{_guest_noun(self.app)} shuts down first. RetroBoot restarts with that version. Your machines, documents "
                        "and settings are kept.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("goback", f"{word} {v}")),
                        extra=extra, width=460)

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await p.show(SoftwareUpdate(p))
        elif id == "goback":
            await p.start_job(lambda: self.app.updates.rollback_job(origin="panel"), "Previous Version", self._after)

    async def _after(self, job: Job):
        if job.state != SUCCEEDED:
            await self.panel.message("caution", "RetroBoot didn't switch versions.", job.message,
                                     then=lambda: self.panel.show(SoftwareUpdate(self.panel)))


class UpdateProgress(Screen):
    doc_id = "update-progress"
    guest_background_ok = False

    def __init__(self, panel, title: str, detail: str | None, progress: float | None):
        super().__init__(panel)
        self.title, self.detail, self.value = title, detail, progress

    def doc(self):
        items = [ui.text(self.title, "emphasis")]
        if self.detail:
            items.append(ui.text(self.detail))
        items.append(ui.progress(self.value))
        return ui.window(self.doc_id, "Software Update", items, width=500)
