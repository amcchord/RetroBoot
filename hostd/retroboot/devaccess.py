"""Developer access management: key-only SSH and custom QEMU launch arguments.

All developer capabilities remain disabled and hidden from normal RetroBoot
interfaces (OOBE, preboot, local Classic Platinum panel, and default Web UI
navigation/settings views) unless explicitly enabled.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .util import atomic_write_bytes, read_json, run as run_cmd_default

if TYPE_CHECKING:
    from .config import Config, Paths
    from .hostd import Hostd

UNIT_NAME = "retroboot-dev-ssh.service"
DEV_KEYS = (
    "developer.enabled",
    "developer.ssh_enabled",
    "developer.ssh_authorized_keys",
    "developer.qemu_extra_args",
)
ALLOWED_SSH_KEY_TYPES = frozenset({
    "ssh-ed25519",
    "ssh-rsa",
    "sk-ssh-ed25519@openssh.com",
})
ECDSA_KEY_TYPE_RE = re.compile(r"^ecdsa-sha2-[a-z0-9-]+$")
BASE64_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
MAX_KEYS_BYTES = 32768
MAX_QEMU_ARGS_BYTES = 4096
MIN_KEY_RAW_BYTES = 16


def _is_allowed_key_type(key_type: str) -> bool:
    return key_type in ALLOWED_SSH_KEY_TYPES or bool(ECDSA_KEY_TYPE_RE.fullmatch(key_type))


def _has_disallowed_control(text: str, *, allow_newlines: bool) -> bool:
    for ch in text:
        code = ord(ch)
        if code == 0 or code == 0x7F:
            return True
        if code < 0x20:
            if allow_newlines and ch in ("\n", "\r"):
                continue
            return True
    return False


def validate_ssh_authorized_keys(value: Any) -> str:
    """Validate and normalize newline-separated OpenSSH public keys.

    Accepts ``ssh-ed25519``, ``ssh-rsa``, ``ecdsa-sha2-*``, and
    ``sk-ssh-ed25519@openssh.com`` keys.  Rejects NUL bytes, control characters,
    SSH key options, and malformed base64 blobs.
    """
    if not isinstance(value, str):
        raise ValueError("SSH public keys must be text.")
    if len(value.encode("utf-8", errors="replace")) > MAX_KEYS_BYTES:
        raise ValueError(f"SSH public keys exceed {MAX_KEYS_BYTES} bytes.")
    if _has_disallowed_control(value, allow_newlines=True):
        raise ValueError("SSH public keys cannot contain NUL bytes or control characters.")
    normalized_text = value.replace("\r\n", "\n")
    if "\r" in normalized_text:
        raise ValueError("SSH public keys cannot contain bare carriage returns.")

    out: list[str] = []
    for idx, raw_line in enumerate(normalized_text.split("\n"), 1):
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            raise ValueError(f"Line {idx}: expected '<key-type> <base64-key>'.")
        key_type, key_b64 = parts[0], parts[1]
        if not _is_allowed_key_type(key_type):
            raise ValueError(
                f"Line {idx}: unsupported key type {key_type!r}. "
                "Use ssh-ed25519, ssh-rsa, ecdsa-sha2-*, or sk-ssh-ed25519@openssh.com."
            )
        if not BASE64_TOKEN_RE.fullmatch(key_b64):
            raise ValueError(f"Line {idx}: invalid base64 key data.")
        try:
            raw = base64.b64decode(key_b64.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError(f"Line {idx}: invalid base64 key data.") from exc
        if len(raw) < MIN_KEY_RAW_BYTES:
            raise ValueError(f"Line {idx}: SSH public key data is too short.")
        if len(parts) == 3:
            comment = parts[2].strip()
            out.append(f"{key_type} {key_b64} {comment}" if comment else f"{key_type} {key_b64}")
        else:
            out.append(f"{key_type} {key_b64}")
    return "\n".join(out)


def parse_ssh_authorized_keys(value: Any) -> list[str]:
    """Return validated OpenSSH public key lines (empty list when blank)."""
    norm = validate_ssh_authorized_keys(value)
    return [line for line in norm.split("\n") if line]


def validate_qemu_extra_args(value: Any) -> str:
    """Validate extra QEMU command-line arguments via ``shlex.split``."""
    if not isinstance(value, str):
        raise ValueError("QEMU arguments must be a string.")
    if _has_disallowed_control(value, allow_newlines=False):
        raise ValueError("QEMU arguments cannot contain NUL bytes or control characters.")
    if len(value) > MAX_QEMU_ARGS_BYTES:
        raise ValueError(f"QEMU arguments exceed {MAX_QEMU_ARGS_BYTES} characters.")
    try:
        shlex.split(value)
    except ValueError as exc:
        raise ValueError(f"Invalid QEMU argument quoting: {exc}") from exc
    return value.strip()


def parse_qemu_extra_args(value: Any) -> list[str]:
    """Validate and tokenize extra QEMU command-line arguments."""
    cleaned = validate_qemu_extra_args(value)
    return shlex.split(cleaned) if cleaned else []


def ssh_dir(paths: "Paths") -> Path:
    return paths.data / "ssh"


def authorized_keys_path(paths: "Paths") -> Path:
    return ssh_dir(paths) / "authorized_keys"


def host_key_pub_path(paths: "Paths") -> Path:
    return ssh_dir(paths) / "ssh_host_ed25519_key.pub"


def sshd_config_path(paths: "Paths") -> Path:
    return paths.etc / "sshd_dev_config"


def write_authorized_keys(paths: "Paths", keys: list[str]) -> bool:
    """Write ``authorized_keys`` (0700 dir, 0600 file) or remove it when empty."""
    sdir = ssh_dir(paths)
    ak = authorized_keys_path(paths)
    if not keys:
        ak.unlink(missing_ok=True)
        return False
    sdir.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(sdir, 0o700)
    payload = ("\n".join(keys) + "\n").encode("utf-8")
    atomic_write_bytes(ak, payload, mode=0o600)
    if os.geteuid() == 0:
        os.chown(sdir, 0, 0)
        os.chown(ak, 0, 0)
    return True


def can_manage_systemd(cfg: "Config") -> bool:
    """True only on a real systemd appliance with host tools enabled."""
    return bool(
        getattr(cfg, "allow_network_tools", False)
        and getattr(cfg, "guest_runner", None) == "systemd"
        and os.geteuid() == 0
        and Path("/run/systemd/system").is_dir()
    )


def _want_ssh_active(applied: dict) -> tuple[bool, list[str]]:
    dev_on = bool(applied.get("developer.enabled", False))
    ssh_on = bool(applied.get("developer.ssh_enabled", False))
    try:
        keys = parse_ssh_authorized_keys(applied.get("developer.ssh_authorized_keys", ""))
    except ValueError:
        keys = []
    return (dev_on and ssh_on and bool(keys)), keys


async def sync_ssh(
    paths: "Paths",
    applied: dict,
    cfg: "Config",
    *,
    lifecycle=None,
    run_cmd=None,
) -> dict:
    """Synchronize authorized keys and ``retroboot-dev-ssh.service`` state."""
    want_active, keys = _want_ssh_active(applied)
    present = write_authorized_keys(paths, keys if want_active else [])
    manage = run_cmd is not None or can_manage_systemd(cfg)
    ok = True
    if manage:
        runner = run_cmd or run_cmd_default
        if want_active:
            rc_en, _, _ = await runner(["systemctl", "enable", UNIT_NAME], timeout=15)
            rc_st, _, _ = await runner(["systemctl", "restart", UNIT_NAME], timeout=20)
            ok = (rc_en == 0 and rc_st == 0)
        else:
            rc, _, _ = await runner(["systemctl", "disable", "--now", UNIT_NAME], timeout=15)
            ok = rc == 0
        if lifecycle is not None:
            lifecycle.event(
                "developer_ssh_synced",
                enabled=want_active,
                key_count=len(keys) if want_active else 0,
                ok=ok,
            )
    return {
        "active": want_active,
        "key_count": len(keys) if want_active else 0,
        "authorized_keys_present": present,
        "systemd_managed": manage,
        "ok": ok,
    }


async def ssh_unit_active(cfg: "Config", *, run_cmd=None) -> bool | None:
    if run_cmd is None and not can_manage_systemd(cfg):
        return None
    runner = run_cmd or run_cmd_default
    rc, _, _ = await runner(["systemctl", "is-active", UNIT_NAME], timeout=10)
    return rc == 0


def read_host_key_fingerprint(paths: "Paths") -> str | None:
    """Return ``SHA256:...`` for the developer SSH host key if present."""
    pub = host_key_pub_path(paths)
    try:
        parts = pub.read_text(encoding="utf-8").strip().split()
    except OSError:
        return None
    if len(parts) < 2:
        return None
    try:
        raw = base64.b64decode(parts[1].encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        return None
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    return f"SHA256:{digest}"


def read_applied_developer(settings_path: Path) -> dict[str, Any]:
    """Read applied developer settings safely for guest-launcher."""
    try:
        data = read_json(settings_path, 1024 * 1024)
    except (OSError, ValueError):
        return {"enabled": False, "qemu_extra_args": ""}
    applied = data.get("applied") if isinstance(data, dict) else None
    if not isinstance(applied, dict):
        return {"enabled": False, "qemu_extra_args": ""}
    return {
        "enabled": bool(applied.get("developer.enabled", False)),
        "qemu_extra_args": str(applied.get("developer.qemu_extra_args") or ""),
    }


async def status_payload(app: "Hostd", *, run_cmd=None) -> dict[str, Any]:
    """Build the JSON payload for ``GET /api/v1/developer``."""
    desired = app.settings.desired
    applied = app.settings.applied
    pending = [k for k in app.settings.pending_keys() if k.startswith("developer.")]
    want_active, keys = _want_ssh_active(applied)
    unit_active = await ssh_unit_active(app.cfg, run_cmd=run_cmd)
    raw_qemu = str(desired.get("developer.qemu_extra_args", ""))
    try:
        parsed_qemu = parse_qemu_extra_args(raw_qemu) if desired.get("developer.enabled") else []
    except ValueError:
        parsed_qemu = []
    return {
        "enabled": bool(desired.get("developer.enabled", False)),
        "ssh_enabled": bool(desired.get("developer.ssh_enabled", False)),
        "ssh_authorized_keys": str(desired.get("developer.ssh_authorized_keys", "")),
        "qemu_extra_args": raw_qemu,
        "applied": {k: applied.get(k) for k in DEV_KEYS},
        "desired": {k: desired.get(k) for k in DEV_KEYS},
        "revision": app.settings.revision,
        "pending": pending,
        "ssh": {
            "unit": UNIT_NAME,
            "active": bool(unit_active) if unit_active is not None else want_active,
            "desired_active": want_active,
            "key_count": len(keys) if want_active else len(parse_ssh_authorized_keys(desired.get("developer.ssh_authorized_keys", ""))),
            "authorized_keys_present": authorized_keys_path(app.paths).is_file(),
            "host_key_fingerprint": read_host_key_fingerprint(app.paths),
            "password_auth": False,
        },
        "qemu": {
            "extra_args": raw_qemu,
            "parsed_args": parsed_qemu,
            "pending_restart": "developer.qemu_extra_args" in pending,
        },
    }


async def reset_developer(app: "Hostd", *, origin: str = "web", run_cmd=None) -> dict[str, Any]:
    """Turn off developer access, stop SSH, and clear authorized keys and QEMU args."""
    app.settings.set_desired_and_applied(
        {
            "developer.enabled": False,
            "developer.ssh_enabled": False,
            "developer.ssh_authorized_keys": "",
            "developer.qemu_extra_args": "",
        },
        app.validation_context(),
    )
    await sync_ssh(app.paths, app.settings.applied, app.cfg, lifecycle=app.lifecycle, run_cmd=run_cmd)
    app.lifecycle.event("developer_access_reset", origin=origin)
    return await status_payload(app, run_cmd=run_cmd)
