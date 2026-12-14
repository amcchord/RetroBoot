"""Check a QEMU WAV capture for the recurring Windows 98 LEGO Island dropout."""
import argparse
import struct
from pathlib import Path

RATE = 44100
# One 2,752-frame AudioPCI ring at 22,050 Hz, resampled by QEMU.
RING = 5504
GAP = 895


def analyze(path: Path) -> tuple[int, int, int, int]:
    """Return total frames, active frames, matching gaps and consecutive pairs."""
    total = active = gaps = pairs = quiet = 0
    last_end = None
    with path.open('rb') as stream:
        # The QEMU WAV backend can leave both length fields zero on quit.
        # Require its fixed PCM layout, then read complete frames through EOF.
        header = stream.read(44)
        fmt = struct.pack('<IHHIIHH', 16, 1, 2, RATE, RATE * 4, 4, 16)
        if header[:4] != b'RIFF' or header[8:40] != b'WAVEfmt ' + fmt + b'data' or len(header) != 44:
            raise ValueError(f'{path}: expected a 44.1 kHz stereo 16-bit QEMU WAV')
        while chunk := stream.read(65536):
            if len(chunk) % 4:
                raise ValueError(f'{path}: incomplete stereo frame')
            for frame in memoryview(chunk).cast('I'):
                if not frame:
                    quiet += 1
                else:
                    if active and abs(quiet - GAP) <= 1:
                        gaps += 1
                        if last_end is not None and abs(total - last_end - RING) <= 1:
                            pairs += 1
                        last_end = total
                    active += 1
                    quiet = 0
                total += 1
    return total, active, gaps, pairs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', nargs='+', type=Path)
    args = parser.parse_args()
    failed = False
    for path in args.capture:
        total, active, gaps, pairs = analyze(path)
        print(f'{path}: {total / RATE:.2f}s, {active / RATE:.2f}s active, '
              f'{gaps} matching gaps, {pairs} pairs one ring apart')
        if active < 20 * RATE:
            print('Too little audio. Record at least 20 seconds of game sound.')
            failed = True
        if pairs:
            failed = True
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
