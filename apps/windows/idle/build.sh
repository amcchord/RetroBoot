#!/bin/sh
# Build outside the checkout. The transfer disk contains only our own files.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:?Specify a new output directory}
: "${FAKETIME_LIB:?Specify libfaketime.so.1 for deterministic FAT timestamps}"
test -f "$FAKETIME_LIB"
umask 077
mkdir "$out"
cd "$out"
nasm -f obj "$here/rbidle.asm" -o rbidle.obj
wlink format windows vxd static name RBIDLE.386 file rbidle.obj export RBIDLE_DDB.1
python3 "$here/package.py"
