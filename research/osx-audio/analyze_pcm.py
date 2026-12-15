#!/usr/bin/env python3
"""Describe captured PCM without calling natural zero crossings dropouts.

Requires NumPy. Input is uncompressed stereo 16-bit WAV, including QEMU's
capture output. Long silent separators identify distinct plays; the complete
file, each active span, and every quiet run remain separately measurable.
"""
import argparse
import hashlib
import json
from pathlib import Path
import wave

import numpy as np


def runs(mask):
    edges = np.diff(np.r_[False, mask, False].astype(np.int8))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def describe(path, separator_s=.5, quiet_threshold=0):
    path = Path(path)
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 2 or wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
            raise ValueError("Require uncompressed stereo signed16 PCM")
        rate = wav.getframerate()
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, 2)
    quiet = np.all(np.abs(pcm.astype(np.int32)) <= quiet_threshold, axis=1)
    silent = runs(quiet)
    cuts = [(0, 0)] + [(int(a), int(b)) for a, b in silent if b-a >= separator_s*rate] + [(len(pcm), len(pcm))]
    segments = []
    for (_, a), (b, _) in zip(cuts, cuts[1:]):
        active = np.flatnonzero(~quiet[a:b])
        if not len(active):
            continue
        a, b = a + int(active[0]), a + int(active[-1]) + 1
        data = pcm[a:b].astype(np.float64)
        gaps = runs(quiet[a:b])
        frequencies = []
        for channel in data.T:
            if len(channel) < 8:
                frequencies.append(None)
                continue
            spectrum = np.abs(np.fft.rfft((channel-channel.mean()) * np.hanning(len(channel))))
            peak = int(np.argmax(spectrum[1:])) + 1
            frequencies.append(peak * rate / len(channel))
        segments.append({
            "start_frame": a, "end_frame": b, "start_s": a/rate,
            "active_s": (b-a)/rate, "quiet_fraction": float(quiet[a:b].mean()),
            "max_quiet_s": max((int(y-x)/rate for x, y in gaps), default=0),
            "quiet_runs_over_1ms": [{"start_s": int(x)/rate, "duration_s": int(y-x)/rate}
                                      for x, y in gaps if y-x >= rate/1000],
            "peak": np.abs(data).max(axis=0).tolist(),
            "rms": np.sqrt(np.mean(data*data, axis=0)).tolist(),
            "dominant_hz": frequencies,
        })
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "rate": rate, "channels": 2, "frames": len(pcm), "file_s": len(pcm)/rate,
            "quiet_threshold": quiet_threshold, "separator_s": separator_s,
            "all_channel_quiet_over_1ms": [{"start_s": int(a)/rate, "duration_s": int(b-a)/rate}
                                            for a, b in silent if b-a >= rate/1000],
            "segments": segments,
            "interpretation": "Quiet runs are measurements, not classified dropouts; compare the original PCM. WAV sample positions alone do not establish wall-clock gaps when a voice is inactive."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--separator-s", type=float, default=.5)
    parser.add_argument("--quiet-threshold", type=int, default=0)
    args = parser.parse_args()
    if args.separator_s <= 0 or not 0 <= args.quiet_threshold <= 32767:
        parser.error("Invalid quiet threshold or separator")
    print(json.dumps(describe(args.wav, args.separator_s, args.quiet_threshold), indent=2))
