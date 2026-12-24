"""hostd entry point: ``python3 -m retroboot.hostd [--installer] [--dev] [--root DIR]``.

Installer mode: ``--installer``, ``RETROBOOT_MODE=installer`` or the kernel
command line ``retroboot.mode=installer`` (the installer ISO's GRUB entry).

Wires the settings service, presenter client, supervisor, panel, web server,
network adapter, machines/catalog/checkpoints and diagnostics, and exposes the
typed job helpers shared by the local panel and the web API.
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import os
import re
import shlex
import shutil
import signal
import sys
import time
from pathlib import Path

from .guest_words import boot_events, guest_name, startup_machine
from . import __version__, audio, schema
from .guestprep import UNAVAILABLE, GuestPrep, catalog_disk_defaults
from .airport import AirPort, prep_options as airport_prep_options
from .apply import ApplyEngine
from .battery import Battery, host_has_battery
from .bluetooth import Bluetooth, BluetoothError
from .keys import FunctionKeys
from .catalog import ArchiveSources, CatalogClient, ExtractLimits, ImportError_, download_of, install_machine
from .checkpoints import CheckpointError, Checkpoints
from .config import Config
from .cpulimit import CpuLimiter
from .diagnostics import Diagnostics
from .guestrun import make_runner
from .jobs import Job, JobFailed, JobManager
from .laptop import Laptop
from .lifecycle import LifecycleLog
from .machines import (COMPACT_68K, EXTRA_DISK_EXTENSIONS, EXTRA_DISK_NAME_RE, FAMILIES, FAMILY_CHOICES,
                       MAX_EXTRA_DISKS, OLDWORLD_PPC, PIPPIN, POWERMAC, POWERMAC_G5, QUADRA800,
                       QUADRA_BLANK_DEFAULT_GB, QUADRA_BLANK_NOTE, WINPC, ExtraDiskError, MachineError,
                       MachineRegistry, PackageCache, blank_sizes_gb, default_machine_settings, disk_format,
                       validate_extra_disks, validate_machine_settings)
from . import compact68k, g5, g5_graphics, oldworld, pippin, pippin_catalog, pointer, quadra, roms, winpc
from .display import secondary_output, supports_extension
from .media import MediaError, MediaLibrary
from .network import AudioMixer, NetworkAdapter, NetworkError
from .optical import OpticalDrives
from .presenter import PresenterClient
from .security import PairingService
from .settings import SettingsService, SettingsStore
from .startup import StartupProgress
from .supervisor import Supervisor
from .update.manager import UpdateManager
from .util import Redactor, atomic_write_json, mono, read_json, wall

log = logging.getLogger("retroboot.hostd")


class RedactingFilter(logging.Filter):
    def __init__(self, redactor: Redactor):
        super().__init__()
        self.redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        record.msg = self.redactor(msg)
        record.args = ()
        return True


class _Deferred:
    """Builds the real object on first attribute access and then stands in for it."""

    def __init__(self, factory):
        object.__setattr__(self, "_factory", factory)
        object.__setattr__(self, "_obj", None)

    def _get(self):
        obj = object.__getattribute__(self, "_obj")
        if obj is None:
            obj = object.__getattribute__(self, "_factory")()
            object.__setattr__(self, "_obj", obj)
        return obj

    def __getattr__(self, name):
        return getattr(self._get(), name)

    def __setattr__(self, name, value):
        setattr(self._get(), name, value)


class Hostd:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.paths = cfg.paths
        self.mode = cfg.mode
        self.paths.ensure()
        # The board (Raspberry Pi or PC) before anything that depends on it: on a slow
        # board the startup/shutdown deadlines still at their defaults are stretched.
        from . import platform as hostplatform
        self.platform = hostplatform.detect(cfg.device_tree, Path(cfg.sysfs_path) / "class" / "dmi" / "id",
                                            cfg.proc_path)
        self.platform = hostplatform.image_profile(self.platform, self.paths.lib / "rpi-profile.json")
        self.platform_scaled = hostplatform.scale_timeouts(cfg, self.platform)
        # A Pi's or Gemini's power supply and temperature (Diagnostics, status host.throttled): None on PCs.
        self.health = hostplatform.health_for(self.platform, cfg.sysfs_path)
        from .rpidisplay import PiDisplay
        self.rpi_display = PiDisplay(self)
        self._health_task: asyncio.Task | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lifecycle = LifecycleLog(self.paths.lifecycle_log)
        self.redactor = Redactor()
        image_defaults = None
        if self.paths.defaults_json.is_file():
            try:
                image_defaults = read_json(self.paths.defaults_json, 65536)
            except (OSError, ValueError):
                log.error("image defaults unreadable; using schema defaults")
        if self.platform.setting_defaults:
            # The board's own defaults (Gemini PDA: Alt is Command), below the image's.
            image_defaults = {**self.platform.setting_defaults, **(image_defaults or {})}
        self.store = SettingsStore(self.paths.settings, self.paths.state / "known-good.json", image_defaults)
        self.settings = SettingsService(self.store)
        self.machines = MachineRegistry(self.paths)
        self.package = PackageCache(self.paths.qemu_package, self.paths.ndrv_dir, self.paths.classicvirtio_dir)
        from .osx import PACKAGE_FILES as OSX_PACKAGE_FILES
        self.package_osx = PackageCache(self.paths.qemu_osx_package, files=OSX_PACKAGE_FILES)
        self.package_g5 = PackageCache(self.paths.qemu_g5_package, files=g5.PACKAGE_FILES)
        # 68k Macs (quadra.py): their own emulator package and the ROMs kept on RBDATA.
        self.package_m68k = PackageCache(self.paths.qemu_m68k_package, files=quadra.PACKAGE_FILES)
        self.roms = roms.RomManager(self.paths.rom_store)
        self.pippin_catalog = pippin_catalog.PippinCatalog(self.paths.pippin_games_dir, self.paths.downloads / "pippin")
        self.jobs = JobManager()
        self.presenter = PresenterClient(self.paths.presenter_sock)
        self.network = NetworkAdapter(enabled=cfg.allow_network_tools, hostname_cmd=cfg.hostname_cmd,
                                      nm_connections_dir=self.paths.nm_connections)
        self.mixer = AudioMixer(enabled=cfg.allow_network_tools)
        from .mdns import MdnsWatch
        from .util import run as run_cmd
        self.mdns = MdnsWatch(self, run_cmd, sysfs=Path(cfg.sysfs_path))   # the published .local name
        self.laptop = Laptop(self)          # backlight/volume keys, lid, battery policy
        from .speakers import SpeakerSwitch
        self.speakers = SpeakerSwitch(self)  # Gemini PDA: speakers or headphones only (the image's hook)
        self.battery = Battery(self)        # battery passthrough: power bridge to QEMU's PMU
        self.keys = FunctionKeys(self)      # brightness/volume/mute keys: Mac OS's buttons or the host
        self.bluetooth = Bluetooth(self)    # Bluetooth keyboards, mice and trackpads (BlueZ)
        self._bluetooth_task: asyncio.Task | None = None
        self.pairing = PairingService(self.paths.state)
        self.pairing.on_change.append(self._new_pairing_code)
        from . import labauth
        # RetroBoot downloads sign-in: hostd.json/hostd.local.json lab_http_auth_file (the installer
        # writes RBDATA/config/lab-auth.env and names it there).  The password only ever goes into
        # Authorization headers for URLs under its base; the redactor keeps it out of every text.
        self.lab_auth = labauth.load(cfg.lab_http_auth_file or (self.paths.data / "config" / "lab-auth.env"))
        if self.lab_auth is not None:
            self.redactor.add(self.lab_auth.secrets()[1])
        from .catalogs import RETROBOOT_CATALOG, Catalogs
        # The public RetroBoot Mac library on every board (D078, D085); the runtime filter
        # (catalogs.runnable) hides the Macs this computer can't start.  ClassicMac's
        # catalog stays available as an image server.
        catalog_url = cfg.catalog_url
        if catalog_url is None:
            catalog_url = RETROBOOT_CATALOG
        self.catalog = CatalogClient(catalog_url, self.paths.downloads, ca_file=cfg.catalog_ca_file,
                                     auth=self.lab_auth)
        self.catalogs = Catalogs(self)    # RetroBoot downloads (with a sign-in) and the Internet catalog
        self.archives = ArchiveSources(self.paths.media, self.paths.installer_dir / "embedded",
                                       enabled=cfg.allow_network_tools)
        self.checkpoints = Checkpoints(self.paths.checkpoints)
        self.guestprep = GuestPrep(self.paths.guestprep_lib)
        self.media = MediaLibrary(self.paths)   # media library: CD images, software to install
        # this computer's CD-ROM drives (a USB CD-ROM drive): discs for Mac OS, Start Up from CD
        self.optical = OpticalDrives(cfg.sysfs_path, getattr(cfg, "dev_path", "/dev"))
        from .platinum import PlatinumAssets
        self.platinum = PlatinumAssets(self.paths.platinum_assets, self.paths.platinum_lib,
                                       enabled=cfg.platinum_build, lifecycle=self.lifecycle)
        from . import formfactor
        self.hardware = formfactor.detect(Path(cfg.sysfs_path), cfg.form_factor,   # "the laptop" or not
                                          self.platform.profile.get("system_batteries", ()))
        # --- Modern Web Helper (retroboot/webproxy.py) ------------------------------
        from .webproxy import WebHelper
        self.webproxy = WebHelper(self)
        # --- AirPort hook (retroboot/airport) -------------------------------------
        self.airport = AirPort(self)
        self.win_share = None
        self._win_share_port: int | None = None
        from .graphics import Graphics
        self.graphics = Graphics(self)
        self.guestprep.options_provider = lambda: airport_prep_options(self.settings.applied,
                                                                       self.paths.qemu_package)
        # ---------------------------------------------------------------------------
        self.diagnostics = Diagnostics(cfg, self.redactor)
        self.runner = make_runner(cfg)
        self.cpulimit = CpuLimiter(cfg, lifecycle=self.lifecycle)
        from . import cpuplace
        self.cpuplace = cpuplace.from_app(self)   # QEMU's threads on the fast cores (Gemini PDA)
        self.supervisor = Supervisor(self)
        from .lidsleep import LidSleep
        from .lidpower import LidPower
        self.lidsleep = LidSleep(self)      # Host suspend and guest Sleep are separate actions.
        self.lidpower = LidPower(self)      # lid_low_power: slow clocks and keyboard poll meanwhile
        self.cpuplace.lid_hold = self.lidpower.hold
        self.startup = StartupProgress(self)   # the startup indicator's timing (4.4.1)
        if self.mode == "installer":
            from .panel.installer import InstallerPanel
            self.panel = InstallerPanel(self)
        else:
            from .panel.controller import Panel
            self.panel = Panel(self)
        self.apply_engine = ApplyEngine(self)
        from .orientation import Rotation
        self.rotation = Rotation(self)      # display.rotation: fixed, or "auto" with the tilt sensor
        from .remote import RemoteScreen
        self.remote = RemoteScreen(self)    # web Screen page: frame tap, remote input
        self.updates = UpdateManager(self)      # Software Update (A/B system slots)
        # The management web server is built on first use, normally by _start_services()
        # after QEMU has started: importing aiohttp and building the routes is about a
        # third of hostd's start-up imports (hostboot report).
        self.web = _Deferred(self._make_web)
        self.scene: dict = {}
        self.stopping = False
        self.powered_off = False
        self.started_mono = mono()
        self.extra_hosts: list[str] = []
        self._boot_task: asyncio.Task | None = None
        self._launch_ready = asyncio.Event()     # set by start() once a launch has what it needs
        self._services_task: asyncio.Task | None = None
        self.services_wait_s = 15.0
        self._wifi_available: bool | None = None
        self._wifi_task: asyncio.Task | None = None
        self._boot_network_task: asyncio.Task | None = None
        self._guessed_timezone: str | None = None
        self._tz_guess_task: asyncio.Task | None = None
        self.wifi_watch_s = (2.0, 90.0)          # period, how long to look for a late Wi-Fi driver
        self.guest_isolation: dict = {"loaded": None, "detail": "not checked yet"}
        self.corrupt_disk_recovery: dict | None = None
        self.last_printed_pdf: dict | None = None
        self._printed_pdf_seq = 0
        self._chime_seq = 0
        from .cups import CupsManager
        from .printer import PrintServer
        from .usbshare import UsbShare
        from .usbguest import GuestUSB
        self.cups = CupsManager()
        self.printer = PrintServer(
            self.paths.share,
            enabled=lambda: bool(self.settings.applied.get("printer.enabled", False)),
            on_printed=self._on_printed_pdf,
            cups=self.cups,
            target=lambda: str(self.settings.applied.get("printer.target", "pdf")),
            keep_pdf=lambda: bool(self.settings.applied.get("printer.keep_pdf", False)),
            raw_port=9100)
        self.usbshare = UsbShare(
            self.paths.share,
            enabled=lambda: bool(self.settings.applied.get("usb_share.enabled", True)),
            poll_s=5.0 if self.cfg.allow_network_tools else 0.0)
        self.guest_usb = GuestUSB(self)
        self.diagnostics.guest_shot = self.supervisor.guest_screenshot
        self.diagnostics.composed_shot = self.composed_screenshot
        self.diagnostics.status_provider = self.status
        self.diagnostics.guest_stuck = lambda: self.supervisor.qmp_ok is False
        self.diagnostics.last_guest_frame = lambda: self.supervisor.last_frame_png
        self._hook_chime_lifecycle()

    async def _watch_health(self, period_s: float = 15.0) -> None:
        """Raspberry Pi: sample the under-voltage alarm every period_s so a dip between
        two status reads is still reported "since start" (the hwmon driver clears the
        firmware's sticky bits every 2 s).  A few small sysfs reads."""
        while True:
            was = self.health.under_voltage_seen
            try:
                self.health.sample()
            except Exception:  # noqa: BLE001 -- never let this end hostd
                pass
            if self.health.under_voltage_seen and not was:
                self.lifecycle.event("under_voltage")
            await asyncio.sleep(period_s)

    async def _import_boot_network(self, wait_s: float = 120.0) -> dict | None:
        """Raspberry Pi: Wi-Fi settings on the FAT boot partition (``boot_network_conf``,
        ``/boot/firmware/retroboot/network.conf``, editable on any computer) become a
        stored profile, as the installer does with its media's file (netconf.py).  Once
        per file content (state/boot-network.json keeps its SHA-256, never the values).
        Waits up to wait_s for the Wi-Fi adapter (brcmfmac binds while hostd starts)."""
        from . import netconf
        import hashlib
        path = Path(self.cfg.boot_network_conf)
        marker = self.paths.state / "boot-network.json"
        if not self.network.enabled:
            return None
        try:
            net = await asyncio.to_thread(netconf.read_file, path, "boot")
            if net is None:
                return None
            if net.password:
                self.redactor.add(net.password)
            digest = hashlib.sha256(await asyncio.to_thread(path.read_bytes)).hexdigest()
            try:
                if read_json(marker, 4096).get("sha256") == digest:
                    return None          # this file was imported on an earlier start
            except (OSError, ValueError, AttributeError):
                pass
            deadline = mono() + wait_s
            while not await self.network.wifi_device():
                if mono() >= deadline:
                    raise NetworkError("No Wi-Fi hardware", "no_wifi")
                await asyncio.sleep(2.0)
            result = await netconf.import_network(self.network, net)
            from .util import atomic_write_json
            atomic_write_json(marker, {"sha256": digest, "imported": wall(), "connected": result["connected"]},
                              0o600)
            self.lifecycle.event("boot_network", imported=True, connected=result["connected"])
            return result
        except netconf.NetConfError as exc:
            self.lifecycle.event("boot_network_invalid", reason=str(exc))
        except NetworkError as exc:
            self.lifecycle.event("boot_network_failed", code=exc.code)
        except Exception as exc:  # noqa: BLE001 -- never disturb the start over this file
            log.warning("boot partition network settings: %s", type(exc).__name__)
        return None

    async def _detect_wifi(self) -> bool:
        """Wi-Fi hardware present: NetworkManager lists a Wi-Fi device, or the kernel has a
        radio NetworkManager hasn't picked up yet (hostd starts beside NetworkManager)."""
        try:
            return bool(await self.network.wifi_device()) or self.network.wifi_radio_registered()
        except Exception:
            return False

    async def _watch_wifi(self) -> None:
        """A Wi-Fi driver that binds after hostd started: the wifi capability follows, and an
        AirPort bridge that fell back to the RetroBoot network moves to the real Wi-Fi."""
        period, limit = self.wifi_watch_s
        deadline = mono() + limit
        while mono() < deadline:
            await asyncio.sleep(period)
            if await self._detect_wifi():
                self._wifi_available = True
                self.lifecycle.event("wifi_late", after_s=round(mono() - self.started_mono, 1))
                await self.airport.wifi_appeared()
                return

    async def ensure_guest_isolation(self, force: bool = False, *,
                                     smb_ports: tuple[int, ...] | None = None) -> bool | None:
        """Load the guest isolation table (retroboot/guestnet.py): always with ``force`` (hostd
        start, so a changed port or guest user takes effect), else only when it is missing.
        None when disabled (development) or nft is unavailable; never blocks a launch."""
        if not (self.cfg.guest_isolation and self.cfg.allow_network_tools) or os.geteuid() != 0:
            self.guest_isolation = {"loaded": None, "detail": "not managed here"}
            return None
        from . import guestnet
        active_smb = ((self._win_share_port,) if self._win_share_port else ()) if smb_ports is None else smb_ports
        try:
            loaded = False if force else await asyncio.to_thread(guestnet.present)
            detail = "loaded"
            if loaded is False:
                ok, detail = await asyncio.to_thread(guestnet.apply, str(self.paths.hostd_json), "nft",
                                                     str(self.paths.hostd_local_json),
                                                     smb_ports=active_smb)
                loaded = ok
                self.lifecycle.event("guest_isolation_applied", ok=ok, detail=detail[:200])
        except Exception as exc:                       # never let this stop Mac OS from starting
            loaded, detail = None, f"{type(exc).__name__}: {exc}"[:200]
        self.guest_isolation = {"loaded": loaded, "detail": detail}
        return loaded

    async def ensure_win_share(self, settings: dict | None = None) -> int | None:
        """Start the guest-isolated SMB1 share server strictly on loopback when needed."""
        from .win_share import WinShareServer
        s = settings or self.settings.applied
        share_name = s.get("share.volume_name") or "RETROBOOT"
        if self.win_share is not None and self.win_share.running and self.win_share.share_name == share_name:
            return self.win_share.port
        await self.stop_win_share()
        srv = WinShareServer(self.paths.share, share_name=share_name, bind_host="127.0.0.1", port=0)
        port = await srv.start()
        self.win_share = srv
        self._win_share_port = port
        await self.ensure_guest_isolation(force=True, smb_ports=(port,))
        return port

    async def stop_win_share(self) -> None:
        if self.win_share is not None:
            await self.win_share.stop()
            self.win_share = None
        if self._win_share_port is not None:
            self._win_share_port = None
            await self.ensure_guest_isolation(force=True, smb_ports=())

    def active_ui_theme(self) -> str:
        from .startup import active_ui_theme
        return active_ui_theme(self)

    def _new_pairing_code(self, code: str) -> None:
        self.redactor.add(code)
        self.lifecycle.event("pairing_code_issued")

    # -- presenter plumbing --------------------------------------------------------
    async def show_scene(self, scene: str, **kw) -> None:
        if scene == "guest":
            machine = self.supervisor.machine
            kw["classic_guest"] = machine is not None and not machine.osx and not getattr(machine, "winpc", False)
            flags = pointer.scene_input_flags(
                machine, usb_mouse=getattr(self.supervisor, "usb_mouse", None)
            )
            if flags.get("absolute_pointer") is False:
                kw["absolute_pointer"] = False      # allow relative motion while QEMU reports a relative mouse
            if flags.get("scroll_supported") is False:
                kw["scroll_supported"] = False
            if flags.get("ctrl_right_click"):
                kw["ctrl_right_click"] = True
        elif scene == "panel":
            # A stopped Mac may leave a different next-start Mac selected. Refresh
            # its neutral backdrop before displaying recovery or missing media.
            await self.startup.push_config()
        self.scene = {"scene": scene, **kw}
        self.lifecycle.event("scene", scene=scene, **kw)
        await self.presenter.try_request("set_scene", scene=scene, **kw)

    def is_pairing_visible(self) -> bool:
        """True when the local panel or installer is currently showing a pairing screen."""
        for attr in ("panel", "installer_panel"):
            p = getattr(self, attr, None)
            if p is None:
                continue
            fn = getattr(p, "is_pairing_visible", None)
            if callable(fn) and fn():
                return True
            if getattr(p, "visible", False) and getattr(getattr(p, "screen", None), "doc_id", None) in {
                    "network-web", "installer-network"}:
                return True
        return False

    def pairing_masked_png(self) -> bytes:
        from .remote.encode import pairing_masked_png
        mode = self.display_mode() or (800, 600)
        return pairing_masked_png(max(480, min(mode[0], 1280)), max(360, min(mode[1], 800)))

    async def composed_screenshot(self, dest: str) -> bool:
        if self.is_pairing_visible():
            out = Path(dest)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(self.pairing_masked_png())
            return True
        r = await self.presenter.try_request("screenshot", path=dest, what="composed", timeout=10)
        return r is not None and Path(dest).exists()

    async def _on_presenter_connect(self, hello: dict) -> None:
        self.lifecycle.event("presenter_connected", version=hello.get("version"), scene=hello.get("scene"),
                             display=(hello.get("display") or {}).get("mode"), connections=self.presenter.connections)
        self.rotation.on_presenter_display(hello.get("display"))
        await self.rotation.sync()
        await self.apply_engine.push_presenter()
        if self.mode == "normal":
            await self.startup.on_presenter_connect()
        if self.scene:
            await self.presenter.try_request("set_scene", **self.scene)
        await self.panel.repush()
        if hello.get("display"):
            # the display as it is now: the pushes above may have turned or re-moded it
            await self._on_display(self.presenter.display or hello["display"])

    async def _on_display(self, display: dict) -> None:
        self.lifecycle.event("presenter_display", mode=display.get("mode"), driver=display.get("driver"),
                             connector=display.get("connector"), scale=display.get("scale") or display.get("suggested_scale"),
                             pixel_scale=display.get("pixel_scale"), rotation=display.get("rotation"))
        # auto rotation follows the tilt sensor only while the built-in display is the main one
        self.rotation.on_presenter_display(display)
        await self.rotation.sync()
        await self.lidsleep.on_display()    # an external display with the lid closed: full speed
        shown = display.get("user_rotation_pending", display.get("user_rotation"))
        if display.get("device") and shown is not None and int(shown) != self.rotation.target():
            await self.apply_engine.push_display()
        elif display.get("device") and self.apply_engine.display_depends_on_mode() and \
                self.apply_engine.pushed_display is not None and \
                any(self.apply_engine.display_config().get(k) != self.apply_engine.pushed_display.get(k)
                    for k in ("pixel_scale", "guest_size")):
            # Recompute dependent targets (68k pixel sizes, OS X timings)
            # after hotplug, primary changes and late display discovery.
            await self.apply_engine.push_display()
        self._start_boot()

    def _on_presenter_event(self, msg: dict):
        ev = msg.get("event")
        if ev == "display":
            return self._on_display({k: v for k, v in msg.items() if k != "event"})
        if ev in ("ui_action", "ui_change"):
            return self.panel.on_event(msg)
        if ev == "host_key":
            return self.keys.on_host_key(str(msg.get("key") or ""), bool(msg.get("repeat")))
        if ev == "lid":
            return self.laptop.on_lid(bool(msg.get("open")))
        if self.mode == "installer":
            return None
        return self.supervisor.on_presenter_event(msg)

    def _start_boot(self) -> None:
        # Never once hostd is stopping: a display report arriving during shutdown() would
        # start a launch that nothing ends (shutdown, _finish).
        if self._boot_task is None and not self.stopping:
            self._boot_task = self.loop.create_task(self._boot())

    async def _boot(self) -> None:
        await self._launch_ready.wait()
        if self.mode == "installer":
            await self.panel.start()
            return
        notice = self.store.notice
        if notice:
            done = asyncio.Event()

            async def cont():
                done.set()
            await self.panel.show_settings_notice(notice, cont)
            await done.wait()
            self.panel.forget()
        await self.supervisor.boot()

    async def _presenter_fallback(self) -> None:
        await asyncio.sleep(self.cfg.presenter_fallback_start)
        if self._boot_task is None and self.mode == "normal" and self.cfg.presenter_fallback_start > 0:
            self.lifecycle.event("presenter_missing", waited_s=self.cfg.presenter_fallback_start)
            self._start_boot()

    # -- capabilities / validation ---------------------------------------------------
    def host_modes(self, *, second=False) -> list[str]:
        d = self.presenter.display or {}
        if second:
            d = secondary_output(d) or {}
        out = []
        for m in d.get("modes") or []:
            try:
                s = schema.format_host_mode(m)
            except (TypeError, ValueError):
                continue
            if s not in out:
                out.append(s)
        return out

    async def wait_for_sound(self, sys_root: Path = audio.SYSFS, poll_s: float = 0.1) -> float:
        """Before QEMU's sound device is chosen: wait while an HD Audio card is still
        being set up (audio.pending_sound) or alsactl is still initializing the cards
        (their output stages are set after it, audio.hda_output_stage), at most
        SOUND_WAIT_S over the whole hostd run and only in the first
        SOUND_WAIT_UNTIL_UPTIME_S after the kernel started, so a card whose driver
        never finishes costs one boot a few seconds and no later launch anything.
        Returns the seconds waited."""
        if not self.cfg.allow_network_tools:
            return 0.0
        start = time.monotonic()        # CLOCK_MONOTONIC: seconds since the kernel started
        spent = getattr(self, "_sound_wait_spent", 0.0)
        limit = min(audio.SOUND_WAIT_S - spent, audio.SOUND_WAIT_UNTIL_UPTIME_S - start)
        if limit <= 0:
            return 0.0
        pending = await asyncio.to_thread(audio.sound_setup_pending, sys_root)
        if not pending:
            return 0.0
        while pending and time.monotonic() - start < limit:
            await asyncio.sleep(poll_s)
            pending = await asyncio.to_thread(audio.sound_setup_pending, sys_root)
        waited = round(time.monotonic() - start, 2)
        self._sound_wait_spent = spent + waited    # one budget per hostd run, not per launch
        self.lifecycle.event("audio_wait", waited_s=waited, pending=pending)
        return waited

    async def choose_audio_output_when_ready(self) -> dict | None:
        await self.wait_for_sound()
        return await asyncio.to_thread(self.choose_audio_output)

    def _hook_chime_lifecycle(self) -> None:
        orig_event = self.lifecycle.event

        def hooked(_event: str, /, **fields):
            rec = orig_event(_event, **fields)
            if _event == "guest_start" and self.mode == "normal":
                if not getattr(self.supervisor, "chime_played", False):
                    mid = fields.get("machine")
                    m = self.machines.get(mid) if mid else self.supervisor.active_machine()
                    loop = self.loop
                    if loop is not None and not loop.is_closed():
                        loop.create_task(self.play_startup_chime(m))
            elif _event == "corrupt_disk_recovery":
                self.on_corrupt_disk_recovery(dict(fields))
            return rec

        self.lifecycle.event = hooked

    def _on_printed_pdf(self, info: dict) -> None:
        self._printed_pdf_seq += 1
        rec = {**info, "seq": self._printed_pdf_seq, "timestamp": wall()}
        self.last_printed_pdf = rec
        self.lifecycle.event("printed_pdf", **rec)

    def choose_audio_output(self, output_override: str | None = None) -> dict | None:
        """The host playback device for the guest (audio.py); None: ALSA default."""
        if not self.cfg.allow_network_tools:
            return None
        if self.cfg.audio_device:
            try:
                return audio.configured(self.cfg.audio_device)      # the device's own choice (hostd.json)
            except ValueError:
                log.warning("audio_device in the hostd configuration is not a usable ALSA name; ignored")
        selected = output_override if output_override is not None else self.settings.applied.get("audio.output", "auto")
        # A laptop showing Mac OS on its built-in screen plays through its own
        # speakers; HDMI audio wins only on desktops or with an external main display.
        display = self.presenter.display or {}
        outputs = display.get("outputs") or []
        laptop_main = (any(o.get("internal") for o in outputs)
                       and self.settings.applied.get("display.primary", "internal") == "internal")
        supports_out = "output" in inspect.signature(audio.choose).parameters
        extra = {"output": selected} if supports_out else {}
        try:
            if self.platform.is_gemini:
                # A USB sound card when one is plugged in, else the codec (speakers and jack;
                # the image routes it and switches the speaker amplifiers).
                out = audio.choose(prefer="gemini", **extra)
            elif self.platform.is_raspberry_pi:
                # The HDMI port Mac OS is shown on (primary first), then USB, then the Pi 4's jack.
                driving = [o["connector"] for o in sorted(outputs, key=lambda o: o.get("role") != "primary")
                           if o.get("connector")] if outputs else None
                out = audio.choose(prefer="pi", driving=driving, **extra)
                if out and out.get("vc4"):
                    out = dict(out, softvol=audio.vc4_softvol(out))   # the volume control, before the probe
            else:
                out = audio.choose(prefer="analog" if laptop_main else "hdmi", **extra)
                if out and out.get("asoc"):
                    ucm = audio.ucm_prepare(out)        # ASoC routing (once per card), before QEMU opens it
                    if ucm:
                        out = dict(out, ucm_device=ucm["device"], mixer=ucm["mixer"], warmed=ucm.get("warmed"))
                elif out:
                    stage = audio.hda_output_stage(out)     # HD Audio speakers/headphones or IEC958 on, each launch
                    if stage is not None:
                        out = dict(out, stage=stage)
            if out and out.get("needs_softvol") and hasattr(audio, "ensure_softvol"):
                sv = audio.ensure_softvol(out)
                out = dict(out, softvol=sv, mixer=audio.SOFTVOL_CONTROL if sv else out.get("mixer"))
            return out
        except Exception as exc:  # never block a launch on sound
            log.warning("audio output selection failed: %s", exc)
            return None

    def list_audio_outputs(self) -> list[dict]:
        active = self.settings.applied.get("audio.output", "auto")
        fn = getattr(audio, "list_outputs", None)
        if callable(fn):
            display = self.presenter.display or {}
            outputs = display.get("outputs") or []
            driving = [o["connector"] for o in outputs if o.get("connector")] if outputs else None
            try:
                return list(fn(driving=driving, active_output=active))
            except TypeError:
                return list(fn())
            except Exception as exc:
                log.debug("list_outputs failed: %s", exc)
        return [{"id": "auto", "kind": "auto", "label": "Automatic", "card_id": None,
                 "device": None, "alsa": None, "available": True, "active": active == "auto"}]

    async def sync_audio_output(self, output: str | None = None) -> bool:
        out = await asyncio.to_thread(self.choose_audio_output, output)
        pw_sink = (out or {}).get("pw_sink")
        kw = {"pw_sink": pw_sink} if pw_sink else {}
        await self.mixer.probe(out["card_id"] if out else None, (out or {}).get("mixer"),
                               detect_switch=True, **kw)
        if self.mixer.available:
            await self.apply_engine.push_volume()
            return True
        return bool(out)

    def _is_audio_muted(self) -> bool:
        vol = self.settings.applied.get("audio.volume", 70)
        return bool(getattr(self.laptop, "muted", False) or getattr(self.mixer, "muted", False) or int(vol if vol is not None else 70) <= 0)

    async def play_startup_chime(self, machine=None) -> bool:
        chime = self.settings.applied.get("audio.startup_chime", "auto")
        muted = self._is_audio_muted()
        if chime == "off" or muted:
            return False
        m = machine or self.supervisor.active_machine()
        sup_fn = getattr(self.supervisor, "play_startup_chime", None)
        if callable(sup_fn):
            res = sup_fn(m)
            return bool(await res if inspect.isawaitable(res) else res)
        fn = getattr(audio, "play_startup_chime", None)
        if not callable(fn):
            return False
        family = getattr(m, "family", POWERMAC) if m is not None else POWERMAC
        out = await asyncio.to_thread(self.choose_audio_output)
        return bool(await asyncio.to_thread(
            fn, family=family, chime_setting=chime, output=self.settings.applied.get("audio.output", "auto"),
            audio_out=out, volume=self.settings.applied.get("audio.volume", 70), muted=muted))

    async def test_sound(self, output: str | None = None) -> dict:
        target = output if output is not None else self.settings.desired.get("audio.output", "auto")
        muted = self._is_audio_muted()
        sup_fn = getattr(self.supervisor, "test_sound", None)
        if callable(sup_fn):
            res = sup_fn(target)
            out = await res if inspect.isawaitable(res) else res
        elif callable(getattr(audio, "test_sound", None)):
            chosen = await asyncio.to_thread(self.choose_audio_output, target)
            m = self.supervisor.active_machine()
            out = await asyncio.to_thread(
                audio.test_sound, target, audio_out=chosen,
                chime_setting=self.settings.applied.get("audio.startup_chime", "auto"),
                family=getattr(m, "family", POWERMAC) if m is not None else POWERMAC,
                volume=self.settings.applied.get("audio.volume", 70), muted=muted)
        else:
            out = {"ok": False, "output": target, "device": None, "player": None,
                   "error": "Audio test is not available."}
        self.lifecycle.event("audio_test", output=target, ok=bool(out.get("ok")), error=out.get("error"))
        return dict(out)

    def audio_capable(self) -> bool:
        snd = Path("/dev/snd")
        try:
            return snd.is_dir() and any(p.name.startswith("pcmC") for p in snd.iterdir())
        except OSError:
            return False

    async def sync_cpu_limit(self, reason: str = "setting", force_unlimited: bool = False) -> dict:
        sup = self.supervisor
        m = sup.machine or sup.active_machine()
        applied = self.settings.applied
        limit_pct = applied.get("machine.cpu_limit", 100)
        vcpus = 1
        if m is not None and getattr(m, "family", None) == POWERMAC_G5:
            try:
                vcpus = g5.effective_cpus(m, applied)
            except MachineError:
                raw = m.settings().get("g5_cpus") if hasattr(m, "settings") else None
                if not isinstance(raw, int) or isinstance(raw, bool):
                    raw = applied.get("machine.g5_cpus", 2)
                vcpus = max(1, int(raw)) if isinstance(raw, int) and not isinstance(raw, bool) else 1
        active = bool(sup.active)
        if force_unlimited:
            ready = False
        elif m is not None and getattr(m, "pippin", False):
            ready = bool(sup.content_seen)
        elif m is not None and getattr(m, "osx", False):
            ready = bool(sup.osx_finder_visible or sup.mac_os_up)
        else:
            ready = bool(sup.mac_os_up)
        return await self.cpulimit.apply_quota(
            limit_pct,
            active=active,
            ready=ready,
            vcpus=vcpus,
            reason=reason,
        )

    def capabilities(self) -> dict:
        return {"display_modes": bool(self.host_modes()), "presenter": self.presenter.connected.is_set(),
                "audio": self.mixer.available, "audio_output": self.audio_capable(), "share": True,
                "wifi": bool(self._wifi_available), "guest_prep": self.guestprep.available()[0],
                "emulator": (self.paths.qemu_package / "bin/qemu-system-ppc").exists(),
                "emulator_68k": quadra.package_present(self.paths),
                "emulator_g5": g5.package_capable(self.paths.qemu_g5_package),
                "emulator_pippin": pippin.package_capable(self.paths.qemu_package),
                "emulator_x86": (self.paths.qemu_x86_package / "bin/qemu-system-i386").is_file(),
                "winpc_profiles": list(getattr(self.platform, "winpc_profiles", ("win311", "win95", "win98"))),
                "winpc_ram_max_mb": getattr(self.platform, "winpc_ram_max_mb", 512),
                "web": True, "checkpoints": True, "airport": self.airport.capable(),
                "ati_radeon": self.graphics.capable(),
                "host_battery": host_has_battery(self.laptop.power),
                "lid_suspend": self.laptop.can_suspend_on_lid(),
                "lid_mac_sleep": self.lidsleep.can_sleep_mac(),
                "battery": self.battery.capable(),
                "bluetooth": self.bluetooth.capable(),
                "mac_os_keys": self.keys.capable(),
                "web_proxy": self.webproxy.available(),
                "media_install": self.media.install_available()[0], "remote_screen": True,
                "second_display": bool(self.host_modes(second=True)),
                "internal_display": any(o.get("internal") for o in
                                        (self.presenter.display or {}).get("outputs") or []),
                # touchscreens and pens (presenter "input"), the tilt sensor (orientation.py)
                "touch": bool((self.presenter.input or {}).get("touchscreens") or
                              (self.presenter.input or {}).get("pens")),
                "accelerometer": self.rotation.capable,
                "speaker_switch": self.speakers.enabled,
                "cpu_limit": self.cpulimit.available()}

    def display_mode(self) -> tuple[int, int] | None:
        """The presenter's current mode (pixel scales are offered for it)."""
        mode = (self.presenter.display or {}).get("mode")
        try:
            return (int(mode[0]), int(mode[1])) if mode else None
        except (TypeError, ValueError, IndexError):
            return None

    def validation_context(self) -> schema.ValidationContext:
        machines = self.machines.list()
        display_machine = getattr(self.supervisor, "machine", None) if self.supervisor.active else None
        if display_machine is None:
            active = self.settings.applied.get("machine.active")
            display_machine = next((m for m in machines if m.id == active), None)
        current = getattr(self.graphics, "running_winpc_radeon", None) if self.supervisor.active else None
        return schema.ValidationContext(machines={m.id for m in machines},
                                        machine_names={m.id: m.name for m in machines},
                                        machine_families={m.id: m.family for m in machines},
                                        quadra_ram_max_mb=128 if self.platform.is_zero2w else None,
                                        winpc_ram_max_mb=getattr(self.platform, "winpc_ram_max_mb", 512),
                                        machine_guest_os={m.id: m.guest_os for m in machines},
                                        host_modes=self.host_modes() if self.presenter.display else None,
                                        second_modes=self.host_modes(second=True),
                                        extend_machines={m.id for m in machines if supports_extension(m)},
                                        display_ports=tuple(o["connector"] for o in
                                                            ((self.presenter.display or {}).get("outputs") or [])
                                                            if o.get("connector")),
                                        capabilities=self.capabilities(),
                                        media_cds=self.media.cd_choices(),
                                        display_mode=self.display_mode(),
                                        values=dict(self.settings.desired),
                                        display_family=self.apply_engine.display_family(),
                                        win311_native=winpc.native_311(display_machine),
                                        radeon_panel_modes=winpc.panel_modes(display_machine, radeon=current),
                                        winpc_resize_note=winpc.resize_note(display_machine),
                                        graphics=self.graphics.ui_context(),
                                        audio_outputs={o["id"]: o["label"] for o in self.list_audio_outputs()})

    def notices(self) -> list[dict]:
        out = []
        n = self.store.notice
        if n:
            out.append({"id": n["code"], "level": "warning", "message": n["message"], "at": n.get("at")})
        sup = self.supervisor
        if sup.web_state() == "failed" and sup.failure:
            out.append({"id": "guest-failed", "level": "error",
                        "message": f"{sup.failure.get('message')} Evidence {sup.failure.get('evidence')}."})
        m = sup.active_machine()
        prep = (m.meta.get("prep") or {}) if m else {}
        noun = guest_name(sup.machine if sup.active else startup_machine(self))
        if prep.get("result") == "failed":
            out.append({"id": "guest-prep-failed", "level": "warning",
                        "message": f"RetroBoot could not prepare the startup disk, so {guest_name(m)} may check its disk "
                                   "after an unexpected stop."})
        if self.guest_isolation.get("loaded") is False:
            out.append({"id": "guest-isolation-missing", "level": "warning",
                        "message": f"{noun} can reach this computer's own services, because RetroBoot could not "
                                   "load its network rules. Restart RetroBoot; if this stays, capture diagnostics."})
        if sup.responsive is False and sup.state in ("running", "stopping"):
            if sup.unresponsive_reason == "display":
                msg = (f"{noun} is not responding: the screen has not changed and the pointer does not move. "
                       "Use Force Restart if it stays frozen.")
            else:
                msg = f"The emulator is not responding. Use Force Restart if {noun} stays frozen."
            out.append({"id": "guest-unresponsive", "level": "warning", "message": msg,
                        "evidence": sup.unresponsive_evidence})
        rec = getattr(self.supervisor, "corrupt_disk_recovery", None) or self.corrupt_disk_recovery
        if rec:
            out.append({"id": "corrupt-disk-recovery", "level": "error",
                        "message": f"{noun}'s disk could not be repaired automatically. Restore a checkpoint "
                                   "or reset to Fresh Install before starting.",
                        "recovery": rec})
        out += self.graphics.notices()
        out += self.updates.notices()
        return out

    def computer_rows(self) -> dict:
        """Diagnostics rows naming this computer (web Versions block; the panel's
        Diagnostics shows the same): the board or DMI model and, on a Raspberry Pi,
        the firmware's power-supply and temperature throttling flags."""
        rows = {}
        if self.platform.model:
            ram = self.platform.ram_mb
            # Whole GB, rounded up: /proc/meminfo (without a revision code) shows a little less.
            sized = self.platform.is_raspberry_pi or self.platform.is_gemini
            size = (f", {ram} MB" if ram < 1024 else f", {-(-ram // 1024)} GB") if sized and ram else ""
            rows["Computer"] = self.platform.model + size
        if self.platform.is_zero2w:
            rows["Memory"] = "512 MB: 68040 Macs use 64 MB by default, with a maximum of 128 MB."
        elif self.platform.small_memory:
            if self.platform.is_raspberry_pi:
                rows["Memory"] = ("1 GB or less: RetroBoot is untested on this Raspberry Pi and the system may run out "
                                  "of memory. Use a Raspberry Pi with 2 GB or more.")
            else:
                rows["Memory"] = ("1 GB or less: The system may run out of memory. Give this computer or virtual "
                                  "machine 2 GB or more.")
        if self.health is not None:
            t = self.health.sample()["text"]
            if t:
                rows["Power and temperature"] = t
        host_graphics = getattr(self, "host_graphics", None)
        gfx = host_graphics() if callable(host_graphics) else None
        vbox = gfx.get("virtualbox_guest") if isinstance(gfx, dict) else None
        if isinstance(vbox, dict) and vbox.get("note"):
            rows["VirtualBox integration"] = vbox["note"]
        return rows

    def host_graphics(self) -> dict:
        """Detect host graphics adapters, graphics RAM, and 3D acceleration support."""
        from . import g5_graphics, gpuinfo, graphics, osx_graphics

        sysfs_root = Path(self.cfg.sysfs_path)
        return gpuinfo.collect_host_graphics(
            sysfs_drm=str(sysfs_root / "class" / "drm"),
            dmi_dir=str(sysfs_root / "class" / "dmi" / "id"),
            sysfs_module=str(sysfs_root / "module"),
            host_gl=graphics.host_gl(),
            g5_gl=g5_graphics.host_gl(),
            osx_gl=osx_graphics.host_gl(),
        )

    def _merged_gamepads(self) -> list[dict]:
        """Merge presenter, BlueZ, and sysfs input gamepad lists without duplicate entries.
        Once the presenter has reported the controllers it reads, the kernel's list is left out:
        a controller the presenter does not read never reaches Mac OS or the Pippin."""
        from .bluetooth import presenter_gamepads
        pres_pads = presenter_gamepads(self)
        sources: list = [pres_pads or ()]
        bt_conn = getattr(self.bluetooth, "connected_gamepads", None)
        if callable(bt_conn):
            sources.append(bt_conn() or ())
        bt_inputs = getattr(getattr(self.bluetooth, "inputs", None), "gamepads", None)
        if callable(bt_inputs) and pres_pads is None:
            sources.append(bt_inputs() or ())
        merged: list[dict] = []
        by_devnode: dict[str, dict] = {}
        by_name: dict[str, dict] = {}
        for src in sources:
            for item in src:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                devnode = item.get("devnode")
                dev_key = str(devnode).strip() if devnode else ""
                name_key = name.lower()
                existing = (by_devnode.get(dev_key) if dev_key else None) or by_name.get(name_key)
                if existing is not None:
                    if not existing.get("devnode") and dev_key:
                        existing["devnode"] = dev_key
                        by_devnode[dev_key] = existing
                    if not existing.get("bus") and item.get("bus"):
                        existing["bus"] = item["bus"]
                    if existing.get("battery") is None and item.get("battery") is not None:
                        existing["battery"] = item["battery"]
                    if not existing.get("layout") and item.get("layout"):
                        existing["layout"] = item["layout"]
                    continue
                entry = {
                    "name": name,
                    "devnode": dev_key or None,
                    "bus": item.get("bus"),
                    "battery": item.get("battery"),
                    **({"layout": item["layout"]} if item.get("layout") else {}),
                }
                merged.append(entry)
                if dev_key:
                    by_devnode[dev_key] = entry
                by_name.setdefault(name_key, entry)
        return merged

    async def status(self) -> dict:
        from . import display as dpolicy
        sup = self.supervisor
        hn = self.settings.applied["management.hostname"]
        records = await self.network.address_records()
        primary = await self.network.primary_address()
        mdns = self.mdns.display_name(hn)
        urls = [f"https://{mdns}/"] + [self.web.url_for(r["address"]) for r in records if r["family"] == "ipv4"]
        guest = sup.public()
        m = sup.machine if sup.active or sup.session else sup.active_machine()
        applied = self.settings.applied
        guest.update(machine=guest.get("machine") or (m.id if m else None), machine_name=m.name if m else None,
                     system=m.meta.get("os_version") if m else None, guest_os=m.guest_os if m else None,
                     content=sup.content_seen,
                     family=m.family if m else None,
                     cpu=m.cpu_label(applied.get("machine.cpu")) if m else None)
        selected = startup_machine(self)
        # sup.machine belongs to the retained session, including after stop.
        boot = {"started_at": sup.started_wall, "session": sup.session,
                "machine": sup.machine.id if sup.machine else None,
                "events": list(boot_events(sup.machine, guest["timeline"]))}
        disp = dict(self.presenter.display or {})
        disp["pixel_scale"] = applied["display.pixel_scale"]
        family = m.family if m else None
        if disp.get("mode"):
            w, h = int(disp["mode"][0]), int(disp["mode"][1])
            current = self.graphics.running_winpc_radeon if sup.active else None
            panel_modes = winpc.panel_modes(m, radeon=current)
            scale_family = dpolicy.WIN311_PROFILE if winpc.native_311(m) else family
            # The presenter reports the scale in effect; compute it for older presenters.
            disp["scale"] = disp.get("scale") or dpolicy.effective_scale(
                w, h, applied["display.pixel_scale"], scale_family, panel_modes=panel_modes)
            if dpolicy.presenter_pixel_scale(w, h, applied["display.pixel_scale"], family) != \
                    applied["display.pixel_scale"]:
                # a 68k Mac's 512 x 384 at 2x: the presenter's grid stays 1x, the Mac's pixels are 2x
                disp["scale"] = dpolicy.effective_scale(w, h, applied["display.pixel_scale"], scale_family)
            disp["guest_size"] = list(dpolicy.guest_geometry(disp, applied["display.guest_size"],
                                                             applied["display.pixel_scale"], family,
                                                             panel_modes=panel_modes))
            # With the ATI Radeon Mac OS picks one of ATI's sizes (graphics.py): report the
            # screen Mac OS actually shows while it runs.
            surface = getattr(sup, "guest_surface", None)
            if m is not None and getattr(m, "pippin", False):
                disp["guest_size"] = list(pippin.display_geometry(m, applied))
            elif sup.active and self.graphics.running == "ati-radeon" and surface:
                disp["guest_size"] = list(surface)
                if not getattr(m, "osx", False) and disp.get("scaling", "integer") == "integer":
                    disp["scale"] = dpolicy.integer_factor(w, h, *surface, applied["display.pixel_scale"]) or 1
            # Capability: the pixel sizes this display offers and the resulting Mac screens.
            disp["pixel_scales"] = dpolicy.pixel_scale_choices(w, h, scale_family, panel_modes=panel_modes)
            note = winpc.resize_note(m) or schema.fixed_size_note(applied, (w, h), family=family)
            if note:
                disp["note"] = note
        if getattr(m, "osx", False):
            # WindowServer can restore a different mode, also on a remote-only Mac.
            target = dpolicy.osx_target(m, disp, applied) or dpolicy.guest_geometry(
                disp, applied["display.guest_size"], applied["display.pixel_scale"], family)
            disp["target_size"] = list(target)
            surface = getattr(sup, "guest_surface", None)
            disp["guest_size"] = list(surface) if sup.active and surface else None
        elif family == WINPC:
            # A game can temporarily change the video mode. Only the presenter's
            # surface describes what is on screen, even when resize is deferred.
            disp["target_size"] = None if winpc.resize_note(m) else disp.get("guest_size")
            if winpc.native_311(m):
                desired = self.settings.desired
                disp["target_size"] = list(dpolicy.win311_geometry(
                    disp, desired.get("display.win311_size", "auto"), desired["display.pixel_scale"]))
            disp["guest_size"] = list(sup.guest_surface) if sup.active and sup.guest_surface else None
        disp["scaling"] = applied["display.scaling"]
        if family == "winpc":
            pkg = PackageCache(self.paths.qemu_x86_package, files=winpc.PACKAGE_FILES).summary()
            binary = winpc.PACKAGE_BIN
        else:
            pkg = self.package.summary()
            binary = "bin/qemu-system-ppc"
        qhash = (pkg.get("files") or {}).get(binary) or ""
        m68k = self.package_m68k.summary() if quadra.package_present(self.paths) else {"present": False}
        g5_pkg = self.package_g5.summary() if g5.package_present(self.paths) else {"present": False}
        caps = self.capabilities()
        return {
            "guest": guest,
            "boot": boot,
            "next_start": {"machine": selected.id, "machine_name": selected.name,
                           "family": selected.family, "guest_os": selected.guest_os} if selected else None,
            "ui_theme": self.active_ui_theme(),
            "startup_style": self.startup.style(),
            "startup": self.startup.public(),
            "host": {"name": "RetroBoot", "hostname": hn, "mdns": mdns, "version": __version__, "mode": self.mode,
                     "dev": self.cfg.dev, "uptime_s": int(mono() - self.started_mono), "boot_id": self.lifecycle.boot_id,
                     "time": wall(), "urls": urls, "addresses": records, "primary_address": primary,
                     "fingerprint": self.web.fingerprint, "form_factor": self.hardware["form_factor"],
                     "model": self.platform.model, "platform": self.platform.public(),
                     **({"throttled": self.health.sample()} if self.health is not None else {}),
                     **({"cpu_placement": self.cpuplace.public()} if self.cpuplace.plan.enabled else {}),
                     **({"speakers": self.speakers.public()} if self.speakers.enabled else {})},
            "presenter": {"connected": self.presenter.connected.is_set(),
                          "version": (self.presenter.hello or {}).get("version"), "scene": self.scene.get("scene")},
            "display": disp,
            "addresses": [r["address"] for r in records],
            "web": {"url": self.web.url_for(primary), "fingerprint_sha256": self.web.fingerprint,
                    "enabled": self.settings.applied["management.web"] == "on"},
            "capabilities": {"wifi": caps["wifi"], "audio": caps["audio"], "share": caps["share"],
                             **{k: v for k, v in caps.items() if k not in ("wifi", "audio", "share")}},
            # Product wording: no Linux names here (the diagnostics bundle has the kernel).
            "versions": {"RetroBoot service": __version__,
                         "Display service": str((self.presenter.hello or {}).get("version") or "not connected"),
                         "Emulator": f"QEMU {pkg.get('qemu') or 'not installed'}",
                         "Package manifest": f"sha256:{qhash[:16]}" if qhash else "missing",
                         **({"68k emulator": f"QEMU {m68k.get('qemu') or 'unknown'}"} if m68k.get("present") else {}),
                         **({"G5 emulator": f"QEMU {g5_pkg.get('qemu') or 'unknown'}"} if g5_pkg.get("present") else {}),
                         "Settings schema": str(schema.SCHEMA_VERSION),
                         **self.computer_rows()},
            "machines": {"count": len(self.machines.list()), "active": self.settings.applied.get("machine.active")},
            "emulator": {k: v for k, v in pkg.items() if k != "files"},
            "emulator_68k": {k: v for k, v in m68k.items() if k not in ("files", "ndrv", "classicvirtio")},
            "emulator_g5": {k: v for k, v in g5_pkg.items() if k != "files"},
            "settings": {"revision": self.settings.revision, "pending": self.settings.pending_keys(),
                         "pending_confirm": self.settings.pending_confirm_public()},
            "pending": self.settings.pending_keys(),
            "settings_revision": self.settings.revision,
            "jobs": [j.public() for j in self.jobs.active()],
            "notices": self.notices(),
            "evidence": {"last": self.diagnostics.last_evidence},
            "airport": self.airport.public(),
            "graphics": self.graphics.public(),
            "host_graphics": self.host_graphics(),
            "battery_passthrough": self.battery.public(),
            "keys": self.keys.public(),
            "web_proxy": self.webproxy.public(),
            "guest_isolation": dict(self.guest_isolation),
            "power": self.laptop.public(),
            "bluetooth": self.bluetooth.public(),
            "remote": self.remote.public(),
            "update": self.updates.public(),
            "rotation": self.rotation.public(),
            "printer": self.printer.public(),
            "cpu_limit": {**self.cpulimit.public(),
                          "limit_pct": applied.get("machine.cpu_limit", self.cpulimit.limit_pct)},
            "printed_pdf": self.last_printed_pdf,
            "corrupt_disk_recovery": getattr(self.supervisor, "corrupt_disk_recovery", None) or self.corrupt_disk_recovery,
            **({"pi_display": self.rpi_display.public()} if self.rpi_display.enabled else {}),
            "input": {
                **{k: v for k, v in (self.presenter.input or {}).items()
                   if k in ("touchscreens", "pens", "touch_devices", "touch_gestures")},
                "gamepads": self._merged_gamepads(),
            },
        }

    async def panel_paired(self, name: str) -> None:
        if self.panel.visible:
            await self.panel.refresh()

    # -- jobs shared by panel and web -------------------------------------------------
    def lifecycle_job(self, kind: str, poweroff: bool | None = None, origin: str = "web") -> Job:
        sup = self.supervisor
        if kind == "start":
            body = sup.job_start
            job = self.jobs.start("guest.start", body, resources=("guest",), preemptible=True)
        elif kind in ("restart", "shutdown"):
            po = bool(poweroff) if kind == "shutdown" else False
            job = self.jobs.start(f"guest.{kind}", lambda j: sup.job_clean(j, kind, po), resources=("guest",),
                                  params={"power_off": po}, preemptible=True)
        elif kind in ("force-stop", "force-restart"):
            k = "restart" if kind == "force-restart" else "stop"
            po = bool(poweroff) if kind == "force-stop" else False
            job = self.jobs.start(f"guest.{kind}", lambda j: sup.job_force(j, k, po, origin), resources=("guest",),
                                  params={"power_off": po},
                                  preempts=("guest.start", "guest.restart", "guest.shutdown"))
        else:
            raise ValueError(kind)
        self.lifecycle.event("lifecycle_request", kind=kind, power_off=poweroff, origin=origin, job=job.id)
        return job

    def host_job(self, action: str, force: bool = False, origin: str = "web") -> Job:
        """POST /api/v1/host/{poweroff,reboot}: clean guest shutdown first; force only when asked."""
        def check_battery_policy():
            if origin in ("battery", "battery-floor") and not self.laptop.shutdown_enabled:
                raise JobFailed("Automatic battery shutdown is off.", code="cancelled")

        async def body(job: Job):
            check_battery_policy()
            sup = self.supervisor
            if sup.active or sup.launch_pending:
                if force and sup.active:
                    await sup.job_force(job, "stop", False, origin)
                else:
                    await sup.job_clean(job, "shutdown", poweroff=False, purpose=f"host-{action}",
                                        resume=(lambda: self.host_job("reboot", origin=origin))
                                        if action == "reboot" else None)
                check_battery_policy()  # The policy may have changed while the guest was saving work.
            job.update(0.95, "Powering off RetroBoot…" if action == "poweroff" else "Restarting RetroBoot…")
            self.lifecycle.event("host_power_request", action=action, force=force, origin=origin, job=job.id)
            if action == "poweroff":
                await sup.poweroff(f"{origin} request")
            else:
                await sup.reboot_host(f"{origin} request")
            return {"action": action, "forced_guest_stop": bool(force),
                    "dev_hook": not bool(self.cfg.poweroff_cmd if action == "poweroff" else self.cfg.reboot_cmd)}
        job = self.jobs.start(f"host.{action}", body, resources=("guest", "host"), preemptible=not force,
                              preempts=("guest.start", "guest.restart", "guest.shutdown", "host.poweroff",
                                        "host.reboot") if force else ())
        self.lifecycle.event("lifecycle_request", kind=f"host-{action}", force=force, origin=origin, job=job.id)
        return job

    def apply_job(self, revision: int, restart: bool, origin: str = "web") -> Job:
        needs_guest = restart and self.supervisor.active
        return self.jobs.start("settings.apply",
                               lambda j: self.apply_engine.apply(revision, restart, j, origin),
                               resources=("guest", "settings") if needs_guest else ("settings",))

    def select_machine_job(self, machine_id: str, origin: str = "panel") -> Job:
        async def body(job: Job):
            rev = self.settings.patch(self.settings.revision, {"machine.active": machine_id}, self.validation_context())
            res = await self.apply_engine.apply(rev, False, job, origin)
            if res["pending_restart"]:
                m_sel = self.machines.get(machine_id)
                job.message = ("The new PC starts the next time the system restarts."
                               if (m_sel is not None and getattr(m_sel, "winpc", False))
                               else "The new Mac starts at the next restart.")
            return res
        return self.jobs.start("machines.select", body, resources=("settings",))

    def blank_kinds(self) -> list[dict]:
        """New Blank Disk's kinds of Mac (panel and web): each with its disk sizes and whether
        it can be made here (a 68k Mac needs the 68k emulator and its ROM)."""
        out = []
        from . import compact68k, oldworld, winpc as winpc_mod
        from .machines import (COMPACT_68K, COMPACT_BLANK_DEFAULT_GB, COMPACT_BLANK_NOTE,
                               OLDWORLD_BLANK_DEFAULT_GB, OLDWORLD_BLANK_NOTE, OLDWORLD_PPC,
                               G5_OS_CHOICES, GUEST_OS_CHOICES, WINPC, WIN_OS_CHOICES)
        from .osx import package_capable as osx_capable
        for family in FAMILIES:
            if family == PIPPIN:
                continue
            if family == COMPACT_68K and not compact68k.package_capable(self.paths.qemu_m68k_package):
                continue
            if family == OLDWORLD_PPC and not oldworld.package_capable(self.paths.qemu_package):
                continue
            if family == POWERMAC_G5 and not g5.package_capable(self.paths.qemu_g5_package):
                continue
            if family == WINPC and not winpc_mod.package_present(self.paths):
                continue
            board_why = self.platform.machine_unavailable(family)
            why = board_why
            if why is None and family == QUADRA800:
                if not quadra.package_present(self.paths):
                    why = "This RetroBoot doesn't have the 68k emulator yet."
                elif not self.roms.available(QUADRA800):
                    why = ("A 68k Mac needs a Quadra 800 ROM. Download or copy it here, add it on the web page "
                           "(Storage & Media), or install a 68k Mac that comes with its ROM.")
            elif why is None and family == COMPACT_68K:
                if not any(self.roms.available(spec["rom_kind"]) for spec in compact68k.MODELS.values()):
                    why = "Compact Macs need a Macintosh 128K–Classic ROM. Download or copy one below."
            elif why is None and family == OLDWORLD_PPC:
                if not self.roms.available(roms.PMAC_7500_KIND):
                    why = "Power Mac 7500 needs the 4 MB Power Mac 7500 ROM. Download or copy it below."
            elif why is None and family == POWERMAC_G5:
                if not g5.package_capable(self.paths.qemu_g5_package):
                    why = g5.NO_PACKAGE
            sizes = list(blank_sizes_gb(family))
            default_gb = (
                QUADRA_BLANK_DEFAULT_GB if family == QUADRA800
                else COMPACT_BLANK_DEFAULT_GB if family == COMPACT_68K
                else OLDWORLD_BLANK_DEFAULT_GB if family == OLDWORLD_PPC
                else 4 if family == WINPC
                else (16 if family == POWERMAC_G5 else 8)
            )
            note = (
                QUADRA_BLANK_NOTE if family == QUADRA800
                else COMPACT_BLANK_NOTE if family == COMPACT_68K
                else OLDWORLD_BLANK_NOTE if family == OLDWORLD_PPC
                else ("Windows 98 SE is not supported on Raspberry Pi Zero 2 W (512 MB RAM); "
                      "Windows 95 and Windows 3.11 are supported." if family == WINPC and self.platform.is_zero2w else None)
            )
            entry = {
                "id": family, "family": family, "label": FAMILY_CHOICES[family], "available": why is None, "reason": why,
                "supported": board_why is None,
                "sizes_gb": sizes, "default_gb": default_gb, "note": note,
            }
            if family == COMPACT_68K:
                entry["compact_models"] = [
                    {
                        "value": mid,
                        "label": spec["label"],
                        "rom_kind": spec["rom_kind"],
                        "rom_available": bool(self.roms.available(spec["rom_kind"])),
                        "has_scsi": bool(spec["has_scsi"]),
                    }
                    for mid, spec in compact68k.MODELS.items()
                ]
            elif family == OLDWORLD_PPC:
                entry["rom_kind"] = roms.PMAC_7500_KIND
                entry["rom_available"] = bool(self.roms.available(roms.PMAC_7500_KIND))
            elif family == WINPC:
                entry["label"] = "Blank Windows PC Disk"
                allowed_prof = set(getattr(self.platform, "winpc_profiles", ("win311", "win95", "win98")))
                entry["guest_os_choices"] = [{"value": k, "label": v}
                                             for k, v in WIN_OS_CHOICES.items() if k in allowed_prof]
            out.append(entry)
            if family == POWERMAC and osx_capable(self.paths.qemu_osx_package):
                out[-1]["label"] = "PowerPC Mac"
                out[-1]["guest_os_choices"] = [{"value": k, "label": v} for k, v in GUEST_OS_CHOICES.items()]
            elif family == POWERMAC_G5:
                out[-1]["guest_os_choices"] = [{"value": k, "label": v} for k, v in G5_OS_CHOICES.items()]
        return out

    def create_blank_machine(self, name: str, size_gb: int, origin: str = "panel", family: str = POWERMAC,
                             guest_os: str = "classic", compact_model: str = "macclassic") -> dict:
        """New Blank Disk: a Mac with an empty disk, for Mac OS installed from a CD.  Quick
        (a sparse file), so no job.  Raises MachineError with a sentence for the user."""
        if family not in FAMILIES or family == PIPPIN:
            raise MachineError("Choose the kind of computer.")
        from . import compact68k, oldworld
        from .machines import (CLASSIC, COMPACT_68K, G5_OS_CHOICES, OLDWORLD_PPC, OSX_PROFILES,
                               OSX_TEMPLATE_FAMILY, guest_os_of_template)
        from . import osx
        if family == COMPACT_68K:
            if compact_model not in compact68k.MODELS:
                raise MachineError("Choose a Compact Macintosh model.")
            if guest_os != CLASSIC:
                raise MachineError("Compact Macs run Classic System 1.0–7.5.5.")
            profile = CLASSIC
            if not compact68k.package_capable(self.paths.qemu_m68k_package):
                raise MachineError(compact68k.NO_PACKAGE)
            spec = compact68k.MODELS[compact_model]
            rom = self.roms.find(spec["rom_kind"])
            if rom is None:
                raise MachineError(f"{spec['label']} needs its ROM before creating it.")
        elif family == OLDWORLD_PPC:
            if guest_os != CLASSIC:
                raise MachineError("Power Mac 7500 runs System 7.5.2–Mac OS 8.1.")
            profile = CLASSIC
            if not oldworld.package_capable(self.paths.qemu_package):
                raise MachineError(oldworld.NO_PACKAGE)
            rom = self.roms.find(roms.PMAC_7500_KIND)
            if rom is None:
                raise MachineError(oldworld.NO_ROM)
        elif family == POWERMAC_G5:
            if guest_os == CLASSIC:
                guest_os = "macosx-10.4"
            if guest_os not in G5_OS_CHOICES:
                raise MachineError("Power Mac G5 requires Mac OS X 10.4 or 10.5.")
            profile = guest_os
            if not g5.package_capable(self.paths.qemu_g5_package):
                raise MachineError(g5.NO_PACKAGE)
            rom = None
        elif family == WINPC:
            from . import winpc as winpc_mod
            from .machines import WIN_PROFILES
            if guest_os == CLASSIC:
                guest_os = "win95" if self.platform.is_zero2w else "win98"
            if guest_os not in WIN_PROFILES:
                raise MachineError("Windows PC requires Windows 3.11, 95, or 98 SE.")
            prof_why = (self.platform.winpc_profile_unavailable(guest_os)
                        if callable(getattr(self.platform, "winpc_profile_unavailable", None)) else None)
            if prof_why:
                raise MachineError(prof_why)
            profile = guest_os
            if not winpc_mod.package_present(self.paths):
                raise MachineError(winpc_mod.NO_PACKAGE)
            rom = None
        else:
            tag = OSX_TEMPLATE_FAMILY if isinstance(guest_os, str) and guest_os in OSX_PROFILES else \
                "powerMacG4" if family == POWERMAC else family
            if family != POWERMAC and guest_os != CLASSIC:
                raise MachineError("Mac OS X needs a PowerPC Mac.")
            profile = guest_os_of_template({"machineFamily": tag,
                                            "guestOS": guest_os})
            if profile != CLASSIC and not osx.package_capable(self.paths.qemu_osx_package):
                raise MachineError(osx.NO_PACKAGE)
            rom = self.roms.find(QUADRA800) if family == QUADRA800 else None
        kind = next((k for k in self.blank_kinds() if k["family"] == family), None)
        if kind is None:
            raise MachineError("This kind of computer is not available on this RetroBoot.")
        if not kind["available"]:
            raise MachineError(kind["reason"])
        needs_disk = not (family == COMPACT_68K and not compact68k.MODELS[compact_model]["has_scsi"])
        if needs_disk and (type(size_gb) is not int or size_gb not in blank_sizes_gb(family)):
            raise MachineError("Choose one of the disk sizes.")
        free = shutil.disk_usage(self.paths.machines if self.paths.machines.exists() else self.paths.root).free
        if free < 2 * 1024 ** 3:
            raise MachineError("There isn't enough free space on this computer for a new machine. "
                               "Delete a machine you don't use, then try again.")
        m = self.machines.create_blank(
            name,
            (size_gb * 1024 ** 3) if needs_disk else 0,
            family=family,
            rom=rom,
            guest_os=profile,
            compact_model=compact_model,
        )
        if family != POWERMAC:
            self.lifecycle.event("machine_created", machine=m.id, kind="blank", size_gb=size_gb if needs_disk else 0,
                                 origin=origin, family=family)
        else:
            self.lifecycle.event("machine_created", machine=m.id, kind="blank", size_gb=size_gb, origin=origin)
        return m.public()

    def add_rom_bytes(self, data: bytes, origin: str = "web", kind: str | None = None) -> dict:
        """Keep a Quadra, G5 ATI, or Pippin ROM (web upload) in the ROM store."""
        info = self.roms.add_bytes(data, kind=kind)
        self.lifecycle.event("rom_added", sha256=info["sha256"][:16], family=info["family"],
                             kind=info.get("kind"), added=info["added"], origin=origin)
        return info

    def roms_import_file(self, path: str | Path, kind: str | None = None, origin: str = "panel") -> dict:
        """Import and verify a local or USB ROM file into the ROM store."""
        info = self.roms.import_file(Path(path), kind=kind)
        self.lifecycle.event("rom_added", sha256=info["sha256"][:16], family=info["family"],
                             kind=info.get("kind"), added=info["added"], origin=origin)
        return info

    def roms_download_job(self, kind: str, copyright_accepted: bool = True, origin: str = "panel") -> Job:
        """Download and verify a Quadra 800, G5 ATI, or Pippin ROM with copyright acceptance."""
        async def body(job: Job):
            if kind not in roms.ROM_SPECS:
                raise JobFailed(f"Unknown ROM kind: {kind}", None, "invalid")
            if not copyright_accepted:
                raise JobFailed("Please confirm that you own the rights or a copy before downloading this ROM.",
                                None, "copyright_required")
            lbl = roms.ROM_SPECS[kind]["label"]
            rom_name = lbl if lbl.upper().endswith("ROM") else f"{lbl} ROM"
            job.update(0.0, f"Downloading {rom_name}…")

            def _progress(frac, msg):
                job.update(frac, msg)

            try:
                info = await self.roms.download(
                    kind,
                    copyright_accepted=copyright_accepted,
                    progress=_progress,
                    ca_file=self.cfg.catalog_ca_file,
                )
            except (roms.RomError, MachineError) as exc:
                raise JobFailed(str(exc), None, "rom_download_failed") from exc
            self.lifecycle.event("rom_added", sha256=info["sha256"][:16], family=info["family"],
                                 kind=info.get("kind"), added=info["added"], origin=origin)
            out_lbl = info["label"]
            job.outcome = f"{out_lbl} is ready." if out_lbl.upper().endswith("ROM") else f"{out_lbl} ROM is ready."
            return info

        return self.jobs.start("roms.download", body, resources=("roms",), params={"kind": kind}, dedupe=False)

    async def set_machine_family(self, machine_id: str, family: str, origin: str = "web") -> dict:
        """Switch an OS X machine between Power Mac G4 and Power Mac G5."""
        m = self.machines.get(machine_id)
        if m is None:
            raise MachineError("That machine is not installed.")
        if family not in (POWERMAC, POWERMAC_G5):
            raise MachineError("Family can only be switched between Power Mac G4 and Power Mac G5.")
        if m.family not in (POWERMAC, POWERMAC_G5) or not m.osx:
            raise MachineError("Only Mac OS X machines can switch between Power Mac G4 and Power Mac G5.")
        if family == POWERMAC and m.guest_os == "macosx-10.5":
            raise MachineError("Mac OS X 10.5 Leopard requires Power Mac G5.")
        board_why = self.platform.machine_unavailable(family)
        if board_why:
            raise MachineError(board_why)
        if family == POWERMAC_G5 and not g5.package_capable(self.paths.qemu_g5_package):
            raise MachineError(g5.NO_PACKAGE)
        sup = self.supervisor
        if (sup.active or sup.launch_pending) and sup.machine is not None and sup.machine.id == machine_id:
            raise MachineError("Shut down this Mac before changing its hardware family.")
        from .machines import OSX_TEMPLATE_FAMILY
        template = dict(m.meta.get("template") or {})
        template["machineFamily"] = "powerMacG5" if family == POWERMAC_G5 else OSX_TEMPLATE_FAMILY
        m.meta["family"] = family
        m.meta["template"] = template
        if family == POWERMAC:
            m.meta["schema_version"] = 3
        m._write_meta()
        refreshed = self.machines.get(machine_id)
        assert refreshed is not None
        gl_avail = g5_graphics.hardware_ready() if family == POWERMAC_G5 else bool(self.graphics.capable())
        defaults = default_machine_settings(
            refreshed, host_ram_mb=self.platform.ram_mb, gl_available=gl_avail, g5_gl_available=gl_avail
        )
        merged_settings = {**defaults, **{k: v for k, v in refreshed.settings().items() if k in defaults}}
        validated = validate_machine_settings(refreshed, merged_settings, host_ram_mb=self.platform.ram_mb,
                                              gl_available=gl_avail)
        refreshed.update_meta(settings=validated)
        if self.settings.desired.get("machine.active") == machine_id:
            self.settings.set_desired_and_applied({"machine.active": machine_id}, self.validation_context())
        self.lifecycle.event("machine_family_changed", machine=machine_id, family=family, origin=origin)
        return {"machine": refreshed.public(), "settings": self.machine_settings(machine_id)}

    async def create_pippin_machine(self, *, name: str = "Apple Pippin", ram_mb: int = 13,
                                    video_out: str = "ntsc", boot_mode: str = "chooser",
                                    active_disc: str = "none", activate: bool = True,
                                    origin: str = "panel") -> dict:
        """Create a diskless Apple Pippin console machine."""
        board_why = self.platform.machine_unavailable(PIPPIN)
        if board_why:
            raise MachineError(board_why)
        if not pippin.package_capable(self.paths.qemu_package):
            raise MachineError(pippin.NO_PACKAGE)
        m = self.machines.create_pippin(
            name=name,
            settings={
                "ram_mb": ram_mb,
                "video_out": video_out,
                "boot_mode": boot_mode,
                "active_disc": active_disc,
            },
        )
        self.lifecycle.event("machine_created", machine=m.id, kind="pippin", family=PIPPIN, origin=origin)
        if activate:
            patch = {
                "machine.active": m.id,
                "pippin.video_out": video_out,
                "pippin.ram_mb": ram_mb,
                "pippin.boot_mode": boot_mode,
                "pippin.active_disc": active_disc,
            }
            ctx = self.validation_context()
            if not self.supervisor.active:
                self.settings.set_desired_and_applied(patch, ctx)
                await self.apply_engine.apply_restart_keys(list(patch))
            else:
                rev = self.settings.patch(self.settings.revision, patch, ctx)
                await self.apply_engine.apply(rev, False, None, origin)
        return m.public()

    def pippin_download_job(self, ids: list[str], copyright_accepted: bool = True, origin: str = "panel") -> Job:
        """Download and convert one or more Archive.org Pippin games to 2048-byte ISOs."""
        clean_ids = [str(i).strip() for i in (ids or ()) if str(i).strip()]

        async def body(job: Job):
            if not clean_ids:
                raise JobFailed("Choose at least one Pippin game to download.", None, "invalid")
            if not copyright_accepted:
                raise JobFailed("Confirm copyright/ownership acceptance before downloading Pippin games.",
                                None, "copyright_required")
            installed: list[dict] = []
            total = len(clean_ids)
            for idx, gid in enumerate(clean_ids):
                def _progress(frac, msg, i=idx):
                    overall = (i + (frac if frac is not None else 0.0)) / total
                    job.update(overall, msg)
                try:
                    entry = await self.pippin_catalog.download_and_extract(
                        gid, copyright_accepted=True, progress=_progress
                    )
                except Exception as exc:
                    raise JobFailed(str(exc), None, "pippin_download_failed") from exc
                installed.append(entry)
                self.lifecycle.event("pippin_game_installed", game_id=entry["id"], title=entry["title"],
                                     origin=origin)
            job.outcome = f"Installed {len(installed)} Pippin game{'s' if len(installed) != 1 else ''}."
            return {"installed": installed}

        return self.jobs.start("pippin.download", body, resources=("pippin",),
                               params={"ids": clean_ids}, dedupe=False)

    def _pippin_usb_drives(self) -> list[dict]:
        drives = list(self.usbshare.list_drives()) if getattr(self, "usbshare", None) else []
        if self.paths.media.is_dir():
            drives.append({"path": str(self.paths.media), "label": "Media"})
        return drives

    def pippin_import_usb_job(self, source: str | Path, origin: str = "panel") -> Job:
        """Import a local or USB Pippin disc (.iso/.zip/.bin/.cue) into pippin-games."""
        async def body(job: Job):
            src_str = str(source).strip()
            resolved: Path | None = None
            title: str | None = None
            if not src_str:
                raise JobFailed("Choose a disc file to import.", None, "invalid")
            cand = Path(src_str)
            if cand.is_file():
                resolved = cand
            else:
                drives = self._pippin_usb_drives()
                for item in await asyncio.to_thread(self.pippin_catalog.scan_usb_discs, drives):
                    if item["id"] == src_str or item["path"] == src_str:
                        resolved = Path(item["path"])
                        title = item.get("label") or item.get("name")
                        break
            if resolved is None or not resolved.is_file():
                raise JobFailed("That Pippin disc file could not be found.", None, "not_found")

            def _progress(frac, msg):
                job.update(frac, msg)

            try:
                entry = await self.pippin_catalog.import_local_disc(
                    resolved, name_hint=title, progress=_progress
                )
            except Exception as exc:
                raise JobFailed(str(exc), None, "pippin_import_failed") from exc
            self.lifecycle.event("pippin_game_installed", game_id=entry["id"], title=entry["title"], origin=origin)
            job.outcome = f"Imported {entry['title']}."
            return entry

        return self.jobs.start("pippin.import_usb", body, resources=("pippin",),
                               params={"source": str(source)}, dedupe=False)

    def pippin_upload_job(self, path: Path, filename: str, origin: str = "web") -> Job:
        """Import an uploaded Pippin disc image or archive."""
        async def body(job: Job):
            def _progress(frac, msg):
                job.update(frac, msg)

            try:
                entry = await self.pippin_catalog.import_local_disc(
                    Path(path), name_hint=Path(filename or "Pippin Disc").stem, progress=_progress
                )
            except Exception as exc:
                raise JobFailed(str(exc), None, "pippin_upload_failed") from exc
            finally:
                Path(path).unlink(missing_ok=True)
            self.lifecycle.event("pippin_game_installed", game_id=entry["id"], title=entry["title"], origin=origin)
            job.outcome = f"Uploaded {entry['title']}."
            return entry

        return self.jobs.start("pippin.upload", body, resources=("pippin",),
                               params={"filename": filename}, dedupe=False)

    def launch_pippin_game(self, disc_id_or_path: str | None = None, machine_id: str | None = None,
                           origin: str = "panel") -> Job:
        """Select a Pippin disc (or drive/none) and start or restart Apple Pippin."""
        async def body(job: Job):
            m = self.machines.get(machine_id) if machine_id else None
            if m is None:
                active = self.supervisor.active_machine()
                if active is not None and getattr(active, "pippin", False):
                    m = active
                else:
                    m = next((item for item in self.machines.list() if getattr(item, "pippin", False)), None)
            if m is None or not getattr(m, "pippin", False):
                raise JobFailed("No Apple Pippin machine is configured.", None, "not_found")
            if pippin.resolve_rom(m, self.paths) is None:
                raise JobFailed(pippin.NO_ROM, None, "rom_missing")

            sup = self.supervisor
            patch: dict = {}
            if self.settings.desired.get("machine.active") != m.id:
                patch["machine.active"] = m.id
            if disc_id_or_path is None or disc_id_or_path == "none":
                sup._pippin_once_disc = None
                patch["pippin.active_disc"] = "none"
            elif Path(str(disc_id_or_path)).is_file():
                sup._pippin_once_disc = str(disc_id_or_path)
            else:
                found = self.pippin_catalog.resolve_disc(str(disc_id_or_path))
                if found is None:
                    raise JobFailed("That Pippin game is not installed.", None, "not_found")
                sup._pippin_once_disc = None
                patch["pippin.active_disc"] = found["id"]

            if patch:
                ctx = self.validation_context()
                if not sup.active:
                    self.settings.set_desired_and_applied(patch, ctx)
                    await self.apply_engine.apply_restart_keys(list(patch))
                else:
                    self.settings.patch(self.settings.revision, patch, ctx)
            sup._pippin_direct_once = True
            self.lifecycle.event("pippin_launch", machine=m.id, disc=disc_id_or_path or "none", origin=origin)
            if sup.active:
                res = await sup.job_clean(job, "restart", poweroff=False)
            else:
                res = await sup.job_start(job)
            return {"machine": m.id, "disc": disc_id_or_path or "none", "result": res}

        return self.jobs.start("pippin.play", body, resources=("guest", "settings"),
                               params={"disc": disc_id_or_path, "machine": machine_id}, dedupe=False)

    def cd_start_job(self, machine_id: str, source: str | None = None, origin: str = "panel") -> Job:
        """Start Up from CD: ``machine_id`` becomes the startup Mac (if it isn't) and Mac OS
        starts up from the CD once, restarting first if it runs.  ``source`` is a CD source
        id (Supervisor.cd_sources); None: the disc in this computer's CD-ROM drive.  A blank
        disk keeps the CD until Mac OS is installed on it (machine.json ``cd_start``)."""
        async def body(job: Job):
            m = self.machines.get(machine_id)
            if m is None:
                raise JobFailed("That machine isn't installed on this RetroBoot.", None, "not_found")
            sup = self.supervisor
            drives = await asyncio.to_thread(self.optical.list, True)
            cd = sup.resolve_cd(source or "drive:", drives)
            is_win = getattr(m, "winpc", False)
            if cd is None:
                if is_win:
                    raise JobFailed("There's no disc to start up from. Put a Windows CD in this computer's "
                                    "CD-ROM drive, or add a disc image.", None, "no_cd")
                raise JobFailed("There's no CD to start up from. Put a Mac OS CD in this computer's CD-ROM drive, "
                                "or add a CD image.", None, "no_cd")
            if await asyncio.to_thread(m.needs_cd):
                m.update_meta(cd_start=cd["id"])
            if self.settings.desired.get("machine.active") != machine_id:
                # Applied just before Mac OS starts (apply_pending_restart), as Use This Mac's.
                self.settings.patch(self.settings.revision, {"machine.active": machine_id},
                                    self.validation_context())
            sup.request_cd_start(machine_id, cd["id"])
            self.lifecycle.event("cd_start_request", machine=machine_id, cd=cd["id"], kind=cd["kind"],
                                 origin=origin, job=job.id)
            if sup.active:
                job.update(0.1, "Restarting Windows from the disc…" if is_win else "Restarting Mac OS from the CD…")
                res = await sup.job_clean(job, "restart", poweroff=False)
            else:
                res = await sup.job_start(job)
            return {"machine": machine_id, "cd": {k: cd[k] for k in ("id", "label", "kind")}, "result": res}
        return self.jobs.start("guest.cd-start", body, resources=("guest", "settings"),
                               params={"machine": machine_id})

    def import_job(self, spec: dict, origin: str = "web") -> Job:
        async def body(job: Job):
            def progress(f, m):
                job.update(f, m)
            cleanup: Path | None = None
            try:
                if spec["source"] == "catalog":
                    found = await self.catalogs.find(spec["id"], spec.get("catalog"))
                    if found is None:
                        raise JobFailed("That machine is no longer in the catalog.", None, "not_found")
                    which, client, entry = found
                    from .catalog import UNRUNNABLE
                    from .catalogs import entry_family, os_group, runnable_families
                    from .machines import WINPC
                    family = entry_family(entry)
                    if family not in runnable_families(self.paths, self.platform):
                        # Only listed where it can start; a direct API request is refused the same way.
                        raise JobFailed(UNRUNNABLE.get(family, "This kind of machine can't start on this RetroBoot."),
                                        None, "unsupported")
                    if family == WINPC:
                        prof_why = (self.platform.winpc_profile_unavailable(os_group(entry))
                                    if callable(getattr(self.platform, "winpc_profile_unavailable", None)) else None)
                        if prof_why:
                            raise JobFailed(prof_why, None, "unsupported")
                        if origin in ("web", "panel") and spec.get("copyright_accepted") is not True:
                            raise JobFailed("Accept the Windows copyright and license notice before installing.",
                                            None, "copyright_required")
                    job.update(0.0, "Downloading…")
                    self._check_import_room(client, entry)
                    if family == WINPC:
                        try:
                            await winpc.install_pc_bios(self.roms, entry, client.url,
                                                        accepted=spec.get("copyright_accepted") is True)
                        except (roms.RomError, MachineError) as exc:
                            raise JobFailed(str(exc), None, "rom_download_failed") from exc
                    job.cancellable = True       # a stopped download resumes from its .part file
                    try:
                        archive = await client.download(entry, lambda f, m: job.update(f * 0.5 if f else None, m))
                    finally:
                        job.cancellable = False
                    limits = ExtractLimits(entry["installedBytes"], entry.get("requiredStorageBytes"))
                    name, osv = spec.get("name") or entry["name"], entry["osVersion"]
                    dl = download_of(entry)
                    source = {"type": "catalog", "template_id": entry["id"], "archive_sha256": dl["sha256"],
                              "archive_format": dl["format"], "catalog_url": client.url, "catalog": which}
                    scale = (0.5, 0.45)
                elif spec["source"] == "archive":
                    a = self.archives.resolve(spec["id"]) or (await self.archives.list() and self.archives.resolve(spec["id"]))
                    if not a:
                        raise JobFailed("That archive is no longer available.", None, "not_found")
                    archive = Path(a["_path"])
                    if a.get("sha256"):
                        job.update(0.0, "Checking the archive…")
                        from .catalog import _sha256
                        if await asyncio.to_thread(_sha256, archive) != a["sha256"]:
                            raise JobFailed("The archive did not pass its integrity check.", None, "integrity")
                    limits = ExtractLimits(None, None)
                    name, osv = spec.get("name") or Path(a["name"]).name.split(".tar")[0], None
                    source = {"type": a["origin"].split(":")[0], "archive_name": a["name"],
                              "archive_sha256": a.get("sha256")}
                    scale = (0.05, 0.9)
                elif spec["source"] == "upload":
                    archive = cleanup = Path(spec["path"])
                    limits = ExtractLimits(None, None)
                    name, osv = spec.get("name") or "Uploaded machine", None
                    source = {"type": "upload"}
                    scale = (0.05, 0.9)
                else:
                    raise JobFailed("Unknown import source.", None, "invalid")
                from .catalogs import entry_family, runnable_families
                # A second "Mac OS 7.5.5" is "Mac OS 7.5.5 2" (as New Blank Disk's "Untitled Mac 2"),
                # so Startup Disk never lists two Macs by the same name.
                names = {m.name for m in self.machines.list()}
                if name in names:
                    n = 2
                    while f"{name} {n}" in names:
                        n += 1
                    name = f"{name} {n}"
                mid = await install_machine(archive, self.machines, name, osv, source, limits,
                                            lambda f, m: job.update(scale[0] + (f or 0) * scale[1], m),
                                            allowed_families=runnable_families(self.paths, self.platform),
                                            expected_family=entry_family(entry) if spec["source"] == "catalog"
                                            else None,
                                            expected_guest_os=entry.get("guestOS") if spec["source"] == "catalog" else None,
                                            os_build=entry.get("osBuild") if spec["source"] == "catalog" else None,
                                            family_override=spec.get("family"),
                                            prepare_disk=catalog_disk_defaults(self, source))
                m = self.machines.get(mid)
                if m is None:
                    raise JobFailed("The imported machine's settings could not be read.", None, "invalid_machine")
                job.update(0.96, "Preparing Windows…" if getattr(m, "winpc", False) else "Preparing Mac OS…")
                if m.quadra:
                    # Its ROM goes to the ROM store (for New Blank Disk); one without a ROM gets the store's.
                    rom = await asyncio.to_thread(self.adopt_rom, m)
                    if rom:
                        self.lifecycle.event("rom_" + rom, machine=mid)
                res = await self.supervisor.run_prep(m, "import")
                rec_settings = (
                    (entry.get("recommendedSettings") if spec["source"] == "catalog" and isinstance(entry, dict) else None)
                    or ((m.meta.get("template") or {}).get("recommendedSettings")
                        if isinstance(m.meta.get("template"), dict) else None)
                )
                if m.g5:
                    await self.graphics.wait_probe()
                    gl_avail = g5_graphics.hardware_ready()
                else:
                    try:
                        ui_gfx = self.graphics.ui_context() or {}
                        gl_avail = bool((ui_gfx.get("by_machine") or {}).get(m.id, ui_gfx).get("available"))
                    except Exception:
                        gl_avail = bool(self.graphics.capable())
                seeded = default_machine_settings(
                    m, recommended_settings=rec_settings, host_ram_mb=self.platform.ram_mb,
                    gl_available=gl_avail,
                    g5_gl_available=gl_avail,
                    quadra_max_mb=128 if self.platform.is_zero2w else None)
                if seeded or rec_settings:
                    m.update_meta(
                        **({"settings": seeded} if seeded else {}),
                        **({"recommended_settings": dict(rec_settings)} if rec_settings else {}))
                if isinstance(spec.get("settings"), dict) and spec["settings"]:
                    await self.update_machine_settings(mid, spec["settings"], origin=origin)
                    seeded = self.machines.get(mid).settings()
                if m.g5 and not os.path.lexists(m.nvram):
                    try:
                        await asyncio.to_thread(g5.prepare, m)
                    except Exception as exc:
                        log.debug("deferring G5 NVRAM seed before Fresh Install checkpoint: %s", exc)
                elif m.osx and not os.path.lexists(m.nvram):
                    try:
                        from . import osx as osx_mod
                        await asyncio.to_thread(osx_mod.prepare, m, self.paths.qemu_osx_package)
                    except Exception as exc:
                        log.debug("deferring OS X NVRAM seed before Fresh Install checkpoint: %s", exc)
                elif m.compact68k and not os.path.lexists(m.pram):
                    try:
                        from . import compact68k as compact_mod
                        await asyncio.to_thread(compact_mod.prepare, m, self.paths.qemu_m68k_package, self.paths)
                    except Exception as exc:
                        log.debug("deferring Compact 68k PRAM seed before Fresh Install checkpoint: %s", exc)
                elif m.oldworld and (not os.path.lexists(m.nvram) or not os.path.lexists(m.pram)):
                    try:
                        from . import oldworld as oldworld_mod
                        await asyncio.to_thread(oldworld_mod.prepare, m, self.paths.qemu_package, self.paths)
                    except Exception as exc:
                        log.debug("deferring Old World NVRAM/PRAM seed before Fresh Install checkpoint: %s", exc)
                if m.state().get("clean", True):
                    try:
                        pkg_sum = self.package_for(m).summary().get("files")
                    except Exception:
                        pkg_sum = None
                    try:
                        cp = await self.checkpoints.create(
                            m, "Fresh Install", dict(self.settings.applied), self.settings.revision,
                            pkg_sum, kind="fresh-install")
                        self.lifecycle.event("checkpoint_created", machine=mid, checkpoint=cp["id"],
                                             label=cp["label"], method=cp["method"], kind="fresh-install",
                                             origin=origin, automatic=True)
                    except Exception as exc:
                        log.warning("automatic Fresh Install checkpoint failed for %s: %s", mid, exc)
                if not self.settings.applied.get("machine.active") or \
                        self.machines.get(self.settings.applied.get("machine.active")) is None:
                    first_patch: dict = {"machine.active": mid}
                    if m.g5:
                        if seeded.get("g5_ram_mb") is not None:
                            first_patch["machine.g5_ram_mb"] = seeded["g5_ram_mb"]
                        if seeded.get("g5_cpus") is not None:
                            first_patch["machine.g5_cpus"] = seeded["g5_cpus"]
                        if seeded.get("g5_graphics") in ("ati-radeon9800", "ati-radeon7000", "standard"):
                            first_patch["display.g5_graphics"] = seeded["g5_graphics"]
                        if seeded.get("g5_gl_mode") in ("fast", "on", "off"):
                            first_patch["display.g5_gl_mode"] = seeded["g5_gl_mode"]
                    elif m.osx:
                        if seeded.get("osx_ram_mb") is not None:
                            first_patch["machine.osx_ram_mb"] = seeded["osx_ram_mb"]
                        if seeded.get("graphics") == "ati-radeon" and gl_avail:
                            first_patch["display.graphics"] = "ati-radeon"
                        elif seeded.get("graphics") in ("vga", "standard"):
                            first_patch["display.graphics"] = "standard"
                    elif m.quadra:
                        if seeded.get("ram_mb") is not None:
                            first_patch["machine.quadra_ram_mb"] = seeded["ram_mb"]
                    elif m.family == POWERMAC:
                        if seeded.get("ram_mb") is not None:
                            first_patch["machine.ram_mb"] = seeded["ram_mb"]
                        if seeded.get("graphics") == "ati-radeon" and gl_avail:
                            first_patch["display.graphics"] = "ati-radeon"
                        elif seeded.get("graphics") in ("vga", "standard"):
                            first_patch["display.graphics"] = "standard"
                    self.settings.set_desired_and_applied(first_patch, self.validation_context())
                    await self.apply_engine.apply_restart_keys(list(first_patch))
                self.lifecycle.event("machine_imported", machine=mid, kind=source.get("type"), origin=origin)
                job.update(1.0, f"{m.name} is installed.")
                result = {"machine": mid, "prep": res.get("result")}
                if res.get("result") == "failed":
                    result["prep_error"] = res.get("error")
                    noun = "Windows" if getattr(m, "winpc", False) else "Mac OS"
                    job.message = (f"{m.name} is installed, but RetroBoot could not prepare its disk. "
                                   f"{noun} may check its disk after an unexpected stop.")
                return result
            except ImportError_ as e:
                raise JobFailed(e.message, None, e.code)
            finally:
                if cleanup is not None:
                    cleanup.unlink(missing_ok=True)
                if spec["source"] == "archive":
                    await self.archives.release()
        params = {"source": spec["source"]}
        if spec["source"] == "catalog":
            params.update(id=spec["id"], catalog=spec.get("catalog"))
        return self.jobs.start("machines.import", body, resources=("machines",), params=params)

    def import_space(self, entry: dict, downloads: Path | None = None) -> tuple[int, int] | None:
        """Additional bytes required and free space, including any resumable download."""
        from .catalog import RESERVE, download_of
        dl = download_of(entry)
        folder = downloads or self.paths.downloads
        cached = folder / f"{dl['sha256']}.tar.gz"
        part = folder / f"{dl['sha256']}.part"
        try:
            total = int(dl["archiveBytes"])
            have = cached.stat().st_size if cached.exists() else 0
            if have != total:
                have = part.stat().st_size if part.exists() else 0
            if have > total:
                have = 0
            free = shutil.disk_usage(self.paths.machines if self.paths.machines.exists() else self.paths.data).free
        except OSError:
            return None
        installed = int(entry.get("requiredStorageBytes") or entry.get("installedBytes") or 0)
        return total - have + installed + RESERVE, free

    def _check_import_room(self, client, entry: dict) -> None:
        space = self.import_space(entry, client.downloads)
        if space and space[0] > space[1]:
            from .panel.ui import human_bytes
            need, free = space
            raise JobFailed(f"{entry.get('name') or 'This system'} needs {human_bytes(need)} of free space to download "
                            f"and install, but this computer has {human_bytes(free)} free. "
                            "Choose a smaller system or free up space in Startup Disk.", None, "no_space")

    def adopt_rom(self, machine) -> str | None:
        """An imported 68k Mac: keep its ROM in the ROM store ("stored"), or give it the store's
        when it came without one ("supplied") or with a wrong one ("replaced").  None when
        none of these applies."""
        try:
            try:
                quadra.check_rom(machine.rom)
            except MachineError:
                return quadra.supply_rom(machine, self.roms)
            return "stored" if self.roms.add_file(machine.rom)["added"] else None
        except (OSError, MachineError) as exc:
            log.warning("ROM of %s: %s", machine.id, exc)
        return None

    def remove_blocked(self, machine) -> tuple[str, str] | None:
        """Why a machine can't be removed now, as (code, reason); None when it can.  The
        Mac OS that runs or starts, the startup Mac (applied, or chosen for the next
        start) and the only Mac stay."""
        sup = self.supervisor
        noun = "Windows" if getattr(machine, "winpc", False) else "Mac OS"
        unit = "PC" if getattr(machine, "winpc", False) else "Mac"
        if (sup.active or sup.launch_pending) and sup.machine is not None and sup.machine.id == machine.id:
            return ("guest-running", f"{noun} is running from this {unit}. Shut down {noun} and choose another "
                                     "startup disk before you remove it.")
        if machine.id == self.settings.applied.get("machine.active"):
            return ("machine-active", f"This is the startup {unit}. Choose another startup disk in Machine & Startup "
                                      "before you remove it.")
        if machine.id == self.settings.desired.get("machine.active"):
            return ("machine-active", f"This {unit} is chosen to start next. Choose another startup disk before you "
                                      "remove it.")
        if len(self.machines.list()) <= 1:
            return ("last-machine", f"This is the only {unit} on this RetroBoot. Install another before you remove it.")
        return None

    def remove_machine_job(self, machine_id: str, origin: str = "web") -> Job:
        """DELETE /api/v1/machines/{id}: the machine's directory (disk, settings, state and
        any copy an install left), its checkpoints and its downloaded catalog archive
        when no other Mac came from it.  Crash-safe (MachineRegistry.trash): the
        machine leaves the registry by a rename, the files go afterwards, and the next
        start finishes an interrupted removal."""
        for j in self.jobs.active():
            if j.kind == "machines.remove" and j.params.get("id") == machine_id:
                self.jobs.last_created = False
                return j

        async def body(job: Job):
            m = self.machines.get(machine_id)
            if m is None:
                raise JobFailed("That machine isn't installed on this RetroBoot.", None, "not_found")
            blocked = self.remove_blocked(m)
            if blocked:
                raise JobFailed(blocked[1], None, blocked[0])
            name, cps = m.name, self.checkpoints.list(m.id)
            archive = (m.meta.get("source") or {}).get("archive_sha256")
            free_before = shutil.disk_usage(self.paths.machines).free
            # No await between the check above and this rename: nothing can make the
            # Mac the startup Mac in between.
            try:
                trashed = self.machines.trash(m)
            except OSError as exc:
                raise JobFailed(f"{name} could not be removed: {exc.strerror or exc}.", None, "remove-failed")
            job.update(0.3, f"Deleting {name}’s disk and checkpoints…")
            cached: list[Path] = []
            if isinstance(archive, str) and re.fullmatch(r"[0-9a-f]{64}", archive) and not any(
                    (o.meta.get("source") or {}).get("archive_sha256") == archive for o in self.machines.list()):
                cached = [p for p in (self.paths.downloads / f"{archive}.tar.gz",
                                      self.paths.downloads / f"{archive}.part") if p.exists()]
            allocated = await asyncio.to_thread(self.machines.allocated, trashed + cached)
            await asyncio.to_thread(self.machines.purge, trashed + cached)
            freed = max(0, shutil.disk_usage(self.paths.machines).free - free_before)
            self.lifecycle.event("machine_removed", machine=machine_id, name=name, checkpoints=len(cps),
                                 allocated_bytes=allocated, freed_bytes=freed,
                                 archive_removed=bool(cached) or None, origin=origin)
            job.outcome = f"{name} was removed."
            if getattr(self.panel, "visible", False):
                try:
                    await self.panel.refresh()
                except Exception:
                    log.exception("panel refresh after a machine removal failed")
            return {"machine": machine_id, "name": name, "checkpoints": len(cps),
                    "allocated_bytes": allocated, "freed_bytes": freed}
        job = self.jobs.start("machines.remove", body, resources=("guest", "machines"),
                              params={"id": machine_id}, dedupe=False)
        self.lifecycle.event("machine_remove_request", machine=machine_id, origin=origin, job=job.id)
        return job

    async def _purge_leftovers(self, paths: list[Path]) -> None:
        """Delete what an interrupted removal or import left (MachineRegistry.recover_removals),
        in a worker thread beside the start: never on the launch path."""
        try:
            size = await asyncio.to_thread(self.machines.allocated, paths)
            done = await asyncio.to_thread(self.machines.purge, paths)
            self.lifecycle.event("machine_leftovers_removed", items=[p.name for p in paths][:20], count=done,
                                 allocated_bytes=size)
        except Exception:
            log.exception("deleting leftovers of removed machines failed")

    def checkpoint_job(self, machine_id: str, label: str, origin: str = "web") -> Job:
        async def body(job: Job):
            m = self.machines.get(machine_id)
            if m is None:
                raise JobFailed("No such machine.", None, "not_found")
            sup = self.supervisor
            was_running = sup.active and sup.machine is not None and sup.machine.id == machine_id
            if was_running:
                noun = "Windows" if getattr(m, "winpc", False) else "Mac OS"
                job.update(0.1, f"Shutting down {noun}…")
                await sup.ensure_stopped_clean(job)
            elif sup.active:
                pass  # a different machine is running; this disk is not in use
            job.update(0.5, "Saving the checkpoint…")
            try:
                info = await self.checkpoints.create(m, label, dict(self.settings.applied), self.settings.revision,
                                                     self.package_for(m).summary().get("files"))
            except CheckpointError as e:
                raise JobFailed(e.message, None, e.code)
            self.lifecycle.event("checkpoint_created", machine=machine_id, checkpoint=info["id"],
                                 method=info["method"], origin=origin)
            if was_running:
                noun = "Windows" if getattr(m, "winpc", False) else "Mac OS"
                job.update(0.8, f"Starting {noun} again…")
                await sup.start_guest("user")
                await sup.wait_started(job, self.cfg.guest_content_timeout * 2 + 30)
            return info
        return self.jobs.start("checkpoint.create", body, resources=("guest",))

    def _cdrom_label(self, inserted: str | None) -> str | None:
        if not inserted:
            return None
        if inserted.startswith("drive:"):
            drv = self.optical.find(inserted)
            return drv["label"] if drv else inserted
        it = self.media.item(inserted)
        return it["label"] if it else inserted

    async def live_cd_state(self) -> dict:
        state = await self.supervisor.cdrom_state()
        state["label"] = self._cdrom_label(state.get("inserted"))
        return state

    def _sync_media_cd_setting(self, value: str) -> None:
        self.settings.set_desired_and_applied({"media.cd": value}, self.validation_context())

    async def live_cd_eject(self, *, force: bool = False, origin: str = "web") -> dict:
        sup = self.supervisor
        if sup.active:
            cdrom = await sup.eject_cd(force=force)
        else:
            cdrom = await self.live_cd_state()
        self._sync_media_cd_setting("none")
        cdrom["label"] = None
        self.lifecycle.event("media_cd_ejected", force=bool(force), live=bool(sup.active), origin=origin)
        return {
            "cd": {
                "desired": self.settings.desired.get("media.cd", "none"),
                "applied": self.settings.applied.get("media.cd", "none"),
                "inserted": self.media.inserted if sup.active else None,
            },
            "cdrom": cdrom,
        }

    async def live_cd_change(self, cd: str, *, force: bool = False, origin: str = "web") -> dict:
        if not isinstance(cd, str) or not cd.strip():
            raise MediaError(422, "invalid", "Choose a CD image or physical drive, or none.")
        cd = cd.strip()
        if cd == "none":
            return await self.live_cd_eject(force=force, origin=origin)
        sup = self.supervisor
        if cd.startswith("drive:"):
            drv = await asyncio.to_thread(self.optical.find, cd, True)
            if drv is None:
                raise MediaError(404, "not_found", "That optical drive isn't connected.")
            if not drv.get("disc"):
                raise MediaError(409, "empty-drive", f"{drv.get('label') or 'The CD-ROM drive'} has no disc inserted.")
            target_id = f"drive:{drv['id']}"
            if sup.active:
                cdrom = await sup.change_cd(Path(drv["path"]), is_drive=True, inserted_id=target_id, force=force)
            else:
                cdrom = await self.live_cd_state()
            self._sync_media_cd_setting("none")
            cdrom["label"] = drv.get("label") or target_id
            self.lifecycle.event("media_cd_changed", cd=target_id, drive=True, force=bool(force),
                                 live=bool(sup.active), origin=origin)
            return {
                "cd": {
                    "desired": self.settings.desired.get("media.cd", "none"),
                    "applied": self.settings.applied.get("media.cd", "none"),
                    "inserted": self.media.inserted if sup.active else None,
                },
                "cdrom": cdrom,
            }
        if not self.media.valid_name(cd):
            raise MediaError(422, "invalid", "Choose a disc image from the media library, or none.")
        it = self.media.item(cd)
        if it is None:
            raise MediaError(404, "not_found", "That disc image is not in the media library.")
        if not it.get("can_insert"):
            raise MediaError(422, "invalid", "Only CD images can be inserted into the CD-ROM drive.")
        path = self.media.path(cd)
        if path is None:
            raise MediaError(404, "not_found", "That disc image is not in the media library.")
        if sup.active:
            cdrom = await sup.change_cd(path, is_drive=False, inserted_id=cd, force=force)
        else:
            cdrom = await self.live_cd_state()
        self._sync_media_cd_setting(cd)
        cdrom["label"] = it.get("label") or cd
        self.lifecycle.event("media_cd_changed", cd=cd, drive=False, force=bool(force),
                             live=bool(sup.active), origin=origin)
        return {
            "cd": {
                "desired": self.settings.desired.get("media.cd", "none"),
                "applied": self.settings.applied.get("media.cd", "none"),
                "inserted": self.media.inserted if sup.active else None,
            },
            "cdrom": cdrom,
        }

    async def live_cd_apply(self, cd: str) -> dict | None:
        """Apply a ``media.cd`` setting change live when the guest is running."""
        sup = self.supervisor
        if not sup.active:
            return None
        if not cd or cd == "none":
            return await sup.eject_cd(force=False)
        path = self.media.path(cd)
        it = self.media.item(cd)
        if path is None or it is None or not it.get("can_insert"):
            raise MediaError(404, "not_found", "That disc image is not in the media library.")
        return await sup.change_cd(path, is_drive=False, inserted_id=cd, force=False)

    def list_extra_disks(self, machine_id: str) -> dict:
        m = self.machines.get(machine_id)
        if m is None:
            raise ExtraDiskError(404, "not_found", "That machine isn't installed on this RetroBoot.")
        return {
            "machine": m.id,
            "family": m.family,
            "supported": m.supports_extra_disks,
            "max_disks": MAX_EXTRA_DISKS if m.supports_extra_disks else 0,
            "extra_disks": m.extra_disks_info(),
            "blank_sizes_gb": list(blank_sizes_gb(m.family)),
        }

    @staticmethod
    def _validate_qcow2_safe(path: Path) -> None:
        import struct
        with open(path, "rb") as f:
            head = f.read(72)
        if len(head) < 20 or head[:4] != b"QFI\xfb":
            raise ExtraDiskError(422, "invalid", "The .qcow2 file is not a valid QCOW2 disk image.")
        version, backing_off, backing_sz = struct.unpack(">IQI", head[4:20])
        if version not in (2, 3):
            raise ExtraDiskError(422, "invalid", "Unsupported QCOW2 version.")
        if backing_off != 0 or backing_sz != 0:
            raise ExtraDiskError(422, "invalid", "QCOW2 images with backing files are not supported.")

    @staticmethod
    def _choose_extra_disk_name(machine, wanted: str | None, *, default_base: str,
                                allowed_exts: tuple[str, ...], auto_dedupe: bool) -> str:
        taken = {n.lower() for n in machine.extra_disk_names()}
        taken.add(machine.disk.name.lower())
        if wanted is not None:
            if not isinstance(wanted, str) or not wanted.strip():
                raise ExtraDiskError(422, "invalid", "Provide a valid disk image filename.")
            name = wanted.strip()
            if "/" in name or "\\" in name or ".." in name or name.startswith(".") \
                    or any(c in name for c in (",", "\n", "\r", "\0")):
                raise ExtraDiskError(422, "invalid", "Additional drive name cannot contain paths or special characters.")
            if not Path(name).suffix:
                name = name + ".img"
            if not EXTRA_DISK_NAME_RE.fullmatch(name):
                raise ExtraDiskError(422, "invalid", "Additional drive name contains unsupported characters.")
            if Path(name).suffix.lower() not in allowed_exts:
                raise ExtraDiskError(422, "invalid", f"Disk image must end with {', '.join(allowed_exts)}.")
            if name.lower() in taken or (machine.dir / name).exists():
                raise ExtraDiskError(422, "invalid", f"A disk named “{name}” is already attached to this machine.")
            return name
        base_path = Path(default_base)
        stem = re.sub(r"[^A-Za-z0-9 ._()-]", "_", base_path.stem).strip(" .") or "extra"
        ext = base_path.suffix.lower() if base_path.suffix.lower() in allowed_exts else ".img"
        if not stem[0].isalnum():
            stem = "d" + stem
        stem = stem[:48]
        candidate = f"{stem}{ext}"
        if not auto_dedupe:
            n = 1
            while True:
                cand = f"extra-{n}{ext}"
                if cand.lower() not in taken and not (machine.dir / cand).exists():
                    return cand
                n += 1
        n = 2
        while candidate.lower() in taken or (machine.dir / candidate).exists():
            candidate = f"{stem}-{n}{ext}"
            n += 1
        return candidate

    def state_busy(self, machine_id):
        job = self.jobs.holder("guest")
        return job and job.kind.startswith("state.") and job.params.get("machine") == machine_id

    async def add_extra_disk(self, machine_id: str, spec: dict, *, origin: str = "web") -> dict:
        m = self.machines.get(machine_id)
        if m is None:
            raise ExtraDiskError(404, "not_found", "That machine isn't installed on this RetroBoot.")
        if not m.supports_extra_disks:
            raise ExtraDiskError(409, "not-supported",
                                 "Additional hard drives are not supported for this machine family.")
        sup = self.supervisor
        if self.state_busy(machine_id):
            raise ExtraDiskError(409, "busy", "Wait for the save state operation to finish.")
        if (sup.active or sup.launch_pending) and sup.machine is not None and sup.machine.id == m.id:
            raise ExtraDiskError(409, "guest-running",
                                 "Shut down this machine before adding or removing hard drives.")
        cur = m.extra_disk_names()
        if len(cur) >= MAX_EXTRA_DISKS:
            raise ExtraDiskError(409, "limit-reached",
                                 f"At most {MAX_EXTRA_DISKS} additional hard drives can be attached per machine.")
        if not isinstance(spec, dict):
            raise ExtraDiskError(422, "invalid", "Provide extra disk details.")
        mode = spec.get("mode")
        if mode is None:
            if "media" in spec:
                mode = "media"
            elif "path" in spec:
                mode = "share"
            elif "size_gb" in spec:
                mode = "blank"
        if mode not in ("blank", "media", "share"):
            raise ExtraDiskError(422, "invalid", "Choose mode 'blank' or 'media'.")

        wanted_name = spec.get("name")
        if wanted_name is not None and not isinstance(wanted_name, str):
            raise ExtraDiskError(422, "invalid", "Disk name must be text.")

        if mode == "blank":
            size_gb = spec.get("size_gb")
            top_gb = max(blank_sizes_gb(m.family)) if m.family in (QUADRA800, WINPC) else 128
            if type(size_gb) is not int or not 1 <= size_gb <= top_gb:
                raise ExtraDiskError(422, "invalid", f"Choose a disk size from 1 GB to {top_gb} GB.")
            name = self._choose_extra_disk_name(m, wanted_name, default_base="extra.img",
                                                allowed_exts=(".img", ".dsk", ".raw"), auto_dedupe=False)
            validate_extra_disks({**m.meta, "extra_disks": cur + [name]}, m.dir)
            size_bytes = size_gb * 1024 ** 3
            import tempfile
            fd, tmp = tempfile.mkstemp(prefix=".extra-", dir=m.dir)
            try:
                os.fchmod(fd, 0o660)
                os.ftruncate(fd, size_bytes)
                os.close(fd)
                fd = -1
                os.replace(tmp, m.dir / name)
            except BaseException:
                if fd >= 0:
                    os.close(fd)
                Path(tmp).unlink(missing_ok=True)
                raise
        else:
            if mode == "media":
                media_name = spec.get("media")
                if not isinstance(media_name, str) or not media_name.strip():
                    raise ExtraDiskError(422, "invalid", "Choose a disk image from the media library.")
                src = self.media.path(media_name.strip())
                if src is None:
                    raise ExtraDiskError(404, "not_found", "That file isn't in the media library.")
                default_base = src.name
            else:
                rel = spec.get("path")
                if not isinstance(rel, str) or not rel.strip():
                    raise ExtraDiskError(422, "invalid", "Choose a disk image from RetroBoot Share.")
                rel_clean = rel.strip().lstrip("/")
                if ".." in Path(rel_clean).parts:
                    raise ExtraDiskError(422, "invalid", "Invalid share path.")
                share_root = self.paths.share.resolve()
                cand = self.paths.share / rel_clean
                try:
                    st = cand.lstat()
                except OSError:
                    raise ExtraDiskError(404, "not_found", "That file isn't in RetroBoot Share.") from None
                if os.path.islink(cand) or not cand.is_file() or cand.resolve().parent != share_root and share_root not in cand.resolve().parents:
                    raise ExtraDiskError(404, "not_found", "That file isn't in RetroBoot Share.")
                src = cand
                default_base = src.name

            if src.suffix.lower() not in EXTRA_DISK_EXTENSIONS:
                raise ExtraDiskError(422, "invalid",
                                     f"Additional hard drives must be {', '.join(EXTRA_DISK_EXTENSIONS)} images.")
            src_size = src.stat().st_size
            if src_size < 512:
                raise ExtraDiskError(422, "invalid", "That disk image is empty or too small.")
            if src.suffix.lower() == ".qcow2":
                self._validate_qcow2_safe(src)
            if shutil.disk_usage(m.dir).free < src_size + 64 * 1024 * 1024:
                raise ExtraDiskError(507, "no-space", "There isn't enough free space for this disk image.")
            name = self._choose_extra_disk_name(m, wanted_name, default_base=default_base,
                                                allowed_exts=EXTRA_DISK_EXTENSIONS, auto_dedupe=True)
            validate_extra_disks({**m.meta, "extra_disks": cur + [name]}, m.dir)
            from .checkpoints import copy_disk
            import tempfile
            fd, tmp = tempfile.mkstemp(prefix=".extra-", dir=m.dir)
            os.close(fd)
            try:
                await copy_disk(src, Path(tmp))
                if self.state_busy(machine_id):
                    raise ExtraDiskError(409, "busy", "Wait for the save state operation to finish.")
                os.chmod(tmp, 0o660)
                os.replace(tmp, m.dir / name)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

        updated = cur + [name]
        m.update_meta(extra_disks=updated)
        self.lifecycle.event("extra_disk_added", machine=m.id, name=name, mode=mode,
                             format=disk_format(name), origin=origin)
        disks = m.extra_disks_info()
        created_info = next((d for d in disks if d["name"] == name), {"name": name, "format": disk_format(name)})
        return {"machine": m.id, "disk": created_info, "extra_disks": disks}

    def remove_extra_disk(self, machine_id: str, name: str, *, origin: str = "web") -> dict:
        m = self.machines.get(machine_id)
        if m is None:
            raise ExtraDiskError(404, "not_found", "That machine isn't installed on this RetroBoot.")
        sup = self.supervisor
        if self.state_busy(machine_id):
            raise ExtraDiskError(409, "busy", "Wait for the save state operation to finish.")
        if (sup.active or sup.launch_pending) and sup.machine is not None and sup.machine.id == m.id:
            raise ExtraDiskError(409, "guest-running",
                                 "Shut down this machine before adding or removing hard drives.")
        cur = m.extra_disk_names()
        if name not in cur:
            raise ExtraDiskError(404, "not_found", "That additional hard drive is not attached to this machine.")
        remaining = [d for d in cur if d != name]
        if remaining:
            m.update_meta(extra_disks=remaining)
        else:
            m.drop_meta("extra_disks")
        target = m.dir / name
        try:
            if os.path.lexists(target) and not os.path.islink(target) and target.is_file():
                target.unlink()
        except OSError as exc:
            log.warning("Could not delete extra disk %s: %s", target, exc)
        self.lifecycle.event("extra_disk_removed", machine=m.id, name=name, origin=origin)
        return {"machine": m.id, "deleted": name, "extra_disks": m.extra_disks_info()}

    def media_install_job(self, name: str, dest: str | None, replace: bool, restart: bool,
                          origin: str = "web") -> Job:
        """Install a media-library archive/disk image into the active machine's disk.
        Mac OS must be shut down; with ``restart`` the job shuts it down cleanly
        first and starts it again afterwards (also after a failure: the disk is
        replaced only after the installed files verify)."""
        async def body(job: Job):
            sup = self.supervisor
            machine = sup.active_machine()
            if machine is None:
                raise JobFailed("No Mac OS machine is installed.", None, "not_found")
            ok, why = self.media.install_available(machine)
            if not ok:
                raise JobFailed(why, None, "capability-missing")
            was_running = sup.active and sup.machine is not None and sup.machine.id == machine.id
            if was_running:
                if not restart:
                    raise JobFailed("Shut down Mac OS first.", None, "guest_running")
                job.update(0.05, "Shutting down Mac OS…")
                await sup.ensure_stopped_clean(job)
            try:
                result = await self.media.install(machine, name, dest, replace, job.update)
                rec = result["installed"]
                self.lifecycle.event("media_installed", media=name, machine=machine.id, top=rec["top"],
                                     dest=rec["dest"], files=rec["files"], origin=origin)
                job.outcome = f"{', '.join(rec['top'] or [name])} is installed in {rec['dest'] or 'Mac OS'}."
            except MediaError as e:
                self.lifecycle.event("media_install_failed", media=name, code=e.code, origin=origin)
                raise JobFailed(e.message, None, e.code)
            finally:
                if was_running:
                    job.update(0.9, "Starting Mac OS again…")
                    await sup.start_guest("user")
            if was_running:
                await sup.wait_started(job, self.cfg.guest_content_timeout * 2 + 30)
            return result
        return self.jobs.start("media.install", body, resources=("guest",), params={"media": name})

    def machine_settings(self, machine_id: str) -> dict:
        m = self.machines.get(machine_id)
        if m is None:
            raise MachineError("That machine is not installed.")
        gl_avail = g5_graphics.hardware_ready() if m.g5 else self.graphics.capable()
        base = default_machine_settings(
            m, host_ram_mb=self.platform.ram_mb, gl_available=gl_avail,
            g5_gl_available=gl_avail,
            quadra_max_mb=getattr(self.platform, "winpc_ram_max_mb", 512) if m.winpc else (128 if self.platform.is_zero2w else None))
        merged = {**base, **m.settings()}
        if self.settings.desired.get("machine.active") == m.id and not m.settings():
            a = self.settings.desired
            if m.winpc:
                if a.get("machine.winpc_ram_mb") is not None:
                    merged["winpc_ram_mb"] = a["machine.winpc_ram_mb"]
                if a.get("display.winpc_3d") in ("auto", "on", "off"):
                    merged["winpc_3d"] = a["display.winpc_3d"]
            elif m.pippin:
                if a.get("pippin.video_out") in ("ntsc", "pal", "vga"):
                    merged["video_out"] = a["pippin.video_out"]
                if isinstance(a.get("pippin.ram_mb"), int):
                    merged["ram_mb"] = a["pippin.ram_mb"]
                if a.get("pippin.boot_mode") in ("chooser", "direct"):
                    merged["boot_mode"] = a["pippin.boot_mode"]
                if isinstance(a.get("pippin.active_disc"), str):
                    merged["active_disc"] = a["pippin.active_disc"]
            elif m.g5:
                if isinstance(a.get("machine.g5_ram_mb"), int):
                    merged["g5_ram_mb"] = a["machine.g5_ram_mb"]
                if isinstance(a.get("machine.g5_cpus"), int):
                    merged["g5_cpus"] = a["machine.g5_cpus"]
                if a.get("display.g5_graphics") in ("ati-radeon9800", "ati-radeon7000", "standard"):
                    merged["g5_graphics"] = a["display.g5_graphics"]
                if a.get("display.g5_gl_mode") in ("fast", "on", "off"):
                    merged["g5_gl_mode"] = a["display.g5_gl_mode"]
            elif m.oldworld or m.compact68k:
                # Old World PowerPC and Compact 68k settings live solely in machine.json["settings"].
                pass
            elif m.osx and isinstance(a.get("machine.osx_ram_mb"), int):
                merged["osx_ram_mb"] = a["machine.osx_ram_mb"]
            elif not m.osx:
                k = "machine.quadra_ram_mb" if m.quadra else "machine.ram_mb"
                if isinstance(a.get(k), int):
                    merged["ram_mb"] = a[k]
            if not m.pippin and not m.g5 and not m.oldworld and not m.compact68k and not m.quadra \
                    and a.get("display.graphics") in ("vga", "ati-radeon"):
                merged["graphics"] = a["display.graphics"]
        if m.g5 and "g5_gl_mode" not in merged:
            desired_gl = self.settings.desired.get("display.g5_gl_mode")
            merged["g5_gl_mode"] = (
                desired_gl
                if self.settings.desired.get("machine.active") == m.id and desired_gl in ("fast", "on", "off")
                else "on"
            )
        return merged

    async def update_machine_settings(self, machine_id: str, changes: dict, *, origin: str = "web") -> dict:
        m = self.machines.get(machine_id)
        if m is None:
            raise MachineError("That machine is not installed.")
        if self.state_busy(machine_id):
            raise MachineError("Wait for the save state operation to finish.")
        gl_avail = g5_graphics.hardware_ready() if m.g5 else self.graphics.capable()
        updated = validate_machine_settings(
            m, changes, host_ram_mb=self.platform.ram_mb,
            quadra_max_mb=getattr(self.platform, "winpc_ram_max_mb", 512) if m.winpc else (128 if self.platform.is_zero2w else None),
            gl_available=gl_avail,
            g5_gl_available=gl_avail)
        m.update_meta(settings=updated)
        self.lifecycle.event("machine_settings_updated", machine=machine_id, settings=updated, origin=origin)
        if self.settings.desired.get("machine.active") == m.id:
            sync: dict = {}
            if m.winpc:
                if "winpc_ram_mb" in changes or "ram_mb" in changes:
                    sync["machine.winpc_ram_mb"] = updated["winpc_ram_mb"]
                if "winpc_3d" in changes:
                    sync["display.winpc_3d"] = updated["winpc_3d"]
                if "guest_adapter" in changes:
                    sync["network.guest_adapter"] = updated["guest_adapter"]
            elif m.pippin:
                if "video_out" in changes:
                    sync["pippin.video_out"] = updated["video_out"]
                if "ram_mb" in changes:
                    sync["pippin.ram_mb"] = updated["ram_mb"]
                if "boot_mode" in changes:
                    sync["pippin.boot_mode"] = updated["boot_mode"]
                if "active_disc" in changes:
                    sync["pippin.active_disc"] = updated["active_disc"]
            elif m.g5:
                if "g5_ram_mb" in changes or "ram_mb" in changes:
                    sync["machine.g5_ram_mb"] = updated["g5_ram_mb"]
                if "g5_cpus" in changes:
                    sync["machine.g5_cpus"] = updated["g5_cpus"]
                if "g5_graphics" in changes:
                    sync["display.g5_graphics"] = updated["g5_graphics"]
                if "g5_gl_mode" in changes:
                    sync["display.g5_gl_mode"] = updated["g5_gl_mode"]
            elif m.oldworld or m.compact68k:
                # Per-machine settings live solely in machine.json["settings"]; never sync into
                # New World global keys (e.g. machine.ram_mb only allows 256..1024).
                pass
            else:
                if "osx_ram_mb" in changes or (m.osx and "ram_mb" in changes):
                    sync["machine.osx_ram_mb"] = updated["osx_ram_mb"]
                elif "ram_mb" in changes:
                    sync["machine.quadra_ram_mb" if m.quadra else "machine.ram_mb"] = updated["ram_mb"]
                if "graphics" in changes and not m.quadra:
                    sync["display.graphics"] = "standard" if updated["graphics"] == "vga" else updated["graphics"]
                if "guest_adapter" in changes and not m.osx and not m.quadra:
                    sync["network.guest_adapter"] = updated["guest_adapter"]
                if "cpu" in changes and not m.osx and not m.quadra:
                    sync["machine.cpu"] = updated["cpu"]
            if sync:
                ctx = self.validation_context()
                if not self.supervisor.active:
                    self.settings.set_desired_and_applied(sync, ctx)
                    await self.apply_engine.apply_restart_keys(list(sync))
                else:
                    rev = self.settings.patch(self.settings.revision, sync, ctx)
                    await self.apply_engine.apply(rev, False, None, origin)
        return self.machine_settings(machine_id)

    def latest_clean_checkpoint(self, machine_id: str) -> dict | None:
        cps = self.checkpoints.list(machine_id)
        for c in cps:
            if c.get("kind") != "pre-fsck" and not str(c.get("label") or "").lower().startswith("pre-repair"):
                return c
        return cps[0] if cps else None

    def fresh_install_checkpoint(self, machine_id: str) -> dict | None:
        cps = self.checkpoints.list(machine_id)
        for c in cps:
            if c.get("kind") == "fresh-install" or c.get("label") == "Fresh Install":
                return c
        return None

    def on_corrupt_disk_recovery(self, info: dict) -> None:
        self.corrupt_disk_recovery = dict(info or {})
        fn = getattr(self.panel, "show_corrupt_disk_recovery", None)
        if callable(fn) and self.loop is not None and not self.loop.is_closed():
            self.loop.create_task(self._deliver_corrupt_recovery(fn, dict(self.corrupt_disk_recovery)))

    async def _deliver_corrupt_recovery(self, fn, info: dict) -> None:
        try:
            res = fn(info)
            if inspect.isawaitable(res):
                await res
        except Exception:
            log.exception("panel corrupt_disk_recovery presentation failed")

    def restore_last_clean_checkpoint_job(self, machine_id: str, origin: str = "panel") -> Job:
        cp = self.latest_clean_checkpoint(machine_id)
        if cp is None:
            raise CheckpointError("No clean checkpoint is available for this machine.", "not_found")
        return self.restore_job(machine_id, cp["id"], origin=origin)

    def reset_to_fresh_install_job(self, machine_id: str, origin: str = "panel") -> Job:
        cp = self.fresh_install_checkpoint(machine_id)
        if cp is None:
            raise CheckpointError("No Fresh Install checkpoint is available for this machine.", "not_found")
        return self.restore_job(machine_id, cp["id"], origin=origin)

    def restore_job(self, machine_id: str, cp_id: str, origin: str = "web") -> Job:
        async def body(job: Job):
            m = self.machines.get(machine_id)
            if m is None:
                raise JobFailed("No such machine.", None, "not_found")
            sup = self.supervisor
            uses = sup.active and sup.machine is not None and sup.machine.id == machine_id
            if uses:
                job.update(0.1, f"Shutting down {guest_name(m)}…")
                await sup.ensure_stopped_clean(job)
            job.update(0.4, "Restoring the disk…")
            try:
                info = await self.checkpoints.restore(m, cp_id)
            except CheckpointError as e:
                raise JobFailed(e.message, None, e.code)
            rec = self.corrupt_disk_recovery
            if rec and machine_id in (rec.get("machine"), rec.get("machine_id")):
                self.corrupt_disk_recovery = None
            sup_rec = getattr(sup, "corrupt_disk_recovery", None)
            if sup_rec and machine_id in (sup_rec.get("machine"), sup_rec.get("machine_id")):
                try:
                    sup.corrupt_disk_recovery = None
                except Exception:
                    pass
            self.lifecycle.event("checkpoint_restored", machine=machine_id, checkpoint=cp_id, method=info["method"],
                                 origin=origin)
            if uses or (not sup.active and self.settings.applied.get("machine.active") == machine_id
                        and self.mode == "normal"):
                job.update(0.7, "Starting the system…")
                self.panel.forget()
                await sup.start_guest("user")
                await sup.wait_started(job, self.cfg.guest_content_timeout * 2 + 30)
            return info
        return self.jobs.start("checkpoint.restore", body, resources=("guest",))

    def bundle_job(self, origin: str = "web") -> Job:
        async def body(job: Job):
            extra = {"emulator": self.package.summary(), "machines": [m.public() for m in self.machines.list()],
                     "host_graphics": self.host_graphics(), "origin": origin}
            info = await self.diagnostics.bundle(self.settings.snapshot(None, with_schema=False), extra, job.update)
            self.lifecycle.event("diagnostics_bundle", bundle=info["id"], origin=origin)
            return dict(info, filename=f"{info['id']}.tar.gz", size_bytes=info["bytes"],
                        download=f"/api/v1/diagnostics/bundle/{info['id']}")
        return self.jobs.start("diagnostics.bundle", body)

    def wifi_job(self, op: str, origin: str = "web", **kw) -> Job:
        async def body(job: Job):
            try:
                if op == "scan":
                    job.update(None, "Scanning…")
                    return {"networks": await self.network.scan()}
                if op == "connect":
                    job.update(None, f"Joining {kw['ssid']}…")
                    res = await self.network.connect(kw["ssid"], kw.get("psk"), kw.get("hidden", False))
                    self.lifecycle.event("wifi_connected", ssid=kw["ssid"], origin=origin)
                    return res
            except NetworkError as e:
                raise JobFailed(str(e), None, e.code)
            finally:
                self.redactor.discard(None)
            raise JobFailed("Unknown operation.", None, "invalid")
        return self.jobs.start(f"wifi.{op}", body, resources=("network",))

    def bluetooth_job(self, op: str, origin: str = "web", **kw) -> Job:
        """bluetooth.pair / bluetooth.connect: one Bluetooth operation at a time."""
        async def body(job: Job):
            try:
                if op == "pair":
                    return await self.bluetooth.pair(kw["address"], origin, job, kw.get("owner"))
                if op == "connect":
                    return await self.bluetooth.connect(kw["address"], job)
            except BluetoothError as e:
                raise JobFailed(e.detail or str(e), None, e.code)
            raise JobFailed("Unknown operation.", None, "invalid")
        job = self.jobs.start(f"bluetooth.{op}", body, resources=("bluetooth",), dedupe=False,
                              params={"address": kw.get("address"), "origin": origin})
        if op == "pair" and origin == "assistant":
            self.loop.create_task(self.panel_bluetooth_finished(job))
        return job

    async def panel_bluetooth_finished(self, job: Job) -> None:
        """The setup assistant's pairing ended: say so on this computer's screen."""
        await job.done.wait()
        from .panel.bluetooth import assistant_finished
        try:
            await assistant_finished(self.panel, job, self.bluetooth.session)
        except Exception:
            log.exception("Bluetooth assistant result could not be shown")

    # -- run ---------------------------------------------------------------------------
    def _fix_permissions(self) -> None:
        """QEMU runs as rbguest: it needs to write screendumps (tmpfiles does this on the image)."""
        if os.geteuid() != 0 or not self.cfg.run_as_user:
            return
        import pwd
        try:
            gid = pwd.getpwnam(self.cfg.run_as_user).pw_gid
        except KeyError:
            log.warning("run_as user %s does not exist", self.cfg.run_as_user)
            return
        for d, mode in ((self.paths.run, 0o1775), (self.paths.screens, 0o770)):
            try:
                os.chown(d, 0, gid)
                os.chmod(d, mode)
            except OSError:
                pass

    async def start(self) -> None:
        """Start order (image/reports/hostboot-2026-10-12.md): settings, then the
        presenter connection, then everything a Mac OS launch needs (``_launch_ready``;
        _boot() waits for it), and only after the first launch the services Mac OS
        doesn't need to start: the web server, the Modern Web Helper and mDNS."""
        self.loop = asyncio.get_running_loop()
        self._fix_permissions()
        if not self.settings.state:
            self.settings.store.load()
        self.lifecycle.event("hostd_start", version=__version__, mode=self.mode, dev=self.cfg.dev,
                             settings_revision=self.settings.revision,
                             settings_notice=(self.store.notice or {}).get("source"), pid=os.getpid())
        # Hash the emulator package (about 70 MB) in a worker thread now; the launch's own
        # check then finds it done, and QEMU's binary is in the page cache.
        self._package_task = self.loop.create_task(asyncio.to_thread(self._verify_package_early))
        # A machine removal or an import that a power cut interrupted: finish the renames
        # now (instant), delete the files beside the start.
        leftovers = self.machines.recover_removals()
        if leftovers:
            self._leftovers_task = self.loop.create_task(self._purge_leftovers(leftovers), name="machine-leftovers")
        if self.platform.is_raspberry_pi or self.platform.is_gemini:
            extra = {"cpu_placement": self.cpuplace.public()["plan"]} if self.platform.is_gemini else {}
            self.lifecycle.event("platform", **self.platform.public(), revision=self.platform.revision,
                                 scaled_timeouts={k: v[1] for k, v in self.platform_scaled.items()}, **extra)
        self.rpi_display.capture_boot()   # recover the preceding display preset before Mac OS starts
        self._seed_from_install()
        await self._migrate_network_profiles()
        if self.health is not None:
            self._health_task = self.loop.create_task(self._watch_health(), name="pi-health")
        if self.platform.is_raspberry_pi and self.mode == "normal" and self.cfg.boot_network_conf:
            self._boot_network_task = self.loop.create_task(self._import_boot_network(), name="boot-network")
        await self.apply_engine.startup()
        # The presenter's hello and display report overlap the rest of the start.
        self.presenter.on_connect.append(self._on_presenter_connect)
        self.presenter.event_handlers.append(self._on_presenter_event)
        self.presenter.on_disconnect.append(lambda: self.lifecycle.event("presenter_disconnected"))
        self.presenter.start()
        self._fallback = self.loop.create_task(self._presenter_fallback())
        # The audio output (with an ASoC card's UCM setup and its silent warm-up stream,
        # about 0.6 s, which must finish before QEMU first opens the device) is chosen
        # in a worker thread while the steps below run; the launch waits for it. A PCI
        # sound card still being set up early in the boot is waited for first.
        audio_out = self.loop.create_task(self.choose_audio_output_when_ready())
        self.graphics.begin()                # host GL probe for R100 / OS X / G5 ATI Radeon (graphics.py)
        try:
            await self.updates.start()
        except Exception:   # never keep Mac OS from starting over Software Update
            log.exception("Software Update start failed")
            self.updates.unavailable = "Software Update couldn't start. Restart RetroBoot to try again."
        if self.mode == "normal":
            await self.apply_engine.apply_timezone()
        self._wifi_available = await self._detect_wifi()
        await self.airport.start()          # AirPort hook: bridge socket for the emulated card
        if not self._wifi_available and self.mode == "normal":
            self._wifi_task = self.loop.create_task(self._watch_wifi(), name="wifi-watch")
        if self.mode == "normal":
            await self.ensure_guest_isolation(force=True)
        await self.laptop.start()
        # the lid's low-power values an earlier hostd saved (lidpower.py)
        self.lidsleep.closed = self.laptop.lid_open is False
        self.lidpower.start(self.laptop.lid_open)
        await self.rotation.start()         # the tilt sensor, before the presenter's first display_config
        await self.battery.start()          # battery passthrough: power bridge socket (after the first battery read)
        # Bluetooth (BlueZ: power per bluetooth.enabled, the pairing agent, reconnects, the
        # setup assistant) starts beside the launch: bluetoothd reconnects paired keyboards
        # by itself, and waiting for it must never delay Mac OS.
        from .panel.bluetooth import assistant_prompt, assistant_update
        self.bluetooth.prompt_hook = lambda sess: assistant_prompt(self.panel, sess)
        self.bluetooth.assistant_hook = lambda stage, ctx: assistant_update(self.panel, stage, ctx)
        self._bluetooth_task = self.loop.create_task(self.bluetooth.start(), name="bluetooth-start")
        out = await audio_out
        pw_sink = (out or {}).get("pw_sink")
        kw = {"pw_sink": pw_sink} if pw_sink else {}
        await self.mixer.probe(out["card_id"] if out else None, (out or {}).get("mixer"),
                               detect_switch=True, **kw)
        if self.mixer.available:
            await self.apply_engine.push_volume()
        self._launch_ready.set()
        self.lifecycle.event("hostd_launch_ready")
        self._services_task = self.loop.create_task(self._start_services(), name="hostd-services")

    def _make_web(self):
        from .web.server import WebServer
        return WebServer(self)

    def _verify_package_early(self) -> None:
        try:
            self.package.verify()
        except Exception:   # reported by the launch's own check, with the panel's message
            pass
        try:
            m = self.supervisor.active_machine()
            if m is not None and (m.quadra or m.compact68k) and quadra.package_present(self.paths):
                self.package_m68k.verify()
            elif m is not None and m.g5 and g5.package_present(self.paths):
                self.package_g5.verify()
        except Exception:
            pass

    def package_for(self, machine) -> PackageCache:
        """The emulator package a Mac starts with."""
        if getattr(machine, "pippin", False) or getattr(machine, "oldworld", False):
            return self.package
        if getattr(machine, "g5", False):
            return self.package_g5
        if getattr(machine, "osx", False):
            return self.package_osx
        if getattr(machine, "quadra", False) or getattr(machine, "compact68k", False):
            return self.package_m68k
        return self.package

    async def _start_services(self) -> None:
        """What Mac OS doesn't need to start: the web server, the Modern Web Helper (a
        Python service started through systemd) and mDNS. They start once QEMU has been
        started, the boot has stopped at a panel or failed, or after ``services_wait_s``,
        so on a slow CPU they don't compete with the launch."""
        deadline = mono() + self.services_wait_s
        while mono() < deadline:
            task = self._boot_task
            if task is not None and (task.done() or self.supervisor.handle is not None):
                break
            await asyncio.sleep(0.1)
        else:
            self.lifecycle.event("hostd_services_after_wait", waited_s=self.services_wait_s)
        try:
            if self.mode == "normal":
                await self.webproxy.start()     # Modern Web Helper: follow network.web_proxy
            try:
                self.web.tls()
            except Exception:
                log.exception("TLS certificate unavailable")
            await self.web.start()
            if self.cfg.allow_network_tools:
                await self.mdns.start()
            if self.mode == "normal" and self.cfg.allow_network_tools:
                await self.printer.start()
                await self.usbshare.start()
            self.lifecycle.event("hostd_services_started")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("starting the web server, Modern Web Helper or mDNS failed")
            self.lifecycle.event("hostd_services_failed", error=f"{type(exc).__name__}: {exc}"[:200])

    async def _migrate_network_profiles(self) -> None:
        """Keyfiles of releases up to 0.2.0 sit in /etc on the root slot; move them to
        the data partition (NetworkManager reads only that directory now)."""
        moved = self.network.migrate_legacy_profiles(self.paths.nm_legacy_connections)
        if moved:
            self.lifecycle.event("network_profiles_migrated", count=moved)
            if self.network.enabled:
                await self.network.run(["nmcli", "connection", "reload"], timeout=15)

    @staticmethod
    async def _finish(tasks, timeout: float = 10.0) -> None:
        """Cancel ``tasks`` and let them end while the event loop still runs normally.

        Left for asyncio.run's (or a test's) final sweep, a task stopped inside
        create_subprocess_exec waits for ever: the sweep also cancels the transport's own
        _connect_pipes task, whose pending callbacks then never run, so the exit the
        cancelled launch waits for is never delivered (CPython 3.13 base_subprocess).  A
        stop during a launch then hung hostd, and the tests' teardown."""
        me = asyncio.current_task()
        tasks = [t for t in tasks if t is not None and t is not me and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    async def shutdown(self) -> None:
        self.stopping = True
        self.lifecycle.event("hostd_stop")
        self._fallback.cancel()
        # A launch in flight stops here, before the guest is stopped (it may have started one).
        await self._finish([self._boot_task])
        if self._services_task is not None and not self._services_task.done():
            self._services_task.cancel()
            try:
                await self._services_task
            except (asyncio.CancelledError, Exception):
                pass
        if self.cfg.dev and self.cfg.guest_runner == "subprocess" and self.supervisor.handle:
            await self.supervisor.handle.stop()
            try:
                await asyncio.wait_for(self.supervisor.exit_event.wait(), 20)
            except asyncio.TimeoutError:
                pass
        session_tasks = list(self.supervisor._tasks)
        self.supervisor._cancel_session()
        await self._finish(session_tasks)
        await self.updates.stop()
        if self._wifi_task is not None and not self._wifi_task.done():
            self._wifi_task.cancel()
        if self._boot_network_task is not None and not self._boot_network_task.done():
            self._boot_network_task.cancel()
        if self._tz_guess_task is not None and not self._tz_guess_task.done():
            self._tz_guess_task.cancel()
        if self._health_task is not None and not self._health_task.done():
            self._health_task.cancel()
        await self.airport.stop()           # AirPort hook
        await self.stop_win_share()
        await self.battery.stop()
        if self._bluetooth_task is not None and not self._bluetooth_task.done():
            self._bluetooth_task.cancel()
        await self.bluetooth.stop()
        await self.webproxy.stop()          # leaves the systemd unit running, like the guest
        await self.laptop.stop()
        # A guest that keeps running (hostd restart) keeps its placement; the next hostd adopts it.
        await self.lidsleep.stop()
        self.cpuplace.guest_stopped(restore=self.supervisor.handle is None)
        await self.rotation.stop()
        await self.printer.stop()
        await self.usbshare.stop()
        await self.mdns.stop()
        await self.remote.close()
        await self.presenter.stop()
        await self.web.stop()

    async def run(self) -> None:
        await self.start()
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            self.loop.add_signal_handler(sig, stop.set)
        await stop.wait()
        await self.shutdown()

    @property
    def guessed_timezone(self) -> str | None:
        return self._guessed_timezone

    async def guess_timezone(self, *, force: bool = False) -> str | None:
        """Best-effort network lookup for the likely IANA time zone after Wi-Fi/network setup."""
        if not force and self._guessed_timezone:
            return self._guessed_timezone
        if self.cfg.timezone_guess_urls is not None and len(self.cfg.timezone_guess_urls) == 0:
            return None
        try:
            addrs = await self.network.all_addresses()
        except Exception:
            addrs = []
        if not addrs:
            return None
        if self._tz_guess_task is not None and not self._tz_guess_task.done():
            if not force:
                return await self._tz_guess_task
            self._tz_guess_task.cancel()

        async def _run() -> str | None:
            from . import tzguess
            zone, source = await tzguess.guess_timezone(
                urls=self.cfg.timezone_guess_urls,
                ca_file=self.cfg.catalog_ca_file,
                allow_http=self.cfg.timezone_guess_allow_http,
            )
            if zone:
                self._guessed_timezone = zone
                self.lifecycle.event("timezone_guessed", zone=zone, source=source)
            return zone

        task = asyncio.get_running_loop().create_task(_run(), name="tz-guess")
        self._tz_guess_task = task
        try:
            return await task
        finally:
            if self._tz_guess_task is task and task.done():
                self._tz_guess_task = None

    def prefetch_timezone(self) -> None:
        """Warm the time zone guess in the background once network is available."""
        if self._guessed_timezone or self.stopping:
            return
        if self.cfg.timezone_guess_urls is not None and len(self.cfg.timezone_guess_urls) == 0:
            return
        if self.settings.state and self.settings.desired.get("system.timezone", "UTC") != "UTC":
            return
        if self.loop is None or self.loop.is_closed():
            return
        if self._tz_guess_task is not None and not self._tz_guess_task.done():
            return
        self.loop.create_task(self.guess_timezone(), name="tz-prefetch")

    @property
    def oobe_pending_path(self) -> Path:
        return self.paths.state / "oobe-pending.json"

    def oobe_pending(self) -> bool:
        return self.mode == "normal" and self.oobe_pending_path.is_file()

    def setup_timezone_confirmed(self) -> bool:
        if not self.oobe_pending():
            return False
        try:
            return read_json(self.oobe_pending_path, 4096).get("timezone_confirmed") is True
        except (OSError, ValueError, AttributeError):
            return False

    def confirm_setup_timezone(self) -> None:
        if self.oobe_pending():
            try:
                state = read_json(self.oobe_pending_path, 4096)
                if isinstance(state, dict):
                    state["timezone_confirmed"] = True
                    atomic_write_json(self.oobe_pending_path, state, 0o600)
            except (OSError, ValueError):
                log.warning("Could not save first-start progress")

    def complete_oobe(self) -> None:
        if self.oobe_pending_path.is_file():
            self.oobe_pending_path.unlink(missing_ok=True)
            self.lifecycle.event("oobe_completed")

    def _seed_from_install(self) -> None:
        """First start after installation: adopt the installer's seed and startup Mac.

        The installer writes one seed, ``RBDATA/config/install-seed.json``
        (``install-to-disk --seed``); installers before several Macs wrote it into the
        machine's directory, which is still read.  A startup Mac that is not installed
        (its download was skipped) falls back to the first Mac."""
        if not self.store.fresh:
            return
        changes: dict = {}
        good = {}
        seed_oobe: bool | None = None
        timezone_confirmed = False
        ms = self.machines.list()
        seeds = [self.paths.data / "config" / "install-seed.json"] + [m.dir / "install-seed.json" for m in ms]
        for seed in seeds:
            if seed.is_file():
                try:
                    data = read_json(seed, 65536)
                    for k, v in (data.get("settings") or {}).items():
                        if k in schema.BY_KEY:
                            changes[k] = v
                    if isinstance(data.get("oobe"), bool) and seed_oobe is None:
                        seed_oobe = data["oobe"]
                        timezone_confirmed = data.get("timezone_confirmed") is True
                    seed.rename(seed.with_name("install-seed.applied.json"))
                except (OSError, ValueError, AttributeError):
                    pass
        if "machine.active" not in changes and ms:
            changes["machine.active"] = ms[0].id
        if changes:
            ctx = schema.ValidationContext(machines=self.machines.ids(), host_modes=None, check_capabilities=False)
            for k, v in changes.items():
                try:
                    schema.validate_changes(self.settings.desired, {k: v}, ctx)
                    good[k] = v
                except schema.ValidationError:
                    pass
            if "machine.active" not in good and ms:
                good["machine.active"] = ms[0].id
            if good:
                self.settings.set_desired_and_applied(good, ctx)
                if "display.graphics" in good:
                    self.graphics.sync_selection(self.supervisor.active_machine(), changed=True)
                self.lifecycle.event("install_seed_applied", keys=sorted(good))
        is_rpi = self.platform.is_raspberry_pi or getattr(self.platform, "image_model", None) is not None
        if self.mode == "normal" and (
            seed_oobe is True
            or (is_rpi and not ms and seed_oobe is not False)
        ):
            atomic_write_json(self.oobe_pending_path, {
                "created": wall(), "board": self.platform.board,
                "timezone_confirmed": timezone_confirmed and "system.timezone" in good,
            }, 0o600)
            self.lifecycle.event("oobe_scheduled", preloaded=bool(ms), board=self.platform.board)


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, dict]:
    ap = argparse.ArgumentParser(prog="retroboot-hostd", description="RetroBoot host service")
    ap.add_argument("--root", default=os.environ.get("RETROBOOT_ROOT", "/"),
                    help="prefix for every RetroBoot path (tests and development)")
    ap.add_argument("--config", help="hostd JSON configuration (default <root>/etc/retroboot/hostd.json)")
    ap.add_argument("--installer", action="store_true",
                    help="run the installer flow (also RETROBOOT_MODE=installer or retroboot.mode=installer "
                         "on the kernel command line)")
    ap.add_argument("--dev", action="store_true", help="development mode: no poweroff/reboot/hostname changes")
    ap.add_argument("--guest-runner", choices=("systemd", "subprocess"))
    ap.add_argument("--display-backend", choices=("retroboot", "vnc"))
    ap.add_argument("--content-probe", action="store_true", default=None,
                    help="derive guest_content from QMP screendumps (development without a presenter)")
    ap.add_argument("--http-port", type=int)
    ap.add_argument("--https-port", type=int)
    ap.add_argument("--https-bind")
    ap.add_argument("--qemu-package")
    ap.add_argument("--qemu-osx-package", help="the separate OS X emulator package (default <lib>/qemu-osx)")
    ap.add_argument("--qemu-m68k-package", help="the 68k emulator package (default <lib>/qemu-m68k)")
    ap.add_argument("--web-static")
    ap.add_argument("--installer-dir")
    ap.add_argument("--catalog-url")
    ap.add_argument("--poweroff-hook", help="command run instead of systemctl poweroff (development)")
    ap.add_argument("--reboot-hook")
    ap.add_argument("--no-host-tools", action="store_true", help="never call ip/nmcli/amixer/mount (tests)")
    ap.add_argument("--no-journal", action="store_true")
    ap.add_argument("--guest-content-timeout", type=float)
    ap.add_argument("--handoff-deadline", type=float)
    ap.add_argument("--presenter-fallback", type=float)
    ap.add_argument("--log-level")
    a = ap.parse_args(argv)
    ov = {"mode": "installer" if a.installer else None, "dev": True if a.dev else None,
          "guest_runner": a.guest_runner, "display_backend": a.display_backend, "content_probe": a.content_probe,
          "http_port": a.http_port, "https_port": a.https_port, "https_bind": a.https_bind,
          "qemu_package": a.qemu_package, "qemu_m68k_package": a.qemu_m68k_package,
          "qemu_osx_package": a.qemu_osx_package,
          "web_static": a.web_static, "installer_dir": a.installer_dir,
          "catalog_url": a.catalog_url,
          "poweroff_cmd": shlex.split(a.poweroff_hook) if a.poweroff_hook is not None else None,
          "reboot_cmd": shlex.split(a.reboot_hook) if a.reboot_hook is not None else None,
          "allow_network_tools": False if a.no_host_tools else None, "journal": False if a.no_journal else None,
          "guest_content_timeout": a.guest_content_timeout, "handoff_deadline": a.handoff_deadline,
          "presenter_fallback_start": a.presenter_fallback, "log_level": a.log_level}
    return a, ov


def main(argv: list[str] | None = None) -> int:
    a, ov = parse_args(argv)
    cfg = Config.load(root=a.root, config_file=a.config, overrides=ov, migrate=True)
    if cfg.dev and ov.get("guest_runner") is None and cfg.guest_runner == "systemd" and os.geteuid() != 0:
        cfg.guest_runner = "subprocess"
    app = Hostd(cfg)
    app.settings.store.load()
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if cfg.dev or not cfg.journal:
        handlers.append(logging.FileHandler(cfg.paths.hostd_log))
    flt = RedactingFilter(app.redactor)
    for h in handlers:
        h.addFilter(flt)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=getattr(logging, cfg.log_level.upper(), logging.INFO), handlers=handlers, force=True)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    log.info("hostd %s starting (mode=%s root=%s runner=%s display=%s)", __version__, cfg.mode, cfg.root,
             cfg.guest_runner, cfg.display_backend)
    for note in getattr(cfg, "config_notes", []):
        log.warning("configuration: %s", note)
    if app.lab_auth is not None:
        log.info("lab HTTP auth on for %s (hostd.json lab_http_auth_file)", app.lab_auth.base_url)
    asyncio.run(app.run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
