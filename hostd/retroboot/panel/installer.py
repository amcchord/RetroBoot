"""Installer mode (ARCHITECTURE section 8): hostd --installer.

welcome -> hardware check -> destination disk -> explicit erase confirmation
naming model and size -> Choose Macs to Install (every Mac on this disc, in
RetroBoot downloads, the Internet catalog and on USB disks; one or more, and the
one that starts first: :mod:`.picker`) -> time zone (optional display and network)
-> review -> install with progress (Macs to download are downloaded straight onto the
new disk; a failed download offers Retry or Skip, the other Macs stay installed)
-> "Remove the installation USB stick or disc, then click Restart."

Networks: the hardware check names the Wi-Fi adapter and offers "Wi-Fi…" while
the computer is offline; ``retroboot/network.conf`` on the installation media
(:mod:`retroboot.netconf`) is imported when the installer starts. Every Wi-Fi
profile stored during installation (NetworkManager keyfiles in
``paths.nm_connections``) is copied to the installed system's data partition
(``install-to-disk --network-profiles``), which joins it at its first start.

Contract with the image workstream:

* ``/usr/lib/retroboot/installer/list-disks`` prints a JSON array of
  ``{path, model, size_bytes, removable, transport, is_boot_medium}``.
* ``/usr/lib/retroboot/installer/install-to-disk --target DEV [--machine-dir DIR ...]
  --seed FILE [--hostname NAME]`` writes JSON progress lines ``{"phase","progress",
  "message"}`` (after each machine also ``machine_dir`` and ``machine_id``) and exits 0
  on success.  It copies every machine directory and puts the seed (settings the
  installed hostd adopts on first start) at ``RBDATA/config/install-seed.json``.
* ``install-to-disk --target DEV --mount-data DIR`` / ``--unmount-data DIR`` open the
  new disk's RBDATA for the Macs hostd downloads and extracts onto it
  (:func:`catalog.install_machine` with ``machines_dir``), and close it again.

Raspberry Pi (ARCHITECTURE 8.2; :attr:`InstallerPanel.board` "rpi"): every
install-to-disk call gets ``--board rpi``. The installer's own SD card or USB stick is
offered as "This SD card: free space after the installer" when list-disks' boot-medium
record has an eligible ``free_space`` plan (``--mode free-space``: the installer is
kept, RetroBoot goes after it, Recovery's Start Installer… opens the installer again);
other disks are erased with the Pi's standard layout. A disk that already has RetroBoot
is not updated in place on a Pi (no Software Update there). install-to-disk's last line
says whether the medium was released ("released"), stays ("kept") or must be removed
after a shut down ("in-use": too little memory to copy the installer into RAM).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

from .. import labauth, netconf, schema
from ..guestprep import catalog_disk_defaults
from ..catalog import CatalogClient, ExtractLimits, ImportError_, download_of, install_machine
from ..jobs import Job, JobFailed, SUCCEEDED
from ..network import NetworkError
from ..security import qr_matrix
from ..util import atomic_write_bytes, atomic_write_json, mono, run as run_cmd
from . import ui
from .controller import JobScreen, KeepSetting, Panel, Screen, TimeZone, VM_NAT_NOTE, WiFi, is_vm_nat_only
from .picker import ChooseMacs

log = logging.getLogger("retroboot.installer")

GiB = 1024 ** 3
# install-to-disk's free-space layout besides RBDATA (rpi_layout.FREE_FIXED_BYTES: the 3 GiB
# root on a 4 MiB boundary); the picker subtracts it and its 1 GiB margin from the free space.
PI_FREE_FIXED_BYTES = 3 * GiB + 4 * 1024 ** 2


def keyboard_present(devices_file: Path = Path("/proc/bus/input/devices")) -> bool:
    try:
        text = devices_file.read_text()
    except OSError:
        return False
    for block in text.split("\n\n"):
        handlers = re.search(r"^H: Handlers=(.*)$", block, re.M)
        ev = re.search(r"^B: EV=([0-9a-f]+)$", block, re.M)
        if handlers and "kbd" in handlers.group(1).split() and ev and int(ev.group(1), 16) & 0x100002 == 0x100002:
            return True
    return False


class InstallerState:
    def __init__(self):
        self.disks: list[dict] | None = None
        self.disk_error: str | None = None
        self.target: dict | None = None
        self.erase_confirmed = False
        self.download: asyncio.Task | None = None
        self.has_wifi: bool | None = None
        self.picker = None                             # picker.Picker: the Macs found and checked
        self.host_only = False
        self.oobe_after_install = False
        self.plan: list[dict] = []                     # the chosen Macs: {key, choice, id, name, startup}
        self.results: dict[str, dict] = {}             # per Mac: {state, id, error}
        self.media_network: dict | None = None        # {"ssid", "profile", "connected"}
        self.media_network_error: str | None = None
        # RetroBoot downloads (labauth): from the medium, or typed in the Sign In sheet. The
        # installed system keeps it (RBDATA/config/lab-auth.env, 0600) so another Mac can be
        # downloaded later: always for the medium's sign-in, for a typed one unless "Remember
        # on this computer" (checked by default) was unchecked.
        self.media_lab: labauth.MediaLab | None = None
        self.media_lab_error: str | None = None
        self.lab_auth: labauth.LabAuth | None = None
        self.lab_remember = True
        # Raspberry Pi: why the installer's own card isn't offered (list-disks' free_space),
        # how the installation medium is named, and what install-to-disk did with it.
        self.free_note: str | None = None
        self.medium_name = "installation USB stick or disc"   # the PC's boot medium, when list-disks names it
        self.medium: str | None = None          # "released" | "kept" | "in-use" (--board rpi)

    @property
    def remember_auth(self) -> labauth.LabAuth | None:
        """The sign-in the installed system keeps (the one the installer uses)."""
        if self.lab_auth is not None:
            return self.lab_auth if self.lab_remember else None
        if self.media_lab and self.media_lab.auth:
            return self.media_lab.auth
        return None

    def names(self) -> str:
        """"Mac OS 9.2.2 Deluxe v4", or "3 systems"."""
        if len(self.plan) == 1:
            return self.plan[0]["name"]
        return f"{len(self.plan)} systems" if self.plan else "a system"


class InstallerPanel(Panel):
    def __init__(self, app):
        super().__init__(app)
        self.st = InstallerState()

    async def start(self) -> None:
        self.app.lifecycle.event("installer_start")
        self.media_task = self.app.loop.create_task(self.import_media_network())
        self.lab_task = self.app.loop.create_task(self.import_media_lab())
        await self.show(Welcome(self))

    async def import_media_lab(self, medium: Path | None = None) -> None:
        """retroboot/lab-auth.env on the boot medium: where RetroBoot downloads are, and
        maybe the sign-in (labauth.py).  Values are never logged or shown."""
        try:
            found = await labauth.find_on_media(medium or self.app.paths.run / "live" / "medium",
                                                runner=self.app.network.run, mount_root=self.app.paths.run,
                                                fat=self.app.network.enabled)
        except labauth.LabAuthError as exc:
            self.st.media_lab_error = str(exc)
            self.app.lifecycle.event("installer_media_lab_invalid", reason=str(exc))
            return
        except Exception:  # noqa: BLE001 -- the medium's file never blocks the installer
            log.exception("reading retroboot/lab-auth.env failed")
            return
        if found is None:
            return
        if found.auth is not None:
            for secret in found.auth.secrets():
                self.app.redactor.add(secret)
        self.st.media_lab, self.st.media_lab_error = found, None
        self.app.lifecycle.event("installer_media_lab", found_on=found.source, signed_in=found.auth is not None,
                                 remember=found.remember)
        ps = self.st.picker
        if ps is not None and isinstance(self.screen, ChooseMacs):
            await ps.load_hosted()

    async def import_media_network(self, medium: Path | None = None) -> None:
        """retroboot/network.conf on the boot medium -> a stored Wi-Fi profile."""
        if not self.app.network.enabled:
            return
        try:
            net = await netconf.find_on_media(medium or self.app.paths.run / "live" / "medium",
                                              runner=self.app.network.run, mount_root=self.app.paths.run)
            if net is None:
                return
            if net.password:
                self.app.redactor.add(net.password)
            result = await netconf.import_network(self.app.network, net)
            self.st.media_network = result
            if result.get("connected") and callable(getattr(self.app, "prefetch_timezone", None)):
                self.app.prefetch_timezone()
            self.app.lifecycle.event("installer_media_network", found_on=net.source, connected=result["connected"])
        except netconf.NetConfError as exc:
            self.st.media_network_error = str(exc)
            self.app.lifecycle.event("installer_media_network_invalid", reason=str(exc))
        except NetworkError as exc:
            self.st.media_network_error = str(exc).rstrip(".")
            self.app.lifecycle.event("installer_media_network_failed", code=exc.code)
        if self.screen is not None and self.screen.doc_id in ("installer-hardware", "installer-network"):
            await self.refresh()

    async def show_recovery(self) -> None:  # no recovery in the installer
        return

    @property
    def board(self) -> str:
        """install-to-disk's layout: "rpi" on a Raspberry Pi (and any other aarch64 board, such
        as QEMU's virt in the lab), else "x86"; hostd.json ``installer_board`` forces one."""
        b = str(self.app.cfg.installer_board or "auto").lower()
        if b in ("x86", "rpi"):
            return b
        plat = self.app.platform
        return "rpi" if plat.is_raspberry_pi or plat.machine == "aarch64" else "x86"

    async def list_disks(self) -> list[dict]:
        tool = self.app.paths.installer_dir / "list-disks"
        rc, out, err = await run_cmd([str(tool)], timeout=30)
        if rc != 0:
            raise RuntimeError(err.strip()[:200] or f"list-disks exited {rc}")
        data = json.loads(out)
        if not isinstance(data, list):
            raise RuntimeError("list-disks returned no list")
        disks = []
        usb = []
        self.st.free_note = None
        for d in data:
            if not isinstance(d, dict) or not isinstance(d.get("path"), str) or not d["path"].startswith("/dev/"):
                continue
            contents = d.get("contents") if isinstance(d.get("contents"), dict) else {}
            disk = {"eligible": d.get("eligible", True) is True, "reason": d.get("reason"),
                    "path": d["path"], "model": _dedupe_model(d.get("model")),
                    "size_bytes": int(d.get("size_bytes") or 0), "removable": bool(d.get("removable")),
                    "transport": str(d.get("transport") or ""), "is_boot_medium": bool(d.get("is_boot_medium")),
                    "serial": str(d.get("serial") or "")[:40],
                    "contents": str(contents.get("summary") or "")[:60],
                    "retroboot": contents.get("os") == "RetroBoot", "key": d["path"], "mode": "disk"}
            disks.append(disk)
            if disk["is_boot_medium"] and self.board != "rpi":
                self.st.medium_name = f"installation {medium_name(disk)}"
                storage = d.get("usb_storage")
                if storage and disk["transport"] == "usb":
                    if storage.get("message"):
                        self.st.free_note = storage["message"]
                    elif storage.get("identity") and storage.get("bytes", 0) > GiB:
                        for mode, label in (("portable", "Run from USB"), ("images", "Save Images to USB")):
                            usb.append(dict(disk, key=disk["path"] + "#" + mode, mode=mode,
                                            model=label, device=disk["model"], eligible=True, reason=None,
                                            is_boot_medium=False, retroboot=False, fixed_bytes=0,
                                            usb_identity=storage["identity"], size_bytes=storage["bytes"]))
        disks.sort(key=lambda item: (bool(item["is_boot_medium"]), bool(item["removable"]), item["path"]))
        if self.board == "rpi":
            boot_raw = next((r for r in data if isinstance(r, dict) and r.get("is_boot_medium")), None)
            boot_disk = next((d for d in disks if d.get("is_boot_medium")), None)
            if boot_raw is not None and boot_disk is not None:
                free = self.free_space_target(boot_disk, boot_raw.get("free_space"))
                if free:
                    disks.insert(0, free)
        return usb + disks

    def free_space_target(self, medium: dict, fs) -> dict | None:
        """The installer's own card as a destination: only the free space after the installer."""
        name = medium_name(medium)
        self.st.medium_name = f"installation {name}"
        if not isinstance(fs, dict):
            self.st.free_note = None
            return None
        if not fs.get("eligible"):
            why = str(fs.get("message") or fs.get("reason") or "it has no room after the installer")[:120]
            self.st.free_note = f"This {name} isn’t offered: {why}."
            return None
        self.st.free_note = None
        existing = fs.get("existing") == "RetroBoot"
        return {"path": medium["path"], "key": medium["path"] + "#free-space", "mode": "free-space",
                "model": f"This {name}", "medium_name": name, "size_bytes": int(fs.get("bytes") or 0),
                "disk_bytes": medium["size_bytes"], "fixed_bytes": PI_FREE_FIXED_BYTES,
                "removable": medium["removable"], "transport": medium["transport"], "is_boot_medium": False,
                "serial": medium["serial"], "existing": "RetroBoot" if existing else None,
                "contents": ("RetroBoot after the installer" if existing else "Free space after the installer"),
                "retroboot": False}


def _dedupe_model(raw: str | None) -> str:
    """Collapse repeated vendor/model tokens such as 'QEMU QEMU HARDDISK' -> 'QEMU HARDDISK'."""
    words = str(raw or "Disk").split()
    if not words:
        return "Disk"
    for n in range(len(words) // 2, 0, -1):
        if [w.lower() for w in words[:n]] == [w.lower() for w in words[n:2 * n]]:
            words = words[n:]
            break
    out: list[str] = []
    for w in words:
        if out and out[-1].lower() == w.lower():
            continue
        out.append(w)
    return (" ".join(out) or "Disk")[:60]


def medium_name(d: dict) -> str:
    """"SD card", "USB stick", "disc" or "disk": the installation medium, in the windows."""
    if d["path"].startswith("/dev/mmcblk"):
        return "SD card"
    if d.get("transport") == "usb":
        return "USB stick"
    if d["path"].startswith("/dev/sr"):
        return "disc"
    return "disk"


def target_args(panel: "InstallerPanel", st: "InstallerState") -> list[str]:
    """install-to-disk's --board/--mode for the chosen destination ([] on a PC)."""
    if (st.target or {}).get("mode") in ("portable", "images"):
        return ["--mode", st.target["mode"], "--usb-identity", st.target["usb_identity"]]
    if panel.board != "rpi":
        return []
    return ["--board", "rpi"] + (["--mode", "free-space"] if (st.target or {}).get("mode") == "free-space" else [])


def disk_key(d: dict) -> str:
    """A destination's row id: the disk's path; the free space after the installer on the
    installer's own Raspberry Pi card is "<path>#free-space"."""
    return d.get("key") or d["path"]


def available(d: dict) -> bool:
    return not d["is_boot_medium"] and d.get("eligible", True)


def disk_serial(d: dict, disks: list[dict]) -> str:
    """Use more than four digits when the short suffix is ambiguous."""
    serial = d.get("serial")
    if not serial or d.get("mode") == "free-space":
        return ""
    peers = [x.get("serial") or "" for x in disks if x["model"] == d["model"]
             and x["size_bytes"] == d["size_bytes"] and disk_key(x) != disk_key(d)]
    for length in (4, 8, len(serial)):
        if all(other[-length:] != serial[-length:] for other in peers):
            return serial[-length:]
    return ""


def disk_detail(d: dict, disks: list[dict]) -> str:
    """Size, transport, what the disk holds now and, for look-alike disks, a serial suffix."""
    if d.get("mode") in ("portable", "images"):
        return f"{ui.human_bytes(d['size_bytes'])} free · {d['device']}"
    if d.get("mode") == "free-space":     # the window's note says that the installer is kept
        return f"{ui.human_bytes(d['size_bytes'])} " + ("with RetroBoot, after the installer" if d.get("existing")
                                                        else "free after the installer")
    parts = [ui.human_bytes(d["size_bytes"]), d["transport"] or "disk"]
    if d["removable"]:
        parts.append("removable")
    suffix = disk_serial(d, disks)
    if suffix:
        parts.append("…" + suffix)      # before the contents, which may be cut off
    if d.get("contents"):
        parts.append(d["contents"])
    return " · ".join(parts)


class IScreen(Screen):
    guest_background_ok = False

    @property
    def st(self) -> InstallerState:
        return self.panel.st


class Welcome(IScreen):
    doc_id = "installer-welcome"

    def doc(self):
        text = ("Install or update RetroBoot. On a USB stick with free space, you can also save images "
                "or run RetroBoot without changing the internal disk. Nothing is erased until you confirm.")
        if self.panel.board == "rpi":      # no updates in place on a Pi; its own card can hold RetroBoot
            text = ("Install RetroBoot in the free space on the installer’s own card or USB drive, or choose "
                    "another disk. Nothing is erased until you confirm.")
        return ui.window(self.doc_id, "RetroBoot Installer", [
            ui.text("Welcome to RetroBoot", "emphasis"),
            ui.text(text),
            ui.buttons(ui.btn("wifi", "Wi-Fi…", align="left"), ui.btn("poweroff", "Shut Down"), ui.btn("continue", "Continue", default=True)),
        ], width=480)

    async def action(self, id, values):
        if id == "continue":
            await self.panel.show(HardwareCheck(self.panel))
        elif id == "wifi":
            await self.panel.show(WiFi(self.panel, back=lambda: self.panel.show(self)))
        elif id == "poweroff":
            await self.app.supervisor.poweroff("installer")


class HardwareCheck(IScreen):
    doc_id = "installer-hardware"

    def __init__(self, panel):
        super().__init__(panel)
        self.st.disks = None
        self.addresses: list[str] | None = None
        self.wifi: dict | None = None
        self.wifi_state: dict | None = None
        self.scan = self.app.loop.create_task(self._load())

    async def _load(self):
        try:
            disks = await self.panel.list_disks()
            if self.panel.screen is not self:
                return
            self.st.disks = disks
            self.st.disk_error = None
        except Exception as exc:
            if self.panel.screen is not self:
                return
            self.st.disks = []
            self.st.disk_error = str(exc)
            log.warning("list-disks failed: %s", exc)
        await self.panel.refresh()  # Disk selection can proceed while network checks run.

        async def probe(method, default):
            try:
                return await asyncio.wait_for(method(), timeout=5)
            except Exception:
                return default

        net = self.app.network
        self.addresses, self.wifi, self.wifi_state = await asyncio.gather(
            probe(net.all_addresses, []), probe(net.wifi_hardware, None), probe(net.wifi_state, None))
        if self.panel.screen is not self:
            return
        self.st.has_wifi = bool(self.wifi)
        if self.addresses and callable(getattr(self.app, "prefetch_timezone", None)):
            self.app.prefetch_timezone()
        self.app.lifecycle.event("installer_hardware", disks=len(self.st.disks),
                                 candidates=len(self.candidates()), addresses=len(self.addresses),
                                 display=(self.app.presenter.display or {}).get("mode"), keyboard=keyboard_present())
        if self.panel.screen is self:
            await self.panel.refresh()

    def candidates(self) -> list[dict]:
        return [d for d in (self.st.disks or []) if available(d)]

    def doc(self):
        d = self.app.presenter.display or {}
        mode = d.get("mode")
        lines = [
            ("Display", f"{mode[0]} × {mode[1]}" if mode else "Not detected"),
            ("Keyboard", "Ready" if keyboard_present() else "Not detected (the pointer still works)"),
        ]
        plat = self.app.platform
        if plat.is_raspberry_pi and plat.model:
            ram = plat.ram_mb
            lines.insert(0, ("Computer", plat.model + (f", {-(-ram // 1024)} GB" if ram and ram >= 512 else "")))
            health = self.app.health.sample() if self.app.health else None
            if health and health.get("text"):
                lines.insert(1, ("Power", health["text"]))
        if self.st.disks is None:
            lines.append(("Disks", "Checking…"))
        elif self.st.disk_error:
            lines.append(("Disks", "Could not be listed"))
        else:
            if any(d.get("usb_identity") for d in self.candidates()):
                lines.append(("Storage", "This stick can save images or run RetroBoot."))
            else:
                n = len(self.candidates())
                lines.append(("Disks", f"{n} disk{'s' if n != 1 else ''} available" if n else "No disk available"))
        if self.st.disks is not None and not self.candidates():
            reasons = {d.get("reason") for d in self.st.disks}
            if "too-small" in reasons:
                lines.append(("Storage", "Use a disk with at least 8 GiB for RetroBoot, plus room for systems."))
            if "read-only" in reasons:
                lines.append(("Storage", "Unlock the disk or connect a writable one."))
            lines.append(("Next", self.st.free_note or "Connect a disk, then choose Check Again."))
        if self.addresses is None:
            lines.append(("Network", "Checking…"))
        elif self.addresses:
            ws = self.wifi_state or {}
            ssid = ws.get("ssid") if ws.get("connected") else None
            lines.append(("Network", f"Connected to “{ssid}” ({self.addresses[0]})" if ssid
                          else f"Connected ({self.addresses[0]})"))
        else:
            lines.append(("Network", "Not connected (optional)"))
        if self.wifi:
            lines.append(("Wi-Fi", self.wifi["label"]))
        items = [ui.text("Checking this computer…" if self.st.disks is None else "This computer is ready."
                         if self.candidates() else "RetroBoot needs a disk to install on.", "emphasis")]
        items += [ui.text(f"{k}: {v}") for k, v in lines]
        swap = bool(self.app.settings.desired.get("input.swap_command_option"))
        items += [
            ui.popup("input.swap_command_option", "Command key:",
                     [("mac", "Mac-style (Win = Command)"), ("pc", "PC-style (Alt = Command)")],
                     "pc" if swap else "mac"),
            ui.text("In Mac OS, press Alt+Q to quit or Alt+S to save (Windows key = Option)." if swap else
                    "In Mac OS, press Windows+Q to quit or Windows+S to save (Alt = Option).", "small"),
        ]
        media = netconf.describe(self.st.media_network, self.st.media_network_error)
        if media:
            items.append(ui.text(media, "small"))
        buttons = [ui.btn("back", "Back"), ui.btn("rescan", "Check Again", disabled=self.st.disks is None)]
        buttons.append(ui.btn("wifi", "Wi-Fi…"))
        buttons.append(ui.btn("continue", "Continue", default=True, disabled=not self.candidates()))
        items.append(ui.buttons(*buttons))
        return ui.window(self.doc_id, "Hardware Check", items, width=520)

    async def change(self, id, value):
        if id == "input.swap_command_option":
            swap = value == "pc" if isinstance(value, str) else bool(value)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap}, origin="installer")
            await self.panel.refresh()

    async def action(self, id, values):
        if "input.swap_command_option" in values:
            val = values["input.swap_command_option"]
            swap = val == "pc" if isinstance(val, str) else bool(val)
            if swap != bool(self.app.settings.desired.get("input.swap_command_option")):
                await self.app.apply_engine.change_and_apply({"input.swap_command_option": swap}, origin="installer")
        if id == "back":
            await self.panel.show(Welcome(self.panel))
        elif id == "rescan" and self.st.disks is not None:
            self.scan.cancel()
            self.st.disks = None
            self.addresses = self.wifi_state = None
            await self.panel.refresh()
            self.scan = self.app.loop.create_task(self._load())
        elif id == "wifi":
            p = self.panel
            await p.show(WiFi(p, back=lambda: p.show(HardwareCheck(p))))
        elif id == "continue" and self.candidates():
            await self.panel.show(Destination(self.panel))


class Destination(IScreen):
    doc_id = "installer-destination"

    def __init__(self, panel):
        super().__init__(panel)
        cands = [d for d in (self.st.disks or []) if available(d)]
        # Preselect only an unambiguous single disk: with several candidates the user
        # chooses explicitly (on the first hardware tested, two identical 2 TB disks
        # were listed and the preselected one held data, not the Windows install).
        self.st.erase_confirmed = False
        self.selected = disk_key(self.st.target) if self.st.target in cands else \
            (disk_key(cands[0]) if len(cands) == 1 and not self.st.free_note else None)

    def doc(self):
        cands = [d for d in self.st.disks or [] if available(d)]
        rows = [ui.row(disk_key(d), d["model"], disk_detail(d, cands), "disk") for d in cands]
        pi = self.panel.board == "rpi"
        free = [d for d in cands if d.get("mode") == "free-space"]
        if any(d.get("usb_identity") for d in cands):
            note = ("Run from USB keeps systems and settings on this stick. Save Images stores downloads "
                    "for offline installation. Other disks require a separate install or update.")
        elif free:
            note = (f"“{free[0]['model']}” keeps the installer and uses only the free space after it"
                    + ("; any other disk you choose will be erased." if len(cands) > 1 else "."))
        elif any(d.get("retroboot") for d in cands) and not pi:
            note = "A disk that already has RetroBoot can be updated; any other disk you choose will be erased."
        else:
            note = "The disk you choose will be erased."
        prompt = "Choose where to install RetroBoot." if free else "Choose the disk to install RetroBoot on."
        if any(d.get("usb_identity") for d in cands):
            prompt = "Use this USB stick or install on another disk."
        items = [ui.text(prompt),
                 ui.lst("disk", rows, self.selected, rows=5), ui.text(note, "small")]
        if self.st.free_note:
            items.append(ui.text(self.st.free_note, "small"))
        items.append(ui.buttons(ui.btn("back", "Back"),
                                ui.btn("continue", "Continue", default=True, disabled=not self.selected)))
        return ui.window(self.doc_id, "Choose a Disk", items, width=500)

    async def change(self, id, value):
        if id == "disk":
            self.selected = value
            await self.panel.refresh()      # Continue is enabled by a selection

    async def action(self, id, values):
        if id == "back":
            await self.panel.show(HardwareCheck(self.panel))
        elif id == "continue":
            sel = values.get("disk") or self.selected
            disk = next((d for d in self.st.disks or [] if disk_key(d) == sel and available(d)), None)
            if disk:
                if self.st.target != disk:
                    self.st.picker = None
                self.st.target = disk
                if disk.get("retroboot") and self.panel.board != "rpi":
                    await self.panel.show(UpdateOrErase(self.panel))
                else:
                    await self.panel.show(EraseConfirm(self.panel))


class UpdateOrErase(IScreen):
    """A disk that already has RetroBoot: update it in place (Mac OS, documents and settings kept;
    ARCHITECTURE 13) or erase it."""
    doc_id = "installer-update-or-erase"

    def doc(self):
        d = self.st.target
        from .. import __version__
        return ui.window(self.doc_id, "RetroBoot Is Installed", [
            ui.text(f"“{d['model']}” already has RetroBoot.", "emphasis"),
            ui.text(f"Update it to RetroBoot {self.app.updates.release.get('version') or __version__}. Your systems, "
                    "your documents and your settings are kept, and the version it has now stays on the disk: "
                    "if the new one doesn't start, the computer goes back to it by itself."),
            ui.text("Or erase the disk and install RetroBoot from the beginning.", "small"),
            ui.buttons(ui.btn("back", "Back"), ui.btn("erase", "Erase and Install…"),
                       ui.btn("update", "Update", default=True)),
        ], width=520)

    async def action(self, id, values):
        p = self.panel
        if id == "back":
            await p.show(Destination(p))
        elif id == "erase":
            await p.show(EraseConfirm(p))
        elif id == "update":
            self.app.lifecycle.event("installer_update_chosen", target=self.st.target["path"],
                                     model=self.st.target["model"])
            await p.start_job(lambda: update_job(self.app, self.st), "Updating RetroBoot", self._after)

    async def _after(self, job: Job):
        p = self.panel
        if job.state == SUCCEEDED:
            await p.show(Updated(p))
        else:
            await p.message("stop", "RetroBoot wasn't updated.", job.message, then=lambda: p.show(Destination(p)))


def update_job(app, st: InstallerState) -> Job:
    """``python3 -m retroboot.update update-disk``: the installer's root into the disk's other slot,
    one trial at the next start.  Refuses disks it doesn't recognize; touches only that disk."""
    async def body(job: Job):
        import os
        import sys
        import retroboot
        target = st.target["path"]
        env = dict(os.environ, PYTHONPATH=str(Path(retroboot.__file__).resolve().parent.parent))
        argv = [sys.executable, "-m", "retroboot.update", "update-disk", "--target", target]
        app.lifecycle.event("installer_update_started", target=target)
        proc = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE, env=env)
        last = {}
        async for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            last = msg
            prog = msg.get("progress")
            job.update(float(prog) if isinstance(prog, (int, float)) else None,
                       str(msg.get("message") or "Updating…")[:120])
        err = (await proc.stderr.read()).decode("utf-8", "replace")
        rc = await proc.wait()
        if rc != 0 or last.get("phase") != "armed":
            (app.paths.logs / "update-disk.stderr.log").write_text(err[-20000:])
            app.lifecycle.event("installer_update_failed", rc=rc, code=last.get("code"))
            raise JobFailed(last.get("message") if last.get("phase") == "error" else "Writing to the disk failed.",
                            None, last.get("code") or "update_failed")
        app.lifecycle.event("installer_update_finished", target=target, slot=last.get("slot"),
                            converted_grub=last.get("converted_grub"))
        toram = app.paths.lib / "image" / "rb-live-toram"
        if Path("/run/retroboot/live/medium").is_dir() and toram.exists():
            job.update(0.99, "Finishing…")     # the disc can be removed before Restart
            await run_cmd([str(toram)], timeout=600)
        return {"target": target, "slot": last.get("slot")}
    return app.jobs.start("installer.update", body, resources=("install", "machines"))


class Updated(IScreen):
    doc_id = "installer-updated"

    def doc(self):
        return ui.alert(self.doc_id, "note", "RetroBoot is updated.",
                        f"Remove the {self.st.medium_name}, then click Restart. Your startup disk stays the same.",
                        ui.buttons(ui.btn("restart", "Restart", default=True)))

    async def action(self, id, values):
        if id == "restart":
            await self.app.supervisor.reboot_host("installer update finished")


class EraseConfirm(IScreen):
    doc_id = "installer-erase"

    def doc(self):
        d = self.st.target
        if d.get("usb_identity"):
            portable = d["mode"] == "portable"
            return ui.alert(self.doc_id, "note", f"{d['model']}?",
                            f"Use the space after the installer on “{d['device']}”. "
                            + ("This stick will start RetroBoot and save your files, settings and Wi-Fi profiles. "
                               if portable else "Save verified downloads for offline setup. The stick will still start the installer. ")
                            + "Your internal disk stays unchanged.",
                            ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("erase", "Choose Systems…")))
        if d.get("mode") == "free-space":
            return self.free_space_doc(d)
        holds = f" It contains: {d['contents']}." if d.get("contents") and d["contents"] != "Empty" else ""
        suffix = disk_serial(d, self.st.disks or [])
        which = f" (serial number ending {suffix})" if suffix else ""
        return ui.alert(self.doc_id, "caution", f"Erase “{d['model']}” ({ui.human_bytes(d['size_bytes'])})?",
                        f"Everything on this disk{which} will be permanently erased and replaced with "
                        f"RetroBoot.{holds} This cannot be undone.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("erase", "Erase and Continue")))

    def free_space_doc(self, d):
        """The installer's own card: only the space after the installer is used."""
        name, size = d.get("medium_name") or "card", ui.human_bytes(d["size_bytes"])
        if d.get("existing") == "RetroBoot":
            return ui.alert(self.doc_id, "caution", f"Replace RetroBoot on this {name}?",
                            f"The RetroBoot installed after the installer on this {name} will be "
                            f"permanently erased, with its systems, documents and settings, and installed again in the "
                            f"same {size}. The installer stays on the {name}. This cannot be undone.",
                            ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("erase", "Erase and Continue")))
        return ui.alert(self.doc_id, "caution", f"Install in the free space on this {name}?",
                        f"RetroBoot uses only the {size} of free space after the installer on this {name}. "
                        f"The installer stays on the {name} and nothing before it is changed. "
                        f"Afterwards the {name} starts RetroBoot; Recovery’s Start Installer… opens the installer "
                        "again.",
                        ui.buttons(ui.btn("cancel", "Cancel", default=True), ui.btn("erase", "Use Free Space")))

    async def action(self, id, values):
        if id == "cancel":
            self.st.erase_confirmed = False
            await self.panel.show(Destination(self.panel))
        elif id == "erase":
            self.st.erase_confirmed = True
            if self.st.target.get("usb_identity"):
                self.app.lifecycle.event("installer_usb_confirmed", mode=self.st.target["mode"])
            elif self.st.target.get("mode") == "free-space":
                self.app.lifecycle.event("installer_erase_confirmed", target=self.st.target["path"],
                                         model=self.st.target["model"], size_bytes=self.st.target["size_bytes"],
                                         mode="free-space", existing=self.st.target.get("existing"))
            else:
                self.app.lifecycle.event("installer_erase_confirmed", target=self.st.target["path"],
                                         model=self.st.target["model"], size_bytes=self.st.target["size_bytes"])
            await self.panel.show(ChooseMacs(self.panel))


def _fitting_guest_sizes(mode) -> list[str]:
    """Return guest screen presets that fit inside the physical display ``mode`` ([w, h, hz])."""
    sizes = schema.guest_size_choices(None)     # no Mac chosen yet: 512 x 384 is a 68k Mac's
    if not mode or len(mode) < 2:
        return sizes
    mw, mh = int(mode[0]), int(mode[1])
    out = []
    for s in sizes:
        if s == "auto":
            out.append(s)
            continue
        try:
            gw, gh = (int(x) for x in s.split("x", 1))
        except ValueError:
            out.append(s)
            continue
        if gw <= mw and gh <= mh:
            out.append(s)
    return out or ["auto"]


class InstallSettings(TimeZone):
    """Keep the chosen city and picker intact while visiting optional settings."""

    def __init__(self, panel, picker):
        super().__init__(panel, back=lambda: panel.show(picker),
                         next_=lambda: panel.show(ReadyToInstall(panel, self)))

    def options(self):
        return (ui.btn("display", "Display…"), ui.btn("network", "Network…"))

    async def action(self, id, values):
        if id == "display":
            await self.panel.show(DisplayCheck(self.panel, self))
        elif id == "network":
            await self.panel.show(NetworkStep(self.panel, self))
        else:
            await super().action(id, values)


class DisplayCheck(IScreen):
    doc_id = "installer-display"

    def __init__(self, panel, previous=None):
        super().__init__(panel)
        self.previous = previous
        self.mode = self.app.settings.desired["display.host_mode"]
        self.size = self.app.settings.desired["display.guest_size"]

    def sync_from_settings(self) -> None:
        self.mode = self.app.settings.desired["display.host_mode"]
        self.size = self.app.settings.desired["display.guest_size"]

    def doc(self):
        d = self.app.presenter.display or {}
        mode = d.get("mode")
        modes = self.app.host_modes()
        mode_opts = [("auto", "Automatic")] + [(m, m.replace("x", " × ").replace("@", " @ ") + " Hz") for m in modes]
        cur_mode = self.mode if self.mode in dict(mode_opts) else "auto"
        fitting = _fitting_guest_sizes(mode)
        cur_size = self.size if self.size in fitting else "auto"
        return ui.window(self.doc_id, "Display", [
            ui.text("Is this screen sharp and fully visible?", "emphasis"),
            ui.text(f"Current mode: {mode[0]} × {mode[1]} at {mode[2]} Hz, scale {d.get('scale') or d.get('suggested_scale', 1)}×."
                    if mode else "The display mode could not be read."),
            ui.popup("display.host_mode", "Resolution:", mode_opts, cur_mode, disabled=not modes),
            ui.popup("display.guest_size", "Guest screen:", [(s, "Best for this display" if s == "auto" else
                                                            s.replace("x", " × ")) for s in fitting], cur_size),
            ui.buttons(ui.btn("back", "Back"), ui.btn("apply", "Try Resolution", disabled=not modes),
                       ui.btn("continue", "Done", default=True)),
        ], width=500)

    async def change(self, id, value):
        if id == "display.host_mode":
            self.mode = value
        elif id == "display.guest_size":
            self.size = value

    async def action(self, id, values):
        p = self.panel
        self.mode = values.get("display.host_mode", self.mode)
        self.size = values.get("display.guest_size", self.size)
        if id == "back":
            await p.show(self.previous)
        elif id == "apply" or (id == "continue" and self.mode != self.app.settings.desired["display.host_mode"]):
            try:
                res = await self.app.apply_engine.change_and_apply({"display.host_mode": self.mode}, origin="installer")
            except schema.ValidationError as exc:
                self.sync_from_settings()
                await p.message("caution", "That mode is not available.", "; ".join(exc.fields.values()),
                                then=lambda: p.show(self))
                return
            if res.get("confirm"):
                await p.show(KeepSetting(p, self))
        elif id == "continue":
            try:
                if self.size != self.app.settings.desired["display.guest_size"]:
                    await self.app.apply_engine.change_and_apply({"display.guest_size": self.size}, origin="installer")
            except schema.ValidationError as exc:
                await p.message("caution", "That size is not available.", " ".join(exc.fields.values()),
                                then=lambda: p.show(self))
                return
            await p.show(self.previous)


class NetworkStep(IScreen):
    doc_id = "installer-network"
    tick = 5.0
    pairing_visible = True

    def __init__(self, panel, previous=None):
        super().__init__(panel)
        self.previous = previous
        self.addresses: list[str] = []
        self.primary = None
        self.app.pairing.current_code()
        self.app.loop.create_task(self._load())

    async def _load(self):
        try:
            self.addresses = await self.app.network.all_addresses()
        except Exception:
            self.addresses = []
        try:
            self.primary = await self.app.network.primary_address()
        except Exception:
            self.primary = None
        if self.panel.screen is self:
            await self.panel.refresh()

    async def on_tick(self):
        await self._load()

    def doc(self):
        items = [ui.text("Network and web access (optional)", "emphasis"),
                 ui.text("Connect to download systems and updates. Installed systems also work offline. "
                         "To join Wi-Fi later, press Control-Alt-Delete and "
                         "open Network & Web Access.")]
        url = self.app.web.url_for(self.primary)
        if url:
            code, _ = self.app.pairing.current_code()
            fp_lines = ui.format_fingerprint(getattr(self.app.web, "fingerprint", None))
            info = [ui.text("To follow the installation from a phone or computer, open:"), ui.text(url, "emphasis"),
                    ui.text("Pairing code:"), ui.text(" ".join(code), "large")]
            if fp_lines:
                info.append(ui.text("Certificate SHA-256:", "small"))
                info += [ui.text(line, "small") for line in fp_lines]
            info.append(ui.text("Browsers paired now must pair again after the restart.", "small"))
            matrix = qr_matrix(url)
            items.append(ui.columns(ui.group("Web Access", info), ui.qr(matrix)) if matrix else ui.group("Web Access", info))
            if is_vm_nat_only(self.primary, self.addresses, getattr(getattr(self.app, "platform", None), "model", None)):
                items.append(ui.text(VM_NAT_NOTE, "small"))
        else:
            items.append(ui.text("Not connected to a network.", "small"))
        media = netconf.describe(self.st.media_network, self.st.media_network_error)
        if media:
            items.append(ui.text(media, "small"))
        items.append(ui.buttons(ui.btn("wifi", "Wi-Fi…") if self.st.has_wifi is not False else None,
                                ui.btn("back", "Done", default=True)))
        return ui.window(self.doc_id, "Network", items, width=560)

    async def action(self, id, values):
        p = self.panel
        if id == "back":
            await p.show(self.previous)
        elif id == "wifi":
            await p.show(WiFi(p, back=lambda: p.show(self)))


class ReadyToInstall(IScreen):
    doc_id = "installer-ready"

    def __init__(self, panel, previous=None):
        super().__init__(panel)
        self.previous = previous

    def doc(self):
        d = self.st.target
        downloads = [m["name"] for m in self.st.plan if m["choice"].kind == "catalog"]
        extra = [ui.text(f"{join_names(downloads)} {'is' if len(downloads) == 1 else 'are'} downloaded onto the "
                         "disk during the installation.", "small")] if downloads else None
        systems = "RetroBoot" if self.st.host_only else f"RetroBoot and {self.st.names()}"
        if d.get("usb_identity"):
            portable = d["mode"] == "portable"
            action = "Set Up USB" if portable else "Save Images"
            message = (f"{systems} will run from this stick. Leave it connected during use." if portable else
                       f"Save {self.st.names()} for offline installation. The installer stays on this stick.")
            return ui.alert(self.doc_id, "note", f"{action} on “{d['device']}”?",
                            message + " Other disks stay unchanged.",
                            ui.buttons(ui.btn("install", action), ui.btn("cancel", "Back", default=True)))
        if d.get("mode") == "free-space":
            name = d.get("medium_name") or "card"
            return ui.alert(self.doc_id, "caution", "Ready to install.",
                            f"{systems} will be installed in the free space after the "
                            f"installer on this {name} ({ui.human_bytes(d['size_bytes'])}). "
                            + ("The RetroBoot there now will be erased. " if d.get("existing") == "RetroBoot" else "")
                            + "The installer is kept.",
                            ui.buttons(ui.btn("install", "Install"), ui.btn("cancel", "Back", default=True)),
                            extra=extra)
        return ui.alert(self.doc_id, "caution", "Ready to install.",
                        f"{systems} will be installed on “{d['model']}” "
                        f"({disk_detail(d, self.st.disks or [])}). The disk will be erased now.",
                        ui.buttons(ui.btn("install", "Erase and Install"), ui.btn("cancel", "Back", default=True)),
                        extra=extra)

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await p.show(self.previous)
        elif id == "install" and self.st.erase_confirmed:
            title = "Saving Images" if self.st.target.get("mode") == "images" else "Installing RetroBoot"
            await run_install(p, lambda: install_job(self.app, self.st), title)


def join_names(names: list[str]) -> str:
    quoted = [f"“{n}”" for n in names]
    if len(quoted) <= 2:
        return " and ".join(quoted)
    return ", ".join(quoted[:-1]) + " and " + quoted[-1]


async def run_install(p: Panel, starter, title: str) -> None:
    """An install or download job in the installer's progress window (per-Mac lines), then
    Done, the download problem alert (Try Again / Skip) or the failure message."""
    from ..jobs import Busy
    try:
        job = starter()
    except Busy as exc:
        await p.message("caution", "RetroBoot is busy.", f"Wait for “{exc.job.kind}” to finish, then try again.")
        return
    screen = InstallProgress(p, job, title, lambda j: after_install(p, j))
    await p.show(screen)
    p.app.loop.create_task(p._watch(job, screen))


async def after_install(p: Panel, job: Job) -> None:
    st = p.st
    if job.state != SUCCEEDED:
        eid = (job.result or {}).get("evidence") if isinstance(job.result, dict) else None
        await p.message("stop", "The installation did not finish.",
                        f"{job.message}" + (f" Evidence {eid}." if eid else ""),
                        then=lambda: p.show(HardwareCheck(p)))
        return
    if failed_macs(st):
        await p.show(DownloadProblem(p))
        return
    await p.app.archives.release()      # USB disks read for archives
    await p.show(Done(p))


def failed_macs(st: InstallerState) -> list[dict]:
    return [m for m in st.plan if st.results.get(m["key"], {}).get("state") == "failed"]


STATUS_WORDS = {"waiting": "waiting", "copying": "copying…", "downloading": "downloading…",
                "unpacking": "unpacking…", "installed": "installed", "failed": "not installed", "skipped": "skipped"}


class InstallProgress(JobScreen):
    """The job progress window plus one line per Mac when there are several or any download."""
    doc_id = "installer-progress"
    guest_background_ok = False

    def __init__(self, panel, job: Job, title: str, then):
        super().__init__(panel, job, title, then, False)
        self.started = mono()

    def doc(self):
        j, st = self.job, self.panel.st
        elapsed = max(0, int(mono() - self.started))
        minutes, seconds = divmod(elapsed, 60)
        items = [ui.text(self.title, "emphasis"), ui.text(j.message or "Working…"), ui.progress(j.progress),
                 ui.text(f"Elapsed time {minutes}:{seconds:02d}. Keep the computer on until setup finishes.", "small")]
        if len(st.plan) > 1:
            for m in st.plan[:8]:
                r = st.results.get(m["key"]) or {}
                word = STATUS_WORDS.get(r.get("state", "waiting"), "")
                if st.target.get("mode") == "images" and word == "installed":
                    word = "saved"
                if r.get("state") == "downloading":
                    word = r.get("detail") or (
                        f"{int(round(r['fraction'] * 100))}%" if isinstance(r.get("fraction"), (int, float)) else word
                    )
                items.append(ui.text(f"{m['name']}: {word}", "small"))
        if st.download and not st.download.done():
            items.append(ui.buttons(ui.btn("stop", "Stop Download")))
        return ui.window(self.doc_id, "RetroBoot", items, width=500)

    async def action(self, id, values):
        # Never cancel the install job. Only the current network transfer is reversible.
        transfer = self.panel.st.download
        if id == "stop" and transfer and not transfer.done():
            transfer.cancel()


class DownloadProblem(IScreen):
    """A Mac to download (or a USB archive) did not install; the others did."""
    doc_id = "installer-download-problem"

    def doc(self):
        st = self.st
        failed = failed_macs(st)
        done = [m["name"] for m in st.plan if st.results.get(m["key"], {}).get("state") == "installed"]
        msg = (f"“{failed[0]['name']}” could not be installed." if len(failed) == 1
               else f"{len(failed)} systems could not be installed.")
        lines = [ui.text(f"{m['name']}: {st.results[m['key']].get('error') or 'It could not be installed.'}", "small")
                 for m in failed[:4]]
        detail = ("RetroBoot is installed" + (f" with {join_names(done)}" if done else "") +
                  ". Try again, or skip " + ("it" if len(failed) == 1 else "them") +
                  " and add " + ("it" if len(failed) == 1 else "them") + " later with Download a System.")
        if st.target.get("mode") == "images":
            msg = "Some images could not be saved."
            detail = "Try again to resume the download. Skip keeps the images already saved."
        return ui.alert(self.doc_id, "caution", msg, detail,
                        ui.buttons(ui.btn("wifi", "Wi-Fi…", align="left") if st.has_wifi is not False else None,
                                   ui.btn("skip", "Skip"),
                                   ui.btn("retry", "Try Again", default=True)), extra=lines, width=460)

    async def action(self, id, values):
        p = self.panel
        if id == "retry":
            self.app.lifecycle.event("installer_downloads_retry", macs=len(failed_macs(self.st)))
            await run_install(p, lambda: downloads_job(self.app, self.st), "Installing systems")
        elif id == "skip":
            self.app.lifecycle.event("installer_downloads_skipped", macs=len(failed_macs(self.st)))
            await run_install(p, lambda: downloads_job(self.app, self.st, skip=True), "Finishing")
        elif id == "wifi":
            await p.show(WiFi(p, back=lambda: p.show(DownloadProblem(p))))


def network_profiles(nm_dir: Path) -> list[Path]:
    """Stored NetworkManager keyfiles (regular files only) the installer carries over."""
    try:
        return sorted(p for p in Path(nm_dir).glob("*.nmconnection") if p.is_file() and not p.is_symlink())
    except OSError:
        return []


SEED_KEYS = ("display.host_mode", "display.pixel_scale", "display.guest_size", "display.scaling",
             "management.hostname", "audio.volume", "input.swap_command_option", "system.timezone", "catalog.urls")
SYSTEM_WEIGHT = 1536 * 1024 ** 2      # the system copy, in "bytes" of progress
INSTALLED_LAB_AUTH = "/var/lib/retroboot/config/lab-auth.env"   # RBDATA on the installed system


def install_job(app, st: InstallerState) -> Job:
    async def body(job: Job):
        if not (st.target and st.erase_confirmed and (st.plan or st.host_only)):
            raise JobFailed("The installation is not ready.", None, "not_ready")
        mode = st.target.get("mode")
        if mode == "images" and (not st.plan or any(m["choice"].kind != "catalog" for m in st.plan)):
            raise JobFailed("Choose images to download.", None, "not_ready")
        if mode in ("images", "portable"):
            # Finish the read-only scan before reopening this stick for writing.
            if st.picker and st.picker.loading and not st.picker.loading.done():
                await st.picker.loading
            await app.archives.release()
        job.update(0.0, "Checking the selected disk…")
        try:
            disks = await app.panel.list_disks()
        except Exception as exc:
            raise JobFailed("Could not check the disk. Reconnect it and try again.", None, "disk_check") from exc
        if st.target not in disks or not available(st.target):
            st.erase_confirmed = False
            raise JobFailed("The selected disk changed or was disconnected. Choose a disk again.", None, "disk_changed")
        st.results = {m["key"]: {"state": "waiting", "id": m["id"]} for m in st.plan}
        local = [m for m in st.plan if not m["choice"].remote]
        remote = [m for m in st.plan if m["choice"].remote]
        startup = next((m for m in st.plan if m["startup"]), next(iter(st.plan), None))
        seed = {"settings": {k: app.settings.applied[k] for k in SEED_KEYS}}
        if startup:
            seed["settings"]["machine.active"] = startup["id"]
        # A failed or interrupted first download must still offer every setup path.
        if not local or st.oobe_after_install:
            seed["oobe"] = True
            seed["timezone_confirmed"] = True
        seed_path = app.paths.run / "install-seed.json"
        atomic_write_json(seed_path, seed)
        tool = app.paths.installer_dir / "install-to-disk"
        argv = [str(tool), "--target", st.target["path"]] + target_args(app.panel, st)
        st.medium = None
        for m in local:
            argv += ["--machine-dir", str(m["choice"].path)]
        argv += ["--seed", str(seed_path), "--hostname", app.settings.applied["management.hostname"]]
        # Wi-Fi joined during installation (on screen or from the media's network.conf)
        # goes to the installed system's data partition; it joins at first start.
        profiles = network_profiles(app.network.nm_dir)
        if profiles and mode != "images":
            argv += ["--network-profiles", str(app.network.nm_dir)]
        # A Bluetooth keyboard or mouse paired during installation (the setup assistant pairs
        # one when no keyboard is attached) keeps working on the installed system.
        from ..bluetooth import stored_pairings
        bt_pairings = stored_pairings(app.paths.bluetooth_storage)
        if bt_pairings and mode != "images":
            argv += ["--bluetooth", str(app.paths.bluetooth_storage)]
        local_w = sum(m["choice"].size or 0 for m in local)
        remote_w = sum(_weight(m) for m in remote)
        share = (SYSTEM_WEIGHT + local_w) / (SYSTEM_WEIGHT + local_w + remote_w)
        if mode in ("images", "portable") and remote:
            share = 0.05
        extra = {"board": "rpi", "mode": st.target.get("mode", "disk")} if app.panel.board == "rpi" else {}
        app.lifecycle.event("install_started", target=st.target["path"], model=st.target["model"],
                            size_bytes=st.target["size_bytes"], machines=len(st.plan), embedded=len(local),
                            downloads=len(remote), startup=startup["id"] if startup else None, network_profiles=len(profiles),
                            bluetooth_pairings=bt_pairings, **extra)
        by_dir = {str(m["choice"].path): m for m in local}

        def on_line(msg: dict) -> None:
            if msg.get("medium") in ("released", "kept", "in-use"):
                st.medium = msg["medium"]
            m = by_dir.get(msg.get("machine_dir"))
            if m is None:
                return
            if isinstance(msg.get("machine_id"), str):
                st.results[m["key"]] = {"state": "installed", "id": msg["machine_id"]}
            else:
                st.results[m["key"]]["state"] = "copying"

        rc, last_phase, err_lines = await _run_tool(app, argv, job, 0.0, share, on_line)
        if rc != 0:
            (app.paths.logs / "install-to-disk.stderr.log").write_text("\n".join(err_lines) + "\n")
            eid = await app.diagnostics.capture_evidence("install_failed", f"install-to-disk exited {rc}",
                                                         {"phase": last_phase, "stderr_tail": err_lines[-20:]})
            app.lifecycle.event("install_failed", rc=rc, phase=last_phase, evidence=eid)
            raise JobFailed("Writing to the disk failed.", {"evidence": eid, "rc": rc}, "install_failed")
        for m in local:     # an install-to-disk without per-machine lines (older contract)
            if st.results[m["key"]]["state"] != "installed":
                st.results[m["key"]] = {"state": "installed", "id": m["id"]}
        if mode == "portable" or remote or st.remember_auth is not None or _has_staged_roms(app):
            await target_pass(app, st, job, share, 1.0)
        result = install_summary(st)
        if app.panel.board == "rpi":
            app.lifecycle.event("install_finished", target=st.target["path"], installed=len(result["installed"]),
                                failed=len(result["failed"]), medium=st.medium)
        else:
            app.lifecycle.event("install_finished", target=st.target["path"], installed=len(result["installed"]),
                                failed=len(result["failed"]))
        return result
    return app.jobs.start("installer.install", body, resources=("install", "machines"))


def downloads_job(app, st: InstallerState, skip: bool = False) -> Job:
    """Try Again (or Skip) for the Macs whose download or unpacking failed."""
    async def body(job: Job):
        await target_pass(app, st, job, 0.0, 1.0, skip=skip)
        return install_summary(st)
    return app.jobs.start("installer.downloads", body, resources=("install", "machines"))


def install_summary(st: InstallerState) -> dict:
    res = st.results
    return {"target": st.target["path"],
            "installed": [res[m["key"]]["id"] for m in st.plan if res.get(m["key"], {}).get("state") == "installed"],
            "failed": [m["id"] for m in st.plan if res.get(m["key"], {}).get("state") == "failed"],
            "skipped": [m["id"] for m in st.plan if res.get(m["key"], {}).get("state") == "skipped"]}


def _weight(m: dict) -> int:
    c = m["choice"]
    return (c.download or 0) + (c.size or 0)


async def _run_tool(app, argv: list[str], job: Job, lo: float, hi: float, on_line=None):
    """install-to-disk with its JSON progress lines mapped to lo..hi of the job."""
    proc = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    err_lines: list[str] = []

    async def read_err():
        async for line in proc.stderr:
            err_lines.append(line.decode("utf-8", "replace").rstrip())
            del err_lines[:-200]

    et = asyncio.get_running_loop().create_task(read_err())
    last_phase = None
    async for raw in proc.stdout:
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        prog = msg.get("progress")
        job.update(lo + (hi - lo) * float(prog) if isinstance(prog, (int, float)) else None,
                   str(msg.get("message") or msg.get("phase") or "Installing…")[:120])
        if on_line:
            on_line(msg)
        if msg.get("phase") != last_phase:
            last_phase = msg.get("phase")
            app.lifecycle.event("install_phase", phase=last_phase, progress=prog)
    rc = await proc.wait()
    await et
    return rc, last_phase, err_lines


async def target_pass(app, st: InstallerState, job: Job, lo: float, hi: float, skip: bool = False) -> None:
    """Open the new disk's RBDATA (install-to-disk --mount-data), download and unpack every
    Mac still to install straight onto it (one failure never stops the others), or with
    ``skip`` drop them and their partial downloads; then keep the sign-in if asked, point
    the seed's startup Mac at an installed one, and close the disk again."""
    tool = str(app.paths.installer_dir / "install-to-disk")
    target = st.target["path"]
    mnt = app.paths.run / "install-target"
    pending = [m for m in st.plan if m["choice"].remote and
               st.results.get(m["key"], {}).get("state") not in ("installed", "skipped")]
    job.update(lo, "Opening the new disk…")
    extra = target_args(app.panel, st)
    mode = st.target.get("mode")
    if mode == "portable" and network_profiles(app.network.nm_dir):
        extra += ["--network-profiles", str(app.network.nm_dir)]
    rc, last_phase, err = await _run_tool(app, [tool, "--target", target, *extra, "--mount-data", str(mnt)], job,
                                          lo, lo)
    if rc != 0:
        if mode in ("portable", "images"):
            raise JobFailed("Could not open the USB storage. Keep the stick connected.", None, "usb_open")
        # RetroBoot and the Macs from the disc are installed; only these Macs are missing
        # (Try Again opens the disk again; Skip finishes without them: the installed hostd
        # starts the first installed Mac when the seed names a missing one).
        app.lifecycle.event("install_target_open_failed", rc=rc)
        (app.paths.logs / "install-to-disk.stderr.log").write_text("\n".join(err) + "\n")
        for m in pending:
            st.results[m["key"]] = {"state": "skipped" if skip else "failed", "id": m["id"],
                                    "error": "The new disk could not be opened to add this system.", "code": "target"}
        job.update(hi, "The new disk could not be opened.")
        return
    try:
        if skip:
            for m in pending:
                st.results[m["key"]] = {"state": "skipped", "id": m["id"]}
                _drop_download(mnt, m["choice"])
        else:
            total = sum(_weight(m) for m in pending) or 1
            done = 0
            for m in pending:
                w = _weight(m)

                def progress(f, message, base=done, w=w):
                    job.update(lo + (hi - lo) * min(1.0, (base + (f or 0.0) * w) / total), message[:120])
                c = m["choice"]
                try:
                    mid = await install_remote(app, st, m, mnt, progress)
                    st.results[m["key"]] = {"state": "installed", "id": mid}
                except ImportError_ as exc:
                    st.results[m["key"]] = {"state": "failed", "id": m["id"], "error": exc.message, "code": exc.code}
                except JobFailed as exc:
                    st.results[m["key"]] = {"state": "failed", "id": m["id"], "error": exc.message, "code": exc.code}
                except Exception as exc:  # noqa: BLE001 -- the other Macs still install
                    log.exception("installing %s failed", m["id"])
                    st.results[m["key"]] = {"state": "failed", "id": m["id"],
                                            "error": f"Unexpected error ({type(exc).__name__}).", "code": "internal"}
                r = st.results[m["key"]]
                app.lifecycle.event("installer_mac", machine=r["id"], source=c.source, kind=c.kind, state=r["state"],
                                    code=r.get("code"))
                done += w
        if mode == "images":
            job.update(hi, "Finished saving images.")
            return
        auth = st.remember_auth
        if auth is not None:
            write_lab_auth(mnt, auth)
            app.lifecycle.event("installer_lab_auth_kept")
        _copy_staged_roms(app, mnt)
        finalize_seed(mnt, st)
        if mode == "portable" and not failed_macs(st):
            import uuid
            atomic_write_bytes(mnt / ".rb-machine-id", (uuid.uuid4().hex + "\n").encode())
            atomic_write_bytes(mnt / ".rb-start", b"1\n")
    finally:
        rc, _, err = await _run_tool(app, [tool, "--target", target, *extra, "--unmount-data", str(mnt)], job, hi, hi)
        if rc != 0:
            if mode in ("portable", "images"):
                raise JobFailed("Could not close USB storage. Shut down before removing the stick.", None, "usb_close")
            log.warning("closing the new disk failed: %s", (err or [""])[-1][:200])
    job.update(hi, "Installation finished." if not failed_macs(st) else "Some systems could not be installed.")


async def install_remote(app, st: InstallerState, m: dict, data: Path, progress) -> str:
    """One Mac from a catalog (downloaded to data/downloads, verified, unpacked, the archive
    removed) or an archive file (its sidecar SHA-256 checked) into data/machines."""
    c = m["choice"]
    res = st.results[m["key"]]
    machines = data / "machines"
    if c.kind == "catalog":
        res["state"] = "downloading"
        client = CatalogClient(c.catalog_url, data / "downloads", ca_file=app.cfg.catalog_ca_file, auth=c.auth)
        # The picker confirms the Windows notice for this selection before
        # installing. Saving archives alone never installs firmware.
        if st.target.get("mode") != "images" and c.entry.get("machineFamily") == "windowsPC":
            from .. import roms, winpc
            from ..machines import MachineError
            try:
                await winpc.install_pc_bios(roms.RomManager(data / "roms"), c.entry, c.catalog_url,
                                            accepted=m.get("windows_accepted") is True)
            except (roms.RomError, MachineError) as exc:
                raise ImportError_(str(exc), "rom_download_failed") from exc

        def dl_progress(f, message):
            res["fraction"] = f
            status = ui.format_download_status(f, message)
            res["detail"] = status
            progress((f or 0.0) * (1.0 if st.target.get("mode") == "images" else 0.7), f"{c.name}\n{status}")
        progress(0.0, f"Connecting to download {c.name}…")
        st.download = asyncio.create_task(client.download(c.entry, dl_progress))
        try:
            archive = await st.download
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise ImportError_("Download stopped. Choose Try Again to resume.", "stopped") from None
        finally:
            st.download = None
        res["state"] = "unpacking"
        dl = download_of(c.entry)
        if st.target.get("mode") == "images":
            images = data / "images"
            images.mkdir(exist_ok=True)
            name = re.sub(r"[^\w .()+-]", "_", c.name).strip(". ")[:48] or "System"
            filename = f"{name}-{dl['sha256'][:12]}.tar.gz"
            atomic_write_bytes(images / (filename + ".sha256"), (dl["sha256"] + "\n").encode())
            archive.replace(images / filename)
            return m["id"]
        source = {"type": "catalog", "template_id": c.entry["id"], "archive_sha256": dl["sha256"],
                  "archive_format": dl["format"], "catalog_url": c.catalog_url,
                  "catalog": c.source, "via": "installer"}
        limits = ExtractLimits(c.entry["installedBytes"], c.entry.get("requiredStorageBytes"))
        def unpack_progress(f, msg, scale_base=0.7, scale_span=0.3):
            detail = " ".join(str(msg or "").split())
            for pfx in ("Installing disk.img…", "Installing disk.img..."):
                if detail.startswith(pfx):
                    detail = detail[len(pfx):].strip()
                    break
            text = f"Unpacking {c.name}… {detail}" if detail and not detail.startswith("Installing ") else f"Unpacking {c.name}…"
            progress(scale_base + (f or 0.0) * scale_span, text)

        mid = await install_machine(archive, None, c.name, c.entry.get("osVersion"), source, limits,
                                    lambda f, msg: unpack_progress(f, msg, 0.7, 0.3),
                                    machines_dir=machines, machine_id=m["id"],
                                    prepare_disk=catalog_disk_defaults(app, source),
                                    expected_guest_os=c.entry.get("guestOS"), os_build=c.entry.get("osBuild"))
        archive.unlink(missing_ok=True)     # verified and unpacked: the space goes back to the Macs
        if m.get("family") or m.get("settings"):
            _apply_installed_g5_meta(machines / mid, m.get("family"), m.get("settings"))
        return mid
    res["state"] = "unpacking"
    if st.target.get("mode") == "portable" and c.origin == "usb:RBUSB":
        # The read-only archive mount was released before opening this same partition for writing.
        c.path = data / "images" / c.path.name
    if c.sha256:
        progress(0.0, f"Checking {c.name}…")
        from ..catalog import _sha256
        if await asyncio.to_thread(_sha256, c.path) != c.sha256:
            raise ImportError_("The archive did not pass its integrity check.", "integrity")
    source = {"type": (c.origin or "usb").split(":")[0], "archive_name": c.path.name, "archive_sha256": c.sha256,
              "via": "installer"}

    def usb_unpack_progress(f, msg):
        detail = " ".join(str(msg or "").split())
        for pfx in ("Installing disk.img…", "Installing disk.img..."):
            if detail.startswith(pfx):
                detail = detail[len(pfx):].strip()
                break
        text = f"Unpacking {c.name}… {detail}" if detail and not detail.startswith("Installing ") else f"Unpacking {c.name}…"
        progress(f or 0.0, text)

    return await install_machine(c.path, None, c.name, None, source, ExtractLimits(None, None),
                                 usb_unpack_progress,
                                 prepare_disk=catalog_disk_defaults(app, source),
                                 machines_dir=machines, machine_id=m["id"])


def _drop_download(data: Path, c) -> None:
    """A skipped Mac's partial or verified download on the new disk."""
    if c.kind != "catalog" or not c.sha256:
        return
    for suffix in (".part", ".tar.gz"):
        try:
            (data / "downloads" / f"{c.sha256}{suffix}").unlink()
        except FileNotFoundError:
            pass


def _has_staged_roms(app) -> bool:
    roms_dir = getattr(app.paths, "roms_dir", None) or getattr(app.paths, "rom_store", None)
    try:
        return bool(roms_dir and Path(roms_dir).is_dir() and any(Path(roms_dir).iterdir()))
    except OSError:
        return False


def _copy_staged_roms(app, data: Path) -> None:
    import shutil
    roms_dir = getattr(app.paths, "roms_dir", None) or getattr(app.paths, "rom_store", None)
    if not roms_dir or not Path(roms_dir).is_dir():
        return
    dst = data / "roms"
    dst.mkdir(parents=True, exist_ok=True)
    for src in Path(roms_dir).iterdir():
        if src.is_file() and not src.is_symlink():
            shutil.copy2(src, dst / src.name)


def _apply_installed_g5_meta(mdir: Path, family: str | None, settings: dict | None) -> None:
    meta_path = mdir / "machine.json"
    if not meta_path.is_file():
        return
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(meta, dict):
        return
    if family == "powermac-g5":
        meta["family"] = "powermac-g5"
        meta["schema_version"] = 4
    if isinstance(settings, dict) and settings:
        cur = dict(meta.get("settings") or {})
        cur.update(settings)
        meta["settings"] = cur
    atomic_write_json(meta_path, meta)


def finalize_seed(data: Path, st: InstallerState) -> None:
    """machine.active: the chosen startup Mac when it is installed, else the first installed."""
    path = data / "config" / "install-seed.json"
    try:
        seed = json.loads(path.read_text())
        if not isinstance(seed, dict) or not isinstance(seed.get("settings"), dict):
            raise ValueError
    except (OSError, ValueError):
        seed = {"settings": {}}
    res = st.results
    installed = [m for m in st.plan if res.get(m["key"], {}).get("state") == "installed"]
    start = next((m for m in installed if m["startup"]), installed[0] if installed else None)
    if start:
        seed.pop("oobe", None)
        seed.pop("timezone_confirmed", None)
        seed["settings"]["machine.active"] = res[start["key"]]["id"]
    else:
        seed["settings"].pop("machine.active", None)
        seed["oobe"] = True
    atomic_write_json(path, seed)


def write_lab_auth(data: Path, auth: labauth.LabAuth) -> None:
    """"Remember on this computer": the 0600 lab-auth file on the new disk's RBDATA and
    hostd.local.json naming it (the installed hostd's lab_http_auth_file)."""
    cfg = data / "config"
    labauth.write_env(cfg / "lab-auth.env", auth)
    local = cfg / "hostd.local.json"
    try:
        current = json.loads(local.read_text())
        if not isinstance(current, dict):
            current = {}
    except (OSError, ValueError):
        current = {}
    current["lab_http_auth_file"] = INSTALLED_LAB_AUTH
    atomic_write_json(local, current)


class Done(IScreen):
    doc_id = "installer-done"

    def doc(self):
        st = self.st
        res = st.results
        missing = [m["name"] for m in st.plan if res.get(m["key"], {}).get("state") in ("skipped", "failed")]
        installed = [m for m in st.plan if res.get(m["key"], {}).get("state") == "installed"]
        detail = f"Remove the {st.medium_name}, then choose Restart."
        button = ui.btn("restart", "Restart", default=True)
        extra = []
        mode = (st.target or {}).get("mode")
        if mode == "images":
            n = len(installed)
            return ui.alert(self.doc_id, "note", f"{n} image{'s' if n != 1 else ''} saved on this USB stick.",
                            "Start the installer again and choose the saved images under USB disk. "
                            "You can also set up Run from USB.",
                            ui.buttons(ui.btn("shutdown", "Shut Down"), ui.btn("restart", "Restart", default=True)))
        if mode == "portable":
            detail = ("Leave this USB stick connected and choose Restart. To open the installer again, "
                      "hold Shift when the checkerboard appears. Shut down before removing the stick.")
        elif self.panel.board == "rpi":
            detail, button, extra = self.pi_finish()
        if installed and self.panel.board != "rpi":
            first = next((m for m in installed if m["startup"]), installed[0])
            extra.append(ui.text(f"After restart, {first['name']} starts automatically.", "small"))
        if missing and installed:
            extra.append(ui.text(f"{join_names(missing)} {'was' if len(missing) == 1 else 'were'} not installed. "
                                 "You can add systems later with Download a System (Control-Alt-Delete).", "small"))
        elif missing or st.host_only:
            extra.append(ui.text("Choose a system when RetroBoot starts.", "small"))
        return ui.alert(self.doc_id, "note", "RetroBoot is installed.", detail, ui.buttons(button), extra=extra)

    def pi_finish(self):
        """Raspberry Pi: the card stays (free space), comes out before Restart, or after a
        Shut Down when the installer could not be copied into memory; a USB disk starts
        only when the bootloader's boot order reaches it."""
        st, t = self.st, self.st.target or {}
        medium = st.medium_name
        if t.get("mode") == "free-space":
            name = t.get("medium_name") or "card"
            return (f"Click Restart to start RetroBoot from this {name}. The installer stays on it: "
                    "RetroBoot Recovery’s Start Installer… opens it again.",
                    ui.btn("restart", "Restart", default=True), [])
        extra = []
        if not t.get("path", "").startswith("/dev/mmcblk"):
            extra.append(ui.text("The Raspberry Pi starts from this disk when its boot order includes it and no "
                                 "SD card that starts is inserted first (Raspberry Pi 4: SD card, then USB, by "
                                 "default). RetroBoot doesn’t change the boot order; rpi-eeprom-config sets it.",
                                 "small"))
        if st.medium == "in-use":
            return (f"Click Shut Down, remove the {medium}, then start the Raspberry Pi again.",
                    ui.btn("shutdown", "Shut Down", default=True), extra)
        return f"Remove the {medium}, then click Restart.", ui.btn("restart", "Restart", default=True), extra

    async def action(self, id, values):
        if id == "restart":
            await self.app.supervisor.reboot_host("installer finished")
        elif id == "shutdown":
            await self.app.supervisor.poweroff("installer finished")
