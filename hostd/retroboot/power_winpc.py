"""Clean shutdown & Ctrl+Alt+Del power helpers for Classic Windows PC guests.

* ``win98``: ACPI ``system_powerdown`` via QMP; optional Start-menu fallback if ACPI
  does not begin shutdown in time.
* ``win95``: Start-menu shutdown (``Ctrl+Esc`` -> ``U`` -> ``Return``) / APM flow.
* ``win311``: Program Manager ``Alt+F4`` -> ``Return`` confirmation + clean exit.
* ``send_ctrl_alt_del``: Sends PS/2 / AT ``ctrl+alt+delete`` via QMP ``send-key``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("retroboot.power_winpc")

KEY_DELAY_S = 0.25
# During startup, 3.11's Exit Windows dialog and 95's Start menu can
# miss the next key if it arrives just 250 ms after the shortcut.
SHELL_DELAY_S = 1.2


async def send_ctrl_alt_del(qmp: Any) -> dict[str, Any]:
    """Send Ctrl+Alt+Del directly to the active Windows PC guest via QMP."""
    if qmp is None or not getattr(qmp, "connected", False):
        raise RuntimeError("Guest QMP control is not connected.")
    await qmp.send_key("ctrl", "alt", "delete")
    return {"ok": True, "action": "send-cad"}


async def shutdown_win98(qmp: Any, *, use_start_fallback: bool = False) -> dict[str, Any]:
    """Request clean ACPI shutdown on Windows 98 SE via QMP ``system_powerdown``."""
    await qmp.execute("system_powerdown")
    if use_start_fallback:
        await asyncio.sleep(KEY_DELAY_S)
        await qmp.send_key("ctrl", "esc")
        await asyncio.sleep(KEY_DELAY_S)
        await qmp.tap_key("u")
        await asyncio.sleep(KEY_DELAY_S)
        await qmp.tap_key("ret")
    return {"method": "acpi_powerdown", "profile": "win98", "fallback_keys": use_start_fallback}


async def shutdown_win95(qmp: Any) -> dict[str, Any]:
    """Request clean shutdown on Windows 95 via Start menu (Ctrl+Esc -> U -> Enter)."""
    await qmp.send_key("ctrl", "esc")
    await asyncio.sleep(SHELL_DELAY_S)
    await qmp.tap_key("u")
    await asyncio.sleep(KEY_DELAY_S)
    await qmp.tap_key("ret")
    return {"method": "start_menu_apm", "profile": "win95"}


async def shutdown_win311(qmp: Any) -> dict[str, Any]:
    """Request clean exit on Windows for Workgroups 3.11 (Program Manager Alt+F4 -> Enter)."""
    await qmp.send_key("alt", "f4")
    await asyncio.sleep(SHELL_DELAY_S)
    await qmp.tap_key("ret")
    return {"method": "progman_alt_f4", "profile": "win311"}


async def request_shutdown(qmp: Any, profile: str = "win98", *,
                           use_start_fallback: bool = False) -> dict[str, Any]:
    """Dispatch the profile-specific clean shutdown sequence for ``win311`` / ``win95`` / ``win98``."""
    if qmp is None or not getattr(qmp, "connected", False):
        raise RuntimeError("Guest QMP control is not connected.")
    prof = str(profile or "win98").strip().lower()
    if prof == "win311":
        return await shutdown_win311(qmp)
    if prof == "win95":
        return await shutdown_win95(qmp)
    return await shutdown_win98(qmp, use_start_fallback=use_start_fallback)
