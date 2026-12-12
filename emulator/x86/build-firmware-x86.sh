#!/usr/bin/env bash
# Build RetroBoot x86 firmware artifacts from pinned upstream sources:
#   - bios-256k.bin (quiet SeaBIOS with VGA banner suppressed + APM 1.2 rb-battery)
#   - acpi-rb-battery.aml (ACPI 1.0b SSDT for AC0/ACPI0003 and BAT0/PNP0C0A + GPE _E00)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="${1:?usage: build-firmware-x86.sh WORKDIR OUTDIR}"
OUT="${2:?usage: build-firmware-x86.sh WORKDIR OUTDIR}"
LOCK="$ROOT/emulator/manifests/x86.lock.json"

eval "$(python3 - "$LOCK" <<'PY'
import json, shlex, sys
from pathlib import Path
sb = json.loads(Path(sys.argv[1]).read_text())['seabios']
print('SB_URL=' + shlex.quote(sb['url']))
print('SB_COMMIT=' + shlex.quote(sb['commit']))
print('SB_PATCH=' + shlex.quote(sb['patch']))
print('SB_CFG=' + shlex.quote(sb['config']))
PY
)"

mkdir -p "$WORK/seabios-src" "$OUT"
if [ ! -d "$WORK/seabios-src/.git" ]; then
  git init -q "$WORK/seabios-src"
  git -C "$WORK/seabios-src" remote add origin "$SB_URL"
fi
if [ "$(git -C "$WORK/seabios-src" rev-parse HEAD 2>/dev/null || true)" != "$SB_COMMIT" ]; then
  git -C "$WORK/seabios-src" fetch -q --depth 1 origin "$SB_COMMIT"
  git -C "$WORK/seabios-src" checkout -fq "$SB_COMMIT"
fi

rm -rf "$WORK/seabios-build" "$WORK/seabios-out"
mkdir -p "$WORK/seabios-build" "$WORK/seabios-out"
git -C "$WORK/seabios-src" archive --format=tar "$SB_COMMIT" | tar -x -C "$WORK/seabios-build"
git -C "$WORK/seabios-build" init -q
git -C "$WORK/seabios-build" apply "$ROOT/$SB_PATCH"
rm -rf "$WORK/seabios-build/.git"
printf '%s\n' "${SB_COMMIT:0:7}" > "$WORK/seabios-build/.version"

cp "$WORK/qemu/$SB_CFG" "$WORK/seabios-out/.config"
make -C "$WORK/seabios-build" PYTHON=python3 EXTRAVERSION=-retroboot \
  KCONFIG_CONFIG="$WORK/seabios-out/.config" OUT="$WORK/seabios-out/" oldnoconfig
make -j "${PORT_JOBS:-4}" -C "$WORK/seabios-build" PYTHON=python3 EXTRAVERSION=-retroboot \
  KCONFIG_CONFIG="$WORK/seabios-out/.config" OUT="$WORK/seabios-out/" all
cp "$WORK/seabios-out/bios.bin" "$OUT/bios-256k.bin"

command -v iasl >/dev/null || {
  echo "iasl (acpica-tools) is required to compile acpi-rb-battery.asl" >&2
  exit 1
}
iasl -p "$WORK/acpi-rb-battery" "$ROOT/emulator/x86/acpi-rb-battery.asl"
cp "$WORK/acpi-rb-battery.aml" "$OUT/acpi-rb-battery.aml"
