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

    def run(self, command):
        self.key("ctrl", "esc")
        self.key("r")
        self.shot("run")
        self.q.send_text(command + "\n", 0.075)

    @contextmanager
    def windows(self):
        with self.q:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                log = (self.out / "dbg").read_text(encoding="latin-1")
                if "failed " in log:
                    raise ValueError(log)
                if log.endswith("\nend\n"):
                    if log != "begin ready\nend\n":
                        raise ValueError("Install the READY startup helper for game tests")
                    break
                time.sleep(0.3)
            else:
                self.shot("timeout")
                raise TimeoutError("Startup probe did not finish")
            time.sleep(4)
            self.wait_mode("desktop", (1024, 768))
            yield
            self.key("ctrl", "esc")
            self.key("u")
            time.sleep(1)
            self.shot("shutdown")
            self.key("ret")
            if self.q.wait_exit(45) != 0:
                raise RuntimeError("Guest did not shut down cleanly")
