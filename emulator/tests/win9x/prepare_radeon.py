#!/usr/bin/env python3
"""Stage a fresh, test-only PC QEMU tree with the PowerPC Radeon display patches."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
EMU = ROOT / "emulator"


def display_patches():
    pc = json.loads((EMU / "manifests/x86.lock.json").read_text())
    mac = json.loads((EMU / "manifests/sources.lock.json").read_text())
    if pc["qemu"]["commit"] != mac["qemu"]["commit"]:
        raise ValueError("Review the ATI patch series against the new QEMU revision")
    for entry in mac["retroboot_patches"]:
        if not any(name.startswith("hw/display/ati") for name in entry["files"]):
            continue
        patch = ROOT / entry["path"]
        if hashlib.sha256(patch.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Digest mismatch for {patch}")
        yield patch
    yield EMU / "patches/retroboot-win9x-radeon.patch"


def prepare():
    patches = list(display_patches())
    work = ROOT / "build/win9x-radeon"
    work.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, EMU / "x86/prepare_x86_sources.py",
                    "--work-dir", work], check=True)
    # The Mac AGP patch also changes UniNorth. Keep only its display changes.
    # Invalidate the x86 preparation stamp before changing any locked file.
    (work / "prepared.json").rename(work / "before-radeon.json")
    for patch in patches:
        subprocess.run(["git", "apply", "--include=hw/display/*", patch],
                       cwd=work / "qemu", check=True)
    print(work / "qemu")


if __name__ == "__main__":
    prepare()
