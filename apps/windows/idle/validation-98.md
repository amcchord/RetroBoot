# Windows desktop CPU checks

## Physical measurement

A ThinkPad X1 Carbon (6th Gen, Core i5-8350U, eight logical processors) running a 7.4.0 debug build showed a sustained high Windows reading on Windows 98 SE Mega Deluxe v2. The installed PC emulator matched the shipping `linux-x86-r5` binary. The guest used a Pentium II, one TCG thread, 128 MiB RAM, 960 × 540 at 2×, ACPI, ES1370, the wheel device, a USB tablet, a shared folder and Voodoo2 with host graphics enabled. The laptop was on AC power with 99% battery and no CPU limit.

These are medians of two-second samples. The first four CPU columns use one logical processor as 100%. The process includes graphics, sound and device work. The last column covers all eight processors. **Meter** is the installed About and Speed Limit calculation over the same interval. The web overview has no CPU bar. No panel was opened to take these samples.

| Phase | Samples | vCPU | Waiting to run | Process | Meter | All processors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Desktop, no viewer | 55 | 99.78% | 0.01% | 102.90% | 99.83% | 13.02% |
| Animated screen saver | 13 | 90.07% | 0.01% | 100.39% | 90.07% | 13.67% |
| Desktop after moving the mouse | 32 | 99.81% | 0.00% | 102.89% | 99.82% | 13.02% |

Read-only execution samples before and after the screen saver found zero halted states in each set of 550. The Windows virtual machine manager repeatedly opened a short interrupt window in a kernel wait loop. Its usual ACPI halt counter stopped advancing. A pending event was visible, but the original trigger is unknown. Neither a new emulator nor a driver was installed on the laptop. The physical measurement is a baseline only.

## Emulator change

The host enables `x-rb-irq-poll` only for the Windows 98 profile and packages advertising `x86-irq-poll-1`. An older package remains usable. The translator recognizes a single-byte NOP in the interrupt shadow in 32-bit protected kernel code. The helper requires interrupts enabled and 64 encounters at the same site in less than a millisecond on a single vCPU. It checks for pending interrupts and exit requests under the emulator lock before waiting on the CPU condition variable for up to one millisecond. An interrupt or CPU kick can end the wait early. Single stepping and instruction counting bypass the hint.

The wait leaves the guest instruction stream, interrupt flags and timers intact. It does not repair a lost Windows event, force a guest halt or impose a CPU quota. The heuristic can also encounter a busy kernel driver using the same interrupt pattern. Application work, DOS games and animated screen savers can still keep a CPU busy. Keep RBIDLE.386 specific to Windows 3.11.

## Independent tests

Source baseline `db49318`, QEMU 11.0.2. Both x86-64 and ARM64 packages passed their package checks. The ARM64 checks ran through translation. Desktop comparisons used the x86-64 build in the Proxmox lab. No ARM hardware measurements were taken.

Run the independent boot sector probe on a Linux builder with NASM and a built package. It needs no Windows disk.

```sh
python3 emulator/tests/x86_irq_poll.py /path/to/linux-x86-r6
python3 -m unittest discover -s apps/windows/idle
```

With the option off, polling used 99.9% of a core. With it on, polling used 2.7%. In both runs the guest received 36 timer interrupts in two seconds, responded to a keyboard interrupt in about 6 ms and used at least 99.9% for an arithmetic loop with interrupt windows. This is a synthetic control.

### Windows 98 SE

Each test started with a fresh, hash-verified copy of a library disk. The lab matched the laptop's CPU model, RAM, display mode, power data and 512 MiB translation cache, with software 3D, restricted networking and stereo WAV capture. The shared 12-CPU VM had varying background load. The tables report actual vCPU runtime per wall second. The historical meter also included queue delay. The revised meter uses execution time only, averaged over guest processors. See [sampling and input tests](README.md#reproduce-the-checks).

Two private lab experiments distinguished the polling path from ordinary desktop idle. Neither modified the guest executables or the source images.

### Sustained wait

A debugger suppressed delivery of a Windows scheduler wake on a disposable Mega Deluxe copy. This reproduced the laptop's instruction locations, interrupt polling and absence of halts. The method deliberately prevented progress on that wait. Two runs with separate copies gave the following medians over four two-second intervals.

| Build | Normal vCPU | Held vCPU | Held process | 7.4 meter | All 12 CPUs | After opening and dismissing Start |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| r5 | 11.58% | 96.31% | 104.00% | 99.39% | 93.02% | 93.48% |
| r6 | 12.01% | 10.48% | 19.21% | 17.66% | 81.94% | 13.63% |

Start opened on both copies. ACPI shutdown timed out on both after the deliberately lost wake. Another r6 trial with the wait held displayed the shutdown dialog but could not finish. A separate application launch also stalled under this fault. Discard these copies. The result establishes CPU relief during the spin only.

### Recurring short waits

A debugger temporarily selected the Windows scheduler's short timed wait on each idle pass, with its normal wake delivery intact. Register samples confirmed the same polling loop between wakes. Each row compares separate before and after runs. Quiet desktop medians use three two-second intervals before inducing waits and six during the test. The viewer column uses two intervals with a private Unix VNC client requesting updates. The last column uses three intervals during an 8.5-second calculation.

| Library disk | Normal desktop r5 → r6 | Short waits r5 → r6 | Viewer r5 → r6 | Notepad r5 → r6 | Calculation r5 → r6 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Base v3 | 6.97 → 8.35% | 49.80 → 8.71% | 49.69 → 8.30% | 50.48 → 8.05% | 99.48 → 99.50% |
| Deluxe v6 | 8.22 → 8.56% | 50.26 → 8.47% | 50.14 → 8.80% | 50.63 → 8.56% | 99.48 → 99.47% |
| Mega Deluxe v2 | 8.13 → 8.39% | 50.36 → 11.95% | 50.12 → 11.07% | 50.42 → 11.08% | 99.40 → 99.36% |

All six copies acknowledged keys and clicks within 24 ms, scrolled to lines 1, 4, 19, 4 and 1, and saved the exact edit. Each emitted digital audio. After restoring the normal idle condition, each exited on ACPI shutdown with status zero in 1.4–6.5 seconds. Work counts varied across the builder. CPU occupancy alone cannot establish throughput.

For an independent throughput check, two ordinary Mega Deluxe copies ran six synchronized 8.5-second calculations each. One used r5 and one used r6. The test swapped their vCPU assignments between two host processors after each round. Median work counts were 726,111 and 750,363 respectively. These results show no consistent slowdown for this workload. They do not establish a general speedup.

### Normal startup and return to idle

A separate set of sixteen runs used the guest test application and text file without manipulating scheduler state. After exercising the keyboard, pointer, wheel and save commands, the following medians cover the final three two-second samples with the applications closed. The halt counts come from 80 earlier desktop samples per run. Windows 95 Deluxe sometimes still had startup work at the first desktop measurement.

| Library disk | Closed r5 → r6 | Halt samples r5 → r6 |
| --- | ---: | ---: |
| Windows 3.11 Base v3 | 3.17 → 2.06% | 78 → 79 |
| Windows 3.11 Deluxe v4 | 2.17 → 2.10% | 79 → 78 |
| Windows 3.11 Mega Deluxe v3 | 2.27 → 2.14% | 80 → 80 |
| Windows 95 OSR2.5 Base v3 | 3.98 → 4.37% | 78 → 79 |
| Windows 95 OSR2.5 Deluxe v4 | 10.02 → 8.41% | 78 → 76 |
| Windows 98 SE Base v3 | 9.09 → 9.58% | 77 → 75 |
| Windows 98 SE Deluxe v6 | 11.42 → 8.60% | 76 → 68 |
| Windows 98 SE Mega Deluxe v2 | 7.05 → 10.03% | 76 → 75 |

All sixteen runs passed the input, scrolling, exact save, nonzero audio and normal exit checks. A Windows 95 Deluxe measurement initially lost a transient worker during thread enumeration. The complete retry selected the CPU by its QMP thread ID. Windows 3.11 kept its existing idle driver. Windows 95 kept its existing power driver. Neither enabled the new CPU property.

In a separate r5 Mega Deluxe run with a virtual 1080p presenter, shared folder and RetroBoot screen stream, vCPU medians were 9.64% disconnected, 10.74% connected and 10.76% after disconnecting. Selecting desktop icons and waiting over four minutes, leaving a DOS game, changing CDs and leaving LEGO Island did not reliably trigger the stuck state.

### Power, sound and measurement controls

- The original emulator received simulated AC, battery, charging and AC power reports in sequence. The test verified each state through the emulated battery device. Mega Deluxe used 6.69%, 6.61%, 7.45% and 6.79% respectively. It continued to halt and shut down normally. This did not change the physical laptop’s power settings.
- LEGO Island switched to 640 × 480 and back. Stereo WAV captures contained 57.01 seconds of active audio on r5 and 57.63 on r6. Neither capture had a matching gap or consecutive pair under the [AudioPCI dropout check](../win98/check_audio.py). Both runs returned to the desktop and shut down cleanly. These checks do not cover laptop speakers or sustained accelerated 3D.
- Across 12 two-second samples from three live test processes, the revised panel calculation differed from independently sampled thread runtime by less than 0.03 percentage points.

## Related systems

See the [68k results](../../../guest/rbidle/validation.md), [Classic Power Mac checks](../../../docs/dev/power-mac-idle.md) and [Mac OS X results](../../../docs/dev/osx-idle.md). These tests cover the catalog desktop images. Custom installations, other firmware variants, individual Pippin game discs and hardware-specific drivers need separate checks.
