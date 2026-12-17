# Windows for Workgroups 3.11 Mega Deluxe

This builder prepares a separate PC for [Windows 3.11 Mega Deluxe](https://mcchord.net/retroboot-downloads/#win-311-mega-deluxe). Use only licensed inputs. Keep the prepared files, per-file hashes, installed disk, archive, proposal and screenshots outside Git. The proposal uses a deliberately unreachable URL. No catalog is updated.

## Inputs

Use the Linux x86-64 environment in the [3.11 build instructions](../README.md), including Python 3.11 or later, mtools, libfaketime and GNU tar. The existing display and wheel binaries come from the original 7.3.0 Deluxe v3 thin archive. Start with that unmodified archive. Never use an installed PC as a build source.

Supply these additional private inputs.

- The prepared activity directory and its JSON manifest. Each of the 232 keys is an uppercase `DIRECTORY/FILE.EXT` path relative to that directory. Each value is the lowercase SHA-256 digest of the file. The builder checks the canonical manifest, every file, required notices and DOS names before writing the activities. It ignores unlisted files.
- The Windows idle staging script and its matching `RBIDLE.386` build from the Windows idle workstream, revision `6227790`. Set `IDLE_STAGE` to the absolute path of `apps/windows/idle/stage.py` if building before integration. The script creates a new copy. It leaves the factory source and the installed machines alone.
- A new private output path with space for three 1 GiB disk copies, the archive and temporary verification files.

The private inventory records the vendor packages and installed hashes. Prepare the activities with the original demo and shareware notices. Preserve the original Windows icons. Keep the two Apogee installers and vendor documents with the installed episodes. Use the five WinG run-time files from the prepared Fish directory. The builder places them under `WINDOWS/SYSTEM` and retains the existing DVA driver.

## Build and test

Run from the private directory containing the inputs. Each output directory must be new.

```sh
umask 077
export FAKETIME_LIB=/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1
src=/path/to/RetroBoot
tools="$src/apps/windows/win311/mega"
for out in first second
do
    sh "$tools/package.sh" deluxe.tgz prepared lock.json RBIDLE.386 "$out"
done
cmp first/factory/disk.img second/factory/disk.img
cmp first/factory/config.json second/factory/config.json
cmp first/out/*.tar.gz second/out/*.tar.gz
cmp first/catalog-7.3.proposal.json second/catalog-7.3.proposal.json
(cd "$src" && python3 -m unittest discover -s apps/tests -p 'test_win311*.py')
```

The packaging step calls the standard thin archive builder and hostd verifier. The staging step checks catalog selection, platform filtering, archive discovery, the sidecar and the file digest. It imports through `catalog.install_machine` in a new directory, checks the disk and template and writes the proposal only after validation. Use the archive and its matching sidecar from `out/` for a private USB import. Boot disposable copies of the installed disk.

The target ID is `win-311-mega-deluxe-v3`. The first trial exposed an inherited Keen 4 startup stall after other DOS games. The Adventures menu omits Keen 4 and the in-guest notes explain the limitation. The second trial ran Math Rescue offline but ran out of conventional memory with PCnet active. The third build omits the resident SMARTDRV command on this disk. The DOS prompt with PCnet gained 28 KiB, from 525 to 553 KiB. CONFIG.SYS and the network and shutdown commands are unchanged. Assign any changed disk a fresh ID, filename, URL and digest. Restrict any future proposal to the 7.3 catalog family. The minimum version field alone cannot protect older hosts that select Cirrus.

## Exhibit and acceptance checks

- **APP-04 and APP-05** — Program Manager opens Start Here on first boot. Its two rows fit at 640 × 480. Studio and Lab and Adventures share the same native icon format. Windows can remember the last open group on later boots. Use the Window menu to return to Start Here. The 14 additions comprise ten Win16 applications, one Win32s demo with a Win16 launcher and three DOS games. Count the three returning DOS adventures, seven Windows tools, 28 Entertainment Pack games and IdleWild separately. The two Paintbrush shortcuts open the same application.
- **AUDIO-01** — Play notes on Piano, play Canyon in Media Player and the moon recording in Sound Recorder, then run the Rescue games and Lemmings. Check captured audio during input. Preserve the existing Sound Blaster and AdLib settings. Pictures ABC has a limited animal sample. Its PC speaker voice is unverified.
- **INSTALL-01** — Import the archive with the native 3.11 display marker, 16 MB RAM and 1 GiB virtual disk. Save a note at VGA and reopen it after restarting at 1080p, 4K and VGA. Test the mouse wheel on a document longer than the screen. Check SkiFree pause and resume, wait at the desktop, then exit Windows normally. No activity requires removable media.

Activity checks cover selected interactions. Full playthroughs and unrelated applications on the inherited disk require separate testing. The original Deluxe files remain accessible outside the activity groups. This edition has no parental controls. Preserve the existing WINVBE source and notices with any authorized transfer. The included evaluation copies and shareware have separate terms. In particular, the Apogee vendor documents require prior written permission for bundle distribution. The mcchord.net listing covers this specific image. Check the terms and obtain any required permissions before distributing a copy or a modified edition.

## Integration record for v3

The 7.3 disk library lists `win-311-mega-deluxe-v3` separately from Base and Deluxe. A clean HTTPS download through the installer needs 923,235,732 bytes free, including the archive and the 256 MiB reserve. The downloaded image installed with the same disk SHA-256 as the tested build.

The package was built from clean directories on the Proxmox builder using the standalone script. The disks, configurations, archives and catalog proposals matched byte for byte. The archive measured 189,232,532 bytes. The host storage budget was 465,567,744 bytes plus the ordinary 256 MiB reserve. The imported FAT partition had 821,297,152 bytes free. The offline installer backend rejected a wrong checksum, then registered two separate copies with matching disk content.

Guest tests used disposable copies of the hostd import with the release x86 emulator, TCG, 16 MB and the original 256-color display driver. The 53 programs above received input and returned to Program Manager in ten cleanly terminated sessions. Examples include picking up the plank in the Freddi Fish demo, coloring the barn, moving through both Rescue episodes, editing the Moon photograph, switching the orrery view, moving a Klotski block and moving the gate in Maxwell’s Maniac. Audio captures contained PCM changes during Piano, Canyon, Moon Walk, Freddi Fish, the Rescue episodes and Lemmings.

A second sequence reopened a saved note at every desktop size, including a return to VGA. The desktop responded after 62 seconds idle. A separate removable-media check read two different text files at the same path on successive test floppies and ejected the second disk. The exhibit does not require a floppy drive. A reduced-cache run exercised Coloring Book, Piano and SkiFree. The Zero 2 W profile requests 32 MiB. The x86 emulator package lacks the tcg-tb-evict feature, so the launcher used 64 MiB. Catalog checks retained the existing Zero 2 W, Pi 4, Pi 5, Gemini and x86 eligibility. No physical board or hardware audio was tested.
