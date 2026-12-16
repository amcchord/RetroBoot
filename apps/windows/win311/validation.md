# Windows 3.11 validation

The December 2026 tests used the RetroBoot x86 QEMU package under TCG on a virtual lab host. All guest writes were to disposable copies. See the [build and probe instructions](README.md). Original Base v1 and Deluxe v2 used the Cirrus GD5446 and VBESVGA at 800 × 600, 8 bpp. Both accepted pointer and keyboard input, drew the expected pixel, produced non-silent startup audio and shut down cleanly. Requesting 1920 × 1080 in the old Base driver settings produced 1280 × 1024. No other legacy resolutions are claimed.

## Native desktop matrix

Each entry is the Win16 probe's elapsed time in milliseconds for a paint with four full-window fills, text and a pixel round trip. An entry also means Windows GDI and the QEMU surface **both matched the stated size**. The clock advances in roughly 55 ms ticks. Zero means the sample stayed within one tick. The values are single observations under variable load, unsuitable for frame rate comparisons.

| Guest pixels | Base (ms) | Deluxe (ms) |
| --- | ---: | ---: |
| 640 × 480 | 55 | 55 |
| 800 × 600 | 55 | 0 |
| 1024 × 768 | 55 | 55 |
| 1152 × 870 | 110 | 55 |
| 1280 × 720 | 55 | 0 |
| 1280 × 800 | 55 | 55 |
| 1280 × 1024 | 110 | 55 |
| 1360 × 768 | 55 | 55 |
| 1440 × 900 | 55 | 55 |
| 1600 × 900 | 55 | 55 |
| 1600 × 1200 | 55 | 55 |
| 1680 × 1050 | 55 | 165 |
| 1920 × 1080 | 55 | 55 |
| 1920 × 1200 | 110 | 110 |
| 2560 × 1440 | 110 | 165 |
| 2560 × 1600 | 55 | 110 |
| 3200 × 1800 | 110 | 165 |
| 3440 × 1440 | 165 | 110 |
| 3840 × 2160 | 220 | 165 |
| 768 × 1024 | 0 | 55 |
| 1080 × 1920 | 55 | 55 |
| 2160 × 3840 | 164 | 274 |
| 1000 × 731 (automatic sizing example) | 55 | 55 |

The Base run used a diagnostic build with driver logging. Deluxe used the same driver before the last Program Manager layout adjustment. The two runs visited the same sizes in opposite order, starting and ending at VGA. All 48 starts returned 8 bpp, 96 dpi, 16-pixel font height and a red pixel in the lower right both in GDI and the captured frame. Three absolute clicks at the corners and center landed within one pixel on each axis. Windows received X. Captured startup PCM had a nonzero range of 29183 and each guest exited with status 0 through Program Manager. The 4K driver trace reported DISPI, pitch 3840, six-bit DAC and a linear framebuffer. The 1080p trace reported pitch 1920.

On the packaged build, Base passed 1080p twice and VGA, and Deluxe passed VGA → 4K → VGA. Sending an invalid 1366-wide mailbox request directly to the driver returned an interactive 640 × 480 desktop. Normal automatic sizing aligns that width to 1360. A persisted, unconfirmed 4K request also launched at VGA and accepted input after a live change to fit scaling. A separate store test saved, reloaded and applied a pending choice.

## Output and controls

* Selected every choice on the local panel controller and the Windows-themed browser settings component with synthetic machine state. Both exposed Match display plus 22 fixed choices. The browser test used Chromium with the host schema. The panel render fit at VGA with the restart button enabled.
* Ran the host launch path, real presenter, Remote Screen tap and encoder together with the guest. Cases included 3840 × 2160 on a virtual 1920 × 1080 output, 768 × 1024 on 1080 × 1920, VGA on 1080p and automatic 1000 × 731. Opposite-corner clicks and X reached the guest. The tap supplied the guest dimensions while the composed local screenshots used the output dimensions.
* Recorded all virtual display presentations through startup and exit for the 4K and automatic cases, respectively 42 and 33 frames. These are virtual outputs. Physical monitors, hotplug, a paired browser streaming over a network, hardware performance and game-specific audio fidelity remain unverified.

## Deluxe software

Both editions rebuilt byte for byte and passed thin archive import verification. Read-only FAT checks reported no errors. Comparing 2,359 original Deluxe files with 2,366 on the updated disk found changes only in SYSTEM.INI, PROGMAN.INI and 13 group headers. The seven additions were the saved INI, driver pair and four pack groups. All 29 pack entries pointed to distinct existing executables.

Each row below was exercised at **640 × 480 and 1920 × 1080**. A test-only Win16 launcher opened the program from its working directory. QEMU delivered mouse or keyboard input and captured the active window and before/after frames. These were short play and interaction checks. A visible selection, deal or running timer does not establish a completed game, successful scoring or saved-game persistence. Tests used copies of the four-group Deluxe build. The final rebuild removed an unnecessary rewrite of identical Fuji Golf data.

| Pack | Title | Exercise and observation |
| --- | --- | --- |
| 1 | Cruel | Dealt cards and tried the Deal control. |
| 1 | Golf | Opened the tableau and clicked the stock. |
| 1 | Minesweeper | Revealed squares on the Win16 board. |
| 1 | Pegged | Selected pegs and attempted a jump. |
| 1 | Taipei | Selected tiles in a numbered game. |
| 1 | Tetris | Started a game and sent movement and drop input. |
| 1 | TicTactics | Selected a cell on the layered board. |
| 1 | IdleWild | Exercised the screen saver selector and preview. |
| 2 | FreeCell | Started a numbered game and selected a card and a free cell. |
| 2 | JigSawed | Opened a bitmap and generated scattered puzzle pieces. |
| 2 | Pipe Dream | Placed a pipe on the grid. |
| 2 | Rattler Race | Started a round and sent direction keys. |
| 2 | Rodent’s Revenge | Started level 1 and sent movement keys. |
| 2 | Stones | Selected stones on the playfield. |
| 2 | Tut’s Tomb | Opened the pyramid and drew from the deck. |
| 3 | Fuji Golf | Started a round, reached the first tee and used the swing controls. |
| 3 | Klotski | Chose a puzzle and selected a block. |
| 3 | LifeGenesis | Placed cells on the board. |
| 3 | SkiFree | Steered on the slope. |
| 3 | TetraVex | Dragged tiles from the right grid to the left. |
| 3 | TriPeaks | Started a deal and clicked the stock. |
| 3 | WordZap | Started a round and entered letters on the grid. |
| 4 | Chess | Dragged e2 to e4 and saw the computer reply e7 to e5. |
| 4 | Chip’s Challenge | Moved in Lesson 1. |
| 4 | Dr. Black Jack | Entered the table and exercised Deal and Hit. |
| 4 | Go Figure! | Started a timed puzzle and used Hint after testing the blank-entry error. |
| 4 | JezzBall | Started level 1 and drew a wall. |
| 4 | Maxwell’s Maniac | Exercised the barrier control with moving balls. |
| 4 | Tic Tac Drop | Selected a column and tried dragging a counter. |

Two early batch runs sent extra close keys after Klotski and WordZap and closed Program Manager. The remaining titles ran in separate batches. Automated launches exercised the targets directly. Manual activation of every Program Manager icon and long sessions were outside these checks.
