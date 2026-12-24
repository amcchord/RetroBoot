#!/usr/bin/env python3
"""Check a 1024x768 Win9x debugcon log and any expected Direct3D frames."""
import argparse
from pathlib import Path
import re
from statistics import median

from PIL import Image


def require(condition, message):
    if not condition:
        raise ValueError(message)


def frame(path, color, radeon):
    with Image.open(path) as image:
        require(image.size == (640, 480), f"{path}: wrong video mode")
        rgb = image.convert("RGB")
    # Check pixel centers on Radeon. Preserve the previous boundary tolerance
    # on the software Voodoo2 rasterizer, which samples at integer coordinates.
    for y in range(480):
        for x in range(640):
            if radeon:
                distance = 3 * (2 * y + 1 - 160) - 4 * abs(2 * x + 1 - 640)
            else:
                distance = 3 * (y - 80) - 4 * abs(x - 320)
                if abs(distance) <= 8 or abs(y - 400) <= 2:
                    continue
            expected = color if distance > 0 and y < 400 else (0, 0, 255)
            if rgb.getpixel((x, y)) != expected:
                raise ValueError(f"{path}: wrong color at {x},{y}")


def check(directory, radeon=False, *, voodoo=True):
    log = (directory / "dbg").read_text(encoding="latin-1").strip()
    require(log.startswith("begin\n") and log.endswith("\nend") and
            "\nenumeration hr=00000000\n" in log, "incomplete or failed enumeration")
    require("failed " not in log, "guest API call failed")
    require("desktop 1024x768x32" in log, "unexpected initial desktop")
    primary, separator, secondary = log.partition("adapter primary=0")
    require("adapter primary=1" in primary, "missing primary display adapter")
    if voodoo:
        require(separator and "pci=121a:0002" in secondary and "hal_3d=1" in secondary,
                "missing Voodoo2")
    else:
        require(not separator and "pci=121a:0002" not in log, "unexpected secondary display adapter")
    require("video_surface hr=00000000" in primary and "hal_blt=1" in primary,
            "missing primary blit support")
    if radeon:
        require("pci=1002:5159" in primary and "hal_3d=1" in primary,
                "missing Radeon HAL")
        device = primary
        gl = "system_gl vendor=ATI Technologies Inc. renderer=RADEON 7000"
    else:
        require("pci=1234:1111" in primary and "hal_3d=0" in primary and "d3d_hal=0" in primary,
                "unexpected primary display adapter or capabilities")
        device = secondary
        gl = "system_gl vendor=Microsoft Corporation renderer=GDI Generic"
    require("gdi_inset ok=1 pixels=00db8535,00000000,00000000,00db8535" in primary,
            "wrong GDI inset")
    require("ddraw_inset pixels=0000ff00,000000ff,000000ff,0000ff00" in primary,
            "wrong DirectDraw inset")
    times = {}
    for name, prefix in [("GDI", "gdi ok=1 pixel=00db8535"), ("DirectDraw", "ddraw pixel=0000ff00")]:
        samples = re.findall(f"^{prefix} ms=([0-9]+)$", primary, re.MULTILINE)
        require(len(samples) == 3, f"{name} readbacks incomplete")
        times[name] = median(map(int, samples))
    errors = []
    if radeon or voodoo:
        require("d3d_hal=1\nd3d_begin\nd3d_mode\nd3d_device\nframe 0\nframe 1\nd3d_end" in device,
                "Direct3D test incomplete on selected adapter")
        for index, color in enumerate([(255, 0, 0), (0, 255, 0)]):
            try:
                frame(directory / f"triangle{index}.png", color, radeon)
            except ValueError as error:
                errors.append(str(error))
    else:
        require("d3d_hal=1" not in log and "d3d_begin" not in log, "unexpected 3D device on VGA")
    if not any(line.lower().startswith(gl.lower()) and line.endswith(" rgb=0,255,0 error=0")
               for line in log.splitlines()):
        errors.append("unexpected system OpenGL provider or readback")
    require(not errors, "\n".join(errors))
    return times


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="+")
    parser.add_argument("--radeon", action="store_true", help="require correct RV100 pixels")
    parser.add_argument("--no-voodoo", action="store_false", dest="voodoo",
                        help="Require only the primary adapter (Radeon with --radeon, otherwise standard VGA)")
    args = parser.parse_args()
    for run in args.directory:
        print(run, "median ms per 128 fill/copy pairs", check(run, args.radeon, voodoo=args.voodoo))
