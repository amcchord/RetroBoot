"""Tests for VirtualBox graphics (VMSVGA/SVGA3D, VBoxVGA, software rejection, jargon-free UI)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401
from retroboot import g5, g5_graphics, gpuinfo, graphics, osx_graphics, roms, schema
from retroboot.config import Paths
from retroboot.machines import MachineRegistry


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_svga3d_accepted_and_software_stubs_rejected():
    svga = "SVGA3D; build: RELEASE; LLVM;"
    assert graphics.is_software(svga) is False
    for sw in ("llvmpipe (LLVM 19.1.7, 256 bits)", "softpipe", "swrast", "lavapipe", "Software Rasterizer"):
        assert graphics.is_software(sw) is True

    svga_info = {
        "ok": True,
        "software": False,
        "render_node": "/dev/dri/renderD128",
        "renderer": svga,
        "version": "4.1 (Core Profile) Mesa 25.0.7",
        "gles_ok": True,
    }
    assert g5_graphics.hardware_ready(svga_info) is True
    assert g5_graphics.rv100_hardware_ready(svga_info) is True
    assert osx_graphics.hardware_ready(svga_info) is True

    # Software stubs are always rejected even if software=False was forged
    for sw in ("llvmpipe", "softpipe", "swrast", "lavapipe", "Software Rasterizer"):
        bad = {**svga_info, "renderer": sw}
        assert g5_graphics.hardware_ready(bad) is False
        assert osx_graphics.hardware_ready(bad) is False


def test_g5_ui_status_and_notices_have_no_raw_codes_and_give_vbox_guidance(tmp_path):
    drm = tmp_path / "drm"
    drm.mkdir()
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "sys_vendor").write_text("Oracle Corporation\n")
    (dmi / "product_name").write_text("VirtualBox\n")
    dev = tmp_path / "vbox_dev"
    drv = tmp_path / "drivers" / "vmwgfx"
    dev.mkdir()
    drv.mkdir(parents=True)
    card = drm / "card0"
    card.mkdir()
    os.symlink(dev, card / "device")
    os.symlink(drv, dev / "driver")
    (dev / "vendor").write_text("0x15ad\n")
    (dev / "device").write_text("0x0405\n")
    (dev / "resource").write_text("0x0 0x0 0x0\n0x00000000e0000000 0x00000000e7ffffff 0x00042208\n")

    g5_graphics.set_host_gl({"ok": False, "reason": "no-render-node", "render_nodes": []})
    try:
        msg = g5_graphics.human_reason("no-render-node", sysfs_drm=drm, dmi_dir=dmi)
        assert msg is not None
        assert "VMSVGA" in msg and "VBoxVGA" in msg and "128 MB" in msg
        assert "no-render-node" not in msg and "gl=off" not in msg

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = Paths(root)
            paths.ensure()
            rm = roms.RomManager(paths.roms_dir)
            rm.add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
            (root / "usr/lib/retroboot/qemu-g5/bin").mkdir(parents=True, exist_ok=True)
            (root / "usr/lib/retroboot/qemu-g5/share/qemu").mkdir(parents=True, exist_ok=True)
            (root / "usr/lib/retroboot/qemu-g5/bin/qemu-system-ppc64").write_text("#!/bin/sh\n")
            (root / "usr/lib/retroboot/qemu-g5/bin/qemu-system-ppc64").chmod(0o755)
            (root / "usr/lib/retroboot/qemu-g5/manifest.json").write_text(json.dumps({
                "features": [g5.FEATURE, g5.QEMU_FEATURE, g5.FIRMWARE_FEATURE, "display-retroboot"],
            }))
            mdir = paths.machines / "g5-vbox"
            mdir.mkdir(parents=True)
            (mdir / "disk.img").write_bytes(b"\x00" * 4096)
            (mdir / "machine.json").write_text(json.dumps({
                "schema_version": 4, "id": "g5-vbox", "name": "G5 Tiger",
                "family": "powermac-g5", "guest_os": "macosx-10.4", "os_version": "10.4.11",
                "disk": "disk.img", "nvram": "nvram.img",
                "template": {"machineFamily": "powerMacG5", "guestOS": "macosx-10.4"},
            }))
            m = MachineRegistry(paths).get("g5-vbox")

            with mock.patch("retroboot.gpuinfo.DEFAULT_SYSFS_DRM", str(drm)), \
                    mock.patch("retroboot.gpuinfo.DEFAULT_DMI_DIR", str(dmi)):
                st = g5_graphics.ui_status(paths, rm, machine=m, settings=schema.defaults())
                assert st["hardware_ready"] is False
                assert st["reason_code"] == "no-render-node"
                assert "VMSVGA" in st["reason"] and "no-render-node" not in st["reason"] and "gl=off" not in st["reason"]

                app = SimpleNamespace(
                    paths=paths,
                    roms=rm,
                    settings=SimpleNamespace(applied=schema.defaults(), desired=schema.defaults()),
                    supervisor=SimpleNamespace(active_machine=lambda: m, active=False, manual_resize_notice=None),
                    presenter=SimpleNamespace(display={"mode": [1920, 1080, 60]}),
                )
                notices = graphics.Graphics(app).notices()
                assert len(notices) == 1
                assert "no-render-node" not in notices[0]["message"]
                assert "gl=off" not in notices[0]["message"]
                assert "VMSVGA" in notices[0]["message"]
    finally:
        g5_graphics.set_host_gl(None)


def test_image_configs_include_vmwgfx_vboxvideo_pci_ids_and_drm_udev():
    pkgs = {
        line.strip()
        for line in (REPO_ROOT / "image/config/packages.common").read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert "libgl1-mesa-dri" in pkgs
    assert "libegl-mesa0" in pkgs
    assert "pci.ids" in pkgs

    customize = (REPO_ROOT / "image/scripts/customize-rootfs.sh").read_text()
    assert "vmwgfx" in customize and "vboxvideo" in customize

    hook = (REPO_ROOT / "image/rootfs/etc/initramfs-tools/hooks/retroboot-modules").read_text()
    assert "vmwgfx" in hook and "vboxvideo" in hook

    udev_rule = (REPO_ROOT / "image/rootfs/etc/udev/rules.d/73-retroboot-drm.rules").read_text()
    assert 'KERNEL=="renderD*"' in udev_rule and 'GROUP="render"' in udev_rule and 'MODE="0660"' in udev_rule


def test_probe_selects_svga3d_render_node_and_skips_software_node():
    nodes = ["/dev/dri/renderD128", "/dev/dri/renderD129"]
    sw = SimpleNamespace(returncode=0, stdout=json.dumps({"ok": False, "reason": "software-only"}))
    svga = SimpleNamespace(returncode=0, stdout=json.dumps({
        "ok": True,
        "render_node": nodes[1],
        "renderer": "SVGA3D; build: RELEASE; LLVM;",
        "version": "4.1 (Core Profile) Mesa 25.0.7",
        "software": False,
        "gles_ok": True,
    }))
    with mock.patch.object(graphics, "render_nodes", return_value=nodes):
        with mock.patch.object(g5_graphics.subprocess, "run", side_effect=[sw, svga]):
            res_g5 = g5_graphics.probe_host_gl()
        assert g5_graphics.hardware_ready(res_g5) is True
        assert res_g5["render_node"] == nodes[1]
        assert res_g5["renderer"] == "SVGA3D; build: RELEASE; LLVM;"

        with mock.patch.object(osx_graphics.subprocess, "run", side_effect=[sw, svga]):
            res_osx = osx_graphics.probe_host_gl()
        assert osx_graphics.hardware_ready(res_osx) is True
        assert res_osx["render_node"] == nodes[1]

