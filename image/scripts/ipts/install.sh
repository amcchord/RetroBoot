#!/bin/bash
# Debian amd64. Build in a private directory, never against the running kernel.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib.sh"
root=$(realpath "${1:?image root}")
kver=${2:?image kernel}
[[ $kver =~ ^[0-9][0-9.+a-z-]*-amd64$ ]] || die "IPTS needs an amd64 kernel ABI"
modules=$root/lib/modules/$kver
test -d "$modules" || die "missing modules for $kver"
cache=$(realpath -m "$CACHE/ipts")
mkdir -p "$cache"
work=$(mktemp -d "$cache/build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
cd "$work"
jobs=${RB_IPTS_JOBS:-3}

fetch() {
  local name=$1 sha=$2 url=$3
  if [ ! -f "$cache/$name" ]; then
    curl --fail --location --retry 3 --silent --show-error "$url" -o "$name"
    echo "$sha  $name" | sha256sum -c -
    mv "$name" "$cache/$name"
  fi
  echo "$sha  $cache/$name" | sha256sum -c -
}

# Only extract the new HID driver. Do not import platform or IOMMU quirks.
if ! find "$modules/kernel" -name 'ipts.ko*' -print -quit | grep -q . &&
   ! grep -qs '/ipts\.ko$' "$modules/modules.builtin"; then
  fetch ipts.patch fc31942f68779925dcd3c8e4636b0287daf086eaf7a1dc17dfb2475d946dd65f \
    https://raw.githubusercontent.com/linux-surface/linux-surface/b9c7ea762c1c4932ca804525447bc571eb88ce90/patches/7.3/0005-ipts.patch
  git init -q driver
  git -C driver apply --include='drivers/hid/ipts/*' "$cache/ipts.patch"
  src=$work/driver/drivers/hid/ipts
  # The MEI client has no PCI DMA domain. Allocate and free coherent
  # buffers on its PCI parent, keeping translation enabled.
  sed -i 's/ipts_resources_init(\&ipts->resources, ipts->dev,/ipts_resources_init(\&ipts->resources, ipts->dev->parent,/' "$src/control.c"
  grep -Fq 'ipts_resources_init(&ipts->resources, ipts->dev->parent,' "$src/control.c"

  # The signed Debian package index on the builder must match the base
  # image. Cache the packages with the base for subsequent offline builds.
  abi=${kver%-amd64}
  if [ ! -d "$cache/$kver" ]; then
    mkdir debs
    (cd debs && apt-get download "linux-headers-$kver" "linux-headers-$abi-common" "linux-kbuild-$abi")
    mv -T debs "$cache/$kver"
  fi
  for deb in "$cache/$kver"/*.deb; do dpkg-deb -x "$deb" headers; done
  headers=$work/headers/usr/src/linux-headers-$kver
  sed -i "s|^include /usr/src/|include $work/headers/usr/src/|" "$headers/Makefile"
  make -s -j"$jobs" -C "$headers" M="$src" CONFIG_DEBUG_INFO_BTF_MODULES= CONFIG_HID_IPTS=m modules
  strip -g "$src/ipts.ko"
  install -Dm644 "$src/ipts.ko" "$modules/updates/ipts.ko"
fi

fetch iptsd.tar.gz a9d9a62d14fd7e1e4e3b42a75d14a2c47a55012d6b620e03fdce3dba60ca687a \
  https://codeload.github.com/linux-surface/iptsd/tar.gz/86ac2dec6080d74196cf3bf4090f3c1a53df5ccd
mkdir daemon
tar -xf "$cache/iptsd.tar.gz" --strip-components=1 -C daemon
patch -s -d daemon -p1 < "$here/iptsd-release.patch"
# Use the project's checksum-pinned Meson wraps, without GUI/debug tools.
mkdir -p "$cache/wraps"
export MESON_PACKAGE_CACHE_DIR="$cache/wraps"
meson setup build daemon --prefix=/usr -Ddebug_tools=[] -Doptimization=2 -Db_lto=false \
  -Ddebug=false -Dwerror=false -Dwrap_mode=forcefallback -Dcli11:tests=disabled
ninja -C build -j"$jobs" src/iptsd src/iptsd-check-device
for tool in iptsd iptsd-check-device; do
  install -Dsm755 "build/src/$tool" "$root/usr/bin/$tool"
done
install -Dm644 daemon/etc/iptsd.conf "$root/etc/iptsd.conf"
install -Dm644 -t "$root/usr/share/iptsd" daemon/etc/presets/*.conf
install -Dm644 "build/etc/iptsd@.service" "$root/usr/lib/systemd/system/iptsd@.service"
sed -i '/^ExecStart=/i ExecStartPre=/sbin/modprobe uinput' "$root/usr/lib/systemd/system/iptsd@.service"
install -Dm644 "$here/50-iptsd.rules" "$root/usr/lib/udev/rules.d/50-iptsd.rules"
doc=$root/usr/share/doc/iptsd
install -Dm644 -t "$doc" daemon/LICENSE "$here/iptsd-release.patch"
for notice in daemon/subprojects/*/{LICENSE,LICENSE.txt,COPYING.*}; do
  [ -f "$notice" ] || continue
  install -Dm644 "$notice" "$doc/${notice#daemon/subprojects/}"
done
