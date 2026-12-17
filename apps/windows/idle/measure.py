"""Read-only per-vCPU, panel and host sampling for a running TCG guest on Linux."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hostd"))
from retroboot.hostinfo import HostCpu
from retroboot.powerdlg import GuestLoad, _tcg_threads


def read_process(proc):
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def read_thread(task):
    run, wait = (task / "schedstat").read_text().split()[:2]
    return int(run) / 1e9, int(wait) / 1e9


def rates(previous, current, seconds):
    if not previous or previous.keys() != current.keys():
        raise RuntimeError("TCG workers changed during measurement")
    run, wait = {}, {}
    for tid, (cpu, delay) in current.items():
        run[tid] = (cpu - previous[tid][0]) / seconds
        wait[tid] = (delay - previous[tid][1]) / seconds
        if min(run[tid], wait[tid]) < 0:
            raise RuntimeError("Scheduler counter reset during measurement")
    return dict(tcg=sum(run.values()), per_thread=run, wait=sum(wait.values()))


def measure(pid, count):
    proc = Path(f"/proc/{pid}")
    guest, host = GuestLoad(pid), HostCpu()
    main = proc / "task" / str(pid)

    def snapshot():
        now = time.monotonic()
        guest.sample(now)
        host.sample(now)
        threads = {t.name: read_thread(t) for t in _tcg_threads(pid)}
        if not threads:
            raise RuntimeError("No named TCG workers in emulator")
        return now, threads, read_thread(main)[0], read_process(proc)

    previous = snapshot()
    for _ in range(count):
        for _ in range(3):
            time.sleep(0.5)
            guest.sample(time.monotonic())
        time.sleep(0.5)
        current = snapshot()
        seconds = current[0] - previous[0]
        main_thread, process = [(a - b) / seconds for a, b in zip(current[2:], previous[2:])]
        busy = guest.busy(current[0], 2.0)
        panel = guest.utilization(current[0], 2.0)
        if panel is None or busy is None or host.value is None:
            raise RuntimeError("Missing CPU counters")
        yield dict(seconds=seconds, main=main_thread, process=process, panel=panel,
                   runnable=busy, host=host.value, **rates(previous[1], current[1], seconds))
        previous = current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    for row in measure(args.pid, args.count):
        print(json.dumps(row), flush=True)
