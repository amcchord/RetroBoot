#!/usr/bin/env python3
"""Sample Voodoo2 swaps and guest frame sequences on one private test PC.

Use a dedicated QMP socket and voodoo2,id=v2,gl=on. Start after loading.
Capture RB_PRESENT_TRACE=1 in a separate file on the same host for DRM
timestamps. A different sequence does not guarantee different pixels.
"""
import argparse
import json
import re
import socket
import time

from windows_latency import summarize


def sample(path, seconds):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(path)
        with sock.makefile("rb") as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise ValueError("Expected QMP greeting")

            def execute(command, **args):
                request = {"execute": command, "arguments": args}
                sock.sendall(json.dumps(request).encode() + b"\n")
                while True:
                    reply = json.loads(stream.readline())
                    if "event" in reply:
                        continue
                    if "return" not in reply:
                        raise ValueError(reply)
                    return reply["return"]

            execute("qmp_capabilities")
            kvm = execute("query-kvm")
            start = time.monotonic()
            samples = []
            for i in range(4 * seconds + 1):
                time.sleep(max(0, start + i / 4 - time.monotonic()))
                raw = execute("qom-get", path="/machine/peripheral/v2", property="gl-stats")
                stamp = time.monotonic()
                if "gl=on" not in raw:
                    raise ValueError(f"Expected enabled Voodoo2 GL backend. Got {raw}")
                samples.append([stamp, {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", raw)}])
            return kvm, samples


def flips(lines, start, end):
    """Match guest submits to completed page flips in [start, end)."""
    pending = {}
    identity = None
    seen = set()
    times = []
    for line in lines:
        if not line.startswith("RBPRESENT "):
            continue
        event = json.loads(line[10:])
        if event["stage"] == "submit" and event["pending"] >= 0 and event["scene"] == 1:
            pending[event["present"]] = event
        if event["stage"] != "flip":
            continue
        submit = pending.pop(event["present"], None)
        if not submit or submit["guest_pid"] != event["guest_pid"]:
            continue
        stamp = event["kernel_sec"] * 1_000_000 + event["kernel_usec"]
        if not start * 1e6 <= stamp < end * 1e6:
            continue
        key = tuple(event[k] for k in ("presenter_epoch_ms", "output_epoch_ms", "crtc", "guest_pid"))
        if identity is not None and key != identity:
            raise ValueError("Guest or output changed")
        identity = key
        if stamp < submit["us"] or abs(stamp - event["us"]) > 10_000:
            raise ValueError("Check the DRM clock and page-flip callback delay")
        if submit["seq"] not in seen:
            times.append(stamp)
            seen.add(submit["seq"])
    if not times:
        raise ValueError("No guest page flips in this window")
    gaps = summarize([(b - a) / 1000 for a, b in zip(times, times[1:])])
    return dict(count=len(times), updates_per_second=len(times) / (end - start),
                median_ms=gaps["median_ms"], p95_ms=gaps["p95_ms"],
                max_ms=max(gaps["samples_ms"], default=None))


def report(samples, trace=None):
    if len(samples) < 5 or (len(samples) - 1) % 4:
        raise ValueError("Expected an initial sample and four samples per second")
    for (t0, a), (t1, b) in zip(samples, samples[1:]):
        if not 0 < t1 - t0 < .5 or b["swaps"] < a["swaps"]:
            raise ValueError("Sampling gap or Voodoo2 reset")
    start, first = samples[0]
    end, last = samples[-1]
    counts = [b["swaps"] - a["swaps"] for (_, a), (_, b) in zip(samples[::4], samples[4::4])]
    result = dict(seconds=end - start, swaps_per_second=sum(counts) / (end - start),
                  swaps_per_interval=counts, readbacks=last["readbacks"] - first["readbacks"])
    if trace is not None:
        result["page_flip"] = flips(trace, start, end)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qmp", help="private QMP socket")
    parser.add_argument("--trace", help="presenter stderr from this session")
    parser.add_argument("--seconds", type=int, default=20)
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error("Choose a positive duration")
    kvm, samples = sample(args.qmp, args.seconds)
    if args.trace:
        time.sleep(.1)  # allow the last callback to reach the log
        with open(args.trace, encoding="utf-8", errors="replace") as trace:
            result = report(samples, trace)
    else:
        result = report(samples)
    print(json.dumps(dict(result, kvm=kvm, samples=samples), indent=2))
