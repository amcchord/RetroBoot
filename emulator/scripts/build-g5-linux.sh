#!/usr/bin/env bash
# Set PORT_OSX_NDRV_FROM to the same pinned qemu_vga.ndrv as build-osx-linux.sh,
# or build the G4 package at its default location first.
# Build the Power Mac G5 (linux-ppc64-g5-r6) emulator package for x86_64 Linux.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="${PORT_WORK:-$ROOT/build/linux-g5}"
PACKAGE="${PORT_PACKAGE:-$ROOT/output/linux-ppc64-g5-r6}"
LOCK="$ROOT/emulator/manifests/g5.lock.json"
OPT_CFLAGS="${PORT_OPT_CFLAGS:--O2}"

[ "$(uname -s)/$(uname -m)" = "Linux/x86_64" ] || {
  echo "Power Mac G5 package build requires Linux x86_64" >&2
  exit 1
}

python3 "$ROOT/emulator/scripts/prepare_g5_sources.py" --work-dir "$WORK"
mkdir -p "$WORK/build" "$WORK/logs" "$PACKAGE/bin" "$PACKAGE/share/qemu"

if [ ! -f "$WORK/build/build.ninja" ]; then
  (
    cd "$WORK/build"
    "$WORK/qemu/configure" \
      --target-list=ppc64-softmmu \
      --enable-tcg \
      --enable-libusb --enable-slirp \
      --enable-vnc \
      --enable-virtfs \
      --enable-fdt=internal \
      --disable-gcrypt \
      --disable-gnutls \
      --disable-nettle \
      --audio-drv-list=alsa \
      --disable-cocoa \
      --disable-gtk \
      --disable-sdl \
      --disable-curses \
      --disable-docs \
      --disable-guest-agent \
      --disable-install-blobs \
      --disable-debug-info \
      --enable-werror \
      --extra-cflags="$OPT_CFLAGS"
  ) 2>&1 | tee "$WORK/logs/configure.log"
fi

ninja -C "$WORK/build" -j "${PORT_JOBS:-4}" qemu-system-ppc64 qemu-img \
  2>&1 | tee "$WORK/logs/build.log"
python3 - "$WORK/logs/build.log" <<'PY'
import sys
from pathlib import Path
warnings = [l for l in Path(sys.argv[1]).read_text().splitlines() if ': warning:' in l]
print(f'compiler warnings: {len(warnings)}')
assert not warnings, warnings[:10]
PY

cp "$WORK/build/qemu-system-ppc64" "$WORK/build/qemu-img" "$PACKAGE/bin/"
strip --strip-unneeded "$PACKAGE/bin/qemu-system-ppc64" "$PACKAGE/bin/qemu-img"

if [ -n "${PORT_G5_OPENBIOS_FROM:-}" ]; then
  G5_OB="$PORT_G5_OPENBIOS_FROM"
elif [ "${PORT_G5_FIRMWARE:-pinned}" = "pinned" ]; then
  G5_OB="$WORK/classicmac/g5/firmware/openbios-ppc64-g5"
else
  eval "$(python3 - "$LOCK" <<'PY'
import json, shlex, sys
from pathlib import Path
ob = json.loads(Path(sys.argv[1]).read_text())['openbios']
print('OB_URL=' + shlex.quote(ob['url']))
print('OB_COMMIT=' + shlex.quote(ob['commit']))
print('OB_DATE=' + shlex.quote(ob['build_date']))
print('OB_EXTRACFLAGS=' + shlex.quote(ob['extracflags']))
print('OB_IMAGE=' + shlex.quote(ob['builder_image']['image']))
print('OB_DIGEST=' + shlex.quote(ob['builder_image']['digest']))
PY
)"
  [ "$(id -u)" = 0 ] || {
    echo "Building openbios-ppc64-g5 from source requires root (or set PORT_G5_OPENBIOS_FROM)" >&2
    exit 1
  }
  mkdir -p "$WORK/openbios"
  ROOTFS="$(python3 "$ROOT/emulator/openbios/oci_rootfs.py" --image "$OB_IMAGE" --digest "$OB_DIGEST" --dest "$WORK/openbios/toolchain")"
  cat > "$ROOTFS/usr/local/bin/date" <<'EOF'
#!/bin/sh
if [ "$*" = "+%b %e %Y %H:%M" ]; then echo "${RB_BUILD_DATE:?}"; exit 0; fi
exec /bin/date "$@"
EOF
  chmod 755 "$ROOTFS/usr/local/bin/date"
  if [ ! -d "$WORK/openbios/openbios.git" ]; then
    git init -q --bare "$WORK/openbios/openbios.git"
  fi
  git -C "$WORK/openbios/openbios.git" cat-file -e "$OB_COMMIT^{commit}" 2>/dev/null || \
    git -C "$WORK/openbios/openbios.git" fetch -q --depth 1 "$OB_URL" "$OB_COMMIT"
  rm -rf "$ROOTFS/src"
  mkdir -p "$ROOTFS/src"
  git -C "$WORK/openbios/openbios.git" archive --format=tar "$OB_COMMIT" | tar -x -C "$ROOTFS/src"
  chroot "$ROOTFS" env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root \
    RB_BUILD_DATE="$OB_DATE" EXTRACFLAGS="$OB_EXTRACFLAGS" \
    sh -c 'cd /src && config/scripts/switch-arch ppc >/dev/null && make -j2' \
    2>&1 | tee "$WORK/logs/openbios-g5.log"
  G5_OB="$WORK/openbios/openbios-ppc64-g5"
  cp "$ROOTFS/src/obj-ppc/openbios-qemu.elf" "$G5_OB"
  rm -rf "$ROOTFS/src"
fi

cp "$G5_OB" "$PACKAGE/share/qemu/openbios-ppc64-g5"
cp "$WORK/qemu/pc-bios/qemu_vga.ndrv" "$PACKAGE/share/qemu/qemu_vga.ndrv"
cp "$WORK/qemu/pc-bios/vgabios-stdvga.bin" "$PACKAGE/share/qemu/vgabios-stdvga.bin"
cp -a "$WORK/qemu/pc-bios/keymaps" "$PACKAGE/share/qemu/"

python3 - "$LOCK" "$PACKAGE" <<'PY'
import hashlib, json, sys
from pathlib import Path
lock = json.loads(Path(sys.argv[1]).read_text())
pkg = Path(sys.argv[2])
for name, spec in lock['firmware'].items():
    p = pkg / 'share/qemu' / name
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    assert got == spec['sha256'], f'{name} sha256 {got} != {spec["sha256"]}'
    assert p.stat().st_size == spec['bytes'], f'{name} bytes {p.stat().st_size} != {spec["bytes"]}'
    print(f'{name} {got} ({spec["bytes"]} B)')
PY

python3 "$ROOT/emulator/scripts/g5_package_manifest.py" "$PACKAGE" "$WORK"
python3 "$ROOT/emulator/scripts/verify_g5_package.py" "$PACKAGE" \
  2>&1 | tee "$WORK/logs/capabilities.log"
