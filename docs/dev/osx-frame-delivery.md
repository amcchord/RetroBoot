# Mac OS X desktop frame delivery

## Measuring a moving Finder window

Use a disposable guest and private trace files on the machine driving the display. The trace contains pixel samples. Keep it and the guest media out of source control. The [benchmark](../../presenter/tools/finder_drag.py) needs a free guest QMP control socket, Python 3 and an active absolute tablet. Use a second QMP socket for event monitoring. It drives a real window.

1. Use one unrotated display with page flipping. Set **Sharp** at 1×. A centered 1× viewport works. Record the mode in **System Preferences → Displays** and the actual viewport from the presenter. Check the guest driver in System Profiler or the I/O Registry and confirm the renderer in the emulator log. Keep the disk overlay, guest process, power profile, guest size, memory, CPU count, scale and output fixed across a pair.
2. Open one Finder window over a blue desktop. For the 1920×1080 example, put its left edge near x=191 and its title bar under (350, 84). Pick a row through its gray frame or white sidebar, clear of icons, other windows and the cursor. Use the native guest coordinates. Start the 64 samples one to three steps before that edge. The step must equal the distance moved per input. Check the row and both ends of the trajectory before comparing results.
3. Start the lab presenter with the environment below, redirecting stderr to a fresh file for each run. Use the normal Mac OS X startup style and wait for Finder and all fades to settle. Close Remote Screen and keep other input idle. Reconnect the same QEMU instance to each presenter. Do not mix two presenter runs in one trace.

```sh
export RB_PRESENT_TRACE=1
export RB_PRESENT_TRACE_ROW=183,330,12,64
```

4. Run the driver **on that host**. It uses the same monotonic clock as the presenter, waits for one warmup sweep and a pause, then issues 60 absolute moves per second for five two-second cycles. Collect the trace through the last flip before analysis. Alternate the order of the two builds.

```sh
python3 presenter/tools/finder_drag.py drag "$GUEST_QMP" >moves.json
python3 presenter/tools/finder_drag.py report moves.json presenter.trace
```

For a 1024×768 guest with a window starting at x=119, use `114,330,7,64` and add `--width 1024 --height 768 --step 7 --cycles 3` to the drag command. For 800×600 use `115,330,5,64` and a five-pixel step. For horizontal live resize, start the pointer on the lower right grip and sample the right edge through the gray toolbar. Here the grip was at (968, 508) and the right edge near x=976. Use `948,120,12,64`, add `--x 968 --y 508 --cycles 3` to the drag command and `--right` to the report command.

## What the numbers mean

- Input starts immediately before the QMP socket write. This excludes the physical mouse, input routing and the presenter's normal wake on input. The endpoint is the kernel timestamp for the page flip whose **submitted buffer** shows the changed window position. Scanout within a refresh and panel response are outside this measurement.
- The report checks output and presenter epochs, CRTC, guest process, sequence, geometry, clock agreement and cursor exclusion. QMP bypasses presenter pointer tracking, so the trace's local input qualification flag will be false. The benchmark checks for zero presenter input events and keeps the known drag trajectory at least 64 rows away from the samples. The color test assumes a calibrated gray window on blue. Inspect the sample row when changing themes or layouts.
- An input must match a unique position in the preceding 250 ms and precede the associated damage message. Reversals with two possible inputs are excluded from latency statistics. Count every change independently, including unmatched ones. A repeat means the sampled edge stayed still on another flip. The kernel sequence also counts intervening refreshes without a flip. Holds are measured between successive changes.
- Input to damage includes guest scheduling, emulation, rendering, framebuffer synchronization and the display backend. Damage is the presenter's receipt of the **last** damage sequence used for that submission. It can include other drawing. Damage to flip includes composition, any wait, copying, submission and display synchronization. Percentiles are nearest ranks calculated independently. They do not add.

## Hardware comparison

The physical test used a Ryzen AI 9 HX 370, Radeon 890M, an unrotated native 1920×1080 HDMI output at 60 Hz and the installed RetroBoot 7.2.3 debug image. Both sides used the shipped emulators, the same running guest and disposable copy-on-write overlays over verified catalog images. Only the presenter changed. Candidate presenters used release-mode Meson builds from the public source at `5dcd171`. The Mac was offline, guest audio went to WAV and the local display tests had no viewer. The AMD P-state driver used the powersave governor with performance preference and automatic GPU clocks. The host was on AC.

Both Mac models used 2 GiB and TCG. The G4 used a 7400 and the G5 used two 970fx CPUs. G4 Radeon runs used Mesa radeonsi on the hardware render node with EGL and OpenGL ES 3.2. G5 Radeon 9800 used desktop OpenGL 4.6 on the same GPU. The guest checks found ATIRadeon 3.4.2 on Panther, ATIRadeon 4.1.8 on both G4 Tigers, and ATIRadeon9700 4.1.8 on G5. Tiger reported Quartz Extreme support on Radeon, with Core Image also supported on the G5. Standard used QEMU VGA. Jaguar and Panther showed the NDRV framebuffer in the registry. Both Standard Tigers reported no Quartz Extreme.

### Where frames waited

In a separate instrumented 1080p G4 Tiger Period run, median composition took 0.21 ms and the back-buffer flush including commit took 0.22 ms. Their p99 values were 0.31 and 0.30 ms. The Radeon counters advanced by 11,427 draws and 501 2D readbacks around the ten-second sweep. These counts do not isolate time spent reading back pixels. Changing just the requested guest interval from 16 to 8 ms raised damage messages from 62 to 97 per second, yet median damage-to-flip time only moved from 23.6 to 22.0 ms.

The presenter can have one outstanding flip. Submitting immediately after the last flip often committed an old window position for almost a full refresh. In one matched G4 pair, median submission-to-flip time dropped from 16.86 to 3.03 ms. During motion the presenter now aims to begin copying 3–4 ms before the next predicted refresh. The prediction uses one recent monotonic KMS timestamp. An absent, stale or implausible timestamp causes immediate submission under the normal rate limit. The original refresh policy applies outside the active single-output desktop. Two updates less than 40 ms apart enable 8 ms sampling until 100 ms after the last close pair.

An initial version delayed only flips carrying new guest damage. On the G5 a ten-second run had 241 flips without fresh damage. Those flips were submitted a median 10.7 ms early and could block a subsequent window update. The next version also timed cursor-only flips during motion. The stationary desktop retains its original schedule.

### Native-resolution drag after cursor pacing

Each entry compares 7.2.3 → candidate `e4e8baa`. The two native Tiger Period guests were running. Only one moved at a time. Three ten-second runs per build used alternating pair order. Latencies are medians of per-run percentiles in milliseconds. Counts are totals over 1,800 input moves per build.

| Tiger Period | Input p50 | p95 | p99 | Input to damage p50 | Damage to flip p50 | Matched changes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G4 Radeon | 48.3 → 35.6 | 64.4 → 36.0 | 64.7 → 39.4 | 28.4 → 26.5 | 23.6 → 9.0 | 1295 → 1426 |
| G5 Radeon 9800 | 95.3 → 61.7 | 112.4 → 78.3 | 112.8 → 78.5 | 68.9 → 56.4 | 25.2 → 11.5 | 1066 → 1075 |

| Tiger Period | Changed positions | Flips repeating a position | Refreshes without a flip | Change interval p95 / p99 (ms) | Longest hold (refreshes) |
| --- | ---: | ---: | ---: | ---: | ---: |
| G4 Radeon | 1431 → 1586 | 360 → 205 | 3 → 3 | 33.3 / 33.4 → 33.3 / 33.3 | 3 → 3 |
| G5 Radeon 9800 | 1172 → 1180 | 624 → 595 | 1 → 21 | 33.3 / 33.4 → 33.4 / 33.4 | 3 → 3 |

The G5 delivered a similar number of changes sooner. One candidate G5 run had 16 refreshes without a flip and a 50 ms p99 interval. A single run can land on a different phase of the input, guest and display clocks. The G5 input medians ranged from 95.2–96.9 ms on the baseline and 60.6–67.5 ms on the candidate. For G4 the ranges were 47.8–57.2 and 34.8–38.9 ms. The sample does not establish a universal gain or a sustained 60 fps desktop.

| Tiger Period | Emulator CPU | Presenter CPU | GPU graphics engine | AMD PPT |
| --- | ---: | ---: | ---: | ---: |
| G4 Radeon | 74.8% → 76.3% | 3.1% → 3.4% | 3.34% → 3.55% | 7.59 → 7.62 W |
| G5 Radeon 9800 | 203.4% → 199.7% | 6.6% → 6.1% | 4.26% → 4.13% | 12.54 → 12.75 W |

CPU is process time with 100% per core. GPU activity is the emulator's DRM graphics-engine time. Samples were about 150 ms apart. The median clock reported for the CPU running the busiest emulator thread was 4.37 GHz on both builds. Peak Tctl was under 50 °C during these final pairs. No thermal event appeared in the kernel log. PPT is device telemetry. These short runs cannot rule out throttling during longer use or establish wall power or battery life.

### Other modes and controls

The earlier comparisons below used the same sampling policy and one pending flip, before adding the explicit idle wakeup and timing cursor-only commits. The trace showed fresh damage between every pair of consecutive flips in these G4 and Standard drag runs. The first row used three ten-second runs per build. The others used three six-second runs per build, with other test desktops idle. A pair with the G5 window outside the observation row was discarded and repeated. Different rows have different workloads and guest modes.

| System and actual guest size | Input p50 | p95 | p99 | Changed positions | Repeated positions | Change interval p95 / p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G4 Tiger Period Radeon 1920×1080 | 50.6 → 33.4 | 61.7 → 46.0 | 67.4 → 46.1 | 1385 → 1476 | 404 → 298 | 33 / 33 → 33 / 33 |
| G4 Tiger Deluxe Radeon 1920×1080 | 44.5 → 43.4 | 61.1 → 43.9 | 61.2 → 43.9 | 879 → 896 | 194 → 165 | 33 / 33 → 33 / 33 |
| G4 Panther Radeon 800×600 | 51.0 → 33.9 | 52.0 → 34.3 | 52.1 → 34.3 | 1021 → 998 | 48 → 61 | 17 / 33 → 33 / 33 |
| G4 Panther Standard 1024×768 | 61.1 → 37.6 | 76.9 → 52.5 | 78.2 → 54.3 | 874 → 870 | 198 → 201 | 33 / 33 → 33 / 33 |
| G4 Tiger Period Standard 1024×768 | 60.7 → 46.4 | 77.3 → 48.2 | 77.4 → 63.3 | 882 → 903 | 189 → 171 | 33 / 33 → 33 / 33 |
| G5 Tiger Period Standard 800×600 | 51.0 → 33.3 | 54.9 → 33.6 | 54.9 → 33.7 | 1033 → 1051 | 41 → 19 | 17 / 33 → 17 / 33 |
| G5 Tiger Period Radeon 9800 1920×1080 | 91.7 → 69.0 | 108.7 → 82.5 | 108.8 → 85.9 | 699 → 693 | 376 → 383 | 33 / 33 → 33 / 50 |

The Panther Radeon sweep traded some smoothness for response time. The initial G5 change also worsened the p99 interval. This prompted the additional G5 work above. A single Panther **Fill the screen** check mapped 800×600 to 1440×1080. Median latest-damage-to-flip time fell from 24.8 to 7.2 ms, while presenter CPU changed from 5.4% to 5.8% of a core. The row observer deliberately rejects scaled pixels, so that check cannot measure input latency.

### Interaction checks and limits

These supplemental pairs used the first motion scheduler. Resize and capture also had the explicit idle timeout.

- **Live resize** remained slow on G4 Tiger Period at 1080p. A six-second pair produced 101 → 100 position changes. Input p50 was 101 → 103 ms, p95 was 134 → 120 ms and p99 was 135 → 120 ms. Input to damage took 90 → 93 ms at the median while the emulator used 97 → 98% of a core. Both builds reached five refresh periods between changes, with 55 → 52 gaps longer than three refreshes.
- **Apple menu** opening used a button press and the first flip with the menu background, 20 trials each. G4 Jaguar Standard at 1024×768 had p50/p95 of 47/59 → 46/56 ms. It used a relative mouse and was excluded from the absolute drag test. G4 Tiger Period Radeon had 60/78 → 62/72 ms. There was no clear median benefit for an isolated click.
- **Audio** used 40 repeated guest alerts during a G4 Tiger drag. All 40 separate bursts were present in each 44.1 kHz stereo WAV recording. The drag p50/p95 was 52/67 → 38/40 ms. This test does not cover speaker timing or real audio device underruns.
- **Remote Screen** used a separate six-second run with a local capture client requesting the next update immediately. QMP to the same edge in the shared capture buffer took 24/32 → 23/28 ms at p50/p95. Concurrent HDMI flips measured 51/51 → 38/38 ms. The capture client bypassed network encoding, transmission and browser rendering.

### Startup and final checks

During a new G4 boot the presenter's backdrop detector fired while the Mac was still drawing its gray startup screen. The final change (`c37c03d`) independently requires a bright menu strip with dark text or icons once per guest surface before enabling motion sampling. It leaves the backdrop and handoff rules unchanged. A full-screen application or custom theme that never shows a recognizable menu bar can stay at the previous rate.

On the physical HDMI rerun, the backdrop event came about 1.6 seconds after the first surface. The menu check passed about 30 seconds after that first surface, after the guest had changed modes and reached 800×600. Finder opened and closed a window in response to Command-N and Command-W. The kernel trace covers the presenter session. It does not verify power-on, firmware or panel pixels optically.

The final 1080p check used two ten-second pairs per system, with reversed order on the second pair. These are the individual run results, listed in pair order for each build. A separate G4 guest was used for the sleep check during the G4 follow-up, so use the earlier series for steady-state comparisons.

| Tiger Period Radeon | Run | Input p50 | p95 | p99 | Changes | Repeats | No flip | Change p95 / p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G4 | 1 | 58.2 → 36.6 | 75.0 → 36.9 | 75.3 → 37.0 | 473 → 545 | 125 → 53 | 0 → 0 | 33 / 50 → 33 / 33 |
| G4 | 2 | 52.4 → 29.7 | 69.1 → 29.9 | 69.2 → 46.5 | 495 → 544 | 101 → 50 | 1 → 5 | 33 / 33 → 33 / 33 |
| G5 | 1 | 94.2 → 71.8 | 110.9 → 71.9 | 111.0 → 88.6 | 389 → 407 | 210 → 191 | 0 → 0 | 33 / 50 → 33 / 33 |
| G5 | 2 | 91.8 → 73.1 | 108.5 → 73.2 | 108.5 → 89.7 | 394 → 408 | 204 → 178 | 1 → 12 | 33 / 50 → 33 / 33 |

Neither system held a position longer than three refreshes in these drags. The fresh G5 boot used the same catalog base and its own overlay. The follow-up pairs used more power during motion. The two-run mean AMD PPT rose from 7.30 to 8.12 W on G4 and from 12.68 to 13.74 W on G5. Emulator CPU changed from 71.7% to 75.9% and 210% to 219%, respectively. This warrants a longer power test.

The G4 Applications list returned to identical pixels after Page Down and Page Up. Text appeared in Go to Folder. Exposé arranged the open windows and the Dock showed the window after minimization. These were visual and interaction checks. The first wheel attempt did not produce a visible list change. No separate keyboard or scrolling latency is inferred. The lower-right grip and title bar worked at the calibrated pointer positions. Physical mouse tracking was outside the QMP test.

The physical HDMI output resumed page flips after a display power cycle. A separate Tiger Sleep test used virtual scanout on the Ryzen. The guest went black, woke on Space and opened a new Finder window. Host suspend, laptop panels, optical latency, speaker synchronization and full browser delivery remain unmeasured.

All 11 disposable guest sessions reported guest-requested shutdown through the emulator event channel and exited with status zero. No guest disk, ROM, image, hardware address or raw trace is included here.
