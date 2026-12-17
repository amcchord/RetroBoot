"""Verify the private package using hostd. Never update a server or a live catalog."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

if __package__:
    from .build_mega import EDITION, Fat
else:
    from build_mega import EDITION, Fat

IDLE_SHA = "2bb5cb246581e1776f3bcbf164ac2a3879066f0df9c0306ca6987136c25354da"

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hostd"))
from retroboot import catalog, catalogs, machines, winpc
from retroboot.platform import Platform


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def proposal(facts):
    thin = facts["thinArchive"]
    if not facts["verify"]["ok"] or thin["archiveURL"] != (
        f"https://staging.invalid/files/{EDITION}.thin.tar.gz"
    ):
        raise ValueError("Expected verified private staging facts")
    return {
        "id": EDITION,
        "name": "Windows 3.11 for Workgroups Mega Deluxe",
        "summary": "Open Start Here for pictures, puzzles, music and school games. "
        "Includes original demos and shareware. No disc required. Private use only.",
        "osVersion": "3.11",
        "guestOS": "win311",
        "machineFamily": "windowsPC",
        "minimumAppVersion": "7.3.0",
        "tags": ["windows", "win311", "mega-deluxe", "kids"],
        "highlights": [
            "Freddi Fish demo and Apogee Word Rescue and Math Rescue shareware",
            "Home Planet, Europe!, Piano and Windows Paintbrush",
            "Four Microsoft Entertainment Packs including IdleWild",
        ],
        **{k: thin[k] for k in ("archiveURL", "archiveBytes", "sha256")},
        **{k: facts[k] for k in ("installedBytes", "diskCapacityBytes", "requiredStorageBytes")},
        "thinArchive": thin,
    }


def install(root):
    facts = json.loads((root / "facts.json").read_bytes())
    record = proposal(facts)
    draft = {"schemaVersion": 1, "machines": [record]}
    [entry] = catalog.validate_catalog(draft)
    if catalog.download_of(entry) != record["thinArchive"]:
        raise ValueError("Archive selection mismatch")
    for board in ("zero2w", "pi4", "pi5", "gemini-pda", None):
        platform = Platform(board=board, machine="aarch64" if board else "x86_64")
        results = [("private", [entry])]
        if catalogs.runnable(results, platform.machine_families, platform) != results:
            raise ValueError(f"Unexpected catalog restriction on {board}")
    name = EDITION + ".thin.tar.gz"
    archive = root / "out" / name
    [usb] = [r for r in catalog.scan_archives(archive.parent, "usb") if r["name"] == name]
    if not (
        usb["bytes"] == entry["archiveBytes"]
        and usb["sha256"] == digest(archive) == entry["sha256"]
    ):
        raise ValueError("Archive or sidecar mismatch")
    dest = root / "installed"
    dest.mkdir(mode=0o700)
    source = {"type": "catalog", "catalog": "private", "template_id": EDITION}
    mid = asyncio.run(
        catalog.install_machine(
            archive,
            None,
            entry["name"],
            entry["osVersion"],
            source,
            catalog.ExtractLimits(entry["installedBytes"], entry["requiredStorageBytes"]),
            lambda f, m: None,
            machines_dir=dest,
            machine_id=EDITION,
            expected_family=machines.WINPC,
            expected_guest_os="win311",
        )
    )
    installed = dest / mid
    meta = json.loads((installed / "machine.json").read_bytes())
    machine = machines.Machine(mid, installed, meta)
    config = (installed / "config.json").read_bytes()
    if not (
        winpc.native_311(machine)
        and mid == EDITION == json.loads(config)["id"]
        and config == (root / "factory/config.json").read_bytes()
        and meta["source"] == source
        and meta["template"]["ramMB"] == 16
        and digest(machine.disk) == facts["verify"]["disk_sha256"]
    ):
        raise ValueError("Unexpected installed machine")
    fat = Fat(machine.disk)
    if (
        hashlib.sha256(fat.read("WINDOWS/SYSTEM/RBIDLE.386")).hexdigest() != IDLE_SHA
        or fat.read("WINDOWS/SYSTEM.INI").upper().count(b"DEVICE=RBIDLE.386") != 1
        or b"RBWH16" not in fat.read("WINDOWS/WIN.INI").upper()
        or b"POWER.EXE" in fat.read("CONFIG.SYS").upper()
    ):
        raise ValueError("Expected the Deluxe wheel and staged idle configuration")
    with (root / "catalog-7.3.proposal.json").open("x") as out:
        json.dump(draft, out, indent=2)
        out.write("\n")
    print(installed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    install(parser.parse_args().root.resolve())
