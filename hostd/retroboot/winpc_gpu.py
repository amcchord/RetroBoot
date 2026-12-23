"""AC performance policy for Radeon guests on the tested Intel UHD 620.

The i915 driver can stay at its 300 MHz minimum during full-screen page
flips. Keep the kernel's maximum and thermal management in control.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

log = logging.getLogger("retroboot.winpc_gpu")
MARKER = Path("/run/retroboot/guest/uhd620-minimum")
SYS = Path("/sys")
STOCK = 300
PLAY = 600


def radeon(argv: list[str]) -> bool:
    return any(flag == "-device" and arg.startswith("ati-vga,id=rv,model=rv100,")
               for flag, arg in zip(argv, argv[1:]))


def _card(sys: Path) -> Path | None:
    drm = sys / "class/drm"
    node = drm / "renderD128"
    card = drm / "card0"
    dev = card / "device"
    if (not node.exists() or not dev.exists() or
            not dev.samefile(node / "device") or
            (dev / "driver").resolve().name != "i915" or
            (dev / "vendor").read_text().strip() != "0x8086" or
            (dev / "device").read_text().strip() != "0x5917"):
        return None
    return card


def _on_ac(sys: Path) -> bool:
    try:
        ac = sys / "class/power_supply/AC"
        return ((ac / "type").read_text().strip() == "Mains" and
                (ac / "online").read_text().strip() == "1")
    except OSError:
        return False


def restore(sys: Path = SYS, marker: Path = MARKER) -> None:
    """Also used by the guest service after an interrupted launcher."""
    if not marker.is_file():
        return
    try:
        card = _card(sys)
        if not card:
            return
        minimum = card / "gt_min_freq_mhz"
        # Respect a new setting from a separate power manager.
        if int(minimum.read_text()) == PLAY:
            minimum.write_text(f"{STOCK}\n")
        marker.unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        log.warning("Could not restore the Intel GPU minimum. %s", exc)


async def during_guest(proc, sys: Path = SYS, marker: Path = MARKER) -> None:
    """Apply only to a stock minimum. Leave battery operation unchanged."""
    try:
        card = _card(sys)
        if not card:
            return
        minimum = card / "gt_min_freq_mhz"
        restore(sys, marker)
        while proc.returncode is None:
            if not _on_ac(sys):
                restore(sys, marker)
            elif marker.exists():
                if int(minimum.read_text()) != PLAY:
                    return
            elif int(minimum.read_text()) != STOCK:
                return
            elif int((card / "gt_max_freq_mhz").read_text()) >= PLAY:
                # Record ownership before the write, even if systemd has
                # to terminate the launcher between these two operations.
                marker.touch(mode=0o600, exist_ok=False)
                minimum.write_text(f"{PLAY}\n")
            await asyncio.sleep(2)
    except (OSError, ValueError) as exc:
        log.warning("Intel guest GPU policy unavailable. %s", exc)
    finally:
        restore(sys, marker)


if __name__ == "__main__":
    restore()
