#!/bin/sh
set -eu
cd "$(dirname "$0")"
: "${OUT:?Set OUT to a private absolute output directory}"
cc=${CC:-i686-w64-mingw32-gcc}
build_probe() {
    name=$1
    shift
    "$cc" -march=i586 -Os -Wall -Wextra -Werror -ffreestanding -mwindows -nostdlib \
        -Wl,-e,_start,--major-subsystem-version,4,--minor-subsystem-version,0,--no-insert-timestamp \
        -o "$OUT/$name.EXE" "$@" -lddraw -ldxguid -lopengl32 -lgdi32 -luser32 -lkernel32 -lgcc
}
build_probe RBGFX graphics.c
build_probe ATIQA -DTEST_RADEON -DGL_LAST graphics.c
build_probe RB2D stress2d.c
build_probe RB3D stress3d.c
build_probe READY ready.c
build_probe MODEINFO modeinfo.c
build_probe DDMODES ddmodes.c
build_probe GDILIVE gdilive.c
build_probe GLMODES glmodes.c
build_probe RBTIMER rbtimer.c -lwinmm
