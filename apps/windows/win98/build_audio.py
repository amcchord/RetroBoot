"""Build the RetroBoot Win98 LEGO Island wrapper and standalone game updater."""
from pathlib import Path
import argparse
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CC = ["i686-w64-mingw32-gcc", "-Os", "-s", "-Wall", "-Wextra", "-Werror", "-nostdlib"]


def build(out: Path) -> None:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([*CC, "-shared",
                    "-Wl,--entry,_DllMain@12,--kill-at,--disable-runtime-pseudo-reloc,--no-insert-timestamp",
                    "-Wl,--image-base,0x6ac00000,--enable-stdcall-fixup",
                    "-DRB_DSOUND_STANDALONE", "lego_dsound.c", "lego_dsound.def",
                    "-o", out / "DSOUND.DLL", "-lkernel32", "-lmsvcrt-os", "-lgcc"],
                   cwd=HERE, check=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        resource = Path(tmp) / "sound.o"
        subprocess.run(["i686-w64-mingw32-windres", "-J", "rc", "-O", "coff", "-o", resource],
                       input=b'1 RCDATA "DSOUND.DLL"\n', cwd=out, check=True)
        subprocess.run([*CC, "-march=i586", "-mwindows",
                        "-Wl,--entry,_start,--subsystem,windows:4.0,--disable-dynamicbase,"
                        "--disable-nxcompat,--no-insert-timestamp",
                        "rbfix.c", resource, "-o", out / "RBFIX.EXE",
                        "-luser32", "-lkernel32", "-lmsvcrt-os"], cwd=HERE, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    build(parser.parse_args().out)
