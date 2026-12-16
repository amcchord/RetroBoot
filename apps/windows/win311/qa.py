"""Run from a private directory with the RB x86 package in qemu/ and RBPROBE.EXE."""

import argparse
import json
import subprocess as sp
import sys
import time
from pathlib import Path

from build import Fat
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qemu_harness import QemuSession


def trial(disk, out, size, install=True, legacy=False):
    out.mkdir(parents=True)
    if install:
        fat = Fat(disk)
        ini = fat.read("WINDOWS/WIN.INI")
        if b"\nrun=\r" not in ini:
            raise ValueError("Expected a free WIN.INI run entry")
        fat.write("WINDOWS/WIN.INI", ini.replace(b"\nrun=\r", b"\nrun=rbprobe.exe\r", 1))
        fat.write("WINDOWS/RBPROBE.EXE", Path("RBPROBE.EXE").read_bytes())
    debug = out / "debug"
    ext = [
        "-device",
        "adlib,audiodev=snd0",
        "-device",
        "rb-battery",
        "-debugcon",
        "file:" + str(debug),
    ]
    if not legacy:
        ext += [
            "-device",
            "rb-display,id=rbdisp,width={},height={},trace=on".format(*size),
            "-global",
            "VGA.vgamem_mb=32",
        ]
    wav = out / "audio.wav"
    with QemuSession(
        disk,
        out,
        qemu_bin="qemu/bin/qemu-system-i386",
        accel="tcg",
        cpu="486",
        ram_mb=16,
        vga="cirrus" if legacy else "std",
        no_acpi=True,
        rom_dir=Path("qemu/share/qemu").resolve(),
        wav_out=wav,
        extra_args=ext,
    ) as q:

        def events():
            return debug.read_text(errors="ignore").splitlines()

        def grab(name):
            ppm = out / "tmp.ppm"
            q.qmp("screendump", {"filename": str(ppm)})
            im = Image.open(ppm)
            im.save(out / (name + ".png"), compress_level=1)
            ppm.unlink()
            return im

        start = time.monotonic()
        while not any(l.startswith("RB ") for l in events()):
            if time.monotonic() - start > 75:
                grab("timeout")
                raise RuntimeError("No probe output")
            time.sleep(0.4)
        time.sleep(1)
        im = grab("draw")
        w, h = im.size
        pixel = im.getpixel((w - 8, h - 8))
        for x, y in [(32, 32), (w - 32, h - 32), (w // 2, h // 2)]:
            q.mouse_click(round(x * 32767 / (w - 1)), round(y * 32767 / (h - 1)))
            time.sleep(0.25)
        q.send_key(["x"])
        time.sleep(2)
        grab("desktop")

        q.send_key(["alt", "f4"])
        time.sleep(1)
        q.send_key(["ret"])
        status = q.wait_exit(18)
    # This package exits through the guest's APM power-off path without
    # seeking back to set the WAV length. Inspect complete PCM frames.
    data = wav.read_bytes()
    assert data[:4] == b"RIFF" and data[8:16] == b"WAVEfmt " and data[36:40] == b"data"
    samples = memoryview(data)[44:].cast("h")
    lines = events()
    metrics = next(list(map(int, l.split()[1:])) for l in lines if l.startswith("RB "))
    clicks = [list(map(int, l.split()[1:])) for l in lines if l.startswith("CLICK ")]
    report = {
        "metrics": metrics,
        "frame": [w, h],
        "red": pixel,
        "clicks": clicks,
        "key": "KEY X" in lines,
        "exit": status,
        "audio_range": max(samples) - min(samples),
    }
    print(out, report, flush=True)
    (out / "result.json").write_text(json.dumps(report))
    assert report["audio_range"] > 0
    assert status == 0 and report["key"] and metrics[:6] == [w, h, 8, 96, 16, 255]
    assert tuple(pixel) == (255, 0, 0) and (w, h) == size
    assert len(clicks) == 3
    for xy, expected in zip(clicks, [(32, 32), (w - 32, h - 32), (w // 2, h // 2)]):
        assert all(abs(a - b) <= 1 for a, b in zip(xy, expected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("sizes", nargs="+")
    args = parser.parse_args()
    src, root, sizes = args.src, args.root, args.sizes
    config = json.loads((src / "config.json").read_text())
    if config.get("guestOS") != "win311":
        parser.error("Expected Windows 3.11")
    legacy = config.get("win311Display") != "rb-vbe-1"
    root.mkdir(mode=0o700)
    disk = root / "trial.img"
    sp.run(["cp", "--sparse=always", Path(src) / "disk.img", disk], check=True)
    disk.chmod(0o600)
    for i, s in enumerate(sizes):
        trial(disk, root / (str(i) + "-" + s), tuple(map(int, s.split("x"))), i == 0, legacy)
    disk.unlink()
