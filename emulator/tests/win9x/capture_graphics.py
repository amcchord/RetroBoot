#!/usr/bin/env python3
"""Boot a private, prepared Deluxe disk in snapshot mode and capture graphics.c."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import sys
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows"))
from qemu_harness import QemuSession


def filename(path):
    return str(path.resolve()).replace(",", ",,")


def guest(args):
    win98 = args.windows == "98"
    out = args.output
    q = QemuSession(args.disk, out)
    q.cmd = [str(args.qemu.resolve()), "-accel", "tcg,tb-size=512",
             "-M", "pc,acpi=on,vmport=off" if win98 else "pc,acpi=off",
             "-cpu", "pentium2" if win98 else "pentium", "-m", "128" if win98 else "64",
             "-L", str(args.support), "-bios", str(args.support / "bios-256k.bin")]
    if args.rom:
        q.cmd += ["-vga", "none", "-device", "ati-vga,id=rv,model=rv100,vgamem_mb=64,"
                  f"addr=2,romfile={filename(args.rom)}", "-trace", "ati_cp_packet3",
                  "-trace", "ati_3d_draw"]
    else:
        q.cmd += ["-vga", "std", "-global", "VGA.vgamem_mb=32"]
    q.cmd += ["-device", "rb-display,id=rbdisp,width=1024,height=768,trace=on",
              "-device", "voodoo2,id=v2,gl=off,addr=3",
              "-drive", f"file={filename(args.disk)},snapshot=on,format=raw,if=ide,index=0",
              "-drive", "if=ide,index=2,media=cdrom,id=cd0,readonly=on",
              "-boot", "order=cd", "-audiodev", "none,id=snd0"]
    if win98:
        q.cmd += ["-global", "PIIX4_PM.disable_s3=1", "-device", "ES1370,audiodev=snd0,addr=4",
                  "-usb", "-device", "usb-tablet", "-acpitable",
                  f"file={filename(args.support / 'acpi-rb-battery.aml')}"]
    else:
        q.cmd += ["-device", "sb16,audiodev=snd0", "-device", "adlib,audiodev=snd0"]
    q.cmd += ["-device", "rb-wheel", "-chardev", "null,id=power0",
              "-device", "rb-battery,chardev=power0", "-netdev", "user,id=net0,restrict=on",
              "-device", f"pcnet,netdev=net0,addr={5 if win98 else 4}", "-display", "none",
              "-qmp", f"unix:{filename(q.qmp_sock)},server=on,wait=off", "-no-reboot",
              "-rtc", "base=localtime", "-debugcon", f"file:{filename(out / 'dbg')}"]
    if args.seed:
        q.cmd += ["-qtest", f"unix:{filename(out / 'ctl')}", "-qtest-log", "/dev/null"]
    (out / "args.json").write_text(json.dumps(q.cmd, indent=2))
    return q


def seed_wait(q, stream):
    # A single diagnostic value, only on this process's emulated RV100.
    time.sleep(5)
    devices = q.qmp("query-pci")[0]["devices"]
    card = next(d for d in devices if d["qdev_id"] == "rv")
    bar = next(r for r in card["regions"] if r["bar"] == 2)
    address = bar["address"] + 0x7b0
    if (card["id"]["vendor"], card["id"]["device"]) != (0x1002, 0x5159) or (
            bar["type"] != "memory" or bar["address"] <= 0 or bar["size"] < 0x7b4):
        raise RuntimeError("No mapped RV100 MMIO BAR")
    for op, expected in [(f"readl {address:#x}", 0), (f"writel {address:#x} 8", None),
                         (f"readl {address:#x}", 8)]:
        stream.write((op + "\n").encode())
        reply = stream.readline().split()
        if reply[:1] != [b"OK"] or (expected is not None and int(reply[1], 0) != expected):
            raise RuntimeError((op, reply))


def capture(args):
    out = args.output
    out.mkdir(mode=0o700, exist_ok=False)
    q = guest(args)

    def shot(name):
        path = out / f"{name}.png"
        q.qmp("screendump", {"filename": str(path), "format": "png"})
        with Image.open(path) as image:
            return image.size

    with ExitStack() as stack:
        if args.seed:
            listener = stack.enter_context(socket.socket(socket.AF_UNIX))
            listener.bind(str(out / "ctl"))
            listener.listen(1)
            listener.settimeout(10)
        stack.enter_context(q)
        if args.seed:
            sock = stack.enter_context(listener.accept()[0])
            sock.settimeout(10)
            seed_wait(q, stack.enter_context(sock.makefile("rwb", buffering=0)))
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            log = (out / "dbg").read_text(encoding="latin-1")
            for frame in ("0", "1"):
                if f"frame {frame}\n" in log and not (out / f"triangle{frame}.png").exists():
                    time.sleep(0.25)
                    shot(f"triangle{frame}")
            if log.endswith("\nend\n"):
                break
            time.sleep(0.2)
        else:
            shot("timeout")
            raise TimeoutError("Probe did not finish")
        time.sleep(3)
        shot("desktop")
        for device, prop in [("v2", "gl-stats"), ("rv", "x-accel-stats")]:
            if device == "v2" or args.rom:
                value = q.qmp("qom-get", {"path": f"/machine/peripheral/{device}", "property": prop})
                (out / device).write_text(value + "\n")
        for width, height in [(800, 600), (1024, 768)]:
            name = f"{width}x{height}"
            q.qmp("qom-set", {"path": "/machine/peripheral/rbdisp",
                              "property": "host-resize-request", "value": name})
            for _ in range(15):
                time.sleep(1)
                if shot(name) == (width, height):
                    break
            else:
                raise TimeoutError(f"No visible resize to {name}")
            time.sleep(2)
            if shot(name) != (width, height):
                raise ValueError(f"Mode {name} did not persist")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("qemu", "support", "disk", "output"):
        parser.add_argument("--" + key, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--windows", choices=["95", "98"], required=True)
    parser.add_argument("--rom", type=Path, help="use the experimental RV100 with this private PC ROM")
    parser.add_argument("--seed", action="store_true", help="diagnostic RV100 initialization response")
    options = parser.parse_args()
    if options.seed and not options.rom:
        parser.error("--seed requires --rom")
    capture(options)
