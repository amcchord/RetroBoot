#!/usr/bin/env python3
"""Build the Windows 9x CD launcher using the 32-bit MinGW cross compiler.

    python3 apps/windows/build_encarta.py 97 RBENC97.EXE
    python3 apps/windows/build_encarta.py 98 RBENC98.EXE

Place the matching edition in the guest's Start Menu/Programs directory as
Install Encarta.exe. The launcher contains no media or setup files.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


def build(edition: int, output: Path) -> None:
    if edition not in (97, 98):
        raise ValueError("Expected Encarta 97 or 98")
    subprocess.run([
        "i686-w64-mingw32-gcc", f"-DRB_ENCARTA={edition}", "-march=i586", "-Os", "-s",
        "-Wall", "-Wextra", "-Werror", "-mwindows", "-nostdlib",
        "-Wl,--entry,_start,--subsystem,windows:4.0,--disable-dynamicbase,--disable-nxcompat,--no-insert-timestamp",
        Path(__file__).with_name("rbencarta.c"), "-o", output, "-luser32", "-lkernel32",
    ], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=int, choices=(97, 98))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.edition, args.output)
