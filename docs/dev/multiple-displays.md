# Multiple displays

See [Two displays](../manual/06-display-and-3d-graphics.md#two-displays) for setup and recovery. The catalog snapshot in `hostd/tests/data/retroboot-public.json` has 35 entries. This table describes RetroBoot's launch profiles. A guest with one screen can still mirror to multiple host outputs on the same graphics device. A host with only one usable output shows one picture.

| Machine and system | Entries | Independent guest screens | Evidence |
| --- | ---: | --- | --- |
| Compact 68k, System 1.1, 3.2, 5.0, 6.0.3, 6.0.8 and 7.1 | 9 | One | Source inspection. The compact model has a built-in framebuffer. |
| Power Mac 7500, System 7.5.5, 7.6.1, Mac OS 8.1 and 8.6 | 5 | One | The built-in video profile exposes one desktop. A second PCI display on 8.6 stayed black in 12 samples. |
| Quadra 800, System 7.1 Deluxe | 1 | One | A second NuBus card appeared in the device list but remained inactive with both the supplied and fresh PRAM. The pointer stopped at the main screen edge. |
| Quadra 800, System 7.5.5 and Mac OS 8.1 | 5 | Two with Extend | Guest interaction on both 7.5.5 disks and all three 8.1 disks. |
| Power Mac G4, Mac OS 9.2.1 and 9.2.2 | 5 | One | The 9.2.1 secondary VGA and 9.2.2 dual VGA experiments failed to reach a usable desktop. The 9.2.1 single-card control produced changing frames. |
| Power Mac G4, Mac OS X 10.2.8, 10.3.9 and 10.4.11 | 4 | One | A second VGA surface remained black through 18 samples per tested system. The Tiger Deluxe variant shares the launch policy. |
| Windows PC, Windows 3.11, 95 and 98 SE | 6 | One | Cirrus or standard VGA drives the desktop. Voodoo2 accelerates 3D. The 98 SE Base probe never activated the second VGA surface. |
| Power Mac G5, compatible OS X disks | Alternate profile | One | A Tiger standard VGA probe left the second output black in 18 samples. No dual ATI configuration was qualified. |
| Apple/Bandai Pippin | Separate setup | One | Source inspection. The game and chooser use one console. |

The PCI probes used disposable overlays with an extra `secondary-vga` device, except the second standard `VGA` on 9.2.2. These results apply to the tested firmware, devices and drivers. They leave other driver and firmware combinations open. OS X single-display rendering is unchanged.

## How the two-card path works

- The Quadra launcher checks the disk family and version, two powered outputs, the presenter's second listener and the package feature `display-second-console`. Missing prerequisites leave the original card and tablet arguments intact. The second card is added only at Mac startup.
- Each NuBus framebuffer has a separate QEMU display listener, memory mapping and damage stream. The second uses the primary socket path with `.2` appended. The presenter pairs streams only when the kernel peer process, advertised process and session match. Primary startup, handoff and keyboard ownership stay on the first connection.
- The first extra output presents the second surface. Other outputs mirror the main picture. The panel and recovery screens always mirror. With only one usable output, the combined image keeps windows on both cards accessible. Remote Screen also uses the combined image. A guest mode change replaces the remote surface, so a controller must use the new surface generation.
- The Mac controls the actual desktop arrangement. RetroBoot maps edge-aligned screens with the guest origin on the first card. The bundled tablet driver maps only the main device. Extended sessions use relative ADB for the mouse. For absolute input the emulator reads the four-byte classic Mac Mouse point and sends bounded ADB reports toward the requested signed position. Input may lag on a busy Mac. The feedback loop never writes guest memory. An unreachable target times out.
- Primary connector and output modes use the normal confirmation timer. The desktop policy and second guest size take effect at guest startup. Physical hot-plug changes presentation without adding or removing a live NuBus card.

## Verification

The tests ran in a Proxmox guest. The Linux x86-64 build used the QEMU 11.0.2 and ClassicMac commits in [the m68k lock](../../emulator/manifests/m68k.lock.json). The packages were built in disposable source trees. The UI captures in the manual use simulated settings.

The host service suite passed 1,440 tests with 12 skipped, including a separate run of the connector and mode timeout test. All 19 m68k source checks and 28 presenter tests passed. The virtual two-output test also passed six consecutive runs. The guest runs below used disposable copies of the catalog disks.

1. Run the presenter Meson tests, including `test_desktop` and `test_dual`. The latter runs the real presenter with two virtual scanouts, checks distinct colors in both frame logs, changes the main connector and arrangement, exercises panel recovery, powers the primary off and on, then removes it. The virtual unplug command is available only with the second virtual output enabled.
2. Run the host service tests for catalog selection, settings persistence, launch arguments, panel and web controls, and confirmation timeout. In particular, `test_two_display_changes_revert_together` checks that the old connector and second mode reach the presenter again.
3. On disposable Quadra disk copies, start an 800 × 600 main screen and a 640 × 480 second screen. Check the guest display list for two active devices. Capture both outputs and the 1440 × 600 Remote Screen. Use remote input to open a disk on the main screen, drag a window left and interact with it on the second. The Mega Deluxe disk moved its Launcher window. The other four moved a Finder disk window.
4. In the 8.1 removal run, the surviving output showed both desktops. The main guest screen resized to 640 × 480. After the new 1280 × 480 remote surface arrived, a click closed the Finder window on the second screen. A separate 8.1 startup with Extend saved and only one output retained the tablet and accepted a Finder window drag on one card.

Physical connectors, laptop lid switches, touchscreen calibration, hardware scanout timing, ARM builds and a full appliance reboot remain unverified. The power and unplug checks use virtual outputs. The guest tests used the presenter control and Remote Screen protocols directly.
