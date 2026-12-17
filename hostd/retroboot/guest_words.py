"""Guest identity for user-facing status. A theme or the next disk cannot identify a session."""

WINDOWS = {"win311": "Windows 3.11", "win95": "Windows 95", "win98": "Windows 98 SE"}
MACS = {"powermac", "powermac-g5", "quadra800", "compact68k", "oldworld-ppc"}


def guest_name(machine, *, version=False):
    family = getattr(machine, "family", None)
    profile = getattr(machine, "guest_os", None) or (getattr(machine, "meta", None) or {}).get("guest_os")
    if family == "winpc" or getattr(machine, "winpc", False) or profile in WINDOWS:
        return WINDOWS.get(profile, "Windows") if version else "Windows"
    if family == "pippin" or getattr(machine, "pippin", False):
        return "Pippin"
    if family in MACS or profile == "classic" or getattr(machine, "osx", False):
        return "Mac OS X" if version and getattr(machine, "osx", False) else "Mac OS"
    return "System"


def startup_machine(app):
    """Saved choice for the next launch, independent of the last session."""
    desired = getattr(getattr(app, "settings", None), "desired", {})
    mid = desired.get("machine.active")
    if mid:
        return app.machines.get(mid)
    return app.supervisor.active_machine()


def boot_events(machine, timeline):
    name = guest_name(machine, version=True)
    mac = guest_name(machine) == "Mac OS"
    labels = {
        "guest_start": f"{name} emulator launched",
        "qmp_connected": "Connected to emulator",
        "guest_running": "Emulator running",
        "guest_content": f"First {name} video detected" if name != "System" else "First video detected",
        "guest_revealed": "Shown on the display",
        "boot_handoff": "Clock handoff requested",
        "finder_detected": "Finder detected",
        "osx_finder_visible": "Finder visible",
        "mac_os_started": "Idle detected",
        "guest_idle": "Idle detected",
        "guest_paused": "Paused at startup options",
        "guest_resumed": "Resumed",
        "disk_repair": "Disk checked",
        "guest_prep": "Disk prepared",
        "clean_request": "Shut down requested",
        "restart_request": "Restart requested",
        "power_key_sent": "Power key sent",
        "guest_exited": f"{name} emulator stopped",
    }
    for event in timeline:
        key = event["event"]
        if key in ("finder_detected", "osx_finder_visible") and not mac:
            continue  # Older sessions could mistake a PC menu bar for the Finder.
        if key == "mac_os_started" and not mac:
            key = "guest_idle"
        if event["t"] >= 0 and key in labels:
            yield {"id": key.replace("_", "-"), "label": labels[key], "t_ms": int(event["t"] * 1000)}
