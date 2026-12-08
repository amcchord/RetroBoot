"""Power Mac G5 hardware & ATI Radeon 9800/7000 Mac FCode ROM setup screens.

Shown whenever Mac OS X 10.4 Tiger or 10.3 Panther is selected on x86_64
(in OOBE, Download a Mac, or the Live Installer), plus standalone ROM
walkthrough reachable from Mac Options / Display & Sound.
"""
from __future__ import annotations

import inspect
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..jobs import Job, SUCCEEDED
from . import ui
from .controller import Screen, stopped_by_user

log = logging.getLogger("retroboot.panel")

ROM_INFO = {
    "ati-radeon-9800": {
        "title": "ATI Radeon 9800 Mac ROM",
        "card_label": "ATI Radeon 9800",
        "size_label": "128 KB",
        "rom_type": "Mac FCode ROM",
        "icon": "powermac_g5",
        "copyright": (
            "The ATI Radeon 9800 Mac FCode video ROM (128 KB) is copyrighted firmware originally "
            "distributed by Apple Inc. and ATI Technologies Inc. (AMD)."
        ),
        "detail": (
            "RetroBoot does not bundle proprietary video ROMs. Download ROM fetches the verified 128 KB "
            "FCode ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy "
            "your own Radeon 9800 Mac ROM from a USB disk."
        ),
    },
    "ati-radeon-7000": {
        "title": "ATI Radeon 7000 Mac ROM",
        "card_label": "ATI Radeon 7000",
        "size_label": "128 KB",
        "rom_type": "Mac FCode ROM",
        "icon": "powermac_g5",
        "copyright": (
            "The ATI Radeon 7000 Mac FCode video ROM (128 KB) is copyrighted firmware originally "
            "distributed by Apple Inc. and ATI Technologies Inc. (AMD)."
        ),
        "detail": (
            "RetroBoot does not bundle proprietary video ROMs. Download ROM fetches the verified 128 KB "
            "FCode ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy "
            "your own Radeon 7000 Mac ROM from a USB disk."
        ),
    },
    "quadra800": {
        "title": "Quadra 800 Mac ROM",
        "card_label": "Quadra 800",
        "size_label": "1 MB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh Quadra 800 ROM (1 MB, shared with the Quadra 610 and 650) is copyrighted "
            "system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 1 MB Quadra 800 "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Quadra 800 ROM from a USB disk."
        ),
    },
    "mac-128k": {
        "title": "Macintosh 128K Mac ROM",
        "card_label": "Macintosh 128K",
        "size_label": "64 KB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh 128K ROM (64 KB) is copyrighted system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 64 KB Macintosh 128K "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Macintosh 128K ROM from a USB disk."
        ),
    },
    "mac-512k": {
        "title": "Macintosh 512K Mac ROM",
        "card_label": "Macintosh 512K",
        "size_label": "64 KB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh 512K ROM (64 KB) is copyrighted system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 64 KB Macintosh 512K "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Macintosh 512K ROM from a USB disk."
        ),
    },
    "mac-plus": {
        "title": "Macintosh Plus Mac ROM",
        "card_label": "Macintosh Plus",
        "size_label": "128 KB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh Plus v3 ROM (128 KB) is copyrighted system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 128 KB Macintosh Plus "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Macintosh Plus ROM from a USB disk."
        ),
    },
    "mac-se-fdhd": {
        "title": "Macintosh SE (FDHD) Mac ROM",
        "card_label": "Macintosh SE (FDHD)",
        "size_label": "256 KB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh SE (FDHD) ROM (256 KB) is copyrighted system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 256 KB Macintosh SE "
            "FDHD ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Macintosh SE ROM from a USB disk."
        ),
    },
    "mac-classic": {
        "title": "Macintosh Classic Mac ROM",
        "card_label": "Macintosh Classic",
        "size_label": "512 KB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Macintosh Classic ROM (512 KB, including the built-in System 6.0.3 ROM disk) is copyrighted "
            "system firmware originally distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 512 KB Macintosh Classic "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Macintosh Classic ROM from a USB disk."
        ),
    },
    "pmac-7500": {
        "title": "Power Mac 7500/8500/9500 Mac ROM",
        "card_label": "Power Mac 7500",
        "size_label": "4 MB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Power Macintosh 7200/7500/8500/9500 v2 ROM (4 MB) is copyrighted system firmware originally "
            "distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 4 MB Power Mac 7500 "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Power Mac 7500 ROM from a USB disk."
        ),
    },
    "pmac-g3-beige": {
        "title": "Power Mac G3 (Beige) Mac ROM",
        "card_label": "Power Mac G3 (Beige)",
        "size_label": "4 MB",
        "rom_type": "Mac ROM",
        "icon": "mac",
        "copyright": (
            "The Power Macintosh G3 (Beige) v3 ROM (4 MB) is copyrighted system firmware originally "
            "distributed by Apple Inc."
        ),
        "detail": (
            "RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 4 MB Power Mac G3 Beige "
            "ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can copy your "
            "own Power Mac G3 ROM from a USB disk."
        ),
    },
}

CARD_TO_ROM_KIND = {
    "ati-radeon9800": "ati-radeon-9800",
    "ati-radeon7000": "ati-radeon-7000",
}


def is_osx_tiger(
    *,
    entry_id: str | None = None,
    name: str | None = None,
    os_version: str | None = None,
    guest_os: str | None = None,
    g5_compatible: bool | None = None,
) -> bool:
    """True when an image or profile is Mac OS X 10.4 Tiger (or explicitly G5-compatible)."""
    if g5_compatible is not None:
        return bool(g5_compatible)
    go = str(guest_os or "").lower()
    if go == "macosx-10.4":
        return True
    if go and go != "macosx-10.4":
        return False
    ov = str(os_version or "").strip().lower()
    if ov.startswith("10.4"):
        return True
    if ov:
        return False
    eid = str(entry_id or "").lower()
    nm = str(name or "").lower()
    for token in ("10-4", "10.4", "tiger"):
        if token in eid or token in nm:
            return True
    return False


def is_osx_tiger_or_panther(
    *,
    entry_id: str | None = None,
    name: str | None = None,
    os_version: str | None = None,
    guest_os: str | None = None,
) -> bool:
    """True when an image or profile is Mac OS X 10.3 Panther or 10.4 Tiger."""
    go = str(guest_os or "").lower()
    if go in ("macosx-10.3", "macosx-10.4"):
        return True
    ov = str(os_version or "").strip().lower()
    if ov.startswith(("10.3", "10.4")):
        return True
    eid = str(entry_id or "").lower()
    nm = str(name or "").lower()
    for token in ("10-3", "10.3", "panther", "10-4", "10.4", "tiger"):
        if token in eid or token in nm:
            return True
    return False


def g5_wizard_eligible(app, **target_info) -> bool:
    """True when selecting Mac OS X 10.4 Tiger (G5-compatible) on x86_64 offers Power Mac G5 hardware & graphics.

    Mac OS X 10.3.9 Panther · Period Edition targets Power Mac G4 (mac99) and
    kernel-panics on PowerMac7,3, so catalog/setup eligibility defaults G5
    strictly to 10.4 Tiger while keeping Panther on Standard Power Mac G4 setup.
    """
    if not is_osx_tiger(**target_info):
        return False
    plat = getattr(app, "platform", None)
    if plat is not None:
        if getattr(plat, "is_raspberry_pi", False) or getattr(plat, "is_gemini", False):
            return False
        machine = str(getattr(plat, "machine", "x86_64") or "x86_64").lower()
        if machine not in ("x86_64", "amd64", ""):
            return False
    return True


def rom_available(app, kind: str) -> bool:
    roms = getattr(app, "roms", None)
    fn = getattr(roms, "available", None) if roms is not None else None
    if callable(fn):
        try:
            return bool(fn(kind))
        except Exception:
            return False
    return False


def g5_host_gl_status(app) -> dict:
    """Read host GPU 3D acceleration readiness for G5 Radeon 9800/7000 (independent of active Mac)."""
    g5gfx = getattr(app, "g5_graphics", None)
    if g5gfx is not None:
        ready = False
        fn_ready = getattr(g5gfx, "hardware_ready", None)
        if callable(fn_ready):
            try:
                ready = bool(fn_ready())
            except Exception:
                ready = False
        fn_st = getattr(g5gfx, "status", None)
        if callable(fn_st):
            try:
                st = fn_st()
                if isinstance(st, dict):
                    return dict(st, hardware_ready=st.get("hardware_ready", ready))
            except Exception:
                pass
        return {"hardware_ready": ready, "renderer": getattr(g5gfx, "renderer", None)}
    gs_fn = getattr(app, "graphics_state", None)
    if callable(gs_fn):
        try:
            gs = gs_fn() or {}
            if isinstance(gs.get("g5"), dict):
                return dict(gs["g5"])
        except Exception:
            pass
    gfx = getattr(app, "graphics", None)
    if gfx is not None and callable(getattr(gfx, "ui_context", None)):
        try:
            ctx = gfx.ui_context() or {}
            if isinstance(ctx.get("g5"), dict):
                return dict(ctx["g5"])
        except Exception:
            pass
    try:
        from .. import g5_graphics as g5mod

        info = g5mod.host_gl()
        if isinstance(info, dict):
            return {
                "hardware_ready": g5mod.hardware_ready(info),
                "renderer": info.get("renderer"),
                "reason": info.get("reason"),
            }
    except Exception:
        pass
    if gfx is not None and callable(getattr(gfx, "ui_context", None)):
        try:
            ctx = gfx.ui_context() or {}
            hgl = ctx.get("host_gl") or {}
            if hgl:
                return {
                    "hardware_ready": bool(hgl.get("ok")),
                    "renderer": hgl.get("renderer"),
                    "reason": hgl.get("reason"),
                }
        except Exception:
            pass
    return {"hardware_ready": False, "reason": "Host GPU probe status unavailable"}


async def _scan_usb_rom_files(app) -> list[dict]:
    """Find candidate ``.rom`` / ``.bin`` files on mounted USB disks."""
    roms = getattr(app, "roms", None)
    fn = getattr(roms, "list_usb_roms", None) if roms is not None else None
    if callable(fn):
        try:
            got = fn()
            if inspect.isawaitable(got):
                got = await got
            return [dict(r) for r in (got or []) if isinstance(r, dict)]
        except Exception:
            pass
    drives: list[dict] = []
    usbshare = getattr(app, "usbshare", None)
    if usbshare is not None and callable(getattr(usbshare, "list_drives", None)):
        try:
            got = usbshare.list_drives()
            if inspect.isawaitable(got):
                got = await got
            drives = [d for d in (got or []) if isinstance(d, dict)]
        except Exception:
            drives = []
    mounts: list[tuple[str, Path]] = []
    for d in drives:
        mp = d.get("mountpoint") or d.get("path")
        if isinstance(mp, str) and mp:
            mounts.append((str(d.get("label") or d.get("name") or "USB Disk"), Path(mp)))
    archives = getattr(app, "archives", None)
    for mp in getattr(archives, "mounts", ()) or ():
        mounts.append(("USB Disk", Path(mp)))
    found: list[dict] = []
    seen: set[str] = set()
    for label, root in mounts:
        if not root.is_dir():
            continue
        try:
            for p in sorted(root.rglob("*")):
                if len(found) >= 40:
                    break
                if not p.is_file() or p.is_symlink():
                    continue
                if p.suffix.lower() not in (".rom", ".bin", ".fd"):
                    continue
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                if not (64 <= sz <= 8 * 1024 * 1024):
                    continue
                sp = str(p)
                if sp in seen:
                    continue
                seen.add(sp)
                found.append({"id": sp, "name": p.name, "path": sp, "bytes": sz, "origin": f"usb:{label}"})
        except OSError:
            continue
    return found


class G5HardwareGraphicsScreen(Screen):
    """Power Mac Hardware (G5 vs G4) and Graphics (Radeon 9800/7000/VGA) selector."""

    doc_id = "g5-hardware-graphics"
    guest_background_ok = False

    def __init__(
        self,
        panel,
        machine_name: str,
        back: Callable[[], Awaitable[None]],
        on_selected: Callable[[str, dict[str, Any]], Awaitable[None]],
        *,
        initial_family: str = "powermac-g5",
        initial_graphics: str = "ati-radeon9800",
        initial_cpus: int = 2,
        initial_ram_mb: int = 2048,
        os_version: str | None = "10.4.11",
    ):
        super().__init__(panel)
        self.machine_name = machine_name
        self.back = back
        self.on_selected = on_selected
        self.os_version = os_version
        self.family = initial_family if initial_family in ("powermac-g5", "powermac") else "powermac-g5"
        self.g5_graphics = (
            initial_graphics
            if initial_graphics in ("ati-radeon9800", "ati-radeon7000", "standard")
            else "ati-radeon9800"
        )
        self.g5_cpus = initial_cpus if initial_cpus in (1, 2, 4) else 2
        self.g5_ram_mb = initial_ram_mb if initial_ram_mb in (1024, 2048, 4096) else 2048

    def _build_settings(self) -> dict[str, Any]:
        if self.family == "powermac-g5":
            gl_st = g5_host_gl_status(self.app)
            settings: dict[str, Any] = {
                "g5_cpus": self.g5_cpus,
                "g5_ram_mb": self.g5_ram_mb,
                "g5_graphics": self.g5_graphics,
            }
            if gl_st.get("hardware_ready"):
                settings["g5_gl_mode"] = "on"
            return settings
        return {"osx_ram_mb": 1024, "graphics": "standard"}

    def doc(self) -> dict:
        gl_st = g5_host_gl_status(self.app)
        gl_ready = bool(gl_st.get("hardware_ready"))
        renderer = gl_st.get("renderer")
        gl_line = (
            f"Host GPU 3D acceleration: Ready ({renderer})"
            if gl_ready and renderer
            else "Host GPU 3D acceleration: Ready (OpenGL 3.3 Core)"
            if gl_ready
            else f"Host GPU 3D acceleration: Unavailable ({gl_st.get('reason') or 'using software fallback'})"
        )
        tiger = str(self.os_version or "").startswith("10.4") or "tiger" in self.machine_name.lower()
        hw_opts = [
            (
                "powermac-g5",
                "Power Mac G5 (Recommended for 10.4 Tiger)" if tiger else "Power Mac G5 (Recommended for OS X)",
            ),
            ("powermac", "Power Mac G4"),
        ]
        items = [
            ui.columns(
                ui.icon("powermac_g5" if self.family == "powermac-g5" else "mac", 32),
                ui.stack(
                    ui.text(f"Power Mac Hardware & Graphics — {self.machine_name}", "emphasis"),
                    ui.text("Choose the Mac model and graphics card for Mac OS X.", "small"),
                ),
            ),
            ui.group(
                "Mac Hardware",
                [
                    ui.radio("family", "", hw_opts, self.family),
                    ui.text(
                        "PowerMac7,3 - PowerPC 970FX - 2 CPUs - 2048 MB RAM (default)"
                        if self.family == "powermac-g5"
                        else "PowerMac3,1 - PowerPC G4 - 1 CPU - 1024 MB RAM",
                        "small",
                    ),
                ],
            ),
        ]
        if self.family == "powermac-g5":
            gfx_opts = [
                ("ati-radeon9800", "ATI Radeon 9800 (High-end 3D Acceleration — Recommended)"),
                ("ati-radeon7000", "ATI Radeon 7000 (Compatible 3D Graphics)"),
                ("standard", "Standard VGA (No Hardware 3D)"),
            ]
            rom_kind = CARD_TO_ROM_KIND.get(self.g5_graphics)
            rom_ok = rom_available(self.app, rom_kind) if rom_kind else True
            rom_msg = (
                "128 KB Mac FCode ROM: Installed and verified."
                if rom_kind and rom_ok
                else f"128 KB {ROM_INFO[rom_kind]['card_label']} FCode ROM: Not installed yet — next step lets you download or copy it."
                if rom_kind
                else "Standard VGA uses RetroBoot's built-in display driver."
            )
            items.append(
                ui.group(
                    "Graphics & Host Acceleration",
                    [
                        ui.radio("g5_graphics", "", gfx_opts, self.g5_graphics),
                        ui.text(gl_line, "small"),
                        ui.text(rom_msg, "small"),
                    ],
                )
            )
        items.append(ui.buttons(ui.btn("cancel", "Back"), ui.btn("continue", "Continue", default=True)))
        return ui.window(self.doc_id, "Power Mac Hardware & Graphics", items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "family" and value in ("powermac-g5", "powermac"):
            self.family = value
            await self.panel.refresh()
        elif id == "g5_graphics" and value in ("ati-radeon9800", "ati-radeon7000", "standard"):
            self.g5_graphics = value
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if id != "continue":
            return
        fam = values.get("family") or self.family
        gfx = values.get("g5_graphics") or self.g5_graphics
        self.family = fam if fam in ("powermac-g5", "powermac") else self.family
        self.g5_graphics = gfx if gfx in ("ati-radeon9800", "ati-radeon7000", "standard") else self.g5_graphics
        rom_kind = CARD_TO_ROM_KIND.get(self.g5_graphics) if self.family == "powermac-g5" else None
        if rom_kind and not rom_available(self.app, rom_kind):
            p = self.panel

            async def with_rom() -> None:
                await self.on_selected(self.family, self._build_settings())

            async def with_standard() -> None:
                self.g5_graphics = "standard"
                await self.on_selected(self.family, self._build_settings())

            await p.show(
                RomDownloadScreen(
                    p,
                    kind=rom_kind,
                    back=lambda: p.show(self),
                    on_ready=with_rom,
                    on_standard=with_standard,
                    machine_name=self.machine_name,
                )
            )
            return
        await self.on_selected(self.family, self._build_settings())


class RomDownloadScreen(Screen):
    """Walkthrough for acquiring a Quadra 800 or 128 KB ATI Radeon 9800 / 7000 Mac ROM."""

    doc_id = "g5-rom-download"
    guest_background_ok = False

    def __init__(
        self,
        panel,
        kind: str = "ati-radeon-9800",
        back: Callable[[], Awaitable[None]] | None = None,
        on_ready: Callable[[], Awaitable[None]] | None = None,
        on_standard: Callable[[], Awaitable[None]] | None = None,
        machine_name: str | None = None,
    ):
        super().__init__(panel)
        self.kind = kind if kind in ROM_INFO else "ati-radeon-9800"
        self.back = back
        self.on_ready = on_ready
        self.on_standard = on_standard
        self.machine_name = machine_name
        self.copyright_accepted = False
        self.error: str | None = None
        self.notice: str | None = None

    def doc(self) -> dict:
        meta = ROM_INFO[self.kind]
        have = rom_available(self.app, self.kind)
        rom_type = meta.get("rom_type", "Mac FCode ROM")
        sub = (
            f"“{self.machine_name}” uses {meta['card_label']}, which needs its {meta['size_label']} {rom_type}."
            if self.machine_name
            else f"{meta['title']} ({meta['size_label']} {rom_type})"
        )
        items = [
            ui.columns(
                ui.icon(meta.get("icon", "powermac_g5"), 32),
                ui.stack(
                    ui.text(meta["title"], "emphasis"),
                    ui.text(sub, "small"),
                ),
            ),
            ui.group(
                "Copyright & Software License Notice",
                [
                    ui.text(meta["copyright"], "small"),
                    ui.text(
                        f"{meta['detail']} By confirming below, you accept the notice and confirm you are responsible for your right to use this ROM.",
                        "small",
                    ),
                ],
            ),
            ui.checkbox(
                "copyright_accepted",
                "I accept the notice and confirm my right to use this ROM.",
                self.copyright_accepted,
            ),
        ]
        if have:
            items.append(ui.text("ROM status: Installed and SHA-256 verified.", "small"))
        if self.notice:
            items.append(ui.text(self.notice, "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        left_btns = [ui.btn("usb", "Copy from USB Disk…", align="left")]
        if self.on_standard:
            left_btns.append(ui.btn("standard", "Continue with Standard Graphics", align="left"))
        items.append(ui.buttons(*left_btns))
        items.append(
            ui.buttons(
                ui.btn("cancel", "Back"),
                ui.btn(
                    "download",
                    "Download ROM",
                    default=not have,
                    disabled=not self.copyright_accepted,
                ),
                ui.btn("continue", "Continue", default=True) if have and self.on_ready else None,
            )
        )
        return ui.window(self.doc_id, meta["title"], items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "copyright_accepted":
            self.copyright_accepted = bool(value)
            self.error = None
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        if "copyright_accepted" in values:
            self.copyright_accepted = bool(values["copyright_accepted"])
        if id == "cancel":
            await (self.back() if self.back else p.show_recovery())
            return
        if id == "standard" and self.on_standard:
            await self.on_standard()
            return
        if id == "continue" and rom_available(self.app, self.kind) and self.on_ready:
            await self.on_ready()
            return
        if id == "usb":
            async def on_imported(info: dict) -> None:
                self.notice = f"Imported {info.get('label') or 'ROM'} (verified)."
                if self.on_ready:
                    await self.on_ready()
                else:
                    await p.show(self)

            await p.show(UsbRomPickerScreen(p, kind=self.kind, back=lambda: p.show(self), on_imported=on_imported))
            return
        if id == "download":
            if not self.copyright_accepted:
                self.error = "Please confirm the Copyright & Software License Notice before downloading."
                await p.refresh()
                return
            fn = getattr(self.app, "roms_download_job", None)
            if not callable(fn):
                self.error = "ROM download service is not available."
                await p.refresh()
                return
            await p.start_job(
                lambda: fn(self.kind, copyright_accepted=True, origin="panel"),
                f"Downloading {ROM_INFO[self.kind]['card_label']} ROM",
                self._after_download,
                allow_cancel=True,
            )

    async def _after_download(self, job: Job) -> None:
        if stopped_by_user(job):
            await self.panel.show(self)
            return
        if job.state != SUCCEEDED:
            self.error = job.message or "The ROM could not be downloaded."
            await self.panel.show(self)
            return
        if self.on_ready:
            await self.on_ready()
        else:
            await self.panel.message(
                "note",
                f"{ROM_INFO[self.kind]['card_label']} ROM installed.",
                "SHA-256 verification succeeded.",
                then=self.back or (lambda: self.panel.show(self)),
            )


class UsbRomPickerScreen(Screen):
    """Select and verify a ROM file from a mounted USB disk."""

    doc_id = "usb-rom-picker"
    guest_background_ok = False

    def __init__(
        self,
        panel,
        kind: str,
        back: Callable[[], Awaitable[None]],
        on_imported: Callable[[dict], Awaitable[None]],
    ):
        super().__init__(panel)
        self.kind = kind
        self.back = back
        self.on_imported = on_imported
        self.files: list[dict] | None = None
        self.selected: str | None = None
        self.error: str | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load())

    async def _load(self) -> None:
        self.files = await _scan_usb_rom_files(self.app)
        self.selected = self.files[0]["path"] if self.files else None
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def doc(self) -> dict:
        items = [ui.text("Choose a ROM file (.rom or .bin) from a connected USB disk.")]
        if self.files is None:
            items += [ui.text("Scanning USB disks for ROM files…"), ui.progress(None)]
        elif not self.files:
            items += [
                ui.text("No ROM files found on connected USB disks.", "emphasis"),
                ui.text("Copy the .rom file onto a USB flash drive, plug it in, and click Look Again.", "small"),
            ]
        else:
            rows = [
                ui.row(
                    f["path"],
                    f["name"],
                    f"{ui.human_bytes(f.get('bytes'))} - {f.get('origin', 'USB disk')}",
                    "usb",
                )
                for f in self.files
            ]
            items.append(ui.lst("rom_file", rows, self.selected, rows=5))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("rescan", "Look Again", align="left"),
                ui.btn("cancel", "Back"),
                ui.btn("import", "Import ROM", default=True, disabled=not self.selected),
            )
        )
        return ui.window(self.doc_id, "Copy ROM from USB Disk", items, width=520)

    async def change(self, id: str, value) -> None:
        if id == "rom_file" and isinstance(value, str):
            self.selected = value
            self.error = None
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if id == "rescan":
            self.files = None
            self.error = None
            await self.panel.refresh()
            await self._load()
            return
        if id == "import":
            path = values.get("rom_file") or self.selected
            if not path:
                return
            fn = getattr(self.app, "roms_import_file", None)
            try:
                if callable(fn):
                    res = fn(path, kind=self.kind, origin="panel")
                    info = await res if inspect.isawaitable(res) else res
                else:
                    info = self.app.roms.import_file(path, kind=self.kind)
            except Exception as exc:
                self.error = str(exc)
                await self.panel.refresh()
                return
            await self.on_imported(dict(info or {}))
