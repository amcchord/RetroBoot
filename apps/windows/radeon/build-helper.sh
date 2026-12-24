#!/bin/sh
# Freestanding Win32 helper for a private Radeon machine.
set -eu
cd "$(dirname "$0")"
: "${OUT:?Set OUT to a private absolute output directory}"
case "$OUT" in
    /*) ;;
    *) echo "OUT must be an absolute directory" >&2; exit 2 ;;
esac
test -d "$OUT" && test ! -e "$OUT/RBDISP9X.EXE" || exit 2
case "$*" in
    95) set -- -DRB_WINDOWS95 ;;
    98) set -- ;;
    "98 --trace-vga") set -- -DRB_VGA_TRACE ;;
    *) echo "Expected 95 or 98 [--trace-vga]" >&2; exit 2 ;;
esac
"${CC:-i686-w64-mingw32-gcc}" -march=i586 -Os -Wall -Wextra -Werror -mwindows \
    -nostdlib -Wl,-e,_start,--major-subsystem-version,4,--minor-subsystem-version,0,--no-insert-timestamp \
    -DRB_RADEON "$@" ../win98/rbdisp9x.c -o "$OUT/RBDISP9X.EXE" \
    -lmpr -lwsock32 -lgdi32 -luser32 -lkernel32 -lgcc
