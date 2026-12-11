"""Host graphics card inventory and 3D acceleration summary.

Enumerates all DRM graphics adapters on single- and multi-GPU Linux hosts from
``/sys/class/drm``, resolves friendly vendor and device names from ``pci.ids``
plus a built-in fallback table, reads VRAM sizes from driver sysfs attributes
or PCI BARs, detects VirtualBox graphics controllers (``VMSVGA`` vs
``VBoxVGA``), and combines host GL probe results into plain, jargon-free
3D acceleration status for Diagnostics and Display UIs.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterable, Sequence

DEFAULT_SYSFS_DRM = "/sys/class/drm"
DEFAULT_DMI_DIR = "/sys/class/dmi/id"
DEFAULT_SYSFS_MODULE = "/sys/module"
DEFAULT_PCI_IDS_PATHS: tuple[str, ...] = (
    "/usr/share/misc/pci.ids",
    "/usr/share/hwdata/pci.ids",
    "/usr/share/pci.ids",
)

_CARD_RE = re.compile(r"^card(\d+)$")
_RENDER_RE = re.compile(r"^renderD(\d+)$")
_SOFTWARE_TOKENS = (
    "llvmpipe",
    "softpipe",
    "swrast",
    "lavapipe",
    "software rasterizer",
)

_VENDOR_ALIASES: dict[str, str] = {
    "1002": "AMD",
    "10de": "NVIDIA",
    "8086": "Intel",
    "15ad": "VMware",
    "80ee": "VirtualBox",
    "1af4": "Red Hat / VirtIO",
    "1234": "QEMU / Bochs",
    "1b36": "Red Hat",
    "1414": "Microsoft",
    "1a03": "ASPEED",
    "102b": "Matrox",
}

# Built-in fallback table keyed by lowercase "vvvv:dddd" when pci.ids is absent
# or lacks a specific device entry.
_PCI_DEVICE_FALLBACK: dict[str, tuple[str, str]] = {
    # Virtualization / Emulated GPUs
    "15ad:0405": ("VMware", "VMware SVGA II Adapter"),
    "15ad:0406": ("VMware", "VMware SVGA II Adapter (Fusion)"),
    "15ad:0710": ("VMware", "VMware SVGA Adapter"),
    "80ee:beef": ("VirtualBox", "VirtualBox Graphics Adapter"),
    "1af4:1050": ("Red Hat / VirtIO", "Virtio GPU"),
    "1234:1111": ("QEMU / Bochs", "QEMU Standard VGA (Bochs)"),
    "1b36:0100": ("Red Hat", "QXL Paravirtual Graphic Card"),
    "1414:5353": ("Microsoft", "Hyper-V Virtual VGA"),
    "1013:00b8": ("Cirrus Logic", "CL-GD5446 Virtual VGA"),
    # Common Intel GPUs (N100/N150/N5105/N4100/Core/Arc)
    "8086:3184": ("Intel", "Intel UHD Graphics 605"),
    "8086:3185": ("Intel", "Intel UHD Graphics 600"),
    "8086:4e55": ("Intel", "Intel UHD Graphics (Jasper Lake)"),
    "8086:4e61": ("Intel", "Intel UHD Graphics (Jasper Lake)"),
    "8086:4e71": ("Intel", "Intel UHD Graphics (Jasper Lake)"),
    "8086:46d0": ("Intel", "Intel Graphics (Alder Lake-N)"),
    "8086:46d1": ("Intel", "Intel Graphics (Alder Lake-N)"),
    "8086:46d2": ("Intel", "Intel Graphics (Alder Lake-N)"),
    "8086:46d4": ("Intel", "Intel Graphics (Twin Lake)"),
    "8086:9a49": ("Intel", "Intel Iris Xe Graphics"),
    "8086:a7a0": ("Intel", "Intel Iris Xe Graphics"),
    "8086:56a0": ("Intel", "Intel Arc A770 Graphics"),
    # Common AMD GPUs (Ryzen APUs / Radeon)
    "1002:150e": ("AMD", "AMD Radeon 890M Graphics"),
    "1002:15bf": ("AMD", "AMD Radeon 780M Graphics"),
    "1002:1681": ("AMD", "AMD Radeon 680M Graphics"),
    "1002:1636": ("AMD", "AMD Radeon Graphics (Renoir)"),
    "1002:1638": ("AMD", "AMD Radeon Graphics (Cezanne)"),
    "1002:163f": ("AMD", "AMD Radeon Graphics (Van Gogh)"),
    "1002:15d8": ("AMD", "AMD Radeon Vega Graphics"),
    "1002:15dd": ("AMD", "AMD Radeon Vega Graphics"),
    "1002:164e": ("AMD", "AMD Radeon Graphics (Raphael)"),
}

_VIRTUAL_VENDORS = frozenset({"15ad", "80ee", "1af4", "1234", "1b36", "1414"})
_VIRTUAL_DRIVERS = frozenset({
    "vmwgfx",
    "vboxvideo",
    "virtio_gpu",
    "virtio-gpu",
    "bochs",
    "bochs-drm",
    "qxl",
    "hyperv_drm",
    "cirrus",
    "vgem",
    "simple-framebuffer",
})
_SHARED_MEMORY_DRIVERS = frozenset({
    "i915",
    "xe",
    "virtio_gpu",
    "virtio-gpu",
    "vc4",
    "vc4-drm",
    "v3d",
    "simple-framebuffer",
})
_PCI_BAR1_VRAM_DRIVERS = frozenset({"vmwgfx", "nouveau", "nvidia"})
_PCI_BAR0_VRAM_DRIVERS = frozenset({"vboxvideo", "bochs", "bochs-drm", "qxl", "cirrus", "mgag200", "ast", "hyperv_drm"})


def is_software_renderer(renderer: str | None) -> bool:
    """Return True if *renderer* names a software rasterizer (never hardware 3D)."""
    low = (renderer or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in _SOFTWARE_TOKENS)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _parse_hex_id(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    if not re.fullmatch(r"[0-9a-f]{1,4}", s):
        return None
    return s.zfill(4)


def _parse_int(raw: str | None) -> int | None:
    if not raw:
        return None
    s = raw.strip().splitlines()[0].strip()
    try:
        return int(s, 0)
    except ValueError:
        return None


def _parse_uevent(path: Path) -> dict[str, str]:
    text = _read_text(path)
    if not text:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _driver_name(dev_dir: Path, uevent: dict[str, str]) -> str | None:
    drv_link = dev_dir / "driver"
    try:
        if drv_link.is_symlink() or drv_link.exists():
            return os.path.basename(os.path.realpath(drv_link))
    except OSError:
        pass
    if uevent.get("DRIVER"):
        return uevent["DRIVER"]
    # VirtIO DRM devices sometimes expose the driver on the child virtioN node
    # while the parent PCI device has virtio-pci.
    return None


def _find_pci_dir(dev_dir: Path) -> Path | None:
    """Return the sysfs directory carrying PCI vendor/device IDs (direct or parent)."""
    resolved = Path(os.path.realpath(dev_dir)) if dev_dir.exists() else dev_dir
    for candidate in (resolved, resolved.parent, dev_dir, dev_dir.parent):
        if (candidate / "vendor").is_file() and (candidate / "device").is_file():
            return candidate
        uev = _parse_uevent(candidate / "uevent")
        if "PCI_ID" in uev:
            return candidate
    return None


def _lookup_pci_ids(
    pairs: set[tuple[str, str, str | None, str | None]],
    pci_ids_paths: Sequence[str | Path],
) -> tuple[dict[str, str], dict[tuple[str, str], str], dict[tuple[str, str, str, str], str]]:
    """Scan pci.ids once for only the requested vendor/device/subsys IDs."""
    vendors_want = {v for v, _, _, _ in pairs}
    devs_want = {(v, d) for v, d, _, _ in pairs}
    subs_want = {(v, d, sv, sd) for v, d, sv, sd in pairs if sv and sd}
    vendor_names: dict[str, str] = {}
    device_names: dict[tuple[str, str], str] = {}
    subsys_names: dict[tuple[str, str, str, str], str] = {}
    if not pairs:
        return vendor_names, device_names, subsys_names

    for raw_path in pci_ids_paths:
        p = Path(raw_path)
        if not p.is_file():
            continue
        cur_vendor: str | None = None
        cur_device: str | None = None
        try:
            with p.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if not line or line.startswith("#") or line.startswith("\n"):
                        continue
                    if line.startswith("C "):
                        break
                    if line.startswith("\t\t"):
                        if cur_vendor and cur_device and (cur_vendor, cur_device) in devs_want:
                            m = re.match(r"^\t\t([0-9a-fA-F]{4})\s+([0-9a-fA-F]{4})\s+(.+)$", line)
                            if m:
                                sv, sd, sname = m.group(1).lower(), m.group(2).lower(), m.group(3).strip()
                                key4 = (cur_vendor, cur_device, sv, sd)
                                if key4 in subs_want:
                                    subsys_names.setdefault(key4, sname)
                    elif line.startswith("\t"):
                        cur_device = None
                        if cur_vendor and cur_vendor in vendors_want:
                            m = re.match(r"^\t([0-9a-fA-F]{4})\s+(.+)$", line)
                            if m:
                                did, dname = m.group(1).lower(), m.group(2).strip()
                                cur_device = did
                                if (cur_vendor, did) in devs_want:
                                    device_names.setdefault((cur_vendor, did), dname)
                    else:
                        cur_vendor = None
                        cur_device = None
                        m = re.match(r"^([0-9a-fA-F]{4})\s+(.+)$", line)
                        if m:
                            vid, vname = m.group(1).lower(), m.group(2).strip()
                            cur_vendor = vid
                            if vid in vendors_want:
                                vendor_names.setdefault(vid, vname)
        except OSError:
            continue
        if len(device_names) == len(devs_want) and len(vendor_names) == len(vendors_want):
            break
    return vendor_names, device_names, subsys_names


def _clean_vendor(vendor_id: str | None, raw_vendor: str | None) -> str:
    if vendor_id and vendor_id in _VENDOR_ALIASES:
        return _VENDOR_ALIASES[vendor_id]
    if raw_vendor:
        v = re.sub(r"\s*\[[^\]]+\]\s*$", "", raw_vendor).strip()
        v = re.sub(r",?\s*(?:Inc\.|Corporation|Corp\.|GmbH|Co\.,\s*Ltd\.)$", "", v).strip()
        return v or raw_vendor
    return "Unknown"


def _format_pci_gpu_name(
    vendor_id: str | None,
    device_id: str | None,
    sub_vendor: str | None,
    sub_device: str | None,
    driver: str | None,
    vendor_names: dict[str, str],
    device_names: dict[tuple[str, str], str],
    subsys_names: dict[tuple[str, str, str, str], str],
) -> tuple[str, str]:
    """Resolve friendly (vendor, name) from pci.ids + built-in fallback table."""
    pci_key = f"{vendor_id}:{device_id}" if (vendor_id and device_id) else None
    fb = _PCI_DEVICE_FALLBACK.get(pci_key or "")
    vendor = fb[0] if fb else _clean_vendor(vendor_id, vendor_names.get(vendor_id or ""))

    raw_dev = None
    if vendor_id and device_id:
        if sub_vendor and sub_device:
            sub_name = subsys_names.get((vendor_id, device_id, sub_vendor, sub_device))
            # Use subsystem name when it looks more specific than the generic chip.
            if sub_name and (vendor_id, device_id) not in device_names:
                raw_dev = sub_name
        raw_dev = raw_dev or device_names.get((vendor_id, device_id))

    if raw_dev:
        # Strip bracketed code names only when a Radeon/GeForce/UHD name is in brackets,
        # e.g. "Krackan [Radeon 840M / 860M Graphics]" -> "AMD Radeon 840M / 860M Graphics".
        bracket = re.search(r"\[([^\]]+)\]", raw_dev)
        if bracket and any(tok in bracket.group(1).lower() for tok in ("radeon", "geforce", "uhd", "iris", "arc", "quadro", "rtx", "gtx")):
            name = bracket.group(1).strip()
        else:
            name = raw_dev.strip()
        if vendor != "Unknown":
            v_low = vendor.lower().split("/")[0].strip()
            name_low = name.lower()
            already_named = (
                (v_low and v_low in name_low)
                or any(tok in name_low for tok in ("virtio", "virtualbox", "vmware", "qemu", "bochs"))
            )
            if not already_named:
                name = f"{vendor} {name}"
        return vendor, name

    if fb:
        return fb

    if vendor != "Unknown":
        return vendor, f"{vendor} Graphics"
    if driver:
        return "Unknown", driver
    return "Unknown", "Graphics Adapter"


def _non_pci_gpu_name(dev_dir: Path, driver: str | None) -> tuple[str, str]:
    compat = _read_text(dev_dir / "of_node" / "compatible") or ""
    low_drv = (driver or "").lower()
    if "v3d" in low_drv or "v3d" in compat:
        if "2712" in compat:
            return "Broadcom", "Broadcom VideoCore VII (V3D)"
        if "2711" in compat:
            return "Broadcom", "Broadcom VideoCore VI (V3D)"
        return "Broadcom", "Broadcom V3D Graphics"
    if "vc4" in low_drv or "vc4" in compat:
        return "Broadcom", "Broadcom VideoCore (VC4)"
    if low_drv in ("simple-framebuffer", "simpledrm"):
        return "System", "EFI / Simple Framebuffer"
    if driver:
        return "Unknown", driver
    return "Unknown", "Graphics Adapter"


def _parse_pci_resource_bars(pci_dir: Path) -> list[tuple[int, int, int]]:
    """Return [(index, size_bytes, flags), ...] from sysfs PCI ``resource``."""
    text = _read_text(pci_dir / "resource")
    if not text:
        return []
    bars: list[tuple[int, int, int]] = []
    for idx, line in enumerate(text.splitlines()[:6]):
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            start = int(parts[0], 16)
            end = int(parts[1], 16)
            flags = int(parts[2], 16)
        except ValueError:
            continue
        if start == 0 or end <= start or flags == 0:
            continue
        bars.append((idx, end - start + 1, flags))
    return bars


def _detect_vram_bytes(
    dev_dir: Path,
    pci_dir: Path | None,
    driver: str | None,
    vendor_id: str | None,
) -> int | None:
    # 1. Explicit driver sysfs attributes (amdgpu, radeon, discrete drivers)
    for attr in ("mem_info_vram_total", "vram_total", "local_memory_size", "vram_size"):
        val = _parse_int(_read_text(dev_dir / attr))
        if val is not None and val > 0:
            return val
        if pci_dir is not None and pci_dir != dev_dir:
            val = _parse_int(_read_text(pci_dir / attr))
            if val is not None and val > 0:
                return val

    low_drv = (driver or "").lower()
    if low_drv in _SHARED_MEMORY_DRIVERS:
        return None

    # 2. PCI memory BARs for virtual / discrete GPUs
    if pci_dir is None:
        return None
    bars = _parse_pci_resource_bars(pci_dir)
    if not bars:
        return None

    mem_bars = [(idx, size, flags) for idx, size, flags in bars if (flags & 0x200) and size >= 1024 * 1024]
    if not mem_bars:
        return None
    prefetch_bars = [(idx, size, flags) for idx, size, flags in mem_bars if (flags & 0x2000)]

    if low_drv in _PCI_BAR1_VRAM_DRIVERS or (vendor_id in ("15ad", "10de") and low_drv not in _SHARED_MEMORY_DRIVERS):
        for idx, size, _ in mem_bars:
            if idx == 1:
                return size
        if prefetch_bars:
            return max(size for _, size, _ in prefetch_bars)
        return None

    if low_drv in _PCI_BAR0_VRAM_DRIVERS or vendor_id in ("80ee", "1234", "1b36", "1414", "1a03", "102b"):
        for idx, size, _ in mem_bars:
            if idx == 0:
                return size
        if prefetch_bars:
            return max(size for _, size, _ in prefetch_bars)
        return max(size for _, size, _ in mem_bars)

    if vendor_id == "1002" and prefetch_bars:
        return max(size for _, size, _ in prefetch_bars)
    return None


def format_vram_label(vram_bytes: int | None, *, driver: str | None = None) -> str:
    """Format VRAM byte count into a readable Platinum label."""
    if vram_bytes is None or vram_bytes <= 0:
        if (driver or "").lower() in _SHARED_MEMORY_DRIVERS:
            return "Shared system memory"
        return "Unknown"
    gib = 1024 ** 3
    mib = 1024 ** 2
    kib = 1024
    if vram_bytes >= gib:
        if vram_bytes % gib == 0:
            return f"{vram_bytes // gib} GB"
        return f"{vram_bytes / gib:.1f} GB"
    if vram_bytes >= mib:
        return f"{round(vram_bytes / mib)} MB"
    return f"{max(1, round(vram_bytes / kib))} KB"


def _detect_dmi_hypervisor(dmi_dir: str | Path = DEFAULT_DMI_DIR) -> str | None:
    base = Path(dmi_dir)
    if not base.is_dir():
        return None
    parts = []
    for fn in ("sys_vendor", "product_name", "board_name", "bios_vendor"):
        txt = _read_text(base / fn)
        if txt:
            parts.append(txt.lower())
    joined = " ".join(parts)
    if not joined:
        return None
    if "virtualbox" in joined or "innotek" in joined or "oracle" in joined:
        return "virtualbox"
    if "vmware" in joined:
        return "vmware"
    if "qemu" in joined or "bochs" in joined or "kvm" in joined:
        return "qemu"
    return None


def _virtualbox_controller(
    *,
    driver: str | None,
    pci_id: str | None,
    sub_vendor: str | None,
    dmi_hypervisor: str | None,
) -> str | None:
    low_drv = (driver or "").lower()
    if pci_id == "80ee:beef" or low_drv == "vboxvideo":
        if sub_vendor == "15ad":
            return "VBoxSVGA"
        return "VBoxVGA"
    if pci_id in ("15ad:0405", "15ad:0406") or low_drv == "vmwgfx":
        if dmi_hypervisor == "virtualbox" or sub_vendor == "80ee":
            return "VMSVGA"
    return None


def _resolve_sysfs_module(dmi_dir: str | Path, sysfs_module: str | Path | None) -> Path:
    if sysfs_module is not None:
        return Path(sysfs_module)
    dmi_path = Path(dmi_dir)
    if str(dmi_path) == DEFAULT_DMI_DIR:
        return Path(DEFAULT_SYSFS_MODULE)
    if len(dmi_path.parts) >= 3 and dmi_path.parts[-3:] == ("class", "dmi", "id"):
        return dmi_path.parents[2] / "module"
    return dmi_path.parent / "module"


def detect_virtualbox_guest(
    *,
    dmi_dir: str | Path = DEFAULT_DMI_DIR,
    sysfs_module: str | Path | None = None,
    cards: Iterable[dict[str, Any]] = (),
) -> dict[str, Any] | None:
    """Summarize built-in mainline VirtualBox guest kernel integration when on VirtualBox."""
    if _detect_dmi_hypervisor(dmi_dir) != "virtualbox":
        return None
    mod_dir = _resolve_sysfs_module(dmi_dir, sysfs_module)
    vboxguest_loaded = (mod_dir / "vboxguest").is_dir()
    vboxsf_loaded = (mod_dir / "vboxsf").is_dir()

    controller: str | None = None
    gfx_driver: str | None = None
    for card in cards:
        if not isinstance(card, dict):
            continue
        drv = card.get("driver")
        ctrl = card.get("virtualbox_controller")
        if ctrl or drv in ("vmwgfx", "vboxvideo"):
            controller = ctrl or ("VMSVGA" if drv == "vmwgfx" else "VBoxVGA")
            gfx_driver = drv
            break

    if gfx_driver and controller:
        gfx_desc = f"{gfx_driver} ({controller})"
    else:
        gfx_desc = gfx_driver or controller

    if vboxguest_loaded:
        active = f"mainline vboxguest + {gfx_desc} active" if gfx_desc else "mainline vboxguest active"
    else:
        active = f"vboxguest module not loaded; {gfx_desc} active" if gfx_desc else "vboxguest module not loaded"
    note = (
        f"Built-in VirtualBox integration ({active}; X11 Guest Additions ISO not needed). "
        "Use RetroBoot Share or Web Files for file transfer."
    )
    return {
        "hypervisor": "virtualbox",
        "vboxguest_loaded": vboxguest_loaded,
        "vboxsf_loaded": vboxsf_loaded,
        "controller": controller,
        "driver": gfx_driver,
        "note": note,
    }


def _map_render_nodes(drm_dir: Path) -> dict[str, str]:
    """Map resolved sysfs device path -> '/dev/dri/renderDN'."""
    by_dev: dict[str, str] = {}
    if not drm_dir.is_dir():
        return by_dev

    # First check direct /sys/class/drm/renderD* entries.
    render_entries = sorted(
        (p for p in drm_dir.iterdir() if _RENDER_RE.match(p.name)),
        key=lambda p: int(_RENDER_RE.match(p.name).group(1)),
    )
    for rpath in render_entries:
        dev = rpath / "device"
        if dev.exists():
            by_dev[os.path.realpath(dev)] = f"/dev/dri/{rpath.name}"

    # Also check cardN/device/drm/renderD* (in case renderD* top-level symlinks aren't mocked).
    for cpath in sorted(drm_dir.iterdir(), key=lambda p: p.name):
        if not _CARD_RE.match(cpath.name):
            continue
        dev = cpath / "device"
        sub_drm = dev / "drm"
        if sub_drm.is_dir():
            for child in sorted(sub_drm.iterdir(), key=lambda p: p.name):
                if _RENDER_RE.match(child.name):
                    by_dev.setdefault(os.path.realpath(dev), f"/dev/dri/{child.name}")
    return by_dev


def _probe_is_hardware_ready(info: dict | None, *, require_node: bool = False) -> bool:
    if not isinstance(info, dict) or info.get("ok") is not True:
        return False
    if info.get("software") is True:
        return False
    if require_node and info.get("software") is not False:
        return False
    renderer = info.get("renderer")
    if not isinstance(renderer, str) or not renderer.strip() or is_software_renderer(renderer):
        return False
    node = info.get("render_node")
    nodes = info.get("render_nodes") or []
    if require_node:
        if not isinstance(node, str) or not re.fullmatch(r"/dev/dri/renderD[0-9]+", node):
            return False
    else:
        has_any_node = (
            (isinstance(node, str) and re.fullmatch(r"/dev/dri/renderD[0-9]+", node) is not None)
            or bool(nodes)
        )
        if not has_any_node:
            return False
    return True


def human_gl_reason(
    reason: str | None,
    *,
    cards: Iterable[dict[str, Any]] = (),
    dmi_dir: str | Path = DEFAULT_DMI_DIR,
) -> str:
    """Translate an internal GL probe reason code into plain, actionable Platinum text."""
    card_list = list(cards)
    vbox_ctrls = {c.get("virtualbox_controller") for c in card_list if c.get("virtualbox_controller")}
    has_vmwgfx = any(
        c.get("driver") == "vmwgfx" or c.get("pci_id") in ("15ad:0405", "15ad:0406")
        for c in card_list
    )
    has_vboxvideo = any(
        c.get("driver") == "vboxvideo" or c.get("pci_id") == "80ee:beef"
        for c in card_list
    )
    has_only_virtual_2d = bool(card_list) and all(c.get("virtual") for c in card_list)
    hypervisor = _detect_dmi_hypervisor(dmi_dir)

    if reason in (None, "", "checking"):
        return "Checking host graphics hardware for 3D acceleration."

    if reason == "no-render-node":
        if "VBoxSVGA" in vbox_ctrls:
            return (
                "VirtualBox VBoxSVGA provides 2D display only without 3D hardware acceleration. "
                "Switch Graphics Controller to VMSVGA, enable 3D Acceleration, and allocate "
                "128 MB Video Memory (VirtualBox 7.0 or newer required for Linux 3D)."
            )
        if "VBoxVGA" in vbox_ctrls or has_vboxvideo:
            return (
                "VirtualBox VBoxVGA provides 2D display only without 3D hardware acceleration. "
                "Switch Graphics Controller to VMSVGA, enable 3D Acceleration, and allocate "
                "128 MB Video Memory (VirtualBox 7.0 or newer required for Linux 3D)."
            )
        if "VMSVGA" in vbox_ctrls or (has_vmwgfx and hypervisor != "vmware"):
            return (
                "No 3D graphics render device was exposed by the virtual display adapter. "
                "In VirtualBox, select VMSVGA (not VBoxVGA or VBoxSVGA), enable 3D Acceleration, "
                "and set 128 MB Video Memory. VirtualBox 6.0 VMSVGA lacks full Linux SVGA3D "
                "support and requires VirtualBox 7.0 or newer for hardware 3D."
            )
        if has_vmwgfx and hypervisor == "vmware":
            return "VMware 3D graphics acceleration is disabled in the virtual machine settings."
        if has_only_virtual_2d:
            return "This virtual display adapter provides 2D graphics only without 3D hardware acceleration."
        return "No hardware 3D graphics device was detected on this computer."

    if "VMSVGA" in vbox_ctrls and reason in (
        "software-only",
        "gl-context",
        "gles-context",
        "egl-init",
        "egl-platform",
        "egl-device-api",
        "egl-device-match",
        "egl-device-identity",
        "egl-device-count",
    ):
        return (
            "VirtualBox VMSVGA 3D Acceleration is disabled or unavailable. "
            "Enable 3D Acceleration and allocate 128 MB Video Memory in VirtualBox Display settings "
            "(VirtualBox 7.0 or newer required for Linux 3D)."
        )
    if reason == "software-only":
        return "Only software 3D rendering is available; hardware 3D acceleration is inactive on this graphics adapter."
    if reason in ("gl-context", "gles-context"):
        return "This graphics adapter does not support the required hardware OpenGL features (OpenGL 3.3 Core / OpenGL ES 3.0)."
    if reason in ("no-libgl", "no-libegl", "no-libgles"):
        return "Required host OpenGL graphics libraries could not be loaded."
    if reason in ("egl-init", "egl-platform", "egl-device-api", "egl-device-match", "egl-device-identity", "egl-device-count"):
        return "Hardware 3D graphics could not be initialized on the available display device."
    if reason in ("probe-timeout", "probe-failed"):
        return "Host 3D graphics hardware detection did not complete."
    if reason == "guest-user":
        return "Graphics hardware access is not configured for the guest account."
    return "Hardware 3D graphics acceleration is not available on this computer."


def collect_host_graphics(
    *,
    sysfs_drm: str | Path = DEFAULT_SYSFS_DRM,
    pci_ids_paths: Sequence[str | Path] | str | Path = DEFAULT_PCI_IDS_PATHS,
    host_gl: dict | None = None,
    g5_gl: dict | None = None,
    osx_gl: dict | None = None,
    dmi_dir: str | Path = DEFAULT_DMI_DIR,
    sysfs_module: str | Path | None = None,
) -> dict[str, Any]:
    """Collect host DRM GPU inventory and 3D acceleration readiness."""
    drm_dir = Path(sysfs_drm)
    if isinstance(pci_ids_paths, (str, Path)):
        ids_paths: Sequence[str | Path] = (pci_ids_paths,)
    else:
        ids_paths = tuple(pci_ids_paths)

    dmi_hv = _detect_dmi_hypervisor(dmi_dir)
    render_by_dev = _map_render_nodes(drm_dir) if drm_dir.is_dir() else {}

    card_entries: list[Path] = []
    if drm_dir.is_dir():
        for entry in drm_dir.iterdir():
            m = _CARD_RE.match(entry.name)
            if m and entry.is_dir():
                card_entries.append(entry)
        card_entries.sort(key=lambda p: int(_CARD_RE.match(p.name).group(1)))

    raw_cards: list[dict[str, Any]] = []
    pci_lookup_pairs: set[tuple[str, str, str | None, str | None]] = set()
    for cpath in card_entries:
        dev_dir = cpath / "device"
        uevent = _parse_uevent(dev_dir / "uevent")
        pci_dir = _find_pci_dir(dev_dir)
        pci_uevent = _parse_uevent(pci_dir / "uevent") if pci_dir is not None else {}

        driver = _driver_name(dev_dir, uevent)
        if driver is None and pci_dir is not None and pci_dir != dev_dir:
            driver = _driver_name(pci_dir, pci_uevent)
        if driver is None:
            driver = uevent.get("DRIVER") or pci_uevent.get("DRIVER")

        vendor_id = None
        device_id = None
        sub_vendor = None
        sub_device = None
        if pci_dir is not None:
            vendor_id = _parse_hex_id(_read_text(pci_dir / "vendor"))
            device_id = _parse_hex_id(_read_text(pci_dir / "device"))
            sub_vendor = _parse_hex_id(_read_text(pci_dir / "subsystem_vendor"))
            sub_device = _parse_hex_id(_read_text(pci_dir / "subsystem_device"))
            if (not vendor_id or not device_id) and ":" in pci_uevent.get("PCI_ID", ""):
                pv, pd = pci_uevent["PCI_ID"].split(":", 1)
                vendor_id = vendor_id or _parse_hex_id(pv)
                device_id = device_id or _parse_hex_id(pd)
            if (not sub_vendor or not sub_device) and ":" in pci_uevent.get("PCI_SUBSYS_ID", ""):
                sv, sd = pci_uevent["PCI_SUBSYS_ID"].split(":", 1)
                sub_vendor = sub_vendor or _parse_hex_id(sv)
                sub_device = sub_device or _parse_hex_id(sd)

        if vendor_id and device_id:
            pci_lookup_pairs.add((vendor_id, device_id, sub_vendor, sub_device))

        render_node = render_by_dev.get(os.path.realpath(dev_dir)) if dev_dir.exists() else None
        if render_node is None and pci_dir is not None and pci_dir.exists():
            render_node = render_by_dev.get(os.path.realpath(pci_dir))

        raw_cards.append({
            "card": cpath.name,
            "dev_dir": dev_dir,
            "pci_dir": pci_dir,
            "driver": driver,
            "vendor_id": vendor_id,
            "device_id": device_id,
            "sub_vendor": sub_vendor,
            "sub_device": sub_device,
            "render_node": render_node,
        })

    vendor_names, device_names, subsys_names = _lookup_pci_ids(pci_lookup_pairs, ids_paths)

    cards: list[dict[str, Any]] = []
    for raw in raw_cards:
        vid = raw["vendor_id"]
        did = raw["device_id"]
        driver = raw["driver"]
        pci_id = f"{vid}:{did}" if (vid and did) else None
        if vid and did:
            vendor, name = _format_pci_gpu_name(
                vid, did, raw["sub_vendor"], raw["sub_device"], driver,
                vendor_names, device_names, subsys_names,
            )
        else:
            vendor, name = _non_pci_gpu_name(raw["dev_dir"], driver)

        vram_bytes = _detect_vram_bytes(raw["dev_dir"], raw["pci_dir"], driver, vid)
        vram_label = format_vram_label(vram_bytes, driver=driver)
        virtual = bool(
            (vid and vid in _VIRTUAL_VENDORS)
            or (driver and driver.lower() in _VIRTUAL_DRIVERS)
        )
        vbox_ctrl = _virtualbox_controller(
            driver=driver,
            pci_id=pci_id,
            sub_vendor=raw["sub_vendor"],
            dmi_hypervisor=dmi_hv,
        )
        cards.append({
            "card": raw["card"],
            "name": name,
            "vendor": vendor,
            "driver": driver,
            "pci_id": pci_id,
            "vram_bytes": vram_bytes,
            "vram_label": vram_label,
            "render_node": raw["render_node"],
            "virtual": virtual,
            "virtualbox_controller": vbox_ctrl,
        })

    gl33_ready = _probe_is_hardware_ready(g5_gl, require_node=True)
    host_gles_ready = _probe_is_hardware_ready(host_gl, require_node=False)
    osx_gles_ready = _probe_is_hardware_ready(osx_gl, require_node=True)
    g5_gles_ready = gl33_ready and (g5_gl.get("gles_ok") is not False if isinstance(g5_gl, dict) else False)
    gles_supported = bool(host_gles_ready or osx_gles_ready or g5_gles_ready)
    gl33_supported = bool(gl33_ready)
    supported = bool(gles_supported or gl33_supported)

    # Select representative hardware renderer/version (never a software rasterizer).
    renderer: str | None = None
    version: str | None = None
    for probe, ready in ((g5_gl, gl33_ready), (host_gl, host_gles_ready), (osx_gl, osx_gles_ready)):
        if ready and isinstance(probe, dict):
            renderer = probe.get("renderer")
            version = probe.get("version")
            break

    if host_gl is None and g5_gl is None and osx_gl is None:
        status = "checking"
        reason = human_gl_reason("checking", cards=cards, dmi_dir=dmi_dir)
    elif supported:
        status = "supported"
        if gl33_supported and gles_supported:
            reason = f"Hardware 3D acceleration is supported ({renderer})." if renderer else "Hardware 3D acceleration is supported."
        elif gles_supported and isinstance(g5_gl, dict) and g5_gl.get("ok") is False:
            reason = (
                f"Hardware OpenGL ES 3.0 is supported ({renderer}), while OpenGL 3.3 Core is unavailable on this graphics adapter."
                if renderer else
                "Hardware OpenGL ES 3.0 is supported, while OpenGL 3.3 Core is unavailable on this graphics adapter."
            )
        elif gles_supported:
            reason = f"Hardware OpenGL ES 3.0 acceleration is supported ({renderer})." if renderer else "Hardware OpenGL ES 3.0 acceleration is supported."
        else:
            reason = f"Hardware OpenGL 3.3 acceleration is supported ({renderer})." if renderer else "Hardware OpenGL 3.3 acceleration is supported."
    else:
        status = "unavailable"
        raw_reason = None
        for probe in (g5_gl, host_gl, osx_gl):
            if isinstance(probe, dict) and probe.get("reason"):
                raw_reason = probe.get("reason")
                break
        if raw_reason is None:
            # Determine if a software rasterizer slipped in or no render node exists
            any_sw = any(
                isinstance(p, dict) and (p.get("software") is True or is_software_renderer(p.get("renderer")))
                for p in (g5_gl, host_gl, osx_gl)
            )
            if any_sw:
                raw_reason = "software-only"
            elif not any(c.get("render_node") for c in cards):
                raw_reason = "no-render-node"
        reason = human_gl_reason(raw_reason, cards=cards, dmi_dir=dmi_dir)

    vbox_guest = detect_virtualbox_guest(
        dmi_dir=dmi_dir,
        sysfs_module=sysfs_module,
        cards=cards,
    )

    return {
        "cards": cards,
        "accel_3d": {
            "supported": supported,
            "status": status,
            "gles_supported": gles_supported,
            "gl33_supported": gl33_supported,
            "renderer": renderer,
            "version": version,
            "reason": reason,
        },
        "virtualbox_guest": vbox_guest,
    }
