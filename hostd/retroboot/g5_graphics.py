"""Headless EGL Desktop OpenGL 3.3 Core DRM render-node probe for Power Mac G5 Radeon 9800.

Matches the isolated-child contract of ``osx_graphics.py`` and the Linux EGL
implementation of QEMU's ``ati_r350_gl.c`` (``EGL_OPENGL_API`` 0x30A2,
``EGL_EXT_platform_device``, OpenGL 3.3 Core surfaceless context, rejecting
Mesa software rasterizers).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

FEATURE = "g5-ati-r350-egl-1"
_host_gl: dict | None = None

AVAILABILITY = {
    "package": "Power Mac G5 emulator package is not installed on this system.",
    "checking": "Checking this system's graphics hardware…",
    "host-gl": "No hardware OpenGL 3.3 graphics device is available on this system; Radeon 9800 runs without 3D acceleration.",
    "rom": "ATI Radeon 9800 G5 FCode ROM is missing; install or download the ROM to enable Radeon 9800 graphics.",
}


def human_reason(
    reason: str | None,
    *,
    sysfs_drm: str | Path | None = None,
    dmi_dir: str | Path | None = None,
) -> str | None:
    """Return a clean, jargon-free explanation for a G5 host GL status reason."""
    if reason is None:
        return None
    if reason == "checking":
        return AVAILABILITY["checking"]
    from . import gpuinfo
    drm_path = gpuinfo.DEFAULT_SYSFS_DRM if sysfs_drm is None else sysfs_drm
    dmi_path = gpuinfo.DEFAULT_DMI_DIR if dmi_dir is None else dmi_dir
    cards = gpuinfo.collect_host_graphics(sysfs_drm=drm_path, dmi_dir=dmi_path).get("cards") or ()
    return gpuinfo.human_gl_reason(reason, cards=cards, dmi_dir=dmi_path)


def availability_message(why: str | None) -> str | None:
    """Return a user-facing availability message for ``why_not()``."""
    if why is None:
        return None
    if why == "host-gl":
        info = host_gl()
        if info and info.get("reason"):
            return human_reason(info.get("reason"))
    return AVAILABILITY.get(why)


def why_not(paths, roms=None) -> str | None:
    """Return why Power Mac G5 Radeon 9800 3D acceleration is unavailable, or None when ready."""
    from . import g5, roms as rom_mod

    pkg = getattr(paths, "qemu_g5_package", None)
    if not g5.package_capable(pkg):
        return "package"
    if host_gl() is None:
        return "checking"
    if not hardware_ready():
        return "host-gl"
    if roms is None and getattr(paths, "roms_dir", None) is not None:
        roms = rom_mod.RomManager(paths.roms_dir)
    if roms is None or not roms.available(rom_mod.RADEON_9800_KIND):
        return "rom"
    return None


def set_host_gl(info: dict | None) -> None:
    global _host_gl
    _host_gl = info


def host_gl() -> dict | None:
    return _host_gl


def node_path(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"/dev/dri/renderD[0-9]+", value) is not None


def hardware_ready(info: dict | None = None) -> bool:
    from .graphics import is_software
    info = host_gl() if info is None else info
    return bool(
        info
        and info.get("ok") is True
        and info.get("software") is False
        and node_path(info.get("render_node"))
        and isinstance(info.get("renderer"), str)
        and info["renderer"]
        and not is_software(info["renderer"])
        and "software rasterizer" not in info["renderer"].lower()
    )


def rv100_hardware_ready(info: dict | None = None) -> bool:
    info = host_gl() if info is None else info
    return hardware_ready(info) and (info is not None and info.get("gles_ok") is not False)


# Runs in an isolated child as the eventual guest user; never loads EGL/GL in hostd.
PROBE = r'''
import ctypes as C, json, sys
def fail(reason):
    print(json.dumps({"ok":False,"reason":reason}));sys.exit(0)
try: egl=C.CDLL("libEGL.so.1")
except OSError: fail("no-libegl")
gl=None
for _lib in ("libOpenGL.so.0","libGL.so.1"):
    try:
        gl=C.CDLL(_lib)
        break
    except OSError:
        pass
if gl is None: fail("no-libgl")
P=C.c_void_p; I=C.c_int; U=C.c_uint
egl.eglGetProcAddress.argtypes=[C.c_char_p];egl.eglGetProcAddress.restype=P
def function(name,result,args):
    address=egl.eglGetProcAddress(name.encode())
    if not address: fail("egl-device-api")
    return C.CFUNCTYPE(result,*args)(address)
egl.eglQueryString.argtypes=[P,I];egl.eglQueryString.restype=C.c_char_p
extensions=set((egl.eglQueryString(None,0x3055) or b"").decode().split())
if "EGL_EXT_platform_device" not in extensions or not (
    "EGL_EXT_device_base" in extensions or
    {"EGL_EXT_device_enumeration","EGL_EXT_device_query"}.issubset(extensions)):
    fail("egl-device-api")
devices=function("eglQueryDevicesEXT",U,[I,P,P])
device_string=function("eglQueryDeviceStringEXT",C.c_char_p,[P,I])
display_attribute=function("eglQueryDisplayAttribEXT",U,[P,I,P])
get_display=function("eglGetPlatformDisplayEXT",P,[U,P,P])
count=I()
if not devices(0,None,C.byref(count)) or not 0<count.value<=64:fail("egl-device-count")
capacity=count.value;listed=(P*capacity)()
if not devices(capacity,listed,C.byref(count)) or not 0<count.value<=capacity:fail("egl-device-count")
selected=[]
for device in listed[:count.value]:
    ext=set((device_string(device,0x3055) or b"").decode().split())
    if "EGL_EXT_device_drm_render_node" not in ext:continue
    node=device_string(device,0x3377)
    if node and node.decode()==sys.argv[1]:
        if "EGL_MESA_device_software" in ext:fail("software-only")
        selected.append(device)
if len(selected)!=1:fail("egl-device-match")
dpy=get_display(0x313F,selected[0],None)
egl.eglInitialize.argtypes=[P,P,P];egl.eglInitialize.restype=U
if not dpy or not egl.eglInitialize(dpy,None,None):fail("egl-init")
actual=C.c_ssize_t()
if not display_attribute(dpy,0x322C,C.byref(actual)) or actual.value!=selected[0]:fail("egl-device-identity")
ext=set((egl.eglQueryString(dpy,0x3055) or b"").decode().split())
if not {"EGL_KHR_surfaceless_context","EGL_KHR_no_config_context"}.issubset(ext):fail("gl-context")
egl.eglBindAPI.argtypes=[U];egl.eglBindAPI.restype=U
if not egl.eglBindAPI(0x30A2):fail("gl-context")
attrs=(I*7)(0x3098,3,0x30FB,3,0x30FD,1,0x3038)
egl.eglCreateContext.argtypes=[P,P,P,P];egl.eglCreateContext.restype=P
ctx=egl.eglCreateContext(dpy,None,None,attrs)
egl.eglMakeCurrent.argtypes=[P,P,P,P];egl.eglMakeCurrent.restype=U
if not ctx or not egl.eglMakeCurrent(dpy,None,None,ctx):fail("gl-context")
gl.glGetString.argtypes=[U];gl.glGetString.restype=C.c_char_p
r=gl.glGetString(0x1F01);v=gl.glGetString(0x1F02)
if not r or not v:fail("gl-context")
r=r.decode("latin-1");v=v.decode("latin-1")
if any(x in r.lower() for x in ("llvmpipe","softpipe","swrast","lavapipe","software rasterizer")):fail("software-only")
gles_ok=False
try:
    gles=C.CDLL("libGLESv2.so.2")
    if egl.eglBindAPI(0x30A0):
        gattrs=(I*5)(0x3098,3,0x30FB,0,0x3038)
        gctx=egl.eglCreateContext(dpy,None,None,gattrs)
        if gctx and egl.eglMakeCurrent(dpy,None,None,gctx):
            gles.glGetString.argtypes=[U];gles.glGetString.restype=C.c_char_p
            gr=gles.glGetString(0x1F01);gv=gles.glGetString(0x1F02)
            if gr and gv:
                gr=gr.decode("latin-1")
                if not any(x in gr.lower() for x in ("llvmpipe","softpipe","swrast","lavapipe","software rasterizer")):
                    gles_ok=True
except Exception:
    gles_ok=False
print(json.dumps({"ok":True,"render_node":sys.argv[1],"renderer":r,"version":v,"software":False,"gles_ok":gles_ok}))
'''


def probe_host_gl(run_as: str | None = None, dev: str = "/dev/dri", timeout: float = 5.0) -> dict:
    from .graphics import GUEST_GROUPS, render_nodes
    nodes = [node for node in render_nodes(dev) if node_path(node)]
    info: dict[str, Any] = {
        "ok": False,
        "reason": "no-render-node",
        "render_nodes": nodes,
        "checked_at": time.time(),
        "attempts": [],
    }
    identity: dict[str, Any] = {}
    if run_as and os.geteuid() == 0:
        import grp
        import pwd
        try:
            user = pwd.getpwnam(run_as)
            groups = []
            for name in GUEST_GROUPS:
                try:
                    groups.append(grp.getgrnam(name).gr_gid)
                except KeyError:
                    pass
            identity = {"user": user.pw_uid, "group": user.pw_gid, "extra_groups": groups}
        except KeyError:
            return {**info, "reason": "guest-user"}
    deadline = time.monotonic() + timeout
    for node in nodes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            info["reason"] = "probe-timeout"
            break
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-c", PROBE, node],
                capture_output=True,
                text=True,
                timeout=min(5.0, remaining),
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
                **identity,
            )
            got = json.loads(result.stdout.strip().splitlines()[-1])
            if result.returncode or not isinstance(got, dict):
                raise ValueError("probe failed")
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            got = {"ok": False, "reason": "probe-failed"}
        info["attempts"].append({"node": node, "reason": got.get("reason")})
        if hardware_ready(got) and got["render_node"] == node:
            res = {**info, **got, "reason": None}
            set_host_gl(res)
            return res
        info["reason"] = got.get("reason") or "egl-device-identity"
    set_host_gl(info)
    return info


def ui_status(
    paths,
    roms=None,
    package_present: bool | None = None,
    *,
    machine=None,
    settings: dict | None = None,
    running: dict | None = None,
) -> dict:
    """Return G5 graphics & ROM status summary for ``status.graphics.g5``."""
    from . import g5, roms as rom_mod
    info = host_gl()
    ready = hardware_ready(info)
    r9800 = bool(roms.available(rom_mod.RADEON_9800_KIND)) if roms is not None else False
    r7000 = bool(roms.available(rom_mod.RADEON_7000_KIND)) if roms is not None else False
    pkg_ok = g5.package_capable(paths.qemu_g5_package) if package_present is None else bool(package_present)
    rv100_cap = g5.rv100_gl_capable(paths.qemu_g5_package) if package_present is not False else False
    raw_reason = None if ready else (info.get("reason") if info else "checking")
    friendly_reason = None if ready else human_reason(raw_reason)
    out = {
        "emulator_present": pkg_ok,
        "hardware_ready": ready,
        "rv100_gl_capable": rv100_cap,
        "rv100_hardware_ready": rv100_hardware_ready(info),
        "checked": info is not None,
        "reason": friendly_reason,
        "reason_code": raw_reason,
        "message": friendly_reason,
        "renderer": info.get("renderer") if info else None,
        "version": info.get("version") if info else None,
        "render_node": info.get("render_node") if info else None,
        "render_nodes": len((info or {}).get("render_nodes") or []),
        "software": info.get("software") if info else None,
        "radeon9800_rom": r9800,
        "radeon7000_rom": r7000,
        "default_graphics": g5.RADEON_9800,
        "default_gl_mode": "on" if ready else "off",
    }
    if machine is not None and getattr(machine, "g5", False):
        resolved = g5.resolve_graphics(machine, settings or {}, paths, stage_rom=False)
        out.update({
            "requested_card": resolved["requested"],
            "requested_gl_mode": resolved["requested_gl_mode"],
            "effective_card": resolved["card"],
            "effective_gl_mode": resolved["gl_mode"],
            "fallback": resolved.get("fallback"),
            "gl_fallback": resolved.get("gl_fallback"),
            "running_card": running.get("card") if running else None,
            "running_gl_mode": running.get("gl_mode") if running else None,
        })
    return out
