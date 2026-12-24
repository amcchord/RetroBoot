"""Display policy (ARCHITECTURE 4.5): scale, pixel scale, guest geometry.

The same rules as the presenter (presenter/src/scale.c) and the image's
rb-bootdisplay, so the presenter's guest target, QEMU's ``-g`` and GRUB's
checkerboard agree.  Pure functions, no imports from the rest of hostd.

* ``suggested_scale``: the automatic scale, the largest s with W/s >= 720 and
  H/s >= 540 (minimum 1).
* ``display.pixel_scale`` s (1-4): every Mac pixel is an s x s block.  The Mac
  screen at s is (floor(W/s/8)*8, floor(H/s)); s is offered when that lies
  within the emulator's -g range, GUEST_MIN..GUEST_MAX.  An unavailable stored
  request falls back to the nearest available scale (smaller first).
* Fixed classic sizes (``display.guest_size``) are drawn at the pixel scale
  when they fit, otherwise at the largest integer that fits (``fit``
  scaling stays the only non-integer option).
* Portrait displays (a rotated panel, ``display.rotation``): the same rules
  on the display's side.  The automatic scale uses the long and short sides,
  so turning the display keeps it; the -g range is GUEST_PMIN..GUEST_PMAX
  (512 wide at least: the video driver's smallest live resize), and a
  classic size turns on its side when that is a valid portrait size
  (1024x768 -> 768x1024; 640x480 and 1152x870 stay).
* 68k Macs (``family`` "quadra800", GitHub issue #10): the smallest Mac
  screen is 512 x 384 (the Macintosh 12" RGB display's, as the LC and Color
  Classic have), offered as a fixed size and used as the minimum when deciding
  which pixel sizes a display offers, so 2x on a 1024 x 768 display gives
  512 x 384.  PowerPC, Mac OS X and Pippin keep 640 x 480; a stored 512 x 384
  is shown as 640 x 480 there (``resolved_guest_size``).  The presenter keeps
  its own 640 x 480 grid for the checkerboard and the panel (whose windows
  need it): ``presenter_pixel_scale`` hands it a 68k-only pixel size as
  "auto" with the concrete Mac screen, which it draws at the largest whole
  factor that fits -- the requested one.
"""
from __future__ import annotations

GUEST_MIN = (640, 480)
# 68k Macs (nubus-qfb): the Macintosh 12" RGB display's 512 x 384.
GUEST_MIN_68K = (512, 384)
M68K_FAMILIES = ("quadra800",)
SIZE_68K = "512x384"
# Largest Mac OS screen verified with the r3 package and the RetroBoot video
# driver (Mac OS 9.2 to the Finder at 3840x2160x32; the presenter has the same
# limits in scale.h).
GUEST_MAX = (3840, 2160)
GUEST_PMIN = (512, 640)
GUEST_PMAX = (2160, 3840)
# RBDISP9X ignores widths below 640. Keep the old limit unless the installer
# verified a larger timing and prepared the Windows desktop for it.
WINPC_MAX = (2560, 1600)
PIXEL_SCALES = (1, 2, 3, 4)

# Win16 uses its own restart-only choice. Never feed these modes to RBDISP9X.
WIN311_PROFILE = "win311"
WIN311_SIZES = (
    "auto", "640x480", "800x600", "1024x768", "1152x870", "1280x720", "1280x800",
    "1280x1024", "1360x768", "1440x900", "1600x900", "1600x1200", "1680x1050",
    "1920x1080", "1920x1200", "2560x1440", "2560x1600", "3200x1800", "3440x1440",
    "3840x2160", "768x1024", "1080x1920", "2160x3840",
)


# Tiger's Radeon driver may discard a small custom timing such as 960 x 540
# and start WindowServer at 848 x 480. Use common landscape modes within
# the G4's 32 MiB framebuffer budget and the G5's single-link timings.
_OSX_MODES = (
    (1920, 1200), (1920, 1080), (1600, 1200), (1680, 1050), (1600, 900),
    (1440, 900), (1280, 1024), (1280, 960), (1360, 768), (1280, 800),
    (1280, 720), (1024, 768), (800, 600), (640, 480),
)


def osx_auto_size(width: int, height: int) -> tuple[int, int]:
    """Prefer a native desktop, then an integer reduction (e.g. UHD to 1080p).

    Use the main output's actual scanout. A KVM may expose a different
    preferred EDID timing, and the RetroBoot panel has its own pixel grid.
    """
    if width <= 0 or height <= 0:
        return 1024, 768
    # 1366-wide panels have six columns beyond the nearest 8-pixel timing.
    for w, h in _OSX_MODES:
        scale = height // h
        if scale and h * scale == height and 0 <= width - w * scale < 8:
            return w, h
    # Match the aspect ratio first on other panels. Keep the original
    # proportions with margins when no matching timing is available.
    fits = [(w, h) for w, h in _OSX_MODES if w <= width and h <= height]
    return min(fits, key=lambda size: abs(size[0] / size[1] - width / height), default=GUEST_MIN)


def osx_target(machine, display: dict | None, settings: dict) -> tuple[int, int] | None:
    """Only automatic OS X screens override the classic pixel-size policy."""
    if (not getattr(machine, "osx", False)
            or settings.get("display.guest_size", "auto") != "auto"
            or settings.get("display.pixel_scale", "auto") != "auto"):
        return None
    mode = (display or {}).get("mode")
    if not mode:
        return 1024, 768
    return osx_auto_size(int(mode[0]), int(mode[1]))


def win311_geometry(display: dict | None, choice: str, pixel_scale="auto") -> tuple[int, int]:
    """A fixed desktop is independent of the monitor, even after rotation."""
    if choice not in WIN311_SIZES:
        return GUEST_MIN
    if choice != "auto":
        w, h = choice.split("x")
        return int(w), int(h)
    mode = (display or {}).get("mode")
    if not mode:
        return 800, 600
    w, h = int(mode[0]), int(mode[1])
    # The Win16 driver reads the mailbox only once. Keep the requested pixel
    # grid, DISPI's eight-pixel pitch and the driver's orientation limits.
    scale = effective_scale(w, h, pixel_scale, WIN311_PROFILE)
    scale = max(scale, (max(w, h) + 3839) // 3840, (min(w, h) + 2159) // 2160)
    return auto_guest_size(w, h, scale, WIN311_PROFILE)


def portrait(width: int, height: int) -> bool:
    return height > width


def is_68k(family: str | None) -> bool:
    return family in M68K_FAMILIES


def guest_limits(width: int, height: int, family: str | None = None) -> tuple[tuple[int, int], tuple[int, int]]:
    """(min, max) Mac screen for a display of this orientation (and startup Mac family)."""
    if family == WIN311_PROFILE:
        return ((640, 640), GUEST_PMAX) if portrait(width, height) else (GUEST_MIN, GUEST_MAX)
    if family == "winpc":
        return ((640, 640), WINPC_MAX[::-1]) if portrait(width, height) else (GUEST_MIN, WINPC_MAX)
    if portrait(width, height):
        return GUEST_PMIN, GUEST_PMAX
    return (GUEST_MIN_68K if is_68k(family) else GUEST_MIN), GUEST_MAX


def resolved_guest_size(guest_size: str | None, family: str | None = None) -> str:
    """display.guest_size for this startup Mac: 512 x 384 is a 68k size; any other
    Mac shows its nearest size, 640 x 480."""
    gs = guest_size or "auto"
    return "640x480" if gs == SIZE_68K and not is_68k(family) else gs


def suggested_scale(width: int, height: int) -> int:
    long, short = max(width, height), min(width, height)
    s = 1
    while long // (s + 1) >= 720 and short // (s + 1) >= 540:
        s += 1
    return s


def scaled_guest_size(width: int, height: int, s: int, *, panel_modes=()) -> tuple[int, int]:
    s = max(1, int(s))
    if (width // s, height // s) in panel_modes:
        return width // s, height // s
    return (width // s // 8) * 8, height // s


def clamp_guest(gw: int, gh: int, limits: tuple = (GUEST_MIN, GUEST_MAX)) -> tuple[int, int]:
    lo, hi = limits
    return (max(lo[0], min(hi[0], gw)), max(lo[1], min(hi[1], gh)))


def pixel_scale_valid(width: int, height: int, s: int, family: str | None = None, *,
                      panel_modes: tuple[tuple[int, int], ...] = ()) -> bool:
    if s not in PIXEL_SCALES:
        return False
    gw, gh = scaled_guest_size(width, height, s, panel_modes=panel_modes)
    if family == "winpc" and (gw, gh) in panel_modes:
        return True
    lo, hi = guest_limits(width, height, family)
    return lo[0] <= gw <= hi[0] and lo[1] <= gh <= hi[1]


def requested_scale(value) -> int:
    """Setting value ("auto", "1".."4" or an int) -> 0 (auto) or 1..4."""
    if value in (None, "auto", 0):
        return 0
    try:
        s = int(value)
    except (TypeError, ValueError):
        return 0
    return s if s in PIXEL_SCALES else 0


def effective_scale(width: int, height: int, pixel_scale="auto", family: str | None = None, *,
                    panel_modes: tuple[tuple[int, int], ...] = ()) -> int:
    req = requested_scale(pixel_scale)
    if not req:
        req = suggested_scale(width, height)
        if family not in ("winpc", WIN311_PROFILE) or req > PIXEL_SCALES[-1]:
            return req
    for s in list(range(req, 0, -1)) + list(range(req + 1, PIXEL_SCALES[-1] + 1)):
        if pixel_scale_valid(width, height, s, family, panel_modes=panel_modes):
            return s
    return suggested_scale(width, height)


def auto_guest_size(width: int, height: int, s: int, family: str | None = None, *,
                    panel_modes: tuple[tuple[int, int], ...] = ()) -> tuple[int, int]:
    target = scaled_guest_size(width, height, s, panel_modes=panel_modes)
    if family == "winpc" and target in panel_modes:
        return target
    return clamp_guest(*target, guest_limits(width, height, family))


def presenter_pixel_scale(width: int, height: int, pixel_scale="auto", family: str | None = None):
    """display_config ``pixel_scale`` for the presenter, whose grid (checkerboard, panel)
    keeps 640 x 480 at least: a pixel size only a 68k Mac can use there (2x on
    1024 x 768) goes as "auto" -- with the Mac screen as a fixed size (``guest_geometry``),
    which the presenter draws at the largest whole factor that fits, the requested one."""
    req = requested_scale(pixel_scale)
    if not req or not is_68k(family):
        return pixel_scale
    s = effective_scale(width, height, pixel_scale, family)
    return pixel_scale if pixel_scale_valid(width, height, s) else "auto"


def oriented_size(width: int, height: int, gw: int, gh: int, family: str | None = None) -> tuple[int, int]:
    """A configured classic size on a display of this orientation: on its side on
    a portrait display when that is a valid portrait size (presenter
    rb_guest_size_for)."""
    min_w = 640 if family == "winpc" else GUEST_PMIN[0]
    if portrait(width, height) and gw > gh and gh % 8 == 0 and gh >= min_w and gw >= GUEST_PMIN[1]:
        return gh, gw
    return gw, gh


def needed_display(width: int, height: int, s: int, family: str | None = None) -> tuple[int, int]:
    """The smallest display (this orientation) that offers pixel size s: the Mac
    screen at s, (floor(W/s/8)*8, floor(H/s)), reaches the minimum exactly there."""
    lo, _hi = guest_limits(width, height, family)
    return lo[0] * s, lo[1] * s


def unavailable_reason(width: int, height: int, s: int, family: str | None = None, *,
                       panel_modes: tuple[tuple[int, int], ...] = ()) -> str | None:
    """Why pixel size s isn't offered on a width x height display, or None."""
    gw, gh = scaled_guest_size(width, height, s, panel_modes=panel_modes)
    lo, hi = guest_limits(width, height, family)
    if family == "winpc" and (gw, gh) in panel_modes:
        return None
    if gw < lo[0] or gh < lo[1]:
        nw, nh = needed_display(width, height, s, family)
        return f"{s}× needs a display of at least {nw} × {nh}; this display is {width} × {height}."
    if gw > hi[0] or gh > hi[1]:
        if family in ("winpc", WIN311_PROFILE):
            return f"{s}× would exceed the Windows desktop limit of {hi[0]} × {hi[1]}."
        return (f"{s}× would make the Mac screen {gw} × {gh}; RetroBoot supports up to "
                f"{hi[0]} × {hi[1]}.")
    return None


def pixel_scale_choices(width: int, height: int, family: str | None = None, *,
                        panel_modes: tuple[tuple[int, int], ...] = ()) -> list[dict]:
    """Every numeric pixel scale for a display: Mac screen size, availability."""
    out = []
    for s in PIXEL_SCALES:
        gw, gh = scaled_guest_size(width, height, s, panel_modes=panel_modes)
        reason = unavailable_reason(width, height, s, family, panel_modes=panel_modes)
        out.append({"scale": s, "size": [gw, gh], "available": reason is None, "reason": reason})
    return out


def integer_factor(width: int, height: int, gw: int, gh: int, pixel_scale="auto", scale: int | None = None,
                   family: str | None = None) -> int:
    """The factor a guest of gw x gh is drawn at with integer scaling: the
    pixel scale when it fits, else (and for auto) the largest that fits; 0
    when even 1x does not fit (the presenter then fits it smoothly)."""
    k = min(width // gw, height // gh) if gw and gh else 0
    if requested_scale(pixel_scale) and k > 0:
        s = scale or effective_scale(width, height, pixel_scale, family)
        k = min(k, s)
    return k


def guest_geometry(display: dict | None, guest_size: str, pixel_scale="auto",
                   family: str | None = None, *,
                   panel_modes: tuple[tuple[int, int], ...] = ()) -> tuple[int, int]:
    """Boot framebuffer size for ``-g``: the presenter's guest target for this
    display and these settings (presenter/src/scale.c rb_auto_guest_size with
    rb_effective_scale), so the guest starts at its final size.  ``family`` is the
    startup Mac's (68k Macs: 512 x 384 and the pixel sizes it allows)."""
    mode = display.get("mode") if display else None
    guest_size = resolved_guest_size(guest_size, family)
    if guest_size and guest_size != "auto":
        gw, gh = (int(v) for v in guest_size.split("x"))
        if mode:
            gw, gh = oriented_size(int(mode[0]), int(mode[1]), gw, gh, family)
        # Stale fixed sizes must also respect the Windows driver limits.
        if family != "winpc" or clamp_guest(gw, gh, guest_limits(gw, gh, family)) == (gw, gh):
            return gw, gh
    if not mode:
        return 1024, 768
    w, h = int(mode[0]), int(mode[1])
    scale = effective_scale(w, h, pixel_scale, family, panel_modes=panel_modes)
    return auto_guest_size(w, h, scale, family, panel_modes=panel_modes)


def presenter_guest_size(display: dict | None, guest_size: str, pixel_scale="auto",
                         family: str | None = None) -> tuple[int, int] | None:
    """display_config ``guest_size`` for the presenter: the fixed size (512 x 384 shown as
    640 x 480 on a PowerPC Mac); a 68k Mac at a pixel size only it can use (see
    ``presenter_pixel_scale``) gets its concrete Mac screen; else None (the
    presenter's automatic size)."""
    gs = resolved_guest_size(guest_size, family)
    if gs != "auto":
        gw, gh = (int(v) for v in gs.split("x"))
        return gw, gh
    mode = display.get("mode") if display else None
    if mode and presenter_pixel_scale(int(mode[0]), int(mode[1]), pixel_scale, family) != pixel_scale:
        return guest_geometry(display, "auto", pixel_scale, family)
    return None


def secondary_output(display: dict | None) -> dict | None:
    """The first secondary connector is paired with the second video card."""
    return next((o for o in ((display or {}).get("outputs") or []) if o.get("role") in ("mirror", "extended")), None)


def supports_extension(machine) -> bool:
    return (getattr(machine, "family", None) == "quadra800"
            and getattr(machine, "meta", {}).get("os_version") in ("7.5.5", "8.1"))


def extended_size(machine, settings: dict, display: dict | None) -> tuple[int, int] | None:
    """Only start two cards with a known driver, listener and two active outputs.

    A saved preference is harmless when undocked. Never create a hidden screen
    at startup or treat a 3D accelerator as another desktop.
    """
    if settings.get("display.desktop") != "extend" or not supports_extension(machine):
        return None
    if not display or not display.get("second_socket"):
        return None
    second = secondary_output(display)
    if not second or not second.get("on") or not any(
            o.get("role") == "primary" and o.get("on") for o in display["outputs"]):
        return None
    return guest_geometry(second, settings.get("display.second_size", "800x600"), family="quadra800")
