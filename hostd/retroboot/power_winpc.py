"""Ask Windows itself to exit. Only a guest shutdown event and exit prove success."""
from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any


async def send_ctrl_alt_del(qmp: Any) -> dict[str, Any]:
    """Send Ctrl+Alt+Del directly to the active Windows PC guest via QMP."""
    if qmp is None or not getattr(qmp, "connected", False):
        raise RuntimeError("Guest QMP control is not connected.")
    await qmp.send_key("ctrl", "alt", "delete")
    return {"ok": True, "action": "send-cad"}


# Threshold-mask digests from the English 3.11 and 95 desktops. Coordinates
# are relative to dialog centers, except Start and the bottom of its menu.
def _match(frame, x, y, w, h, digest, kind="dark"):
    width, height, rgb = frame
    if x < 0 or y < 0 or x + w > width or y + h > height:
        return False
    mask = bytearray()
    for row in range(y, y + h):
        start = (row * width + x) * 3
        line = rgb[start:start + w * 3]
        for r, g, b in zip(line[::3], line[1::3], line[2::3]):
            mask.append(b - r > 32 if kind == "blue" else
                        min(r, g, b) > 200 if kind == "light" else max(r, g, b) < 90)
    return hashlib.sha256(mask).hexdigest() == digest


def _program_manager(frame):
    # Locate a movable title by the first row of the text, then require the
    # full highlighted title. An inactive window has a white title bar.
    width, height, rgb = frame
    blue = rgb[2::3].translate(bytes(int(x > 170) for x in range(256)))
    prefix = b"\1" + b"\0" * 7 + b"\1" * 52 + b"\0\0"
    pos = blue.find(prefix)
    for _ in range(32):
        if pos < 0:
            break
        if _match(frame, pos % width, pos // width, 116, 12,
                  "4d4cfe3b32975baaeccad0d2e8e410fecfecac3c7b94ea7c937aeea139b4c107", "blue"):
            return True
        pos = blue.find(prefix, pos + 1)
    return False


def state(profile, frame):
    if not frame:
        return None
    width, height, rgb = frame
    if width < 640 or height < 480 or len(rgb) != width * height * 3:
        return None
    x, y = width // 2, height // 2
    if profile == "win311":
        if (_match(frame, x-37, y-48, 94, 15, "26934c6786c786c7f2000cf0d4c08a66263e9d7a502fa63d6bbde3216894b398")
                and _match(frame, x-88, y-15, 205, 14, "ba2052e08d36bbe0fc448e97885d83de8e2ef9df749561693b6444c975ec0efa")
                and _match(frame, x-87, y+18, 175, 23, "b51c1ab1717a92fcbd8fff29bbfa10152fdf464529da774ac0008043bd3af7d8")):
            return "exit"
        if (_match(frame, x-23, y-95, 65, 15, "910b814e3b26ca5c20053c869ea47618cc48275fb31906dd1515d44e98935958")
                and _match(frame, x-138, y+36, 79, 23, "9cafd07b5f2ec92a09bc4d59844d632df9d2fdf759529d8f09ebd81a2b1394a8")):
            for row in range(y-72, y+8, 13):
                if _match(frame, x-134, row, 102, 11,
                          "b08674b2c8b8291b862e51869c58456debb500550cdbdaa962fe57a42c3b3fe8", "blue"):
                    return "selected"
            return "tasks"
        if _program_manager(frame):
            return "progman"
    elif profile == "win95":
        # Match the selected Shut Down radio option as well as the question.
        if (_match(frame, x-170, y-107, 120, 14, "af4ed76899175827d8461f31e90141c2bbd2683b939aeb7217b543bcb7dd1b52", "light")
                and _match(frame, x-116, y-47, 145, 19, "49f2d9ac5a90d894099d731ee72eb017951dbaf30d87f928fe673b246fed2640")):
            return "exit"
        if _match(frame, 68, height-52, 66, 16, "5140d3b0aa141bf89a2813fd4824caaa4e655ad98d9d08e86889330ec9c520c7"):
            return "start-menu"
        if _match(frame, 24, height-20, 28, 13, "8794414e88c907332bf9de180abfd8b6d9a00d3f2c7f3fa19e7e5655023f45fd"):
            return "desktop"
    return None


async def request_shutdown(qmp, profile, *, capture, alive, report, startup_timeout=30.0):
    """Observe each transition twice. Never close a foreground application,
    use End Task, or answer a save question. Unrecognized shells fail closed.
    """
    if not alive():
        return False
    if profile == "win98":
        await qmp.execute("system_powerdown")
        return True

    async def wait(expected, seconds=8.0):
        previous = None
        deadline = time.monotonic() + seconds
        while alive() and time.monotonic() < deadline:
            current = await asyncio.to_thread(state, profile, await capture())
            if current in expected and previous == current and alive():
                report(current)
                return current
            previous = current
            await asyncio.sleep(0.25)
        return None

    if profile == "win311":
        current = await wait({"progman", "tasks", "selected", "exit"}, min(startup_timeout, 4.0))
        if not current and alive():
            # Switch via Task List when another application has the focus.
            await qmp.send_key("ctrl", "esc")
            current = await wait({"progman", "tasks", "selected", "exit"}, startup_timeout)
        if current == "tasks":
            await qmp.tap_key("p")
            current = await wait({"selected"})
        if current == "selected":
            await qmp.send_key("alt", "s")
            current = await wait({"progman"})
        if current == "progman":
            await qmp.send_key("alt", "f4")
            current = await wait({"exit"})
    elif profile == "win95":
        current = await wait({"desktop", "start-menu", "exit"}, startup_timeout)
        if current == "desktop":
            await qmp.send_key("ctrl", "esc")
            current = await wait({"start-menu"})
        if current == "start-menu":
            await qmp.tap_key("u")
            current = await wait({"exit"})
    else:
        return False
    if current != "exit" or not alive():
        return False
    await qmp.tap_key("ret")
    return True
