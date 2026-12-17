"""Verify a new archive through the host importer. Write only a local proposal."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from period import EDITIONS, HERE, base

sys.path.insert(0, str(HERE.parents[3] / "hostd"))
from retroboot import catalog, machines


def propose(original, facts, edition):
    parent, new, _, _ = EDITIONS[edition]
    template = next(e for e in original["machines"] if e["id"] == parent)
    thin = facts["thinArchive"]
    if (not facts["verify"]["ok"] or facts["diskCapacityBytes"] != 4 << 30
            or thin["archiveURL"] != template["archiveURL"].replace(parent, new)
            or any(e["id"] == new or e["archiveURL"] == thin["archiveURL"]
                   or e["sha256"] == thin["sha256"] for e in original["machines"])):
        raise ValueError("Expected a new, verified archive for this edition")
    notice = template["summary"].partition("Microsoft Encarta")
    if not notice[1]:
        raise ValueError("Missing Encarta notice")
    folder = "Kids" if edition == "mega" else "Games"
    summary = (f"Open {folder} on the desktop for LucasArts, MECC and Maxis games. "
               "The Oregon Trail runs in Windows without a CD. ")
    if edition == "mega":
        summary += "Includes demos and shareware. Other Deluxe games remain available. "
    entry = dict(template, id=new, summary=summary + "Use with permission. " + "".join(notice[1:]),
                 highlights=["Indiana Jones and His Desktop Adventures and Star Wars Yoda Stories",
                             "The Oregon Trail, The Amazon Trail and Odell Down Under",
                             "SimCity 2000, SimTower and SimFarm",
                             "LEGO Island with the sound fix and Encarta 98",
                             template["highlights"][1 if edition == "mega" else 0]])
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
    if path.stat().st_size != entry["archiveBytes"] or base.sha(path) != entry["sha256"]:
        raise ValueError("Unexpected archive size or hash")
    new = entry["id"]
    source = {"type": "catalog", "catalog": "internet", "template_id": new}
    limits = catalog.ExtractLimits(entry["installedBytes"], entry["requiredStorageBytes"])
    mid = asyncio.run(catalog.install_machine(
        path, None, entry["name"], entry["osVersion"], source, limits, lambda *_: None,
        machines_dir=work.resolve(), machine_id=new, expected_family=machines.WINPC,
        expected_guest_os="win98"))
    folder = work / mid
    meta = json.loads((folder / "machine.json").read_bytes())
    config = json.loads((folder / "config.json").read_bytes())
    if (mid != new or meta["source"] != source or config["id"] != new
            or config["ramMB"] != 128 or config["minimumAppVersion"] != entry["minimumAppVersion"]
            or base.sha(folder / "disk.img") != facts["verify"]["disk_sha256"]):
        raise ValueError("Installed disk or metadata mismatch")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITIONS)
    for arg in ("original", "facts", "archive", "work"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    original = json.loads(args.original.read_bytes())
    facts = json.loads(args.facts.read_bytes())
    entry = propose(original, facts, args.edition)
    args.work.mkdir()
    install(args.archive, facts, entry, args.work)
    (args.work / "proposal.json").write_text(json.dumps(entry, indent=2) + "\n")
