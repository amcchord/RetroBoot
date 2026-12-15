"""Classify RGB frames from startup through Finder."""

import numpy as np


def checker_expect(h, w, scale, ox, oy, phase):
    ys = ((np.arange(h) - oy) // scale)[:, None]
    xs = ((np.arange(w) - ox) // scale)[None, :]
    return ((xs + ys + phase) % 2) == 0


def checker_score(gray, scale):
    """The 4.4 checkerboard at this scale, anchored anywhere: RetroBoot anchors
    it at Mac OS's picture (black at its top-left), so its cell grid and phase
    depend on the guest layout. The anchor is chosen on the top-left corner
    (up to 256 x 256), then scored on the whole frame."""
    h, w = gray.shape
    white = gray >= 128
    ch, cw = min(h, 256), min(w, 256)
    best = None
    for oy in range(scale):
        for ox in range(scale):
            e = checker_expect(ch, cw, scale, ox, oy, 0)
            sc = float(np.mean(white[:ch, :cw] == e))
            for phase, v in ((0, sc), (1, 1.0 - sc)):
                if best is None or v > best[0]:
                    best = (v, ox, oy, phase)
    expect_white = checker_expect(h, w, scale, best[1], best[2], best[3])
    return float(np.mean(white == expect_white)), white != expect_white


def is_startup_indicator(box, w, h):
    """A compact-Mac silhouette (25 x 32 at scale k = 1..4) centred on the screen
    within a few Mac pixels (the guest layout rounds to its grid)."""
    bw, bh = box[2] - box[0] + 1, box[3] - box[1] + 1
    cx, cy = (box[0] + box[2] + 1) / 2, (box[1] + box[3] + 1) / 2
    for k in (1, 2, 3, 4):
        if 24 * k <= bw <= 25 * k and 31 * k <= bh <= 32 * k and \
                abs(cx - w / 2) <= 6 * k + 8 and abs(cy - h / 2) <= 6 * k + 8:
            return True
    return False


def classify(rgb):
    """Classify one frame (HxWx3 uint8). Pure function so analyze can re-run it."""
    h, w, _ = rgb.shape
    gray = rgb.mean(axis=2)
    spread = (rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2)).astype(np.int16)
    black = float(np.mean(rgb.max(axis=2) < 24))
    extreme = float(np.mean((gray < 24) | (gray > 232)))
    info = {'w': w, 'h': h, 'black': round(black, 4)}
    best = (0.0, 1, None)
    if extreme > 0.5:
        for s in (1, 2, 3, 4):
            score, miss = checker_score(gray, s)
            if score > best[0]:
                best = (score, s, miss)
    info['checker'] = round(best[0], 5)
    info['checker_scale'] = best[1]
    if best[0] >= 0.995:
        miss = best[2]
        count = int(miss.sum())
        info['kind'] = 'checkerboard'
        info['anomaly_pixels'] = count
        if count:
            ys, xs = np.nonzero(miss)
            box = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
            info['anomaly_bbox'] = box
            if is_startup_indicator(box, w, h):
                # RetroBoot's startup indicator (ARCHITECTURE 4.4.1): the Happy Mac
                # (25 x 32 Mac pixels) where Mac OS will draw it, near the centre.
                info['indicator_bbox'] = box
                info['indicator_pixels'] = count
                info['anomaly_pixels'] = 0
                del info['anomaly_bbox']
        return info
    if black > 0.995:
        info['kind'] = 'black'
        return info
    if best[0] >= 0.6 and best[2] is not None:
        # Checkerboard background with something drawn over it: the classic panel
        # (or, before the guest, anything else drawn on top of the checkerboard).
        ys, xs = np.nonzero(best[2])
        info['kind'] = 'panel'
        info['overlay_bbox'] = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
        return info
    # Dominant color (quantised) for the Mac OS startup gray and similar flat scenes.
    q = (rgb[::4, ::4] // 16).reshape(-1, 3)
    keys = q[:, 0].astype(np.int32) * 256 + q[:, 1] * 16 + q[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    top = int(values[counts.argmax()])
    dom = float(counts.max() / counts.sum())
    dom_rgb = [((top >> 8) & 15) * 16 + 8, ((top >> 4) & 15) * 16 + 8, (top & 15) * 16 + 8]
    info['dominant'] = dom_rgb
    info['dominant_frac'] = round(dom, 4)
    # Edge density: text and logos produce many sharp horizontal transitions.
    dx = np.abs(np.diff(gray, axis=1))
    info['edges'] = round(float(np.mean(dx > 64)), 5)
    info['colorful'] = round(float(np.mean(spread > 40)), 4)
    neutral = max(dom_rgb) - min(dom_rgb) <= 16
    # Mac OS menu bar: a light band across the full width ending in a dark rule
    # (20 px per guest scale step). Titles (dark text) in the band mean the Finder
    # or an application is up; an empty band is the desktop still starting.
    dark_rows = np.mean(gray < 60, axis=1)
    bar = next((y for y in range(8, min(h, 90)) if dark_rows[y] > 0.9), None)
    menubar = bright = text = 0.0
    if bar is not None:
        band = gray[:bar]
        bright = float(np.mean(band > 200))
        text = float(np.mean(band < 80))
        menubar = bright
    info['menubar'] = round(menubar, 3)
    info['menubar_text'] = round(text, 3)
    if dom > 0.97 and neutral and 40 <= dom_rgb[0] <= 230:
        info['kind'] = 'flat-gray'
    elif dom > 0.97:
        info['kind'] = 'flat'
    elif bar is not None and black < 0.05 and bright > 0.75:
        info['kind'] = 'finder' if 0.015 <= text <= 0.25 else 'desktop-startup'
    else:
        info['kind'] = 'other'
    return info
