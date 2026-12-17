#!/usr/bin/env python3
"""Replay stress workloads and check every pixel of each captured test area."""
import argparse
from pathlib import Path

from PIL import Image, ImageChops

WIDTH, HEIGHT = 320, 200
WINDOW = (80, 80, 400, 280)


class Random:
    def __init__(self, seed):
        self.value = seed

    def sample(self, limit):
        x = self.value
        x ^= (x << 13) & 0xffffffff
        x ^= x >> 17
        x ^= (x << 5) & 0xffffffff
        self.value = x
        return x % limit

    def rect(self):
        x = self.sample(WIDTH)
        y = self.sample(HEIGHT)
        w = 1 + self.sample(min(80, WIDTH - x))
        h = 1 + self.sample(min(48, HEIGHT - y))
        return x, y, x + w, y + h


def rgb(value):
    return value >> 16, (value >> 8) & 255, value & 255


def capture(directory, name, full=False):
    with Image.open(directory / (name + ".png")) as image:
        size = (640, 480) if full else (1024, 768)
        if image.size != size:
            raise ValueError(f"{name} expected {size}, got {image.size}")
        return (image if full else image.crop(WINDOW)).convert("RGB")


def references_2d(text_control):
    r = Random(1)
    screen = Image.new("RGB", (WIDTH, HEIGHT))
    for _ in range(1024):
        rect = r.rect()
        screen.paste(rgb(r.sample(1 << 24))[::-1], rect)
    yield "gdi-fill", screen
    for _ in range(512):
        x, y = 8 + r.sample(WIDTH - 80), 8 + r.sample(HEIGHT - 48)
        dx, dy = r.sample(17) - 8, r.sample(17) - 8
        screen.paste(screen.crop((x, y, x + 64, y + 32)), (x + dx, y + dy))
    yield "gdi-scroll", screen
    for _ in range(256):
        x, y, right, bottom = r.rect()
        box = max(11, x), max(7, y), min(301, right), min(165, bottom)
        if box[2] > box[0] and box[3] > box[1]:
            screen.paste(ImageChops.invert(screen.crop(box)), box)
    yield "gdi-clip", screen
    log = (text_control / "dbg").read_text(encoding="latin-1")
    if (not log.startswith("begin stress2d\n") or not log.endswith("\nend\n")
            or "primary 1234:1111\n" not in log or "failed " in log):
        raise ValueError("Text control must be a completed standard VGA stress run")
    text = capture(text_control, "gdi-text")
    for row in range(10):
        counts = text.crop((0, row * 19 + 2, WIDTH, row * 19 + 19)).getcolors(256)
        if not counts or dict((c, n) for n, c in counts).get((row * 19, row * 11, 128), 0) < 250:
            raise ValueError(f"Invalid reference text on row {row}")
    yield "gdi-text", text
    indexed = Image.new("RGB", (WIDTH, HEIGHT))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            i = (x + 7 * (HEIGHT - 1 - y)) & 255
            indexed.putpixel((x, y), (i, i ^ 0xaa, 255 - i))
    yield "gdi-indexed", indexed

    pattern = Image.new("RGB", (WIDTH, HEIGHT))
    rows = (0x81, 0x40, 0x12, 0x3f, 0x55, 0x28, 0xf1, 0x80)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            color = (179, 45, 107) if rows[y % 8] & (128 >> (x % 8)) else (18, 52, 86)
            pattern.putpixel((x, y), color)
    pattern.paste((0, 0, 0), (7, 8, 164, 133))  # XOR the same pattern
    yield "gdi-pattern", pattern

    edges = Image.new("RGB", (WIDTH, HEIGHT), "white")
    for y in range(27, 166):
        for x in range(9, 196):
            if x in (9, 195) or y in (27, 165):
                edges.putpixel((x, y), (76, 210, 148) if (x + y) % 2 else (237, 203, 169))
    for box in [(3, 4, 211, 5), (211, 4, 212, 190), (9, 190, 212, 191),
                (8, 178, 9, 191), (12, 169, 209, 170)]:
        edges.paste((0, 0, 211), box)
    # Sample the ideal line at integer steps. Halfway cases round up
    # on screen (toward smaller Y), and left for positive slopes.
    for i in range(64):
        x, y = 224 + 12 * (i % 8), 15 + 24 * (i // 8)
        dx = (1 + i % 4) * (-1 if i & 16 else 1)
        dy = (1 + i // 4 % 4) * (-1 if i & 32 else 1)
        n = max(abs(dx), abs(dy))
        for k in range(n):
            px = x + (2 * k * dx + n - (dx * dy > 0)) // (2 * n)
            py = y + (2 * k * dy + n - 1) // (2 * n)
            edges.putpixel((px, py), (0, 0, 211))
    yield "gdi-edges", edges

    stretch = Image.new("RGB", (WIDTH, HEIGHT), "white")
    for left, top, w, h in [(81, 13, 8, 10), (73, 65, 24, 30)]:
        for y in range(4):
            for x in range(8):
                px, py = left + x * w, top + y * h
                stretch.paste((30 * x, 62 * y, 7 * (8 * y + x)), (px, py, px + w, py + h))
    stretch.paste(stretch.crop((87, 19, 135, 50)), (159, 19))
    yield "gdi-stretch", stretch

    r = Random(2)
    a = Image.new("RGB", (WIDTH, HEIGHT))
    b = Image.new("RGB", a.size, rgb(0x123456))
    for _ in range(768):
        rect = r.rect()
        a.paste(rgb(r.sample(1 << 24)), rect)
    yield "dd-fill", a
    for _ in range(512):
        rect = r.rect()
        tile = a.crop(rect)
        b.paste(tile, (r.sample(WIDTH - tile.width + 1), r.sample(HEIGHT - tile.height + 1)))
    yield "dd-copy", b
    for _ in range(96):
        a.paste((0, 0, 0), r.rect())
    mask = ImageChops.lighter(ImageChops.lighter(a.getchannel(0), a.getchannel(1)), a.getchannel(2))
    b.paste(a, mask=mask.point([0] + [255] * 255))
    yield "dd-key", b
    a.paste(rgb(0xf4b809), (13, 7, 309, 42))
    yield "dd-color-key", a


def palette(i):
    return tuple(255 if i & bit else 0 for bit in (1, 2, 4))


def tiles(width, height, margin, invert=False):
    tile = Image.new("RGB", (32, 32))
    for y in range(16):
        for x in range(16):
            color = palette(x ^ (3 * y) ^ (y >> 1) ^ (7 if invert else 0))
            tile.paste(color, (x * 2, y * 2, x * 2 + 2, y * 2 + 2))
    screen = Image.new("RGB", (width, height))
    for row in range(margin, height - margin, 32):
        for col in range(0, width, 32):
            screen.paste(tile, (col, row))
    return screen


def references_3d():
    r = Random(3)
    scene = Image.new("RGB", (WIDTH, HEIGHT))
    for _ in range(512):
        rect = r.rect()
        scene.paste(rgb(r.sample(1 << 24)), rect)
    yield "gl-quads", scene

    # Strict LESS keeps the earliest rectangle at each tied depth.
    # Draw back to front with ties in reverse submission order.
    layers = [[], [], []]
    for i in range(192):
        layers[i % 3].append((r.rect(), palette(r.sample(8))))
    depth = Image.new("RGB", (WIDTH, HEIGHT))
    for layer in layers:
        for rect, color in reversed(layer):
            depth.paste(color, rect)
    yield "gl-depth", depth
    for name, band in [("gl-less", 2), ("gl-greater", 0)]:
        depth = Image.new("RGB", (WIDTH, HEIGHT))
        for strip in range(band, WIDTH // 4, 3):
            depth.paste(palette(strip % 7 + 1), (strip * 4, 0, strip * 4 + 4, HEIGHT))
        yield name, depth
    yield "gl-texture", tiles(WIDTH, HEIGHT, 4)
    yield "gl-update", tiles(WIDTH, HEIGHT, 4, invert=True)

    compressed = Image.new("RGB", (WIDTH, HEIGHT))
    for y in range(4, HEIGHT - 4):
        for x in range(WIDTH):
            high = (x // 4 ^ (y - 4) // 8) & 1
            selector = x % 4 ^ y % 4
            value = (255, 0, 170, 85)[selector]
            compressed.putpixel((x, y), (value * high, value * (1 - high), 255 - value))
    yield "gl-dxt1", compressed

    mipmaps = Image.new("RGB", (WIDTH, HEIGHT))
    for level in range(7):
        side = 64 >> level
        for y in range(64):
            for x in range(64):
                i, j = x % side, y % side
                color = palette(i ^ (3 * j) ^ (j >> 1) ^ (level + 1))
                mipmaps.putpixel((80 * (level % 4) + x, 96 * (level // 4) + y), color)
    yield "gl-mips", mipmaps

    r = Random(4)
    for name in ("d3d-quads", "d3d-flip"):
        screen = Image.new("RGB", (640, 480))
        for _ in range(512):
            x0, y0, x1, y1 = r.rect()
            screen.paste(palette(r.sample(8)), (x0 * 2, y0 * 2 + 40, x1 * 2, y1 * 2 + 40))
        yield name, screen
    yield "d3d-texture", tiles(640, 480, 0)
    blend = Image.new("RGB", (640, 480), (255, 255, 0))
    blend.paste((255, 0, 0), (0, 160, 640, 320))
    blend.paste((0, 255, 0), (0, 320, 640, 480))
    yield "d3d-blend", blend


def checksum(image):
    value = 2166136261
    for byte in image.tobytes():
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return f"{value:08x}"


def check(directory, reference, radeon):
    log = (directory / "dbg").read_text(encoding="latin-1")
    if "failed " in log or not log.endswith("\nend\n"):
        raise ValueError("Guest probe did not finish successfully")
    if log.startswith("begin stress2d\n"):
        identity = "1002:5159" if radeon else "1234:1111"
        if f"primary {identity}\n" not in log:
            raise ValueError(f"Expected primary PCI {identity}")
        if reference is None:
            raise ValueError("Specify --text-control for a 2D test")
        cases = references_2d(reference)
    elif log.startswith("begin stress3d\n"):
        if "primary 1002:5159\n" not in log or "renderer radeon 7000" not in log.lower():
            raise ValueError("Expected ATI OpenGL and Radeon primary")
        cases = references_3d()
    else:
        raise ValueError("Unknown workload")
    for size in [(800, 600), (1024, 768)]:
        with Image.open(directory / ("%dx%d.png" % size)) as desktop:
            if desktop.size != size:
                raise ValueError(f"Resize failed for {size}")
    errors = 0
    for name, expected in cases:
        if log.count(f"view {name}\n") != 1:
            raise ValueError(f"Missing or duplicate frame {name}")
        if name.startswith("gl-") and f"back {name} {checksum(expected)}\n" not in log:
            print(name, "wrong GL back-buffer checksum, expected", checksum(expected))
            errors += 1
        actual = capture(directory, name, expected.width == 640)
        delta = ImageChops.difference(expected, actual)
        box = delta.getbbox()
        if box:
            errors += 1
            count = sum(byte != 0 for byte in ImageChops.lighter(
                ImageChops.lighter(delta.getchannel(0), delta.getchannel(1)),
                delta.getchannel(2)).tobytes())
            print(name, count, "wrong pixels in", box)
        else:
            print(name, actual.width * actual.height, "exact pixels")
    if errors:
        raise ValueError(f"{errors} incorrect checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--text-control", type=Path,
                        help="capture of the same font and disk revision with standard VGA")
    parser.add_argument("--radeon", action="store_true")
    args = parser.parse_args()
    check(args.directory, args.text_control, args.radeon)
