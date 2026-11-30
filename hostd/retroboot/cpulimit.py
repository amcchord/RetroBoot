"""Live emulator CPU speed limiter using systemd cgroup v2 CPUQuota."""
from __future__ import annotations

import inspect
import logging
from pathlib import Path
from typing import Any

from .util import run as util_run

log = logging.getLogger("retroboot.cpulimit")

DEFAULT_CGROUP_CONTROLLERS = Path("/sys/fs/cgroup/cgroup.controllers")


class CpuLimiter:
    """Apply and clear runtime CPUQuota on the guest systemd service unit."""

    def __init__(
        self,
        cfg,
        lifecycle=None,
        run_cmd=None,
        cgroup_controllers_path: Path = DEFAULT_CGROUP_CONTROLLERS,
    ):
        self.cfg = cfg
        self.lifecycle = lifecycle
        self._run_cmd = run_cmd or util_run
        self.cgroup_controllers_path = Path(cgroup_controllers_path)
        self.limit_pct: int = 100
        self.active: bool = False
        self.effective: str | None = None
        self.waiting_for_boot: bool = False

    def available(self) -> bool:
        if getattr(self.cfg, "guest_runner", None) != "systemd":
            return False
        try:
            text = self.cgroup_controllers_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return "cpu" in text.split()

    @staticmethod
    def effective_quota(limit_pct: int, vcpus: int = 1) -> str | None:
        if isinstance(limit_pct, bool) or not isinstance(limit_pct, int):
            return None
        if limit_pct <= 0 or limit_pct >= 100:
            return None
        n_vcpus = vcpus if isinstance(vcpus, int) and not isinstance(vcpus, bool) and vcpus >= 1 else 1
        return f"{limit_pct * n_vcpus}%"

    def public(self) -> dict[str, Any]:
        return {
            "available": self.available(),
            "limit_pct": self.limit_pct,
            "active": self.active,
            "effective_quota": self.effective,
            "waiting_for_boot": self.waiting_for_boot,
        }

    def _event(self, name: str, **fields: Any) -> None:
        if self.lifecycle is not None:
            self.lifecycle.event(name, **fields)

    async def _run(self, argv: list[str]) -> tuple[int, str, str]:
        accepts_timeout = True
        try:
            sig = inspect.signature(self._run_cmd)
            accepts_timeout = (
                "timeout" in sig.parameters
                or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            )
        except (TypeError, ValueError):
            accepts_timeout = True
        res = self._run_cmd(argv, timeout=10) if accepts_timeout else self._run_cmd(argv)
        if inspect.isawaitable(res):
            res = await res
        return res

    async def apply_quota(
        self,
        limit_pct: int,
        *,
        active: bool,
        ready: bool,
        vcpus: int = 1,
        reason: str = "setting",
    ) -> dict[str, Any]:
        valid_pct = isinstance(limit_pct, int) and not isinstance(limit_pct, bool) and limit_pct > 0
        pct = limit_pct if valid_pct else 100
        self.limit_pct = pct
        n_vcpus = vcpus if isinstance(vcpus, int) and not isinstance(vcpus, bool) and vcpus >= 1 else 1
        quota = self.effective_quota(pct, n_vcpus)
        if not self.available():
            self.active = False
            self.effective = None
            self.waiting_for_boot = False
            return {"available": False, "applied": False}

        unit = self.cfg.guest_unit
        if not active or not ready or quota is None:
            waiting = bool(active and not ready and quota is not None)
            argv = ["systemctl", "set-property", "--runtime", unit, "CPUQuota="]
            try:
                rc, _, err = await self._run(argv)
            except Exception as exc:  # noqa: BLE001
                rc, err = 1, str(exc)
            self.active = False
            self.effective = None
            self.waiting_for_boot = waiting
            if rc != 0:
                msg = (err or "").strip()[:200] or f"exit {rc}"
                log.warning("cpu limit clear failed (%s): %s", reason, msg)
                self._event("cpu_limit_failed", limit_pct=pct, quota="", reason=reason, error=msg)
                return {
                    "available": True,
                    "applied": False,
                    "limit_pct": pct,
                    "active": False,
                    "effective_quota": None,
                    "waiting_for_boot": waiting,
                    "error": msg,
                }
            self._event("cpu_limit_cleared", limit_pct=pct, waiting_for_boot=waiting, reason=reason)
            return {
                "available": True,
                "applied": True,
                "limit_pct": pct,
                "active": False,
                "effective_quota": None,
                "waiting_for_boot": waiting,
            }

        argv = [
            "systemctl",
            "set-property",
            "--runtime",
            unit,
            f"CPUQuota={quota}",
            "CPUQuotaPeriodSec=20ms",
        ]
        try:
            rc, _, err = await self._run(argv)
        except Exception as exc:  # noqa: BLE001
            rc, err = 1, str(exc)
        if rc != 0:
            msg = (err or "").strip()[:200] or f"exit {rc}"
            log.warning("cpu limit apply failed (%s): %s", reason, msg)
            self.active = False
            self.effective = None
            self.waiting_for_boot = False
            self._event("cpu_limit_failed", limit_pct=pct, quota=quota, reason=reason, error=msg)
            return {
                "available": True,
                "applied": False,
                "limit_pct": pct,
                "active": False,
                "effective_quota": None,
                "waiting_for_boot": False,
                "error": msg,
            }
        self.active = True
        self.effective = quota
        self.waiting_for_boot = False
        self._event("cpu_limit_applied", limit_pct=pct, quota=quota, vcpus=n_vcpus, reason=reason)
        return {
            "available": True,
            "applied": True,
            "limit_pct": pct,
            "active": True,
            "effective_quota": quota,
            "waiting_for_boot": False,
        }
