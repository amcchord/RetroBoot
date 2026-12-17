# Windows 3.11 idle driver

Use this driver on RetroBoot Windows for Workgroups 3.11 Base, Deluxe and Mega Deluxe. For installed disks, see [installation and removal](../../../docs/manual/14-windows-311-95-98.md#windows-311-cpu-use). Windows 95 and Windows 98 SE normally halt when idle. Keep this driver off both. The [Windows 98 SE polling fix](validation-98.md) runs in the emulator.

See the [7.3.0 test results](validation.md) for idle and active CPU readings, input and game checks, and limitations.

## How it works

The Win16 desktop can keep running even when no task needs CPU time. DOSIDLE alone does not fix this. Base has a resident DOS power driver, but its usual idle behavior depends on timer activity. On Deluxe the power driver was deliberately removed from CONFIG.SYS to keep SkiFree working. Leaving the wheel helper out does not fix Deluxe.

RBIDLE.386 is a static enhanced-mode virtual device driver. It registers at Init_Complete for VMM [Call_When_Idle](https://www.pcjs.org/documents/books/mspl13/win/w3ddkvxd/) ([service 003Ah](https://fd.lod.bz/rbil/interrup/windows/20_vx0001.html)). Windows calls it when the system and the other virtual machines have released their time slices. If interrupts are enabled the driver waits once with HLT. CLI immediately followed by STI puts HLT in the interrupt shadow so a pending interrupt can wake the processor. The callback returns with carry set to pass control down the idle chain. It skips the halt when interrupts are disabled. If registration fails, Windows continues its ordinary idle loop.

Input, audio and timer interrupts stay enabled during the wait. There is no change to clocks, application code, the emulator, CPU limits, display refresh or the wheel timer. A polling program can still use a full core, even on a pause screen. Do not infer idle from screen contents.

## Build and stage

Use the [Windows 3.11 toolchain](../win311/README.md#build-the-display-driver) on Linux with NASM 2.16.03, Open Watcom 2 wlink, Python 3.11+, GNU cp, mtools and libfaketime. No DDK, third-party driver source or Windows media is needed for the helper itself. Use the pinned Watcom archive from that guide. A different linker may produce different bytes. Review and test any new build before changing the expected driver digest in stage.py.

Set WORK to a private directory and WATCOM to the unpacked compiler directory. Run the build from the repository root.

```sh
export PATH="$WATCOM/binl64:$PATH"
export FAKETIME_LIB=/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1
sh apps/windows/idle/build.sh "$WORK/idle"
(cd "$WORK/idle" && sha256sum -c SHA256SUMS)
python3 apps/windows/idle/stage.py "$WORK/with-wheel.img" "$WORK/ready.img" "$WORK/idle/RBIDLE.386"
```

The last command is only for a finished, shut-down WINVBE factory image. Run after [wheel staging](../wheel/README.md) and all app installation. It makes a sparse copy, adds WINDOWS/SYSTEM/RBIDLE.386 and one device line in WINDOWS/SYSTEM.INI, verifies both writes and refuses to overwrite an output. Boot a disposable copy of the result for checks. Give each new archive its own ID, URL and SHA-256. Keep installed disks and previous downloads intact. Retain all generated files outside Git.

For a manual upgrade, supply RetroBoot-Idle.zip from the build directory separately. It contains the driver, instructions, a temporary FAT16 drive with the same files, and checksums. The optional driver uses no new host device or machine metadata. Keep the original power and wheel configuration of each edition. This also applies to new 3.11 collections.

## Reproduce the checks

1. Start from separate copies of the same verified raw disk. Match the hardware profile, RAM, network and resolution. Use the same RetroBoot x86 package and TCG translation buffer on both. Add the driver to the second 3.11 copy only. Run 95 and 98 SE twice unchanged as controls. Use independent private QMP sockets, a WAV backend and a local-only console.
2. On the builder, run `python3 apps/windows/idle/measure.py PID` with the emulator PID for each phase. It prints three two-second samples in fractions of a core. The process includes all threads. The `panel` value averages execution over the named TCG threads. The `tcg` sum, `per_thread` values and `wait` total distinguish CPU time from scheduler delay. The `runnable` sum includes both and matches the 7.4.0 meter for named workers. The host fraction covers all processors, including other tasks. Record QMP `human-monitor-command` results for `info irq` around the idle interval. Outside timed periods sample `info registers` at irregular intervals and count `HLT=1`.
3. Compare the settled desktop with no viewer, a connected viewer, idle Notepad and an MS-DOS prompt. Open a numbered file in Notepad, scroll down one and five notches and then back five and one. Check the first line at every step. Edit and save with File → Save. Verify the saved bytes after guest shutdown. Check digital audio and return to silence.
4. For a timed workload, build the test-only probe below in private storage. Copy it into WINDOWS on **disposable test disks only**, add `-debugcon file:PATH` to QEMU and launch RBCHECK through Run. K and a left click each write a GetTickCount timestamp to the debug file. Compare file arrival times with host monotonic input timestamps. After inactivity, press A to run a timed calculation with PeekMessage. The B and E records delimit the run and E includes the work count. Sample CPU while it runs. X closes the probe. Compare elapsed time and work across repeats under similar host load.
5. On Deluxe run SkiFree, pause with F3 and resume with F3. Check the game timer, distance and advancing frames. Launch Prince of Persia through PLAY.BAT and verify AdLib audio, transition to the level and Ctrl+Q back to Program Manager. Retest a normal exit and restart with the transfer disk detached.

```sh
export INCLUDE="$WATCOM/h:$WATCOM/h/win"
src="$PWD/apps/windows/idle"
cd "$WORK"
wcc -q -ml -zW -bt=windows -2 -ox -fo=rbcheck.obj "$src/rbcheck.c"
wlink system windows option quiet name RBCHECK.EXE option stack=8k file rbcheck.obj
```
