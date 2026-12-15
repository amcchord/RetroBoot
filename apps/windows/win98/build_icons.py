#!/usr/bin/env python3
"""Multi-resolution (32x32 + 16x16) Windows 98 ICO generator & extractor for RetroBoot."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw


def _encode_ico_entry_bmp24(im: Image.Image) -> tuple[bytes, bytes]:
    """Encode a Pillow RGBA image as a Win98-compatible 24bpp DIB (BGR XOR + 1-bit AND mask)."""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()
    assert px is not None

    xor_stride = ((w * 3 + 3) // 4) * 4
    and_stride = ((w + 31) // 32) * 4

    # BITMAPINFOHEADER (40 bytes): height is doubled (XOR + AND)
    hdr = struct.pack(
        "<IiiHHIIiiII",
        40,      # biSize
        w,       # biWidth
        h * 2,   # biHeight (XOR + AND)
        1,       # biPlanes
        24,      # biBitCount (Win98 SE supports 1/4/8/24bpp; 32bpp is XP+)
        0,       # biCompression = BI_RGB
        (xor_stride + and_stride) * h,
        0, 0, 0, 0,
    )

    xor_rows = bytearray()
    and_rows = bytearray()

    # ICO DIB rows are bottom-up
    for y in range(h - 1, -1, -1):
        xor_row = bytearray(xor_stride)
        and_row = bytearray(and_stride)
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < 128:
                # Transparent pixel: XOR=0, AND bit=1
                and_row[x // 8] |= (0x80 >> (x % 8))
            else:
                off = x * 3
                xor_row[off] = b
                xor_row[off + 1] = g
                xor_row[off + 2] = r
        xor_rows.extend(xor_row)
        and_rows.extend(and_row)

    dib = hdr + bytes(xor_rows) + bytes(and_rows)
    dirent_hdr = struct.pack("<BBBBHH", w & 0xFF, h & 0xFF, 0, 0, 1, 24)
    return dirent_hdr, dib


def write_multi_ico(out_path: Path, img32: Image.Image, img16: Image.Image | None = None) -> None:
    """Write a multi-resolution (32x32 + 16x16) Win98-compatible .ico file."""
    i32 = img32.convert("RGBA").resize((32, 32), Image.Resampling.LANCZOS)
    i16 = (img16.convert("RGBA").resize((16, 16), Image.Resampling.LANCZOS)
           if img16 is not None
           else i32.resize((16, 16), Image.Resampling.LANCZOS))

    entries = [_encode_ico_entry_bmp24(i32), _encode_ico_entry_bmp24(i16)]
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_bytes = bytearray()
    blob_bytes = bytearray()
    for d_hdr, dib in entries:
        dir_bytes.extend(d_hdr)
        dir_bytes.extend(struct.pack("<II", len(dib), offset))
        blob_bytes.extend(dib)
        offset += len(dib)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + bytes(dir_bytes) + bytes(blob_bytes))


def _rounded_badge(bg: tuple[int, int, int, int], border: tuple[int, int, int, int]) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    im = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((1, 1, 30, 30), radius=5, fill=bg, outline=border, width=2)
    return im, d


def _gen_doom2(doom_ico_png: Image.Image | None) -> Image.Image:
    if doom_ico_png is not None:
        im = doom_ico_png.convert("RGBA").resize((32, 32), Image.Resampling.LANCZOS)
        # Tint warmly toward hellfire crimson/orange and stamp bold gold "II"
        px = im.load()
        assert px is not None
        for y in range(32):
            for x in range(32):
                r, g, b, a = px[x, y]
                if a >= 128:
                    px[x, y] = (min(255, int(r * 1.15) + 30), int(g * 0.72), int(b * 0.6), a)
    else:
        im, d = _rounded_badge((120, 18, 12, 255), (220, 140, 40, 255))
        d.text((6, 5), "D", fill=(255, 210, 60, 255))
    d = ImageDraw.Draw(im)
    # Bold gold "II" badge at bottom-right
    d.rectangle((16, 17, 30, 30), fill=(95, 10, 10, 255), outline=(255, 200, 50, 255))
    for bx in (19, 25):
        d.rectangle((bx, 19, bx + 2, 28), fill=(255, 215, 60, 255))
    d.rectangle((18, 19, 28, 20), fill=(255, 235, 110, 255))
    d.rectangle((18, 27, 28, 28), fill=(255, 215, 60, 255))
    return im


def _gen_duke3d() -> Image.Image:
    im, d = _rounded_badge((28, 28, 32, 255), (240, 190, 20, 255))
    # Radiation / nuclear hazard trefoil in bright Duke yellow
    cx, cy = 15.5, 15.5
    yellow = (250, 205, 15, 255)
    dark = (28, 28, 32, 255)
    for start_deg in (-30, 90, 210):
        d.pieslice((5, 5, 26, 26), start=start_deg, end=start_deg + 60, fill=yellow)
    d.ellipse((12, 12, 19, 19), fill=dark)
    d.ellipse((13.5, 13.5, 17.5, 17.5), fill=(220, 50, 20, 255))
    return im


def _gen_keen4() -> Image.Image:
    im, d = _rounded_badge((20, 34, 88, 255), (120, 175, 255, 255))
    # Purple shirt shoulders
    d.rectangle((8, 22, 23, 29), fill=(165, 55, 205, 255))
    # Face
    d.rectangle((10, 14, 21, 23), fill=(245, 195, 150, 255))
    d.point((13, 18), fill=(20, 20, 40, 255))
    d.point((18, 18), fill=(20, 20, 40, 255))
    d.rectangle((14, 21, 17, 21), fill=(180, 75, 65, 255))
    # Iconic yellow football helmet + blue/green stripe
    d.pieslice((7, 4, 24, 20), start=180, end=360, fill=(245, 210, 30, 255))
    d.rectangle((8, 11, 23, 14), fill=(245, 210, 30, 255))
    d.rectangle((14, 5, 17, 14), fill=(45, 120, 230, 255))
    # Helmet facemask bar
    d.rectangle((9, 15, 11, 20), fill=(190, 190, 200, 255))
    d.rectangle((20, 15, 22, 20), fill=(190, 190, 200, 255))
    return im


def _gen_prince() -> Image.Image:
    im, d = _rounded_badge((48, 22, 72, 255), (215, 170, 65, 255))
    # Curved silver scimitar blade + golden hilt
    d.arc((6, 6, 26, 26), start=220, end=35, fill=(225, 235, 245, 255), width=3)
    d.line((10, 22, 16, 16), fill=(230, 185, 50, 255), width=2)
    d.line((8, 19, 13, 24), fill=(245, 205, 70, 255), width=2)
    # White & gold turban with ruby
    d.ellipse((11, 5, 24, 15), fill=(245, 242, 232, 255))
    d.arc((12, 6, 23, 14), start=190, end=350, fill=(225, 175, 45, 255), width=2)
    d.rectangle((16, 7, 18, 9), fill=(215, 30, 50, 255))
    return im


def _gen_civ() -> Image.Image:
    im, d = _rounded_badge((14, 26, 58, 255), (210, 175, 70, 255))
    # Earth globe
    d.ellipse((5, 5, 26, 26), fill=(35, 115, 215, 255), outline=(140, 200, 255, 255))
    # Continents
    d.polygon([(9, 10), (14, 8), (15, 13), (12, 17), (8, 14)], fill=(65, 175, 75, 255))
    d.polygon([(17, 9), (23, 11), (22, 17), (18, 21), (16, 15)], fill=(80, 185, 85, 255))
    d.polygon([(11, 18), (15, 20), (13, 24)], fill=(205, 180, 95, 255))
    # Golden meridian/equator accent
    d.arc((5, 5, 26, 26), start=20, end=160, fill=(235, 195, 80, 180), width=1)
    d.line((6, 15, 25, 15), fill=(235, 195, 80, 160), width=1)
    return im


def _gen_oregon() -> Image.Image:
    im, d = _rounded_badge((50, 95, 155, 255), (205, 150, 75, 255))
    # Sunset sky + green prairie
    d.rectangle((3, 18, 28, 28), fill=(70, 135, 55, 255))
    d.ellipse((19, 5, 26, 12), fill=(250, 190, 55, 255))
    # Covered wagon canvas
    d.chord((7, 7, 23, 21), start=180, end=360, fill=(242, 238, 224, 255), outline=(190, 182, 162, 255))
    d.rectangle((7, 13, 23, 18), fill=(242, 238, 224, 255))
    # Wooden wagon bed
    d.rectangle((6, 18, 24, 21), fill=(145, 90, 42, 255))
    # Spoked wheels
    for wx in (8, 19):
        d.ellipse((wx, 19, wx + 6, 25), outline=(92, 52, 20, 255), width=2)
        d.point((wx + 3, 22), fill=(215, 170, 95, 255))
    return im


def _gen_simcity() -> Image.Image:
    im, d = _rounded_badge((32, 72, 130, 255), (140, 195, 235, 255))
    # Skyscraper + midrise + green park + water
    d.rectangle((3, 23, 28, 28), fill=(40, 135, 205, 255))
    d.rectangle((3, 20, 28, 23), fill=(65, 165, 70, 255))
    # Left brick building
    d.rectangle((5, 12, 11, 22), fill=(175, 90, 65, 255))
    for wy in (14, 17, 20):
        d.point((7, wy), fill=(250, 230, 130, 255))
        d.point((9, wy), fill=(250, 230, 130, 255))
    # Tall skyscraper
    d.rectangle((12, 6, 19, 22), fill=(95, 130, 175, 255), outline=(170, 205, 235, 255))
    d.line((15, 4, 15, 6), fill=(230, 230, 240, 255))
    for wy in range(8, 21, 3):
        d.rectangle((14, wy, 17, wy + 1), fill=(255, 240, 140, 255))
    # Right tower
    d.rectangle((20, 14, 26, 22), fill=(200, 185, 145, 255))
    for wy in (16, 19):
        d.point((22, wy), fill=(70, 90, 120, 255))
        d.point((24, wy), fill=(70, 90, 120, 255))
    return im


def _gen_nfs2se() -> Image.Image:
    im, d = _rounded_badge((22, 24, 34, 255), (225, 45, 45, 255))
    # Checkered racing stripe across top
    for x in range(4, 28, 3):
        c = (240, 240, 245, 255) if ((x // 3) % 2 == 0) else (45, 45, 55, 255)
        d.rectangle((x, 5, x + 2, 7), fill=c)
    # Sleek red supercar silhouette
    d.polygon([(4, 21), (8, 15), (15, 12), (22, 13), (27, 18), (27, 22), (4, 22)], fill=(235, 35, 35, 255))
    d.polygon([(10, 15), (15, 13), (20, 14), (21, 16), (10, 16)], fill=(155, 215, 255, 255))
    # Wheels
    for wx in (7, 20):
        d.ellipse((wx, 19, wx + 5, 24), fill=(25, 25, 28, 255), outline=(205, 210, 220, 255))
    # Speed lines
    d.line((4, 25, 27, 25), fill=(250, 195, 40, 255), width=2)
    return im


def _gen_quake() -> Image.Image:
    im, d = _rounded_badge((46, 30, 18, 255), (195, 130, 55, 255))
    # Classic Quake rusted copper/gold "Q" crescent + central spike
    bronze = (205, 135, 55, 255)
    highlight = (240, 185, 95, 255)
    d.arc((5, 5, 26, 24), start=305, end=235, fill=bronze, width=4)
    d.arc((6, 6, 25, 23), start=315, end=225, fill=highlight, width=1)
    # Central Quake nail/spike
    d.polygon([(14, 12), (17, 12), (16, 27), (15, 27)], fill=bronze)
    d.rectangle((15, 12, 16, 24), fill=highlight)
    d.rectangle((13, 12, 18, 13), fill=highlight)
    return im


def _gen_quake2() -> Image.Image:
    im, d = _rounded_badge((34, 38, 42, 255), (210, 105, 30, 255))
    # Molten orange/amber Strogg Quake II "Q" with twin vertical spikes
    orange = (240, 125, 25, 255)
    bright = (255, 190, 65, 255)
    d.arc((5, 5, 26, 24), start=310, end=230, fill=orange, width=4)
    d.arc((6, 6, 25, 23), start=320, end=220, fill=bright, width=1)
    # Twin II bars cutting through bottom
    d.rectangle((12, 13, 14, 27), fill=orange)
    d.rectangle((17, 13, 19, 27), fill=orange)
    d.rectangle((13, 13, 13, 25), fill=bright)
    d.rectangle((18, 13, 18, 25), fill=bright)
    return im


def _extract_exe_icon_png(exe_path: Path, group_name: str, tmp_dir: Path) -> Image.Image | None:
    if not exe_path.exists():
        return None
    ico_tmp = tmp_dir / f"{exe_path.stem}_{group_name}.ico"
    subprocess.run(
        ["wrestool", "-x", "-t", "14", f"--name={group_name}", str(exe_path), "-o", str(ico_tmp)],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if not ico_tmp.exists():
        return None
    return Image.open(ico_tmp).convert("RGBA")


def build_all_icons(c_root: Path, tmp_dir: Path) -> dict[str, Path]:
    """Generate/extract all 13 game icons under C:\\GAMES\\ICONS\\ and return {game_id: path}."""
    icons_dir = c_root / "GAMES/ICONS"
    icons_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extractable icons (converted to clean 32x32 + 16x16 Win98 ICOs)
    wolf_src = c_root / "GAMES/WOLF3D/WOLF.ICO"
    if wolf_src.exists():
        write_multi_ico(icons_dir / "wolf3d.ico", Image.open(wolf_src))
    else:
        im, d = _rounded_badge((90, 20, 20, 255), (220, 200, 120, 255))
        d.text((8, 10), "W3D", fill=(255, 255, 255, 255))
        write_multi_ico(icons_dir / "wolf3d.ico", im)

    scorch_src = c_root / "GAMES/SCORCH/SCORCH.ICO"
    if scorch_src.exists():
        write_multi_ico(icons_dir / "scorch.ico", Image.open(scorch_src))
    else:
        im, d = _rounded_badge((40, 60, 35, 255), (235, 130, 30, 255))
        d.rectangle((8, 18, 23, 24), fill=(90, 125, 65, 255))
        write_multi_ico(icons_dir / "scorch.ico", im)

    doom_img = _extract_exe_icon_png(c_root / "GAMES/DOOM95/DOOM95.EXE", "105", tmp_dir)
    if doom_img is not None:
        write_multi_ico(icons_dir / "doom.ico", doom_img)
    else:
        im, d = _rounded_badge((100, 15, 15, 255), (230, 175, 45, 255))
        write_multi_ico(icons_dir / "doom.ico", im)

    generators = {
        "doom2": lambda: _gen_doom2(doom_img),
        "duke3d": _gen_duke3d,
        "keen4": _gen_keen4,
        "prince": _gen_prince,
        "civ": _gen_civ,
        "oregon": _gen_oregon,
        "simcity": _gen_simcity,
        "quake": _gen_quake,
        "nfs2se": _gen_nfs2se,
        "quake2": _gen_quake2,
    }
    for gid, fn in generators.items():
        write_multi_ico(icons_dir / f"{gid}.ico", fn())

    # 3. Games folder icon (clean retro joystick/controller badge on classic folder)
    gf, d = _rounded_badge((235, 195, 75, 255), (165, 125, 30, 255))
    d.rectangle((4, 5, 14, 9), fill=(245, 215, 105, 255))
    d.rounded_rectangle((7, 13, 24, 25), radius=4, fill=(45, 52, 68, 255), outline=(220, 225, 235, 255))
    d.line((11, 17, 11, 21), fill=(240, 240, 240, 255), width=2)
    d.line((9, 19, 13, 19), fill=(240, 240, 240, 255), width=2)
    d.ellipse((17, 17, 20, 20), fill=(225, 55, 55, 255))
    d.ellipse((20, 19, 23, 22), fill=(70, 185, 245, 255))
    write_multi_ico(icons_dir / "games.ico", gf)

    out: dict[str, Path] = {}
    for name in ("wolf3d", "keen4", "prince", "scorch", "civ", "oregon", "simcity",
                 "doom", "doom2", "duke3d", "quake", "nfs2se", "quake2", "games"):
        out[name] = icons_dir / f"{name}.ico"
    return out


if __name__ == "__main__":
    import sys
    root = Path(sys.argv[1])
    res = build_all_icons(root, root / "icon-tmp")
    for k, p in res.items():
        print(f"{k}: {p} ({p.stat().st_size} bytes)")
