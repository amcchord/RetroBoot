#!/usr/bin/env bash
# Build the RetroBoot x86 (linux-x86-r9) emulator package for Linux x86_64 or arm64.
set -euo pipefail
PORT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOCK="$PORT_ROOT/emulator/manifests/x86.lock.json"
PORT_WORK="${PORT_WORK:-$PORT_ROOT/build/linux-x86}"
PORT_PACKAGE="${PORT_PACKAGE:-$PORT_ROOT/output/linux-x86-r9}"
PORT_OPT_CFLAGS="${PORT_OPT_CFLAGS:--O2}"
PORT_ARCH="${PORT_ARCH:-x86_64}"

[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || {
  echo 'Linux x86_64 is required for this build route.' >&2
  exit 1
}

PORT_CONFIGURE_ARCH=()
case "$PORT_ARCH" in
  x86_64) ;;
  arm64)
    command -v aarch64-linux-gnu-gcc >/dev/null && command -v aarch64-linux-gnu-pkg-config >/dev/null || {
      echo 'PORT_ARCH=arm64 needs aarch64-linux-gnu-gcc and -pkg-config (run inside the cross chroot).' >&2
      exit 1
    }
    PORT_CONFIGURE_ARCH=(--cross-prefix=aarch64-linux-gnu-)
    case " $PORT_OPT_CFLAGS " in
      *' -ffp-contract=off '*) ;;
      *) PORT_OPT_CFLAGS="$PORT_OPT_CFLAGS -ffp-contract=off" ;;
    esac
    PORT_FIRMWARE="${PORT_FIRMWARE:-copy}" ;;
  *) echo 'PORT_ARCH must be x86_64 or arm64' >&2; exit 1 ;;
esac

export PORT_OPT_CFLAGS PORT_ARCH
python3 "$PORT_ROOT/emulator/x86/prepare_x86_sources.py" --work-dir "$PORT_WORK"
PORT_SOURCE="$PORT_WORK/qemu"
PORT_BUILD="$PORT_WORK/build"
mkdir -p "$PORT_BUILD" "$PORT_WORK/logs"

if [ ! -f "$PORT_BUILD/build.ninja" ]; then
  (
    cd "$PORT_BUILD"
    "$PORT_SOURCE/configure" "${PORT_CONFIGURE_ARCH[@]}" \
      --target-list=i386-softmmu \
      --enable-tcg \
      --enable-libusb --enable-slirp \
      --enable-vnc \
      --enable-virtfs \
      --disable-sdl \
      --disable-gtk \
      --audio-drv-list=alsa \
      --disable-pa \
      --disable-sndio \
      --disable-jack \
      --disable-pipewire \
      --disable-oss \
      --enable-fdt=disabled \
      --disable-gcrypt \
      --disable-docs \
      --disable-guest-agent \
      --disable-cocoa \
      --enable-werror \
      --extra-cflags="$PORT_OPT_CFLAGS" \
      --extra-cxxflags="$PORT_OPT_CFLAGS"
  ) 2>&1 | tee "$PORT_WORK/logs/configure.log"
fi

ninja -C "$PORT_BUILD" -j "${PORT_JOBS:-4}" qemu-system-i386 \
  2>&1 | tee "$PORT_WORK/logs/build.log"
python3 - "$PORT_WORK/logs/build.log" <<'PY'
import sys
from pathlib import Path
warnings = [l for l in Path(sys.argv[1]).read_text().splitlines() if ': warning:' in l]
print(f'compiler warnings: {len(warnings)}')
assert not warnings, warnings[:10]
PY

rm -rf "$PORT_PACKAGE"
install -d -m 0755 "$PORT_PACKAGE" "$PORT_PACKAGE/bin" "$PORT_PACKAGE/share" "$PORT_PACKAGE/share/qemu"
install -m 0755 "$PORT_BUILD/qemu-system-i386" "$PORT_PACKAGE/bin/"
if [ "$PORT_ARCH" = x86_64 ]; then
  strip --strip-unneeded "$PORT_PACKAGE/bin/qemu-system-i386"
else
  aarch64-linux-gnu-strip --strip-unneeded "$PORT_PACKAGE/bin/qemu-system-i386"
fi

# The checkout can be private (0600). QEMU loads these as rbguest.
install -d -m 0755 "$PORT_PACKAGE/share/qemu/keymaps"
install -m 0644 "$PORT_SOURCE"/pc-bios/keymaps/* "$PORT_PACKAGE/share/qemu/keymaps/"
install -m 0644 "$PORT_SOURCE"/pc-bios/{vgabios-stdvga.bin,vgabios-cirrus.bin,kvmvapic.bin,efi-pcnet.rom,efi-e1000.rom} \
  "$PORT_PACKAGE/share/qemu/"

PORT_FIRMWARE="${PORT_FIRMWARE:-source}"
export PORT_FIRMWARE
case "$PORT_FIRMWARE" in
  source)
    "$PORT_ROOT/emulator/x86/build-firmware-x86.sh" "$PORT_WORK" "$PORT_PACKAGE/share/qemu" \
      2>&1 | tee "$PORT_WORK/logs/firmware.log" ;;
  copy)
    : "${PORT_FIRMWARE_FROM:?PORT_FIRMWARE=copy needs PORT_FIRMWARE_FROM (an x86 package built with PORT_FIRMWARE=source)}"
    export PORT_FIRMWARE_FROM
    install -m 0644 "$PORT_FIRMWARE_FROM/share/qemu/bios-256k.bin" "$PORT_PACKAGE/share/qemu/bios-256k.bin"
    install -m 0644 "$PORT_FIRMWARE_FROM/share/qemu/acpi-rb-battery.aml" "$PORT_PACKAGE/share/qemu/acpi-rb-battery.aml" ;;
  *) echo "PORT_FIRMWARE must be source or copy" >&2; exit 1 ;;
esac
chmod 0644 "$PORT_PACKAGE"/share/qemu/{bios-256k.bin,acpi-rb-battery.aml}

python3 - "$LOCK" "$PORT_PACKAGE" <<'PY'
import hashlib, json, sys
from pathlib import Path
lock = json.loads(Path(sys.argv[1]).read_text())
pkg = Path(sys.argv[2])
for name, spec in lock['firmware'].items():
    p = pkg / 'share/qemu' / name
    assert p.is_file(), f'missing {p}'
    if 'sha256' in spec:
        got = hashlib.sha256(p.read_bytes()).hexdigest()
        assert got == spec['sha256'], f'{name} sha256 {got} != {spec["sha256"]}'
    if 'bytes' in spec:
        assert p.stat().st_size == spec['bytes'], f'{name} bytes {p.stat().st_size} != {spec["bytes"]}'
    print(f'{name}: {p.stat().st_size} B')
PY

python3 "$PORT_ROOT/emulator/x86/package_manifest_x86.py" "$PORT_PACKAGE" "$PORT_WORK"
python3 "$PORT_ROOT/emulator/scripts/verify_package_x86.py" "$PORT_PACKAGE" \
  2>&1 | tee "$PORT_WORK/logs/capabilities.log"
