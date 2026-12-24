"""Settings apply engine.

* Live settings are pushed to their adapters immediately on apply: presenter
  ``display_config``/``input_config``, ALSA volume, web listener on/off and
  the hostname.
* ``display.host_mode`` (confirm 15 s) records the previous value; if nobody
  confirms in time (panel "Keep" or ``POST /settings/confirm``) the previous
  value is restored and pushed again.  A pending confirmation found at startup
  is reverted immediately (the user never confirmed it).
* Restart-class settings are applied immediately when no guest is running;
  otherwise they wait for an explicit Apply and Restart, which then uses the
  ordinary clean restart path.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from . import display as dpolicy, schema, winpc
from .battery import SHUTDOWN_SETTING
from .jobs import Job, JobFailed
from .settings import StaleRevision
from .util import wall

if TYPE_CHECKING:
    from .hostd import Hostd

log = logging.getLogger("retroboot.apply")

DISPLAY_KEYS = ("display.pixel_scale", "display.guest_size", "display.scaling", "display.host_mode",
                "display.primary", "display.main_port", "display.second_mode", "display.second_scaling",
                "display.arrangement", "display.rotation", "display.rotation_lock")
# What GRUB's background (rb-bootdisplay) depends on: the grid, the orientation and the startup indicator.
BOOT_DISPLAY_KEYS = ("display.pixel_scale", "display.guest_size", "display.rotation", "startup.progress_indicator")
INPUT_KEYS = ("input.swap_command_option", "input.recovery_chord", "input.pointer_speed",
              "input.mouse_dpi", "input.touch_gestures", "input.touch_transform", "input.gamepad_mode",
              "input.natural_scroll", "input.tap_to_click",
              "input.pippin_stick_mode", "input.pippin_keyboard_mode", "input.pippin_gamepad_map")
SET_CONFIG_KEYS = ("input.gamepad_mode", "input.natural_scroll",
                   "input.pippin_stick_mode", "input.pippin_keyboard_mode", "input.pippin_gamepad_map")


class ApplyEngine:
    def __init__(self, app: "Hostd"):
        self.app = app
        self.settings = app.settings
        self._confirm_task: asyncio.Task | None = None
        self.pushed_display: dict | None = None     # the last display_config sent

    # -- pushes ------------------------------------------------------------------
    def _display_machine(self):
        sup = getattr(self.app, "supervisor", None)
        try:
            return sup.active_machine() if sup is not None else None
        except Exception:  # noqa: BLE001 - no machine registry yet
            return None

    def display_family(self) -> str | None:
        """Family of the applied startup machine."""
        return getattr(self._display_machine(), "family", None)

    def display_depends_on_mode(self) -> bool:
        machine = self._display_machine()
        return (dpolicy.is_68k(getattr(machine, "family", None))
                or self.settings.applied.get("display.graphics") == "ati-radeon"
                or winpc.native_311(machine)
                or dpolicy.osx_target(machine, None, self.settings.applied) is not None)

    def display_config(self) -> dict:
        a = self.settings.applied
        machine = self._display_machine()
        family = getattr(machine, "family", None)
        display = getattr(getattr(self.app, "presenter", None), "display", None)
        mode = (display or {}).get("mode")
        ps = a["display.pixel_scale"]
        if mode:
            # A 68k Mac at a pixel size only it allows (2x on 1024 x 768 gives 512 x 384): the
            # presenter keeps its 640 x 480 grid and draws the fixed Mac screen at that factor.
            ps = dpolicy.presenter_pixel_scale(int(mode[0]), int(mode[1]), ps, family)
        gs = dpolicy.presenter_guest_size(display, a["display.guest_size"], a["display.pixel_scale"], family)
        # The G5 Radeon builds its EDID from the presenter's connect-time
        # resize. Use the same timing as firmware, even with a 2x panel.
        osx = dpolicy.osx_target(machine, display, a)
        gs = osx or gs
        # Anchor the checkerboard and indicator to the Radeon firmware mode.
        ati = self.app.graphics.startup_guest_size() if getattr(self.app, "graphics", None) else None
        # The presenter normally sends a resize at connect. Win16 must keep
        # the startup mailbox intact until its display driver reads it.
        # Pending adapter changes must not send Radeon widths to a running
        # VGA driver. Select the new adapter only at the next clean start.
        sup = getattr(self.app, "supervisor", None)
        running = getattr(sup, "active", False) and getattr(sup, "family", None) == "winpc"
        current = getattr(self.app.graphics, "running_winpc_radeon", None) if running else None
        panel_modes = winpc.panel_modes(machine, radeon=current)
        boot_only = winpc.native_311(machine)
        if boot_only:
            gs = dpolicy.win311_geometry(display, a.get("display.win311_size", "auto"), a["display.pixel_scale"])
        return {**({"win311_boot": True} if boot_only else {}),
                **({"osx_auto": True} if osx else {}),
                **({"radeon_panel_modes": [list(m) for m in panel_modes]} if panel_modes else {}),
                "scaling": a["display.scaling"],
                "pixel_scale": "auto" if ps == "auto" else int(ps),
                "guest_size": ati or (list(gs) if gs else None),
                "host_mode": schema.parse_host_mode(a["display.host_mode"]),
                "primary": a.get("display.primary", "internal"),
                "main_port": a.get("display.main_port", "auto"),
                "second_mode": schema.parse_host_mode(a.get("display.second_mode", "auto")),
                "second_scaling": a.get("display.second_scaling", "integer"),
                "arrangement": a.get("display.arrangement", "left"),
                # display.rotation: a fixed one, or "auto" (orientation.Rotation: the tilt sensor)
                "rotation": self.app.rotation.target() if getattr(self.app, "rotation", None) else
                int(a["display.rotation"]) if a.get("display.rotation", "auto") != "auto" else 0}

    def input_config(self) -> dict:
        a = self.settings.applied
        cfg = self.app.cfg
        tt = getattr(cfg, "touch_transform", "") or a.get("input.touch_transform", "none")
        out = {"swap_command_option": a["input.swap_command_option"],
               "recovery_chord": a["input.recovery_chord"],
               "pointer_speed": a["input.pointer_speed"],
               "legacy_mouse": a["input.legacy_mouse"],
               "mouse_dpi": a["input.mouse_dpi"],
               "touch_gestures": a.get("input.touch_gestures", True),
               "touch_transform": tt,
               "tap_to_click": a.get("input.tap_to_click", True)}
        # Gemini PDA: its keyboard's keycaps (presenter gemkbd.c); lab: touchscreen axes.
        plat = getattr(self.app, "platform", None)
        if plat is not None and plat.is_gemini:
            out["keyboard_layout"] = (getattr(cfg, "gemini_keyboard", "") or "us").lower()
        return out

    async def push_display(self) -> bool:
        cfg = self.display_config()
        self.pushed_display = cfg
        return await self.app.presenter.try_request("display_config", **cfg) is not None

    async def push_input(self) -> bool:
        return await self.app.presenter.try_request("input_config", **self.input_config()) is not None

    def set_config_payload(self) -> dict:
        a = self.settings.applied
        active_id = a.get("machine.active")
        machines = getattr(self.app, "machines", None)
        m = machines.get(active_id) if (machines is not None and active_id) else None
        guest_family = m.family if m is not None else "powermac"
        raw_mode = a.get("input.gamepad_mode", "arrows")
        gamepad_mode = "off" if raw_mode == "off" else ("pippin" if guest_family == "pippin" else raw_mode)
        return {
            "gamepad_mode": gamepad_mode,
            "pippin_stick_mode": a.get("input.pippin_stick_mode", "bothTrackball"),
            "pippin_gamepad_map": dict(a.get("input.pippin_gamepad_map") or {}),
            "pippin_keyboard_mode": bool(a.get("input.pippin_keyboard_mode", True)),
            "guest_family": guest_family,
            "natural_scroll": bool(a.get("input.natural_scroll", False)),
        }

    async def push_set_config(self) -> bool:
        return await self.app.presenter.try_request("set_config", **self.set_config_payload()) is not None

    async def push_presenter(self) -> None:
        # The startup indicator's config first: a display change below re-enters
        # the checkerboard, which is when the presenter takes it.
        await self.app.startup.push_config()
        await self.push_display()
        await self.push_input()
        await self.push_set_config()

    async def push_volume(self) -> bool:
        ok = await self.app.mixer.set_volume(self.settings.applied["audio.volume"])
        if ok and getattr(self.app, "laptop", None) is not None:
            self.app.laptop.muted = False
        return ok

    async def sync_audio_output(self, output: str | None = None) -> bool:
        fn = getattr(self.app, "sync_audio_output", None)
        if fn is None:
            return False
        return bool(await fn(output))

    async def apply_live_keys(self, keys: list[str]) -> dict:
        results = {}
        if SHUTDOWN_SETTING in keys:
            await self.app.laptop.policy_changed()
            results["battery_shutdown"] = self.app.laptop.shutdown_enabled
        if any(k in DISPLAY_KEYS for k in keys):
            if getattr(self.app, "rotation", None) is not None:
                await self.app.rotation.sync()      # follow the tilt sensor or not
            results["display"] = await self.push_display()
        if "startup.progress_indicator" in keys:
            await self.app.startup.push_config()   # applies from the next startup
            results["startup"] = self.app.startup.enabled
        if any(k in BOOT_DISPLAY_KEYS for k in keys):
            results["boot_display"] = await self.update_boot_display(why=",".join(k for k in keys
                                                                              if k in BOOT_DISPLAY_KEYS))
        if any(k in INPUT_KEYS for k in keys):
            results["input"] = await self.push_input()
            if any(k in SET_CONFIG_KEYS for k in keys):
                results["set_config"] = await self.push_set_config()
        if "audio.volume" in keys:
            results["volume"] = await self.push_volume()
        if "audio.startup_chime" in keys:
            results["startup_chime"] = self.settings.applied.get("audio.startup_chime", "auto")
        if any(k in ("printer.enabled", "printer.target", "printer.keep_pdf") for k in keys) \
                and getattr(self.app, "printer", None) is not None:
            results["printer"] = await self.app.printer.sync()
        if "usb_share.enabled" in keys and getattr(self.app, "usbshare", None) is not None:
            results["usb_share"] = await self.app.usbshare.sync()
        if "management.web" in keys:
            await self.app.web.sync_listeners()
            results["web"] = self.settings.applied["management.web"]
            # Stopping the listener leaves open connections alone: end screen streams too.
            if results["web"] == "off" and getattr(self.app, "remote", None) is not None:
                await self.app.remote.disconnect_all("web-management-off", "Web management was turned off on "
                                                                           "the RetroBoot computer.")
        if "management.hostname" in keys:
            results["hostname"] = await self.app.network.set_hostname(self.settings.applied["management.hostname"])
        if any(k.startswith("network.web_proxy") for k in keys):
            # Modern Web Helper: start, reload or stop at once; Mac OS keeps running.
            results["web_proxy"] = (await self.app.webproxy.sync("settings")).get("state")
        if "bluetooth.enabled" in keys and getattr(self.app, "bluetooth", None) is not None:
            # The radio follows the setting at once (rfkill-friendly); pairings stay.
            results["bluetooth"] = await self.app.bluetooth.sync_power("setting")
        if "remote.screen" in keys and getattr(self.app, "remote", None) is not None:
            await self.app.remote.apply_setting()
            results["remote"] = self.settings.applied["remote.screen"]
        if "machine.cpu_limit" in keys and callable(getattr(self.app, "sync_cpu_limit", None)):
            results["cpu_limit"] = await self.app.sync_cpu_limit("setting")
        if "media.cd" in keys and getattr(self.app, "supervisor", None) is not None and self.app.supervisor.active:
            fn = getattr(self.app, "live_cd_apply", None)
            if callable(fn):
                from .media import MediaError
                try:
                    results["media_cd"] = await fn(self.settings.applied.get("media.cd", "none"))
                except MediaError as exc:
                    if exc.code == "not-supported":
                        results["media_cd"] = {"pending_restart": True}
                    else:
                        raise JobFailed(exc.message, None, exc.code) from exc
        if any(k.startswith("developer.") for k in keys):
            from . import devaccess
            results["developer_ssh"] = await devaccess.sync_ssh(
                self.app.paths, self.settings.applied, self.app.cfg, lifecycle=self.app.lifecycle
            )
        return results

    async def update_boot_display(self, why: str = "display.pixel_scale") -> bool:
        """Persist the grid and the startup indicator through cold boots:
        rb-bootdisplay rewrites GRUB's display.cfg and background from the
        applied display settings, the desired next Mac, the presenter's display.json and the startup timing
        model, and GRUB passes them to the splash and presenter (4.4, 4.4.1)."""
        cmd = self.app.cfg.bootdisplay_cmd
        scale = self.settings.applied["display.pixel_scale"]
        plat = getattr(self.app, "platform", None)
        if plat is not None and plat.is_gemini:
            # No GRUB, display.cfg or ESP: LK boots the Android boot.img (p22) and the root is a
            # bind mount; the presenter takes its defaults at every start.
            self.app.lifecycle.event("boot_display_update", pixel_scale=scale, why=why, skipped="no GRUB")
            return False
        if plat is not None and plat.is_raspberry_pi and getattr(self.app, "mode", None) == "installer":
            # The live installer's /boot/firmware would be some other disk's boot partition (the
            # medium has none by that name); install-to-disk writes the installed one's cmdline.txt
            # with the install seed (ARCHITECTURE 8.2).
            self.app.lifecycle.event("boot_display_update", pixel_scale=scale, why=why, skipped="installer")
            return False
        if not cmd:
            self.app.lifecycle.event("boot_display_update", pixel_scale=scale, why=why, dev_hook=True)
            return False
        from .util import run as run_cmd
        # A display setting or a new monitor can change Radeon geometry
        # without a card change or another Mac launch.
        if why != "display.graphics" and getattr(self.app, "graphics", None) is not None:
            self.app.graphics.write_startup_hint()
        rc, _, err = await run_cmd(cmd, timeout=30)
        self.app.lifecycle.event("boot_display_update", pixel_scale=scale, why=why, ok=rc == 0,
                                 error=err.strip()[:120] if rc else None)
        return rc == 0

    async def apply_timezone(self) -> bool:
        """Host side of system.timezone (QEMU gets TZ from guest-launcher)."""
        cmd = self.app.cfg.timezone_cmd
        tz = self.settings.applied["system.timezone"]
        if not cmd:
            return False
        from .util import run as run_cmd
        rc, _, err = await run_cmd(cmd + [tz], timeout=20)
        self.app.lifecycle.event("timezone_set", zone=tz, ok=rc == 0, error=err.strip()[:120] if rc else None)
        return rc == 0

    async def apply_restart_keys(self, keys: list[str]) -> None:
        """Host adapters for restart-class keys at the moment they become applied."""
        if "machine.active" in keys or "display.graphics" in keys:
            sync = getattr(getattr(self.app, "graphics", None), "sync_selection", None)
            if sync:
                sync(self._display_machine(), changed="display.graphics" in keys)
        if "input.legacy_mouse" in keys:
            await self.push_input()
        if "machine.active" in keys:
            await self.app.startup.push_config()
            await self.push_set_config()
            await self.push_display()       # a 68k Mac's screen can be 512 x 384 (display.py)
            await self.update_boot_display(why="startup disk")
        elif any(key in keys for key in ("display.win311_size", "display.pixel_scale", "display.winpc_3d")):
            await self.push_display()
            if "display.pixel_scale" in keys:
                await self.update_boot_display()
        if "system.timezone" in keys:
            await self.apply_timezone()
        if "display.graphics" in keys and getattr(self.app, "graphics", None) is not None \
                and not self.app.supervisor.active:
            # Mac OS is stopped: GRUB's background and the presenter's startup geometry
            # follow the card now (a restart re-syncs in the launch hook instead, so a
            # running Mac OS is never resized on its way down).
            await self.app.graphics.sync_startup()
        if "audio.output" in keys:
            await self.sync_audio_output()

    async def apply_pending_restart(self, reason: str) -> list[str]:
        """Restart-class changes waiting for Mac OS to restart (the startup Mac chosen
        while Mac OS runs, 3D acceleration, sound: "takes effect when Mac OS restarts")
        become applied just before Mac OS starts again, whatever starts it: its own
        Restart, Recovery's Restart, a relaunch. Apply and Restart has already applied
        them. A startup Mac that was removed meanwhile is not applied (the current one
        starts)."""
        keys = self.settings.pending_by_policy(win311_native=winpc.native_311(self._display_machine()))[schema.GUEST_RESTART]
        if "machine.active" in keys and self.app.machines.get(self.settings.desired.get("machine.active")) is None:
            keys = [k for k in keys if k != "machine.active"]
        if not keys:
            return []
        self.settings.mark_applied(keys)
        await self.apply_restart_keys(keys)
        self.app.lifecycle.event("settings_applied", revision=self.settings.revision, keys=keys,
                                 pending_restart=[], origin=f"mac-os-start:{reason}")
        return keys

    async def startup(self) -> None:
        """Called once at start: revert unconfirmed changes, apply host-reboot keys."""
        if self.settings.pending_confirm:
            prev = self.settings.revert_pending_confirm()
            self.app.lifecycle.event("settings_reverted", keys=sorted(prev), why="unconfirmed before restart")
        reboot_keys = self.settings.pending_by_policy()[schema.HOST_REBOOT]
        if reboot_keys:
            self.settings.mark_applied(reboot_keys)
        from . import devaccess
        await devaccess.sync_ssh(
            self.app.paths, self.settings.applied, self.app.cfg, lifecycle=self.app.lifecycle
        )

    # -- apply ---------------------------------------------------------------------
    async def apply(self, revision, restart: bool, job: Job | None, origin: str = "web") -> dict:
        self.settings.check_revision(revision)
        pending = self.settings.pending_by_policy(win311_native=winpc.native_311(self._display_machine()))
        live = pending[schema.LIVE]
        restart_keys = pending[schema.GUEST_RESTART]
        result: dict = {"revision": self.settings.revision, "applied": [], "pending_restart": [],
                        "pending_reboot": pending[schema.HOST_REBOOT], "confirm": None}
        if live:
            confirm_keys = [k for k in live if schema.BY_KEY[k].confirm]
            previous = {k: self.settings.applied[k] for k in confirm_keys}
            prev_media_cd = self.settings.applied.get("media.cd", "none")
            self.settings.mark_applied(live)
            try:
                result["adapters"] = await self.apply_live_keys(live)
            except JobFailed:
                if "media.cd" in live:
                    self.settings.applied["media.cd"] = prev_media_cd
                    self.settings.store.save()
                raise
            if "media.cd" in live and (result.get("adapters") or {}).get("media_cd", {}).get("pending_restart"):
                # Running QEMU lacks live removable cd0 control: keep previous applied value and
                # defer media.cd into restart_keys so restart=True restarts cleanly with the new CD.
                self.settings.applied["media.cd"] = prev_media_cd
                self.settings.store.save()
                live = [k for k in live if k != "media.cd"]
                if "media.cd" not in restart_keys:
                    restart_keys = list(restart_keys) + ["media.cd"]
            result["applied"] += live
            if confirm_keys:
                seconds = self.app.cfg.confirm_seconds or max(schema.BY_KEY[k].confirm for k in confirm_keys)
                self.settings.begin_confirm(previous, seconds)
                self._start_confirm_timer(seconds)
                result["confirm"] = {"keys": confirm_keys, "seconds": seconds}
                self.app.lifecycle.event("settings_confirm_started", keys=confirm_keys, seconds=seconds, origin=origin)
                # The 15 s Keep/Revert alert appears on this computer only for changes made
                # here; a change from the web is confirmed on the web and, if it is not,
                # reverts without leaving an alert that blocks Mac OS on this computer.
                if origin == "panel":
                    self.app.loop.create_task(self.app.panel.show_keep_setting(seconds))
        sup = self.app.supervisor
        if restart_keys:
            if "machine.active" in restart_keys:
                # Even when the running Mac keeps its old profile until Restart,
                # the next cold boot belongs to the selected Mac. Persist its
                # preboot style now so a host restart cannot flash the old one.
                await self.update_boot_display(why="startup disk choice")
            if "audio.output" in restart_keys and sup.active and not restart:
                await self.sync_audio_output(self.settings.desired.get("audio.output", "auto"))
            if not sup.active:
                self.settings.mark_applied(restart_keys)
                result["applied"] += restart_keys
                await self.apply_restart_keys(restart_keys)
            elif restart:
                self.settings.mark_applied(restart_keys)
                result["applied"] += restart_keys
                await self.apply_restart_keys(restart_keys)
                result["restarting"] = True
            else:
                result["pending_restart"] = restart_keys
        self.app.lifecycle.event("settings_applied", revision=self.settings.revision, keys=result["applied"],
                                 pending_restart=result["pending_restart"], origin=origin)
        if result.get("restarting"):
            if job:
                job.update(0.2, "Restarting to apply the changes…")
            res = await sup.job_clean(job, "restart", poweroff=False) if job else None
            result["restart"] = res
        return result

    # -- timed confirmation ------------------------------------------------------------
    def _start_confirm_timer(self, seconds: float) -> None:
        if self._confirm_task and not self._confirm_task.done():
            self._confirm_task.cancel()
        self._confirm_task = self.app.loop.create_task(self._confirm_wait(seconds))

    async def _confirm_wait(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        if self.settings.pending_confirm:
            prev = self.settings.revert_pending_confirm()
            await self.apply_live_keys(sorted(prev))
            self.settings.last_confirm = {"result": "reverted", "outcome": "reverted", "reason": "timeout", "keys": sorted(prev),
                                          "at": wall(), "origin": None}
            self.app.lifecycle.event("settings_reverted", keys=sorted(prev), why="not confirmed in time",
                                     values=prev)
            await self.app.panel.on_setting_reverted(sorted(prev))

    async def confirm(self, origin: str) -> dict:
        pc = self.settings.pending_confirm
        self.settings.confirm()  # raises NothingToConfirm
        if self._confirm_task and not self._confirm_task.done():
            self._confirm_task.cancel()
        self.settings.last_confirm = {"result": "confirmed", "outcome": "kept", "reason": "requested", "keys": pc["keys"] if pc else [], "at": wall(),
                                      "origin": origin}
        self.app.lifecycle.event("settings_confirmed", keys=pc["keys"] if pc else None, origin=origin)
        await self.app.panel.on_setting_confirmed()
        return {"revision": self.settings.revision}

    async def revert_now(self, origin: str) -> dict:
        if not self.settings.pending_confirm:
            return {"revision": self.settings.revision}
        prev = self.settings.revert_pending_confirm()
        if self._confirm_task and not self._confirm_task.done():
            self._confirm_task.cancel()
        await self.apply_live_keys(sorted(prev))
        self.settings.last_confirm = {"result": "reverted", "outcome": "reverted", "reason": "requested", "keys": sorted(prev), "at": wall(),
                                      "origin": origin}
        self.app.lifecycle.event("settings_reverted", keys=sorted(prev), why="reverted by user", origin=origin)
        return {"revision": self.settings.revision}

    async def change_and_apply(self, changes: dict, restart: bool = False, origin: str = "panel") -> dict:
        """Panel convenience: PATCH then apply on the current revision."""
        rev = self.settings.revision
        new_rev = self.settings.patch(rev, changes, self.app.validation_context())
        return await self.apply(new_rev, restart, None, origin)
