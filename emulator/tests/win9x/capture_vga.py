#!/usr/bin/env python3
"""Check VGA mode 13h, return to text and the Windows desktop independently.

Install VGATEXT.COM at the root of the private READY disk. The game session
uses snapshot mode. All screenshots, including failed transitions, stay private.
"""
import time

from PIL import Image, ImageChops

from capture_dos import resize
from capture_graphics import arguments
from game_session import GameSession


def bars():
    # VGA palette indices 1 through 16 in the tested PC scanout. A 320x200
    # VGA raster is doubled in both dimensions by the emulated scanout.
    palette = bytes.fromhex(
        "0000a8 00a800 00a8a8 a80000 a800a8 a85700 a8a8a8 575757 "
        "5757ff 57ff57 57ffff ff5757 ff57ff ffff57 ffffff 000000"
    )
    rgb = b"".join(palette[i:i + 3] * 4000 for i in range(0, len(palette), 3))
    return Image.frombytes("RGB", (320, 200), rgb).resize((640, 400), Image.Resampling.NEAREST)


def marker(session, stage):
    log = session.out / "dbg"
    for _ in range(40):
        if log.read_bytes().endswith(b"\nend\n" + stage):
            return
        time.sleep(0.25)
    session.shot("timeout-" + stage.decode())
    raise TimeoutError(f"Missing DOS marker sequence {stage!r}")


def capture(args):
    session = GameSession(args)
    with session.windows():
        session.run(r"c:\vgatext.com")
        marker(session, b"G")
        session.wait_mode("vga", (640, 400))
        time.sleep(3)
        frame = session.shot("held")
        if frame.size != (640, 400) or ImageChops.difference(frame, bars()).getbbox():
            raise ValueError("VGA pixels differ from the 640x400 reference")
        session.key("spc")
        session.shot("first-text")
        marker(session, b"GT")
        # The program is still waiting for the second key. Check that Windows
        # is already displaying the text console in a desktop window.
        session.wait_desktop("text", (1024, 768))
        session.key("spc")
        marker(session, b"GTE")
        desktop = session.wait_desktop("finished", (1024, 768), require_start=True)
        session.key("ctrl", "esc")
        menu = session.shot("menu")
        if menu.size != desktop.size or not ImageChops.difference(
                desktop, menu).crop((0, 400, 220, 740)).getbbox():
            raise ValueError("Start menu did not change after returning to text")
        session.key("esc")
        resize(session, (800, 600))
        resize(session, (1024, 768))
    print("VGA pixels, DOS text, Windows input, resize and shutdown passed")


if __name__ == "__main__":
    capture(arguments(__doc__).parse_args())
