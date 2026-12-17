#!/usr/bin/env python3
"""Create a private 7.3 catalog proposal and install the verified local archive."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from build import EDITION, NAME, PARENT, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hostd"))
from retroboot import catalog, machines


def propose(original, facts):
    parent = next(e for e in original["machines"] if e["id"] == PARENT)
    thin = facts["thinArchive"]
    if (not facts["verify"]["ok"] or facts["diskCapacityBytes"] != 4 << 30
            or thin["archiveURL"] != parent["archiveURL"].replace(PARENT, EDITION)
            or any(e["id"] == EDITION or e["archiveURL"] == thin["archiveURL"]
                   or e["sha256"] == thin["sha256"] for e in original["machines"])):
        raise ValueError("Require a separate verified Mega Deluxe archive")
    notice = parent["summary"].split("Microsoft Encarta", 1)
    if len(notice) != 2:
        raise ValueError("Missing Encarta notice")
    entry = dict(parent, id=EDITION, name=NAME, minimumAppVersion="7.3.0",
                 tags=["windows", "win98", "games", "mega-deluxe", "kids"],
                 summary="Open Kids on the desktop for offline games, school activities and "
                         "creative tools. Includes demos and shareware. Other Deluxe games "
                         "remain available. Use with permission. Microsoft Encarta" + notice[1],
                 highlights=["LEGO Island with the sound fix and SimCity 2000",
                             "Putt-Putt and Freddi Fish demos",
                             "Encarta 98, Home Planet and Europe!",
                             "Paint, WordPad, MIDI Keyboard and typing practice",
                             "Mouse wheel support and live desktop resizing"])
    for key in ("thinArchive", "installedBytes", "diskCapacityBytes", "requiredStorageBytes"):
        entry[key] = facts[key]
    for key in ("archiveURL", "archiveBytes", "sha256"):
        entry[key] = thin[key]
    if catalog.validate_entry(entry) != entry or catalog.download_of(entry) != thin:
        raise ValueError("Catalog fields did not round-trip")
    proposed = dict(original, machines=original["machines"] + [entry])
    if len(catalog.validate_catalog(proposed)) != len(proposed["machines"]):
        raise ValueError("Incompatible catalog entries")
    return entry


def install(path, facts, entry, work):
    if path.stat().st_size != entry["archiveBytes"] or sha(path) != entry["sha256"]:
        raise ValueError("Unexpected archive size or hash")
    source = {"type": "catalog", "catalog": "internet", "template_id": EDITION}
    limits = catalog.ExtractLimits(entry["installedBytes"], entry["requiredStorageBytes"])
    mid = asyncio.run(catalog.install_machine(
        path, None, NAME, entry["osVersion"], source, limits, lambda *_: None,
        machines_dir=work.resolve(), machine_id=EDITION, expected_family=machines.WINPC,
        expected_guest_os="win98"))
    folder = work / mid
    meta = json.loads((folder / "machine.json").read_bytes())
    config = json.loads((folder / "config.json").read_bytes())
    if (mid != EDITION or meta["source"] != source or config["id"] != EDITION
            or config["ramMB"] != 128 or config["minimumAppVersion"] != "7.3.0"
            or sha(folder / "disk.img") != facts["verify"]["disk_sha256"]):
        raise ValueError("Installed disk or metadata mismatch")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("original", "facts", "archive", "work"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    original = json.loads(args.original.read_bytes())
    facts = json.loads(args.facts.read_bytes())
    entry = propose(original, facts)
    args.work.mkdir()
    install(args.archive, facts, entry, args.work)
    (args.work / "proposal.json").write_text(json.dumps(entry, indent=2) + "\n")
