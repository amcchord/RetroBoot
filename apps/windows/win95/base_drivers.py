"""Shared helpers used by the Deluxe image builder."""
from __future__ import annotations

import re
import time
from pathlib import Path
from build_win95 import _handle_pnp_step
from qemu_harness import QemuSession


def _settle_pnp(q: QemuSession, work_dir: Path, *, tag_prefix: str = "pnp", timeout: float = 180.0) -> None:
    id_entered = [True]
    clean_hits = 0
    last_tag = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        txt = q.ocr(ppm_path=work_dir / f"{tag_prefix}_poll.ppm", psm=6)
        if re.search(r"problem with.*display settings|adapter type is incorrect|error has occurred in your program|performed an illegal operation", txt, re.I):
            q.send_key(["ret"], hold_ms=120)
            time.sleep(2.0)
            continue
        if re.search(r"Display Properties", txt, re.I) and re.search(r"Settings|Color palette|Desktop area", txt, re.I):
            # Fallback opened directly to Settings: bump Desktop area to 800 by 600 and apply
            q.send_key(["alt", "d"], hold_ms=120)
            time.sleep(0.25)
            for _ in range(6):
                t2 = q.ocr(ppm_path=work_dir / f"{tag_prefix}_res.ppm", psm=6)
                if re.search(r"800\s*by\s*600", t2, re.I):
                    break
                q.send_key(["right"], hold_ms=120)
                time.sleep(0.35)
            q.send_key(["ret"], hold_ms=120)
            time.sleep(2.0)
            continue
        tag = _handle_pnp_step(q, txt, id_entered=id_entered)
        if tag != last_tag:
            print(f"[{tag_prefix}] {tag}: {' | '.join(l.strip() for l in txt.splitlines() if l.strip())[:160]}", flush=True)
            last_tag = tag
        if tag == "idle":
            hits = sum(
                1
                for pat in (r"My Computer", r"Recycle Bin", r"Network\s*Neighborhood", r"The Internet", r"Online\s*Services", r"\bStart\b")
                if re.search(pat, txt, re.I)
            )
            txt_no_icon = re.sub(r"Setup for\s+Microsoft[^\n]*", "", txt, flags=re.I)
            if hits >= 2 and not re.search(r"New Hardware|Add New Hardware|Building|Wizard|ScanDisk|Setup|Windows Help|System Settings|Update Device|Password|Files Needed", txt_no_icon, re.I):
                clean_hits += 1
                if clean_hits >= 2:
                    return
            else:
                clean_hits = 0
        else:
            clean_hits = 0
        time.sleep(2.0)
    raise TimeoutError(f"Timeout settling PnP ({tag_prefix})")
