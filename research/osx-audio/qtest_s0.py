#!/usr/bin/env python3
"""Check the native audio driver's masked S0 -> conditional STOP contract.

Uses synthetic descriptors, no guest OS. The existing default must continue
ignoring software flags; only explicitly enabled Screamer channels may opt in.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "emulator/tools"))
from qtest_screamer import QMP, QTest, cmd  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--share", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    args.run.mkdir(parents=True, exist_ok=False)
    argv = [str(args.qemu), "-M", "mac99,via=pmu,usb=off,audiodev=snd0",
            "-cpu", "7400", "-m", "128", "-display", "none", "-nic", "none",
            "-audiodev", "none,id=snd0", "-L", str(args.share),
            "-bios", str(args.share / "openbios-ppc-osx"), "-global", "VGA.romfile=",
            "-qmp", f"unix:{args.run}/qmp.sock,server=on,wait=off",
            "-qtest", f"unix:{args.run}/qtest.sock,server=on,wait=off"]
    if not args.legacy:
        argv += ["-global", "screamer.osx-codec=on", "-global", "screamer.dma-lead-us=0"]
    result = {"origin": "synthetic-qtest", "guest_os_run": False,
              "binary_sha256": hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              "legacy": args.legacy, "checks": [], "argv": argv}

    def check(name, ok, **values):
        result["checks"].append({"name": name, "ok": bool(ok), **values})

    proc = subprocess.Popen(argv, stdout=(args.run / "stdout.log").open("w"),
                            stderr=(args.run / "stderr.log").open("w"))
    qmp = None
    try:
        qmp = QMP(args.run / "qmp.sock")
        for _ in range(100):
            tree = qmp.call("human-monitor-command", **{"command-line": "info mtree -f"})
            match = re.search(r"([0-9a-f]{8,16})-[0-9a-f]{8,16} \(prio [-0-9]+, i/o\): dbdma\b", tree)
            if match:
                break
            time.sleep(.1)
        else:
            raise RuntimeError("OpenBIOS did not map DBDMA")
        base = int(match[1], 16)
        qmp.call("stop")
        test = QTest(args.run / "qtest.sock")

        def read32(address):
            return struct.unpack("<I", test.read(address, 4))[0]

        other = base + (8 << 7)
        test.writel_le(other, 0x000f000f)
        check("non-audio channel keeps original software-flag behavior", read32(other+4) & 0xf == 0)
        for channel, op in [(0x10, 0), (0x12, 2)]:
            reg = base + (channel << 7)
            test.writel_le(reg, 0x00030003)
            flags = read32(reg+4) & 0xf
            if args.legacy:
                check(f"default channel{channel:x} ignores software flags", flags == 0)
                continue
            check(f"audio channel{channel:x} accepts masked S0/S1", flags == 3, flags=flags)
            test.writel_le(reg, 0x00010000)
            check(f"audio channel{channel:x} clear preserves adjacent S1", read32(reg+4) & 0xf == 2)
            test.writel_le(reg, 0x00f000f0)
            check(f"audio channel{channel:x} does not expose writable device bits4..7", read32(reg+4) & 0xf0 == 0)
            test.writel_le(reg, 0x000f0000)
            program = 0x02000000 + (channel-0x10)*0x100
            data = 0x02100000
            # A transfer branches to STOP on S0; otherwise NOP loops to it.
            code = cmd(op, 0, 4096, data, dep=program+32, b=1)
            code += cmd(6, 0, 0, 0, dep=program, b=3) + cmd(7, 0, 0, 0)
            test.write(data, b"\x55"*4096)
            test.write(program, code)
            test.writel_le(reg+0x14, 0x00010001)  # S0 branch-select.
            test.writel_le(reg+0x0c, program)
            test.writel_le(reg, 0x80008000)
            time.sleep(.02)
            check(f"audio channel{channel:x} starts real pending DMA", read32(reg+4) & 0x400)
            test.writel_le(reg, 0x00010001)
            qmp.call("cont"); time.sleep(.15); qmp.call("stop")
            active, pointer = read32(reg+4) & 0x400, read32(reg+0x0c)
            check(f"audio channel{channel:x} S0 completes conditional STOP", not active and pointer == program+32,
                  active=bool(active), pointer=pointer)
            test.writel_le(reg, 0x80000000)
    except Exception as error:
        check("test completed without error", False, error=f"{type(error).__name__}: {error}")
    finally:
        if qmp:
            try:
                qmp.call("quit")
            except (OSError, ValueError):
                pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait(timeout=5)
    result["pass"] = bool(result["checks"]) and all(row["ok"] for row in result["checks"])
    (args.run / "result.json").write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps(result, indent=2))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
