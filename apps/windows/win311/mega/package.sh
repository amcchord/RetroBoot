#!/bin/sh
# Run from a private Linux build directory. Do not serve the output.
set -eu
umask 077
if [ "$#" -ne 5 ]; then
    echo "usage: $0 DELUXE_ARCHIVE PREPARED_FILES LOCK_JSON IDLE_DRIVER NEW_OUTPUT" >&2
    exit 2
fi
tools=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src=$(CDPATH= cd -- "$tools/../../../.." && pwd)
idle=${IDLE_STAGE:-"$src/apps/windows/idle/stage.py"}
test -f "$idle" || { echo "Set IDLE_STAGE to the Windows idle staging script" >&2; exit 1; }
export TZ=UTC PYTHONDONTWRITEBYTECODE=1
out=$5
mkdir -- "$out"
mkdir -- "$out/factory" "$out/out" "$out/verify"
python3 "$tools/build_mega.py" "$1" "$2" "$3" "$out/pre"
cp "$out/pre/config.json" "$out/factory/"
python3 "$idle" "$out/pre/disk.img" "$out/factory/disk.img" "$4"
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$out/factory/config.json")
name="$id.thin.tar.gz"
python3 "$src/guest/build/catalog_archive.py" "$out/factory" "$out/out/$name" \
    --url "https://staging.invalid/files/$name" --level 6 --verify "$out/verify" \
    --json "$out/facts.json"
python3 "$tools/stage_mega.py" "$out"
