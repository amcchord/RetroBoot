#!/usr/bin/env python3
"""Capture a Win9x graphics probe on a private Deluxe disk in snapshot mode."""
import argparse
import json
import re
from pathlib import Path
import sys
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows"))
from qemu_harness import QemuSession


def filename(path):
    return str(path.resolve()).replace(",", ",,")


def display_counters(args):
    counters = {}
    if getattr(args, "voodoo", True):
        counters["v2"] = "gl-stats"
    if args.rom:
        counters["rv"] = "x-accel-stats"
    return counters


def guest(args, trace=True):
    win98 = args.windows == "98"
    kvm = getattr(args, "kvm", False)
    if kvm and not win98:
        raise ValueError("The KVM probe requires a prepared Windows 98 SE disk")
    timer = getattr(args, "kvm_timer", None)
    if timer and (not kvm or timer not in ("split", "deferred")):
        raise ValueError("Use --kvm with the split or deferred timer")
    cpu = "pentium2" if win98 else "pentium"
    if win98 and getattr(args, "irq_poll", False):
        cpu += ",x-rb-irq-poll=on"
    if kvm:
        cpu += ",vendor=GenuineIntel"
    gl = "on" if getattr(args, "voodoo_gl", False) else "off"
    # Match the release launcher when exercising the hardware Voodoo path.
    fifo = ",x-ordered-fifo=on" if kvm and gl == "on" else ""
    out = args.output
    q = QemuSession(args.disk, out)
    accel = ["-accel", "kvm" if kvm else "tcg,tb-size=512"]
    if timer:
        accel[1] = "kvm,kernel-irqchip=split"
        if timer == "deferred":
            accel += ["-global", "isa-i8259.x-rb-defer-ticks=on"]
    q.cmd = [str(args.qemu.resolve()), *accel,
             "-M", "pc,acpi=on,vmport=off" if win98 else "pc,acpi=off",
             "-cpu", cpu, "-m", "128" if win98 else "64",
             "-L", str(args.support), "-bios", str(args.support / "bios-256k.bin")]
    if args.rom:
        q.cmd += ["-vga", "none,retrace=precise", "-device", "ati-vga,id=rv,model=rv100,vgamem_mb=64,"
                  f"xres=2560,yres=1600,xmax=2560,ymax=2560,addr=2,romfile={filename(args.rom)}"]
        if trace:
            q.cmd += ["-trace", "ati_cp_packet3", "-trace", "ati_3d_draw"]
    else:
        q.cmd += ["-vga", "std", "-global", "VGA.vgamem_mb=32"]
    cdrom = "if=ide,index=2,media=cdrom,id=cd0,readonly=on"
    if getattr(args, "cd", None):
        cdrom += f",format=raw,file={filename(args.cd)}"
    q.cmd += ["-device", "rb-display,id=rbdisp,width=1024,height=768,trace=on"]
    if getattr(args, "voodoo", True):
        q.cmd += ["-device", f"voodoo2,id=v2,gl={gl},addr=3{fifo}"]
    q.cmd += ["-drive", f"file={filename(args.disk)},snapshot=on,format=raw,if=ide,index=0",
              "-drive", cdrom,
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
    (out / "args.json").write_text(json.dumps(q.cmd, indent=2))
    return q


def capture(args):
    out = args.output
    out.mkdir(mode=0o700, exist_ok=False)
    q = guest(args)

    def shot(name):
        path = out / f"{name}.png"
        q.qmp("screendump", {"filename": str(path), "format": "png"})
        with Image.open(path) as image:
            return image.size

    with q:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            log = (out / "dbg").read_text(encoding="latin-1")
            for frame in ("0", "1"):
                if f"frame {frame}\n" in log and not (out / f"triangle{frame}.png").exists():
                    time.sleep(0.25)
                    shot(f"triangle{frame}")
            for view in re.findall(r"^view ([a-z0-9-]{1,32})\n", log, re.MULTILINE):
                if not (out / f"{view}.png").exists():
                    time.sleep(0.25)
                    shot(view)
            if "failed " in log:
                shot("failure")
                raise RuntimeError(log)
            if log.endswith("\nend\n"):
                break
            time.sleep(0.2)
        else:
            shot("timeout")
            raise TimeoutError("Probe did not finish")
        time.sleep(3)
        shot("desktop")
        for device, prop in display_counters(args).items():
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


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    for key in ("qemu", "support", "disk", "output"):
        parser.add_argument("--" + key, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--windows", choices=["95", "98"], required=True)
    parser.add_argument("--kvm", action="store_true",
                        help="use KVM on a prepared Windows 98 SE image (default TCG)")
    parser.add_argument("--kvm-timer", choices=("split", "deferred"),
                        help="test the userspace PIC with or without a bounded IRQ0 queue")
    parser.add_argument("--rom", type=Path, help="use the experimental RV100 with this private PC ROM")
    return parser


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--no-voodoo", action="store_false", dest="voodoo",
                        help="Probe only the primary adapter (Radeon with --rom, otherwise standard VGA)")
    capture(parser.parse_args())
