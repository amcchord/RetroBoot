"""Installer: "Choose Systems to Install" (ARCHITECTURE section 8).

One checkable list of every Mac the installer can put on the disk, by source:

* **On this disc** -- machines embedded in the installer image
  (``installer/embedded/machines/<id>/`` in build order, the older single
  ``embedded/machine/``, and ``embedded/*.tar.gz`` archives).  Checked by default.
* **RetroBoot downloads** -- the private lab catalog (``catalog.json`` under the lab
  base URL, HTTP Basic auth; :mod:`retroboot.labauth`).  The base URL and sign-in
  come from the installation medium's ``retroboot/lab-auth.env``, hostd.json or the
  Sign In sheet.  Older versions of a family (``<family>-v<N>`` ids) are behind
  "Show older versions"; a Mac that is also on the disc is listed once, on the disc.
* **Internet** -- hostd's catalog (``catalog_url`` or the board's public catalog).
* **USB disk** -- machine archives on removable disks (:class:`ArchiveSources`).

Clicking a row checks or unchecks it (``activate: click``); with the keyboard,
arrows select and the Add/Remove button toggles.  The popup chooses the Mac that
starts first (default: the first Mac on the disc).  The total size is compared
with the destination's room for Macs and Continue is refused when it doesn't fit.
Hosted Macs are downloaded later, by the install job, straight onto the new disk.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .. import catalogs as _catalogs, labauth
from ..catalog import CatalogClient, ImportError_, download_of
from ..catalogs import (arrange, custom_label, entry_family, family_of, known_from, os_label, runnable,  # noqa: F401
                        runnable_families)
from ..jobs import Job, JobFailed, SUCCEEDED
from ..machines import QUADRA800, machine_slug
from . import ui
from .controller import ImageServers, Screen, WiFi

log = logging.getLogger("retroboot.installer")

MiB = 1024 ** 2
GiB = 1024 ** 3
# install-to-disk's fixed partitions (RBEFI, BIOS boot, two system slots) and alignment.
FIXED_BYTES = (256 + 1 + 3072 + 3072) * MiB + 2 * MiB
MARGIN = GiB                 # install-to-disk keeps 1 GiB free beside the Macs it copies
DOWNLOAD_RESERVE = 256 * MiB  # catalog.RESERVE: kept free while a download is stored
ARCHIVE_GROWTH = 2.5          # a USB archive's Mac takes about this much more than the archive

SOURCES = ("disc", "lab", "catalog", "usb")
SOURCE_LABEL = {"disc": "On this disc", "lab": "RetroBoot downloads", "catalog": "Internet", "usb": "USB disk"}
SOURCE_ICON = {"disc": "cd", "lab": "web", "catalog": "web", "usb": "usb"}

def room_for_macs(disk: dict) -> int:
    """Bytes the destination has for Macs (RBDATA less install-to-disk's margin). A
    destination with another layout names its fixed part (``fixed_bytes``: the free space
    after the installer on a Raspberry Pi card holds only the root besides RBDATA)."""
    fixed = disk.get("fixed_bytes")
    fixed = int(fixed) if isinstance(fixed, int) and fixed >= 0 else FIXED_BYTES
    return max(0, int(disk.get("size_bytes") or 0) - fixed - MARGIN)


@dataclass
class Choice:
    key: str                     # row id, unique: "<source>:<id>"
    source: str                  # disc | lab | catalog | usb
    kind: str                    # dir (copied by install-to-disk) | archive | catalog (installed by hostd)
    name: str
    os_version: str | None = None
    size: int | None = None      # bytes on the destination (estimate for archives)
    estimate: bool = False       # size is an estimate (an archive without a catalog entry)
    download: int = 0            # bytes downloaded first
    machine_id: str | None = None  # embedded directory's id, or the catalog entry's id
    path: Path | None = None     # embedded directory or archive file
    sha256: str | None = None    # archive sidecar / catalog download hash
    origin: str | None = None    # archive origin (usb:LABEL, embedded)
    entry: dict | None = None    # catalog entry
    catalog_url: str | None = None
    auth: labauth.LabAuth | None = field(default=None, repr=False)
    family: str | None = None
    version: int | None = None
    older: bool = False

    @property
    def remote(self) -> bool:
        return self.kind != "dir"

    def detail(self) -> str:
        where = SOURCE_LABEL[self.source] if self.source in SOURCE_LABEL else custom_label(self.catalog_url)
        if self.source == "usb" and self.origin and ":" in self.origin:
            where = f"USB disk “{self.origin.split(':', 1)[1][:24]}”"
        parts = [where]
        osl = os_label(self.os_version)
        if osl and osl.lower() not in self.name.lower():
            parts.append(osl)
        if self.entry is not None:
            hw_label = _catalogs.friendly_family_label(entry_family(self.entry))
            if hw_label:
                parts.append(hw_label)
        if self.size:
            parts.append(("about " if self.estimate else "") + ui.human_bytes(self.size))
        return " · ".join(parts)


def choice_os_group(c: Choice) -> str | None:
    """Return the shared OS group id for a picker Choice, or None for unversioned USB archives."""
    if c.entry is not None:
        return _catalogs.os_group(c.entry)
    if c.os_version:
        return _catalogs.os_group({"id": c.machine_id or "", "name": c.name, "osVersion": c.os_version})
    text = f"{c.machine_id or ''} {c.name}".lower()
    if any(k in text for k in ("win311", "win95", "win98", "windows", "mac os", "os9", "os8", "system ", "sys1", "sys3", "sys5", "sys6", "sys7", "tiger", "panther", "jaguar")):
        return _catalogs.os_group({"id": c.machine_id or "", "name": c.name, "osVersion": ""})
    if c.source == "disc":
        return _catalogs.os_group({"id": c.machine_id or "", "name": c.name, "osVersion": ""})
    return None


# --- discovering the Macs ----------------------------------------------------------------

def _dir_bytes(mdir: Path) -> int:
    """Bytes a machine directory will take on the destination: the disk's data (its build-time
    extent map, else its allocation) plus the other files."""
    total = 0
    for f in mdir.iterdir():
        try:
            if not f.is_file() or f.name.endswith(".extents"):
                continue
            if f.name == "disk.img":
                total += _disk_data_bytes(f)
            else:
                total += f.stat().st_size
        except OSError:
            continue
    return total


def _disk_data_bytes(disk: Path) -> int:
    st = disk.stat()
    try:
        ext = Path(str(disk) + ".extents")
        if ext.is_file() and ext.stat().st_size <= 64 * MiB:
            doc = json.loads(ext.read_text())
            if doc.get("format") == "retroboot-extents-1" and doc.get("size") == st.st_size and \
                    isinstance(doc.get("extents"), list):
                return sum(int(n) for _, n in doc["extents"])
    except (OSError, ValueError, TypeError):
        pass
    return min(st.st_size, st.st_blocks * 512)


def _machine_record(mdir: Path) -> dict | None:
    if not (mdir / "disk.img").is_file():
        return None
    try:
        if (mdir / "machine.json").is_file():
            meta = json.loads((mdir / "machine.json").read_text())
            return {"id": str(meta.get("id") or mdir.name), "name": str(meta.get("name") or "Mac OS")[:100],
                    "os_version": meta.get("os_version") if isinstance(meta.get("os_version"), str) else None,
                    "fixture": ((meta.get("source") or {}).get("fixture")
                                if isinstance(meta.get("source"), dict) else None)}
        if (mdir / "config.json").is_file():
            cfg = json.loads((mdir / "config.json").read_bytes()[:65536])
            name = str(cfg.get("name") or "Mac OS")[:100] if isinstance(cfg, dict) else "Mac OS"
            return {"id": machine_slug(name), "name": name, "os_version": None, "fixture": None}
    except (OSError, ValueError, AttributeError):
        log.warning("embedded machine %s is unreadable", mdir.name)
    return None


def embedded_choices(embedded: Path) -> list[Choice]:
    """Machines on the installer image: ``machines/<id>/`` in the order the build gave
    (``machines/order``), then the old single ``machine/``, then ``*.tar.gz`` archives."""
    out: list[Choice] = []
    dirs: list[Path] = []
    many = embedded / "machines"
    if many.is_dir():
        try:
            order = [l.strip() for l in (many / "order").read_text().splitlines() if l.strip()]
        except OSError:
            order = []
        found = sorted(d.name for d in many.iterdir() if d.is_dir() and not d.name.startswith("."))
        dirs += [many / n for n in order if n in found] + [many / n for n in found if n not in order]
    if (embedded / "machine").is_dir():
        dirs.append(embedded / "machine")
    seen: set[str] = set()
    for d in dirs:
        rec = _machine_record(d)
        if not rec or rec["id"] in seen:
            continue
        seen.add(rec["id"])
        fam, ver = family_of(rec["fixture"] or rec["id"])
        out.append(Choice(f"disc:{rec['id']}", "disc", "dir", rec["name"], rec["os_version"], _dir_bytes(d),
                          machine_id=rec["id"], path=d, family=fam, version=ver))
    return out


def archive_choice(a: dict) -> Choice:
    """An archive from ArchiveSources.list(): embedded (on the disc) or on a USB disk."""
    source = "disc" if a["origin"] == "embedded" else "usb"
    name = Path(a["name"]).name
    for suffix in (".tar.gz", ".tgz"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
    if a["origin"] == "usb:RBUSB" and a.get("sha256"):
        name = name.removesuffix("-" + a["sha256"][:12])
    return Choice(f"{'discarc' if source == 'disc' else 'usb'}:{a['id']}", source, "archive", name[:100] or "Mac OS",
                  None, int(a["bytes"] * ARCHIVE_GROWTH), estimate=True, path=Path(a["_path"]), sha256=a.get("sha256"),
                  origin=a["origin"])


def hosted_choices(sources: list[tuple[str, list[dict], str, object]], disc: list[Choice],
                   families: set[str] | None = None, platform=None) -> dict[str, list[Choice]]:
    """Catalog entries as choices per source (``(source, entries, url, auth)`` in priority
    order) with :func:`catalogs.arrange`, the same list rules as the installed system's: an id
    in two catalogs once, families together newest first, versions older than the newest
    (disc included) ``older``.  An entry that is also on the disc is left out (the disc's copy
    is offered, checked)."""
    known, newest = known_from([c.machine_id for c in disc] +
                               [f"{c.family}-v{c.version}" for c in disc if c.family])
    meta = {src: (url, auth) for src, _, url, auth in sources}
    out: dict[str, list[Choice]] = {src: [] for src, *_ in sources}
    for it in arrange(runnable([(src, entries) for src, entries, _, _ in sources], families, platform), known, newest):
        if it.known:
            continue
        e = it.entry
        dl = download_of(e)
        url, auth = meta[it.source]
        out[it.source].append(Choice(f"{it.source}:{e['id']}", it.source, "catalog", e["name"], e.get("osVersion"),
                                     e.get("requiredStorageBytes") or e.get("installedBytes"),
                                     download=dl["archiveBytes"], machine_id=e["id"], sha256=dl["sha256"], entry=e,
                                     catalog_url=url, auth=auth, family=it.family, version=it.version,
                                     older=it.older))
    return out


def hero_picks(choices: list[Choice]) -> tuple[Choice | None, Choice | None]:
    """Return ``(featured_deluxe, featured_base)`` for first-boot Mac selection.

    Uses :func:`catalogs.first_boot_picks` when present and matches ``os922-mega-deluxe``
    + clean ``os922-full`` across Choice lists. Returns ``(None, None)`` unless both exist.
    """
    fn = getattr(_catalogs, "first_boot_picks", None)
    if callable(fn):
        try:
            got = fn(choices)
            if isinstance(got, tuple) and len(got) == 2 and all(got):
                return got
        except Exception:
            pass

    def _id(c: Choice) -> str:
        return ((c.entry or {}).get("id") or c.machine_id or "").lower()

    deluxe = next((c for c in choices if not c.older and ("os922-mega-deluxe" in _id(c) or "mega-deluxe" in _id(c))), None)
    base = next((c for c in choices if not c.older and (
        "os922-full" in _id(c)
        or (c.os_version == "9.2.2" and "deluxe" not in _id(c) and "deluxe" not in c.name.lower())
    )), None)
    if deluxe and base and deluxe.key != base.key:
        return deluxe, base
    return None, None


class Picker:
    """What the Choose Macs window knows; kept in InstallerState across its sub-windows."""

    def __init__(self, panel):
        self.panel = panel
        self.app = panel.app
        self.found: dict[str, list[Choice]] = {s: [] for s in SOURCES}
        # Per hosted source: absent | loading | ready | offline | signin | rejected | error
        self.status: dict[str, dict] = {"lab": {"state": "absent"}, "catalog": {"state": "absent"},
                                        "usb": {"state": "loading"}, "disc": {"state": "loading"}}
        self.checked: set[str] = set()
        self.defaults_done = False
        self.touched = False                  # the user checked or unchecked a Mac
        self.recommended: str | None = None   # the download checked for a new computer
        self.startup: str | None = None
        self.show_older = False
        self.lab_client: CatalogClient | None = None
        self.loading = None
        self.hosted_lock = asyncio.Lock()
        self.custom: list[str] = []
        self.raw: dict[str, tuple[list[dict], str, object]] = {}   # hosted source -> (entries, url, auth)

    @property
    def st(self):
        return self.panel.st

    # -- sources -------------------------------------------------------------------
    def lab_source(self) -> tuple[str | None, labauth.LabAuth | None]:
        """(base URL, sign-in) of RetroBoot downloads: the Sign In sheet's, the medium's,
        hostd.json's; or only a base URL (from the medium) that needs a sign-in."""
        st = self.st
        for auth in (st.lab_auth, st.media_lab.auth if st.media_lab else None, self.app.lab_auth):
            if auth is not None:
                return auth.base_url, auth
        if st.media_lab:
            return st.media_lab.base_url, None
        return None, None

    async def load(self, hosted: bool = True, usb: bool = True) -> None:
        app = self.app
        self.found["disc"] = embedded_choices(app.paths.installer_dir / "embedded")
        self.status["disc"] = {"state": "ready"}
        target = self.st.target or {}
        if target.get("mode") == "images":
            self.found["disc"] = self.found["usb"] = []
            self.status["usb"] = {"state": "ready"}
        elif usb:
            try:
                if target.get("mode") == "portable":
                    await app.archives.list(only=target["path"] + "4")
                else:
                    await app.archives.list()            # mounts USB disks read-only until the end
                archives = list(app.archives.known.values())
            except Exception:  # noqa: BLE001 -- a USB problem never blocks the installer
                log.exception("archive scan failed")
                archives = []
            self.found["disc"] += [archive_choice(a) for a in archives if a["origin"] == "embedded"]
            self.found["usb"] = [archive_choice(a) for a in archives if a["origin"] != "embedded"]
            self.status["usb"] = {"state": "ready"}
        self._defaults()
        self._prune(keep_hosted=True)
        await self._changed()
        if hosted:
            await self.load_hosted()

    async def load_hosted(self) -> None:
        async with self.hosted_lock:
            await self._load_hosted()

    async def _load_hosted(self) -> None:
        base, auth = self.lab_source()
        public = self.app.catalog.url
        lab_url = labauth.catalog_url(base) if base else None
        if lab_url and public == lab_url:   # a lab device whose hostd.json already names the lab catalog
            public = None
        custom = self.app.catalogs.custom_clients((public, lab_url))
        for src in self.custom:
            self.raw.pop(src, None)
            self.status.pop(src, None)
            self.found.pop(src, None)
        self.custom = [src for src, _ in custom]
        self.status.update({src: {"state": "loading"} for src in self.custom})
        self.found.update({src: [] for src in self.custom})
        self.status["lab"] = {"state": "loading" if base else "absent"}
        self.status["catalog"] = {"state": "loading" if public else "absent"}
        await self._changed()
        try:
            online = bool(await self.app.network.all_addresses())
        except Exception:
            online = False
        if base:
            if not online:
                self.status["lab"] = {"state": "offline"}
            elif auth is None:
                self.status["lab"] = {"state": "signin"}
            else:
                await self._fetch_lab(lab_url, auth)
        if public:
            if not online:
                self.status["catalog"] = {"state": "offline"}
            else:
                try:
                    self.raw["catalog"] = (await self.app.catalog.fetch(), public, self.app.lab_auth)
                    self.status["catalog"] = {"state": "ready"}
                except ImportError_ as exc:
                    self.raw.pop("catalog", None)
                    self.status["catalog"] = {"state": "error", "message": exc.message}
        else:
            self.raw.pop("catalog", None)
        if not base:
            self.raw.pop("lab", None)
        if online:
            await asyncio.gather(*(self._fetch_custom(src, client) for src, client in custom))
        else:
            self.status.update({src: {"state": "offline"} for src in self.custom})
        # A failed scan must not offer a stale download. Keep the checked keys
        # until a successful refresh tells us which systems are still offered.
        for src in ("lab", "catalog", *self.custom):
            if self.status[src]["state"] != "ready":
                self.raw.pop(src, None)
        self._rebuild_hosted()
        self._prune()
        if self.recommended not in self.checked and not self.get(self.recommended):
            self.recommended = None
        self._recommend()
        await self._changed()

    def _recommend(self) -> None:
        """Check the recommended download (Mega Deluxe when offered on first boot, else the
        newest standard Mac OS this computer runs) once, when it fits."""
        if not self.touched and self.recommended and self.checked == {self.recommended}:
            if self.st.target and self.needed() > room_for_macs(self.st.target):
                self.checked.clear()
                self.recommended = None
        if self.touched or self.checked or self.recommended is not None:
            return
        from ..catalogs import recommended
        hosted = [c for src in ("lab", "catalog", *self.custom) for c in self.found.get(src, [])]
        deluxe, base = hero_picks(hosted)
        target = self.st.target
        room = room_for_macs(target) if target else None
        def _fits(c: Choice) -> bool:
            installed = 0 if (target or {}).get("mode") == "images" else c.size or 0
            return room is None or installed + c.download + DOWNLOAD_RESERVE <= room

        d_id = ((deluxe.entry or {}).get("id") or deluxe.machine_id or "").lower() if deluxe else ""
        has_922 = any(str(c.os_version or "").startswith("9.2.2") for c in hosted)
        hero_ok = deluxe is not None and base is not None and ("mega-deluxe" in d_id or not has_922)
        pick = None
        if hero_ok:
            pick = deluxe if _fits(deluxe) else (base if _fits(base) else None)
        if pick is None:
            cand = recommended(hosted)
            if cand is not None and _fits(cand):
                pick = cand
        if pick is None:
            return
        self.recommended = pick.key
        self.checked.add(pick.key)
        self._fix_startup()

    async def _fetch_custom(self, src, client):
        try:
            self.raw[src] = (await client.fetch(), client.url, None)
            self.status[src] = {"state": "ready"}
        except ImportError_ as exc:
            self.status[src] = {"state": "error", "message": exc.message}

    def _rebuild_hosted(self) -> None:
        sources = ("lab", "catalog", *self.custom)
        order = [(src, *self.raw[src]) for src in sources if src in self.raw]
        got = hosted_choices(order, self.found["disc"], runnable_families(self.app.paths, self.app.platform),
                             self.app.platform)
        for src in sources:
            self.found[src] = got.get(src, [])

    async def _fetch_lab(self, url: str, auth: labauth.LabAuth) -> None:
        if self.lab_client is None or self.lab_client.url != url or self.lab_client.auth is not auth:
            self.lab_client = CatalogClient(url, self.app.paths.downloads, ca_file=self.app.cfg.catalog_ca_file,
                                            auth=auth)
        try:
            self.raw["lab"] = (await self.lab_client.fetch(), url, auth)
            self.status["lab"] = {"state": "ready"}
        except ImportError_ as exc:
            self.raw.pop("lab", None)
            self.status["lab"] = {"state": "rejected" if exc.code == "auth_required" else "error",
                                  "message": exc.message}

    async def sign_in(self, auth: labauth.LabAuth) -> str | None:
        """Try a sign-in against the lab catalog; None when accepted, else the reason."""
        url = labauth.catalog_url(auth.base_url)
        client = CatalogClient(url, self.app.paths.downloads, ca_file=self.app.cfg.catalog_ca_file, auth=auth)
        try:
            entries = await client.fetch(max_age=0)
        except ImportError_ as exc:
            return "The user name or password is not correct." if exc.code == "auth_required" else exc.message
        self.lab_client = client
        self.raw["lab"] = (entries, url, auth)
        self._rebuild_hosted()
        self.status["lab"] = {"state": "ready"}
        self._recommend()
        return None

    async def _changed(self) -> None:
        scr = self.panel.screen
        if isinstance(scr, ChooseMacs) and self.panel.visible:
            await self.panel.refresh()

    # -- choices -------------------------------------------------------------------
    def all(self) -> list[Choice]:
        return [c for s in (*SOURCES[:-1], *self.custom, "usb") for c in self.found[s]]

    def get(self, key: str | None) -> Choice | None:
        return next((c for c in self.all() if c.key == key), None)

    def visible(self) -> list[Choice]:
        return [c for c in self.all() if self.show_older or not c.older or c.key in self.checked]

    def has_older(self) -> bool:
        return any(c.older for c in self.all())

    def chosen(self) -> list[Choice]:
        return [c for c in self.all() if c.key in self.checked]

    def _defaults(self) -> None:
        if self.defaults_done:
            return
        self.defaults_done = True
        self.checked |= {c.key for c in self.found["disc"]}
        if self.startup is None:
            self.startup = next((c.key for c in self.found["disc"] if c.kind == "dir"),
                                next((c.key for c in self.found["disc"]), None))

    def _prune(self, keep_hosted: bool = False) -> None:
        """Forget checks of Macs that are no longer offered (a USB disk was removed, a
        catalog no longer lists them)."""
        keys = {c.key for c in self.all()}
        pending = {src for src in ("lab", "catalog", *self.custom)
                   if keep_hosted or self.status[src]["state"] in ("offline", "error")}
        self.checked = {k for k in self.checked if k in keys or k.split(":", 1)[0] in pending}
        self._fix_startup()

    def _fix_startup(self) -> None:
        if self.startup not in self.checked:
            chosen = self.chosen()
            self.startup = chosen[0].key if chosen else None

    def startup_choice(self) -> Choice | None:
        """The Mac that starts first: the chosen one, else the first checked."""
        chosen = self.chosen()
        return next((c for c in chosen if c.key == self.startup), chosen[0] if chosen else None)

    def toggle(self, key: str) -> None:
        if not self.get(key):
            return
        # An untouched recommendation is a default, not an extra system the
        # user requested. A second explicit selection still adds another disk.
        if not self.touched and self.checked == {self.recommended} and key != self.recommended:
            self.checked.clear()
        self.touched = True
        self.checked ^= {key}
        self._fix_startup()

    # -- space ---------------------------------------------------------------------
    def needed(self) -> int:
        chosen = self.chosen()
        if (self.st.target or {}).get("mode") == "images":
            return self.download_bytes() + DOWNLOAD_RESERVE
        need = sum(c.size or 0 for c in chosen)
        downloads = [c.download for c in chosen if c.kind == "catalog"]
        if downloads:   # one archive is stored at a time, then removed
            need += max(downloads) + DOWNLOAD_RESERVE
        return need

    def download_bytes(self) -> int:
        return sum(c.download for c in self.chosen() if c.kind == "catalog")


# --- windows -------------------------------------------------------------------------------

class ChooseMacs(Screen):
    doc_id = "installer-macs"
    guest_background_ok = False
    tick = 5.0          # while offline, notice a network (Wi-Fi from network.conf joins late)

    def __init__(self, panel):
        super().__init__(panel)
        st = panel.st
        if st.picker is None:
            st.picker = Picker(panel)
        self.ps: Picker = st.picker
        self.selected: str | None = None
        self.show_library: bool | None = None
        self.os_filter: str | None = None
        self.os_filter_touched: bool = False
        self._online_check = False
        if self.ps.loading is None or self.ps.loading.done():
            self.ps.loading = self.app.loop.create_task(self.ps.load())

    @property
    def st(self):
        return self.panel.st

    def _os_groups(self, choices: list[Choice]) -> list[tuple[str, str, int, int]]:
        chosen = self.ps.chosen()
        out = []
        for gid, title, _sub in _catalogs.OS_GROUPS:
            if gid == "pippin":
                continue
            total = sum(1 for c in choices if choice_os_group(c) == gid)
            if total:
                sel_n = sum(1 for c in chosen if choice_os_group(c) == gid)
                short_title = _catalogs.OS_GROUP_SHORT_LABELS.get(gid, title)
                out.append((gid, short_title, total, sel_n))
        return out

    def status_rows(self) -> list[dict]:
        rows = []
        for src in ("lab", "catalog", *self.ps.custom):
            state = self.ps.status[src]["state"]
            reason = {"loading": "Looking…", "offline": "Not connected to a network",
                      "signin": "Sign in to see these systems", "rejected": "The sign-in was not accepted",
                      "error": "Could not be loaded"}.get(state)
            if reason and not self.ps.found[src]:
                rows.append(ui.row(f"status:{src}", SOURCE_LABEL.get(src) or self.app.catalogs.label(src), reason, SOURCE_ICON.get(src, "web"), checked=False,
                                   disabled=True))
        return rows

    def notes(self) -> list[str]:
        """Why hosted Macs are missing, one sentence each."""
        out = []
        lab, cat = self.ps.status["lab"], self.ps.status["catalog"]
        if "offline" in (lab["state"], cat["state"]):
            connection = "Connect Ethernet" if self.st.has_wifi is False else "Connect Ethernet or join Wi-Fi"
            if self.st.target.get("usb_identity"):
                out.append(f"{connection} to download systems.")
            else:
                out.append(f"{connection} to download systems. Or insert a USB disk with system archives "
                           "and choose Check Again.")
        if any(self.ps.status[src]["state"] == "loading" for src in ("catalog", "lab", *self.ps.custom)):
            out.append("Looking for downloads…" if self.st.target.get("mode") == "images" else
                       "Looking for downloads… You can use a USB archive or install RetroBoot only.")
        if lab["state"] == "signin":
            out.append("RetroBoot downloads needs a user name and password. Click Sign In….")
        elif lab["state"] == "rejected":
            out.append("RetroBoot downloads did not accept the sign-in. Click Sign In… to try again.")
        elif lab["state"] == "error":
            out.append(f"RetroBoot downloads: {lab.get('message') or 'the list could not be loaded.'}")
        if cat["state"] == "error":
            out.append(f"Internet: {cat.get('message') or 'the catalog could not be loaded.'}")
        if self.st.media_lab_error:
            out.append(f"The sign-in file on the installation media was not used: {self.st.media_lab_error}.")
        return out

    def fits(self) -> bool:
        return self.ps.needed() <= room_for_macs(self.st.target)

    def doc(self):
        ps, d = self.ps, self.st.target
        saving = d.get("mode") == "images"
        chosen = ps.chosen()
        all_vis = ps.visible()
        deluxe, base = hero_picks(ps.all())
        d_id = ((deluxe.entry or {}).get("id") or deluxe.machine_id or "").lower() if deluxe else ""
        has_922 = any(str(c.os_version or "").startswith("9.2.2") for c in ps.all())
        hero_shown = (
            not (ps.found["disc"] or ps.found["usb"])
            and deluxe is not None and base is not None
            and ("mega-deluxe" in d_id or not has_922)
        )
        non_hero_checked = any(c.key not in {deluxe.key, base.key} for c in chosen) if hero_shown else False
        show_lib = not hero_shown or bool(self.show_library) or non_hero_checked or len(chosen) > 1

        groups = self._os_groups(all_vis)
        has_os_filter = show_lib and len(groups) > 1
        if has_os_filter:
            valid_gids = {g[0] for g in groups} | {"all"}
            if not self.os_filter_touched or self.os_filter not in valid_gids:
                self.os_filter = choice_os_group(chosen[0]) if chosen else None
                if self.os_filter not in valid_gids:
                    self.os_filter = "os9" if "os9" in valid_gids else groups[0][0]
            vis = all_vis if self.os_filter == "all" else [
                c for c in all_vis if choice_os_group(c) in (self.os_filter, None)
            ]
        else:
            vis = all_vis

        rows = [ui.row(c.key, c.name, recommended_detail(c.detail()) if c.key == ps.recommended else c.detail(),
                       SOURCE_ICON.get(c.source, "web"), checked=c.key in ps.checked)
                for c in vis]
        rows += self.status_rows()
        if not rows:
            rows = [ui.row("status:none", "Looking for systems…" if ps.status["disc"]["state"] == "loading"
                           else "No systems found", None, "mac", checked=False, disabled=True)]
        if not ps.get(self.selected) or not any(c.key == self.selected for c in vis):
            self.selected = next((c.key for c in vis if c.key in ps.checked), vis[0].key if vis else None)
        sel = self.selected if ps.get(self.selected) else None

        items = []
        if hero_shown and not show_lib:
            hero_val = deluxe.key if deluxe.key in ps.checked else (base.key if base.key in ps.checked else "")
            is_mega = d_id.startswith("os922-mega-deluxe")

            def featured(c: Choice, label: str) -> tuple[str, str]:
                required = (0 if saving else c.size or 0) + c.download + DOWNLOAD_RESERVE
                if required > room_for_macs(d):
                    label += " (needs more space)"
                elif c.key == ps.recommended:
                    label += " (Recommended)"
                return c.key, label

            items.append(ui.group("Choose a system", [
                ui.radio("hero_pick", "", [
                    featured(deluxe, "Mac OS 9.2.2 Mega Deluxe" if is_mega else deluxe.name),
                    featured(base, "Mac OS 9.2.2 (Clean)" if is_mega else base.name),
                ], hero_val),
                ui.text(("Mega Deluxe includes Kid Pix Studio Deluxe and games. " if is_mega else "Deluxe includes apps and games. ")
                        + f"Download {ui.human_bytes(deluxe.download)}.", "small"),
                ui.text(f"Clean starts with a basic desktop. Download {ui.human_bytes(base.download)}.", "small"),
            ]))
            lib_n = len(ps.all())
            items.append(ui.checkbox("library", f"Browse all {lib_n} systems", show_lib))

        elif hero_shown:
            items.append(ui.checkbox("library", f"Browse all {len(ps.all())} systems", True,
                                     disabled=non_hero_checked or len(chosen) > 1))
        if show_lib:
            if has_os_filter:
                os_options = [
                    (gid, f"{short_title} ({sel_n} selected)" if sel_n else short_title)
                    for gid, short_title, _total, sel_n in groups
                ]
                total_sel = len(chosen)
                os_options.append(("all", f"All Versions ({total_sel} selected)" if total_sel else "All Versions"))
                items.append(ui.text("Select another system to replace the recommendation."
                                     if not ps.touched and ps.recommended in ps.checked else
                                     "Select one or more editions. Press Space to add or remove one."))
                items.append(ui.popup("os_group", "OS Version:", os_options, self.os_filter))
            elif all_vis:
                items.append(ui.text("Click a system or press Space to select it for installation."))
            items.append(ui.lst("macs", rows, sel, rows=min(5, len(rows)), activate="click"))
            if ps.has_older():
                items.append(ui.checkbox("older", "Show older versions", ps.show_older))

        first = ps.startup_choice()
        if len(chosen) >= 2 and not saving:
            items.append(ui.popup("startup", "Starts first:", [(c.key, c.name) for c in chosen] or [("none", "—")],
                                  first.key if first else "none", disabled=len(chosen) < 2))
        room = room_for_macs(d)
        need = ps.needed()
        if not chosen:
            if all_vis:
                items.append(ui.text("Choose images to save." if saving else
                                     "Choose a system now, or add one after installing RetroBoot."))
        elif need > room:
            if len(chosen) == 1:
                subject = "This system needs"
                remedy = "Choose a smaller edition or a larger disk."
            else:
                subject = "These systems need"
                remedy = "Uncheck a system or choose a larger disk."
            items.append(ui.text(f"{subject} {ui.human_bytes(need)}, but “{d['model']}” has room for "
                                 f"{ui.human_bytes(room)}. {remedy}", "emphasis"))
        else:
            n = len(chosen)
            dl = ps.download_bytes()
            if saving:
                items.append(ui.text(f"Download {ui.human_bytes(dl)} to this stick. "
                                     f"{ui.human_bytes(room)} available.", "small"))
            else:
                items.append(ui.text(f"{n} system{'s' if n != 1 else ''}: {ui.human_bytes(need)} of "
                                 f"{ui.human_bytes(room)} available on “{d['model']}”"
                                 + (f", {ui.human_bytes(dl)} to download during installation." if dl else "."),
                                 "small"))
        notes = self.notes()
        for note in notes:
            items.append(ui.text(note, "small"))
        if not saving and not chosen and not all_vis:
            items.append(ui.text("Install RetroBoot Only lets you choose a system after restart.", "small"))
        items.append(ui.buttons(ui.btn("servers", "Image Servers…", align="left"),
                                ui.btn("retry", "Check Again", disabled=any(v["state"] == "loading" for v in ps.status.values()))
                                if not all_vis or notes else None,
                                None if saving else ui.btn("host-only", "Install RetroBoot Only…")))
        sel_c = ps.get(sel)
        buttons = []
        if show_lib and sel_c is not None:
            buttons.append(ui.btn("toggle", "Remove" if sel_c.key in ps.checked else "Add", align="left"))
        if "offline" in (ps.status["lab"]["state"], ps.status["catalog"]["state"]) or \
                ps.status["catalog"]["state"] == "error":
            if self.st.has_wifi is not False or d.get("usb_identity"):
                buttons.append(ui.btn("wifi", "Wi-Fi…"))
        if ps.status["lab"]["state"] in ("signin", "rejected"):
            buttons.append(ui.btn("signin", "Sign In…"))
        buttons += [ui.btn("back", "Back"),
                    ui.btn("continue", "Continue", default=True, disabled=not chosen or need > room)]
        items.append(ui.buttons(*buttons))
        return ui.window(self.doc_id, "Save Images to USB" if saving else "Choose Systems to Install", items, width=540,
                         focus=("macs" if show_lib else "hero_pick") if all_vis else None)

    async def on_tick(self):
        if self._online_check or "offline" not in (self.ps.status["lab"]["state"], self.ps.status["catalog"]["state"]):
            return
        self._online_check = True
        try:
            try:
                connected = await self.app.network.all_addresses()
            except Exception:
                return
            if connected:
                self.app.loop.create_task(self.ps.load_hosted())
        finally:
            self._online_check = False

    async def change(self, id, value):
        ps = self.ps
        if id == "hero_pick" and isinstance(value, str):
            deluxe, base = hero_picks(ps.all())
            hero_keys = {c.key for c in (deluxe, base) if c is not None}
            if value in hero_keys and ps.get(value):
                ps.checked -= hero_keys
                ps.checked.add(value)
                ps.touched = True
                ps._fix_startup()
                self.selected = value
                await self.panel.refresh()
        elif id == "library":
            self.show_library = bool(value)
            await self.panel.refresh()
        elif id == "os_group" and isinstance(value, str):
            self.os_filter = value
            self.os_filter_touched = True
            await self.panel.refresh()
        elif id == "macs":
            before = ps.get(self.selected)
            self.selected = value if isinstance(value, str) else None
            after = ps.get(self.selected)
            if (before is None) != (after is None) or (before and after and
                                                       (before.key in ps.checked) != (after.key in ps.checked)):
                await self.panel.refresh()     # the Add/Remove button follows the selection
        elif id == "older":
            ps.show_older = bool(value)
            await self.panel.refresh()
        elif id == "startup" and ps.get(value) and value in ps.checked:
            ps.startup = value

    async def action(self, id, values):
        from .installer import Destination, InstallSettings
        p, ps = self.panel, self.ps
        if values.get("startup") in ps.checked:
            ps.startup = values["startup"]
        if id == "macs":
            key = values.get("macs")
            if ps.get(key):
                self.selected = key
                ps.toggle(key)
                await p.refresh()
        elif id == "toggle" and ps.get(self.selected):
            ps.toggle(self.selected)
            await p.refresh()
        elif id == "retry":
            if ps.loading is None or ps.loading.done():
                ps.loading = self.app.loop.create_task(ps.load())
        elif id == "wifi":
            async def connected():
                await p.show(self)
                self.app.loop.create_task(ps.load_hosted())
            await p.show(WiFi(p, back=connected))
        elif id == "servers":
            async def back():
                await p.show(self)
                await ps.load_hosted()
            await p.show(ImageServers(p, back))
        elif id in ("host-only", "pippin-oobe") and self.st.target.get("mode") != "images":
            self.st.plan = []
            self.st.host_only = True
            self.st.oobe_after_install = True
            await p.show(InstallSettings(p, self))
        elif id == "signin":
            await p.show(SignIn(p))
        elif id == "back":
            await p.show(Destination(p))
        elif id == "continue":
            chosen = ps.chosen()
            if not chosen or not self.fits():
                await p.refresh()
                return
            if self.st.target.get("mode") == "images":
                from .installer import ReadyToInstall
                self.st.plan = plan_install(ps, self.app)
                self.st.host_only = False
                await p.show(ReadyToInstall(p, self))
                return
            from ..machines import WINPC
            if any(c.kind == "catalog" and entry_family(c.entry or {}) == WINPC for c in chosen):
                from .win_oobe import WinWelcomeScreen
                # Confirm this exact selection, including mixed Mac and Windows plans.
                await p.show(WinWelcomeScreen(p, back=lambda: p.show(self),
                                              on_accepted=lambda: self._continue(chosen, windows_accepted=True)))
                return
            await self._continue(chosen)

    async def _continue(self, chosen: list[Choice], *, windows_accepted: bool = False) -> None:
        from .installer import InstallSettings
        p, ps = self.panel, self.ps
        if chosen != ps.chosen() or not self.fits():
            await p.show(self)
            return
        self.st.host_only = False
        self.st.oobe_after_install = False
        self.st.plan = plan_install(ps, self.app)
        if windows_accepted:
            for item in self.st.plan:
                if (item["choice"].entry or {}).get("machineFamily") == "windowsPC":
                    item["windows_accepted"] = True
        self.app.lifecycle.event("installer_macs_chosen", count=len(chosen),
                                 sources=sorted({c.source for c in chosen}),
                                 startup=next((m["id"] for m in self.st.plan if m["startup"]), None),
                                 needed_bytes=ps.needed(), room_bytes=room_for_macs(self.st.target))
        from .g5_oobe import G5HardwareGraphicsScreen, g5_wizard_eligible
        osx_item = next(
            (m for m in self.st.plan if g5_wizard_eligible(
                self.app,
                entry_id=m["choice"].machine_id,
                name=m["name"],
                os_version=m["choice"].os_version,
                guest_os=(m["choice"].entry or {}).get("guestOS") if isinstance(m["choice"].entry, dict) else None,
            )),
            None,
        )
        if osx_item is not None:
            async def on_g5_selected(fam: str, g5_settings: dict) -> None:
                for item in self.st.plan:
                    if g5_wizard_eligible(
                        self.app,
                        entry_id=item["choice"].machine_id,
                        name=item["name"],
                        os_version=item["choice"].os_version,
                        guest_os=(item["choice"].entry or {}).get("guestOS") if isinstance(item["choice"].entry, dict) else None,
                    ):
                        item["family"] = fam
                        item["settings"] = dict(g5_settings)
                await p.show(InstallSettings(p, self))

            await p.show(G5HardwareGraphicsScreen(
                p,
                osx_item["name"],
                back=lambda: p.show(self),
                on_selected=on_g5_selected,
                os_version=osx_item["choice"].os_version,
            ))
            return
        await p.show(InstallSettings(p, self))


def recommended_detail(detail: str) -> str:
    """"Internet · 420 MB" -> "Internet · Recommended · 420 MB"."""
    where, _, rest = detail.partition(" · ")
    return f"{where} · Recommended" + (f" · {rest}" if rest else "")


def plan_install(ps: Picker, app) -> list[dict]:
    """The checked Macs in list order, each with the machine id it gets on the new disk
    (unique among them): an embedded Mac keeps its own id, a download is named like a
    catalog import (after its name)."""
    plan, taken = [], set()
    for c in ps.chosen():
        base = c.machine_id if c.kind == "dir" and c.machine_id else c.name
        mid = machine_slug(base) if c.kind != "dir" else base
        cand, n = mid, 2
        while cand in taken:
            cand = f"{mid[:44]}-{n}"
            n += 1
        taken.add(cand)
        plan.append({"key": c.key, "choice": c, "id": cand, "name": c.name, "startup": False})
    first = ps.startup_choice()
    for m in plan:
        m["startup"] = first is not None and m["key"] == first.key
    return plan


class SignIn(Screen):
    """User name and password for RetroBoot downloads.  Neither is ever put back into a
    document or logged; "Remember on this computer" (checked by default) keeps them on the
    installed system's 0600 lab-auth file, so another Mac can be downloaded there later."""
    doc_id = "installer-signin"
    guest_background_ok = False

    def __init__(self, panel, error: str | None = None):
        super().__init__(panel)
        self.error = error

    def host(self) -> str:
        base, _ = self.panel.st.picker.lab_source() if self.panel.st.picker else (None, None)
        return (urlsplit(base).hostname or "the server") if base else "the server"

    def doc(self):
        items = [ui.columns(ui.icon("web", 32), ui.stack(
                     ui.text("Sign in to RetroBoot downloads.", "emphasis"),
                     ui.text(f"Enter your user name and password for {self.host()}."))),
                 ui.field("user", "User name:", "", max_length=128),
                 ui.field("password", "Password:", "", secure=True, max_length=256),
                 ui.checkbox("remember", "Remember on this computer", True),
                 ui.text("RetroBoot keeps them on the installed computer, so you can download another Mac "
                         "later.", "small")]
        if self.error:
            items.append(ui.text(self.error, "emphasis"))
        items.append(ui.buttons(ui.btn("cancel", "Cancel"), ui.btn("signin", "Sign In", default=True)))
        return ui.window(self.doc_id, "RetroBoot Downloads", items, width=440, focus="user")

    async def action(self, id, values):
        p = self.panel
        if id == "cancel":
            await p.show(ChooseMacs(p))
            return
        if id != "signin":
            return
        user = str(values.get("user") or "").strip()
        password = str(values.get("password") or "")
        remember = bool(values.get("remember"))
        self.app.redactor.add(user)
        self.app.redactor.add(password)
        if not user or not password:
            await p.show(SignIn(p, "Enter a user name and a password."))
            return
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in user + password) or ":" in user:
            await p.show(SignIn(p, "The user name or password contains a character RetroBoot can't send."))
            return
        ps = self.panel.st.picker
        base, _ = ps.lab_source()
        if not base:
            await p.show(ChooseMacs(p))
            return
        auth = labauth.LabAuth(base, user, password)

        async def body(job: Job):
            job.update(None, "Signing in…")
            why = await ps.sign_in(auth)
            if why:
                raise JobFailed(why, None, "signin_failed")
            return {"signed_in": True}

        async def after(job: Job):
            if job.state == SUCCEEDED:
                self.panel.st.lab_auth = auth
                self.panel.st.lab_remember = remember
                self.app.lifecycle.event("installer_lab_signin", accepted=True, remember=remember)
                await p.show(ChooseMacs(p))
            else:
                self.app.lifecycle.event("installer_lab_signin", accepted=False)
                await p.show(SignIn(p, job.message))

        await p.start_job(lambda: self.app.jobs.start("installer.signin", body, resources=("install",)),
                          "Signing In", after)
