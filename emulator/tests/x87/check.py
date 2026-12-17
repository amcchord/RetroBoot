#!/usr/bin/env python3
"""Differential x87 checks for a native Linux x86-64 RetroBoot QEMU build.

Run python3 emulator/tests/x87/check.py "$PORT_WORK/build" after the build.
Recompile only the helper and harness, with the project's Meson C flags.
Use the same build's SoftFloat object as the unmodified reference.
"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import tempfile


def main(build: Path) -> None:
    compilation = json.loads((build / 'compile_commands.json').read_text())
    helper = next(c for c in compilation
                  if c['file'].endswith('i386/tcg/fpu_helper.c'))
    source = (build / helper['file']).resolve()
    if '#include "rb-x87.h"' not in source.read_text():
        raise SystemExit(f'{source} lacks the RetroBoot x87 paths')
    flags = shlex.split(helper['command'])
    # Drop Meson's dependency and output arguments to leave the build untouched.
    flags = flags[:flags.index('-MD')]
    with tempfile.TemporaryDirectory() as work:
        exe = Path(work) / 'check'
        subprocess.run([
            *flags, '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
            source, Path(__file__).resolve().with_name('check.c'),
            'libcommon.a.p/fpu_softfloat.c.o', '-lglib-2.0', '-lm', '-o', exe,
        ], cwd=build, check=True)
        subprocess.run([exe], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    main(parser.parse_args().build.resolve())
