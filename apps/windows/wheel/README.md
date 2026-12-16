# Windows mouse wheel

The same two helpers cover Base and Deluxe. Windows 3.11 uses `RBWH16.EXE`. Windows 95 and 98 SE use `RBWH9X.EXE`. Build the host with the matching presenter, hostd, web assets and x86 emulator package (`rb-wheel-1`). An older emulator without the device keeps its usual mouse input. The helper exits if the device is absent.

## Build and stage

On Linux, put Open Watcom's `wcl`, MinGW-w64's `i686-w64-mingw32-gcc`, GNU coreutils, Python 3 and mtools in PATH. Set `WATCOM` to the Open Watcom installation. Set `WINCC` if the cross compiler has another name. Run from the repository root with private input and output paths outside the checkout.

```sh
umask 077
apps/windows/wheel/build.sh "$WORK/helpers"
python3 apps/windows/wheel/stage.py win311 "$WORK/clean.img" "$WORK/with-wheel.img" "$WORK/helpers"
```

Run the second command with separate paths for each **finished, shut down factory image**. Use `win311`, `win95` or `win98`. Package the resulting copy after boot and shutdown tests. Stage 95 and 98 after software installation so the installers have finished populating StartUp. For 3.11 the script fills the single empty `[windows]` run entry in WIN.INI. For 95 and 98 it adds the program to StartUp. It refuses a conflicting helper or a used run entry, checks the copied bytes and never replaces an output file.

For an [existing installation](../../../docs/manual/14-windows-311-95-98.md#existing-windows-installations), supply the generated `RBWHEEL.img` as a temporary second IDE disk, or transfer just the matching EXE. The FAT16 image has no boot code or guest software from Microsoft. Keep the generated binaries and checksums outside Git.

## Input routing

The presenter turns 120 units of vertical wheel motion into one button press and release. Remote Screen sends whole notches over the paired session with the current picture coordinates. The guest's VMMouse (3.11 and 95) or USB tablet (98) still handles position and buttons.

The helper checks the word at ISA port `0x5320` for `0x5752`. It writes that value every 25 ms to claim the wheel for 350 ms of virtual time. While claimed and the mouse is absolute, QEMU queues only wheel presses. A word read at `0x5322` returns +1 for down, −1 for up or 0 for empty. The queue holds 64 steps in order. It drops overflow and expires stale input. When unclaimed or in relative mode, the original QEMU device handles input.

The helper scrolls the nearest standard scrolling window under the pointer in the foreground application. Win16 sends synchronously to avoid overflowing its short posted-message queue. Windows Write uses separate scroll bars beside the document, so the helper identifies its vertical bar and passes its handle to the Write frame. Win32 posts asynchronously. A Win32 window with no scrolling ancestor gets just one `WM_MOUSEWHEEL` per notch. The helper never sends a wheel message and a scroll fallback for the same notch. It sends no keys and does not activate a window.

## Checks

```sh
python3 -m unittest discover -s apps/windows/wheel
python3 -m unittest discover -s emulator/tests -p test_x86_sources.py
python3 emulator/scripts/verify_package_x86.py "$RB_WIN_QEMU"
python3 -m unittest discover -s hostd/tests -p test_winpc.py
python3 -m unittest discover -s hostd/tests -p test_pointer.py
python3 -m unittest discover -s hostd/tests -p test_remote.py
node web/dev/screen_input_test.mjs
node web/dev/screen_stream_test.mjs
```

For each edition, capture the guest before changing the disk. Repeat with a staged copy and a manually upgraded copy after detaching the transfer disk and restarting.

- In maximized Notepad, start with line 1 of a 300-line numbered file. Scroll down one notch, down five, up five and up one. Expect first lines 4, 19, 4 and 1. Check both limits and reverse immediately. Type one character after scrolling. It should appear at the original caret. Undo and discard the edit.
- Repeat with four +30 wheel deltas and a reverse finger gesture. In paired Chromium click the picture, scroll +100, +400, −500 and ten times +10 pixels. Expect lines 4, 16, 1 and 4. Check that clicking outside or switching to View only lets the page move while the document stays still.
- Scroll and return in Write (3.11) or WordPad (95 and 98), the Open dialog and File Manager or Explorer. Check horizontal-only lists, right-click, drag, held modifiers and a background window. Test 95 and 98 again after a live resolution change. Check a custom Win32 window that handles wheel messages for a single delivery per notch.
