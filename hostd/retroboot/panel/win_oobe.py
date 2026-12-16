"""Classic Windows PC OOBE onboarding screens (Windows 3.11 / 95 / 98 SE).

Always renders with ``ui_theme = "win98"`` so both the presenter and Web UI
show Windows 98 Classic chrome from the moment the user selects Classic
Windows PC on ``ChooseSystemScreen``.

Flow:
1. ``WinWelcomeScreen``: Win98-themed Welcome + Copyright & Software License
   Notice (reusing the Mac ROM / Pippin notice pattern) + mandatory checkbox.
2. ``WinEditionPickerScreen``: Edition Picker for Base / Deluxe Windows 98 SE,
   Windows 95, Windows for Workgroups 3.11 (filtered for Raspberry Pi Zero 2 W),
   USB archives, and Blank PC Disk creation.
3. ``WinInstallProgressScreen``: TransferMeter download & install progress with
   clean completion into Startup / Start Windows.
"""
from __future__ import annotations

import asyncio
import inspect
from typing import Any, Awaitable, Callable

from .. import catalogs as _catalogs
from ..catalog import download_of
from ..jobs import Busy, FAILED, SUCCEEDED
from ..machines import WINPC, WIN_OS_CHOICES, WIN_PROFILES, MachineError
from . import ui
from .controller import NetworkWeb, Screen, download_fits, space_for_download


class WinWizardState:
    """Shared mutable state across Windows OOBE screens."""

    def __init__(self, *, is_zero2w: bool = False):
        self.copyright_accepted: bool = False
        self.selected_key: str | None = None
        self.blank_profile: str = "win95" if is_zero2w else "win98"
        self.blank_name: str = "Windows PC"
        self.blank_size_gb: int = 4


class WinWelcomeScreen(Screen):
    """Step 1: Win98-themed Copyright & Software License Notice (mandatory checkbox)."""

    doc_id = "win-oobe-welcome"
    ui_theme = "win98"
    guest_background_ok = False

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None,
                 wiz: WinWizardState | None = None, *,
                 on_accepted: Callable[[], Awaitable[None]] | None = None):
        super().__init__(panel)
        self.back = back
        self.on_accepted = on_accepted
        is_zero = bool(getattr(getattr(self.app, "platform", None), "is_zero2w", False))
        self.wiz = wiz or WinWizardState(is_zero2w=is_zero)
        self.error: str | None = None
        self.panel.win_oobe_active = True

    def doc(self) -> dict:
        is_zero = bool(getattr(getattr(self.app, "platform", None), "is_zero2w", False))
        items = [
            ui.columns(
                ui.icon("winpc", 32),
                ui.stack(
                    ui.text("Set Up Classic Windows PC", "emphasis"),
                    ui.text("Confirm the Windows download" if self.on_accepted else
                            "Step 1 of 2 · Welcome & Software License Notice", "small"),
                ),
            ),
            ui.text("Select an edition to download, use a USB archive, or create a blank disk for your own media."
                    if not self.on_accepted else "Your selection includes Windows software."),
            ui.group(
                "Copyright & Software License Notice",
                [
                    ui.text(
                        "Operating Systems & Drivers: Microsoft Windows 3.11, Windows 95, Windows 98 SE, "
                        "and 3dfx Voodoo2 drivers remain copyrighted software owned by their respective rights "
                        "holders. RetroBoot does not bundle proprietary Windows software in its image.",
                        "small",
                    ),
                    ui.text(
                        "When you choose an edition to download, RetroBoot fetches verified archives over HTTPS, "
                        "checks SHA-256 integrity, or lets you install your own media onto a blank PC disk. By "
                        "checking below, you accept this notice and confirm you hold a license or legal right to "
                        "use the selected Windows software.",
                        "small",
                    ),
                ],
            ),
            ui.checkbox(
                "copyright_accepted",
                "I accept the notice and confirm my right to use Windows software.",
                self.wiz.copyright_accepted,
            ),
        ]
        if is_zero:
            items.append(
                ui.text(
                    "Raspberry Pi Zero 2 W (512 MB RAM) supports Windows for Workgroups 3.11 and Windows 95 "
                    "(Windows 98 SE is hidden).",
                    "small",
                )
            )
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("cancel", "Back" if self.back else "Cancel"),
                ui.btn("continue", "Continue", default=True, disabled=not self.wiz.copyright_accepted),
            )
        )
        return ui.window(self.doc_id, "Classic Windows PC Setup", items, width=540, focus="copyright_accepted")

    async def change(self, id: str, value) -> None:
        if id == "copyright_accepted":
            self.wiz.copyright_accepted = bool(value)
            self.error = None
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if "copyright_accepted" in values:
            self.wiz.copyright_accepted = bool(values["copyright_accepted"])
        if id == "cancel":
            self.panel.win_oobe_active = False
            if self.back:
                await self.back()
            else:
                await self.panel.show_recovery()
            return
        if id == "continue":
            if not self.wiz.copyright_accepted:
                self.error = "Please accept the Copyright & Software License Notice to continue."
                await self.panel.refresh()
                return
            if self.on_accepted:
                self.panel.win_oobe_active = False
                await self.on_accepted()
                return
            await self.panel.show(
                WinEditionPickerScreen(self.panel, back=lambda: self.panel.show(self), wiz=self.wiz)
            )


class WinEditionPickerScreen(Screen):
    """Step 2: Pick Windows 98 SE / 95 / 3.11 (Base or Deluxe), USB archive, or Blank PC Disk."""

    doc_id = "win-oobe-editions"
    ui_theme = "win98"
    guest_background_ok = False
    BLANK_KEY = "blank:winpc"

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None,
                 wiz: WinWizardState | None = None):
        super().__init__(panel)
        self.back = back
        is_zero = bool(getattr(getattr(self.app, "platform", None), "is_zero2w", False))
        self.wiz = wiz or WinWizardState(is_zero2w=is_zero)
        self.panel.win_oobe_active = True
        self.catalog_items: list[_catalogs.Listed] | None = None
        self.usb_archives: list[dict] = []
        self.error: str | None = None
        self.selected = self.wiz.selected_key
        self.loading = True
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load())

    async def _load(self) -> None:
        items: list[_catalogs.Listed] = []
        plat = getattr(self.app, "platform", None)
        allowed_profiles = set(getattr(plat, "winpc_profiles", WIN_PROFILES))
        cats = getattr(self.app, "catalogs", None)
        if cats is not None and callable(getattr(cats, "fetch_all", None)):
            try:
                results, _ = await cats.fetch_all()
                filtered = []
                for sid, entries in results:
                    kept = []
                    for e in entries or []:
                        if _catalogs.entry_family(e) != WINPC:
                            continue
                        if _catalogs.os_group(e) not in allowed_profiles:
                            continue
                        kept.append(e)
                    filtered.append((sid, kept))
                known_ids = {m.id for m in self.app.machines.list()}
                items = _catalogs.arrange(filtered, known_ids)
            except Exception:
                items = []

        archives_src = getattr(self.app, "archives", None)
        usb: list[dict] = []
        if archives_src is not None and callable(getattr(archives_src, "list", None)):
            try:
                listed = await archives_src.list()
                for a in listed or []:
                    if not isinstance(a, dict) or not a.get("id"):
                        continue
                    fam = a.get("family") or ""
                    if fam in (WINPC, "windowsPC", "") or any(p in str(a.get("name") or "").lower()
                                                             for p in ("win", "windows", "3.11", "95", "98")):
                        usb.append(a)
            except Exception:
                usb = []
        self.catalog_items = items
        self.loading = False
        self.usb_archives = usb

        valid_keys = self._valid_keys()
        if self.selected not in valid_keys:
            editions = [it for it in items if not it.older and download_fits(self.app, it)]
            # The newest supported Base edition is a ready-to-run, smaller download.
            first_cat = next((it.key for profile in reversed(self._allowed_profiles()) for it in editions
                              if _catalogs.os_group(it.entry) == profile and
                              "deluxe" not in (it.entry["name"] + it.entry["id"]).lower()),
                             editions[0].key if editions else None)
            first_usb = f"archive:{usb[0]['id']}" if usb else None
            self.selected = first_cat or first_usb or next((it.key for it in items if not it.older), None)
            self.wiz.selected_key = self.selected
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def _valid_keys(self) -> list[str]:
        keys = [it.key for it in (self.catalog_items or []) if not it.older]
        keys += [f"archive:{a['id']}" for a in self.usb_archives]
        keys.append(self.BLANK_KEY)
        return keys

    def _allowed_profiles(self) -> tuple[str, ...]:
        plat = getattr(self.app, "platform", None)
        return tuple(getattr(plat, "winpc_profiles", WIN_PROFILES))

    def doc(self) -> dict:
        plat = getattr(self.app, "platform", None)
        is_zero = bool(getattr(plat, "is_zero2w", False))
        allowed = self._allowed_profiles()
        if self.wiz.blank_profile not in allowed:
            self.wiz.blank_profile = allowed[-1] if allowed else "win95"

        rows: list[dict] = []
        for it in (self.catalog_items or []):
            if it.older:
                continue
            e = it.entry
            dl = download_of(e)
            edition = "Deluxe" if "deluxe" in (e.get("name", "") + e.get("id", "")).lower() else "Base"
            size_str = ui.human_bytes(dl.get("archiveBytes") or e.get("installedBytes"))
            detail_parts = [edition]
            if size_str:
                detail_parts.append(size_str)
            if it.known:
                detail_parts.append("Installed")
            rows.append(ui.row(it.key, e["name"], " · ".join(detail_parts), "winpc",
                               checked=(self.selected == it.key)))

        for a in self.usb_archives:
            akey = f"archive:{a['id']}"
            size_str = ui.human_bytes(a.get("size_bytes") or a.get("bytes"))
            detail = "USB Archive" + (f" · {size_str}" if size_str else "")
            rows.append(ui.row(akey, a.get("name") or a["id"], detail, "usb",
                               checked=(self.selected == akey)))

        rows.append(ui.row(
            self.BLANK_KEY,
            "Blank Windows PC Disk…",
            "Install from your own CD or ISO",
            "disk",
            checked=(self.selected == self.BLANK_KEY),
        ))

        items: list[Any] = [
            ui.columns(
                ui.icon("winpc", 32),
                ui.stack(
                    ui.text("Choose Windows PC Edition", "emphasis"),
                    ui.text("Base includes Windows. Deluxe adds apps and games.", "small"),
                ),
            ),
            ui.lst("edition", rows, self.selected, rows=min(6, max(3, len(rows)))),
        ]

        if self.loading:
            items = [items[0], ui.text("Looking for Windows downloads and USB archives…"), ui.progress(None)]
        elif not self.catalog_items:
            items.append(ui.text("No downloads found. Check your network or insert a USB archive, then try again.", "small"))
        selected = next((it for it in self.catalog_items or [] if it.key == self.selected), None)
        space = space_for_download(self.app, selected)
        full = bool(space and space[0] > space[1])
        if space and not self.loading:
            items.append(ui.text(f"Needs {ui.human_bytes(space[0])} of {ui.human_bytes(space[1])} free."
                                 + (" Choose a smaller edition." if full else ""), "emphasis" if full else "small"))
        if self.selected == self.BLANK_KEY and not self.loading:
            prof_opts = [(p, WIN_OS_CHOICES.get(p, p)) for p in reversed(allowed)]
            size_opts = [(str(g), f"{g} GB") for g in (1, 2, 4, 8, 16, 32)]
            items += [
                ui.field("blank_name", "PC Name:", self.wiz.blank_name, max_length=63),
                ui.popup("blank_profile", "Windows Profile:", prof_opts, self.wiz.blank_profile),
                ui.popup("blank_size_gb", "Disk Size:", size_opts, str(self.wiz.blank_size_gb)),
            ]

        if is_zero:
            items.append(
                ui.text(
                    "Note: Windows 98 SE is excluded on Raspberry Pi Zero 2 W (512 MB RAM); "
                    "Windows 95 and Windows for Workgroups 3.11 are available.",
                    "small",
                )
            )
        if not self.wiz.copyright_accepted:
            items.append(ui.text("Accept the Copyright & Software License Notice before installing.", "emphasis"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))

        items.append(
            ui.buttons(
                ui.btn("network", "Network…", align="left") if not self.loading and not self.catalog_items else None,
                ui.btn("retry", "Try Again") if not self.loading and not self.catalog_items else None,
                ui.btn("cancel", "Back"),
                ui.btn("install", "Create Blank Disk" if self.selected == self.BLANK_KEY else "Install Windows",
                       default=True, disabled=self.loading or full or not self.selected or not self.wiz.copyright_accepted),
            )
        )
        return ui.window(self.doc_id, "Choose Windows PC Edition", items, width=560,
                         focus=None if self.loading else "edition")

    async def change(self, id: str, value) -> None:
        self.error = None
        if id == "edition" and value in self._valid_keys():
            self.selected = str(value)
            self.wiz.selected_key = self.selected
            await self.panel.refresh()
        elif id == "blank_name":
            self.wiz.blank_name = str(value or "")
        elif id == "blank_profile" and value in self._allowed_profiles():
            self.wiz.blank_profile = str(value)
            await self.panel.refresh()
        elif id == "blank_size_gb":
            try:
                sz = int(value)
                if sz in (1, 2, 4, 8, 16, 32):
                    self.wiz.blank_size_gb = sz
            except (TypeError, ValueError):
                pass
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            if self.back:
                await self.back()
            else:
                await self.panel.show(WinWelcomeScreen(self.panel, wiz=self.wiz))
            return
        if self.loading:
            return
        if id == "network":
            async def back():
                await self.panel.show(self)
                await self.action("retry", {})
            await self.panel.show(NetworkWeb(self.panel, back=back))
            return
        if id == "retry":
            self.loading = True
            self.error = None
            await self.panel.refresh()
            asyncio.create_task(self._load())
            return
        if id not in ("install", "edition"):
            return
        if not self.wiz.copyright_accepted:
            self.error = "Please accept the Copyright & Software License Notice first."
            await self.panel.refresh()
            return
        choice = values.get("edition") or self.selected
        if not choice or choice not in self._valid_keys():
            return
        if "blank_name" in values:
            self.wiz.blank_name = str(values["blank_name"] or "")
        if "blank_profile" in values and values["blank_profile"] in self._allowed_profiles():
            self.wiz.blank_profile = str(values["blank_profile"])
        if "blank_size_gb" in values:
            try:
                self.wiz.blank_size_gb = int(values["blank_size_gb"])
            except (TypeError, ValueError):
                pass

        if choice == self.BLANK_KEY:
            try:
                m = self.app.create_blank_machine(
                    self.wiz.blank_name or "Windows PC",
                    int(self.wiz.blank_size_gb),
                    origin="panel",
                    family=WINPC,
                    guest_os=self.wiz.blank_profile,
                )
                if inspect.isawaitable(m):
                    m = await m
            except (MachineError, ValueError) as exc:
                self.error = str(exc)
                await self.panel.refresh()
                return
            await self._activate_and_finish(m["id"], blank=True)
            return

        if choice.startswith("archive:"):
            aid = choice.split(":", 1)[1]
            spec = {"source": "archive", "id": aid, "copyright_accepted": True}
            title = "Installing Windows PC from USB"
        else:
            it = next((x for x in (self.catalog_items or []) if x.key == choice), None)
            if it is None:
                self.error = "Select a Windows edition to install."
                await self.panel.refresh()
                return
            spec = {
                "source": "catalog",
                "catalog": it.source,
                "id": it.entry["id"],
                "copyright_accepted": True,
            }
            title = f"Installing {it.entry['name']}"

        self.error = None
        try:
            progress = WinInstallProgressScreen(
                self.panel, spec=spec, title=title,
                back=lambda: self.panel.show(self), on_done=self._on_import_done,
            )
        except Busy:
            self.error = "RetroBoot is busy. Wait for the current operation to finish, then try again."
            await self.panel.refresh()
            return
        await self.panel.show(progress)

    async def _on_import_done(self, job) -> None:
        mid = job.result.get("machine") if isinstance(job.result, dict) else None
        if job.state == SUCCEEDED and isinstance(mid, str) and mid:
            await self._activate_and_finish(mid, blank=False)
        else:
            self.error = job.message or "Windows installation did not complete."
            await self.panel.show(self)

    async def _activate_and_finish(self, machine_id: str, *, blank: bool) -> None:
        app = self.app
        from .controller import StartFromCD, StartupDisk

        if app.supervisor.active:
            # Installing a second PC leaves the current guest and startup choice
            # alone. Startup Disk offers Use This PC and an explicit restart.
            self.panel.win_oobe_active = False
            await self.panel.show(StartupDisk(self.panel, back=self.panel.show_recovery, selected=machine_id))
            return
        ctx = app.validation_context()
        app.settings.set_desired_and_applied({"machine.active": machine_id}, ctx)
        await app.apply_engine.apply_restart_keys(["machine.active"])
        if callable(getattr(app, "complete_oobe", None)):
            app.complete_oobe()
        self.panel.win_oobe_active = False
        if blank:
            sd = StartupDisk(self.panel, back=self.panel.show_recovery, selected=machine_id)
            await self.panel.show(StartFromCD(self.panel, machine_id, sd))
            return
        await self.panel.start_job(
            lambda: app.lifecycle_job("start", origin="panel"),
            "Starting Windows",
            self._after_start,
        )

    async def _after_start(self, job) -> None:
        if job.state == SUCCEEDED:
            await self.panel.close(to_guest=True)
        elif job.state == FAILED:
            await self.panel.message("stop", "Windows could not start.", job.message, then=self.panel.show_recovery)


class WinInstallProgressScreen(Screen):
    """Show the import job’s download and extraction progress, including the catalog transfer rate."""

    doc_id = "win-oobe-install"
    ui_theme = "win98"
    tick = 0.5
    guest_background_ok = False

    def __init__(self, panel, *, spec: dict, title: str,
                 back: Callable[[], Awaitable[None]],
                 on_done: Callable[[Any], Awaitable[None]]):
        super().__init__(panel)
        self.spec = spec
        self.title = title
        self.back = back
        self.on_done = on_done
        self.job = self.app.import_job(spec, origin="panel")
        self._handled = False
        self.panel.win_oobe_active = True

    def doc(self) -> dict:
        prog = self.job.progress
        msg = ui.format_job_status(prog, self.job.message or "Starting installation…")
        items = [
            ui.columns(
                ui.icon("winpc", 32),
                ui.stack(
                    ui.text(self.title, "emphasis"),
                    ui.text(msg, "small"),
                ),
            ),
            ui.progress(prog),
            ui.buttons(ui.btn("cancel", "Cancel", disabled=not self.job.cancellable)),
        ]
        return ui.window(self.doc_id, self.title, items, width=480)

    async def on_tick(self) -> None:
        if self._handled:
            return
        if self.job.done.is_set():
            self._handled = True
            await self.on_done(self.job)
            return
        await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel" and not self._handled and self.app.jobs.cancel(self.job, "Windows download stopped."):
            self._handled = True
            await self.back()
