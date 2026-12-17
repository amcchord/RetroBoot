# Windows desktop and game performance on x86 PCs

A Windows pointer move can wait for the guest mouse driver, for QEMU to sample VGA memory and for the presenter to submit the frame. The change in [the presenter](../../presenter/src/presenter.c) shortens the second wait. It works with existing disks.

On x86-64, when Windows is visible and taking input, the presenter asks QEMU to check the screen every 4 ms during pointer movement, clicks and typing and for 120 ms afterward. Scrolling restores the 16 ms interval immediately. The deadline expires even if the guest stops drawing. [QEMU](../../emulator/patches/retroboot-display-idle-refresh.patch) still backs off to 100 ms after a second without drawing or input. Console traces showed all three intervals. This presenter change leaves guest timers, frame rate settings, disk images and drivers unchanged.

## Physical PCs, December 17, 2026

We first tested the **running Windows 98 SE Mega Deluxe v2** desktop on a ThinkPad X1 Carbon (6th generation). The original QEMU process stayed up while the two presenters took turns driving the internal panel. The process was still using about one core throughout. The first candidate reduced median input-to-page-flip time from **24.3 to 18.0 ms** in that session. It did not resolve the busy guest CPU.

### Input to the physical display

Both PCs ran the 7.4.0 debug image (`6bb9b81c`), the same shipped x86 emulator and a 1920 × 1080 output at 60 Hz. The X1 used a Core i5-8350U, Intel UHD 620 and internal eDP. The SER9 used a Ryzen AI 9 HX 370, Radeon 890M and HDMI. We confirmed the active display connector and kernel page flips on both systems. We discarded an initial mini PC trial that started while the HDMI switch was on a different port.

Each time is the **median / 95th percentile in milliseconds**. Counts are matched inputs for 7.4.0 and the initial candidate. The [final build](#final-build-and-idle-power) changes how scrolling interacts with the faster sampling. Each build received 192 moves in the original session and 96 per row on fresh Deluxe disks. Order was old, new, new, old in the original session. On disposable copies we reversed the order between machines for each guest.

| PC | Windows and guest pixels | 7.4.0 | Candidate | Matched |
| --- | --- | ---: | ---: | ---: |
| X1 | 98 SE Mega Deluxe, 960 × 540 | 24.29 / 35.11 | 17.98 / 25.53 | 192 / 192 |
| X1 | 98 SE, 960 × 540 | 24.07 / 37.06 | 20.12 / 27.06 | 90 / 96 |
| X1 | 98 SE, 1920 × 1080 | 24.15 / 34.81 | 18.65 / 28.11 | 96 / 90 |
| X1 | 95, 1024 × 768 | 19.36 / 32.17 | 13.30 / 22.21 | 96 / 94 |
| X1 | 3.11, 1024 × 768 | 18.96 / 30.91 | 13.12 / 21.29 | 96 / 93 |
| SER9 | 98 SE, 960 × 540 | 19.12 / 30.76 | 14.90 / 25.19 | 96 / 96 |
| SER9 | 98 SE, 1920 × 1080 | 21.70 / 32.41 | 16.96 / 26.28 | 96 / 95 |
| SER9 | 95, 1024 × 768 | 18.94 / 29.52 | 11.35 / 18.41 | 96 / 96 |
| SER9 | 3.11, 1024 × 768 | 18.18 / 31.78 | 9.76 / 18.50 | 96 / 96 |

Timing started when the local test sent an absolute pointer move. We recorded a screen update at the new cursor position and joined the guest update to a framebuffer submission and the kernel's page-flip timestamp. Each accepted sample has a single guest update before the changed pixels, matching guest PID, frame sequence and presentation number, and a kernel timestamp within 10 ms of the callback. Ambiguous samples are excluded. Physical input hardware, browser and network transmission, scanout to the cursor row and panel response are outside this measurement.

To reproduce on a dedicated test machine, use one active physical output. Capture the presenter's standard error with `RB_PRESENT_TRACE=1`. Run the [pointer test](../../presenter/tools/windows_latency.py) on that PC with `--trace` and the log filename. The `page_flip` result gives individual samples, nulls for unmatched events and the number accepted. We used 96 moves per visit and a seeded 49–95 ms pause after each response to separate successive flips. The shorter default test below uses the same trace matching.

### Desktop and games

The separate disks used the release profiles and local QEMU binaries. We ran the test processes directly, with private sockets, restricted networking, a null battery channel and WAV capture. Intel and AMD both initialized hardware OpenGL for Voodoo2. We used the installed monitor modes and kept the production desktop separate from the test disks.

On each PC we started fresh copies of Windows 3.11 Deluxe v4, 95 Deluxe v4 and 98 SE Deluxe v6, with separate starts for the two 98 resolutions. All eight received DHCP acknowledgements, produced non-silent PCM, saved the expected 40 characters in Notepad and shut down normally. We verified the exact file contents after shutdown. During four-second pointer sweeps, the output continued to flip about every 16.7 ms. We tested SkiFree on 3.11 and 95 at 1024 × 768 and on 98 SE at 1080p. On both PCs with each presenter, quarter-second sampling gave 12 distinct pictures while playing, one while paused and 12 after resuming.

The measurements above use the initial input change. The wheel tests showed a drawback. The [guest wheel helper](../../apps/windows/wheel/rbwheel.c) uses a timer. In Notepad one wheel step moves three lines. A 4 ms interval caught more intermediate redraws. On the X1 at 1080p the median time to the last visible text change in a wheel step rose from about 108 to 119 ms. On the SER9 it rose from about 60 to 78 ms. We estimated that time from the last update in the text area and its associated page flip. We used 80 measured steps per build, with varying spacing of 200–330 ms.

The final version therefore cancels fast sampling on wheel input. This changes no guest timer or scroll command. In a repeat at 1080p with 80 steps per build, all steps updated the text area. The first down and up images on each visit matched a three-line shift and an exact return. Estimated median / 95th percentile times to the last change went from 116.5 / 144.5 to 111.9 / 163.8 ms on the X1 and from 57.9 / 109.9 to 60.0 / 118.1 ms on the SER9. The slower responses still varied. We found no consistent scrolling speedup.

### Final build and idle power

We repeated the pointer test with the final build and the shipping emulator. Each guest used 96 moves per presenter. Times are again median / 95th percentile in milliseconds. The last column gives CPU package watts for 7.4.0 / final after movement stopped. We used four visits per desktop, reversing order between the PCs. At 1080p we measured pointers before and after the wheel test and did not sample power.

| PC | Windows and guest pixels | 7.4.0 | Final | Matched | Idle W |
| --- | --- | ---: | ---: | ---: | ---: |
| X1 | 98 SE, 960 × 540 | 22.87 / 33.94 | 18.77 / 28.51 | 95 / 92 | 1.01 / 0.96 |
| X1 | 98 SE, 1920 × 1080 | 28.07 / 40.48 | 20.15 / 28.30 | 93 / 91 | — |
| X1 | 95, 1024 × 768 | 20.70 / 31.79 | 14.57 / 21.14 | 96 / 95 | 0.79 / 0.80 |
| X1 | 3.11, 1024 × 768 | 19.58 / 30.88 | 12.71 / 21.24 | 94 / 94 | 0.75 / 0.78 |
| SER9 | 98 SE, 960 × 540 | 21.12 / 33.28 | 15.17 / 25.05 | 96 / 96 | 5.09 / 5.12 |
| SER9 | 98 SE, 1920 × 1080 | 19.77 / 32.09 | 14.93 / 26.08 | 96 / 96 | — |
| SER9 | 95, 1024 × 768 | 18.16 / 28.92 | 11.47 / 20.09 | 95 / 95 | 3.34 / 3.42 |
| SER9 | 3.11, 1024 × 768 | 19.07 / 29.65 | 11.76 / 19.46 | 95 / 96 | 3.36 / 3.32 |

At 960 × 540 and 1024 × 768 we read the host package energy counter over eight seconds starting 2.3 seconds after each set of 48 moves. The table averages the two readings for each build. On the X1 with Windows 98 SE, QEMU used about 27% of one CPU core during the 7.4.0 movement test and 31% with faster sampling. During the subsequent quiet intervals it used about 21% in both cases. These short samples exclude the display and cannot establish battery life or whole-system power.

In our first Windows 95 comparison, the first quiet sample was high on both machines, with opposite builds first. We repeated with the order reversed and logged CPU use before sending input. QEMU consumed about one core for a two-second sample starting 20 seconds after desktop detection on the X1 and 16 seconds after detection on the SER9. Both returned to the previous level on their own. The table uses the repeat with a 40-second delay. The earlier pointer medians went from 18.8 to 14.0 ms on the X1 and from 18.5 to 12.1 ms on the SER9.

The final build also passed Notepad save, scroll and shutdown checks on 3.11 and 95 on both PCs. All 20 key presses and 20 wheel steps per visit changed the corresponding text area. We verified the 40 saved characters on each disk after the two visits that included typing.

### KVM on physical hosts with the original device model

Both CPUs exposed virtualization support and both hosts had `/dev/kvm`. QMP reported KVM disabled during the shipping runs. We also ran explicit KVM experiments on new copies with the same CPU models and the candidate presenter. Only the privileged lab process used the device. No account permissions or default accelerator changed.

On both PCs we ran the same Windows 98 SE Deluxe disk and Quake II Test command with hardware OpenGL for Voodoo2. For the two shipping emulator runs only the accelerator and per-run paths differed. We started at 960 × 540 and sampled the game every 250 ms for eight seconds after the switch to 640 × 480. Each cell lists the X1 then the SER9.

| Windows 98 SE | Desktop in seconds | Median pointer to flip (ms) | Distinct game samples of 32 | PCM during sample | Exit in seconds |
| --- | ---: | ---: | ---: | --- | ---: |
| Shipping TCG | 22.3 / 15.6 | 18.0 / 14.7 | 32 / 32 | Both | 4.6 / 5.1 |
| Direct KVM | 27.1 / 21.9 | 16.0 / 15.4 | 1 / 1 | Neither | 68.2 / 47.4 |
| TCG with the separate interrupt-poll change | 23.9 / 15.6 | 16.0 / 15.1 | 32 / 32 | Both | 4.6 / 5.1 |

With KVM both PCs saved the Notepad edits but showed a loading timeout in the game. Neither display flipped during the sample. Both needed more input to quit after the initial shutdown request. The exit times include this delay. On shipping TCG the median gaps between changed images at the Screen socket were 62 ms on the X1 and 17 ms on the SER9. The display can flip more often than the game draws. These checks do not establish a frame rate increase. The last row used an experimental emulator build with `x-rb-irq-poll=on`. The display change works independently of that build.

Windows 3.11 reached the desktop in about 25 seconds on each machine under KVM. Both saved 20 characters and shut down. Windows 95 reached the desktop in 26 seconds on the SER9, saved all 20 characters and shut down. Two of its 20 wheel inputs missed the 500 ms limit. On the X1 the Windows 95 startup logo remained at the end of the two-minute test. These were single KVM attempts with the release CPU models. They do not establish the cause of either timeout or rule out other machine configurations.

## Proxmox pointer response

The test measured milliseconds from sending a pointer position to receiving changed pixels at that position on the presenter's local Screen socket. Each running guest used both the 7.4.0 presenter and the first candidate, before the wheel change. Each cell gives the median and 95th percentile of 192 moves. This excludes USB hardware, browser and network delays, physical scanout and panel response.

| Windows Deluxe | Desktop | 7.4.0 (ms) | New build (ms) |
| --- | --- | ---: | ---: |
| 3.11 | 1024 × 768 | 9.60 / 16.40 | 3.02 / 4.89 |
| 95 | 1024 × 768 | 9.37 / 16.35 | 3.32 / 12.12 |
| 98 SE | 960 × 540 | 14.58 / 25.22 | 8.42 / 15.49 |
| 98 SE | 1920 × 1080 | 12.69 / 23.46 | 7.87 / 12.89 |

An earlier experiment compared three sampling intervals. The table gives median pointer latency in milliseconds. All builds used the same shipping QEMU and disk for each row.

| Desktop | 16 ms, 96 moves | 8 ms, 48 moves | 4 ms, 96 moves |
| --- | ---: | ---: | ---: |
| 3.11 | 10.5 | 6.6 | 4.4 |
| 95 | 13.3 | 6.6 | 4.3 |
| 98 SE at 960 × 540 | 16.8 | 11.0 | 9.5 |
| 98 SE at 1920 × 1080 | 16.6 | 12.0 | 11.2 |

The 4 ms setting gave the lowest medians. The slowest responses varied. At 1080p the 95th percentile rose from 26.1 to 28.7 ms in this first comparison. The candidate in the first table also checks input routing and display transitions. Different VM loads between experiments can change the absolute times.

For each interval we sent 500 moves over four seconds, then repeated with the left button down. During the drag the median gap between Screen updates fell from 16.0–16.2 to 7.9–8.1 ms. During movement the virtual output still submitted frames about every 16.7 ms. More frequent sampling gives the next frame newer pixels. The presenter used roughly 2–3% of a CPU core during movement before and 3–4% afterward. Short idle samples varied with load. These tests cannot establish battery life.

## What runs on an x86 PC

The 7.4.0 [Windows launch settings](../../hostd/retroboot/winpc.py) selected QEMU's Tiny Code Generator (TCG) directly. The native x86-64 emulator translates guest instructions into blocks of host code, including checks for virtual memory, privileged instructions and interrupts. One virtual processor runs those blocks. Other threads handle work such as devices and display. More host cores cannot split one guest instruction stream. ARM hosts also use TCG and retain the previous display intervals.

| Guest | CPU and RAM | Pointer | Audio | IRQ 0 per second in the desktop test |
| --- | --- | --- | --- | ---: |
| Windows 3.11 | 486, 16 MiB | VMware mouse, PS/2 fallback | SB16 and AdLib | 18 |
| Windows 95 | Pentium, 64 MiB | VMware mouse, PS/2 fallback | SB16 and AdLib | 73 |
| Windows 98 SE | Pentium II, 128 MiB | USB tablet | ES1370 | 199–200 |

We measured these interrupt rates using QEMU’s IRQ counters. The tests kept the RTC on local time, ACPI off on 3.11 and 95 and ACPI on with S3 disabled on 98 SE. The [earlier idle study](../../apps/windows/idle/validation.md) measured guest acknowledgements without display delay. Its 128 MiB translation cache differs from the [512 MiB default](../../hostd/retroboot/platform.py) on PCs with over 2 GiB of memory. In the desktop comparison QEMU reported 59, 198 and about 250 MiB of generated code respectively and zero translation cache flushes.

The raw IDE disk saw at most 1.1 MiB of reads and 125 KiB of writes per desktop session between snapshots. There was no reason here to trade write durability for speed.

All four desktops used standard VGA. QEMU sends changed regions of a shared XRGB8888 buffer to the presenter. Voodoo2 on 95 and 98 is a separate path for supported games. RetroBoot can request host GL when available. The Proxmox VM had no render device and used software 3D. Reducing Windows resolution can reduce redraw work independently of monitor resolution.

### Nested KVM experiment

The shipped x86 binary lists both TCG and KVM. With the actual `-accel tcg,tb-size=512` command, QMP `query-kvm` reported `present=true` and `enabled=false`. The shipping 7.4.0 command never requested KVM. The 7.4.0 image assigns mode 0660 to the KVM device. The guest account lacks membership in its owning group. Firmware support alone would not select KVM.

The Proxmox VM exposed AMD SVM and allowed our privileged test process to use `/dev/kvm`. On separate disk copies we requested `-accel kvm` with the same guest CPU models, confirmed `enabled=true`, typed and saved text, verified the files offline and shut down. Times are approximate seconds from emulator start to the first recognized desktop and from the shutdown action to exit. These were single starts under varying shared load.

| Guest | TCG start / exit | Nested KVM start / exit |
| --- | ---: | ---: |
| 3.11 | 24 / 3 | 106 / 20 |
| 95 | 22 / 4 | 130 / 42 |
| 98 SE at 960 × 540 | 70 / 7 | 162 / 39 |

Under nested KVM, two of 48 pointer moves on 95 and four of 20 scroll requests on 98 missed the 500 ms display deadline. These guests can boot under KVM. This comparison does not establish timing compatibility for games, access to KVM on any specific laptop or performance on bare metal. See the separate direct tests above.

## Proxmox compatibility checks

- In maximized Notepad we scrolled a numbered file, typed 20 characters on each of two passes and saved. After clean shutdown we verified all 40 characters and the original data on all four disks. Typing and wheel latency varied. Pixel comparisons confirmed the first wheel step moved the text three lines and the next restored it.
- At 960 × 540 on 98 SE the first 20 wheel responses per build had medians of 59.8 and 69.6 ms. In a separate test with 80 requests per build and reversed order, the medians were 63.3 and 59.0 ms. At 1080p the repeat went from 63.6 to 60.7 ms but the 95th percentile rose from 112.8 to 123.3 ms. There was no consistent scrolling improvement.
- SkiFree responded to directional input, pause and resume on all three versions. With repeated Down key presses, both builds produced 12 distinct pictures in three seconds of play, one in two seconds of pause and 11–12 in three seconds after resuming. We sampled every 250 ms.
- The DOS Prince of Persia introduction on 3.11 produced changing audio in all 300 complete 20 ms windows. Quake II Test on 98 SE rendered its 640 × 480 demo using software Voodoo2, produced audio and returned to Windows. Loading overlapped the first measurement. The demo was slow on both builds. These checks establish basic game operation only.
- The first candidate ran with the shipping emulator on 3.11 and 95 and with the separate x86 interrupt-poll test build on 98 SE at 960 × 540. Each received a DHCP acknowledgement on isolated PCnet, produced non-silent PCM, saved the edits and exited cleanly. This checks the guest network and audio paths through user-mode networking and WAV capture. External networking, speaker quality and hardware power use remain unmeasured.
- After the wheel change all 33 Linux presenter tests and 28 Windows host service tests passed. The cross-compiled AArch64 presenter kept the original Windows interval in the socket test under QEMU user-mode emulation. These tests ran on the builder. Physical results are listed separately.

## Repeat the measurement

Use a disposable copy of a shipping Deluxe disk and a private test presenter. **Connecting replaces the current Screen viewer.** Close applications and leave the middle of the desktop clear. Do not use a live user's Screen socket.

1. Build the presenter with `meson setup build presenter -Dbuildtype=release` and `meson compile -C build`. Run `meson test -C build --print-errorlogs` to check the input and expiry protocol.
2. Use the same Windows launch profile for both presenters. These tests used a shared 12-vCPU AMD Ryzen AI 9 HX PRO 370 Proxmox VM, the 7.4.0 release at `db49318`, QEMU 11.0.2 `linux-x86-r5` and the 3.11 v4, 95 v4 and 98 SE v6 Deluxe images. We verified each disk hash before boot. We used the QEMU RetroBoot display backend, a private Unix socket, a virtual 1920 × 1080 output at 60 Hz and no physical input. Set the control socket's guest family to `winpc`, select the guest scene and wait for startup to settle. Allow at least 35 seconds after the taskbar appears on 98.
3. Run the [pointer test](../../presenter/tools/windows_latency.py) twice per presenter visit. Pass the path supplied to the test presenter's `--remote-socket`. Switch presenters without restarting Windows, reapply the same configuration and repeat. Use two visits per build, reversing order between desktops. Pool the four arrays of 48 values for each build and report the median and nearest-rank 95th percentile.

```sh
python3 presenter/tools/windows_latency.py "$LAB_SCREEN_SOCKET"
```

The tool alternates between 67% and 49% of the screen width at 60% height with a seeded 35–82 ms pause after each response. It measures to the first changed rectangle intersecting a 36 × 36 region around the destination. Background animation there can invalidate a sample. The tool stops on a display change or a missing response. Set `RB_PRESENT_TRACE=1` for presenter damage and submission times. QEMU's `-trace enable=console_refresh` records changes to its sampling interval.

## Windows 98 SE games on physical displays

The game tests below extend the earlier desktop work. They use a new PC emulator and keep the 7.4.0 Windows 98 SE Deluxe v6 disk as the control. These initial comparisons used separate lab commands. The [subsequent launcher tests](#automatic-acceleration-and-disk-transfers) used the guest account and the new package.

### Measured frame rates

Each rate is from 20 seconds of real-time demo playback at 640 × 480 on the same 1080p 60 Hz outputs. The first three rates count buffer swaps per second. The last two count guest frame sequences per second that reached a completed kernel page flip. We used the installed emulator for the first column and the same newly built binary for both candidate columns.

| PC and game | 7.4.0 TCG | New TCG | Experimental KVM | New TCG flips | KVM flips |
| --- | ---: | ---: | ---: | ---: | ---: |
| X1, Quake II Test | 12.20 | 42.15 | 243.39 | 39.55 | 60.00 |
| X1, Quake III Arena Demo | 6.40 | 18.70 | 123.60 | 18.70 | 60.00 |
| SER9, Quake II Test | 43.10 | 104.60 | 786.42 | 59.15 | 57.90 |
| SER9, Quake III Arena Demo | 23.20 | 46.50 | 124.85 | 45.40 | 60.00 |

Quake II Test can draw hundreds of frames per second, far more than these displays can show. Quake III Arena Demo had a 125 FPS limit for this comparison. These are game swaps during normal play, including rendering and sound. They are different from a timedemo score, a monitor's refresh rate and a guarantee of unique visible images. On 7.4.0 the X1 submitted 49.1 sequences per second in Quake III while the game swapped just 6.4 times per second. Writes to the back buffer repeatedly triggered reads of the unchanged front buffer. The new GL path read the front buffer about once per swap in both games.

The X1 delivered 1,200 guest sequences in each KVM window. Its 95th-percentile flip interval was 16.7 ms and the longest was 33.3 ms. Quake III rendered 119–125 swaps per one-second interval. The SER9 delivered 1,200 Quake III sequences with a longest interval of 16.7 ms. Its Quake II run had a 717 ms gap. During two consecutive 250 ms samples the guest CPU used 249 ms each, with about 35,000 port I/O exits and zero swaps per sample. The GL worker was idle. That SER9 session also produced only 0.26 seconds of recorded PCM during Quake III. The graphics rate alone would have missed both problems.

A repeat on the SER9 with another copy of the same source disk and the same experimental emulator reached 60.0 flips/s in both games, with 20.04 seconds of recorded audio each. We reproduced intermittent short playback during later Ryzen sound tests. We then tested the longer workloads below.

### Tracking a pause during disk writes

For this check we used copies of the [private demo builds](../../apps/windows/win98/quake3/README.md), Deluxe v8 on the X1 and Mega Deluxe v4 on the SER9. Both ran the same experimental KVM build. We launched the installed shortcut, used the menu and started `demo demo001` from the game console. We left its own frame cap alone. The guest desktop was 960 × 540. Gameplay switched to 640 × 480.

In 40 seconds we observed 2,348 different submitted pixel samples on the X1 and 2,346 on the SER9. The longest gaps were **916 ms and 900 ms**. On an instrumented X1 repeat, three consecutive 250 ms intervals had zero new swaps. The vCPU stayed at the same guest instruction, nearly all sampled I/O was on the primary IDE data port (`0x1f0`), QMP block write counts advanced, and recorded audio stopped advancing. Guest disk transfers could block a frame even though the average bandwidth was low.

On disposable copies only, we enabled **DMA** in Windows 98 Device Manager under **Disk drives → GENERIC IDE DISK TYPE95 → Properties → Settings**, shut down, and booted again. We kept the same IDE controller, raw disk format, guest RAM, game settings, firmware and write caching policy. Windows warns that the controller must support DMA. This setting belongs to the disk's Windows installation. The later [factory staging step](#automatic-acceleration-and-disk-transfers) sets it on new copies.

| PC and game with DMA | Seconds | Swaps/s | Distinct samples | Samples/s | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| X1, Quake III | 55 | 90.40 | 3,302 | 60.04 | 16.668 ms |
| SER9, Quake III | 55 | 90.89 | 3,300 | 60.00 | 16.677 ms |
| X1, Quake II | 20 | 245.12 | 1,201 | 60.04 | 16.668 ms |
| SER9, Quake II | 20 | 839.86 | 1,200 | 60.00 | 16.677 ms |

The ThinkPad panel runs at about 60.05 Hz. The 55-second windows included a burst of 210,432 bytes written on each PC, followed by 2,048 more. The X1 logged 23 swaps in the quarter second containing the first burst. Its earlier 48-second run had written 210,432 bytes over roughly a second during the pause. Windows reported DMA in use after the reboot. Both guests produced changing PCM over the full windows, returned to the 960 × 540 desktop, copied a 1 MiB file, and shut down. We checked every byte of each copy offline. These are short, single-machine tests with different boot histories. They do not qualify a disk driver change on other Windows releases or controller configurations.

For the longer tests we used a private diagnostic build of the presenter. To reproduce the pixel check, sample every 64th column of every 64th row from the origin in `trace_submitted_buffer` instead of reading the whole framebuffer. Retain its pitch, offset, bounds, RGB mask and 1 ms observation limit. Tag the results separately from full-buffer hashes. With `RB_PRESENT_TRACE_HASH=1`, join each 30 × 17 grid hash to its kernel flip on the same guest, output and presentation number. Count distinct hashes during the sample interval. A different hash establishes that at least one sampled pixel differs. This measures delivered frames up to the kernel, excluding LCD response. No grid reads run during normal play.

### Desktop input and power during the game comparison

The absolute USB tablet in the x86-64 PC package now requests a 2 ms polling interval instead of 10 ms. Before gameplay we sent 72 desktop pointer moves. Median input-to-flip times on the X1 were 25.5 ms on 7.4.0, 17.8 on new TCG and 12.6 on KVM. On the SER9 they were 23.1, 14.4 and 13.1 ms. We matched 72, 68 and 72 moves on the X1 and 72, 70 and 72 on the SER9. Eight-second quiet package power readings were 1.01, 1.07 and 1.12 W on the X1 and 4.82, 4.95 and 5.06 W on the SER9. These are short checks on fresh desktops. They do not estimate battery life or reproduce the sustained Windows 98 kernel wait on the installed laptop disk.

### Why the paths differ

* **Graphics.** The GL worker sends geometry, textures and shader work to the host GPU. The game's simulation, geometry setup, driver and device commands still cost CPU time. The updated [Voodoo2 renderer](../../emulator/x86/hw_display_voodoo2_gl.c) groups up to 64 consecutive triangles with matching state and texture generations. It keeps at most one asynchronous front-buffer read outstanding and forwards completed frames immediately. Back-buffer-only draws wait for the swap. VGA and software rendering retain their separate paths.
* **GPU time.** A general fragment shader evaluates the Voodoo2 color, texture, fog and depth modes. On x86-64 we compile the same expressions with constant selectors after 256 uses of a mode. Colors, textures and fog data remain variable. The cache tracks 32 modes and makes at most 12 link attempts per device. A miss or failed link uses the original program. With the first guarded KVM buffer on the X1, Quake III averaged 71.2 swaps and 55.85 flips per second. With the hardened buffer and specialized programs, it averaged 123.6 and 60.0. QEMU's Intel render-engine time fell from 76.7% to 34.5% of elapsed time. A separate unguarded buffer check ran at 72.9 swaps/s with a virtual output. These samples show the bottleneck moving as CPU overhead falls.
* **Floating point.** TCG must reproduce the guest x87 register stack, 80-bit values, precision control, rounding and exception flags. An ordinary host double operation can give a different result. A direct x87 experiment that saved and restored host state around each arithmetic operation was expensive. In a synthetic three-term transform on the builder, median time was 239 ns with stock helpers, 1,141 ns with isolated host x87 and 94 ns with the initial integer implementation at 53-bit precision. The [new helpers](../../emulator/x86/target_i386_tcg_rb-x87.h) compute common finite operations with exact significands before guest rounding and defer other cases to SoftFloat. With KVM, ordinary guest x87 instructions execute directly on the processor.
* **TCG device writes.** A translated block can be interrupted and replayed to perform an I/O operation. On x86-64, eligible aligned single stores can stage incomplete vertex data without replay. Packet completions, read operations, other devices, instruction counting and plugin instrumentation use the existing path. In separate offscreen presenter trials, Quake III on the X1 rose from 9.0 FPS with batching and readback changes to 12.85 with the first x87 changes and 17.15 with the staging change. The SER9 went from 27.0 to 36.6 to 46.75. Later dispatch changes and physical runs are included in the table.
* **Mac comparison.** The [PowerPC build](../../emulator/manifests/sources.lock.json) already optimizes common scalar and AltiVec floating-point operations. Its ATI path can consume indexed geometry in buffers. The Windows guest submits 3dfx command words through PCI and uses x87. Matching host and guest instruction sets does not bypass either the CPU translator or the emulated graphics interface. We did not rerun Mac benchmarks in this comparison.

### KVM limits

Direct execution still exits for device access. Coalescing ordinary Voodoo2 command writes on the SER9 left 6.56 million total KVM exits in 20 seconds of Quake III and only 5.15 swaps per second. The experimental [ordered command buffer](../../emulator/x86/hw_display_voodoo2.c) maps RAM over just the active FIFO. The Windows driver selected 253,952 bytes. The emulator consumes groups of words on device access using the existing packet decoder. This removes the per-word trap for writes inside the window. Port I/O still accounts for most remaining exits.

The emulator option defaults off. The launcher can request it for a qualified PC. It requires an x86-64 KVM host, one virtual CPU, a freshly enabled automatic FIFO, one writer storing ordered full words, complete packets before STATUS reads, a local jump back to the start and no reads of the mapped words. Out-of-window writes and unsupported headers disarm the mapping for subsequent accesses. Already malformed or overwritten commands cannot be reconstructed. Subword and out-of-order stores inside mapped RAM cannot be detected reliably. Validate each driver before broader use. Do not use this option with arbitrary guest drivers or for migration.

On the AMD system KVM presented an AMD vendor string for the Pentium II. The Windows 98 Glide driver faulted at the 3DNow! FEMMS instruction. The same guest reached gameplay with the Intel vendor string used by the translated Pentium II. We reproduced the vendor difference and the fault under nested AMD virtualization. The nested test used software GL and cannot predict hardware frame rates. Windows 95 startup on the X1 and the earlier wheel and timing results rule out a blanket switch to KVM.

### Repeating the game checks

1. Use a verified disposable Deluxe v6 copy, a 960 × 540 desktop, 128 MiB RAM, one Pentium II, standard VGA, restricted PCnet, ES1370 WAV capture and the installed 7.4.0 firmware. Add the [demo files](../../apps/windows/win98/quake3/README.md) to the copy. Keep the installed 3dfx DLLs. Use a private QMP socket, one active output and a test presenter with `RB_PRESENT_TRACE=1`.
2. For the translated comparison use `-accel tcg,tb-size=512 -cpu pentium2 -device voodoo2,id=v2,gl=on,addr=0x3`. For the separate lab experiment use `-accel kvm` and add `x-ordered-fifo=on` to that device, with `-cpu pentium2,vendor=GenuineIntel` on AMD. Check QMP's KVM status, the hardware renderer name and the ordered FIFO activation log. These direct test commands selected one accelerator. The new launcher can fall back to TCG during startup.
3. Start Quake II Test in its own directory with `q2test.exe +set vid_ref gl +set gl_driver 3dfxgl +set s_volume 0.5`. Let the built-in demo play. Start Quake III in its own directory with `quake3.exe +set r_glDriver 3dfxvgl +set r_mode 3 +set com_introplayed 1 +set logfile 2 +set s_volume 0.5 +set com_maxfps 125 +demo demo001`. Use Quake II first for TCG and Quake III first for KVM. Quit each game through the console and confirm Windows returns before shutting down.
4. After the scene loads, sample every 250 ms on the presenter host. The original 7.4.0 control comparison waited for at least 10 swaps and 16,000 drawn triangles above the starting counters. Later trials waited for 40 and 42,000. We checked captures and periodically sampled image hashes. The [frame tool](../../presenter/tools/windows_frames.py) joins guest submits and completed DRM flips by guest and presentation number, counts a sequence once and checks the output epoch and monotonic clock. It excludes input hardware and panel response. Small variations in demo start, load and temperature affect the results.

```sh
python3 presenter/tools/windows_frames.py "$LAB_QMP_SOCKET" --trace "$LAB_PRESENTER_LOG" --seconds 20
```

### Compatibility checks on this build

The [x87 tests](../../emulator/tests/x87/check.py) compared 33,405,288 helper results, flags and stack positions across 12 precision and rounding combinations. A [standalone test BIOS](../../emulator/tests/x87/boot.py) produced identical bytes for 6,144 records on shipping and candidate TCG. The [FIFO test](../../emulator/tests/check_x86_fifo.py) observed 31 instruction rewinds under instruction counting and 27 in real time. The [KVM test](../../emulator/tests/check_ordered_fifo.py) exercised partial writes, wrap, marker-valued data, invalid streams, mode changes and the single-CPU guard. [GL checks](../../emulator/tests/qtest_voodoo2.py) compared the complete synthetic frame before and after shader specialization and checked color changes, front/back ordering, resize and reset on Intel, AMD and software GLES. These checks do not cover every texture or blend mode.

On Proxmox the final TCG build completed 48 moves, 20 scroll requests, a drag, a verified 20-character save and clean shutdown on each of 3.11, 95 and 98 SE. All three received DHCP acknowledgements and produced non-silent PCM. The DOS Prince of Persia introduction changed all 299 sampled 20 ms audio windows. The tests used a recording backend and isolated networking. Speaker quality and external connectivity were outside this test. The earlier ARM presenter test used user-mode emulation. ARM hardware was not tested.

## Automatic acceleration and disk transfers

The [Windows launch policy](../../hostd/retroboot/winpc_accel.py) applies at the point where the launcher has verified the package and can grant the guest process access to KVM. The original launch document contains the portable TCG command. Check the running process, the `winpc_accelerator` lifecycle record or the `accelerator` field of guest status for the active backend. QMP `query-kvm` distinguishes support in the binary (`present`) from use in this VM (`enabled`).

With this package, the launcher can prepend `-accel kvm` to the existing `-accel tcg,tb-size=512`. It preserves the TCG buffer selected for the host. It adds the KVM device group only to the verified x86 emulator child after probing audio, leaving the guest account and all other services unchanged. The test processes ran as UID 988 on both PCs. The guest still sees one Pentium II with the Intel vendor ID. The Voodoo2 command buffer is enabled only for the hardware GL device in its normal slot. It has no effect when QEMU falls back to TCG.

Automatic selects KVM for the new Windows 98 SE Base v4, Deluxe v9 and Mega Deluxe v5 images on supported hosts. They request IDE DMA on first boot. This choice follows the factory template ID, without probing or editing the guest registry. The older Base v3, Deluxe v6–v8 and Mega Deluxe v2–v4 images use TCG unless their owner selects **Prefer hardware virtualization** in [PC Options](../manual/14-windows-311-95-98.md#choosing-the-windows-98-se-processor-mode). This avoids introducing the measured port I/O stall on existing disks. Verify new template IDs and driver revisions before extending the list.

The package must advertise `x86-kvm-ordered-fifo-1`. The launch checks Linux x86-64, VMX or SVM, the hypervisor flag, the KVM device type, ownership and permissions, the PC source and the processor model. Booting from installation media, using a custom guest, changing the CPU, using software Voodoo2, adding developer arguments or selecting Compatibility retains TCG. An operator can set `RETROBOOT_WINPC_ACCEL=tcg` in the guest launcher environment to disable KVM. The automatic fallback handles accelerator initialization errors. A guest that hangs later needs a restart in Compatibility.

On the Proxmox builder the processor exposed SVM and the hypervisor flag. The automatic probe returned no KVM group. The [synthetic device test](../../emulator/tests/check_ordered_fifo.py) explicitly ran both the nested KVM path and a missing-device fallback. It also checked a partial command followed by FIFO reinitialization. The first new packet was lost before the parser reset fix. The combined build with the separate idle changes accepted the CPU poll option with KVM. These are compatibility checks. The builder has no hardware render node.

### Physical guest launcher checks

On December 17 we ran the rebuilt guest launcher with a private package and disposable copies of the shipping 98 SE Deluxe v6 disk. Both machines used a 960 × 540 desktop, 640 × 480 games and a 1920 × 1080 physical output. The lab supplied restricted networking, separate sockets and WAV recording. The timings below cover the same demo scenes and pixel grid sampling described above. Quake III had a 125 fps cap. The DMA pass included a second audio measurement through RetroBoot's local guest audio socket.

| PC | Game | Seconds | Swaps/s | Changed grid samples | Longest change interval | Stream audio seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| X1 | Quake III | 55 | 123.80 | 3,303 | 16.67 ms | 55.08 |
| SER9 | Quake III | 55 | 124.95 | 3,300 | 16.68 ms | 55.08 |
| X1 | Quake II | 20 | 236.44 | 1,201 | 16.67 ms | 20.08 |
| SER9 | Quake II | 20 | 823.16 | 1,200 | 16.68 ms | 20.07 |

The original 20-second programmed I/O controls also reached 59.95–60.00 changes per second. Neither short control included the large write. In the longer DMA runs, **both PCs wrote 210,432 bytes in a 250 ms sample with 31 swaps and 45,056 bytes of stereo PCM**. The longest gap between PCM packets was 16.0 ms. Audio timing is measured from sample counts, with small differences from packet boundaries, mixing and the guest sound clock. No ES1370 lost interrupt events were recorded. Windows reported active DMA only on the staged copies. Each run wrote and read back a 1 MiB file after gameplay and shut down through ACPI.

### Windows 95 and Windows 3.11

We used the original disks as controls and changed DMA through Device Manager on separate copies. For the Windows 95 transfer test, three sequential 16 MiB reads used 64 KiB ReadFile calls. The host measured time from starting the read to observing the requested byte count through QMP. The guest timed the reads independently and verified byte counts and endpoint sums. These are single matched pairs with warm host caches.

| Windows 95 Deluxe | Programmed I/O, host / guest | DMA, host / guest |
| --- | ---: | ---: |
| X1 | 7,801 / 7,698 ms | 325 / 218 ms |
| SER9 | 2,375 / 2,284 ms | 175 / 68 ms |

In separate traced boots with DMA the X1 issued 2,245 IDE DMA reads and 338 writes. The SER9 issued 2,198 and 313. The controls issued none. Both PCs saved 20 Notepad keystrokes, scrolled with the wheel, played startup audio and obtained a DHCP lease. SkiFree produced 12, 1 and 12 different pictures across the run, pause and resume samples. We found no comparable desktop speedup. Windows 95 with direct KVM stayed at the splash screen through the 55-second observation on both PCs.

Windows 3.11 uses the existing DOS disk path. Direct KVM took 27.9 and 23.4 seconds to reach the desktop, versus 18.0 and 16.4 with shipping TCG. Both KVM guests could save a document, but SkiFree produced just one picture in each phase. Moving interrupt handling out of the kernel on the X1 or using split handling on the SER9 restored movement. Both still took longer to boot and consumed about a full CPU core while paused. The updated TCG runs reached the desktop in 16.5 and 16.4 seconds and produced 12, 1 and 12 pictures. Both older profiles retain translation.

The [Windows 95](../../apps/windows/win95/dma/README.md) and [Windows 98 SE](../../apps/windows/win98/dma/README.md) staging tools use separate controller identities. Both require verified unbooted inputs and a new output directory. The registry setting applies to the primary IDE master. Existing machines are never edited by hostd. The private 95 Base v4 image needs the new launcher PCI ordering to match its installed drivers.

### Other Windows 98 SE games

We used disposable Deluxe and Mega Deluxe disks on the same physical PCs. The game checks here used a private virtual output on each host. The physical output checks above used a separate session. For the functional tests, launch the game using its installed link and working directory, capture the menu and game screen, exercise controls, collect PCM sample counts and check whether Windows can resume. We sampled changing pictures at 10 Hz and read the Voodoo2 counters independently. Some functional tests ran side by side. Their counts show motion and game state, not standalone throughput.

* **Need for Speed II SE.** The first KVM build stopped at 5,657 draws and returned to Windows on both machines. TCG with the same disk reached the race. Glide temporarily clears bit 9 of FBI_INIT7 while accessing the framebuffer. This discarded the ordered command mapping. The corrected device suspends it, then resumes only at a matching empty packet boundary with unchanged pointers. An unexpected command cancels the resume. In a nested KVM diagnostic, swaps 1–15 took 1,232,006 additional MMIO exits before the correction and 158 afterward. The driver's earlier initialization reads still cost about 46 seconds on that nested system. On the physical X1 and SER9, both corrected KVM runs showed a moving race, produced sound, responded to Escape and shut down. All 61 pictures differed during a six-second race sample on each.
* **Grand Theft Auto 2.** We reached the 800 × 600 street scene but recorded no game PCM under either KVM or TCG. Removing only the registry value `HKLM\\SOFTWARE\\DMA Design Ltd\\GTA2\\Debug\\skip_audio` restored playback. Setting it to zero still suppressed sound. A separate test removing only the 3D sound preference failed. The [first-boot import](../../apps/windows/win98/dma/stage.py) now removes the debug value on the game editions. Both processor modes produced about five seconds of stereo output and 152 swaps over five seconds on each PC. Each reached the pause menu, returned to the desktop and exited cleanly. Each disk reported active DMA and a DHCP lease.
* **LEGO Island.** We entered a name, selected a destination by dragging a character, saw the street animation, returned to the information center and quit. All 51 samples in five seconds changed and the audio stream advanced for five seconds on both PCs. The Voodoo2 GL draw counter did not advance. This checks the game but cannot establish host 3D acceleration.
* **Desktop games.** SkiFree on both TCG and KVM produced 31 different pictures in three seconds, one or two while paused and 20–21 in two seconds after resuming. JezzBall, Chip’s Challenge, Rodent’s Revenge, Pipe Dream and Indiana Jones and His Desktop Adventures responded to input. We also moved and dropped blocks in Tetris. With Yoda Stories, closing while the opening instructions were visible could trigger an error in both modes. Dismissing the instructions first allowed movement and a clean return to Windows in the KVM checks. These are short checks, without full playthroughs.
* **Hover! and DOS games.** After accepting the 256-color warning, Hover! reached the arena, responded to steering and produced 41 different pictures and about four seconds of sound in four seconds on both PCs. DOOM entered the first level, moved and fired. Commander Keen 4 reached the world map under KVM on both PCs. The initial scripted exit landed in the sound menu and blocked shutdown. We tested quitting separately. No game PCM appeared on the Windows 98 AudioPCI trace for these two DOS titles in the final checks. DOS sound remains unverified.

### Audio checks

The disk-write pause and the occasional loss of sound at high game rates have different signatures. We repeated the 125 FPS Quake III test with the actual ALSA playback device, recorded the guest audio socket and enabled QEMU’s `es1370_*` trace. On one SER9 boot, the game kept rendering at 125 swaps/s but the stream carried only 0.31 and 0.13 seconds of samples in two 20-second windows. Quake II produced 20.03 seconds immediately afterward. The trace shows the guest reprogramming the playback buffer after short runs of interrupts, without a reported lost interrupt. This places the interruption before speaker output. The exact guest trigger is still unknown.

On the same SER9, four further 20-second runs at the default 10 ms audio period and four at 4 ms all produced full streams. This does not establish a benefit from changing the timer. The default stays unchanged. With the normal game shortcut and automatic KVM, the X1 and SER9 averaged 89.35 and 90.91 swaps/s with 54.95 and 55.02 seconds of streamed audio in 55 seconds. A second boot produced 19.98 and 20.05 seconds in 20 seconds. These tests measure samples reaching RetroBoot and check the playback device state. They do not assess the speakers by ear.

### Final private factory disks on physical displays

This last run used the corrected private Deluxe v9 disk on the ThinkPad and Mega Deluxe v5 on the SER9. We matched the full expanded disk hashes before launching disposable copies. Each used the new package through the guest launcher with **Automatic**, confirmed KVM in QMP, host OpenGL and the ordered FIFO, and reported active IDE DMA. We kept the normal Quake III shortcut and used the same real-time scenes and physical display grid test. Both games ran at 640 × 480 on 1920 × 1080 outputs. The 7.4.0 comparison above used the shipping Deluxe disk and a higher Quake III cap.

| PC | Game | Game swaps/s | Changed samples at display | Changes/s | Longest gap | Audio seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| X1 | Quake III | 89.98 | 3,303 | 60.05 | 16.67 ms | 55.00 |
| SER9 | Quake III | 90.91 | 3,300 | 60.00 | 16.68 ms | 54.98 |
| X1 | Quake II | 238.56 | 1,199 | 59.95 | 49.96 ms | 20.01 |
| SER9 | Quake II | 814.11 | 1,200 | 60.00 | 16.68 ms | 20.02 |

Every sampled flip had a different grid hash. The ThinkPad had one Quake II gap beginning 469 ms into the sample. The next damage event arrived 39 ms after the previous flip. The enclosing quarter-second sample had a 32 KiB read, no disk writes and continuous audio. The cause is unresolved. Each system responded to 20 scroll requests and 20 keystrokes before gameplay, saved the exact text, returned to Windows after both games, copied and verified a 1 MiB file and shut down normally.

On the Proxmox builder, one parallel TCG launch of the new Deluxe disk produced Windows exception 0E during startup. Three subsequent solo cold boots on the same verified image and a solo run of the unmodified source reached the desktop. The cause of the first failure is unknown. We also saw small triangular gaps at GTA2 scene edges in both processor modes, including on the earlier image. The [older game capture](../images/manual/win98-deluxe-gta2.png) shows similar gaps. The sound correction does not address them.
