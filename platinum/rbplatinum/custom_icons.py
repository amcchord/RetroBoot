"""Original RetroBoot Platinum pixel-art icons bundled directly by rbplatinum."""
from __future__ import annotations

from .image import Image

_PALETTE: dict[str, tuple[int, int, int, int]] = {
    "K": (0x00, 0x00, 0x00, 0xFF),
    "q": (0x66, 0x99, 0xFF, 0xFF),
    "p": (0x22, 0x66, 0xEE, 0xFF),
    "m": (0x00, 0x44, 0xBB, 0xFF),
    "v": (0x00, 0x22, 0x77, 0xFF),
    "W": (0xFF, 0xFF, 0xFF, 0xFF),
    "x": (0x00, 0x00, 0x00, 0x40),
}

BLUETOOTH_32 = (
    "................................",
    "............KKKKKKKK............",
    ".........KKKqqqqqqqpKKK.........",
    "........KqqqppppppppmppK........",
    ".......KqpppppppppppmmmvK.......",
    "......KqpppppppWWpppmmmmvK......",
    "......KqpppppppWWWWppmmmvKx.....",
    ".....KqppppppppWWWWWpmmmmvKx....",
    ".....KqppppppppWWpWWWmmmmvKx....",
    ".....KqppppppppWWppWWWmmmvKx....",
    ".....KqpppWWpppWWpppWWmmmvKx....",
    ".....KqppppWWppWWppWWWmmmvKx....",
    ".....KqpppppWWpWWpWWWmmmmvKx....",
    ".....KqppppppWWWWWWWmmmmmvKx....",
    ".....KqpppppppWWWWWpmmmmmvKx....",
    ".....KqppppppppWWppmmmmmmvKx....",
    ".....KqpppppppWWWWWmmmmmmvKx....",
    ".....KqppppppWWWWWWWmmmmmvKx....",
    ".....KqmmpppWWpWWmWWWmmmmvKx....",
    ".....KqmmmmWWmmWWmmWWWmmmvKx....",
    ".....KqmmmWWmmmWWmmmWWmmmvKx....",
    ".....KqmmmmmmmmWWmmWWWmmmvKx....",
    ".....KqmmmmmmmmWWmWWWmmmmvKx....",
    ".....KpmmmmmmmmWWWWWmmmmmvKx....",
    "......KmmmmmmmmWWWWmmmmvvKx.....",
    "......KmmmmmmmmWWmmmmmmvvKx.....",
    ".......KmmmmmmmmmmmmmmvvKxx.....",
    "........KmvvmmmmmmmmvvvKxx......",
    ".........KKKmvvvvvvvKKKxx.......",
    "............KKKKKKKKxxxx........",
    ".............xxxxxxxxx..........",
    "................................",
)

BLUETOOTH_16 = (
    "....KKKKKKK.....",
    "...KqqqqqqpK....",
    "..KqpppWpppmK...",
    ".KqppppWWpmmvK..",
    ".KqppppWpWmmvKx.",
    ".KqppWpWmmWmvKx.",
    ".KqpppWWmWmmvKx.",
    ".KqpppmWWmmmvKx.",
    ".KqppmWWmWmmvKx.",
    ".KqpmWmWmmWmvKx.",
    ".KqmmmmWmWmmvKx.",
    ".KpmmmmWWmmmvKx.",
    "..KmmmmWmmvvKxx.",
    "...KmvvvvvvKxx..",
    "....KKKKKKKxx...",
    ".....xxxxxxx....",
)


def render_grid(rows: tuple[str, ...]) -> Image:
    """Decode a square character-grid icon into an RGBA Image."""
    h = len(rows)
    w = len(rows[0])
    img = Image(w, h)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            color = _PALETTE.get(ch)
            if color is not None:
                img.set(x, y, color)
    return img


def bluetooth_icons() -> tuple[Image, Image]:
    """Return the (32x32, 16x16) Platinum-styled Bluetooth badge icons."""
    return render_grid(BLUETOOTH_32), render_grid(BLUETOOTH_16)
