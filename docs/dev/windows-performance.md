# Windows desktop latency on x86 PCs

A Windows pointer move can wait for the guest mouse driver, for QEMU to sample VGA memory and for the presenter to submit the frame. The change in [the presenter](../../presenter/src/presenter.c) shortens the second wait. It works with existing disks.

On x86-64, when Windows is visible and taking input, the presenter asks QEMU to check the screen every 4 ms during input and for 120 ms afterward. The deadline expires even if the guest stops drawing. The normal interval is 16 ms. [QEMU](../../emulator/patches/retroboot-display-idle-refresh.patch) still backs off to 100 ms after a second without drawing or input. Console traces showed all three intervals. No guest timer, frame rate setting, disk image or driver changed.

## Pointer response

The test measured milliseconds from sending a pointer position to receiving changed pixels at that position on the presenter's local Screen socket. The same running guest used both the 7.4.0 presenter and the new build. Each cell gives the median and 95th percentile of 192 moves. This excludes USB hardware, browser and network delays, physical scanout and panel response.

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

The 4 ms setting gave the lowest medians. The slowest responses varied. At 1080p the 95th percentile rose from 26.1 to 28.7 ms in this first comparison. The final build also checks input routing and display transitions. Different VM loads between experiments can change the absolute times.

For each interval we sent 500 moves over four seconds, then repeated with the left button down. During the drag the median gap between Screen updates fell from 16.0–16.2 to 7.9–8.1 ms. During movement the virtual output still submitted frames about every 16.7 ms. More frequent sampling gives the next frame newer pixels. The presenter used roughly 2–3% of a CPU core during movement before and 3–4% afterward. Short idle samples varied with load. These tests cannot establish battery life.

## What runs on an x86 PC

[Windows launch settings](../../hostd/retroboot/winpc.py) select QEMU's Tiny Code Generator (TCG) directly. The native x86-64 emulator translates guest instructions into blocks of host code, including checks for virtual memory, privileged instructions and interrupts. One virtual processor runs those blocks. Other threads handle work such as devices and display. More host cores cannot split one guest instruction stream. ARM hosts also use TCG and retain the previous display intervals.

| Guest | CPU and RAM | Pointer | Audio | IRQ 0 per second in the desktop test |
| --- | --- | --- | --- | ---: |
| Windows 3.11 | 486, 16 MiB | VMware mouse, PS/2 fallback | SB16 and AdLib | 18 |
| Windows 95 | Pentium, 64 MiB | VMware mouse, PS/2 fallback | SB16 and AdLib | 73 |
| Windows 98 SE | Pentium II, 128 MiB | USB tablet | ES1370 | 199–200 |

We measured these interrupt rates using QEMU’s IRQ counters. The tests kept the RTC on local time, ACPI off on 3.11 and 95 and ACPI on with S3 disabled on 98 SE. The [earlier idle study](../../apps/windows/idle/validation.md) measured guest acknowledgements without display delay. Its 128 MiB translation cache differs from the [512 MiB default](../../hostd/retroboot/platform.py) on PCs with over 2 GiB of memory. In the desktop comparison QEMU reported 59, 198 and about 250 MiB of generated code respectively and zero translation cache flushes.

The raw IDE disk saw at most 1.1 MiB of reads and 125 KiB of writes per desktop session between snapshots. There was no reason here to trade write durability for speed.

All four desktops used standard VGA. QEMU sends changed regions of a shared XRGB8888 buffer to the presenter. Voodoo2 on 95 and 98 is a separate path for supported games. RetroBoot can request host GL when available. The lab had no render device and used software 3D. Reducing Windows resolution can reduce redraw work independently of monitor resolution.

### KVM experiment

The shipped x86 binary lists both TCG and KVM. With the actual `-accel tcg,tb-size=512` command, QMP `query-kvm` reported `present=true` and `enabled=false`. There is no attempt to start KVM or automatic switch after failure. The 7.4.0 image assigns mode 0660 to the KVM device. The guest account lacks membership in its owning group. Firmware support alone would not select KVM.

The Proxmox VM exposed AMD SVM and allowed our privileged test process to use `/dev/kvm`. On separate disk copies we requested `-accel kvm` with the same guest CPU models, confirmed `enabled=true`, typed and saved text, verified the files offline and shut down. Times are approximate seconds from emulator start to the first recognized desktop and from the shutdown action to exit. These were single starts under varying shared load.

| Guest | TCG start / exit | Nested KVM start / exit |
| --- | ---: | ---: |
| 3.11 | 24 / 3 | 106 / 20 |
| 95 | 22 / 4 | 130 / 42 |
| 98 SE at 960 × 540 | 70 / 7 | 162 / 39 |

Under nested KVM, two of 48 pointer moves on 95 and four of 20 scroll requests on 98 missed the 500 ms display deadline. These guests can boot under KVM. This comparison does not establish timing compatibility for games, access to KVM on any specific laptop or performance on bare metal.

## Compatibility checks

- In maximized Notepad we scrolled a numbered file, typed 20 characters on each of two passes and saved. After clean shutdown we verified all 40 characters and the original data on all four disks. Typing and wheel latency varied. Pixel comparisons confirmed the first wheel step moved the text three lines and the next restored it.
- At 960 × 540 on 98 SE the first 20 wheel responses per build had medians of 59.8 and 69.6 ms. In a separate test with 80 requests per build and reversed order, the medians were 63.3 and 59.0 ms. At 1080p the repeat went from 63.6 to 60.7 ms but the 95th percentile rose from 112.8 to 123.3 ms. There was no consistent scrolling improvement.
- SkiFree responded to directional input, pause and resume on all three versions. With repeated Down key presses, both builds produced 12 distinct pictures in three seconds of play, one in two seconds of pause and 11–12 in three seconds after resuming. We sampled every 250 ms.
- The DOS Prince of Persia introduction on 3.11 produced changing audio in all 300 complete 20 ms windows. Quake II Test on 98 SE rendered its 640 × 480 demo using software Voodoo2, produced audio and returned to Windows. Loading overlapped the first measurement. The demo was slow on both builds. These checks establish basic game operation only.
- The final presenter ran with the shipping emulator on 3.11 and 95 and with the separate x86 interrupt-poll test build on 98 SE at 960 × 540. Each received a DHCP acknowledgement on isolated PCnet, produced non-silent PCM, saved the edits and exited cleanly. This checks the guest network and audio paths through user-mode networking and WAV capture. External networking, speaker quality and hardware power use remain unmeasured.
- All 32 Linux presenter tests and 28 Windows host service tests passed. The cross-compiled AArch64 presenter kept the original Windows interval in the socket test under QEMU user-mode emulation. No ARM board or physical laptop was tested here.

## Repeat the measurement

Use a disposable copy of a shipping Deluxe disk and a private test presenter. **Connecting replaces the current Screen viewer.** Close applications and leave the middle of the desktop clear. Do not use a live user's Screen socket.

1. Build the presenter with `meson setup build presenter -Dbuildtype=release` and `meson compile -C build`. Run `meson test -C build --print-errorlogs` to check the input and expiry protocol.
2. Use the same Windows launch profile for both presenters. These tests used a shared 12-vCPU AMD Ryzen AI 9 HX PRO 370 Proxmox VM, the 7.4.0 release at `db49318`, QEMU 11.0.2 `linux-x86-r5` and the 3.11 v4, 95 v4 and 98 SE v6 Deluxe images. We verified each disk hash before boot. We used the QEMU RetroBoot display backend, a private Unix socket, a virtual 1920 × 1080 output at 60 Hz and no physical input. Set the control socket's guest family to `winpc`, select the guest scene and wait for startup to settle. Allow at least 35 seconds after the taskbar appears on 98.
3. Run the [pointer test](../../presenter/tools/windows_latency.py) twice per presenter visit. Pass the path supplied to the test presenter's `--remote-socket`. Switch presenters without restarting Windows, reapply the same configuration and repeat. Use two visits per build, reversing order between desktops. Pool the four arrays of 48 values for each build and report the median and nearest-rank 95th percentile.

```sh
python3 presenter/tools/windows_latency.py "$LAB_SCREEN_SOCKET"
```

The tool alternates between 67% and 49% of the screen width at 60% height with a seeded 35–82 ms pause after each response. It measures to the first changed rectangle intersecting a 36 × 36 region around the destination. Background animation there can invalidate a sample. The tool stops on a display change or a missing response. Set `RB_PRESENT_TRACE=1` for presenter damage and submission times. QEMU's `-trace enable=console_refresh` records changes to its sampling interval.
