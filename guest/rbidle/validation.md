# 68k idle and wake validation

## Build and stage RetroBoot Idle

From the repository root with a Retro68 toolchain, run

```sh
RETRO68_TOOLCHAIN=/path/to/toolchain sh guest/rbidle/build.sh
python3 -m unittest discover -s guest/rbidle/tests -v
python3 -m unittest discover -s guestprep/tests -p 'test_*68k.py' -v
(cd hostd && python3 -m unittest discover -s tests -p 'test_quadra*.py')
(cd hostd && python3 -m unittest discover -s tests -p 'test_*compact*.py')
```

For image staging set `RB_RBIDLE` to the absolute path of
`guest/rbidle/build` or transfer its `tree/`, `manifest.json` and
`RetroBootIdle.bin` together to the builder as an `rbidle-N` artifact.
The build reads the version from the compiled extension's `vers` resource.
Staging the 68k emulator requires at least Idle 1.2. A previous artifact
cannot satisfy the new preparation version.

An existing Quadra disk prepared by 7.4.0 has preparation version 3.
Version 4 updates a stopped disk through the normal preparation path.
Keep Virtual Memory off. Check that `Extensions (Disabled)` and unrelated
files with the same name survive the upgrade. Neither Macintosh Plus
edition needs a disk change.

## Catalog sweep

Use independent, disposable copies of the 7.4.0 library and verify archive
and ROM hashes. The baseline used the catalog disks as delivered with
hostd at `db49318`. The second pass used the updated hostd launch options
and applied preparation version 4 to the six Quadra copies. Both used the
x86-64 `linux-m68k-r13` package with 128 MiB translation cache. Compact
screens were 512 × 342 and Quadra screens 800 × 600. The RetroBoot display
socket had no presenter or viewer. Networking was off. Record 44.1 kHz
stereo WAV output and check both signal and clipping.

Wait for four consecutive Finder menu detections, then about ten seconds
without input. Take two-second samples with no screen capture during
sampling. The table gives medians over six seconds before and ten seconds
(compact) or twelve seconds (Quadra) after. Compute CPU time from the
runtime field in `/proc/PID/task/TID/schedstat` on TCG threads. One full
core is 100%. The 7.4.0 meter sampler includes time waiting for a host
CPU. Host busy time is a percentage across all 12 CPUs of the shared
Linux VM, including unrelated jobs. Changes in host load limit comparisons
between runs. The last column measures guest clock ticks per second at
low memory address `0x16a`.

| Catalog ID | CPU before | CPU after | Meter before | Meter after | Host before | Host after | Ticks/s after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| system-1-1-v2 | 6.80 | 7.18 | 15.89 | 9.11 | 94.99 | 69.03 | 55.48 |
| system-3-2-v1 | 98.94 | 25.90 | 98.94 | 39.28 | 54.47 | 91.53 | 60.14 |
| system-3-2-deluxe-v1 | 90.79 | 20.39 | 99.71 | 39.02 | 97.55 | 96.93 | 60.18 |
| system-5-0-v1 | 23.98 | 23.25 | 26.99 | 40.30 | 66.54 | 87.82 | 60.10 |
| system-5-0-deluxe-v1 | 7.29 | 6.48 | 19.39 | 16.42 | 94.81 | 99.42 | 60.17 |
| system-6-0-3-classic-v1 | 8.59 | 11.41 | 19.45 | 23.85 | 98.59 | 90.25 | 60.16 |
| system-6-0-8-v1 | 47.83 | 45.14 | 84.29 | 61.56 | 96.27 | 90.54 | 60.20 |
| system-6-0-8-deluxe-v1 | 9.12 | 8.01 | 15.21 | 17.47 | 95.69 | 98.47 | 60.13 |
| system-7-1-v2 | 16.97 | 19.29 | 33.58 | 34.71 | 96.73 | 86.70 | 60.15 |
| system-7-1-deluxe-v1 | 99.66 | 2.23 | 99.66 | 3.93 | 49.34 | 89.75 | 60.11 |
| mac-os-7.5.5-v2 | 3.64 | 3.05 | 4.46 | 5.03 | 67.35 | 89.44 | 60.10 |
| mac-os-7-5-5-deluxe-v4 | 28.88 | 30.59 | 43.38 | 39.58 | 95.93 | 89.50 | 59.70 |
| mac-os-8.1-v3 | 4.08 | 4.71 | 6.56 | 8.09 | 94.56 | 90.66 | 59.96 |
| mac-os-8-1-deluxe-v3 | 3.81 | 4.53 | 7.76 | 8.41 | 95.98 | 88.63 | 59.79 |
| mac-os-8-1-mega-deluxe-v1 | 32.58 | 16.05 | 55.75 | 28.08 | 96.36 | 94.29 | 60.14 |

## Recheck the affected systems

**System 3.2 on Macintosh Plus.** Both the floppy and SCSI desktops
continuously poll. Single-thread TCG with `-icount shift=8,align=on`
paces all instructions at 256 ns per instruction. In this sweep the
first visible menus took 5.1 → 11.0 seconds on floppy and 0.8 → 5.6
seconds on SCSI. CPU-intensive work can take longer too. The startup
sound had about 660 ms above the signal threshold with shift 8.
Shift 6 had about 322 ms and used over 40% of a core in both tests.
After idle, double-click the System Folder on floppy or use Command-O
on the selected hard disk. Hold the scroll arrow and verify that the
window contents move. Close the window and use the Special menu to shut
down. Both copies opened, scrolled and shut down through guest reset.

An independent 30-second repeat per condition gave the following
medians. The 7.4.0 meter includes host scheduler delay in both columns.

| System 3.2 | CPU before | CPU after | Meter before | Meter after | Host before | Host after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Floppy | 88.44 | 20.97 | 99.93 | 33.02 | 96.23 | 92.20 |
| Deluxe SCSI | 83.45 | 19.93 | 99.94 | 33.98 | 97.63 | 96.71 |

**System 7.1 Deluxe on Quadra.** A second experiment used the same disk
with preparation version 3 and Idle 1.1, then upgraded that disk to
version 4 and Idle 1.2 between sessions. Each measurement lasted 20
seconds. CPU use went from 84.16% to 2.17% of a core, the 7.4.0 meter
from 99.87% to 3.53%, and the whole VM from 99.33% to 90.17%. The
original extension skipped System 7.1 despite a matching idle routine.
Idle 1.2 patched the one matching site and recorded 2,743 interrupt
waits by the end of sampling. The guest clock ran at 60.07 ticks/s.
Command-O opened the selected disk, scrolling exposed the next row of
folders and the Special menu shut the Mac down. The HFS volume checked
clean before and after another preparation pass with no replacement.

On Linux, use the included checker to verify the patched sites and
advancing STOP counter on a live Quadra process.

```sh
python3 guest/rbidle/tools/rbidle_check.py --pid "$pid" --sample-seconds 20 --json
```

## Scope

All six Quadra copies had active 1.2 handlers, nonzero STOP counters,
guest shutdown events and clean HFS checks after shutdown. Each compact
copy completed its model's power action. System 1.1 ejected both
floppies before QEMU quit. All 15 produced non-silent startup audio
without clipped samples. The System 6.0.8 base desktop and the System
7.5.5 Deluxe Launcher still use appreciable CPU. The other compact
models keep their prior pacing. System 1.1 recorded 55.48 ticks/s
and 57.75 ticks/s over a longer repeat. Its clock remained below the
roughly 60 ticks/s observed on the other systems. These were virtual-machine checks.
Physical audio, ARM performance, long application sessions and live
viewer overhead remain unmeasured here.
