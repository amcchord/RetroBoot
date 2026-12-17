# Windows idle checks

December 16, 2026. LIFE-01, AUDIO-01 and DIAG-02. These are virtual guest checks on a shared 12-vCPU Linux builder. No physical PC, Raspberry Pi, Gemini, speaker or paired browser was tested. The tests use the same Windows driver on both host architectures.

## Native x86-64

The reference is RetroBoot 7.3.0, public revision `37a2a3b`, with the shipping `linux-x86-r5` QEMU 11.0.2 package. Its qemu-system-i386 SHA-256 is `e9b402cea90297d88ca9dee9a5c0f96fc3a65481da36038a901267b335215f32`. The emulator is a native x86-64 binary running x86 guests under TCG. The driver from `6227790` is 504 bytes, SHA-256 `2bb5cb246581e1776f3bcbf164ac2a3879066f0df9c0306ca6987136c25354da`.

Use the [build and reproduction steps](README.md). Each run started from a fresh sparse copy verified against the release disk digest. In the main twelve runs both copies received the same numbered text file and test probe. Only the second 3.11 copy received RBIDLE. The 95 and 98 SE pairs are unchanged controls. Launch parameters matched the release wheel qualification, with 128 MiB translation buffer, software rendering, restricted networking, WAV output, null battery channel and private QMP and VNC sockets. 3.11 ran at 1920×1080, 95 and 98 SE at 1024×768.

All CPU values below are percentages. A pair means before / after. Each desktop figure is the median of three two-second periods without input or a viewer. TCG and main measure thread runtime from schedstat. Process includes all QEMU threads and may exceed one core. Panel uses the actual GuestLoad calculation for a two-second window, including time the virtual CPU waited to run. Host uses HostCpu across all processors including other builds. The samples come directly from the panel counters. Guest halt counts are separate irregular QMP register snapshots outside the timed windows.

| Disk | TCG | Main | Process | Panel | Host | Halted out of 80 |
|---|---:|---:|---:|---:|---:|---:|
| 3.11 Base v2 | 92.8 / 1.8 | 3.5 / 2.5 | 96.8 / 4.5 | 98.2 / 1.8 | 88.4 / 60.3 | 0 / 79 |
| 3.11 Deluxe v3 | 92.9 / 1.9 | 2.2 / 3.0 | 95.8 / 5.5 | 99.1 / 2.0 | 88.7 / 61.5 | 0 / 79 |
| 95 Base v3 | 4.0 / 3.9 | 3.3 / 3.1 | 7.5 / 7.0 | 4.1 / 5.5 | 57.1 / 74.2 | 73 / 76 |
| 95 Deluxe v4 | 8.5 / 8.0 | 5.1 / 3.6 | 14.0 / 11.5 | 9.0 / 11.5 | 69.6 / 88.2 | 73 / 73 |
| 98 SE Base v3 | 8.3 / 7.9 | 6.5 / 6.3 | 15.0 / 14.5 | 12.4 / 9.8 | 86.3 / 80.2 | 73 / 76 |
| 98 SE Deluxe v6 | 8.9 / 8.7 | 6.7 / 6.1 | 16.0 / 14.5 | 10.6 / 12.4 | 72.9 / 84.1 | 74 / 73 |

The taskbar alone was too early for 98 SE. Five seconds after the taskbar appeared, the two Base runs measured 14.1% and 19.2% TCG. Deluxe measured 58.2% and 94.7%. Both fell as startup finished. For each 98 row the table uses two later windows on the same unchanged copy, starting 35 seconds after the taskbar appeared, with a viewer attached and then detached between windows. The other rows use independent starts. Host changes include unrelated traffic and do not estimate power savings.

## Input and active work

The viewer used a private RFB connection, read a full frame and requested incremental updates. The table reports TCG percentages while connected, in maximized idle Notepad and during the 8.5-second Win16 calculation. Viewer figures use two two-second samples per start. Notepad and active figures use three. Keys and clicks are maximum host milliseconds from QMP submission to the probe's debug-port acknowledgement over four keys and three clicks per run. They exclude network and display latency.

| Disk | Viewer | Notepad | Active | Key ms | Click ms | Shutdown seconds |
|---|---:|---:|---:|---:|---:|---:|
| 3.11 Base | 95.8 / 2.0 | 94.3 / 2.2 | 96.3 / 97.3 | 7.6 / 8.2 | 15.6 / 4.2 | 2.9 / 2.3 |
| 3.11 Deluxe | 96.6 / 2.0 | 96.5 / 2.0 | 97.4 / 95.2 | 6.0 / 7.2 | 4.2 / 5.2 | 2.5 / 2.7 |
| 95 Base | 4.4 / 4.0 | 3.6 / 3.7 | 99.5 / 99.2 | 15.6 / 5.9 | 11.8 / 4.7 | 4.0 / 3.5 |
| 95 Deluxe | 9.3 / 9.5 | 9.5 / 6.5 | 97.7 / 99.7 | 24.3 / 65.9 | 21.3 / 31.3 | 4.8 / 4.1 |
| 98 SE Base | 11.9 / 9.7 | 10.0 / 9.2 | 99.5 / 99.3 | 24.4 / 5.0 | 11.9 / 31.6 | 1.8 / 3.2 |
| 98 SE Deluxe | 8.5 / 11.7 | 8.1 / 6.6 | 99.5 / 99.5 | 19.4 / 23.3 | 25.7 / 21.3 | 5.1 / 5.5 |

All 12 runs returned first lines 1, 4, 19, 4 and 1 after the wheel sequence. All saved the exact edited bytes, verified offline after a guest-initiated exit with status zero. Captures had nonzero PCM on every disk. The 95 Deluxe repeat showed a transient 93% two-second sample in the foreground test and a delayed key while the builder was 95% busy. Its 39 of 40 halted samples in Notepad and normal desktop repeats did not reproduce a persistent spin.

Active work remained CPU-bound. The 3.11 probe counted 723k / 720k batches on Base and 778k / 707k on Deluxe. The unchanged 98 SE Base control varied from 1,164k to 525k batches on this shared builder. These checks cannot establish identical throughput. In the matched SkiFree runs both reached 18 m/s, with distances of 97 / 95 m at the end of the second segment. Twelve 250 ms frame samples per segment gave 12 distinct pictures, one paused picture and 12 distinct pictures after F3 resumed play. The pause loop still used 99–100% TCG. The driver only acts when Windows reports idle. A game that keeps executing can stay busy.

## Why the meter was high

- On both 3.11 desktops the CPU was genuinely executing code between events. Removing the startup wheel helper on Base reduced TCG to 1.2%. Increasing its 25 ms timer request to 110 ms reduced Base to 1.5%. With the helper removed and the sound cards also removed, Base again measured 1.2%. Base loads POWER.EXE. Deluxe omits it to avoid the historical SkiFree lock. Even without the wheel helper Deluxe still used 97%, and a 110 ms timer still used 97%. Both disks already run DOSIDLE. The VMM callback covers both cases without changing input polling or reinstalling the DOS power driver.
- The virtual timer kept running. Six-second IRQ0 counts on the desktop were 111–112 on 3.11, 438–439 on 95 and about 1,200 on 98 SE. The 9x disks load POWER.DRV and already halt. Their wake frequency and main-thread load differ from 3.11. The panel's inclusion of run-queue time explains part of the difference from the thread's on-CPU reading.
- In a 3.11 DOS prompt TCG fell from 97.2% to 12.8% on Base and 95.1% to 8.8% on Deluxe. Both wrote a marker file, returned to Windows and exited cleanly. Prince of Persia launched in EGA mode, played music and entered the first level. Each six-second AdLib capture contained signal in all 301 complete 20 ms windows at 44.1 kHz. Ctrl+Q restored Program Manager.
- A separate 7.3.0 Deluxe copy received the transfer disk on the second IDE slot. DOS copied the driver and Notepad saved the new line. Both were verified offline. The guest restarted with the disk detached. With the release presenter on a virtual 1920×1080 display at 2×, the guest was 960×540. TCG was 98.3% / 2.4% without a viewer and 98.3% / 2.1% with the presenter's Remote Screen tap. The tap returned distinct guest and menu pictures before and after. A subsequent no-input run on this upgraded disk recorded 90,022 ms of guest time over 90,051 ms of host time. The first key after that wait was acknowledged in 3.94 ms. Normal exits succeeded throughout the final upgrade sequence.

Separate MS-DOS prompt checks on unmodified 9x disks measured 7.1% and 13.3% TCG on 95 Base and Deluxe, and 12.7% and 9.3% on 98 SE Base and Deluxe. Each is the median of three two-second samples. All four prompts accepted a command, wrote the expected file and returned to the desktop. Each guest shut down normally and the file contents matched offline.

## ARM64 package under translation

The shipping `linux-x86-r5-arm64` binary (SHA-256 `165c5a332ab1ee8af08e26233f47a3e60b2b885003f080bd1130c680f1d3f3cf`) ran through `qemu-aarch64` with the release ARM64 sysroot on the same x86-64 builder. This translates the ARM64 process while that process translates x86 guest instructions. These checks establish driver behavior only. They do not estimate CPU usage on ARM hardware. The first Base baseline used normal priority. The other translated runs used nice level 8.

The 3.11 comparison used each factory disk and a copy of the staged output at 1920×1080. Values use three two-second desktop periods. Both editions opened the menu after idle and exited normally before and after installation.

| Disk | TCG | Main | Process | Panel | Host | Halted samples |
|---|---:|---:|---:|---:|---:|---:|
| 3.11 Base | 93.2 / 17.8 | 19.0 / 13.4 | 114.2 / 30.9 | 93.4 / 18.0 | 67.6 / 65.6 | 0 of 80 / 51 of 60 |
| 3.11 Deluxe | 81.7 / 21.6 | 14.7 / 14.6 | 96.0 / 35.4 | 92.6 / 26.0 | 86.2 / 80.0 | 0 of 60 / 49 of 60 |

Windows 95 Base was unchanged. A late desktop sample on the first boot measured 39.1% TCG with 36 of 60 samples halted. That run timed out during automated shutdown. On a fresh copy with longer waits for startup and menu input, TCG measured 41.3%, main 16.3%, process 58.1%, panel 48.1% and host 83.5%. The guest halted in 38 of 60 samples, opened Start and shut down normally.

Windows 98 SE Base showed the taskbar while the desktop was still loading. That window measured 67.5% TCG, 25.8% main, 93.9% process, 93.6% panel and 90.9% host, with 0 of 60 samples halted. Disk interrupts continued to rise. The automated power request came before startup settled. The guest reached its shutdown screen and the emulator exited with status zero. **Settled idle and keyboard response on this translated 98 SE run remain unverified.** Neither 9x Deluxe disk was tested under ARM64 translation.

## Builds and automated checks

- Three Linux builds produced the same `RetroBoot-Idle.zip`, SHA-256 `284121fb53d23070afe6a5d2f7b68982de8098e5d2c756c03319b5088543ffa1`. Two independent staging passes on each clean Windows 3.11 edition produced byte-identical raw images per edition. The game and translated ARM64 checks booted copies of these outputs.
- Linux passed six Windows image tests, four wheel tests and 68 hostd Windows, Remote Screen and pointer tests. Four of the image tests cover the idle driver. Both web screen input and streaming test scripts passed. The manual check found all 83 settings, 16 valid diagrams and no link problems across 41 files.
- These results cover the driver and its integration path. Previously installed Windows disks require the [manual installation](../../../docs/manual/14-windows-311-95-98.md#windows-311-cpu-use). No live installation, existing catalog download or signed build was changed.
