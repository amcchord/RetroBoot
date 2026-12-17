# Windows 98 SE Mega Deluxe v2 validation

Private Proxmox lab, 16 December 2026. These results apply to
`win-98-mega-deluxe-v2` with the RetroBoot 7.3.0 Windows PC profile.
Keep guest software, test captures and registration data outside Git.

## Build and import

Two builds from the hash-checked Deluxe v6 factory disk produced identical
4 GiB disks. The thin archive was 2,109,878,662 bytes. The catalog storage
estimate was 2,971,664,384 bytes and FAT32 reported 1,323,397,120 bytes free.
Reserve additional space for the download and for writes as the disk grows.

The staging tool validated one new entry beside all 35 unchanged entries and
installed the archive with the host machine installer. The reconstructed disk
matched the factory disk. Six edition tests passed, including the comparison of
SimCity files on the imported disk. Repeat with the commands in [README](README.md).

Eligibility checks used the Windows PC catalog filter. The supported profiles
are x86-64 PC, Pi 4, Pi 400, CM4, Pi 5, Pi 500, CM5 and Gemini. Zero 2 W was
excluded. Runtime checks used disposable copies of the import on an x86-64
builder with the shipping Linux x86 emulator, TCG, software Voodoo2, ES1370
and 128 MiB of guest RAM. Input went through QMP. The guest had no shared
folder or external network access.

## Play checks

All 26 [Kids entries](collection.json) accepted input and returned to Windows.
Thirteen were already on Deluxe v6. The other thirteen include seven playable
Windows demos. These counts exclude the guide and unrelated Deluxe software.

| Group | Actions checked |
| --- | --- |
| Adventures | Followed Freddi through the cave, changed rooms in LEGO Island, reached the mine in Pajama Sam, repaired the bridge in Putt-Putt and chose a gadget in Spy Fox. |
| Explore | Entered the airplane in Airport. Found Saturn and played an anthem in Encarta. Scored a capitals answer in Europe! and changed from the map to the orrery in Home Planet. |
| Games | Opened a door with a key in Chip's Challenge, cleared 25% in JezzBall, moved a Daisy block in Klotski, pushed blocks in Rodent's Revenge, built a road in Chicago in SimCity 2000, paused and resumed SkiFree and scored 173 in Tetris. |
| Learning | Colored a grid square in Big Thinkers, popped the moon in Blue's ABC Time, multiplied 12 by 8, solved a Go Figure! target, played the airplane animation in Living Letters, completed a dot-to-dot in Living Numbers and entered three words in Typing Game. |
| Make Things | Played notes with AudioPCI MIDI Synth, sketched a house in Paint and saved a formatted postcard in WordPad. |

The drive was empty during play. SimCity skips its optional CD movie.
Two test CDs with different contents at the same path were readable in turn.
The guide scrolled both ways. LEGO Island switched to 640 × 480 and returned
to 800 × 600. Freddi Fish also worked after changing Windows to 256 colors.
Live resizing went to 1024 × 768 and back. DxDiag reported 800 × 600 at 32 bits,
Windows 98 build 2222 and DirectX 8.1.

WordPad reopened the saved text and formatting after a power cycle and again
after Windows Restart and 64 seconds idle. The host profile exits the emulator
on reboot, so the test relaunched the same writable disk. These runs used the stock
Windows power drivers. See the [separate idle polling tests](../../idle/validation-98.md)
for an intermittent high CPU reading at the desktop.

## Audio and scope

Captured stereo 44.1 kHz guest PCM. The first LEGO Island interval had
42.51 active seconds out of 43.24. The second had 24.41 active
seconds out of 25.12 after restart. Both Windows sessions exited cleanly on
ACPI power requests. The [dropout check](../check_audio.py)
found no matching gaps or consecutive pairs. Also captured the seven demos,
Encarta playback, SimCity, JezzBall, Living Letters, Living Numbers, MIDI
Keyboard and Chip's Challenge. In Chip's Challenge turn on **Background
Music** and **Sound Effects** under **Options**. The inherited defaults are off.
Go Figure! and Tetris had Sound enabled but the captures did not establish
distinct gameplay audio. No separate sound claim for the remaining utilities
or games. Windows menu clicks alone do not establish game audio.

This supplies image-level evidence relevant to APP-04, APP-05 and AUDIO-01.
INSTALL-01 still needs a separate appliance install from an ISO. The lab run did not cover panel-driven installation, physical displays or
speakers, GL acceleration or performance on other boards.

## Download verification

The complete [v2 download](https://mcchord.net/retroboot-downloads/#win-98-mega-deluxe) matched the tested archive by length and SHA-256. The checksum sidecar, first and last byte ranges, license notice and download link passed HTTPS checks. Both 7.3 catalogs retained their prior entries. The legacy catalogs and update feeds remained unchanged.
