"""Unified Mac, Radeon PC and Mac, and Apple / Bandai Pippin ROM manager.

Ports ClassicMac's ``G5GraphicsROM`` and ``PippinROMDownloader`` to Python while
preserving full backwards compatibility with ``quadra.RomStore`` (``Quadra800.rom``).
All verified ROMs live on RBDATA under ``/var/lib/retroboot/roms/`` (``paths.roms_dir``)
and are never stored in Git, the OS image, or logs.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import stat
import tempfile
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from . import quadra
from .machines import COMPACT_68K, OLDWORLD_PPC, POWERMAC_G5, PIPPIN, QUADRA800, WINPC, MachineError, sha256_file
from .util import TransferMeter, format_transfer_progress

log = logging.getLogger("retroboot.roms")

ROM_MAX_BYTES = 4 * 1024 * 1024
ATI_ROM_BYTES = 131_072
ATI_MAX_USER_BYTES = 1_048_576
PIPPIN_ROM_BYTES = 4_194_304
MAC_128K_ROM_BYTES = 65_536
MAC_512K_ROM_BYTES = 65_536
MAC_PLUS_ROM_BYTES = 131_072
MAC_SE_FDHD_ROM_BYTES = 262_144
MAC_CLASSIC_ROM_BYTES = 524_288
PMAC_7500_ROM_BYTES = 4_194_304
PMAC_G3_BEIGE_ROM_BYTES = 4_194_304
ATI_VENDOR_ID = 0x1002

RADEON_9800_KIND = "ati-radeon-9800"
RADEON_7000_KIND = "ati-radeon-7000"
RADEON_PC_KIND = "ati-radeon-7000-pc"
RADEON_PC_SHA256 = "94c4e66d1435b8f0d127054a3cb5a5bab5ad91edaf8f04f149d5cab58dfb6a75"
RADEON_PC_URL = "https://mcchord.net/classicmac/roms/ati-radeon-7000-pc-v1.rom"
PIPPIN_KIND = "pippin"
QUADRA_KIND = QUADRA800
MAC_128K_KIND = "mac-128k"
MAC_512K_KIND = "mac-512k"
MAC_PLUS_KIND = "mac-plus"
MAC_SE_FDHD_KIND = "mac-se-fdhd"
MAC_CLASSIC_KIND = "mac-classic"
PMAC_7500_KIND = "pmac-7500"
PMAC_G3_BEIGE_KIND = "pmac-g3-beige"

RADEON_9800_SHA256 = "55bfd73835cd358c5ea8a3ae9fa2f5589e22c83e5a5249229de8c7f042004dbb"
RADEON_9800_SE_SHA256 = "66ac3e934736bce76155964cf9c5244d00611a8a2b610bdac3a57dc55edf9393"
RADEON_7000_SHA256 = "471cfd4e58b0fddf7befc72ccf79ffd06460edc6a4c34cbae23ed9f329aebc0f"
PIPPIN_KINKA13_SHA256 = "4e13dbbc5d9cc3e2169e52257a876bc60788fba262b7462347b3e7340b527365"
MAC_128K_SHA256 = "13fe8312cf6167a2bb4351297b48cc1ee29c523b788e58270434742bfeda864c"
MAC_512K_SHA256 = "fe6a1ceff5b3eefe32f20efea967cdf8cd4cada291ede040600e7f6c9e2dfc0e"
MAC_PLUS_SHA256 = "dd908e2b65772a6b1f0c859c24e9a0d3dcde17b1c6a24f4abd8955846d7895e7"
MAC_SE_FDHD_SHA256 = "bb0cb4786e2e004b701dda9bec475598bc82a4f27eb7b11e6b78dfcee1434f71"
MAC_CLASSIC_SHA256 = "c1c47260bacac2473e21849925fbfdf48e5ab584aaef7c6d54569d0cb6b41cce"
PMAC_7500_SHA256 = "098b588dbe12fdfa3d388636e431ccae69cd1c6e984801267b9b2602babbfd22"
PMAC_G3_BEIGE_SHA256 = "6e389f7f2621d0a8e0302a68946cb49eef4fe17a650a0b5da1c0314e53b5c55c"

RADEON_9800_URL = "https://mcchord.net/classicmac/roms/ati-radeon-9800-g5-v1.rom"
RADEON_7000_URL = "https://mcchord.net/classicmac/roms/ati-radeon-7000-g5-v1.rom"
QUADRA_ROM_URL = "https://mcchord.net/classicmac/roms/quadra-800-v1.rom"
MAC_128K_URL = "https://mcchord.net/classicmac/roms/mac-128k-v1.rom"
MAC_512K_URL = "https://mcchord.net/classicmac/roms/mac-512k-v1.rom"
MAC_PLUS_URL = "https://mcchord.net/classicmac/roms/mac-plus-v3.rom"
MAC_SE_FDHD_URL = "https://mcchord.net/classicmac/roms/mac-se-fdhd-v1.rom"
MAC_CLASSIC_URL = "https://mcchord.net/classicmac/roms/mac-classic-v1.rom"
PMAC_7500_URL = "https://mcchord.net/classicmac/roms/pmac-7500-v2.rom"
PMAC_G3_BEIGE_URL = "https://mcchord.net/classicmac/roms/pmac-g3-beige-v3.rom"
PIPPIN_ROM_URLS = (
    "https://archive.org/download/mame-0.221-roms-merged/pippin.zip/bandai%20pippin%2C19960920%20-%20kinka%201.3%2C-%203e6b3ee4-a52528e9ce8c.rom",
    "https://archive.org/download/mame-0.205-roms-merged/pippin.zip/bandai%20pippin%2C19960920%20-%20kinka%201.3%2C-%203e6b3ee4-a52528e9ce8c.rom",
)

KNOWN_ATI_SHA256: dict[str, tuple[str, str]] = {
    RADEON_9800_SHA256: (RADEON_9800_KIND, "ATI Radeon 9800 XT Mac Edition (1.23, 128 KB)"),
    RADEON_9800_SE_SHA256: (RADEON_9800_KIND, "ATI Radeon 9800 Pro Mac SE (1.26, 128 KB)"),
    RADEON_7000_SHA256: (RADEON_7000_KIND, "ATI Radeon 7000 Mac Edition (2.26, 128 KB)"),
}

KNOWN_PIPPIN_SHA1: dict[str, str] = {
    "8e512af6e34dd823f3defec77d43ecbff1ecad54": "Pippin Kinka 1.3 (4 MB)",
    "6478ee9e8d5cfe3b00f699f7072482210e00c5cc": "Pippin Kinka 1.0 (4 MB)",
    "eb8739cab1807c6c7c51acc7f4a3afc1f9c6ddbb": "Pippin Kinka Dev (4 MB)",
}

ROM_SPECS: dict[str, dict[str, Any]] = {
    QUADRA_KIND: {
        "kind": QUADRA_KIND,
        "family": QUADRA800,
        "filename": f"{quadra.ROM_SHA256}.rom",
        "urls": (QUADRA_ROM_URL,),
        "env_override": "RETROBOOT_QUADRA_ROM_URL",
        "sha256": quadra.ROM_SHA256,
        "size_bytes": quadra.ROMS[quadra.ROM_SHA256]["bytes"],
        "label": quadra.ROMS[quadra.ROM_SHA256]["label"],
        "models": quadra.ROMS[quadra.ROM_SHA256]["models"],
        "downloadable": True,
    },
    RADEON_9800_KIND: {
        "kind": RADEON_9800_KIND,
        "family": POWERMAC_G5,
        "filename": "ati-radeon-9800.rom",
        "urls": (RADEON_9800_URL,),
        "env_override": "RETROBOOT_G5_RADEON9800_ROM_URL",
        "sha256": RADEON_9800_SHA256,
        "size_bytes": ATI_ROM_BYTES,
        "label": "ATI Radeon 9800 XT Mac Edition (1.23, 128 KB)",
        "models": "Power Mac G5 (ATI Radeon 9800 3D)",
        "downloadable": True,
    },
    RADEON_7000_KIND: {
        "kind": RADEON_7000_KIND,
        "family": POWERMAC_G5,
        "filename": "ati-radeon-7000.rom",
        "urls": (RADEON_7000_URL,),
        "env_override": "RETROBOOT_G5_RADEON7000_ROM_URL",
        "sha256": RADEON_7000_SHA256,
        "size_bytes": ATI_ROM_BYTES,
        "label": "ATI Radeon 7000 Mac Edition (2.26, 128 KB)",
        "models": "Power Mac G5 (ATI Radeon 7000)",
        "downloadable": True,
    },
    RADEON_PC_KIND: {
        "kind": RADEON_PC_KIND,
        "family": WINPC,
        "filename": "ati-radeon-7000-pc.rom",
        "urls": (RADEON_PC_URL,),
        "env_override": "RETROBOOT_PC_RADEON7000_ROM_URL",
        "sha256": RADEON_PC_SHA256,
        "size_bytes": 36 * 1024,
        "label": "ATI Radeon 7000 PCI for Windows (36 KB)",
        "models": "Windows 95 and 98 SE",
        "downloadable": True,
    },
    PIPPIN_KIND: {
        "kind": PIPPIN_KIND,
        "family": PIPPIN,
        "filename": "pippin.rom",
        "urls": PIPPIN_ROM_URLS,
        "env_override": "RETROBOOT_PIPPIN_ROM_URL",
        "sha256": PIPPIN_KINKA13_SHA256,
        "size_bytes": PIPPIN_ROM_BYTES,
        "label": "Pippin Kinka 1.3 (4 MB)",
        "models": "Apple / Bandai Pippin",
        "downloadable": True,
    },
    MAC_128K_KIND: {
        "kind": MAC_128K_KIND,
        "family": COMPACT_68K,
        "filename": "mac-128k.rom",
        "urls": (MAC_128K_URL,),
        "env_override": "RETROBOOT_MAC_128K_ROM_URL",
        "sha256": MAC_128K_SHA256,
        "size_bytes": MAC_128K_ROM_BYTES,
        "label": "Macintosh 128K ROM (64 KB)",
        "models": "Macintosh 128K",
        "downloadable": True,
    },
    MAC_512K_KIND: {
        "kind": MAC_512K_KIND,
        "family": COMPACT_68K,
        "filename": "mac-512k.rom",
        "urls": (MAC_512K_URL,),
        "env_override": "RETROBOOT_MAC_512K_ROM_URL",
        "sha256": MAC_512K_SHA256,
        "size_bytes": MAC_512K_ROM_BYTES,
        "label": "Macintosh 512K ROM (64 KB)",
        "models": "Macintosh 512K",
        "downloadable": True,
    },
    MAC_PLUS_KIND: {
        "kind": MAC_PLUS_KIND,
        "family": COMPACT_68K,
        "filename": "mac-plus.rom",
        "urls": (MAC_PLUS_URL,),
        "env_override": "RETROBOOT_MAC_PLUS_ROM_URL",
        "sha256": MAC_PLUS_SHA256,
        "size_bytes": MAC_PLUS_ROM_BYTES,
        "label": "Macintosh Plus v3 ROM (128 KB)",
        "models": "Macintosh Plus",
        "downloadable": True,
    },
    MAC_SE_FDHD_KIND: {
        "kind": MAC_SE_FDHD_KIND,
        "family": COMPACT_68K,
        "filename": "mac-se-fdhd.rom",
        "urls": (MAC_SE_FDHD_URL,),
        "env_override": "RETROBOOT_MAC_SE_FDHD_ROM_URL",
        "sha256": MAC_SE_FDHD_SHA256,
        "size_bytes": MAC_SE_FDHD_ROM_BYTES,
        "label": "Macintosh SE (FDHD) ROM (256 KB)",
        "models": "Macintosh SE (FDHD)",
        "downloadable": True,
    },
    MAC_CLASSIC_KIND: {
        "kind": MAC_CLASSIC_KIND,
        "family": COMPACT_68K,
        "filename": "mac-classic.rom",
        "urls": (MAC_CLASSIC_URL,),
        "env_override": "RETROBOOT_MAC_CLASSIC_ROM_URL",
        "sha256": MAC_CLASSIC_SHA256,
        "size_bytes": MAC_CLASSIC_ROM_BYTES,
        "label": "Macintosh Classic ROM (512 KB)",
        "models": "Macintosh Classic",
        "downloadable": True,
    },
    PMAC_7500_KIND: {
        "kind": PMAC_7500_KIND,
        "family": OLDWORLD_PPC,
        "filename": "pmac-7500.rom",
        "urls": (PMAC_7500_URL,),
        "env_override": "RETROBOOT_PMAC_7500_ROM_URL",
        "sha256": PMAC_7500_SHA256,
        "size_bytes": PMAC_7500_ROM_BYTES,
        "label": "Power Mac 7500/8500/9500 v2 ROM (4 MB)",
        "models": "Power Macintosh 7200, 7500, 8500 and 9500",
        "downloadable": True,
    },
    PMAC_G3_BEIGE_KIND: {
        "kind": PMAC_G3_BEIGE_KIND,
        "family": OLDWORLD_PPC,
        "filename": "pmac-g3-beige.rom",
        "urls": (PMAC_G3_BEIGE_URL,),
        "env_override": "RETROBOOT_PMAC_G3_BEIGE_ROM_URL",
        "sha256": PMAC_G3_BEIGE_SHA256,
        "size_bytes": PMAC_G3_BEIGE_ROM_BYTES,
        "label": "Power Mac G3 Beige v3 ROM (4 MB)",
        "models": "Power Macintosh G3 (Beige)",
        "downloadable": True,
    },
}

SYSTEM_ROM_KINDS: tuple[str, ...] = (
    MAC_128K_KIND,
    MAC_512K_KIND,
    MAC_PLUS_KIND,
    MAC_SE_FDHD_KIND,
    MAC_CLASSIC_KIND,
    PMAC_7500_KIND,
    PMAC_G3_BEIGE_KIND,
)

KNOWN_SYSTEM_ROM_SHA256: dict[str, tuple[str, str]] = {
    ROM_SPECS[k]["sha256"]: (k, ROM_SPECS[k]["label"]) for k in SYSTEM_ROM_KINDS
}

SLOT_KINDS: tuple[str, ...] = (
    RADEON_9800_KIND,
    RADEON_7000_KIND,
    RADEON_PC_KIND,
    PIPPIN_KIND,
    *SYSTEM_ROM_KINDS,
)


class RomError(quadra.RomError):
    """Invalid, missing, or unverified ROM file or download."""


def _is_https_url(url: str | None) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    u = urlsplit(url.strip())
    try:
        port = u.port
    except ValueError:
        return False
    return u.scheme.lower() == "https" and bool(u.hostname) and (port is None or port > 0)


def resolved_download_urls(kind: str) -> tuple[str, ...]:
    """Return HTTPS download URLs for ``kind``, honoring environment overrides."""
    spec = ROM_SPECS.get(kind)
    if spec is None:
        raise RomError(f"Automatic download is not supported for ROM kind {kind!r}.")
    env_key = spec["env_override"]
    raw = (os.environ.get(env_key) or "").strip()
    if raw:
        if not _is_https_url(raw):
            raise RomError(f"{env_key} must be an HTTPS URL.")
        return (raw,)
    return tuple(spec["urls"])


def _pc_radeon_header(data: bytes) -> bool:
    if len(data) < 0x1a or data[:2] != b"\x55\xaa":
        return False
    p = int.from_bytes(data[0x18:0x1a], "little")
    return (p >= 0x1a and p + 24 <= len(data) and data[p:p + 4] == b"PCIR"
            and int.from_bytes(data[p + 4:p + 6], "little") == ATI_VENDOR_ID
            and int.from_bytes(data[p + 6:p + 8], "little") == 0x5159
            and data[p + 20] == 0)  # x86 option ROM, not Open Firmware


def validate_pc_radeon_rom_bytes(data: bytes) -> str:
    """Require one complete x86 image for the RV100 PCI device."""
    if not _pc_radeon_header(data):
        raise RomError("Choose an ATI Radeon 7000 PC video BIOS for PCI 1002:5159.")
    p = int.from_bytes(data[0x18:0x1a], "little")
    size = int.from_bytes(data[p + 16:p + 18], "little") * 512
    pcir_length = int.from_bytes(data[p + 10:p + 12], "little")
    if (pcir_length < 24 or p + pcir_length > len(data) or data[p + 15] != 3
            or size != len(data) or size != data[2] * 512 or not data[p + 21] & 0x80
            or sum(data) % 256):
        raise RomError("Invalid Radeon PC video BIOS header, length or checksum.")
    if hashlib.sha256(data).hexdigest() == RADEON_PC_SHA256:
        return ROM_SPECS[RADEON_PC_KIND]["label"]
    return f"Custom ATI Radeon 7000 PC video BIOS ({size / 1024:g} KB)"


def validate_ati_rom_bytes(data: bytes, kind: str = RADEON_9800_KIND) -> tuple[str, str]:
    """Validate an ATI Mac FCode ROM buffer; return ``(resolved_kind, label)``."""
    if kind not in (RADEON_9800_KIND, RADEON_7000_KIND):
        raise RomError(f"{kind} does not use an ATI video ROM.")
    size = len(data)
    if not 1 <= size <= ATI_MAX_USER_BYTES:
        raise RomError("ATI video ROM size must be between 1 byte and 1 MB.")
    if _pc_radeon_header(data):
        raise RomError("Use the Windows PC ROM slot for this Radeon video BIOS.")
    digest = hashlib.sha256(data).hexdigest()
    if digest in KNOWN_ATI_SHA256:
        known_kind, label = KNOWN_ATI_SHA256[digest]
        return known_kind, label
    if size >= 0x30 and data[0] == 0x55 and data[1] == 0xAA:
        pcir_off = data[0x18] | (data[0x19] << 8)
        if 0 <= pcir_off and pcir_off + 8 <= size and data[pcir_off:pcir_off + 4] == b"PCIR":
            vendor_id = data[pcir_off + 4] | (data[pcir_off + 5] << 8)
            if vendor_id != ATI_VENDOR_ID:
                raise RomError(
                    f"The selected ROM is not an ATI PCI/AGP video ROM (vendor 0x{vendor_id:04x})."
                )
    kb = max(1, (size + 1023) // 1024)
    card_label = "ATI Radeon 9800" if kind == RADEON_9800_KIND else "ATI Radeon 7000"
    return kind, f"Custom {card_label} Mac ROM ({kb} KB)"


def validate_pippin_rom_bytes(data: bytes) -> tuple[str, str]:
    """Validate a 4 MiB Pippin Kinka ROM buffer; return ``(label, sha1_hex)``."""
    if len(data) != PIPPIN_ROM_BYTES:
        raise RomError(f"Pippin boot ROMs must be exactly 4 MB ({PIPPIN_ROM_BYTES} bytes).")
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 in KNOWN_SYSTEM_ROM_SHA256:
        raise RomError("That is a Power Macintosh ROM, not an Apple Pippin ROM.")
    sha1 = hashlib.sha1(data).hexdigest()
    label = KNOWN_PIPPIN_SHA1.get(sha1, "Pippin Boot ROM (4 MB)")
    return label, sha1


def validate_system_rom_bytes(data: bytes, kind: str) -> str:
    """Validate a System 1–9 Compact 68k or Old World Power Mac ROM buffer; return its label."""
    if kind not in SYSTEM_ROM_KINDS:
        raise RomError(f"Unsupported system ROM kind: {kind!r}.")
    spec = ROM_SPECS[kind]
    want_bytes = int(spec["size_bytes"])
    if len(data) != want_bytes:
        kb = want_bytes // 1024
        sz_lbl = f"{want_bytes // (1024 * 1024)} MB" if want_bytes >= 1024 * 1024 else f"{kb} KB"
        raise RomError(f"{spec['models']} ROMs must be exactly {sz_lbl} ({want_bytes} bytes).")
    digest = hashlib.sha256(data).hexdigest()
    if digest in KNOWN_SYSTEM_ROM_SHA256:
        actual_kind, label = KNOWN_SYSTEM_ROM_SHA256[digest]
        if actual_kind != kind:
            raise RomError(f"That ROM belongs to {ROM_SPECS[actual_kind]['models']}, not {spec['models']}.")
        return label
    return spec["label"]


class RomManager(quadra.RomStore):
    """Stores and validates Quadra 800, PC and Mac ATI, and Pippin ROMs under ``paths.roms_dir``."""

    def _slot_path(self, kind: str) -> Path | None:
        if kind == QUADRA_KIND:
            return self.path(quadra.ROM_SHA256)
        spec = ROM_SPECS.get(kind)
        return self.root / spec["filename"] if spec else None

    def _valid_slot_info(self, kind: str) -> dict | None:
        if kind == QUADRA_KIND:
            sha = quadra.ROM_SHA256
            info = quadra.rom_info(sha)
            if info is None or not self._good(sha):
                return None
            return {
                "kind": QUADRA_KIND,
                "sha256": sha,
                "family": info["family"],
                "label": info["label"],
                "models": info["models"],
                "bytes": info["bytes"],
                "size_bytes": info["bytes"],
            }
        spec = ROM_SPECS.get(kind)
        p = self._slot_path(kind)
        if spec is None or p is None:
            return None
        try:
            st = os.lstat(p)
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > ROM_MAX_BYTES:
            return None
        try:
            data = quadra.read_regular(p, ROM_MAX_BYTES)
        except (OSError, MachineError):
            return None
        sha256 = hashlib.sha256(data).hexdigest()
        try:
            if kind in (RADEON_9800_KIND, RADEON_7000_KIND):
                resolved_kind, label = validate_ati_rom_bytes(data, kind)
                if resolved_kind != kind and sha256 in KNOWN_ATI_SHA256:
                    return None
            elif kind == RADEON_PC_KIND:
                label = validate_pc_radeon_rom_bytes(data)
            elif kind in SYSTEM_ROM_KINDS:
                label = validate_system_rom_bytes(data, kind)
            else:
                label, _ = validate_pippin_rom_bytes(data)
        except RomError:
            return None
        return {
            "kind": kind,
            "sha256": sha256,
            "family": spec["family"],
            "label": label,
            "models": spec["models"],
            "bytes": len(data),
            "size_bytes": len(data),
        }

    def list(self) -> list[dict]:
        """Return all verified ROMs currently present on disk (empty when none are installed)."""
        out = [dict(item, kind=QUADRA_KIND, size_bytes=item["bytes"]) for item in super().list()]
        for kind in SLOT_KINDS:
            info = self._valid_slot_info(kind)
            if info is not None:
                out.append(info)
        return out

    def catalog_status(self) -> list[dict]:
        """Return status of all supported ROM kinds for OOBE / Web UI."""
        out: list[dict] = []
        q_path = super().find(QUADRA800)
        q_info = quadra.ROMS[quadra.ROM_SHA256]
        out.append({
            "kind": QUADRA_KIND,
            "family": QUADRA800,
            "present": q_path is not None,
            "label": q_info["label"],
            "models": q_info["models"],
            "sha256": quadra.ROM_SHA256,
            "size_bytes": q_info["bytes"],
            "downloadable": True,
            "copyright_required": True,
        })
        for kind in SLOT_KINDS:
            spec = ROM_SPECS[kind]
            present = self._valid_slot_info(kind)
            out.append({
                "kind": kind,
                "family": spec["family"],
                "present": present is not None,
                "label": present["label"] if present else spec["label"],
                "models": spec["models"],
                "sha256": present["sha256"] if present else spec["sha256"],
                "size_bytes": present["size_bytes"] if present else spec["size_bytes"],
                "downloadable": True,
                "copyright_required": True,
            })
        return out

    def find(self, kind: str = QUADRA800) -> Path | None:
        if kind == QUADRA800:
            return super().find(QUADRA800)
        if kind in ROM_SPECS and self._valid_slot_info(kind) is not None:
            return self._slot_path(kind)
        return None

    def available(self, kind: str = QUADRA800) -> bool:
        return self.find(kind) is not None

    def _store_slot_bytes(self, kind: str, data: bytes, label: str) -> dict:
        spec = ROM_SPECS[kind]
        dest = self._slot_path(kind)
        assert dest is not None
        sha256 = hashlib.sha256(data).hexdigest()
        existing = self._valid_slot_info(kind)
        added = existing is None or existing["sha256"] != sha256
        if added:
            self._prepare_root()
            quadra.write_new(self.root, dest, data, 0o600)
        return {
            "kind": kind,
            "family": spec["family"],
            "sha256": sha256,
            "label": label,
            "size_bytes": len(data),
            "added": added,
        }

    def import_file(self, src: Path, kind: str | None = None) -> dict:
        """Validate and import a local/USB ROM file for Mac, Radeon, or Pippin."""
        p = Path(src)
        if kind in (None, QUADRA_KIND):
            try:
                data = quadra.read_regular(p, ROM_MAX_BYTES)
            except OSError as exc:
                raise RomError("The ROM file couldn't be read.") from exc
            if kind is None:
                sha = hashlib.sha256(data).hexdigest()
                if quadra.rom_info(sha) is not None:
                    res = super().add_file(p)
                    return {**res, "kind": QUADRA_KIND, "size_bytes": len(data)}
                if sha == RADEON_PC_SHA256:
                    return self.add_bytes(data, RADEON_PC_KIND)
                if sha in KNOWN_ATI_SHA256:
                    k, lbl = KNOWN_ATI_SHA256[sha]
                    return self._store_slot_bytes(k, data, lbl)
                if sha in KNOWN_SYSTEM_ROM_SHA256:
                    k, lbl = KNOWN_SYSTEM_ROM_SHA256[sha]
                    return self._store_slot_bytes(k, data, lbl)
                if len(data) == PIPPIN_ROM_BYTES:
                    lbl, _ = validate_pippin_rom_bytes(data)
                    return self._store_slot_bytes(PIPPIN_KIND, data, lbl)
                raise RomError(
                    "That file isn't a recognized Mac, Radeon, or Pippin ROM."
                )
            res = super().add_file(p)
            return {**res, "kind": QUADRA_KIND, "size_bytes": len(data)}

        if kind not in ROM_SPECS:
            raise RomError(f"Unsupported ROM kind: {kind}")
        try:
            data = quadra.read_regular(p, ROM_MAX_BYTES)
        except OSError as exc:
            raise RomError("The ROM file couldn't be read.") from exc
        if kind in (RADEON_9800_KIND, RADEON_7000_KIND):
            resolved_kind, label = validate_ati_rom_bytes(data, kind)
            return self._store_slot_bytes(resolved_kind, data, label)
        if kind == RADEON_PC_KIND:
            return self._store_slot_bytes(kind, data, validate_pc_radeon_rom_bytes(data))
        if kind in SYSTEM_ROM_KINDS:
            label = validate_system_rom_bytes(data, kind)
            return self._store_slot_bytes(kind, data, label)
        label, _ = validate_pippin_rom_bytes(data)
        return self._store_slot_bytes(PIPPIN_KIND, data, label)

    def add_bytes(self, data: bytes, kind: str | None = None) -> dict:
        """Import raw ROM bytes uploaded over the web API or passed in-memory."""
        if len(data) > ROM_MAX_BYTES:
            raise RomError("That file is too large to be a Mac ROM.")
        if kind is None:
            sha = hashlib.sha256(data).hexdigest()
            if quadra.rom_info(sha) is not None or len(data) == quadra.ROMS[quadra.ROM_SHA256]["bytes"]:
                # Preserve quadra.RomStore.add_file(tmp) 1-arg call path for existing spies.
                res = super().add_bytes(data)
                return {**res, "kind": QUADRA_KIND, "size_bytes": len(data)}
            if sha == RADEON_PC_SHA256:
                return self.add_bytes(data, RADEON_PC_KIND)
            if sha in KNOWN_ATI_SHA256:
                k, lbl = KNOWN_ATI_SHA256[sha]
                return self._store_slot_bytes(k, data, lbl)
            if sha in KNOWN_SYSTEM_ROM_SHA256:
                k, lbl = KNOWN_SYSTEM_ROM_SHA256[sha]
                return self._store_slot_bytes(k, data, lbl)
            if len(data) == PIPPIN_ROM_BYTES:
                lbl, _ = validate_pippin_rom_bytes(data)
                return self._store_slot_bytes(PIPPIN_KIND, data, lbl)
            # Fall back to super().add_bytes so its standard Quadra error message triggers.
            res = super().add_bytes(data)
            return {**res, "kind": QUADRA_KIND, "size_bytes": len(data)}

        if kind == QUADRA_KIND:
            res = super().add_bytes(data)
            return {**res, "kind": QUADRA_KIND, "size_bytes": len(data)}
        if kind not in ROM_SPECS:
            raise RomError(f"Unsupported ROM kind: {kind}")
        if kind in (RADEON_9800_KIND, RADEON_7000_KIND):
            _, label = validate_ati_rom_bytes(data, kind)
            return self._store_slot_bytes(kind, data, label)
        if kind == RADEON_PC_KIND:
            return self._store_slot_bytes(kind, data, validate_pc_radeon_rom_bytes(data))
        if kind in SYSTEM_ROM_KINDS:
            label = validate_system_rom_bytes(data, kind)
            return self._store_slot_bytes(kind, data, label)
        label, _ = validate_pippin_rom_bytes(data)
        return self._store_slot_bytes(PIPPIN_KIND, data, label)

    def remove_kind(self, kind: str) -> bool:
        if kind == QUADRA_KIND:
            return super().remove(quadra.ROM_SHA256)
        p = self._slot_path(kind)
        if p is None:
            return False
        try:
            p.unlink()
            return True
        except FileNotFoundError:
            return False

    async def download(
        self,
        kind: str,
        *,
        copyright_accepted: bool = False,
        progress: Callable[[float, str], None] | None = None,
        urls: tuple[str, ...] | None = None,
        expected_sha256: str | None = None,
        expected_bytes: int | None = None,
        ca_file: str | None = None,
        verify_tls: bool = True,
        timeout: float = 30.0,
    ) -> dict:
        """Download and SHA-256 verify a Quadra 800, Radeon, or Pippin ROM over HTTPS."""
        if kind not in ROM_SPECS:
            raise RomError(f"Automatic download is not supported for {kind!r}.")
        if copyright_accepted is not True:
            raise RomError("You must accept the copyright and software license notice before downloading.")

        spec = ROM_SPECS[kind]
        targets = urls if urls is not None else resolved_download_urls(kind)
        default_sha = quadra.ROM_SHA256 if kind == QUADRA_KIND else spec["sha256"]
        default_bytes = quadra.ROMS[quadra.ROM_SHA256]["bytes"] if kind == QUADRA_KIND else spec["size_bytes"]
        want_sha = (expected_sha256 or default_sha).lower()
        want_bytes = int(expected_bytes or default_bytes)
        dest = self._slot_path(kind)
        assert dest is not None

        existing = self._valid_slot_info(kind)
        if existing is not None and existing["sha256"] == want_sha:
            if progress:
                progress(1.0, f"{existing['label']} is already installed.")
            return {**existing, "added": False, "path": str(dest)}

        import aiohttp

        ssl_ctx: Any = None
        if not verify_tls:
            ssl_ctx = False
        elif ca_file:
            import ssl
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.load_verify_locations(cafile=ca_file)

        self._prepare_root()
        last_error = "Could not reach download server."
        for target_url in targets:
            if not _is_https_url(target_url):
                last_error = "ROM downloads require an HTTPS URL."
                continue
            if progress:
                progress(0.0, f"Connecting to {urlsplit(target_url).hostname}…")
            fd, tmp_name = tempfile.mkstemp(dir=self.root, prefix=f".{kind}-", suffix=".part")
            tmp_path = Path(tmp_name)
            try:
                os.fchmod(fd, 0o600)
                os.close(fd)
                fd = -1
                client_timeout = aiohttp.ClientTimeout(total=180.0, sock_connect=timeout, sock_read=timeout)
                async with aiohttp.ClientSession(
                    timeout=client_timeout,
                    connector=aiohttp.TCPConnector(ssl=ssl_ctx),
                    auto_decompress=False,
                ) as session:
                    resp = await _https_get(session, target_url)
                    async with resp:
                        if resp.status != 200:
                            last_error = f"The server returned HTTP {resp.status}."
                            continue
                        clen = resp.headers.get("Content-Length")
                        if clen is not None and clen.isdigit() and int(clen) != want_bytes:
                            last_error = f"Unexpected ROM size ({clen} bytes)."
                            continue
                        meter = TransferMeter(total=want_bytes, initial=0)
                        h = hashlib.sha256()
                        received = 0
                        last_report = 0.0
                        with open(tmp_path, "wb") as out:
                            async for chunk in resp.content.iter_chunked(64 * 1024):
                                received += len(chunk)
                                if received > want_bytes:
                                    raise RomError(
                                        f"Downloaded ROM exceeded expected size ({want_bytes} bytes)."
                                    )
                                out.write(chunk)
                                h.update(chunk)
                                now = time.monotonic()
                                if progress and (now - last_report >= 0.15 or received == want_bytes):
                                    last_report = now
                                    speed, eta = meter.update(received)
                                    progress(
                                        received / want_bytes,
                                        format_transfer_progress("Downloading ROM…", received, want_bytes, speed, eta),
                                    )
                if received != want_bytes:
                    last_error = f"Incomplete ROM download ({received} of {want_bytes} bytes)."
                    continue
                if progress:
                    progress(0.98, "Verifying ROM checksum…")
                digest = await asyncio.to_thread(sha256_file, tmp_path)
                if digest != want_sha:
                    last_error = f"Downloaded {spec['label']} failed SHA-256 verification."
                    continue
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, dest)
                info = self._valid_slot_info(kind) or {
                    "kind": kind,
                    "family": spec["family"],
                    "sha256": digest,
                    "label": spec["label"],
                    "size_bytes": want_bytes,
                }
                if progress:
                    progress(1.0, f"{info['label']} verified.")
                return {**info, "added": True, "path": str(dest)}
            except RomError as exc:
                last_error = str(exc)
            except Exception as exc:
                last_error = str(exc) or type(exc).__name__
            finally:
                if fd >= 0:
                    os.close(fd)
                tmp_path.unlink(missing_ok=True)
        raise RomError(f"Could not download {spec['label']}: {last_error}")


async def _https_get(session, url: str, headers: dict[str, str] | None = None):
    """GET following HTTPS-only redirects (allows Archive.org CDN mirror hosts)."""
    from yarl import URL
    from . import __version__

    current = url
    req_headers = {"User-Agent": f"RetroBoot/{__version__}", "Accept-Encoding": "identity", **(headers or {})}
    for _ in range(8):
        resp = await session.get(current, headers=req_headers, allow_redirects=False)
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location", "")
            nxt = str(resp.url.join(URL(loc)))
            resp.release()
            if not _is_https_url(nxt):
                raise RomError("ROM download redirected to a non-HTTPS URL.")
            current = nxt
            continue
        return resp
    raise RomError("Too many redirects while downloading ROM.")
