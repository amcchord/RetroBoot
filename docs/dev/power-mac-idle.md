# Classic Power Mac idle checks

## What changed

At Finder, the five Power Mac 7500 library disks kept the guest processor runnable almost continuously on RetroBoot 7.4.0 (`db49318`). Two different idle loops accounted for the load.

- System 7.5.5, Mac OS 7.6.1 and Mac OS 8.1 poll for work through the ROM's 68k interpreter. The emulator waits on the fourth empty poll at the known `SynchIdleTime` site within one tick. A queued event or a new tick clears the count.
- Mac OS 8.6 uses a native kernel idle task. The emulator checks for its specific backward branch, real mode, empty stack and link registers, and idle task identifier. It completes that branch before waiting.

Both paths require enabled external interrupts and no pending interrupt. The normal interrupt path wakes the vCPU. They apply only to the Power Mac 7500. They require no guest extension or replacement disk. Other ROMs, revisions or applications that poll at different sites may continue to use a full core.

## Proxmox measurements

The comparison used disposable overlays over catalog disks on a shared x86-64 builder with 12 virtual CPUs. The 7.6.1 and 8.1 copies went through normal first-start disk preparation. The baseline used the 7.4.0 emulator. The test executable relinked its build objects with the updated PowerPC translator. Both runs used the same host service code, audio capture to WAV, and no connected display viewer.

After the Finder menu bar stabilized, the test waited 15 seconds on the 7500 or 20 seconds on the G4. Idle values are medians of five two-second samples. **vCPU** measures one QEMU TCG thread's actual execution time as a percentage of one core. **Guest load** uses the 7.4.0 `GuestLoad` sampler, which also counts time waiting for a core. **Host** measures aggregate use across all 12 CPUs, including concurrent jobs. The final vCPU column uses three two-second samples after opening and dismissing the Apple menu.

### Power Mac 7500 at 640 × 480

Each pair shows the baseline and the patched emulator.

| Disk | vCPU | Guest load | Host | vCPU after input, patched |
| --- | ---: | ---: | ---: | ---: |
| System 7.5.5 v2 | 99.0% → 17.5% | 99.8% → 25.7% | 89.9% → 92.5% | 16.6% |
| Mac OS 7.6.1 v1 | 82.3% → 12.7% | 99.9% → 19.3% | 97.5% → 95.0% | 10.3% |
| Mac OS 8.1 v1 | 90.8% → 18.7% | 100.0% → 29.3% | 94.7% → 97.8% | 21.8% |
| Mac OS 8.6 v1 | 96.2% → 11.4% | 100.0% → 20.9% | 95.6% → 94.3% | 11.4% |
| Mac OS 8.6 Deluxe v1 | 91.3% → 45.1% | 99.9% → 67.4% | 97.7% → 96.3% | 45.8% |

Mac OS 8.6 Deluxe opens Launcher and the Control Panels folder at startup. In a second patched run, vCPU use was 48.3% with Launcher open. Closing Launcher lowered it to 17.0%. Page Down scrolled the Control Panels folder and Page Up restored the original contents. Closing the folder left the vCPU at 15.6%. The test used keyboard scrolling because this machine uses ADB input.

### Power Mac G4 at 1024 × 768

These five Mac OS 9 disks used the original 7.4.0 emulator. None showed the sustained polling seen on the 7500.

| Disk | vCPU | Guest load | Host | vCPU after input |
| --- | ---: | ---: | ---: | ---: |
| 9.2.1 v5 | 16.8% | 32.5% | 94.7% | 16.5% |
| 9.2.2 v6 | 16.4% | 25.8% | 92.4% | 15.2% |
| 9.2.2 Deluxe v11 | 17.2% | 27.4% | 97.3% | 15.6% |
| 9.2.2 Super Deluxe v8 | 19.1% | 25.1% | 82.0% | 19.2% |
| 9.2.2 Mega Deluxe v7 | 18.2% | 29.1% | 89.5% | 22.2% |

All 15 comparison runs and the extra Deluxe run showed a menu change after mouse input, produced nonzero digital audio, displayed the power dialog, and exited with a guest shutdown after Return. These checks cover virtual devices. They do not measure physical speaker output, battery use or native hardware performance.

## Diskless regression test

Run the test against a rebuilt [Classic PowerPC package](source-builds.md#build-the-emulator).

```sh
python3 emulator/tests/qtest_oldworld_idle.py --qemu "$PORT_PACKAGE/bin/qemu-system-ppc"
```

The test boots original PowerPC test code. It counts loop passes before a decrementer interrupt, captures the interrupted instruction address, then verifies progress after return. A queued event in the 68k case and a mismatched task identifier in the native case must both keep executing. The package verifier runs these checks for builds containing the idle patch. The patched executable passed package verification, including these four cases and the 7500 and G4 boot timer checks.
