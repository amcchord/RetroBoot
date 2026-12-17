"""Build the optional Windows 98 migration utility. No guest media required."""
import argparse
from pathlib import Path
import subprocess


def build(output):
    output.mkdir()
    subprocess.run([
        "i686-w64-mingw32-gcc", "-Os", "-s", "-march=i586", "-Wall", "-Wextra", "-Werror",
        "-nostdlib", "-mwindows", "-Wl,--entry,_start,--subsystem,windows:4.0,"
        "--disable-dynamicbase,--disable-nxcompat,--no-insert-timestamp",
        Path(__file__).with_name("rbdma.c"), "-o", output / "RBDMA.EXE",
        "-ladvapi32", "-luser32", "-lkernel32",
    ], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
