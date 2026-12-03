"""Apple / Bandai Pippin OOBE wizard, Game Chooser, and in-game control screens.

Covers:
1. 6-step Pippin Console Wizard (Welcome & Copyright -> Boot ROM -> Bluetooth &
   Game Controllers -> Archive.org & USB Game Library -> Console Mode &
   Settings -> Download, Extract & Launch).
2. Controller-navigable ``PippinGameChooser`` launcher.
3. ``PippinControlsScreen`` and ``PippinSettingsScreen`` (shared with ``schema.py``).
"""
from __future__ import annotations

import asyncio
import inspect
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import schema
from ..jobs import Job, SUCCEEDED
from . import ui
from .g5_oobe import UsbRomPickerScreen, rom_available
from .controller import Screen, stopped_by_user

log = logging.getLogger("retroboot.panel")

PIPPIN_RAM_CHOICES = (5, 8, 13, 16)
PIPPIN_VIDEO_CHOICES = (
    ("ntsc", "NTSC (640x480 - USA / Japan)"),
    ("pal", "PAL (Europe)"),
    ("vga", "VGA (Monitor)"),
)
PIPPIN_STICK_CHOICES = (
    ("bothTrackball", "Both Sticks -> Trackball"),
    ("leftTrackball", "Left Stick -> Trackball"),
    ("rightTrackball", "Right Stick -> Trackball"),
    ("leftDpadRightTrackball", "Left Stick -> D-Pad, Right -> Trackball"),
    ("disabled", "Sticks Disabled"),
)
REGION_CHOICES = (
    ("all", "All Regions"),
    ("usa", "USA"),
    ("japan", "Japan"),
    ("europe", "Europe"),
    ("other", "Other"),
)
DISC_EXTENSIONS = {".iso", ".bin", ".cue", ".zip", ".img", ".toast", ".cdr"}

# The presenter's default controller -> AppleJack map (presenter/src/gamepad.c rb_pippin_default_map);
# input.pippin_gamepad_map entries replace single buttons of it.
PIPPIN_DEFAULT_GAMEPAD_MAP = {
    "dpad_up": "dpad_up", "dpad_down": "dpad_down", "dpad_left": "dpad_left", "dpad_right": "dpad_right",
    "south": "red", "east": "green", "west": "yellow", "north": "blue",
    "tl2": "ltrigger", "tr2": "rtrigger", "select": "square", "tl": "circle", "start": "triangle",
}
# AppleJack buttons as the table lists them, with the key the presenter maps to each
# (rb_pippin_keyboard_bit) when input.pippin_keyboard_mode is on.
APPLEJACK_TABLE = (
    ("dpad_up", "D-Pad Up", "Up Arrow"),
    ("dpad_down", "D-Pad Down", "Down Arrow"),
    ("dpad_left", "D-Pad Left", "Left Arrow"),
    ("dpad_right", "D-Pad Right", "Right Arrow"),
    ("red", "Red (bottom)", "Z"),
    ("yellow", "Yellow (left)", "X"),
    ("green", "Green (right)", "C"),
    ("blue", "Blue (top)", "V"),
    ("ltrigger", "Left Trigger", "Q"),
    ("rtrigger", "Right Trigger", "E"),
    ("square", "Square", "1"),
    ("circle", "Circle", "2"),
    ("triangle", "Triangle", "3"),
)
# Controller buttons (schema.PIPPIN_EVDEV_BUTTONS) by their usual names.
CONTROLLER_BUTTON_LABELS = {
    "dpad_up": "D-pad up", "dpad_down": "D-pad down", "dpad_left": "D-pad left", "dpad_right": "D-pad right",
    "south": "A / Cross", "east": "B / Circle", "west": "X / Square", "north": "Y / Triangle",
    "tl": "LB / L1", "tr": "RB / R1", "tl2": "LT / L2", "tr2": "RT / R2",
    "select": "Select / View", "start": "Start / Menu", "mode": "Home / Guide",
    "thumbl": "Left stick click", "thumbr": "Right stick click",
}
# Generic pads with numbered buttons (Logitech Dual Action and the like): the number on the
# button for each position (presenter/src/gamepad.c rb_gamepad_joystick_button).
JOYSTICK_BUTTON_NUMBERS = {
    "west": 1, "south": 2, "east": 3, "north": 4, "tl": 5, "tr": 6, "tl2": 7, "tr2": 8,
    "select": 9, "start": 10, "thumbl": 11, "thumbr": 12, "mode": 13,
}
TRACKBALL_SOURCES = {
    "bothTrackball": "Left or right stick",
    "leftTrackball": "Left stick",
    "rightTrackball": "Right stick",
    "leftDpadRightTrackball": "Right stick",
    "disabled": "Not used",
}


def pippin_gamepad_map(settings: dict) -> dict[str, str]:
    """The controller -> AppleJack map in effect: the default with the custom entries over it."""
    out = dict(PIPPIN_DEFAULT_GAMEPAD_MAP)
    custom = settings.get("input.pippin_gamepad_map")
    if isinstance(custom, dict):
        for k, v in custom.items():
            if k in schema.PIPPIN_EVDEV_BUTTONS and v in schema.PIPPIN_APPLEJACK_BUTTONS:
                out[k] = v
    return {k: v for k, v in out.items() if v != "none"}


def applejack_reference(settings: dict, pads: list[dict] | None = None) -> dict:
    """The AppleJack button table: each AppleJack button, the controller buttons that press it
    (custom input.pippin_gamepad_map included) and its keyboard key (input.pippin_keyboard_mode).
    With a numbered-button pad connected (presenter layout "joystick") the numbers are added."""
    gmap = pippin_gamepad_map(settings)
    stick_mode = str(settings.get("input.pippin_stick_mode") or "bothTrackball")
    keyboard = bool(settings.get("input.pippin_keyboard_mode", True))
    numbered = any(isinstance(p, dict) and p.get("layout") == "joystick" for p in pads or ())

    def controller(target: str) -> str:
        names = []
        for btn in schema.PIPPIN_EVDEV_BUTTONS:
            if gmap.get(btn) != target:
                continue
            name = CONTROLLER_BUTTON_LABELS.get(btn, btn)
            if numbered and btn in JOYSTICK_BUTTON_NUMBERS:
                name += f", button {JOYSTICK_BUTTON_NUMBERS[btn]}"
            names.append(name)
        if stick_mode == "leftDpadRightTrackball" and target.startswith("dpad_"):
            names.append("left stick")
        return " or ".join(names) if names else "Not mapped"

    rows = []
    default_dpad = all(gmap.get(d) == d for d in ("dpad_up", "dpad_down", "dpad_left", "dpad_right")) and \
        not any(v.startswith("dpad_") and k != v for k, v in gmap.items())
    for target, label, key in APPLEJACK_TABLE:
        if default_dpad and target.startswith("dpad_"):
            if target == "dpad_up":
                rows.append(("D-Pad", "D-pad" + (" or left stick" if stick_mode == "leftDpadRightTrackball" else ""),
                             "Arrow keys" if keyboard else "-"))
            continue
        rows.append((label, controller(target), key if keyboard else "-"))
    rows.append(("Trackball", TRACKBALL_SOURCES.get(stick_mode, TRACKBALL_SOURCES["bothTrackball"]),
                 "Mouse or trackpad"))
    chord = str(settings.get("input.recovery_chord") or "ctrl+alt+delete")
    rc = schema.BY_KEY.get("input.recovery_chord")
    chord_label = (rc.choice_labels or {}).get(chord, chord) if rc is not None else chord
    menu_pad = "Home, or Select + Start" + (" (9 + 10)" if numbered else "")
    rows.append(("RetroBoot menu", menu_pad, chord_label))
    return {"rows": rows, "keyboard": keyboard, "numbered": numbered, "stick_mode": stick_mode,
            "off": str(settings.get("input.gamepad_mode") or "") == "off"}


def connected_gamepads(app) -> list[dict]:
    """Return connected USB/Bluetooth gamepads reported by hostd / presenter / bluetooth."""
    pads: list[dict] = []
    seen_devnodes: set[str] = set()
    seen_addrs: set[str] = set()
    seen_names: set[str] = set()

    def _add_one(p: dict, *, default_bus: str = "usb") -> None:
        if not isinstance(p, dict):
            return
        name = str(p.get("name") or "").strip()
        devnode = str(p.get("devnode") or "").strip()
        addr = str(p.get("address") or "").strip()
        if not (name or devnode or addr):
            return
        dev_k = devnode.lower()
        addr_k = addr.lower()
        name_k = name.lower()
        if (dev_k and dev_k in seen_devnodes) or (addr_k and addr_k in seen_addrs) or (name_k and name_k in seen_names):
            return
        if dev_k:
            seen_devnodes.add(dev_k)
        if addr_k:
            seen_addrs.add(addr_k)
        if name_k:
            seen_names.add(name_k)
        bus = str(p.get("bus") or default_bus).lower()
        entry = dict(p)
        entry["name"] = name or ("Bluetooth Controller" if bus == "bluetooth" else "USB Controller")
        entry["bus"] = bus
        pads.append(entry)

    def _add_list(items, *, default_bus: str = "usb") -> None:
        if not isinstance(items, list):
            return
        for p in items:
            _add_one(p, default_bus=default_bus)

    merged_fn = getattr(app, "_merged_gamepads", None)
    if callable(merged_fn):
        try:
            _add_list(merged_fn())
        except Exception:
            pass
    pres = getattr(app, "presenter", None)
    # Not the hello's "input": the presenter's "input" events replace it as controllers come and go.
    for src in (
        getattr(pres, "input", None),
        getattr(pres, "gamepads", None),
        getattr(pres, "status", None),
    ):
        _add_list(src.get("gamepads") if isinstance(src, dict) else src)
    bt = getattr(app, "bluetooth", None)
    if bt is not None and callable(getattr(bt, "public", None)):
        try:
            st = bt.public("panel") or {}
            for d in st.get("gamepads") or []:
                if isinstance(d, dict):
                    _add_one(d, default_bus="bluetooth" if d.get("address") else "usb")
            for d in st.get("devices") or []:
                if not isinstance(d, dict) or not d.get("connected"):
                    continue
                kind = str(d.get("kind") or "").lower()
                if "gamepad" not in kind and "controller" not in kind:
                    continue
                _add_one(d, default_bus="bluetooth")
        except Exception:
            pass
    return pads


def _gamepad_summary_line(pads: list[dict]) -> str:
    if not pads:
        return "No game controllers connected — pair a Bluetooth controller or plug in USB."
    if len(pads) == 1:
        p = pads[0]
        bus = "Bluetooth" if p.get("bus") == "bluetooth" else "USB"
        bat = f" - {p['battery']}%" if p.get("battery") is not None else ""
        return f"1 controller connected: {p.get('name', 'Gamepad')} ({bus}{bat})"
    return f"{len(pads)} controllers connected"


async def _scan_usb_discs(app) -> list[dict]:
    """Scan mounted USB drives (or pippin_catalog.list_usb_discs) for Pippin disc images."""
    cat = getattr(app, "pippin_catalog", None)
    fn = getattr(cat, "list_usb_discs", None) if cat is not None else None
    if callable(fn):
        try:
            got = fn()
            if inspect.isawaitable(got):
                got = await got
            return [dict(d) for d in (got or []) if isinstance(d, dict)]
        except Exception:
            pass
    mounts: list[tuple[str, Path]] = []
    usbshare = getattr(app, "usbshare", None)
    if usbshare is not None and callable(getattr(usbshare, "list_drives", None)):
        try:
            got = usbshare.list_drives()
            if inspect.isawaitable(got):
                got = await got
            for d in got or []:
                mp = d.get("mountpoint") or d.get("path") if isinstance(d, dict) else None
                if isinstance(mp, str) and mp:
                    mounts.append((str(d.get("label") or d.get("name") or "USB Disk"), Path(mp)))
        except Exception:
            pass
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
                if len(found) >= 50:
                    break
                if not p.is_file() or p.is_symlink():
                    continue
                if p.suffix.lower() not in DISC_EXTENSIONS:
                    continue
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                if sz < 1024:
                    continue
                sp = str(p)
                if sp in seen:
                    continue
                seen.add(sp)
                found.append({"id": sp, "name": p.name, "label": p.name, "path": sp, "size_bytes": sz, "drive": label})
        except OSError:
            continue
    return found


class PippinWizardState:
    """Shared state across the 6-step Pippin Console Setup Wizard."""

    def __init__(self):
        self.copyright_accepted = False
        self.selected_game_ids: set[str] = set()
        self.catalog_entries: list[dict] = []
        self.installed_games: list[dict] = []
        self.usb_discs: list[dict] = []
        self.selected_usb_paths: set[str] = set()
        self.boot_mode: str = "chooser"      # "chooser" | "direct"
        self.active_disc: str | None = None
        self.video_out: str = "ntsc"
        self.ram_mb: int = 13
        self.console_name: str = "Apple Pippin"


class PippinWelcomeScreen(Screen):
    """Step 1: Pippin Welcome & Copyright Notice (mandatory checkbox)."""

    doc_id = "pippin-welcome"
    guest_background_ok = False

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None, wiz: PippinWizardState | None = None):
        super().__init__(panel)
        self.back = back
        self.wiz = wiz or PippinWizardState()
        self.error: str | None = None

    def doc(self) -> dict:
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Set Up Apple / Bandai Pippin", "emphasis"),
                    ui.text("Step 1 of 6 - Welcome & Copyright Notice", "small"),
                ),
            ),
            ui.text(
                "This wizard sets up an Apple / Bandai Pippin console with the 4 MB Kinka 1.3 boot ROM, "
                "Bluetooth/USB game controllers, and Pippin CD titles from Archive.org or a USB disk."
            ),
            ui.group(
                "Copyright & Software License Notice",
                [
                    ui.text(
                        "Boot Firmware (Kinka 1.3): The Apple / Bandai Pippin boot ROM (Kinka 1.3, 1996) is "
                        "copyrighted firmware owned by Apple Inc. and Bandai Co., Ltd. RetroBoot does not bundle "
                        "firmware; when requested, it fetches from the Internet Archive (archive.org) and verifies SHA-256.",
                        "small",
                    ),
                    ui.text(
                        "Pippin Game Discs: Pippin CD titles remain copyrighted works of their respective publishers. "
                        "RetroBoot downloads directly from public Archive.org collections over HTTPS, verifies SHA-1, "
                        "and converts raw disc images into 2048-byte ISOs. By confirming below, you accept these "
                        "notices and confirm you have the legal right to use the Pippin ROM and any downloaded discs.",
                        "small",
                    ),
                ],
            ),
            ui.checkbox(
                "copyright_accepted",
                "I accept the notice and confirm my right to use the ROM & discs.",
                self.wiz.copyright_accepted,
            ),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("cancel", "Back" if self.back else "Cancel"),
                ui.btn("continue", "Continue", default=True, disabled=not self.wiz.copyright_accepted),
            )
        )
        return ui.window(self.doc_id, "Apple / Bandai Pippin Setup", items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "copyright_accepted":
            self.wiz.copyright_accepted = bool(value)
            self.error = None
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if "copyright_accepted" in values:
            self.wiz.copyright_accepted = bool(values["copyright_accepted"])
        if id == "cancel":
            await (self.back() if self.back else self.panel.show_recovery())
            return
        if id == "continue":
            if not self.wiz.copyright_accepted:
                self.error = "Please confirm the copyright notice to continue."
                await self.panel.refresh()
                return
            await self.panel.show(PippinRomScreen(self.panel, self.wiz, back=lambda: self.panel.show(self)))


class PippinRomScreen(Screen):
    """Step 2: Pippin Boot ROM (auto-detect, Archive.org Kinka 1.3 download, or USB)."""

    doc_id = "pippin-rom"
    guest_background_ok = False

    def __init__(self, panel, wiz: PippinWizardState, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.wiz = wiz
        self.back = back
        self.error: str | None = None
        self.notice: str | None = None

    def _rom_meta(self) -> dict:
        roms = getattr(self.app, "roms", None)
        find = getattr(roms, "find", None) if roms is not None else None
        path = find("pippin") if callable(find) else None
        return {"present": rom_available(self.app, "pippin") or bool(path), "path": str(path) if path else None}

    def doc(self) -> dict:
        meta = self._rom_meta()
        have = meta["present"]
        status = (
            "Kinka 1.3 Boot ROM (4 MB) — Verified and ready"
            if have
            else "No 4 MB Pippin Boot ROM (pippin.rom) installed yet"
        )
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Pippin Boot ROM (4 MB)", "emphasis"),
                    ui.text("Step 2 of 6 - Kinka 1.3 firmware required to boot Pippin", "small"),
                ),
            ),
            ui.group(
                "Boot ROM Status",
                [
                    ui.text(status, "emphasis" if have else None),
                    ui.text(meta["path"] or "/var/lib/retroboot/roms/pippin.rom", "small"),
                    ui.buttons(
                        ui.btn("download", "Re-download Kinka 1.3…" if have else "Download Kinka 1.3 ROM", default=not have),
                        ui.btn("usb", "Copy from USB Disk…"),
                    ),
                ],
            ),
        ]
        if self.notice:
            items.append(ui.text(self.notice, "small"))
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("cancel", "Back"),
                ui.btn("continue", "Continue", default=have, disabled=not have),
            )
        )
        return ui.window(self.doc_id, "Pippin Boot ROM", items, width=540)

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        if id == "cancel":
            await self.back()
            return
        if id == "continue":
            if not self._rom_meta()["present"]:
                self.error = "Install or download the 4 MB Kinka 1.3 boot ROM first."
                await p.refresh()
                return
            await p.show(PippinControllersScreen(p, self.wiz, back=lambda: p.show(self)))
            return
        if id == "usb":
            async def on_imported(info: dict) -> None:
                self.notice = f"Imported {info.get('label') or 'Kinka 1.3 ROM'}."
                self.error = None
                await p.show(self)

            await p.show(UsbRomPickerScreen(p, kind="pippin", back=lambda: p.show(self), on_imported=on_imported))
            return
        if id == "download":
            fn = getattr(self.app, "roms_download_job", None)
            if not callable(fn):
                self.error = "ROM download service is not available."
                await p.refresh()
                return
            await p.start_job(
                lambda: fn("pippin", copyright_accepted=True, origin="panel"),
                "Downloading Pippin Kinka 1.3 ROM",
                self._after_download,
                allow_cancel=True,
            )

    async def _after_download(self, job: Job) -> None:
        if stopped_by_user(job):
            await self.panel.show(self)
            return
        if job.state != SUCCEEDED:
            self.error = job.message or "Could not download the Pippin Kinka 1.3 ROM."
        else:
            self.notice = "Kinka 1.3 ROM downloaded and SHA-256 verified."
            self.error = None
        await self.panel.show(self)


class PippinControllersScreen(Screen):
    """Step 3: Bluetooth & USB Game Controllers + AppleJack mapping overview."""

    doc_id = "pippin-controllers"
    tick = 2.0
    guest_background_ok = False

    def __init__(self, panel, wiz: PippinWizardState, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.wiz = wiz
        self.back = back

    def doc(self) -> dict:
        pads = connected_gamepads(self.app)
        pad_rows = [
            ui.row(
                f"pad:{i}",
                str(p.get("name") or "Game Controller"),
                ("Bluetooth" if p.get("bus") == "bluetooth" else "USB")
                + (f" - Battery {p['battery']}%" if p.get("battery") is not None else ""),
                "bluetooth" if p.get("bus") == "bluetooth" else "usb",
            )
            for i, p in enumerate(pads)
        ]
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Bluetooth & Game Controllers", "emphasis"),
                    ui.text("Step 3 of 6 - Pair controllers and review AppleJack mapping", "small"),
                ),
            ),
            ui.text(_gamepad_summary_line(pads)),
        ]
        if pad_rows:
            items.append(ui.lst("pads", pad_rows, None, rows=min(4, max(2, len(pad_rows))), scrollbar=False))
        items.append(
            ui.group(
                "AppleJack Controller Mapping",
                [
                    ui.text("D-Pad -> D-Pad   |   Sticks -> Trackball   |   A/B/X/Y -> Red / Green / Yellow / Blue", "small"),
                    ui.text("LT/RT -> Left / Right Trigger   |   Select/LB/Start -> Square / Circle / Triangle", "small"),
                    ui.text("Home or Select+Start -> RetroBoot menu", "small"),
                    ui.buttons(ui.btn("applejack", "All AppleJack Buttons…", align="left")),
                ],
            )
        )
        btns = []
        if self.app.bluetooth.capable():
            btns.append(ui.btn("pair-bt", "Pair Bluetooth Controller…", align="left"))
        btns += [ui.btn("cancel", "Back"), ui.btn("continue", "Continue", default=True)]
        items.append(ui.buttons(*btns))
        return ui.window(self.doc_id, "Bluetooth & Game Controllers", items, width=540)

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        if id == "cancel":
            await self.back()
            return
        if id == "pair-bt":
            from .bluetooth import BluetoothDevices

            await p.show(BluetoothDevices(p, back=lambda: p.show(self)))
            return
        if id == "applejack":
            await p.show(PippinButtonsScreen(p, back=lambda: p.show(self)))
            return
        if id == "continue":
            await p.show(PippinGamesScreen(p, wiz=self.wiz, back=lambda: p.show(self)))


class PippinUsbDiscScreen(Screen):
    """Pick a .iso/.bin/.cue/.zip Pippin disc from a connected USB disk."""

    doc_id = "pippin-usb-discs"
    guest_background_ok = False

    def __init__(
        self,
        panel,
        back: Callable[[], Awaitable[None]],
        on_picked: Callable[[dict], Awaitable[None]],
    ):
        super().__init__(panel)
        self.back = back
        self.on_picked = on_picked
        self.discs: list[dict] | None = None
        self.selected: str | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load())

    async def _load(self) -> None:
        self.discs = await _scan_usb_discs(self.app)
        self.selected = self.discs[0]["path"] if self.discs else None
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def doc(self) -> dict:
        items = [ui.text("Choose a Pippin disc image (.iso, .bin, .cue, or .zip) from a USB disk.")]
        if self.discs is None:
            items += [ui.text("Looking for Pippin discs on USB drives…"), ui.progress(None)]
        elif not self.discs:
            items += [
                ui.text("No Pippin disc images found.", "emphasis"),
                ui.text("Insert a USB disk with .iso, .bin/.cue, or .zip disc images, then click Look Again.", "small"),
            ]
        else:
            rows = [
                ui.row(
                    d["path"],
                    d.get("label") or d.get("name") or Path(d["path"]).name,
                    f"{ui.human_bytes(d.get('size_bytes'))} - USB “{d.get('drive', 'Disk')}”",
                    "cd",
                )
                for d in self.discs
            ]
            items.append(ui.lst("disc", rows, self.selected, rows=5))
        items.append(
            ui.buttons(
                ui.btn("rescan", "Look Again", align="left"),
                ui.btn("cancel", "Back"),
                ui.btn("add", "Add Disc", default=True, disabled=not self.selected),
            )
        )
        return ui.window(self.doc_id, "Add Pippin Disc from USB", items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "disc" and isinstance(value, str):
            self.selected = value
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if id == "rescan":
            self.discs = None
            await self.panel.refresh()
            await self._load()
            return
        if id == "add":
            path = values.get("disc") or self.selected
            disc = next((d for d in self.discs or [] if d["path"] == path), None)
            if disc:
                await self.on_picked(disc)


class PippinGamesScreen(Screen):
    """Step 4 (and standalone Download More Games): Archive.org Pippin library + USB."""

    doc_id = "pippin-games"
    guest_background_ok = False

    def __init__(
        self,
        panel,
        back: Callable[[], Awaitable[None]],
        wiz: PippinWizardState | None = None,
        standalone: bool = False,
    ):
        super().__init__(panel)
        self.back = back
        self.wiz = wiz or PippinWizardState()
        self.standalone = standalone
        self.entries: list[dict] | None = None
        self.installed: list[dict] = []
        self.error: str | None = None
        self.search: str = ""
        self.region: str = "all"
        self.selected: str | None = None
        if getattr(self.app, "loop", None) is not None:
            self.app.loop.create_task(self._load())

    async def _load(self, refresh: bool = False) -> None:
        cat = getattr(self.app, "pippin_catalog", None)
        if cat is None:
            self.entries = []
            self.error = "Pippin game catalog is not available."
            if self.panel.screen is self and self.panel.visible:
                await self.panel.refresh()
            return
        try:
            got = cat.list_catalog(refresh=refresh) if "refresh" in inspect.signature(cat.list_catalog).parameters else cat.list_catalog()
            if inspect.isawaitable(got):
                got = await got
            self.entries = [dict(e) for e in (got or []) if isinstance(e, dict)]
            self.error = None
        except Exception as exc:
            self.entries = []
            self.error = str(exc) or "Could not load Archive.org Pippin catalog."
        try:
            inst = cat.list_installed()
            if inspect.isawaitable(inst):
                inst = await inst
            self.installed = [dict(g) for g in (inst or []) if isinstance(g, dict)]
        except Exception:
            self.installed = []
        self.wiz.catalog_entries = list(self.entries)
        self.wiz.installed_games = list(self.installed)
        vis = self._filtered()
        if self.selected not in {e["id"] for e in vis}:
            self.selected = vis[0]["id"] if vis else None
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def _filtered(self) -> list[dict]:
        q = self.search.strip().lower()
        out = []
        for e in self.entries or []:
            reg = str(e.get("region") or "other").lower()
            if self.region != "all" and reg != self.region:
                continue
            if q:
                hay = " ".join(
                    str(e.get(k) or "") for k in ("display_name", "title", "region_label", "source_label")
                ).lower()
                if q not in hay:
                    continue
            out.append(e)
        # Keep featured titles at top, preserving catalog order within each group.
        out.sort(key=lambda e: (not bool(e.get("featured")), int(e.get("featured_rank") or 999999)))
        return out

    def doc(self) -> dict:
        subtitle = (
            "Choose games to download from Archive.org or add from USB"
            if self.standalone
            else "Step 4 of 6 - Check one or more games to download, or add from USB"
        )
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(ui.text("Pippin Game Library", "emphasis"), ui.text(subtitle, "small")),
            ),
            ui.columns(
                ui.field("search", "Search:", self.search, placeholder="Game title"),
                ui.popup("region", "Region:", list(REGION_CHOICES), self.region),
            ),
        ]
        if self.entries is None:
            items += [ui.text("Loading Archive.org Pippin catalog…"), ui.progress(None)]
        elif self.error and not self.entries:
            items += [
                ui.text(self.error, "emphasis"),
                ui.buttons(ui.btn("retry", "Try Again")),
            ]
        else:
            vis = self._filtered()
            rows = []
            for e in vis[:150]:
                parts = []
                if e.get("featured"):
                    parts.append("Featured")
                if e.get("region_label") or e.get("region"):
                    parts.append(str(e.get("region_label") or str(e.get("region")).upper()))
                if e.get("archive_bytes"):
                    parts.append(ui.human_bytes(int(e["archive_bytes"])))
                if e.get("installed"):
                    parts.append("Installed")
                rows.append(
                    ui.row(
                        e["id"],
                        str(e.get("display_name") or e.get("title") or e["id"]),
                        " - ".join(parts),
                        "pippin",
                        checked=(e["id"] in self.wiz.selected_game_ids) or bool(e.get("installed")),
                    )
                )
            if not rows:
                items.append(ui.text("No matching Pippin titles found.", "small"))
            else:
                items.append(ui.lst("games", rows, self.selected, rows=6, activate="click"))
        n_dl = len(self.wiz.selected_game_ids)
        n_usb = len(self.wiz.selected_usb_paths)
        summary = f"Selected: {n_dl} Archive.org download{'s' if n_dl != 1 else ''}" + (
            f" - {n_usb} USB disc{'s' if n_usb != 1 else ''}" if n_usb else ""
        )
        items.append(ui.text(summary, "small"))
        sel_e = next((e for e in self.entries or [] if e["id"] == self.selected), None)
        toggle_label = "Uncheck" if sel_e and sel_e["id"] in self.wiz.selected_game_ids else "Check"
        items.append(
            ui.buttons(
                ui.btn("usb", "Add Disc from USB…", align="left"),
                ui.btn("toggle", toggle_label, align="left") if sel_e and not sel_e.get("installed") else None,
                ui.btn("cancel", "Back"),
                ui.btn(
                    "continue",
                    "Download" if self.standalone else "Continue",
                    default=True,
                    disabled=self.standalone and not (self.wiz.selected_game_ids or self.wiz.selected_usb_paths),
                ),
            )
        )
        return ui.window(self.doc_id, "Pippin Game Library", items, width=560)

    async def change(self, id: str, value) -> None:
        if id == "search":
            self.search = str(value or "")[:60]
            await self.panel.refresh()
        elif id == "region":
            self.region = str(value or "all")
            await self.panel.refresh()
        elif id == "games" and isinstance(value, str):
            self.selected = value
            await self.panel.refresh()

    async def action(self, id: str, values: dict) -> None:
        p = self.panel
        if id == "cancel":
            await self.back()
            return
        if id == "retry":
            self.entries = None
            self.error = None
            await p.refresh()
            await self._load(refresh=True)
            return
        if id in ("games", "toggle"):
            gid = (values or {}).get("games") or self.selected
            ent = next((e for e in self.entries or [] if e["id"] == gid), None)
            if ent and not ent.get("installed"):
                self.selected = gid
                self.wiz.selected_game_ids ^= {gid}
                await p.refresh()
            return
        if id == "usb":
            async def on_picked(disc: dict) -> None:
                if self.standalone:
                    fn = getattr(self.app, "pippin_import_usb_job", None)
                    if callable(fn):
                        await p.start_job(
                            lambda: fn(disc["path"], origin="panel"),
                            f"Importing {disc.get('name', 'Pippin disc')}",
                            lambda job: self.back(),
                        )
                        return
                self.wiz.usb_discs.append(disc)
                self.wiz.selected_usb_paths.add(disc["path"])
                await p.show(self)

            await p.show(PippinUsbDiscScreen(p, back=lambda: p.show(self), on_picked=on_picked))
            return
        if id == "continue":
            if self.standalone:
                ids = sorted(self.wiz.selected_game_ids)
                fn = getattr(self.app, "pippin_download_job", None)
                if callable(fn) and ids:
                    await p.start_job(
                        lambda: fn(ids, copyright_accepted=True, origin="panel"),
                        "Downloading Pippin Games",
                        self._after_standalone_dl,
                        allow_cancel=True,
                    )
                else:
                    await self.back()
                return
            await p.show(PippinConsoleSettingsScreen(p, self.wiz, back=lambda: p.show(self)))

    async def _after_standalone_dl(self, job: Job) -> None:
        if stopped_by_user(job):
            await self.panel.show(self)
            return
        if job.state != SUCCEEDED:
            await self.panel.message("stop", "Could not download Pippin games.", job.message, then=lambda: self.panel.show(self))
            return
        self.wiz.selected_game_ids.clear()
        await self.back()


class PippinConsoleSettingsScreen(Screen):
    """Step 5: Console Mode (Game Chooser vs Direct Boot), Video Output, and RAM."""

    doc_id = "pippin-settings"
    guest_background_ok = False

    def __init__(self, panel, wiz: PippinWizardState, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.wiz = wiz
        self.back = back
        self.error: str | None = None

    def _game_options(self) -> list[tuple[str, str]]:
        opts: list[tuple[str, str]] = []
        seen: set[str] = set()
        for g in self.wiz.installed_games:
            gid = str(g.get("id") or "")
            if gid and gid not in seen:
                seen.add(gid)
                opts.append((gid, str(g.get("title") or g.get("file_name") or gid)))
        for e in self.wiz.catalog_entries:
            if e.get("id") in self.wiz.selected_game_ids:
                gid = str(e["id"])
                if gid not in seen:
                    seen.add(gid)
                    opts.append((gid, str(e.get("display_name") or e.get("title") or gid)))
        for d in self.wiz.usb_discs:
            if d.get("path") in self.wiz.selected_usb_paths:
                gid = str(d["path"])
                if gid not in seen:
                    seen.add(gid)
                    opts.append((gid, str(d.get("label") or d.get("name") or Path(gid).name)))
        return opts

    def doc(self) -> dict:
        game_opts = self._game_options()
        if not game_opts and self.wiz.boot_mode == "direct":
            self.wiz.boot_mode = "chooser"
        if self.wiz.boot_mode == "direct":
            if game_opts and self.wiz.active_disc not in dict(game_opts):
                self.wiz.active_disc = game_opts[0][0]
            popup_opts = game_opts or [("none", "No games selected yet")]
            popup_val = self.wiz.active_disc or "none"
        else:
            self.wiz.active_disc = "none"
            popup_opts = [("none", "Pippin Game Chooser")] + game_opts
            popup_val = "none"
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Console Mode & Settings", "emphasis"),
                    ui.text("Step 5 of 6 - Startup mode, video output, and memory", "small"),
                ),
            ),
            ui.field("name", "Console name:", self.wiz.console_name, max_length=60),
            ui.group(
                "Startup Mode",
                [
                    ui.radio(
                        "boot_mode",
                        "",
                        [
                            ("chooser", "Show Pippin Game Chooser at startup"),
                            ("direct", "Boot straight into a game", not bool(game_opts)),
                        ],
                        self.wiz.boot_mode,
                    ),
                    ui.popup(
                        "active_disc",
                        "Startup game:",
                        popup_opts,
                        popup_val,
                        disabled=self.wiz.boot_mode != "direct" or not game_opts,
                    ),
                ],
            ),
            ui.columns(
                ui.popup("video_out", "Video Output:", list(PIPPIN_VIDEO_CHOICES), self.wiz.video_out),
                ui.popup(
                    "ram_mb",
                    "Memory (RAM):",
                    [(str(r), f"{r} MB (Default)" if r == 13 else f"{r} MB") for r in PIPPIN_RAM_CHOICES],
                    str(self.wiz.ram_mb),
                ),
            ),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        n_tasks = len(self.wiz.selected_game_ids) + len(self.wiz.selected_usb_paths)
        go_label = "Download, Extract & Launch" if n_tasks else "Create & Launch"
        items.append(ui.buttons(ui.btn("cancel", "Back"), ui.btn("launch", go_label, default=True)))
        return ui.window(self.doc_id, "Pippin Console Settings", items, width=540)

    async def change(self, id: str, value) -> None:
        if id == "boot_mode" and value in ("chooser", "direct"):
            self.wiz.boot_mode = value
            if value == "chooser":
                self.wiz.active_disc = "none"
            else:
                game_opts = self._game_options()
                if game_opts and self.wiz.active_disc not in dict(game_opts):
                    self.wiz.active_disc = game_opts[0][0]
            await self.panel.refresh()
        elif id == "active_disc" and isinstance(value, str):
            self.wiz.active_disc = value if self.wiz.boot_mode == "direct" else "none"
        elif id == "video_out" and value in ("ntsc", "pal", "vga"):
            self.wiz.video_out = value
        elif id == "ram_mb":
            try:
                self.wiz.ram_mb = int(value)
            except (TypeError, ValueError):
                pass
        elif id == "name" and isinstance(value, str):
            self.wiz.console_name = value[:60]

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if "name" in values and isinstance(values["name"], str):
            self.wiz.console_name = values["name"].strip()[:60] or "Apple Pippin"
        if values.get("boot_mode") in ("chooser", "direct"):
            self.wiz.boot_mode = values["boot_mode"]
        if self.wiz.boot_mode != "direct":
            self.wiz.active_disc = "none"
        elif values.get("active_disc") and values["active_disc"] != "none":
            self.wiz.active_disc = str(values["active_disc"])
        if values.get("video_out") in ("ntsc", "pal", "vga"):
            self.wiz.video_out = values["video_out"]
        if "ram_mb" in values:
            try:
                self.wiz.ram_mb = int(values["ram_mb"])
            except (TypeError, ValueError):
                pass
        if id == "launch":
            await _run_pippin_setup_finish(self.panel, self.wiz, back=lambda: self.panel.show(self))


async def _await_job(job: Job) -> Job:
    await job.done.wait()
    return job


async def _run_pippin_setup_finish(
    panel, wiz: PippinWizardState, back: Callable[[], Awaitable[None]]
) -> None:
    """Step 6: Download, verify SHA-1, streaming ISO extract, create Pippin console, and launch."""
    app = panel.app
    ids = sorted(wiz.selected_game_ids)
    usb_paths = sorted(wiz.selected_usb_paths)

    async def body(job: Job):
        job.update(0.02, "Preparing Pippin console…")
        imported_ids: list[str] = []
        catalog_to_installed: dict[str, str] = {}
        usb_to_installed: dict[str, str] = {}
        total_steps = max(1, (1 if ids else 0) + len(usb_paths) + 1)
        done_steps = 0

        if ids:
            dl_fn = getattr(app, "pippin_download_job", None)
            if not callable(dl_fn):
                raise RuntimeError("Pippin game downloader is not available.")
            job.cancellable = True
            dl_job = dl_fn(ids, copyright_accepted=True, origin="panel")
            try:
                while not dl_job.done.is_set():
                    frac = dl_job.progress if isinstance(dl_job.progress, (int, float)) else 0.0
                    job.update(min(0.85, (done_steps + frac) / total_steps), dl_job.message or "Downloading Pippin games…")
                    await asyncio.sleep(0.15)
            except asyncio.CancelledError:
                if hasattr(app, "jobs"):
                    app.jobs.cancel(dl_job, "Cancelled by user")
                raise
            finally:
                job.cancellable = False
            if dl_job.state != SUCCEEDED:
                raise RuntimeError(dl_job.message or "Pippin game download failed.")
            if isinstance(dl_job.result, dict):
                dl_items = dl_job.result.get("installed") or []
                for idx, x in enumerate(dl_items):
                    if isinstance(x, dict):
                        inst_id = str(x.get("id") or x.get("file_name") or (Path(x["path"]).name if x.get("path") else "")).strip()
                        title_x = str(x.get("title") or "").strip().lower()
                    else:
                        inst_id = str(x or "").strip()
                        title_x = ""
                    if not inst_id:
                        continue
                    imported_ids.append(inst_id)
                    if idx < len(ids):
                        catalog_to_installed.setdefault(ids[idx], inst_id)
                    if title_x:
                        for e in wiz.catalog_entries:
                            if str(e.get("title") or "").strip().lower() == title_x and e.get("id"):
                                catalog_to_installed[str(e["id"])] = inst_id
            done_steps += 1

        for up in usb_paths:
            imp_fn = getattr(app, "pippin_import_usb_job", None)
            if callable(imp_fn):
                imp_job = imp_fn(up, origin="panel")
                while not imp_job.done.is_set():
                    frac = imp_job.progress if isinstance(imp_job.progress, (int, float)) else 0.0
                    job.update(min(0.92, (done_steps + frac) / total_steps), imp_job.message or "Extracting USB disc…")
                    await asyncio.sleep(0.15)
                if imp_job.state != SUCCEEDED:
                    raise RuntimeError(imp_job.message or f"Could not import {Path(up).name}.")
                if isinstance(imp_job.result, dict):
                    uid = str(imp_job.result.get("id") or imp_job.result.get("file_name") or "").strip()
                    if uid:
                        imported_ids.append(uid)
                        usb_to_installed[up] = uid
            done_steps += 1

        job.update(0.95, "Creating Apple / Bandai Pippin console…")
        chosen_disc = str(wiz.active_disc or "").strip()
        if chosen_disc in catalog_to_installed:
            chosen_disc = catalog_to_installed[chosen_disc]
        elif chosen_disc in usb_to_installed:
            chosen_disc = usb_to_installed[chosen_disc]
        elif wiz.boot_mode == "direct" and (not chosen_disc or chosen_disc == "none" or "/" in chosen_disc):
            if imported_ids:
                chosen_disc = imported_ids[0]
            else:
                cat = getattr(app, "pippin_catalog", None)
                inst_fn = getattr(cat, "list_installed", None) if cat is not None else None
                if callable(inst_fn):
                    try:
                        inst_list = inst_fn()
                        if inspect.isawaitable(inst_list):
                            inst_list = await inst_list
                        if inst_list:
                            chosen_disc = str(inst_list[0].get("id") or "")
                    except Exception:
                        pass
        if not chosen_disc or "/" in chosen_disc or "\0" in chosen_disc or len(chosen_disc) > 160:
            chosen_disc = "none"
        creator = getattr(app, "create_pippin_machine", None)
        if not callable(creator):
            raise RuntimeError("Pippin machine creation is not available.")
        res = creator(
            name=wiz.console_name or "Apple Pippin",
            ram_mb=wiz.ram_mb,
            video_out=wiz.video_out,
            boot_mode=wiz.boot_mode,
            active_disc=chosen_disc,
            activate=True,
        )
        if inspect.isawaitable(res):
            res = await res
        if callable(getattr(app, "complete_oobe", None)):
            app.complete_oobe()
        job.update(1.0, "Apple / Bandai Pippin is ready.")
        machine = res.get("machine") if isinstance(res, dict) and "machine" in res else res
        return {
            "machine": (machine or {}).get("id") if isinstance(machine, dict) else getattr(machine, "id", None),
            "boot_mode": wiz.boot_mode,
            "active_disc": chosen_disc if chosen_disc != "none" else None,
        }

    def starter() -> Job:
        return app.jobs.start("pippin.setup", body, resources=("machines",))

    async def after(job: Job) -> None:
        if stopped_by_user(job):
            await back()
            return
        if job.state != SUCCEEDED:
            await panel.message("stop", "Could not finish Pippin setup.", job.message, then=back)
            return
        res = job.result or {}
        if res.get("boot_mode") == "direct" and res.get("active_disc") and callable(getattr(app, "launch_pippin_game", None)):
            await panel.start_job(
                lambda: app.launch_pippin_game(res["active_disc"], machine_id=res.get("machine"), origin="panel"),
                "Launching Apple Pippin",
                lambda j: panel.close() if j.state == SUCCEEDED else panel.show_pippin_chooser(),
            )
            return
        if res.get("boot_mode") == "direct":
            running = bool(getattr(getattr(app, "supervisor", None), "active", False))
            action = "restart" if running else "start"
            title = "Switching to Apple Pippin" if running else "Starting Apple Pippin"
            await panel.start_job(
                lambda: app.lifecycle_job(action, origin="panel"),
                title,
                lambda j: panel.close() if j.state == SUCCEEDED else panel.show_pippin_chooser(back=panel.show_recovery if len(app.machines.list()) > 1 else None),
                allow_force=running,
            )
            return
        multi = len(app.machines.list()) > 1 or bool(getattr(getattr(app, "supervisor", None), "active", False))
        await panel.show_pippin_chooser(back=panel.show_recovery if multi else None)

    await panel.start_job(starter, "Preparing Your Pippin Console", after, allow_cancel=True)


class PippinGameChooser(Screen):
    """Controller-navigable Pippin Game Chooser console launcher."""

    doc_id = "pippin-chooser"
    tick = 3.0
    guest_background_ok = False

    def __init__(self, panel, back: Callable[[], Awaitable[None]] | None = None, selected: str | None = None):
        super().__init__(panel)
        self.back = back
        self.selected = selected
        self.games: list[dict] = []
        self._load_sync()

    def _load_sync(self) -> None:
        cat = getattr(self.app, "pippin_catalog", None)
        if cat is not None and callable(getattr(cat, "list_installed", None)):
            try:
                got = cat.list_installed()
                if not inspect.isawaitable(got):
                    self.games = [dict(g) for g in (got or []) if isinstance(g, dict)]
            except Exception:
                self.games = []
        if self.games and self.selected not in {g["id"] for g in self.games}:
            active = next((g["id"] for g in self.games if g.get("active")), None)
            self.selected = active or self.games[0]["id"]
        elif not self.games:
            self.selected = None

    async def on_tick(self) -> None:
        self._load_sync()
        if self.panel.screen is self and self.panel.visible:
            await self.panel.refresh()

    def doc(self) -> dict:
        self._load_sync()
        pads = connected_gamepads(self.app)
        rows = [
            ui.row(
                g["id"],
                str(g.get("title") or g.get("file_name") or g["id"]),
                " - ".join(
                    p
                    for p in (
                        str(g.get("region_label") or "").strip(),
                        ui.human_bytes(g.get("size_bytes")) if g.get("size_bytes") else "",
                        "Active" if g.get("active") else "",
                    )
                    if p
                ),
                "pippin",
                checked=bool(g.get("active")),
            )
            for g in self.games
        ]
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Pippin Game Chooser", "emphasis"),
                    ui.text(_gamepad_summary_line(pads), "small"),
                ),
            ),
        ]
        if rows:
            items.append(ui.lst("game", rows, self.selected, rows=6, activate="click"))
        else:
            items.append(
                ui.text(
                    "No Pippin games installed yet. Download titles from Archive.org or add a disc from USB.",
                    "small",
                )
            )
        items.append(
            ui.buttons(
                ui.btn("download", "Download More Games…", align="left"),
                ui.btn("usb", "Add from USB…", align="left"),
                ui.btn("bluetooth", "Bluetooth Controllers…", align="left") if self.app.bluetooth.capable() else None,
            )
        )
        items.append(
            ui.buttons(
                ui.btn("settings", "Pippin Settings…", align="left"),
                ui.btn("poweroff", "Shut Down", align="left"),
                ui.btn("cancel", "Back") if self.back else None,
                ui.btn("play", "Play Game", default=True, disabled=not self.selected),
            )
        )
        return ui.window(self.doc_id, "Pippin Game Chooser", items, width=560, focus="game" if rows else None)

    async def change(self, id: str, value) -> None:
        if id == "game" and isinstance(value, str):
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
        if id == "download":
            await p.show(PippinGamesScreen(p, back=me, standalone=True))
            return
        if id == "usb":
            async def on_picked(disc: dict) -> None:
                fn = getattr(self.app, "pippin_import_usb_job", None)
                if callable(fn):
                    await p.start_job(
                        lambda: fn(disc["path"], origin="panel"),
                        f"Importing {disc.get('name', 'Pippin disc')}",
                        lambda job: p.show(self),
                    )
                else:
                    await p.show(self)

            await p.show(PippinUsbDiscScreen(p, back=me, on_picked=on_picked))
            return
        if id == "bluetooth":
            from .bluetooth import BluetoothDevices

            await p.show(BluetoothDevices(p, back=me))
            return
        if id == "settings":
            await p.show(PippinSettingsScreen(p, back=me))
            return
        if id in ("play", "game"):
            gid = (values or {}).get("game") or self.selected
            if not gid:
                return
            self.selected = gid
            fn = getattr(self.app, "launch_pippin_game", None)
            if callable(fn):
                await p.start_job(
                    lambda: fn(gid, origin="panel"),
                    "Starting Pippin Game",
                    self._after_play,
                )

    async def _after_play(self, job: Job) -> None:
        if job.state == SUCCEEDED:
            await self.panel.close()
        else:
            await self.panel.message("stop", "Could not launch Pippin game.", job.message, then=lambda: self.panel.show(self))


class PippinControlsScreen(Screen):
    """Controller Mapping & AppleJack stick/keyboard settings for Pippin."""

    doc_id = "pippin-controls"

    def __init__(self, panel, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.back = back
        s = self.app.settings.desired
        # input.gamepad_mode is shared with Mac OS: on the Pippin any mode but Off is AppleJack
        # (apply.py set_config_payload), so this screen offers AppleJack or Off and keeps the Mac's choice.
        self.gamepad_mode = str(s.get("input.gamepad_mode", "arrows"))
        self.pippin_controllers = "off" if self.gamepad_mode == "off" else "on"
        self.stick_mode = str(s.get("input.pippin_stick_mode", "bothTrackball"))
        self.keyboard_mode = bool(s.get("input.pippin_keyboard_mode", True))
        self.error: str | None = None

    def _gamepad_mode_for(self, choice: str) -> str:
        """The input.gamepad_mode value for AppleJack ("on") or Off on the Pippin."""
        if choice == "off":
            return "off"
        return self.gamepad_mode if self.gamepad_mode != "off" else "arrows"

    def doc(self) -> dict:
        pads = connected_gamepads(self.app)
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Pippin Controller Mapping", "emphasis"),
                    ui.text(_gamepad_summary_line(pads), "small"),
                ),
            ),
            ui.popup(
                "pippin_controllers",
                "Controller mode:",
                [("on", "AppleJack (Pippin)"), ("off", "Off")],
                self.pippin_controllers,
            ),
            ui.popup("input.pippin_stick_mode", "Analog sticks:", list(PIPPIN_STICK_CHOICES), self.stick_mode),
            ui.checkbox(
                "input.pippin_keyboard_mode",
                "Play with keyboard (Arrows = D-Pad, Z/X/C/V = Color buttons, Q/E = L/R, 1/2/3 = System)",
                self.keyboard_mode,
            ),
            self._mac_mode_note(),
            ui.group(
                "Default Gamepad -> AppleJack Mapping",
                [
                    ui.text("D-Pad -> AppleJack D-Pad - A/B/X/Y -> Red / Green / Yellow / Blue", "small"),
                    ui.text("LT/RT -> Left / Right Trigger - Select/LB/Start -> Square / Circle / Triangle", "small"),
                    ui.text("Home / Select+Start -> Open Pippin Overlay", "small"),
                    ui.buttons(ui.btn("applejack", "All AppleJack Buttons…", align="left")),
                ],
            ),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("bluetooth", "Bluetooth Controllers…", align="left") if self.app.bluetooth.capable() else None,
                ui.btn("cancel", "Cancel"),
                ui.btn("save", "Apply", default=True),
            )
        )
        return ui.window(self.doc_id, "Controller Mapping", items, width=540)

    def _mac_mode_note(self) -> dict | None:
        mac = self._gamepad_mode_for(self.pippin_controllers)
        if mac in ("off", "pippin"):
            return None
        label = schema.GAMEPAD_MODE_LABELS.get(mac, mac)
        return ui.text(f"In Mac OS, controllers send {label} (Keyboard & Mouse).", "small")

    async def change(self, id: str, value) -> None:
        if id == "pippin_controllers":
            self.pippin_controllers = "off" if value == "off" else "on"
            await self.panel.refresh()
        elif id == "input.pippin_stick_mode":
            self.stick_mode = str(value)
        elif id == "input.pippin_keyboard_mode":
            self.keyboard_mode = bool(value)

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if id == "bluetooth":
            from .bluetooth import BluetoothDevices

            await self.panel.show(BluetoothDevices(self.panel, back=lambda: self.panel.show(self)))
            return
        if id == "applejack":
            # The chart shows these choices before they are applied.
            if "pippin_controllers" in values:
                self.pippin_controllers = "off" if values["pippin_controllers"] == "off" else "on"
            if "input.pippin_stick_mode" in values:
                self.stick_mode = str(values["input.pippin_stick_mode"])
            if "input.pippin_keyboard_mode" in values:
                self.keyboard_mode = bool(values["input.pippin_keyboard_mode"])
            pending = {"input.gamepad_mode": self._gamepad_mode_for(self.pippin_controllers),
                       "input.pippin_stick_mode": self.stick_mode,
                       "input.pippin_keyboard_mode": self.keyboard_mode}
            await self.panel.show(PippinButtonsScreen(self.panel, back=lambda: self.panel.show(self),
                                                      overrides=pending))
            return
        if id == "save":
            changes = {
                k: v
                for k, v in (
                    ("input.gamepad_mode", self._gamepad_mode_for(values.get("pippin_controllers",
                                                                             self.pippin_controllers))),
                    ("input.pippin_stick_mode", values.get("input.pippin_stick_mode", self.stick_mode)),
                    ("input.pippin_keyboard_mode", bool(values.get("input.pippin_keyboard_mode", self.keyboard_mode))),
                )
                if k in schema.BY_KEY
            }
            if changes:
                try:
                    await self.app.apply_engine.change_and_apply(changes, origin="panel")
                except Exception as exc:
                    self.error = str(exc)
                    await self.panel.refresh()
                    return
            await self.back()


class PippinButtonsScreen(Screen):
    """The AppleJack button chart: each AppleJack button, the game controller button and the
    keyboard key that press it, following the custom button map, stick mode and keyboard setting."""

    doc_id = "pippin-buttons"
    tick = 2.0

    # The three columns' widths: the window's 560 less its margins, the group's and two gaps.
    COLUMNS = (124, 224, 140)

    def __init__(self, panel, back: Callable[[], Awaitable[None]], overrides: dict | None = None):
        super().__init__(panel)
        self.back = back
        self.overrides = dict(overrides or {})

    def doc(self) -> dict:
        pads = connected_gamepads(self.app)
        settings = dict(self.app.settings.desired)
        settings.update(self.overrides)
        ref = applejack_reference(settings, pads)
        cols: list[list[dict]] = [[ui.text("AppleJack", "emphasis")], [ui.text("Game controller", "emphasis")],
                                  [ui.text("Keyboard", "emphasis")]]
        for row in ref["rows"]:
            for i, cell in enumerate(row):
                cols[i].append(ui.text(cell, "small"))
        table = ui.columns(*(dict(ui.stack(*c), width=w) for c, w in zip(cols, self.COLUMNS)))
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("AppleJack Controller Buttons", "emphasis"),
                    ui.text(_gamepad_summary_line(pads), "small"),
                ),
            ),
            ui.group("Button Chart", [table]),
        ]
        notes = []
        if ref["off"]:
            notes.append("Game controllers are off: choose AppleJack (Pippin) under Controller Mapping to use them.")
        if not ref["numbered"]:
            notes.append("Pads with numbered buttons (such as the Logitech Dual Action): 1 = X, 2 = A, 3 = B, "
                         "4 = Y, 5/6 = LB/RB, 7/8 = LT/RT, 9 = Select, 10 = Start.")
        if not ref["keyboard"]:
            notes.append("Keyboard play is off: turn on Play with keyboard under Controller Mapping.")
        notes.append("Change which button does what from a paired browser: Display & Input, "
                     "Configure Button Mapping.")
        items += [ui.text(n, "small") for n in notes]
        # "cancel": Escape (and a controller's B) closes it as well as Return.
        items.append(ui.buttons(ui.btn("cancel", "Done", default=True)))
        return ui.window(self.doc_id, "AppleJack Buttons", items, width=560)

    async def action(self, id: str, values: dict) -> None:
        if id in ("cancel", "done"):
            await self.back()


class PippinSettingsScreen(Screen):
    """Edit shared Pippin video output, RAM, boot mode, and controller settings."""

    doc_id = "pippin-console-settings"

    def __init__(self, panel, back: Callable[[], Awaitable[None]]):
        super().__init__(panel)
        self.back = back
        s = self.app.settings.desired
        self.video_out = str(s.get("pippin.video_out", "ntsc"))
        self.ram_mb = int(s.get("pippin.ram_mb", 13) or 13)
        self.boot_mode = str(s.get("pippin.boot_mode", "chooser"))
        self.stick_mode = str(s.get("input.pippin_stick_mode", "bothTrackball"))
        self.error: str | None = None

    def doc(self) -> dict:
        items = [
            ui.columns(
                ui.icon("pippin", 32),
                ui.stack(
                    ui.text("Pippin Console Settings", "emphasis"),
                    ui.text("Shared with Web Settings. Video and RAM changes apply on restart.", "small"),
                ),
            ),
            ui.popup("pippin.video_out", "Video Output:", list(PIPPIN_VIDEO_CHOICES), self.video_out),
            ui.popup(
                "pippin.ram_mb",
                "Memory (RAM):",
                [(str(r), f"{r} MB (Default)" if r == 13 else f"{r} MB") for r in PIPPIN_RAM_CHOICES],
                str(self.ram_mb),
            ),
            ui.radio(
                "pippin.boot_mode",
                "Startup Mode:",
                [("chooser", "Show Pippin Game Chooser"), ("direct", "Boot straight into active game")],
                self.boot_mode,
            ),
            ui.popup("input.pippin_stick_mode", "Analog sticks:", list(PIPPIN_STICK_CHOICES), self.stick_mode),
        ]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(
            ui.buttons(
                ui.btn("controls", "Controller Mapping…", align="left"),
                ui.btn("cancel", "Cancel"),
                ui.btn("save", "Save", default=True),
            )
        )
        return ui.window(self.doc_id, "Pippin Settings", items, width=520)

    async def change(self, id: str, value) -> None:
        if id == "pippin.video_out":
            self.video_out = str(value)
        elif id == "pippin.ram_mb":
            try:
                self.ram_mb = int(value)
            except (TypeError, ValueError):
                pass
        elif id == "pippin.boot_mode":
            self.boot_mode = str(value)
        elif id == "input.pippin_stick_mode":
            self.stick_mode = str(value)

    async def action(self, id: str, values: dict) -> None:
        if id == "cancel":
            await self.back()
            return
        if id == "controls":
            await self.panel.show(PippinControlsScreen(self.panel, back=lambda: self.panel.show(self)))
            return
        if id == "save":
            raw_ram = values.get("pippin.ram_mb", self.ram_mb)
            try:
                ram_val = int(raw_ram)
            except (TypeError, ValueError):
                ram_val = self.ram_mb
            candidate = {
                "pippin.video_out": values.get("pippin.video_out", self.video_out),
                "pippin.ram_mb": ram_val,
                "pippin.boot_mode": values.get("pippin.boot_mode", self.boot_mode),
                "input.pippin_stick_mode": values.get("input.pippin_stick_mode", self.stick_mode),
            }
            changes = {k: v for k, v in candidate.items() if k in schema.BY_KEY}
            if changes:
                try:
                    await self.app.apply_engine.change_and_apply(changes, origin="panel")
                except Exception as exc:
                    self.error = str(exc)
                    await self.panel.refresh()
                    return
            await self.back()
