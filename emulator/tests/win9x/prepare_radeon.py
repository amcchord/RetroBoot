#!/usr/bin/env python3
"""Stage the x86-64 PC sources for the disposable Windows Radeon probes."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]


def prepare():
    work = ROOT / "build/win9x-radeon"
    work.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, ROOT / "emulator/x86/prepare_x86_sources.py",
                    "--work-dir", work], env=dict(os.environ, PORT_ARCH="x86_64"), check=True)


if __name__ == "__main__":
    prepare()
