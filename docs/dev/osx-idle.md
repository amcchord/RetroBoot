# Mac OS X idle CPU checks

The G4 OS X emulator in RetroBoot 7.4.0 leaves its threads unnamed by default. The 7.4.0 CPU meter then falls back to whole-process CPU time. The launcher now requests thread names for Jaguar, Panther and Tiger even when fast-core placement is off. The G5 emulator already names its threads. Neither machine needs a guest driver for this change.

With the original G4 launch arguments, Jaguar's vCPU used 6.81% of one core. The meter read 13.49%, the same as the emulator process. With thread names, the vCPU used 6.77% and the meter read 10.85%, including time waiting for a host processor. The process used 12.99%. This change improves attribution. It has no demonstrated effect on the time the guest spends executing instructions.

The revised panel averages the CPU threads’ execution time and excludes scheduler delay. Replaying the 15 idle intervals per dual G5 below through `GuestLoad.utilization` gave median readings of 10.53% for Period and 14.29% for Deluxe. At the old 131.40% peak, the updated meter calculation returned 19.10%. This replay used recorded scheduler measurements. Power readiness still uses the sum of execution and queue time.

## Measurements

All four library images reached idle using disposable overlays and unchanged backing disks. The table gives medians of fifteen two-second samples with no input after the listed wait from Aqua menu detection. The final column gives the median of six more two-second samples after opening and closing a Finder window. CPU values are percentages.

| Library image | Mac | Wait | vCPU total | QEMU process | Meter | Host | vCPU after input |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 10.2.8 Jaguar Period | G4 | 33 s | 6.77 | 12.99 | 10.85 | 93.12 | 7.11 |
| 10.3.9 Panther Period | G4 | 43 s | 6.71 | 12.97 | 10.36 | 88.63 | 7.39 |
| 10.4.11 Tiger Period | G4 | 33 s | 8.91 | 15.48 | 16.48 | 96.03 | 9.21 |
| 10.4.11 Tiger Deluxe | G4 | 133 s | 6.88 | 12.49 | 11.57 | 96.18 | 7.49 |
| 10.4.11 Tiger Period | G5 × 2 | 103 s | 21.07 | 31.98 | 42.58 | 75.25 | 18.37 |
| 10.4.11 Tiger Deluxe | G5 × 2 | 173 s | 28.57 | 40.13 | 84.94 | 94.81 | 24.61 |
| 10.4.11 Tiger Period | G5 × 1 | 93 s | 13.69 | 23.98 | 25.93 | 83.00 | 15.11 |

- **vCPU total** sums the actual Linux scheduler runtime of the QEMU CPU threads in each interval, with 100% per host processor. QMP `query-cpus-fast` supplied the thread IDs. On the dual G5, individual medians were 10.42% and 10.68% for Period and 14.65% and 13.12% for Deluxe. The median of a sum can differ from the sum of medians.
- **QEMU process** includes other emulator threads. **Meter** uses the 7.4.0 panel's two-second `GuestLoad.busy` calculation. Named TCG threads contribute runtime and time ready to run in the scheduler queue. A dual G5 can exceed 100%. **Host** uses `HostCpu` across all 12 virtual processors on the shared Linux builder, including unrelated work. In four of the fifteen quiet dual G5 Deluxe samples, the meter exceeded 100%. At its peak of 131.40%, the two vCPUs together ran for 38.21% of one core. Host usage was 95.23%.
- **Wait** matters even after Finder appears. On separate boots, sampling 33–63 seconds after the menu appeared gave 79.23% vCPU on G4 Deluxe and 80.66% on dual G5 Period. Their meters read 95.75% and 174.25%. Both declined without input on longer runs. A near-full meter immediately after startup warrants a second sample once activity settles.

## Reproducing the test

1. Verify archive sizes and SHA-256 digests. Boot a fresh qcow2 overlay per trial over a read-only library disk. Use a private copy of the image's G4 NVRAM or a fresh G5 flash file. These tests used the 7.4.0 x86-64 emulator and presenter binaries, with the launcher thread-name option applied on G4. The G4 used a 7400 and 1 GiB of RAM, with 2 GiB for Deluxe. The G5 used two 970fx CPUs and 2 GiB, or one 970fx and 1 GiB for a separate Period check.
2. Select Standard VGA, disable networking and sharing, and leave Remote Screen closed. The virtual display was 1920 × 1080 at 60 Hz. Jaguar retained 1024 × 768. The other guests used 1920 × 1080. The lab processes shared three host processors.
3. Record the menu time, then wait for startup activity to settle. Match the QMP thread IDs against the TCG names under `/proc/PID/task`. Sample the first field of each thread's `schedstat` and the process's user and system time against a monotonic clock. Record the panel and host calculations over the same windows. For an unnamed baseline, use QMP to measure the vCPU directly.
4. Press Command-N and Command-W in Finder. Compare the window contents before, during and after the commands. Record another six two-second samples. Request shutdown with the guest power key, verify the native confirmation dialog and check for a QMP `guest-shutdown` event and zero exit status.

Each row passed the Finder window and guest shutdown checks. In the Jaguar trial, a desktop click brought Finder into focus before the quiet interval. An earlier control without that click did not open a window on the first shortcut. The CPU samples from that control use QMP to identify the unnamed thread.

These tests cover input after normal desktop idle on a virtual display. They exclude system sleep, a live viewer, Radeon acceleration, physical sound output, custom OS installations and physical laptop behavior.
