"""Slot guard: a new RetroBoot version gets one try, and only a limited time to prove itself.

Runs on every boot as ``retroboot-slot-guard.service`` (kernel argument
``retroboot.trial=1`` only).  hostd writes ``/run/retroboot/update/healthy.json`` once
Mac OS has shown genuine content (or the classic panel is up with Mac OS deliberately
not started) and it has committed the slot in the GRUB environment.  Without that
within ``--deadline`` seconds of power-on (CLOCK_BOOTTIME) the guard restarts the
computer; GRUB already spent this slot's try, so the previous version starts.  This
covers a hostd crash loop, a presenter that never shows anything and a Mac OS that
never starts.  A kernel panic reboots by itself (``panic=10`` on trial boots); a
hang before userspace needs a power cycle, after which the previous version starts.

Standard library only; imports ``slotenv`` by file so a broken hostd package in the
new slot cannot break the guard.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slotenv  # noqa: E402

LIFECYCLE = "/var/lib/retroboot/logs/lifecycle.jsonl"


def boottime() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def record(event: str, **fields) -> None:
    rec = {"t_mono": round(time.monotonic(), 6), "t_wall": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "source": "slot-guard", "event": event, **fields}
    try:
        rec["boot_id"] = open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        pass
    print(json.dumps(rec), flush=True)
    try:
        fd = os.open(LIFECYCLE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (json.dumps(rec) + "\n").encode())
        finally:
            os.close(fd)
    except OSError:
        pass


def committed(esp: str, slot: str) -> bool:
    try:
        os.listdir(esp)
    except OSError:
        pass
    try:
        env, _ = slotenv.read_env(esp)
    except Exception:
        return False
    return env.get("rb_active") == slot and not env.get("rb_next")


def committed_gemini(initrd_state: dict, slot: str, sysfs: str = "/sys") -> bool:
    linux_dev = initrd_state.get("RB_LINUX_DEV")
    if not linux_dev:
        try:
            linux_dev = slotenv.gemini_layout(sysfs).get("linux_dev")
        except Exception:
            return False
    if not linux_dev:
        return False
    if os.path.isdir(linux_dev):
        try:
            env, _ = slotenv.read_env(linux_dev, env_name=slotenv.GEMINI_ENV_NAME)
            return env.get("rb_active") == slot and not env.get("rb_next")
        except Exception:
            return False
    mnt = tempfile.mkdtemp(prefix="rb-guard-")
    mounted = False
    try:
        r = subprocess.run(["mount", "-t", "ext4", "-o", "ro,noload", linux_dev, mnt], capture_output=True)
        if r.returncode != 0:
            return False
        mounted = True
        env, _ = slotenv.read_env(mnt, env_name=slotenv.GEMINI_ENV_NAME)
        return env.get("rb_active") == slot and not env.get("rb_next")
    except Exception:
        return False
    finally:
        if mounted:
            subprocess.run(["umount", mnt], capture_output=True)
        try:
            os.rmdir(mnt)
        except OSError:
            pass


def _is_committed(mode: str, esp: str, initrd_state: dict, slot: str, sysfs: str) -> bool:
    if mode == "usb":
        return False  # Only the health flag applies. No internal EFI partition.
    if mode == "gemini":
        return committed_gemini(initrd_state, slot, sysfs=sysfs)
    return committed(esp, slot)


def main(argv) -> int:
    deadline = 300.0
    esp = "/boot/efi"
    run_dir = "/run/retroboot"
    mode = "auto"
    cmdline_path = "/proc/cmdline"
    initrd_state_path = slotenv.GEMINI_INITRD_STATE
    sysfs = "/sys"
    if "--deadline" in argv:
        deadline = float(argv[argv.index("--deadline") + 1])
    if "--esp" in argv:
        esp = argv[argv.index("--esp") + 1]
    if "--run-dir" in argv:
        run_dir = argv[argv.index("--run-dir") + 1]
    if "--mode" in argv:
        mode = argv[argv.index("--mode") + 1]
    if "--cmdline" in argv:
        cmdline_path = argv[argv.index("--cmdline") + 1]
    if "--initrd-state" in argv:
        initrd_state_path = argv[argv.index("--initrd-state") + 1]
    if "--sysfs" in argv:
        sysfs = argv[argv.index("--sysfs") + 1]

    cmd = slotenv.read_cmdline(cmdline_path)
    initrd_state = slotenv.read_gemini_initrd_state(initrd_state_path)
    if mode == "gemini" or (mode == "auto" and cmd.get("retroboot.trial") != "1"
                            and initrd_state.get("RB_TRIAL") == "1"):
        eff_mode = "gemini"
        if initrd_state.get("RB_TRIAL") != "1":
            return 0
        slot = initrd_state.get("RB_SLOT")
        if slot not in slotenv.SLOTS:
            return 0
    else:
        eff_mode = mode if mode != "auto" else "grub"
        if cmd.get("retroboot.trial") != "1":
            return 0
        slot = cmd.get("retroboot.slot")

    if cmd.get("rb.usb") in slotenv.SLOTS:
        eff_mode = "usb"
    record("slot_guard_armed", slot=slot, mode=eff_mode, deadline_s=deadline, uptime_s=round(boottime(), 1))
    flag = slotenv.health_flag(run_dir)
    n = 0
    while boottime() < deadline:
        if flag.exists():
            record("slot_guard_done", slot=slot, mode=eff_mode, via="health", uptime_s=round(boottime(), 1))
            return 0
        n += 1
        if n % 5 == 0 and boottime() > 30 and _is_committed(eff_mode, esp, initrd_state, slot, sysfs):
            record("slot_guard_done", slot=slot, mode=eff_mode, via="environment", uptime_s=round(boottime(), 1))
            return 0
        time.sleep(2)
    if flag.exists() or _is_committed(eff_mode, esp, initrd_state, slot, sysfs):
        return 0
    record("slot_guard_timeout", slot=slot, mode=eff_mode, uptime_s=round(boottime(), 1),
           action="restart into the previous version")
    subprocess.run(["sync"])
    subprocess.run(["systemctl", "reboot"])
    time.sleep(120)
    record("slot_guard_force", slot=slot, mode=eff_mode)
    subprocess.run(["systemctl", "reboot", "--force", "--force"])
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
