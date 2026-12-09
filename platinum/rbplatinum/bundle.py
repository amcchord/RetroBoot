"""Build the Platinum asset bundle from the user's own Mac OS 9 disk.

    python3 -m rbplatinum build --source DISK.img|FOLDER --out DIR [--force]

Output (DIR, e.g. /var/lib/retroboot/assets/platinum):
  manifest.json            what is present, metrics, slices, palettes, provenance
  fonts/*.ttf              pixel-square TrueType (COLR v0 for smoothed Charcoal)
  fonts/*.rbf              the same strikes for the classic panel (rbui)
  icons/<name>-32.png, -16.png, icons/<name>-32.rbi   icons and alert icons
  cursors/*.png            I-beam and watch cursors (hot spots in the manifest)
  chrome/*.png             Platinum control sprites (border-image sources)
  desktop.png              the "Mac OS Default" desktop pattern
  startup/installer-startup.rbis   the installer's startup box (startup.py), with
                           startup/welcome.png and starting.png previews
  metal/                   QuickTime Player 6's brushed-metal window (metal.py): pieces,
                           texture, rendered bodies, the Sydnie LCD font, title font

Everything is derived from Apple software on the user's disk: keep it on the
device or in private build output; never commit or redistribute it.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from . import __version__, bitfont, chrome, custom_icons, icons, metal, pict, rbfont, startup, ttfwriter
from .canvas import Palette, LAVENDER, PURPLE
from .image import Image, rbi
from .macdisk import open_disk
from .rsrc import ResourceFile

SYSTEM = "System Folder:System"
SYSRES = "System Folder:System Resources"
FINDER = "System Folder:Finder"
APPEXT = "System Folder:Extensions:Appearance Extension"
EXT = "System Folder:Extensions"
FONTS = "System Folder:Fonts"
THEME = "System Folder:Appearance:Theme Files:Apple platinum"
CP = "System Folder:Control Panels"
CSM = "System Folder:Control Strip Modules"
AMI = "System Folder:Apple Menu Items"
APPS9 = "Applications (Mac OS 9)"

# Web/panel icon name -> spec tuple, or ordered fallback list of spec tuples.
# ("file", path, file_types) uses the file's own BNDL icon (file_types: str, tuple, or None to
# inspect the catalog file type); ("icns"|"fam"|"cicn", path, id) takes a resource. A cicn is
# 32 px only; an optional fourth element names the 16 px source: an icon family id in the same
# file, or ("icns", path, id) for an icns's is32 image with its s8mk mask, or ("cicn", path, id)
# for a 16 px cicn resource. "fam16" is a small icon family only (16 px); "cicn16" is a 16 px cicn.
# Primary Mac OS 9 specs always stay first, followed by 8.1/7.5.5.
ICONS = {
    # The Happy Mac; 16 px: the Mac OS face as About This Computer draws it (the icns in
    # System Resources, rbplatinum 5; the System file's icon family differs in 35 pixels).
    "overview": ("cicn", SYSTEM, -20024, ("icns", SYSRES, -16482)),
    "machine": ("file", CP + ":Startup Disk", "APPC"),
    "display": ("file", CP + ":Monitors", "APPC"),
    "screen": ("icns", SYSRES, -3992),
    "sound": ("file", CP + ":Sound", "APPC"),
    "storage": ("icns", SYSRES, -3995),
    "network": ("file", CP + ":TCP/IP", "cdev"),
    "wifi": ("fam", EXT + ":AirPort Driver", 150),
    "web": ("icns", SYSTEM, -20481),
    "diagnostics": ("file", AMI + ":Apple System Profiler", "APPD"),
    "recovery": ("file", CP + ":Energy Saver", "APPC"),
    "power": ("file", CP + ":Energy Saver", "APPC"),
    "devices": ("file", CP + ":Keychain Access", "APPL"),
    "general": ("file", CP + ":General Controls", "APPC"),
    "appearance": ("file", CP + ":Appearance", "APPC"),
    "memory": ("file", CP + ":Memory", "APPC"),
    # The classic panel's RetroBoot window (rbplatinum 4): Software Update, Date & Time, Printers (7).
    "update": ("file", CP + ":Software Update", "APPC"),
    "datetime": ("file", CP + ":Date & Time", "APPC"),
    "printer": ("file", EXT + ":LaserWriter 8", "PRER"),
    "files": ("file", CP + ":File Sharing", "APPC"),
    "usb": ("fam", CP + ":Software Update", 7704),
    "battery": ("fam", CSM + ":Battery Monitor", 128),
    "box": ("icns", FINDER, 7300),
    "search": ("file", APPS9 + ":Sherlock 2", "APPL"),
    "folder": ("icns", SYSRES, -3999),
    "document": ("icns", SYSRES, -4000),
    "disk": ("icns", SYSRES, -3995),
    "cd": ("icns", SYSRES, -3987),
    "trash": ("fam", SYSTEM, -3993),
    "floppy": ("icns", SYSRES, -3998),
    "application": ("icns", SYSRES, -3996),
    "text": ("file", APPS9 + ":SimpleText", "TEXT"),
    "picture": ("file", APPS9 + ":SimpleText", "PICT"),
    "movie": ("file", APPS9 + ":QuickTime:QuickTime Player", "MooV"),
    "sound-file": ("icns", SYSRES, -3810),
    "archive": ("icns", SYSRES, -3994),
    "stop": ("cicn", SYSTEM, 0),
    "note": ("cicn", SYSTEM, 1),
    "caution": ("cicn", SYSTEM, 2, ("cicn", CP + ":Sound", 147)),
    "info": ("cicn", CP + ":AppleTalk", 129),
    # Secured Wi-Fi networks: the Keychain control strip's "Locked Keychain Status" padlock.
    "lock": ("fam16", CSM + ":Keychain Strip", 257),
    # The classic panel's Display & Sound (rbplatinum 6): its Keyboard page.
    "keyboard": ("file", CP + ":Keyboard", "APPC"),
    "speaker-mute": ("cicn", SYSTEM, -20029),
    "play": ("cicn16", CP + ":Sound", 136),
    "pause": ("cicn16", CP + ":Sound", 135),
}

# Ordered fallback sources tried when the primary Mac OS 9 spec is absent (Mac OS 8.1 / 7.5.5).
ICON_FALLBACKS = {
    "overview": [
        ("cicn", SYSTEM, -20024, -16482),
        ("fam", SYSTEM, -20024, -16482),
    ],
    "machine": [("file", CP + ":Startup Disk", ("cdev", "APPC"))],
    "display": [
        ("file", CP + ":Monitors", ("cdev", "APPC")),
        ("file", CP + ":Monitors & Sound", ("APPL", "APPC")),
    ],
    "screen": [("fam", APPEXT, -3992)],
    "sound": [
        ("file", CP + ":Sound", ("cdev", "APPC")),
        ("file", CP + ":Monitors & Sound", ("APPL", "APPC")),
    ],
    "storage": [("fam", APPEXT, -3995), ("fam", SYSTEM, -3991)],
    "network": [("file", CP + ":TCP/IP", ("cdev", "APPC"))],
    "wifi": [("fam", CSM + ":AirPort Control Strip", 128)],
    "web": [("icns", SYSRES, -16494), ("file", CP + ":Internet", "APPC")],
    "diagnostics": [("file", AMI + ":Apple System Profiler", ("APPD", "APPL"))],
    "recovery": [("file", CP + ":Energy Saver", ("APPC", "cdev"))],
    "power": [("file", CP + ":Energy Saver", ("APPC", "cdev"))],
    "general": [("file", CP + ":General Controls", ("APPC", "cdev"))],
    "appearance": [("file", CP + ":Appearance", ("APPC", "cdev"))],
    "memory": [("file", CP + ":Memory", ("APPC", "cdev"))],
    "datetime": [("file", CP + ":Date & Time", ("APPC", "cdev"))],
    "files": [("fam", CSM + ":File Sharing Strip", 128)],
    "usb": [("file", CP + ":USB Overdrive", "APPC"), ("fam", EXT + ":USB Device Extension", 129)],
    "folder": [("fam", APPEXT, -3999), ("fam", SYSTEM, -3999)],
    "document": [("fam", APPEXT, -4000), ("fam", SYSTEM, -4000)],
    "disk": [("fam", APPEXT, -3995), ("fam", SYSTEM, -3991)],
    "cd": [("fam", APPEXT, -3987), ("file", EXT + ":Apple CD-ROM", "INIT")],
    "trash": [("fam", APPEXT, -3993), ("fam", SYSTEM, -3993)],
    "floppy": [("fam", APPEXT, -3998), ("fam", SYSTEM, -3998)],
    "application": [("file", APPS9 + ":SimpleText", "APPL"), ("fam", SYSTEM, -3996)],
    "text": [("icns", SYSRES, -3805)],
    "picture": [("icns", SYSRES, -3801)],
    "sound-file": [("file", APPS9 + ":QuickTime:QuickTime Player", "AIFF")],
    "archive": [("fam", APPEXT, -3994)],
    "stop": [("cicn", APPEXT, 0), ("cicn", CP + ":TCP/IP", 0)],
    "note": [("cicn", APPEXT, 1), ("cicn", CP + ":TCP/IP", 1)],
    "caution": [("cicn", APPEXT, 2), ("cicn", CP + ":TCP/IP", 2)],
    "info": [("cicn", CP + ":Remote Access", 129)],
    "keyboard": [("file", CP + ":Keyboard", ("APPC", "cdev"))],
}

# Icons at one other size, as the control panels draw them (rbplatinum 6), for the classic
# panel's Display & Sound laid out like the Monitors control panel:
#   name -> (size, kind, path, id); kind "cicn", "pict", "cicn-down" (downsampled cicn),
#   or "cicn-pad" (downsampled and centered inside size).
SIZED_ICONS = {
    "monitor-page": (40, "cicn", CP + ":Monitors", 1550),    # the sun: Monitors' Monitor button
    "sound-page": (40, "cicn", CP + ":Monitors", 1610),      # a monitor with a speaker
    "display": (64, "pict", CP + ":Monitors", 1585),
    "speaker-low": (16, "cicn", CP + ":Sound", 128),
    "speaker-high": (16, "cicn", CP + ":Sound", 129),
    "speaker-mute": (16, "cicn-crop", SYSTEM, -20029),
    "sun-high": (16, "cicn-crop", CP + ":Monitors", 1550),
    "sun-low": (16, "cicn-pad", CP + ":Monitors", 1550),
}

SIZED_ICON_FALLBACKS = {
    "monitor-page": [(40, "cicn", CP + ":Monitors & Sound", 1550)],
    "sound-page": [(40, "cicn", CP + ":Monitors & Sound", 1610)],
}

# Iconfactory Copland freeware packs (https://freeware.iconfactory.com/search/copland)
# Personal desktop use only; ReadMe & License.txt must accompany extracted packs.
ICON_PACK_SETS = {
    "200t": {"title": "IF 200th Set", "author": "The Iconfactory"},
    "fldc": {"title": "The Folder Collection", "author": "Craig Hockenberry / The Iconfactory"},
    "g4cd": {"title": "G4 2.0", "author": "The Iconfactory"},
    "toyf": {"title": "Toy Factory", "author": "Talos Tsui / The Iconfactory"},
    "webe": {"title": "Total Web Elements", "author": "The Iconfactory"},
    "woc1": {"title": "World of Copland: 1", "author": "The Iconfactory"},
    "woc2": {"title": "World of Copland: 2", "author": "The Iconfactory"},
    "woc3": {"title": "World of Copland: 3", "author": "The Iconfactory"},
    "woc4": {"title": "World of Copland: 4", "author": "The Iconfactory"},
    "woc5": {"title": "World of Copland: 5", "author": "The Iconfactory"},
    "woc6": {"title": "World of Copland: 6", "author": "The Iconfactory"},
}

# Copland icon-pack specs.
#   primary: overrides/fills slots without a distinct Mac OS 9 icon (e.g. pippin, actions)
#   fill_sizes: fills missing 16px or 32px companion sizes on Mac OS 9 icons (e.g. stop-16, lock-32)
#   fallback: used only when Mac OS 9 did not yield that icon (e.g. synthetic/older disks)
ICON_PACK_PRIMARY = {
    "pippin": ("woc5", "DreamCast"),
    "powermac_g5": ("g4cd", "G4 Copland List View"),
    "gamepad": ("toyf", "control play"),
    "developer": ("200t", "Developer Folder"),
    "power": ("webe", "plugged in"),
    "restart": ("webe", "rd arrows"),
    "refresh": ("200t", "network"),
    "plus": ("200t", "New Folder"),
    "download": ("webe", "Download Text"),
    "upload": ("webe", "Upload Text"),
    "check": ("fldc", "Check Folder"),
    "close": ("200t", "Delete"),
    "copy": ("webe", "Documents"),
    "camera": ("woc4", "Sony Mavica"),
    "expand": ("webe", "Modern all"),
    "signout": ("webe", "Web Path"),
    "ethernet": ("woc6", "Ruby Network"),
    "up": ("webe", "Scroll Up"),
    "down": ("webe", "Scroll Down"),
    "chevron": ("webe", "Blue Right"),
    "menu": ("webe", "panel1"),
}

ICON_PACK_FILL_SIZES = {
    "stop": ("webe", "stop1"),
    "note": ("woc4", "Readme File"),
    "lock": ("woc1", "padlock"),
    "info": ("200t", "Get Info"),
    "play": ("webe", "rt"),
    "pause": ("webe", "panel2"),
}

ICON_PACK_FALLBACKS = {
    "wifi": ("woc6", "Airport Base Station"),
    "usb": ("200t", "USB"),
    "battery": ("woc2", "batteries"),
    "box": ("woc5", "Box closed"),
    "screen": ("g4cd", "Studio Display 17 On"),
    "archive": ("woc3", "ZIP Disk"),
    "search": ("200t", "Find"),
    "files": ("webe", "files"),
    "web": ("webe", "globe"),
}
# Text colors of smoothed Charcoal (CPAL palettes, in order).  QuickDraw blends smoothed
# text per channel as bg + (((fg - bg) * 17 * level) >> 8) for levels 1..15 and draws
# level 16 (fully covered) in the text color (ttfwriter.mac_blend).  White text at level
# 15 is #fefefe in every channel, which one alpha cannot reach on a colored background,
# so that entry carries its own color.  The
# per-level alphas below make Chromium 140 and WebKit 26 composite each COLR layer onto
# the named background to exactly that value; they were fitted by rendering every
# level/alpha combination in both engines (web/dev/platinum_check.py, platinum/README.md).
# They are RetroBoot's own measurements of browser behaviour, not Apple data.
PALETTE_SPEC = [
    ("black", (0x00, 0x00, 0x00), "dialog face #dddddd",
     [17, 35, 52, 68, 85, 103, 119, 136, 153, 170, 187, 204, 220, 238, 255, 255]),
    ("white-menu", (0xFF, 0xFF, 0xFF), "menu highlight #333399",
     [16, 34, 50, 68, 84, 101, 118, 135, 151, 169, 186, 203, 220, 236, ((0xFE, 0xFE, 0xFE), 255), 255]),
    ("disabled", (0x77, 0x77, 0x77), "#dddddd and #eeeeee",
     [17, 33, 53, 69, 87, 103, 120, 136, 154, 170, 188, 204, 221, 238, 255, 255]),
    ("dim", (0x88, 0x88, 0x88), "#dddddd (disabled menu items)",
     [17, 36, 51, 68, 85, 102, 119, 137, 153, 171, 188, 204, 221, 239, 255, 255]),
    ("white-button", (0xFF, 0xFF, 0xFF), "pressed button #666666",
     [17, 34, 50, 67, 84, 100, 119, 135, 152, 169, 185, 202, 220, 237, ((0xFE, 0xFE, 0xFE), 255), 255]),
    ("black-pane", (0x00, 0x00, 0x00), "tab pane #eeeeee",
     [17, 34, 51, 69, 86, 102, 119, 136, 153, 170, 186, 204, 221, 238, 255, 255]),
    ("black-white", (0x00, 0x00, 0x00), "white lists and fields",
     [17, 34, 51, 68, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255, 255]),
    ("black-title", (0x00, 0x00, 0x00), "active title bar #cccccc",
     [17, 35, 51, 69, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255, 255]),
    ("dim-title", (0x88, 0x88, 0x88), "inactive title bar #eeeeee",
     [17, 34, 51, 70, 85, 102, 119, 137, 153, 170, 187, 205, 222, 238, 255, 255]),
]
TEXT_PALETTES = [(c, alphas) for _n, c, _bg, alphas in PALETTE_SPEC]

CURSORS = {"ibeam": ("CURS", 1), "crosshair": ("CURS", 2), "plus": ("CURS", 3), "watch": ("CURS", 4)}


class IconPack:
    """Lookup decoded Iconfactory Copland .ico icons from a directory or zip collection."""

    def __init__(self, root: str | os.PathLike):
        self.root = Path(root)
        self._dir_index: dict[str, dict[str, Path]] = {}
        self._zip_index: dict[str, tuple[Path, dict[str, str]]] = {}
        self._set_notices: dict[str, list[str]] = {}
        self.sets_used: set[str] = set()
        self._scan()

    def _scan(self) -> None:
        if not self.root.exists():
            raise FileNotFoundError(f"icon pack directory does not exist: {self.root}")
        bases = [self.root]
        if (self.root / "sets").is_dir():
            bases.append(self.root / "sets")
        for base in bases:
            if not base.is_dir():
                continue
            for entry in sorted(base.iterdir()):
                if entry.is_dir():
                    key = entry.name.lower()
                    idx = self._dir_index.setdefault(key, {})
                    nlist = self._set_notices.setdefault(key, [])
                    for p in sorted(entry.rglob("*")):
                        if not p.is_file():
                            continue
                        low = p.name.lower()
                        if low.endswith(".ico") and "__macosx" not in p.parts:
                            idx.setdefault(p.stem.lower(), p)
                        elif low in ("license.txt", "readme.html", "readme.txt"):
                            rel = str(p.relative_to(self.root))
                            if rel not in nlist:
                                nlist.append(rel)
                elif entry.is_file() and entry.suffix.lower() == ".zip":
                    key = entry.stem.lower()
                    if key not in self._zip_index:
                        try:
                            with zipfile.ZipFile(entry) as zf:
                                zmap = {}
                                nlist = self._set_notices.setdefault(key, [])
                                for info in zf.infolist():
                                    if info.is_dir() or "__macosx" in info.filename.lower():
                                        continue
                                    name = Path(info.filename).name
                                    low = name.lower()
                                    if low.endswith(".ico"):
                                        zmap.setdefault(Path(name).stem.lower(), info.filename)
                                    elif low in ("license.txt", "readme.html", "readme.txt"):
                                        rel = f"{entry.name}!/{info.filename}"
                                        if rel not in nlist:
                                            nlist.append(rel)
                                self._zip_index[key] = (entry, zmap)
                        except zipfile.BadZipFile:
                            pass
        flat = {}
        for p in sorted(self.root.glob("*.ico")):
            if p.is_file():
                flat[p.stem.lower()] = p
        if flat:
            self._dir_index.setdefault("*", flat)

    @property
    def notices(self) -> list[str]:
        out = []
        for s in sorted(self.sets_used):
            for n in self._set_notices.get(s.lower(), ()):
                if n not in out:
                    out.append(n)
        return out

    def load(self, set_code: str, stem: str) -> dict[int, Image] | None:
        key = set_code.lower()
        want = stem.lower()
        raw = None
        if key in self._dir_index and want in self._dir_index[key]:
            raw = self._dir_index[key][want].read_bytes()
        elif key in self._zip_index:
            zpath, zmap = self._zip_index[key]
            if want in zmap:
                with zipfile.ZipFile(zpath) as zf:
                    raw = zf.read(zmap[want])
        elif "*" in self._dir_index and want in self._dir_index["*"]:
            raw = self._dir_index["*"][want].read_bytes()
        if raw is None:
            return None
        imgs = icons.decode_ico(raw)
        if imgs:
            self.sets_used.add(set_code)
        return imgs


class Bundle:
    def __init__(self, source: str, out: Path, wordmark_kit: str | None = None,
                 icon_pack: str | os.PathLike | None = None):
        self.source = source
        self.out = out
        self.wordmark_kit = wordmark_kit
        self.icon_pack = IconPack(icon_pack) if icon_pack else None
        self.strikes: dict = {}
        self.disk = open_disk(source)
        self._rf: dict[str, ResourceFile | None] = {}
        self.manifest: dict = {
            "format": 1, "generator": f"rbplatinum {__version__}", "created": int(time.time()),
            "notice": "Derived from Apple software on the user's own Mac OS disk. Private: do not redistribute.",
            "sources": {}, "fonts": {}, "icons": {}, "cursors": {}, "chrome": {}, "palette": {}, "missing": [],
        }

    def rf(self, path: str) -> ResourceFile | None:
        if path not in self._rf:
            try:
                fork = self.disk.read_fork(path, "rsrc")
                self._rf[path] = ResourceFile(fork)
                self.manifest["sources"][path] = hashlib.sha256(fork).hexdigest()
            except (FileNotFoundError, OSError, ValueError):
                self._rf[path] = None
        return self._rf[path]

    def write(self, rel: str, data: bytes) -> None:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    # -- palette -----------------------------------------------------------
    def palette(self) -> Palette:
        ramp, name = LAVENDER, "Lavender (built-in)"
        for src_path in (THEME, CP + ":Appearance"):
            theme = self.rf(src_path)
            if theme is not None:
                r = theme.named("clut", "Lavender")
                if r is not None and not r.compressed:
                    ramp = icons.parse_clut(r.data)[:8]
                    name = "Lavender"
                    break
        self.manifest["palette"] = {
            "variation": name, "ramp": ["#%02x%02x%02x" % c for c in ramp],
            "highlight": "#%02x%02x%02x" % PURPLE,
        }
        return Palette(ramp, PURPLE, extra=chrome.ALERT_COLORS)

    # -- fonts ---------------------------------------------------------------
    def fonts(self) -> None:
        files = [f for f in (self.rf(f"{FONTS}:Geneva"), self.rf(f"{FONTS}:Monaco"), self.rf(f"{FONTS}:Chicago"),
                             self.rf(SYSTEM)) if f is not None]
        strikes = {}
        for fam, size in (("Geneva", 9), ("Geneva", 10), ("Geneva", 12), ("Monaco", 9), ("Monaco", 12), ("Chicago", 12)):
            s = bitfont.find_strike(files, fam, size)
            if s is None:
                self.manifest["missing"].append(f"font {fam} {size}")
                continue
            strikes[f"{fam.lower()}-{size}"] = (s, None)
        if "geneva-10" in strikes:
            strikes["geneva-10-bold"] = (bitfont.embolden(strikes["geneva-10"][0]), None)
        if "geneva-9" in strikes:
            strikes["geneva-9-bold"] = (bitfont.embolden(strikes["geneva-9"][0]), None)
        charcoal = self.rf(f"{FONTS}:Charcoal")
        sf = charcoal.of_type("sfnt") if charcoal else []
        if sf:
            try:
                from .ttraster import TrueTypeFace
                face = TrueTypeFace(sf[0].data)
                for size in (12, 24):
                    mono = face.strike("Charcoal", size, False)
                    smooth = face.strike("Charcoal", size, True)
                    strikes[f"charcoal-{size}"] = (smooth, mono)
                    strikes[f"charcoal-{size}-mono"] = (mono, None)
            except OSError as exc:   # libfreetype missing
                self.manifest["missing"].append(f"font Charcoal ({exc})")
        else:
            self.manifest["missing"].append("font Charcoal")
        self.strikes = {name: s for name, (s, _base) in strikes.items()}
        for name, (s, base) in strikes.items():
            family = "RB " + name.replace("-", " ").title()
            pals = TEXT_PALETTES if s.smooth else None
            self.write(f"fonts/{name}.ttf", ttfwriter.build(s, family, "Bold" if name.endswith("bold") else "Regular",
                                                           base=base, palettes=pals))
            self.write(f"fonts/{name}.rbf", rbfont.encode(s))
            self.manifest["fonts"][name] = {
                "family": family, "size": s.size, "ascent": s.ascent, "descent": s.descent + s.leading,
                "line": s.ascent + s.descent + s.leading, "smooth": s.smooth,
                "palettes": [n for n, *_rest in PALETTE_SPEC] if s.smooth else None,
                "files": [f"fonts/{name}.ttf", f"fonts/{name}.rbf"],
            }

    # -- icons -----------------------------------------------------------------
    def _write_icon_size(self, name: str, size_px: int, img: Image, provenance: str) -> None:
        self.write(f"icons/{name}-{size_px}.png", img.png())
        self.write(f"icons/{name}-{size_px}.rbi", rbi(img))
        entry = self.manifest["icons"].setdefault(name, {})
        entry[str(size_px)] = f"icons/{name}-{size_px}.png"
        sources = entry.setdefault("sources", {})
        sources[str(size_px)] = provenance
        ordered = []
        for sz in sorted(sources, key=lambda s: int(s), reverse=True):
            if sources[sz] not in ordered:
                ordered.append(sources[sz])
        entry["source"] = " + ".join(ordered)

    def _extract_icon_spec(self, name: str, spec) -> tuple[Image | None, Image | None, bool]:
        kind, path, arg = spec[:3]
        rf = self.rf(path)
        if rf is None:
            return None, None, kind in ("fam16", "cicn16")
        img32 = img16 = None
        try:
            if kind == "file":
                types = [arg] if isinstance(arg, str) else list(arg or ())
                try:
                    tc = self.disk.type_creator(path)
                    if tc and tc[0] not in types:
                        types.append(tc[0])
                except (FileNotFoundError, OSError, AttributeError):
                    pass
                for ft in types:
                    img32 = img32 or icons.file_icon(rf, ft, 32)
                    img16 = img16 or icons.file_icon(rf, ft, 16)
                    if img32 is not None:
                        break
            elif kind == "icns":
                r = rf.get("icns", arg)
                if r is not None and not r.compressed:
                    els = icons.icns_elements(r.data)
                    img32, img16 = icons.icns_image(els, "il32"), icons.icns_image(els, "is32")
            elif kind == "fam":
                img32, img16 = icons.icon_family(rf, arg, 32), icons.icon_family(rf, arg, 16)
                if img16 is None and len(spec) > 3:
                    img16 = self.small_icon(rf, spec[3])
            elif kind == "fam16":
                img16 = icons.icon_family(rf, arg, 16)
            elif kind == "cicn16":
                d = rf.data("cicn", arg)
                cand = icons.cicn(d) if d else None
                if cand is not None and (cand.w, cand.h) == (16, 16):
                    img16 = cand
            elif kind == "cicn":
                d = rf.data("cicn", arg)
                img32 = icons.cicn(d) if d else None
                img16 = self.small_icon(rf, spec[3]) if len(spec) > 3 else None
        except Exception as exc:  # a damaged resource must not stop the bundle
            print(f"icon {name}: {exc}", file=sys.stderr)
        return img32, img16, kind in ("fam16", "cicn16")

    def _apply_pack_icon(self, name: str, spec: tuple[str, str], *, fill_only: bool = False) -> bool:
        if self.icon_pack is None:
            return False
        set_code, stem = spec
        try:
            imgs = self.icon_pack.load(set_code, stem)
        except Exception as exc:
            print(f"icon-pack {name} ({set_code}:{stem}): {exc}", file=sys.stderr)
            return False
        if not imgs:
            return False
        prov = f"iconfactory-copland:{set_code}"
        existing = self.manifest["icons"].get(name, {})
        wrote = False
        im32 = imgs.get(32)
        im16 = imgs.get(16)
        if im32 is not None and (not fill_only or "32" not in existing):
            self._write_icon_size(name, 32, im32, prov)
            wrote = True
        if im16 is not None and (not fill_only or "16" not in existing):
            self._write_icon_size(name, 16, im16, prov)
            wrote = True
        elif im32 is not None and not fill_only and "16" not in existing:
            self._write_icon_size(name, 16, icons.resize_nn(im32, 16), prov)
            wrote = True
        return wrote

    def icons(self) -> None:
        for name, primary in ICONS.items():
            cand_specs = [primary, *ICON_FALLBACKS.get(name, [])]
            img32 = img16 = None
            is_small_only = False
            for spec in cand_specs:
                img32, img16, is_small_only = self._extract_icon_spec(name, spec)
                if img32 is not None or (is_small_only and img16 is not None):
                    break
            if img32 is None and (not is_small_only or img16 is None):
                if name in ICON_PACK_FALLBACKS and self._apply_pack_icon(name, ICON_PACK_FALLBACKS[name]):
                    continue
                if not name.endswith("-alt"):
                    self.manifest["missing"].append(f"icon {name}")
                continue
            base = name[:-4] if name.endswith("-alt") else name
            if base in self.manifest["icons"]:
                continue
            if img32 is not None:
                self._write_icon_size(base, 32, img32, "mac-os-9")
            if img16 is not None:
                self._write_icon_size(base, 16, img16, "mac-os-9")
        for name, primary in SIZED_ICONS.items():
            cand_specs = [primary, *SIZED_ICON_FALLBACKS.get(name, [])]
            img = None
            picked_size = cand_specs[0][0]
            for size, kind, path, rid in cand_specs:
                rf = self.rf(path)
                try:
                    if rf is None:
                        continue
                    if kind in ("cicn", "cicn-down", "cicn-crop", "cicn-pad"):
                        d = rf.data("cicn", rid)
                        cand_img = icons.cicn(d) if d else None
                        if cand_img is not None:
                            if kind == "cicn-down":
                                cand_img = icons.resize_nn(cand_img, size)
                            elif kind == "cicn-crop":
                                cand_img = icons.resize_nn(icons.crop_bbox(cand_img), size)
                            elif kind == "cicn-pad":
                                cand_img = icons.pad_center(icons.resize_nn(icons.crop_bbox(cand_img), max(8, size - 4)), size)
                    else:
                        d = rf.data("PICT", rid)
                        cand_img = pict.decode(d) if d else None
                    if cand_img is not None and (cand_img.w, cand_img.h) == (size, size):
                        img, picked_size = cand_img, size
                        break
                except Exception as exc:  # a damaged resource must not stop the bundle
                    print(f"icon {name}-{size}: {exc}", file=sys.stderr)
            if img is None:
                self.manifest["missing"].append(f"icon {name}-{picked_size}")
                continue
            self._write_icon_size(name, picked_size, img, "mac-os-9")
        bt32, bt16 = custom_icons.bluetooth_icons()
        self._write_icon_size("bluetooth", 32, bt32, "retroboot-platinum")
        self._write_icon_size("bluetooth", 16, bt16, "retroboot-platinum")
        if self.icon_pack is not None:
            for name, spec in ICON_PACK_PRIMARY.items():
                if not self._apply_pack_icon(name, spec):
                    self.manifest["missing"].append(f"icon {name}")
            for name, spec in ICON_PACK_FILL_SIZES.items():
                self._apply_pack_icon(name, spec, fill_only=True)
            if self.icon_pack.sets_used:
                self.manifest["icon_pack"] = {
                    "sets": {
                        s: ICON_PACK_SETS.get(s, {"title": s, "author": "The Iconfactory"})
                        for s in sorted(self.icon_pack.sets_used)
                    },
                    "license": "The Iconfactory freeware (personal desktop use only; ReadMe & License.txt required).",
                    "notices": sorted(self.icon_pack.notices),
                }
        system = self.rf(SYSTEM)
        for name, (t, rid) in CURSORS.items():
            d = system.data(t, rid) if system else None
            if not d:
                self.manifest["missing"].append(f"cursor {name}")
                continue
            img, hot = icons.curs(d)
            self.write(f"cursors/{name}.png", img.png())
            self.manifest["cursors"][name] = {"file": f"cursors/{name}.png", "hotspot": list(hot)}
        if system is not None:
            r = system.get("ppat", 16)
            if r is not None and not r.compressed:
                pat = icons.ppat(r.data)
                self.write("desktop.png", pat.png())
                self.manifest["desktop"] = {"file": "desktop.png", "size": [pat.w, pat.h], "name": r.name}
            else:
                self.manifest["missing"].append("desktop pattern")

    def small_icon(self, rf: ResourceFile, src) -> Image | None:
        """A cicn's 16 px companion: an icon family id in the same file, a 16 px cicn,
        or an icns's is32 image with its s8mk mask as alpha."""
        if not isinstance(src, tuple):
            return icons.icon_family(rf, src, 16)
        kind, path, rid = src
        other = self.rf(path)
        if other is None:
            return None
        if kind == "cicn":
            d = other.data("cicn", rid)
            im = icons.cicn(d) if d else None
            return im if im is not None and (im.w, im.h) == (16, 16) else None
        r = other.get("icns", rid)
        if r is None or r.compressed:
            return None
        return icons.icns_image(icons.icns_elements(r.data), "is32")

    # -- chrome ------------------------------------------------------------------
    def chrome(self, pal: Palette) -> None:
        m = self.manifest["chrome"]

        def put(name: str, canvas, **meta):
            img = canvas.image()
            self.write(f"chrome/{name}.png", img.png())
            self.write(f"chrome/{name}.rbi", rbi(img))      # the classic panel draws these (presenter/ui)
            m[name] = {"file": f"chrome/{name}.png", "rbi": f"chrome/{name}.rbi", "size": [img.w, img.h], **meta}

        chrome.draw_theme(pal, put)

    # -- the installer's startup box ---------------------------------------------
    def startup(self, pal: Palette) -> None:
        try:
            kit = startup.Kit(self.wordmark_kit) if self.wordmark_kit else None
            data, previews, meta = startup.build(self.rf(SYSTEM), self.strikes.get("charcoal-12-mono"), pal, kit)
        except (startup.StartupError, ValueError, OSError, KeyError) as exc:
            self.manifest["missing"].append(f"startup box ({exc})")
            return
        self.write("startup/installer-startup.rbis", data)
        for name, img in previews.items():
            self.write(f"startup/{name}.png", img.png())
        self.manifest["startup"] = meta

    # -- QuickTime Player's metal window (metal.py, rbplatinum 5) ------------------
    def metal(self) -> None:
        try:
            metal.build(self, rbi)
        except Exception as exc:  # never let the metal pieces stop the bundle
            self.manifest["missing"].append(f"metal ({type(exc).__name__}: {exc})")

    def run(self) -> dict:
        try:
            pal = self.palette()
            self.fonts()
            self.icons()
            self.chrome(pal)
            self.startup(pal)
            self.metal()
        finally:
            self.disk.close()
        self.write("manifest.json", json.dumps(self.manifest, indent=1, sort_keys=True).encode())
        return self.manifest


def build(source: str, out: str | os.PathLike, force: bool = False, wordmark_kit: str | None = None,
          icon_pack: str | os.PathLike | None = None) -> dict:
    """Build atomically: write to a temporary sibling, then swap it in.  wordmark_kit
    (or $RB_STARTUP_WORDMARK_KIT): the private folder RetroBoot's name in the
    startup box is set from (startup.py).  icon_pack: optional folder of Iconfactory
    Copland freeware icon sets."""
    wordmark_kit = wordmark_kit or os.environ.get("RB_STARTUP_WORDMARK_KIT") or None
    out = Path(out)
    if (out / "manifest.json").exists() and not force:
        return json.loads((out / "manifest.json").read_text())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".platinum-", dir=out.parent))
    try:
        manifest = Bundle(source, tmp, wordmark_kit, icon_pack=icon_pack).run()
        os.chmod(tmp, 0o755)
        old = None
        if out.exists():
            old = out.with_name(out.name + ".old")
            if old.exists():
                shutil.rmtree(old)
            out.rename(old)
        tmp.rename(out)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
        return manifest
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
