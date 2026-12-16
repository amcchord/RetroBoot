#!/bin/sh
# Build only the Win16 driver and enhanced-mode helper. No Microsoft DDK.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
: "${WATCOM:?Set WATCOM to Open Watcom 2}"
src=${1:?Supply a local WINVBE checkout}
out=${2:?Supply an empty build directory}
rev=aca0a2c602f393c73e80c328ceea1a1f67ceda41
mkdir "$out"
out=$(cd "$out" && pwd)
git -C "$src" archive -o "$out/src.tar" "$rev" SRC LICENSE X86EMU.TXT
cd "$out"
tar xf src.tar
cp "$here/mode.h" SRC/drv/
# Use Watcom's actual location instead of the upstream /opt/watcom default.
python3 - "$WATCOM" <<'PY'
from pathlib import Path
import sys
p = Path("SRC/drv/display.lnk")
Path("SRC/drv/lib286").symlink_to(Path(sys.argv[1]).resolve() / "lib286")
p.write_text(p.read_text().replace("/opt/watcom/lib286/dos", "../lib286/dos"))
p = Path("SRC/drv/enable.c")
s = p.read_text()
for line, extra in [('#include <conio.h>', '#include "mode.h"'),
                    ('g.req_h = get_ini_int("Height", 0);', '    rb_boot_mode();')]:
    if s.count(line) != 1:
        raise SystemExit("Unexpected WINVBE source")
    s = s.replace(line, line + "\n" + extra)
p.write_text(s)
PY
sh SRC/drv/build.sh
sh SRC/vxd/build.sh
cp SRC/drv/obj/winvbe.drv WINVBE.DRV
cp SRC/vxd/obj/winvbe.386 WINVBE.386
# Watcom wrc stamps the low DWORD of the NE VS_FIXEDFILEINFO file date
# at link time. Pin that one field to the first build's UTC timestamp.
python3 - <<'STAMP'
from pathlib import Path
import struct
path = Path("WINVBE.DRV")
image = bytearray(path.read_bytes())
signature = struct.pack("<II", 0xfeef04bd, 0x10000)
if image.count(signature) != 1:
    raise SystemExit("Expected one VS_FIXEDFILEINFO")
struct.pack_into("<I", image, image.index(signature) + 48, 1797391281)
path.write_bytes(image)
STAMP
sha256sum WINVBE.DRV WINVBE.386
