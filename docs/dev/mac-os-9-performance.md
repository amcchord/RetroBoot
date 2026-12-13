# Mac OS 9 idle CPU and graphics in RetroBoot 7.2.0

We reviewed [Ptolemy beta 6](https://github.com/dadanobel/ptolemy/tree/5ea4546e0e30402347d1285cb80b48ad757b9242) for ways to reduce work while the Mac is idle and keep rendered pixels available to the next draw. RetroBoot uses QEMU and OpenGL ES. The tests below used RetroBoot on Proxmox with disposable Mac OS 9.2.2 disks.

## What changed

| Candidate | Decision | Who benefits |
| --- | --- | --- |
| Animated screen saver | Leave After Dark installed and switch it off once on verified factory copies when a battery is present. | New catalog downloads of Deluxe v11, SuperDeluxe v8 and Mega Deluxe v7, including laptops plugged into AC. |
| Repeated display scans | After a second without input or drawing, compare the direct framebuffer every 200 ms instead of every 100 ms. Input restores the active rate. | Standard graphics on supported PowerPC disk boots. A guest animation can wait up to one idle interval for its first frame. |
| Extra interrupts | Defer the empty Cuda interrupt while real external interrupts reach the CPU. Keep the 50 ms fallback when they stop. | Single G4 Mac99 guests with Cuda. The PMU laptop profile has a separate controller. |
| Black or outdated textures | Keep the latest GPU copy through cache turnover. Reuse it for compatible textures and read back overlaps that need conversion. | Mac OS 9 Radeon R100 applications that render into a texture. |

A [normal update](../guide/upgrading.md) installs the emulator changes and preserves screen saver preferences on existing Macs. [Change After Dark on an installed disk](../manual/05-everyday-use-and-peripherals.md#after-dark-and-battery-use).

## Measurements

CPU percentages below are QEMU process time as a fraction of one host core. The tests isolate different workloads. Their results cannot be added together or converted to battery hours.

### Screen saver

For each pair we booted two copies of SuperDeluxe v8 at 1024 × 768 with a simulated 75% battery and Standard graphics. We shortened the timeout to one minute on disposable test disks only. We measured 60 seconds after the timeout, then opened the Apple menu and shut down each guest.

| Simulated power | Flying Toasters running | After Dark off | Display updates during the minute, on → off |
| --- | ---: | ---: | ---: |
| Battery | 14.85% | 13.45% | 82 → 1 |
| Plugged in | 98.24% | 12.60% | 1,904 → 1 |

Flying Toasters already ran much less often on simulated battery power. Its CPU cost when plugged in was much higher. A separate plugged-in run used 98.06% of a core. This is why the new default applies when the computer has a battery, even while charging. Before the timeout, both guests in each pair showed a still Finder and used roughly 10–13% of a core. These short comparisons shared a busy lab host and used an emulator display test client.

### Still Finder at 1920 × 1080

Deluxe v11 ran on the release emulator with a simulated laptop battery, PMU-ADB, Standard graphics and After Dark off. Four 32-second windows used 100, 200, 200 and 100 ms idle intervals in order. Average main-thread CPU fell from 4.28% to 3.63% of a core. Whole-process averages were 14.66% and 13.08%. Concurrent build activity varied, and the individual measurements overlapped. All 32 pointer moves after idle produced a response. Median response times for individual runs ranged from 16.9 to 17.2 ms.

### Idle interrupts at 1024 × 768

Two SuperDeluxe v8 guests ran side by side for 80 seconds with a G4, Cuda and Radeon. The fixed timer used 12.38% of a core. The new policy used 11.35%. External interrupts fell from 160 to 121 per second. Both clocks kept pace, and both guests opened and closed the Apple menu and shut down. Another trial showed a smaller CPU difference. [Interrupt regression tests](../../emulator/tests/qtest_cuda_idle.py) cover reset, masked interrupts, G3 and G4 CPUs and fallback behavior.

### Radeon texture correctness

A draw that previously produced three black strips now returns red, red and green. A second test retained a green surface through 42 unrelated draws. The [232-draw test](../../emulator/tests/qtest_radeon_render_texture.py) passed with an AMD GPU and with software rendering. A separate hardware test exercised 6,517 draws with texture eviction and reset.

Quake III Arena Demo and Cro-Mag Rally returned to the desktop on a trial build. Neither used the new GPU copy path in those runs. Frame-rate improvements and physical battery life remain unmeasured.

## Ideas evaluated separately

- [Ptolemy's interpreter](https://github.com/dadanobel/ptolemy/blob/5ea4546e0e30402347d1285cb80b48ad757b9242/epicycle/interp.c#L1267-L1297) recognizes some idle loops. RetroBoot’s Finder was already napping in 175 of 180 processor samples. Forcing sleeps in a running guest could delay other tasks.
- The existing Radeon path already handled perspective interpolation and both idle status bits. The tests keep checking them.
- A Radeon 9000 or a second Voodoo card would require different emulated hardware and guest drivers. This release keeps existing cards and drivers. Mac OS X, G5 and Windows graphics are unchanged.
