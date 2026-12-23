#!/bin/bash
# Run on Linux with a fresh copy of the pinned iptsd source.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$here/../../scripts/ipts
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
archive=${1:?path to cached iptsd.tar.gz}
echo "a9d9a62d14fd7e1e4e3b42a75d14a2c47a55012d6b620e03fdce3dba60ca687a  $archive" | sha256sum -c -
mkdir "$work/daemon"
tar -xf "$archive" --strip-components=1 -C "$work/daemon"
cd "$work"
patch -s -d daemon -p1 < "$src/iptsd-release.patch"
cp "$here/replay.cpp" "$here"/../../../presenter/src/touch.{h,c} daemon/src/
cat >>daemon/src/meson.build <<'MESON'

add_languages('c', native: false)
executable('replay', ['replay.cpp', 'touch.c'], dependencies: default_deps, include_directories: includes,
  link_args: ['-Wl,--wrap=open64,--wrap=ioctl,--wrap=write'])
MESON
meson setup build daemon -Ddebug_tools=[] -Doptimization=1 -Db_lto=false \
  -Ddebug=false -Dwerror=false -Dwrap_mode=forcefallback -Dcli11:tests=disabled
ninja -C build -j"${RB_IPTS_JOBS:-3}" src/replay
build/src/replay
