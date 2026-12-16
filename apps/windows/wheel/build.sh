#!/usr/bin/env bash
# Run with Open Watcom (16-bit Windows) and i686 MinGW-w64 in PATH.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)/rbwheel.c"
: "${WATCOM:?Set WATCOM to the Open Watcom installation}"
out="${1:?Specify a new output directory}"
mkdir "$out"
cd "$out"
INCLUDE="$WATCOM/h:$WATCOM/h/win" wcl -q -bt=windows -l=windows -ms -os -fe=RBWH16.EXE "$src"
"${WINCC:-i686-w64-mingw32-gcc}" -Wall -Werror -Os -march=i586 -nostdlib -s -mwindows -Wl,--entry,_start,--no-insert-timestamp \
    -o RBWH9X.EXE "$src" -luser32 -lkernel32

# A temporary second IDE drive also works on 3.11 without networking or
# a CD driver. 32 cylinders of 16 heads and 63 sectors, one FAT16 partition.
python3 - <<'PY'
import struct
with open('RBWHEEL.img', 'xb') as disk:
    disk.truncate(32 * 16 * 63 * 512)
    disk.seek(446)
    disk.write(struct.pack('<8BII', 0, 1, 1, 0, 6, 15, 63, 31, 63, 32193))
    disk.seek(510)
    disk.write(bytes((0x55, 0xaa)))
PY
mformat -i RBWHEEL.img@@32256 -T 32193 -h 16 -s 63 -H 63 -c 2 -v RBWHEEL ::
mcopy -i RBWHEEL.img@@32256 RBWH16.EXE RBWH9X.EXE ::
sha256sum RBWH16.EXE RBWH9X.EXE RBWHEEL.img > SHA256SUMS
