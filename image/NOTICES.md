# RetroBoot appliance image notices

The appliance root filesystem is assembled from Debian 13 ("trixie") packages.
Each package's license is in `/usr/share/doc/<package>/copyright` (kept in the
image; other documentation is excluded). The image manifest
(`retroboot-<ver>-<flavor>.manifest.json`) lists every package, its version and
its archive component.

Packages from outside Debian `main`:

| Package | Component | License / status |
| --- | --- | --- |
| hfsprogs | non-free | Apple Public Source License 2.0 (APSL). Debian classifies the APSL as non-free (DFSG); redistribution is permitted under the APSL's terms, which require source availability for modifications. Used offline by hostd to check/repair the Mac OS HFS+ volume. |
| firmware-intel-graphics, firmware-iwlwifi, firmware-sof-signed, intel-microcode | non-free-firmware | Redistributable binary firmware under the vendors' licenses (see each copyright file). Needed for Intel graphics, Wi-Fi and audio on the N150 target. |
| firmware-cirrus | non-free-firmware | Redistributable binary firmware under Cirrus Logic's license (LICENSE.cirrus; binary-redist-Cirrus in the copyright file). DSP firmware and per-model tuning for CS35L41/CS35L54/CS35L56 laptop speaker amplifiers (ThinkPad Z13 Gen 1 and others). |

RetroBoot-built components:

- Intel Precise Touch and Stylus on PC images uses the
  [linux-surface IPTS driver](https://github.com/linux-surface/linux-surface/tree/b9c7ea762c1c4932ca804525447bc571eb88ce90/patches/7.3)
  and [iptsd](https://github.com/linux-surface/iptsd/tree/86ac2dec6080d74196cf3bf4090f3c1a53df5ccd)
  (GPL-2.0-or-later). The pinned sources, build instructions and local changes are
  specified in `image/scripts/ipts/`. Keep the cached sources, Meson dependencies,
  Debian kernel sources and local patches with the corresponding source for the image.
  The daemon license and dependency notices are installed under `/usr/share/doc/iptsd`.

- GRUB 2.12 (GPL-3.0-or-later), rebuilt from Debian source package grub2
  2.12-9+deb13u2 with `--enable-quiet-boot` and the patch in
  `image/grub/patches/` (cursor hidden at start, optional screen preservation).
  Corresponding source: the Debian source package plus that patch.
- The QEMU emulator packages (GPL-2.0-or-later) and other RetroBoot components carry
  their own notices under `/usr/lib/retroboot/`.
- **PowerPC Mac (`qemu-system-ppc`, `qemu-system-ppc64`), ATI Radeon & WebProxy learnings:**
  - **Jeroen Meijer (`@jm2`):** ATI Radeon texture alpha (`fix/ati-texture-alpha`, PR #27), ATI wait-until-idle / 2D sync / retire-tracking / lazy-readback optimizations (`perf/ati-readbacks`, PR #28), and PowerPC Fast-FPU / VMX FMA3 optimizations (`perf/ppc-fast-fpu`, PR #29).
  - **[`amcchord/ClassicMac`](https://github.com/amcchord/ClassicMac) (5.5.0):** ATI Radeon R100/RV100 `>1,024` texture eviction fixes, Apple/Bandai Pippin TAOS VBL/GrandCentral/AppleJack/Red Book CD-DA SCSI emulation and catalog extraction, live CD-ROM hot-swap/eject, additional hard drives, and SLIRP port forwarding designs.
  - **[`dadanobel/ptolemy`](https://github.com/dadanobel/ptolemy) (`GPL-2.0-or-later`):** ARM64 NEON AltiVec/VMX fast-FPU path (`epicycle/vmx_neon.h`), ATI R300/R350 rendering fixes (`RB3D_BLENDCNTL` discard gating and DXT1 1-bit alpha preservation), and WebProxy `<noscript><meta http-equiv="refresh">` redirect-trap filtering.
- **Power Mac G5 runtime (`qemu-g5`, `qemu-system-ppc64` & `openbios-ppc64-g5`, GPL-2.0-or-later):** Built from **Howard Spoelstra (`@cat7`)**'s [`cat7/qemu`](https://github.com/cat7/qemu/tree/G5-openbios) (`G5-openbios` branch, commit `8aae3e17`) and [`cat7/openbios`](https://github.com/cat7/openbios/tree/G5-openbios) (`G5-openbios` branch, commit `de698b8e`), with RetroBoot's display backend and Linux DRM/EGL OpenGL 3.3 Core ATI Radeon 9800 adapter in `emulator/g5/`.

Guest operating system software (Mac OS ROMs, disks, applications) is never part
of a distributable image. Private lab images that embed a guest fixture stay in
private lab storage.

## Platinum Icon Pack Attribution (Iconfactory Copland Freeware)

When building a local Platinum asset bundle (`python3 -m rbplatinum build --icon-pack DIR`),
icons not present in the user's Mac OS 9 system resources can be sourced from
**The Iconfactory** Copland-style freeware collections
(<https://freeware.iconfactory.com/search/copland>):

- **World of Copland: 1, 2, 3, 4, 5, 6** (`woc1`–`woc6`) — Copyright © The Iconfactory, Inc.
- **Total Web Elements** (`webe`) — Copyright © The Iconfactory, Inc.
- **IF 200th Set** (`200t`) — Copyright © The Iconfactory, Inc.
- **G4 2.0** (`g4cd`) — Copyright © The Iconfactory / Apple Computer
- **The Folder Collection** (`fldc`) — by Craig Hockenberry, Copyright © The Iconfactory, Inc.
- **Toy Factory** (`toyf`) — by Talos Tsui, Copyright © The Iconfactory (subject property trademarks remain with their respective holders)

Per The Iconfactory's `License.txt` and ReadMe terms included with each archive,
these freeware icons are intended for personal desktop use only, may not be
redistributed or sold in physical or electronic form, and must retain their
ReadMe and `License.txt` files. RetroBoot does not include Iconfactory binary
assets in its source repository or redistributable public artifacts.

## Optional Windows guest downloads

Windows 3.11 Base v2 and later, Deluxe v3 and later and Mega Deluxe v3 include a modified WINVBE 1.3 display
driver. The [corresponding source](https://github.com/amcchord/RetroBoot/releases/download/v7.5.1/RetroBoot-WINVBE-7.3.0-source.zip)
includes the GPLv3 license, the x86emu notice and the build scripts.
See the [driver build instructions](../apps/windows/win311/README.md).
The Windows installations and applications require separate licenses.
