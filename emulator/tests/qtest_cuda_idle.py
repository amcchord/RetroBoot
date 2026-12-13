#!/usr/bin/env python3
"""Exercise the Cuda idle watchdog with a real TCG Mac99 and no guest disk.

Use a tiny original PowerPC loop. Drive the external input with qtest,
count actual exceptions in HMP and check synthetic pulses via QEMU tracing.
"""

import argparse
import json
import re
import struct
import time

from qtest_osx_sleep import Probe, begin_cpu


def interrupts(q, number):
    stats = q.execute("human-monitor-command", {"command-line": "info irq"})
    match = re.search(rf"^\s*{number}:\s*(\d+)", stats, re.M)
    return int(match[1]) if match else 0


def pulses(q):
    return (q.root / "qemu.log").read_bytes().count(b"cuda_idle_irq")


def exercise(q, *, masked=False, fixed=False, disabled=False):
    cpu = q.execute("query-cpus-fast")[0]["qom-path"]
    rsp = begin_cpu(q)
    try:
        rsp.stop()
        # Suppress real devices. Enable Cuda's shift interrupt, leaving
        # the interface idle and the OpenPIC inputs masked.
        q.wreg(2, 0x30)
        q.wreg(0, 0x30)
        q.wreg(14, 0x84)
        # External and decrementer vectors return with rfi. Each DEC
        # exception re-arms the timer for ~10 ms at 25 MHz.
        q.wr(0x500, struct.pack(">I", 0x4C000064))  # rfi
        q.wr(0x900, struct.pack(">II", 0x7C9603A6, 0x4C000064))  # mtdec r4, rfi
        q.wr(0x1100, struct.pack(">III", 0x3C800004, 0x7C9603A6, 0x48000000))
        assert rsp.send("P40=00001100") == "OK"
        assert rsp.send("P41=00001000" if masked else "P41=00009000") == "OK"
        rsp.send("c", response=False)
        time.sleep(.02)
        # The TIP transition completes a delayed shift, clear its interrupt.
        q.wreg(13, 0x7F)
        assert q.rreg(13) & 4 == 0
        dec_start = interrupts(q, 10)
        before = pulses(q)
        time.sleep(.22)
        initial = pulses(q) - before

        decs = interrupts(q, 10) - dec_start
        irq_before = interrupts(q, 4)
        line = f"set_irq_in {cpu} unnamed-gpio-in 5 "
        start = time.monotonic()
        count = 0
        while time.monotonic() - start < .33:
            q.command(line + "1")
            time.sleep(.0005)
            q.command(line + "0")
            if count == 0:
                before = pulses(q)
            count += 1
            time.sleep(.006)
        during = pulses(q) - before
        delivered = interrupts(q, 4) - irq_before
        before = pulses(q)
        time.sleep(.22)
        after = pulses(q) - before
        result = dict(initial=initial, during=during, after=after,
                      delivered=delivered, requests=count, decrementers=decs)
        if masked:
            assert delivered == decs == 0, result
        else:
            assert delivered >= count // 2 and decs > 0, result
        if disabled:
            assert (initial, during, after) == (0, 0, 0), result
        else:
            assert initial >= 3 and after >= 3, result
            if fixed or masked:
                assert during >= 4, result
            else:
                assert during == 0, result
        return result
    finally:
        rsp.s.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    results = {}
    for label, model, extra in [
        ("7400", "7400", []),
        ("7450", "7450", []),
        ("masked", "7400", []),
        ("g3", "750", []),
        ("off", "7400", ["-global", "cuda.idle-watchdog=off"]),
        ("disabled", "7400", ["-global", "cuda.idle-irq-ms=0"]),
    ]:
        q = Probe(args.qemu, args.support, False, cpu=model, via="cuda",
                  extra_args=["-qtest-log", "/dev/null", "-trace", "cuda_idle_irq", *extra])
        try:
            results[label] = exercise(q, masked=label == "masked",
                                      fixed=label in ("off", "g3"),
                                      disabled=label == "disabled")
            if label == "7400":
                q.execute("stop")
                q.execute("system_reset")
                q.cfg(q.slot, 0x10, 0x80000000)
                q.cfg(q.slot, 4, 2)
                results["after_reset"] = exercise(q)
        except Exception:
            print((q.root / "qemu.log").read_text()[-1800:])
            raise
        finally:
            q.close()
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
