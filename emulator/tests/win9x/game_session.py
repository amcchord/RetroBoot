"""Shared display and input steps for disposable Win9x game captures."""
from contextlib import contextmanager
import time

from PIL import Image

from capture_graphics import guest


class GameSession:
    def __init__(self, args):
        self.out = args.output
        self.out.mkdir(mode=0o700, exist_ok=False)
        self.q = guest(args, trace=False)
        self.displays = {"v2": "gl-stats"}
        if args.rom:
            self.displays["rv"] = "x-accel-stats"

    def device_stats(self, name):
        """Record raw emulated device counters, independent of screen captures."""
        stats = {}
        for dev, prop in self.displays.items():
            raw = self.q.qmp("qom-get", {"path": f"/machine/peripheral/{dev}",
                                         "property": prop})
            (self.out / f"{name}-{dev}").write_text(raw + "\n")
            stats[dev] = raw
        return stats

    def shot(self, name):
        path = self.out / f"{name}.png"
        self.q.qmp("screendump", {"filename": str(path), "format": "png"})
        with Image.open(path) as image:
            return image.convert("RGB")

    def key(self, *keys):
        self.q.send_key(list(keys))
        time.sleep(1)

    def wait_mode(self, name, size):
        for _ in range(45):
            time.sleep(1)
            if self.shot(name).size == size:
                return
        raise TimeoutError(f"{name} did not reach {size}")

    def wait_desktop(self, name, size, *, require_start=False):
        # The CRTC can report the requested size before Windows repaints
        # the screen. Keep the first matching image for transition review.
        first = True
        visible = False
        for _ in range(45):
            time.sleep(1)
            image = self.shot(name)
            if first and image.size == size:
                image.save(self.out / f"{name}-first.png")
                first = False
            if image.size != size or image.getcolors(2) is not None:
                visible = False
                continue
            # The prepared 95/98 images keep Start at bottom left. Win98
            # can paint a DOS caption and frame over a black desktop long
            # before the shell returns. Don't send Ctrl+Esc in that state.
            if require_start:
                button = image.crop((4, size[1] - 20, 56, size[1] - 5))
                if button.getcolors(2) is not None:
                    visible = False
                    continue
            if visible:
                return image
            visible = True
        raise TimeoutError(f"{name} did not show two consecutive desktop images at {size}")

    def run(self, command):
        self.key("ctrl", "esc")
        self.key("r")
        self.shot("run")
        self.q.send_text(command + "\n", 0.075)

    @contextmanager
    def desktop(self):
        """Start a disposable snapshot. Some game probes end inside the game."""
        with self.q:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                log = (self.out / "dbg").read_text(encoding="latin-1")
                if "failed " in log:
                    raise ValueError(log)
                # Windows starts the optional Radeon diagnostic and READY
                # independently. Accept one complete startup notification
                # in either order, preserving every other record.
                records = log.splitlines(keepends=True)
                if "VGA ready\n" in records:
                    records.remove("VGA ready\n")
                if records and records[-1] == "end\n":
                    if records != ["begin ready\n", "end\n"]:
                        raise ValueError("Install the READY startup helper for game tests")
                    break
                time.sleep(0.3)
            else:
                self.shot("timeout")
                raise TimeoutError("Startup probe did not finish")
            time.sleep(4)
            self.wait_mode("desktop", (1024, 768))
            yield

    @contextmanager
    def windows(self):
        with self.desktop():
            yield
            self.key("ctrl", "esc")
            self.key("u")
            time.sleep(1)
            self.shot("shutdown")
            self.key("ret")
            if self.q.wait_exit(45) != 0:
                raise RuntimeError("Guest did not shut down cleanly")
