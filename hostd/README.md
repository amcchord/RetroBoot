# RetroBoot host service

The host service starts and stops guests, manages hardware and storage, and
serves the local panel and paired web interface. Both interfaces use the
same settings and host state. Open the local panel with Ctrl+Alt+Delete.

Use Diagnostics in the panel for service status. Stop guests before copying
machine disks or removing a drive. A normal update preserves installed
machines. A clean update removes them.

## Quadra save states

Build and deploy the matching m68k package with the host service. Save and
restore require the `asc-resume-volume` feature and the same emulator and
firmware hashes on both launches. Use the [local panel](../docs/manual/05-everyday-use-and-peripherals.md#save-and-restore-a-game).
States contain private machine memory. Keep them out of disk archives,
diagnostic bundles and source control.

The files under `checkpoints/<machine>/.state` are private to the service.
Only `current` is a published state. The service pauses the Mac, transfers
RAM and device state to an open descriptor, then copies the inactivated
raw disk and PRAM before continuing the guest. It checks and syncs the
copies before publishing the directory. A restore keeps a clean checkpoint,
exchanges whole directories and loads into a paused emulator. The pending
record identifies the original directory until the emulator resumes.
Never prepare, repair or cold-boot the saved disk in isolation.

### Verification

Run the synthetic tests from the repository root with no guest assets.

```sh
RBUI_ASSETS='' PYTHONPATH=hostd:hostd/tests:platinum python3 -m unittest test_savestate
python3 -m unittest discover -s emulator/tests -p test_m68k_sources.py
```

For the power-cycle check use a disposable, licensed Mac OS 7.5.5 Quadra
with a single 800 × 600 screen and the matching package.

1. Start *Spectre Supreme* in single-player mode. Fire, record the ammo
   count and save through the panel. Fire twice more and check the count.
2. Quit to Finder, shut down the Mac cleanly, then power off the outer
   computer. Start it again with the same data volume. Restore through
   the panel from Finder.
3. Verify the saved count. Fire twice and turn. Check the new count,
   the moving view and the sound level against the original run. Replace
   the state, quit to Finder and verify a clean shutdown.
4. On a separate copy, inject a failed incoming transfer after preflight.
   Verify that the original disk, PRAM and saved state still match their
   hashes, that the failed emulator has exited and that the checkpoint
   is available.
