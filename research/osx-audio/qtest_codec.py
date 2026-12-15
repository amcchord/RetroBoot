#!/usr/bin/env python3
"""Exercise codec boundaries using synthetic DBDMA programs, without guest OS code.

The normal device must retain its original 16KiB instantaneous fallback. The
opt-in device must pace input/output, cancel stopped work, and keep a writable
frame-counter origin independent from the running codec timeline.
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
        base = {}
        for _ in range(100):
            tree = qmp.call("human-monitor-command", **{"command-line": "info mtree -f"})
            for name in ("screamer", "dbdma"):
                match = re.search(r"([0-9a-f]{8,16})-[0-9a-f]{8,16} \(prio [-0-9]+, i/o\): " + name + r"\b", tree)
                if match:
                    base[name] = int(match[1], 16)
            if len(base) == 2:
                break
            time.sleep(.1)
        if len(base) != 2:
            raise RuntimeError("OpenBIOS did not map codec/DBDMA")
        qmp.call("stop")
        test = QTest(args.run / "qtest.sock")
        tx = base["dbdma"] + (0x10 << 7)
        rx = base["dbdma"] + (0x12 << 7)
        frame = base["screamer"] + 0x50
        program, flag, data = 0x02000000, 0x02010000, 0x02100000

        def read32(address):
            return struct.unpack("<I", test.read(address, 4))[0]

        def start(channel, address, code):
            test.writel_le(channel, 0x80000000)  # Clear RUN/cancel old transfer.
            test.write(address, code)
            test.writel_le(channel + 0x0c, address)
            test.writel_le(channel, 0x80008000)
            time.sleep(.02)  # Allow the BH to start; the virtual clock stays stopped.

        def transfer(op, length, target, marker=0x1234):
            return cmd(op, 0, length, target) + cmd(4, 6, 4, flag, dep=marker) + cmd(7, 0, 0, 0)

        test.write(data, bytes(range(256)) * 160)
        test.write(flag, b"\xff" * 4)
        if args.legacy:
            # Exactly four4KiB buffers fit the original staging queue. A fifth
            # must defer while the virtual clock/audio callback is stopped.
            code = b"".join(cmd(0, 0, 4096, data + i*4096) for i in range(4))
            code += cmd(4, 6, 4, flag, dep=1) + cmd(0, 0, 4096, data)
            code += cmd(4, 6, 4, flag, dep=2) + cmd(7, 0, 0, 0)
            start(tx, program, code)
            value = read32(flag)
            check("default fallback retains16KiB queue", value == 1, marker=value)
            test.writel_le(frame, 0x12345678)
            check("fallback ignores originally unsupported frame-counter writes",
                  read32(frame) == 0)
        else:
            start(rx, program, transfer(2, 4096, data))
            check("input remains ACTIVE while waiting for codec time",
                  read32(rx+4) & 0x400)
            check("input does not complete with virtual clock paused", read32(flag) == 0xffffffff)
            # Abort pending input, then launch a new descriptor and confirm it
            # really writes silence/completes; ACTIVE alone is insufficient.
            test.write(data+8192, b"\xaa" * 4096)
            start(rx, program+0x100, transfer(2, 4096, data+8192))
            qmp.call("cont"); time.sleep(.1); qmp.call("stop")
            check("input STOP/restart completes new descriptor", read32(flag) == 0x1234)
            check("input completion writes actual silent samples", test.read(data+8192, 4096) == b"\0"*4096)
            test.writel_le(rx, 0x80000000)

            test.write(flag, b"\xff" * 4)
            start(tx, program+0x200, transfer(0, 40960, data, 0x5678))
            qmp.call("cont"); time.sleep(.02); qmp.call("stop")
            test.writel_le(frame, 0xfffffff0)
            at_write = read32(frame)
            qmp.call("cont"); time.sleep(.02); qmp.call("stop")
            after = read32(frame)
            delta = (after-at_write) & 0xffffffff
            check("active frame write sets its exact new origin", at_write == 0xfffffff0, actual=at_write)
            check("counter advances after active write without moving DMA schedule",
                  100 <= delta <= 3000, elapsed_frames=delta)
            check("counter wraps in unsigned32 space", after < at_write, actual=after)
            before = read32(frame); time.sleep(.03)
            check("paused virtual clock freezes frame position", read32(frame) == before)

            test.write(flag, b"\xff" * 4)
            start(tx, program+0x300, transfer(0, 4096, data, 0x6789))
            test.writel_le(tx, 0x40004000)  # PAUSE must not finish/branch early.
            check("PAUSE cancels work without publishing future completion", read32(flag) == 0xffffffff)
            test.writel_le(tx, 0xc0000000)
            start(tx, program+0x400, transfer(0, 4096, data, 0x789a))
            qmp.call("cont")
            deadline = time.monotonic() + 1
            while read32(flag) != 0x789a and time.monotonic() < deadline:
                time.sleep(.005)
            qmp.call("stop")
            check("output restarts after canceled PAUSE", read32(flag) == 0x789a)

            # Reset with both directions pending. Neither old timer may write
            # a future completion, and the next input must not remain busy.
            test.write(flag+4, b"\xff" * 8)
            test.write(data+65536, b"\xaa" * 4096)
            code = cmd(0, 0, 4096, data) + cmd(4, 6, 4, flag+4, dep=1) + cmd(7, 0, 0, 0)
            start(tx, program+0x500, code)
            code = cmd(2, 0, 4096, data+65536) + cmd(4, 6, 4, flag+8, dep=1) + cmd(7, 0, 0, 0)
            start(rx, program+0x600, code)
            qmp.call("system_reset")
            qmp.call("cont"); time.sleep(.5); qmp.call("stop")
            check("reset cancels both pending completion timers", test.read(flag+4, 8) == b"\xff"*8)
            check("reset cancels pending input memory writes", test.read(data+65536, 4096) == b"\xaa"*4096)
            # Firmware may reinitialize PCI BARs after reset. A zero read from
            # an old, unmapped address must not masquerade as a reset counter.
            reset_observations = []
            result["reset_mapping_observations"] = reset_observations
            for _ in range(100):
                tree = qmp.call("human-monitor-command", **{"command-line": "info mtree -f"})
                reset_base = {}
                for name in ("screamer", "dbdma"):
                    match = re.search(r"([0-9a-f]{8,16})-[0-9a-f]{8,16} \(prio [-0-9]+, i/o\): " + name + r"\b", tree)
                    if match:
                        reset_base[name] = int(match[1], 16)
                reset_observations.append(reset_base)
                if len(reset_base) == 2:
                    break
                # A stopped firmware cannot finish reinitializing its PCI BAR.
                qmp.call("cont"); time.sleep(.1); qmp.call("stop")
            else:
                raise RuntimeError("OpenBIOS did not remap Screamer/DBDMA after reset")
            result["reset_mappings"] = {"initial": base, "after_reset": reset_base}
            check("mapped reset still has no stale DMA writes",
                  test.read(flag+4, 8) == b"\xff"*8 and
                  test.read(data+65536, 4096) == b"\xaa"*4096)
            rx = reset_base["dbdma"] + (0x12 << 7)
            frame = reset_base["screamer"] + 0x50
            check("reset clears the writable frame-counter origin", read32(frame) == 0)
            test.write(flag, b"\xff"*4)
            start(rx, program+0x700, transfer(2, 4096, data+65536, 0x9abc))
            check("post-reset input acknowledges mapped command and ACTIVE",
                  read32(rx+0x0c) == program+0x700 and read32(rx+4) & 0x400)
            qmp.call("cont")
            started = time.monotonic()
            while read32(flag) != 0x9abc and time.monotonic()-started < 1:
                time.sleep(.005)
            elapsed = time.monotonic()-started
            qmp.call("stop")
            check("input restarts after device reset", read32(flag) == 0x9abc,
                  elapsed_s=elapsed, marker=read32(flag), status=read32(rx+4))
            check("post-reset input writes actual silent samples",
                  test.read(data+65536, 4096) == b"\0"*4096)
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
    (args.run / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
