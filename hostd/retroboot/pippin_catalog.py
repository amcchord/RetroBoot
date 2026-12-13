"""Archive.org Apple / Bandai Pippin game catalog, resumable downloader, and streaming ISO extractor.

Ports ClassicMac 5.2.0 ``PippinGameCatalog``, ``PippinGameDownloader``, and
``CMachineArchive/pippin_zip.c`` cleanly to Python.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.parse import quote, urlsplit

from .util import TransferMeter, format_transfer_progress

log = logging.getLogger("retroboot.pippin_catalog")

REDUMP_URL = "https://archive.org/metadata/bandai-pippin-redump/files"
NON_REDUMP_URL = "https://archive.org/metadata/non-redump_apple-bandai_pippin/files"
MIN_DISC_ARCHIVE_BYTES = 1_048_576
MAX_DISC_ARCHIVE_BYTES = 1_200_000_000
MAX_DISC_UNCOMP_BYTES = 1_500_000_000
MAX_METADATA_BYTES = 8 * 1_048_576
MAX_CUE_BYTES = 262_144
IO_CHUNK = 65_536
RAW_SECTOR = 2352
ISO_SECTOR = 2048
RAW_SYNC_HEADER = b"\x00\xff\xff\xff\xff\xff\xff\xff\xff\xff\xff\x00"
DISC_EXTENSIONS = (".iso", ".img", ".toast", ".cdr", ".bin")
IMPORT_EXTENSIONS = DISC_EXTENSIONS + (".cue", ".zip")

REGION_LABELS = {
    "all": "All Regions",
    "usa": "USA",
    "japan": "Japan",
    "europe": "Europe",
    "other": "Other",
}

FEATURED_PREFIXES = (
    "super marathon",
    "pippin navigator",
    "@world basics",
    "macintosh on pippin",
    "mr. potato head",
    "power rangers",
    "saban's power rangers",
    "tamagotchi",
    "tunin' glue",
    "tv works",
)

ProgressFn = Callable[[float, str], None]


class PippinCatalogError(Exception):
    def __init__(self, message: str, code: str = "pippin_error"):
        super().__init__(message)
        self.code = code


def _is_https_url(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    u = urlsplit(url.strip())
    try:
        port = u.port
    except ValueError:
        return False
    return u.scheme.lower() == "https" and bool(u.hostname) and (port is None or port > 0)


def resolved_feed_urls() -> list[tuple[str, str, str]]:
    """Return ``(url, collection, source_label)`` tuples, honoring ``RETROBOOT_PIPPIN_GAMES_URL``."""
    raw = (os.environ.get("RETROBOOT_PIPPIN_GAMES_URL") or "").strip()
    if raw:
        if not _is_https_url(raw):
            raise PippinCatalogError("RETROBOOT_PIPPIN_GAMES_URL must be an HTTPS URL.", "invalid_catalog")
        return [(raw, "custom", "Archive.org")]
    return [
        (REDUMP_URL, "bandai-pippin-redump", "Redump"),
        (NON_REDUMP_URL, "non-redump_apple-bandai_pippin", "Archive.org"),
    ]


def detect_region(name: str) -> str:
    lower = (name or "").lower()
    if any(tok in lower for tok in ("(usa)", "(us)", ", usa)", "(usa,")):
        return "usa"
    if any(tok in lower for tok in ("(japan)", "(jp)", "(ja)")):
        return "japan"
    if any(tok in lower for tok in ("(europe)", "(eu)", "(uk)", "(france)", "(germany)")):
        return "europe"
    if "(world)" in lower or "(en" in lower:
        return "usa"
    return "other"


def clean_title(file_name: str) -> str:
    base = file_name[:-4] if file_name.lower().endswith(".zip") else os.path.splitext(file_name)[0]
    out: list[str] = []
    depth = 0
    for ch in base:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    result = "".join(out)
    while "  " in result:
        result = result.replace("  ", " ")
    return result.strip()


def featured_rank(title: str) -> int:
    lower = (title or "").lower()
    for idx, prefix in enumerate(FEATURED_PREFIXES):
        if prefix in lower:
            return idx
    return 10**9


def safe_base_filename(display_name: str) -> str:
    cleaned = re.sub(r'[/\\:*?"<>|\x00]', "-", display_name or "").strip()
    while cleaned.startswith("."):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        cleaned = "Pippin Disc"
    if len(cleaned) > 80:
        cleaned = cleaned[:80].strip()
    return cleaned


def archive_download_url(collection: str, file_name: str) -> str:
    return f"https://archive.org/download/{quote(collection, safe='')}/{quote(file_name, safe='')}"


def parse_archive_files(raw: bytes | str, collection: str, source_label: str) -> list[dict[str, Any]]:
    """Parse Archive.org metadata ``/files`` or custom ``games`` JSON into normalized entries."""
    if isinstance(raw, (bytes, bytearray)) and len(raw) > MAX_METADATA_BYTES:
        raise PippinCatalogError("The Pippin game catalog response was too large.", "invalid_catalog")
    try:
        envelope = json.loads(raw)
    except ValueError as exc:
        raise PippinCatalogError("The Pippin game catalog format is not recognized.", "invalid_catalog") from exc
    if not isinstance(envelope, dict):
        return []

    if isinstance(envelope.get("games"), list):
        out: list[dict[str, Any]] = []
        for g in envelope["games"]:
            if not isinstance(g, dict):
                continue
            url = g.get("downloadURL") or g.get("download_url")
            size = int(g.get("archiveBytes") or g.get("archive_bytes") or 0)
            if not _is_https_url(url) or not (MIN_DISC_ARCHIVE_BYTES <= size <= MAX_DISC_ARCHIVE_BYTES):
                continue
            display = str(g.get("displayName") or g.get("display_name") or g.get("title") or "").strip()
            if not display:
                continue
            region = str(g.get("region") or detect_region(display)).lower()
            if region not in REGION_LABELS or region == "all":
                region = detect_region(display)
            col = str(g.get("collection") or collection)
            fname = str(g.get("fileName") or g.get("file_name") or PurePosixPath(urlsplit(url).path).name or "disc.zip")
            title = clean_title(display) or str(g.get("title") or display)
            sha1 = str(g.get("sha1") or "").strip().lower()
            valid_sha1 = sha1 if re.fullmatch(r"[0-9a-f]{40}", sha1) else None
            rank = featured_rank(display)
            out.append({
                "id": str(g.get("id") or f"{col}/{fname}"),
                "title": title,
                "display_name": display,
                "region": region,
                "region_label": REGION_LABELS.get(region, "Other"),
                "source_label": str(g.get("sourceLabel") or g.get("source_label") or source_label),
                "collection": col,
                "file_name": fname,
                "download_url": url,
                "archive_bytes": size,
                "sha1": valid_sha1,
                "suggested_video_out": "pal" if region == "europe" else "ntsc",
                "featured": rank < 10**9,
                "featured_rank": rank,
            })
        return out

    records = envelope.get("result")
    if not isinstance(records, list):
        return []

    items: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict) or rec.get("source") != "original":
            continue
        priv = rec.get("private")
        if priv is True or str(priv).lower() in ("true", "1"):
            continue
        name = rec.get("name")
        if not isinstance(name, str) or "/" in name or "\\" in name:
            continue
        lower = name.lower()
        if not lower.endswith(".zip") or "[bios]" in lower:
            continue
        try:
            size = int(rec.get("size") or 0)
        except (TypeError, ValueError):
            continue
        if not (MIN_DISC_ARCHIVE_BYTES <= size <= MAX_DISC_ARCHIVE_BYTES):
            continue
        display = name[:-4]
        region = detect_region(display)
        title = clean_title(name) or display
        sha1 = str(rec.get("sha1") or "").strip().lower()
        valid_sha1 = sha1 if re.fullmatch(r"[0-9a-f]{40}", sha1) else None
        rank = featured_rank(display)
        items.append({
            "id": f"{collection}/{name}",
            "title": title,
            "display_name": display,
            "region": region,
            "region_label": REGION_LABELS.get(region, "Other"),
            "source_label": source_label,
            "collection": collection,
            "file_name": name,
            "download_url": archive_download_url(collection, name),
            "archive_bytes": size,
            "sha1": valid_sha1,
            "suggested_video_out": "pal" if region == "europe" else "ntsc",
            "featured": rank < 10**9,
            "featured_rank": rank,
        })
    return items


def merge_and_sort(lists: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Deduplicate by ``(normalized_title, region)`` preferring Redump, sorted with featured hits first."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for entries in lists:
        for entry in entries:
            norm = re.sub(r"[^a-z0-9]+", "", entry["title"].lower()) or entry["display_name"].lower()
            key = (norm, entry["region"])
            existing = by_key.get(key)
            if existing is None or (existing["source_label"] != "Redump" and entry["source_label"] == "Redump"):
                by_key[key] = entry
    return sorted(
        by_key.values(),
        key=lambda e: (e["featured_rank"], e["display_name"].lower(), e["id"]),
    )


def is_safe_archive_name(name: str) -> bool:
    if not name or len(name) > 1024 or "\x00" in name:
        return False
    if name[0] in ("/", "\\"):
        return False
    if len(name) >= 2 and name[0].isalpha() and name[1] == ":":
        return False
    for seg in re.split(r"[/\\]", name):
        if seg == "..":
            return False
    return True


def _is_ignored_entry(name: str) -> bool:
    if not name or name.endswith(("/", "\\")):
        return True
    if name.startswith(("__MACOSX/", "__MACOSX\\")):
        return True
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base.startswith(".")


def parse_cue_data_track(cue_text: str) -> tuple[str | None, int]:
    """Parse a ``.cue`` sheet for the first MODE1/MODE2 data track filename and payload offset hint."""
    current_file: str | None = None
    for raw_line in cue_text.splitlines():
        trim = raw_line.strip()
        upper = trim.upper()
        if upper.startswith("FILE "):
            m = re.match(r'^FILE\s+"([^"]+)"', trim, flags=re.IGNORECASE)
            if m:
                current_file = m.group(1)
            else:
                parts = trim.split()
                current_file = parts[1] if len(parts) >= 2 else None
        elif upper.startswith("TRACK ") and current_file:
            if "MODE1/2352" in upper:
                return current_file, 16
            if "MODE2/2352" in upper:
                return current_file, 24
            if "MODE1/2048" in upper:
                return current_file, 0
    return (current_file, 0) if current_file else (None, 0)


@dataclass
class CueTrack:
    track_number: int
    mode: str
    is_audio: bool
    sector_size: int
    file_ref: str
    pregap_frames: int = 0
    index00_frames: int | None = None
    index01_frames: int = 0
    has_index01: bool = False


def parse_cue_msf_frames(msf: str) -> int | None:
    m = re.fullmatch(r"(\d+):(\d{1,2}):(\d{1,2})", (msf or "").strip())
    if not m:
        return None
    mm, ss, ff = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if ss >= 60 or ff >= 75:
        return None
    return (mm * 60 + ss) * 75 + ff


def format_cue_msf_frames(total_frames: int) -> str:
    frames = max(0, int(total_frames))
    mm = frames // (60 * 75)
    ss = (frames // 75) % 60
    ff = frames % 75
    return f"{mm:02d}:{ss:02d}:{ff:02d}"


def _extract_cue_file_token(trimmed: str) -> str | None:
    m = re.match(r'^FILE\s+"([^"]+)"', trimmed, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    parts = trimmed.split()
    return parts[1] if len(parts) >= 2 else None


def parse_cue_tracks(cue_text: str) -> list[CueTrack]:
    """Parse all FILE / TRACK / PREGAP / INDEX records from a ``.cue`` sheet."""
    current_file: str | None = None
    tracks: list[CueTrack] = []
    for raw_line in cue_text.splitlines():
        trim = raw_line.strip()
        if not trim:
            continue
        upper = trim.upper()
        if upper.startswith("FILE "):
            name = _extract_cue_file_token(trim)
            if not name:
                continue
            if not is_safe_archive_name(name):
                raise PippinCatalogError("The .cue file references an unsafe track path.", "invalid_disc")
            current_file = name
            continue
        if upper.startswith("TRACK "):
            parts = trim.split()
            if len(parts) < 3:
                continue
            try:
                num = int(parts[1])
            except ValueError:
                continue
            if not current_file:
                raise PippinCatalogError("Track appeared before FILE in .cue file.", "invalid_disc")
            mode = parts[2].upper()
            is_audio = mode == "AUDIO"
            if mode.endswith("/2048"):
                sector_size = ISO_SECTOR
            elif mode.endswith("/2352") or is_audio:
                sector_size = RAW_SECTOR
            else:
                raise PippinCatalogError(f"Unsupported CUE track mode {mode}.", "invalid_disc")
            tracks.append(CueTrack(track_number=num, mode=mode, is_audio=is_audio,
                                   sector_size=sector_size, file_ref=current_file))
            continue
        if not tracks:
            continue
        last = tracks[-1]
        if upper.startswith("PREGAP "):
            parts = trim.split()
            if len(parts) >= 2:
                frames = parse_cue_msf_frames(parts[1])
                if frames is not None:
                    last.pregap_frames += frames
        elif upper.startswith("INDEX "):
            parts = trim.split()
            if len(parts) >= 3:
                try:
                    idx_num = int(parts[1])
                except ValueError:
                    continue
                frames = parse_cue_msf_frames(parts[2])
                if frames is None:
                    continue
                if idx_num == 0:
                    last.index00_frames = frames
                    if not last.has_index01:
                        last.index01_frames = frames
                elif idx_num == 1:
                    last.index01_frames = frames
                    last.has_index01 = True
    return tracks


def remove_cue_sidecars(dest_iso: Path) -> None:
    Path(str(dest_iso) + ".cue").unlink(missing_ok=True)
    Path(str(dest_iso) + ".cdda").unlink(missing_ok=True)


def find_multi_track_cue(source_path: Path) -> tuple[Path, list[CueTrack]] | None:
    src = Path(source_path)
    ext = src.suffix.lower()
    candidates: list[Path] = []
    if ext == ".cue":
        candidates.append(src)
    elif ext in (".bin", ".img", ".iso"):
        candidates.append(src.with_suffix(".cue"))
        candidates.append(Path(str(src) + ".cue"))
    for cand in candidates:
        if not cand.is_file() or cand.stat().st_size > MAX_CUE_BYTES:
            continue
        try:
            tracks = parse_cue_tracks(cand.read_text(encoding="utf-8", errors="replace"))
        except PippinCatalogError:
            continue
        if tracks and (len(tracks) > 1 or any(t.is_audio for t in tracks)):
            return cand, tracks
    return None


def _skip_bytes(stream, n: int) -> None:
    if n <= 0:
        return
    if stream.seekable():
        stream.seek(n, os.SEEK_CUR)
        return
    left = n
    while left > 0:
        chunk = stream.read(min(IO_CHUNK, left))
        if not chunk:
            raise PippinCatalogError("Unexpected EOF seeking track.", "invalid_disc")
        left -= len(chunk)


def _read_exact(stream, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise PippinCatalogError("Unexpected EOF reading track data.", "invalid_disc")
        buf.extend(chunk)
    return bytes(buf)


def _convert_multi_track_cue(
    tracks: list[CueTrack],
    open_member: Callable[[str], Any],
    size_of_member: Callable[[str], int],
    dest_iso: Path,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Convert a multi-track ``.cue`` into ``dest_iso`` + ``<dest_iso>.cdda`` + ``<dest_iso>.cue``."""
    data_idx = next((i for i, t in enumerate(tracks) if not t.is_audio), -1)
    if data_idx < 0:
        raise PippinCatalogError("No data track found in .cue file.", "invalid_disc")

    file_sizes: dict[str, int] = {}
    total_bytes = 0
    for t in tracks:
        if t.file_ref not in file_sizes:
            sz = size_of_member(t.file_ref)
            file_sizes[t.file_ref] = sz
            total_bytes += sz
    processed_bytes = 0
    if progress:
        progress(0, total_bytes)

    data_track = tracks[data_idx]
    data_file_bytes = file_sizes[data_track.file_ref]
    if data_file_bytes < data_track.sector_size or (data_file_bytes % data_track.sector_size) != 0:
        raise PippinCatalogError("Unsupported data track sector alignment in .cue file.", "invalid_disc")
    data_total_sectors = data_file_bytes // data_track.sector_size
    data_start_sector = data_track.index01_frames
    data_end_sector = data_total_sectors
    if data_idx + 1 < len(tracks) and tracks[data_idx + 1].file_ref == data_track.file_ref:
        nxt = tracks[data_idx + 1]
        boundary = nxt.index00_frames if nxt.index00_frames is not None else nxt.index01_frames
        data_end_sector = min(data_total_sectors, boundary)
    if data_end_sector <= data_start_sector:
        raise PippinCatalogError("Data track is empty in .cue file.", "invalid_disc")

    iso_part = dest_iso.with_name(f".{dest_iso.name}.part.{os.getpid()}")
    cdda_path = Path(str(dest_iso) + ".cdda")
    cdda_part = dest_iso.with_name(f".{cdda_path.name}.part.{os.getpid()}")
    cue_path = Path(str(dest_iso) + ".cue")
    cue_part = dest_iso.with_name(f".{cue_path.name}.part.{os.getpid()}")

    try:
        with open_member(data_track.file_ref) as data_in, open(iso_part, "wb") as iso_out:
            _skip_bytes(data_in, data_start_sector * data_track.sector_size)
            remaining = data_end_sector - data_start_sector
            payload_offset = 0 if data_track.sector_size == ISO_SECTOR else -1
            while remaining > 0:
                batch = min(256, remaining)
                chunk = _read_exact(data_in, batch * data_track.sector_size)
                if data_track.sector_size == ISO_SECTOR:
                    iso_out.write(chunk)
                else:
                    if payload_offset < 0:
                        mode_byte = chunk[15]
                        payload_offset = 24 if (mode_byte == 2 or "MODE2" in data_track.mode) else 16
                    out_buf = bytearray(batch * ISO_SECTOR)
                    for i in range(batch):
                        s = i * RAW_SECTOR + payload_offset
                        d = i * ISO_SECTOR
                        out_buf[d:d + ISO_SECTOR] = chunk[s:s + ISO_SECTOR]
                    iso_out.write(out_buf)
                remaining -= batch
                processed_bytes += len(chunk)
                if progress:
                    progress(min(processed_bytes, total_bytes), total_bytes)
            iso_out.flush()
            os.fsync(iso_out.fileno())

        cue_lines = [
            f'FILE "{dest_iso.name}" BINARY',
            f"  TRACK {data_track.track_number:02d} MODE1/2048",
            "    INDEX 01 00:00:00",
        ]
        audio_indices = [i for i, t in enumerate(tracks) if t.is_audio]
        if audio_indices:
            cue_lines.append(f'FILE "{cdda_path.name}" BINARY')
            cdda_cursor = 0
            with open(cdda_part, "wb") as cdda_out:
                for i in audio_indices:
                    t = tracks[i]
                    f_bytes = file_sizes[t.file_ref]
                    if (f_bytes % RAW_SECTOR) != 0:
                        raise PippinCatalogError(
                            f"Audio track {t.track_number} is not 2352-byte sector aligned.", "invalid_disc"
                        )
                    f_total = f_bytes // RAW_SECTOR
                    start_sec = t.index00_frames if t.index00_frames is not None else t.index01_frames
                    end_sec = f_total
                    if i + 1 < len(tracks) and tracks[i + 1].file_ref == t.file_ref:
                        nxt = tracks[i + 1]
                        boundary = nxt.index00_frames if nxt.index00_frames is not None else nxt.index01_frames
                        end_sec = min(f_total, boundary)
                    sector_count = max(0, end_sec - start_sec)

                    cue_lines.append(f"  TRACK {t.track_number:02d} AUDIO")
                    if t.pregap_frames > 0:
                        cue_lines.append(f"    PREGAP {format_cue_msf_frames(t.pregap_frames)}")
                    if t.index00_frames is not None and t.index00_frames < t.index01_frames:
                        cue_lines.append(f"    INDEX 00 {format_cue_msf_frames(cdda_cursor)}")
                        cue_lines.append(
                            f"    INDEX 01 {format_cue_msf_frames(cdda_cursor + (t.index01_frames - t.index00_frames))}"
                        )
                    else:
                        cue_lines.append(f"    INDEX 01 {format_cue_msf_frames(cdda_cursor)}")

                    if sector_count > 0:
                        with open_member(t.file_ref) as a_in:
                            _skip_bytes(a_in, start_sec * RAW_SECTOR)
                            left = sector_count
                            while left > 0:
                                batch = min(256, left)
                                chunk = _read_exact(a_in, batch * RAW_SECTOR)
                                cdda_out.write(chunk)
                                left -= batch
                                processed_bytes += len(chunk)
                                if progress:
                                    progress(min(processed_bytes, total_bytes), total_bytes)
                        cdda_cursor += sector_count
                cdda_out.flush()
                os.fsync(cdda_out.fileno())

        os.chmod(iso_part, 0o644)
        os.replace(iso_part, dest_iso)
        if audio_indices:
            os.chmod(cdda_part, 0o644)
            os.replace(cdda_part, cdda_path)
            cue_part.write_text("\n".join(cue_lines) + "\n", encoding="utf-8")
            os.chmod(cue_part, 0o644)
            os.replace(cue_part, cue_path)
        else:
            remove_cue_sidecars(dest_iso)
        if progress:
            progress(total_bytes, total_bytes)
        return dest_iso
    finally:
        iso_part.unlink(missing_ok=True)
        cdda_part.unlink(missing_ok=True)
        cue_part.unlink(missing_ok=True)


class _SectorWriter:
    """Streams raw 2352-byte MODE1/MODE2 or 2048-byte ISO sectors into a 2048-byte ``.iso`` file."""

    def __init__(self, out_file, expected_bytes: int, mode_hint: int = 0,
                 progress: Callable[[int, int], None] | None = None):
        self.out = out_file
        self.expected_bytes = expected_bytes
        self.mode_hint = mode_hint
        self.progress = progress
        self.mode: str | None = None  # "raw" | "iso"
        self.payload_offset = 16
        self._buf = bytearray()
        self.bytes_seen = 0
        self._last_reported = 0

    def _decide_mode(self) -> None:
        if (
            len(self._buf) >= 12
            and bytes(self._buf[:12]) == RAW_SYNC_HEADER
            and self.expected_bytes >= RAW_SECTOR
            and self.expected_bytes % RAW_SECTOR == 0
        ):
            m = self._buf[15] if len(self._buf) >= 16 else 0
            if m == 2:
                self.payload_offset = 24
            elif m == 1:
                self.payload_offset = 16
            elif self.mode_hint == 24:
                self.payload_offset = 24
            else:
                self.payload_offset = 16
            self.mode = "raw"
            return
        if self.expected_bytes >= ISO_SECTOR and self.expected_bytes % ISO_SECTOR == 0:
            self.mode = "iso"
            return
        raise PippinCatalogError("Unsupported disc image sector format.", "invalid_disc")

    def push(self, data: bytes) -> None:
        if not data:
            return
        self.bytes_seen += len(data)
        if self.bytes_seen > self.expected_bytes:
            raise PippinCatalogError("Disc image exceeded its declared size.", "invalid_disc")

        pos = 0
        if self.mode is None:
            take = min(len(data), RAW_SECTOR - len(self._buf))
            self._buf.extend(data[:take])
            pos += take
            if len(self._buf) < RAW_SECTOR and self.bytes_seen < self.expected_bytes:
                return
            self._decide_mode()
            if self.mode == "iso":
                self.out.write(self._buf)
                self._buf.clear()
            elif len(self._buf) == RAW_SECTOR:
                off = self.payload_offset
                self.out.write(self._buf[off:off + ISO_SECTOR])
                self._buf.clear()

        if self.mode == "iso":
            if pos < len(data):
                self.out.write(data[pos:])
        elif self.mode == "raw":
            view = memoryview(data)[pos:]
            if self._buf:
                need = RAW_SECTOR - len(self._buf)
                take = min(len(view), need)
                self._buf.extend(view[:take])
                view = view[take:]
                if len(self._buf) == RAW_SECTOR:
                    off = self.payload_offset
                    self.out.write(self._buf[off:off + ISO_SECTOR])
                    self._buf.clear()
            n_full = len(view) // RAW_SECTOR
            if n_full:
                off = self.payload_offset
                out_chunk = bytearray(n_full * ISO_SECTOR)
                for idx in range(n_full):
                    s = idx * RAW_SECTOR + off
                    d = idx * ISO_SECTOR
                    out_chunk[d:d + ISO_SECTOR] = view[s:s + ISO_SECTOR]
                self.out.write(out_chunk)
                view = view[n_full * RAW_SECTOR:]
            if len(view):
                self._buf.extend(view)

        if self.progress and (self.bytes_seen - self._last_reported >= 262_144 or self.bytes_seen == self.expected_bytes):
            self._last_reported = self.bytes_seen
            self.progress(self.bytes_seen, self.expected_bytes)

    def finish(self) -> None:
        if self.mode is None:
            self._decide_mode()
            if self.mode == "iso" and self._buf:
                self.out.write(self._buf)
                self._buf.clear()
        if self._buf or self.bytes_seen != self.expected_bytes:
            raise PippinCatalogError("Disc image ended early or had an incomplete sector.", "invalid_disc")
        if self.progress:
            self.progress(self.bytes_seen, self.expected_bytes)


def extract_zip_to_iso(zip_path: Path, dest_iso: Path, progress: Callable[[int, int], None] | None = None) -> Path:
    """Stream a Stored/Deflate ZIP containing ``.cue``+``.bin`` or ``.iso`` straight into a 2048-byte ``.iso``."""
    zip_path = Path(zip_path)
    dest_iso = Path(dest_iso)
    dest_iso.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_iso.with_name(f".{dest_iso.name}.part.{os.getpid()}")

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = []
            for info in zf.infolist():
                if not is_safe_archive_name(info.filename):
                    raise PippinCatalogError("Rejected unsafe path inside ZIP archive.", "invalid_disc")
                if not _is_ignored_entry(info.filename):
                    infos.append(info)

            cue_target: str | None = None
            mode_hint = 0
            cue_tracks: list[CueTrack] = []
            for info in infos:
                if info.filename.lower().endswith(".cue") and 0 < info.file_size <= MAX_CUE_BYTES:
                    if info.flag_bits & 0x1:
                        continue
                    try:
                        cue_text = zf.read(info).decode("utf-8", "replace")
                        parsed = parse_cue_tracks(cue_text)
                        if parsed and (len(parsed) > 1 or any(t.is_audio for t in parsed)):
                            cue_tracks = parsed
                            break
                        cue_target, mode_hint = parse_cue_data_track(cue_text)
                        if cue_target:
                            break
                    except (zipfile.BadZipFile, RuntimeError, ValueError, PippinCatalogError):
                        continue

            if cue_tracks:
                def _match_zip_info(ref: str):
                    if not is_safe_archive_name(ref):
                        raise PippinCatalogError("The .cue file references an unsafe binary path.", "invalid_disc")
                    ref_base = ref.replace("\\", "/").rsplit("/", 1)[-1].lower()
                    hit = next((i for i in infos if i.filename.lower() == ref.lower()), None)
                    if hit is None:
                        hit = next((i for i in infos if i.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() == ref_base), None)
                    if hit is None:
                        raise PippinCatalogError(f"Could not locate track file '{ref}' inside ZIP.", "invalid_disc")
                    if hit.flag_bits & 0x1:
                        raise PippinCatalogError("Encrypted ZIP entries are not supported.", "invalid_disc")
                    if hit.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                        raise PippinCatalogError("Unsupported ZIP compression method.", "invalid_disc")
                    if not (0 < hit.file_size <= MAX_DISC_UNCOMP_BYTES):
                        raise PippinCatalogError("Pippin disc image size is out of bounds.", "invalid_disc")
                    return hit

                return _convert_multi_track_cue(
                    cue_tracks,
                    lambda ref: zf.open(_match_zip_info(ref), "r"),
                    lambda ref: _match_zip_info(ref).file_size,
                    dest_iso,
                    progress=progress,
                )

            chosen = None
            if cue_target:
                if not is_safe_archive_name(cue_target):
                    raise PippinCatalogError("The .cue file references an unsafe binary path.", "invalid_disc")
                ref_base = cue_target.replace("\\", "/").rsplit("/", 1)[-1].lower()
                for info in infos:
                    if info.filename.lower() == cue_target.lower():
                        chosen = info
                        break
                if chosen is None:
                    for info in infos:
                        base = info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
                        if base == ref_base:
                            chosen = info
                            break
            if chosen is None:
                for info in infos:
                    if info.filename.lower().endswith(DISC_EXTENSIONS):
                        if chosen is None or info.file_size > chosen.file_size:
                            chosen = info

            if chosen is None:
                raise PippinCatalogError(
                    "The ZIP archive did not contain a Pippin CD image (.iso, .bin, or .img).",
                    "invalid_disc",
                )
            if chosen.flag_bits & 0x1:
                raise PippinCatalogError("Encrypted ZIP entries are not supported.", "invalid_disc")
            if chosen.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise PippinCatalogError("Unsupported ZIP compression method.", "invalid_disc")
            if not (0 < chosen.file_size <= MAX_DISC_UNCOMP_BYTES):
                raise PippinCatalogError("Pippin disc image size is out of bounds.", "invalid_disc")

            if progress:
                progress(0, chosen.file_size)

            with open(part_path, "wb") as out_f:
                writer = _SectorWriter(out_f, chosen.file_size, mode_hint=mode_hint, progress=progress)
                with zf.open(chosen, "r") as zstream:
                    while True:
                        chunk = zstream.read(IO_CHUNK)
                        if not chunk:
                            break
                        writer.push(chunk)
                writer.finish()
                out_f.flush()
                os.fsync(out_f.fileno())
        os.chmod(part_path, 0o644)
        os.replace(part_path, dest_iso)
        remove_cue_sidecars(dest_iso)
        return dest_iso
    except zipfile.BadZipFile as exc:
        raise PippinCatalogError("Invalid or corrupt Pippin ZIP archive.", "invalid_disc") from exc
    finally:
        part_path.unlink(missing_ok=True)


def convert_raw_bin_to_iso(src_path: Path, dest_iso: Path, progress: Callable[[int, int], None] | None = None) -> Path:
    """Convert a ``.cue``/``.bin`` (single or multi-track Red Book CD-DA) or copy an existing 2048-byte disc to ``dest_iso``."""
    src_path = Path(src_path)
    dest_iso = Path(dest_iso)
    dest_iso.parent.mkdir(parents=True, exist_ok=True)

    multi = find_multi_track_cue(src_path)
    if multi is not None:
        cue_path, tracks = multi
        base_dir = cue_path.parent.resolve()

        def _resolve_local_track(ref: str) -> Path:
            if not is_safe_archive_name(ref):
                raise PippinCatalogError("The .cue file references an unsafe binary path.", "invalid_disc")
            rel = ref.replace("\\", "/")
            cand = cue_path.parent / rel
            if not cand.is_file():
                cand = cue_path.parent / rel.rsplit("/", 1)[-1]
            if not cand.is_file() or cand.is_symlink():
                raise PippinCatalogError(f"Could not locate track file '{ref}' referenced by .cue.", "invalid_disc")
            resolved = cand.resolve()
            if resolved.parent != base_dir and base_dir not in resolved.parents:
                raise PippinCatalogError("The .cue file references a file outside its directory.", "invalid_disc")
            return resolved

        return _convert_multi_track_cue(
            tracks,
            lambda ref: open(_resolve_local_track(ref), "rb"),
            lambda ref: _resolve_local_track(ref).stat().st_size,
            dest_iso,
            progress=progress,
        )

    remove_cue_sidecars(dest_iso)

    actual = src_path
    mode_hint = 0
    if src_path.suffix.lower() == ".cue":
        if not src_path.is_file() or src_path.stat().st_size > MAX_CUE_BYTES:
            raise PippinCatalogError("The .cue file is empty or too large.", "invalid_disc")
        cue_text = src_path.read_text(encoding="utf-8", errors="replace")
        target_name, mode_hint = parse_cue_data_track(cue_text)
        if not target_name or not is_safe_archive_name(target_name):
            raise PippinCatalogError("Could not locate a valid data track in the .cue file.", "invalid_disc")
        base_name = target_name.replace("\\", "/").rsplit("/", 1)[-1]
        candidate = src_path.parent / base_name
        if not candidate.is_file():
            raise PippinCatalogError(
                f"Could not locate the referenced .bin data track for {src_path.name}.",
                "invalid_disc",
            )
        actual = candidate

    if not actual.is_file():
        raise PippinCatalogError("Could not open source disc image.", "invalid_disc")
    src_size = actual.stat().st_size
    if not (ISO_SECTOR <= src_size <= MAX_DISC_UNCOMP_BYTES):
        raise PippinCatalogError("Disc image size is empty or unsupported.", "invalid_disc")

    part_path = dest_iso.with_name(f".{dest_iso.name}.part.{os.getpid()}")
    try:
        if progress:
            progress(0, src_size)
        with open(actual, "rb") as in_f, open(part_path, "wb") as out_f:
            writer = _SectorWriter(out_f, src_size, mode_hint=mode_hint, progress=progress)
            while True:
                chunk = in_f.read(IO_CHUNK)
                if not chunk:
                    break
                writer.push(chunk)
            writer.finish()
            out_f.flush()
            os.fsync(out_f.fileno())
        os.chmod(part_path, 0o644)
        os.replace(part_path, dest_iso)
        remove_cue_sidecars(dest_iso)
        return dest_iso
    finally:
        part_path.unlink(missing_ok=True)


async def _https_get(session, url: str, headers: dict[str, str] | None = None):
    from yarl import URL
    from . import __version__

    current = url
    req_headers = {"User-Agent": f"RetroBoot/{__version__}", **(headers or {})}
    for _ in range(8):
        resp = await session.get(current, headers=req_headers, allow_redirects=False)
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location", "")
            nxt = str(resp.url.join(URL(loc)))
            resp.release()
            if not _is_https_url(nxt):
                raise PippinCatalogError("Download redirected to a non-HTTPS URL.", "redirect_rejected")
            current = nxt
            continue
        return resp
    raise PippinCatalogError("Too many redirects while downloading from Archive.org.", "redirect_rejected")


def _sha1_file(path: Path, progress: Callable[[int, int], None] | None = None) -> str:
    total = path.stat().st_size
    h = hashlib.sha1()
    done = 0
    if progress:
        progress(0, total)
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


class PippinCatalog:
    """Manages Archive.org Pippin game discovery, download, extraction, and installed ISOs."""

    def __init__(self, games_dir: Path, downloads_dir: Path | None = None, *,
                 timeout: float = 25.0, ca_file: str | None = None):
        self.games_dir = Path(games_dir)
        self.downloads_dir = Path(downloads_dir) if downloads_dir else (self.games_dir / ".cache")
        self.timeout = timeout
        self.ca_file = ca_file
        self.verify_tls = True
        self._cache: list[dict[str, Any]] | None = None
        self._cache_time = 0.0

    def _ssl(self):
        if not self.verify_tls:
            return False
        if not self.ca_file:
            return None
        import ssl
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cafile=self.ca_file)
        return ctx

    def iso_path_for(self, entry: dict[str, Any]) -> Path:
        base = safe_base_filename(entry.get("display_name") or entry.get("title") or "Pippin Disc")
        return self.games_dir / f"{base} (Pippin).iso"

    @staticmethod
    def is_valid_iso(path: Path) -> bool:
        try:
            st = os.lstat(path)
        except OSError:
            return False
        return (not os.path.islink(path)) and os.path.isfile(path) and st.st_size >= ISO_SECTOR and st.st_size % ISO_SECTOR == 0

    @staticmethod
    def disc_id_for_path(path: Path) -> str:
        return path.name

    def list_installed(self, active_disc: str | None = None) -> list[dict[str, Any]]:
        if not self.games_dir.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for p in sorted(self.games_dir.iterdir(), key=lambda x: x.name.lower()):
            if p.name.startswith(".") or p.suffix.lower() != ".iso":
                continue
            if not self.is_valid_iso(p):
                continue
            title = p.stem
            if title.endswith(" (Pippin)"):
                title = title[:-9]
            out.append({
                "id": p.name,
                "title": title,
                "file_name": p.name,
                "size_bytes": p.stat().st_size,
                "path": str(p),
                "active": bool(active_disc and active_disc in (p.name, p.stem, title)),
            })
        return out

    def resolve_disc(self, disc_id: str | None) -> dict[str, Any] | None:
        if not disc_id or disc_id == "none":
            return None
        for item in self.list_installed():
            if disc_id in (item["id"], item["file_name"], item["title"], Path(item["file_name"]).stem):
                return item
        return None

    def delete_disc(self, disc_id: str) -> bool:
        found = self.resolve_disc(disc_id)
        if found is None:
            return False
        p = Path(found["path"])
        p.unlink(missing_ok=True)
        remove_cue_sidecars(p)
        return True

    def list_usb_discs(self, drives: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        return self.scan_usb_discs(drives or [])

    async def list_catalog(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        entries = await self.fetch(force=refresh)
        return self.annotate_catalog(entries)

    async def download_game(
        self,
        entry_or_id: dict[str, Any] | str,
        *,
        copyright_accepted: bool = False,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        return await self.download_and_extract(
            entry_or_id, copyright_accepted=copyright_accepted, progress=progress
        )

    def scan_usb_discs(self, drives: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Scan mounted removable drives for ``.iso``/``.bin``/``.cue``/``.zip`` Pippin disc images."""
        out: list[dict[str, Any]] = []
        for drv in drives or []:
            mp = drv.get("mountpoint") or drv.get("path")
            if not mp:
                continue
            root = Path(mp)
            if not root.is_dir():
                continue
            label = str(drv.get("label") or root.name)
            try:
                candidates = sorted(root.iterdir(), key=lambda x: x.name.lower())
            except OSError:
                continue
            for p in candidates:
                if p.name.startswith(".") or p.is_symlink() or not p.is_file():
                    continue
                if p.suffix.lower() not in IMPORT_EXTENSIONS:
                    continue
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                if size < ISO_SECTOR or size > MAX_DISC_UNCOMP_BYTES:
                    continue
                out.append({
                    "id": str(p),
                    "name": p.name,
                    "label": p.stem,
                    "size_bytes": size,
                    "path": str(p),
                    "drive": label,
                })
        return out

    async def fetch(self, max_age: float = 300.0, force: bool = False) -> list[dict[str, Any]]:
        if not force and self._cache is not None and (time.monotonic() - self._cache_time) < max_age:
            return self._cache
        feeds = resolved_feed_urls()
        import aiohttp

        lists: list[list[dict[str, Any]]] = []
        first_error: Exception | None = None
        timeout = aiohttp.ClientTimeout(total=60.0, sock_connect=self.timeout, sock_read=self.timeout)
        async with aiohttp.ClientSession(
            timeout=timeout,
            connector=aiohttp.TCPConnector(ssl=self._ssl()),
            auto_decompress=True,
        ) as session:
            for url, collection, source_label in feeds:
                try:
                    resp = await _https_get(session, url)
                    async with resp:
                        if not (200 <= resp.status < 300):
                            raise PippinCatalogError(
                                f"Archive.org returned HTTP {resp.status}.", "network"
                            )
                        body = bytearray()
                        async for chunk in resp.content.iter_chunked(64 * 1024):
                            if len(body) + len(chunk) > MAX_METADATA_BYTES:
                                raise PippinCatalogError("Catalog response too large.", "invalid_catalog")
                            body.extend(chunk)
                    lists.append(parse_archive_files(bytes(body), collection, source_label))
                except Exception as exc:
                    if first_error is None:
                        first_error = exc
        merged = merge_and_sort(lists)
        if not merged and first_error is not None:
            raise PippinCatalogError(
                f"Could not load Pippin games from archive.org: {first_error}", "network"
            ) from first_error
        self._cache = merged
        self._cache_time = time.monotonic()
        return merged

    def annotate_catalog(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for e in entries:
            iso = self.iso_path_for(e)
            installed = self.is_valid_iso(iso)
            out.append({
                **e,
                "installed": installed,
                "iso_path": str(iso) if installed else None,
                "installed_id": iso.name if installed else None,
            })
        return out

    async def download_and_extract(
        self,
        entry_or_id: dict[str, Any] | str,
        *,
        copyright_accepted: bool = False,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """Resumably download a Pippin ZIP from Archive.org, verify SHA-1, and stream-extract ``.iso``."""
        if not copyright_accepted:
            raise PippinCatalogError(
                "You must confirm the copyright and license notice before downloading Pippin discs.",
                "copyright_required",
            )
        if isinstance(entry_or_id, str):
            entries = await self.fetch()
            entry = next((e for e in entries if e["id"] == entry_or_id), None)
            if entry is None:
                raise PippinCatalogError(f"Unknown Pippin game {entry_or_id!r}.", "not_found")
        else:
            entry = entry_or_id

        dest_iso = self.iso_path_for(entry)
        if self.is_valid_iso(dest_iso):
            if progress:
                progress(1.0, f"{entry['display_name']} is already installed.")
            return {
                "id": dest_iso.name,
                "title": entry["title"],
                "file_name": dest_iso.name,
                "size_bytes": dest_iso.stat().st_size,
                "path": str(dest_iso),
            }

        url = entry["download_url"]
        if not _is_https_url(url):
            raise PippinCatalogError("Pippin disc downloads require an HTTPS URL.", "invalid_url")

        self.games_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.games_dir, 0o755)
        self.downloads_dir.mkdir(parents=True, exist_ok=True)
        cache_key = re.sub(r"[^A-Za-z0-9._-]", "_", entry.get("sha1") or safe_base_filename(entry["display_name"]))
        zip_part = self.downloads_dir / f"{cache_key}.zip.part"

        total = int(entry.get("archive_bytes") or 0)
        have = zip_part.stat().st_size if zip_part.exists() else 0
        if total > 0 and have > total:
            zip_part.unlink(missing_ok=True)
            have = 0

        if total == 0 or have < total:
            await self._download_zip_part(url, zip_part, have, total, progress)

        expected_sha1 = (entry.get("sha1") or "").lower()
        if len(expected_sha1) == 40:
            if progress:
                progress(0.85, f"Verifying {entry['display_name']}…")
            digest = await asyncio.to_thread(_sha1_file, zip_part)
            if digest != expected_sha1:
                zip_part.unlink(missing_ok=True)
                raise PippinCatalogError(
                    "Downloaded Pippin archive failed SHA-1 verification and was removed. Please retry.",
                    "integrity",
                )

        def _extract_progress(done: int, ext_total: int) -> None:
            if progress and ext_total > 0:
                frac = 0.85 + 0.15 * min(1.0, done / ext_total)
                progress(frac, f"Extracting {entry['title']}… {int(done * 100 // ext_total)}%")

        if progress:
            progress(0.85, f"Extracting {entry['title']}…")
        await asyncio.to_thread(extract_zip_to_iso, zip_part, dest_iso, _extract_progress)
        zip_part.unlink(missing_ok=True)
        if progress:
            progress(1.0, f"{entry['title']} ready.")
        return {
            "id": dest_iso.name,
            "title": entry["title"],
            "file_name": dest_iso.name,
            "size_bytes": dest_iso.stat().st_size,
            "path": str(dest_iso),
        }

    async def _download_zip_part(
        self,
        url: str,
        zip_part: Path,
        existing_offset: int,
        expected_total: int,
        progress: ProgressFn | None,
    ) -> None:
        import aiohttp

        if progress:
            progress(0.0, f"Connecting to {urlsplit(url).hostname}…")

        have = existing_offset
        attempts = 0
        while True:
            attempts += 1
            try:
                timeout = aiohttp.ClientTimeout(total=3600.0, sock_connect=self.timeout, sock_read=self.timeout)
                async with aiohttp.ClientSession(
                    timeout=timeout,
                    connector=aiohttp.TCPConnector(ssl=self._ssl()),
                    auto_decompress=False,
                ) as session:
                    headers = {"Accept-Encoding": "identity"}
                    if have > 0:
                        headers["Range"] = f"bytes={have}-"
                    resp = await _https_get(session, url, headers)
                    async with resp:
                        if have > 0 and resp.status == 206:
                            cr = resp.headers.get("Content-Range", "")
                            if not cr.startswith(f"bytes {have}-"):
                                raise PippinCatalogError("Unexpected Content-Range from Archive.org.", "network")
                            mode = "ab"
                        elif 200 <= resp.status < 300:
                            have = 0
                            mode = "wb"
                        else:
                            raise PippinCatalogError(f"Archive.org returned HTTP {resp.status}.", "network")

                        clen = resp.headers.get("Content-Length")
                        total = expected_total
                        if total <= 0 and clen and clen.isdigit():
                            total = int(clen) + (have if resp.status == 206 else 0)
                        if total > 0 and shutil.disk_usage(zip_part.parent).free < (total - have) + 64 * 1024 * 1024:
                            raise PippinCatalogError("Not enough free space to download this Pippin disc.", "no_space")

                        meter = TransferMeter(total=total or None, initial=have)
                        last_report = 0.0
                        with open(zip_part, mode) as out_f:
                            async for chunk in resp.content.iter_chunked(IO_CHUNK):
                                have += len(chunk)
                                if total > 0 and have > total:
                                    raise PippinCatalogError("Downloaded archive exceeded expected size.", "integrity")
                                out_f.write(chunk)
                                now = time.monotonic()
                                if progress and (now - last_report >= 0.15 or (total and have == total)):
                                    last_report = now
                                    speed, eta = meter.update(have)
                                    frac = 0.85 * (have / total) if total > 0 else 0.0
                                    progress(
                                        frac,
                                        format_transfer_progress("Downloading game…", have, total or None, speed, eta),
                                    )
                if total > 0 and have != total:
                    raise PippinCatalogError(f"Download ended early ({have} of {total} bytes).", "network")
                return
            except PippinCatalogError:
                raise
            except Exception as exc:
                if attempts >= 4:
                    raise PippinCatalogError(
                        f"Could not finish downloading Pippin game: {exc}", "network"
                    ) from exc
                await asyncio.sleep(min(8, 2 ** attempts))

    async def import_local_disc(
        self,
        src_path: Path,
        *,
        name_hint: str | None = None,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """Import a local/USB ``.iso``, ``.bin``, ``.cue``, or ``.zip`` into ``games_dir``."""
        src = Path(src_path)
        if not src.is_file():
            raise PippinCatalogError("Selected Pippin disc file does not exist.", "not_found")
        ext = src.suffix.lower()
        if ext not in IMPORT_EXTENSIONS:
            raise PippinCatalogError(
                "Unsupported disc format. Choose a .iso, .bin, .cue, or .zip file.",
                "invalid_disc",
            )
        base = safe_base_filename(name_hint or src.stem)
        if not base.endswith(" (Pippin)"):
            dest_name = f"{base} (Pippin).iso"
        else:
            dest_name = f"{base}.iso"
        dest_iso = self.games_dir / dest_name
        self.games_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.games_dir, 0o755)

        def _conv_prog(done: int, total: int) -> None:
            if progress and total > 0:
                progress(min(1.0, done / total), f"Preparing {base}… {int(done * 100 // total)}%")

        if ext == ".zip":
            await asyncio.to_thread(extract_zip_to_iso, src, dest_iso, _conv_prog)
        else:
            await asyncio.to_thread(convert_raw_bin_to_iso, src, dest_iso, _conv_prog)
        if progress:
            progress(1.0, f"{base} ready.")
        title = base[:-9] if base.endswith(" (Pippin)") else base
        return {
            "id": dest_iso.name,
            "title": title,
            "file_name": dest_iso.name,
            "size_bytes": dest_iso.stat().st_size,
            "path": str(dest_iso),
        }
