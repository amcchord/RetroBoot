"""Recognize a still-open classic menu without dismissing dialogs or windows."""

import helpers  # noqa: F401  (sys.path)
from retroboot import powerdlg


def screen(*, w=640, h=480, left=9, fill=b"\x00\x66\x99", paper=b"\xdd" * 3,
           title=True, glyph=True, drop=True, ink=b"\x00" * 3, right=True, cursor=False):
    black, white = b"\x00" * 3, b"\xff" * 3
    data = bytearray(b"\x66\x99\xcc" * (w * h))

    def rect(x, y, width, height, color):
        for row in range(y, y + height):
            pos = (row * w + x) * 3
            data[pos:pos + width * 3] = color * width

    rect(0, 0, w, 19, paper)
    rect(0, 19, w, 1, black)
    if title:
        rect(left, 0, 32, 19, fill)
        if glyph:
            rect(left + 7, 6, 5, 8, white)
        if cursor:
            rect(left + 15, 5, 7, 17, black)
            rect(left + 16, 6, 4, 13, white)
    if drop:
        rect(left, 20, 156, 125, paper)
        rect(left, 20, 1, 125, black)
        if right:
            rect(left + 156, 20, 2, 125, black)
        rect(left, 144, 156, 2, black)
        if ink:
            for y in (26, 42, 58):
                for i in range(9):
                    rect(left + 22 + i * 8, y, 4, 9, ink)
    return w, h, bytes(data)


def test_selected_title_above_drop_down():
    assert powerdlg.open_menu(screen(cursor=True))
    assert powerdlg.open_menu(screen(left=72, ink=b"\x77" * 3))
    assert powerdlg.open_menu(screen(w=1024, h=768, left=191, fill=b"\x33\x33\x99"))
    assert powerdlg.open_menu(screen(w=512, h=342, fill=b"\x00" * 3, paper=b"\xff" * 3))


def test_decline_windows_alerts_and_partial_redraws():
    assert not powerdlg.open_menu(screen(title=False))
    assert not powerdlg.open_menu(screen(drop=False))
    assert not powerdlg.open_menu(screen(glyph=False))
    assert not powerdlg.open_menu(screen(ink=None))
    assert not powerdlg.open_menu(screen(right=False))
    assert not powerdlg.open_menu(screen(fill=b"\xdd" * 3))


def test_decline_unusable_and_dark_frames():
    assert not powerdlg.open_menu(None)
    assert not powerdlg.open_menu((640, 480, b""))
    assert not powerdlg.open_menu((10, 5, bytes(150)))
    assert not powerdlg.open_menu((640, 480, bytes(640 * 480 * 3)))
    assert not powerdlg.open_menu(screen(paper=b"\x40" * 3))
