"""Read-only sampling for a single-vCPU Windows guest on a Linux builder."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hostd"))
from retroboot.hostinfo import HostCpu
from retroboot.powerdlg import GuestLoad


def read_process(proc):
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def read_thread(task):
    return int((task / "schedstat").read_text().split()[0]) / 1e9


def measure(pid, count):
    proc = Path(f"/proc/{pid}")
    threads = [p for p in (proc / "task").iterdir() if "TCG" in (p / "comm").read_text()]
    if len(threads) != 1:
        raise ValueError("Expected one TCG thread in a running Windows emulator")
    guest, host = GuestLoad(pid), HostCpu()
    main = proc / "task" / str(pid)

    def snapshot():
        now = time.monotonic()
        guest.sample(now)
        host.sample(now)
        return now, read_thread(threads[0]), read_thread(main), read_process(proc)

    previous = snapshot()
    for _ in range(count):
        for _ in range(3):
            time.sleep(0.5)
            guest.sample(time.monotonic())
        time.sleep(0.5)
        current = snapshot()
        seconds = current[0] - previous[0]
        tcg, main_thread, process = [(a - b) / seconds for a, b in zip(current[1:], previous[1:])]
        busy = guest.busy(current[0], 2.0)
        if guest.source != "tcg" or busy is None or host.value is None:
            raise RuntimeError("Missing CPU counters")
        yield dict(seconds=seconds, tcg=tcg, main=main_thread, process=process,
                   panel=busy, host=host.value)
        previous = current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    for row in measure(args.pid, args.count):
        print(json.dumps(row), flush=True)
