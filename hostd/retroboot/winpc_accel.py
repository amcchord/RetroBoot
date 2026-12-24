"""Select the Windows accelerator at the verified guest launch boundary."""
from __future__ import annotations

import grp
import os
import platform
import stat
from pathlib import Path

from . import winpc, winpc_gpu
from .machines import WINPC

# These images have the tested Intel IDE and Voodoo drivers. Do not infer
# compatibility from a Windows label on a custom disk or a future image.
# Pre-DMA disks can spend nearly a second in port I/O during a save on
# KVM. Keep their existing default even if the owner later enables DMA.
AUTOMATIC = ("win-98-base-v4", "win-98-deluxe-v9", "win-98-mega-deluxe-v5", *winpc.RADEON_98)
WIN98_IMAGES = AUTOMATIC + (
    "win-98-base-v3", "win-98-deluxe-v6", "win-98-mega-deluxe-v2",
    "win-98-deluxe-v7", "win-98-mega-deluxe-v3",
    "win-98-deluxe-v8", "win-98-mega-deluxe-v4",
)
FEATURE = "x86-kvm-ordered-fifo-1"
RADEON_TIMER = "x86-defer-ticks-2"
VOODOO_GL = "voodoo2,gl=on,addr=0x3"


def physical_x86(cpuinfo: str) -> bool:
    # Nested KVM can boot, yet be slower than TCG on I/O-heavy Windows guests.
    flags = [set(line.partition(":")[2].split()) for line in cpuinfo.splitlines()
             if line.partition(":")[0].strip() == "flags"]
    return bool(flags) and all("hypervisor" not in f and ("vmx" in f or "svm" in f) for f in flags)


def _alder_lake_n() -> bool:
    """Use the in-kernel interrupt controller on Intel family 6 model BE."""
    try:
        first = Path("/proc/cpuinfo").read_text().split("\n\n", 1)[0]
    except (OSError, UnicodeError):
        return False
    cpu = {k.strip(): v.strip() for line in first.splitlines()
           for k, sep, v in [line.partition(":")] if sep}
    return (cpu.get("vendor_id"), cpu.get("cpu family"), cpu.get("model")) == (
        "GenuineIntel", "6", "190")


def kvm_group() -> int | None:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        return None
    try:
        if not physical_x86(Path("/proc/cpuinfo").read_text()) or Path("/sys/hypervisor/type").exists():
            return None
        gid = grp.getgrnam("kvm").gr_gid
        dev = Path("/dev/kvm").lstat()
        if (gid > 0 and stat.S_ISCHR(dev.st_mode) and dev.st_uid == 0 and
                dev.st_gid == gid and dev.st_mode & 0o060 == 0o060):
            return gid
    except (KeyError, OSError, UnicodeError):
        pass
    return None


def select(spec: dict) -> tuple[list[str], int | None]:
    """The stored argv is the portable boot path. Only amend a verified launch."""
    argv = spec["argv"]
    package = spec["package"]
    root = Path(package["root"]).resolve()
    mode = spec.get("winpc_accel", "auto")
    template = spec.get("winpc_template")
    if mode == "auto":
        if template not in AUTOMATIC:
            return argv, None
    elif mode != "kvm" or template not in WIN98_IMAGES:
        return argv, None
    if (spec.get("family") != WINPC or spec.get("guest_os") != "win98" or
            spec.get("run_as") != "rbguest" or
            os.environ.get("RETROBOOT_WINPC_ACCEL") == "tcg" or
            len(argv) < 7 or winpc.PACKAGE_BIN not in package["verify"] or argv[0] != str(root / winpc.PACKAGE_BIN) or
            argv[1:2] != ["-accel"] or not argv[2].startswith("tcg,") or
            argv.count("-accel") != 1 or "-smp" in argv or "-vnc" in argv or
            "order=cd" not in argv or "-cpu" not in argv):
        return argv, None
    features = winpc.package_features(root)
    if FEATURE not in features:
        return argv, None
    # KVM with the ordinary Voodoo MMIO path can stall games during
    # loading. A PC with no 3D card can still accelerate its desktop.
    if any(arg.startswith("voodoo2,") and arg != VOODOO_GL for arg in argv):
        return argv, None
    index = argv.index("-cpu") + 1
    if index >= len(argv) or argv[index] not in ("pentium2", "pentium2,x-rb-irq-poll=on"):
        return argv, None
    gid = kvm_group()
    if gid is None:
        return argv, None
    result = argv.copy()
    # KVM otherwise substitutes the AMD host vendor, which can make old
    # dispatch code select 3DNow! instructions this CPU model does not expose.
    result[index] += ",vendor=GenuineIntel"
    if VOODOO_GL in result:
        result[result.index(VOODOO_GL)] += ",x-ordered-fifo=on"
    # Keep the portable accelerator as QEMU's second choice. Both the
    # ordered FIFO and the version 2 timer option are inert under TCG.
    if (template in AUTOMATIC and winpc_gpu.radeon(argv) and
            {winpc.RADEON_FEATURE, winpc.RB_DISPLAY_FEATURE, RADEON_TIMER} <= features and
            not _alder_lake_n()):
        result[1:1] = ["-accel", "kvm,kernel-irqchip=split",
                       "-global", "isa-i8259.x-rb-defer-ticks=on"]
    else:
        result[1:1] = ["-accel", "kvm"]
    return result, gid
