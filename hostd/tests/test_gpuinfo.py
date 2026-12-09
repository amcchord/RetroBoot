"""Tests for hostd/retroboot/gpuinfo.py (single/multi-GPU inventory, VRAM, pci.ids, 3D status)."""
from __future__ import annotations

import os
from pathlib import Path

import helpers  # noqa: F401
from retroboot import gpuinfo


def _make_pci_card(
    drm: Path,
    card_name: str,
    *,
    driver: str,
    vendor: str,
    device: str,
    sub_vendor: str | None = None,
    sub_device: str | None = None,
    render_name: str | None = None,
    mem_info_vram_total: int | None = None,
    resource_lines: list[str] | None = None,
    nested_pci: bool = False,
) -> Path:
    card = drm / card_name
    dev_root = drm.parent / f"{drm.name}_devs"
    if nested_pci:
        # Mimic virtio-gpu: PCI parent -> virtio0 child
        pci_dev = dev_root / f"pci_{card_name}"
        dev = pci_dev / "virtio0"
        pci_dev.mkdir(parents=True, exist_ok=True)
        dev.mkdir(parents=True, exist_ok=True)
    else:
        dev = dev_root / f"dev_{card_name}"
        pci_dev = dev
        dev.mkdir(parents=True, exist_ok=True)

    drv_dir = dev_root / "drivers" / driver
    drv_dir.mkdir(parents=True, exist_ok=True)
    card.mkdir(parents=True, exist_ok=True)
    os.symlink(dev, card / "device")
    os.symlink(drv_dir, dev / "driver")

    (pci_dev / "vendor").write_text(f"0x{vendor}\n")
    (pci_dev / "device").write_text(f"0x{device}\n")
    if sub_vendor:
        (pci_dev / "subsystem_vendor").write_text(f"0x{sub_vendor}\n")
    if sub_device:
        (pci_dev / "subsystem_device").write_text(f"0x{sub_device}\n")
    if mem_info_vram_total is not None:
        (dev / "mem_info_vram_total").write_text(f"{mem_info_vram_total}\n")
    if resource_lines is not None:
        (pci_dev / "resource").write_text("\n".join(resource_lines) + "\n")

    if render_name:
        rdir = drm / render_name
        rdir.mkdir(parents=True, exist_ok=True)
        os.symlink(dev, rdir / "device")
    return card


def test_multi_gpu_enumeration_pci_ids_and_vram(tmp_path):
    drm = tmp_path / "drm"
    drm.mkdir()
    pci_ids = tmp_path / "pci.ids"
    pci_ids.write_text(
        "# Test PCI IDs\n"
        "8086  Intel Corporation\n"
        "\t46d1  Alder Lake-N [UHD Graphics]\n"
        "1002  Advanced Micro Devices, Inc. [AMD/ATI]\n"
        "\t150e  Strix [Radeon 880M / 890M]\n"
        "1af4  Red Hat, Inc.\n"
        "\t1050  Virtio 1.0 GPU\n"
    )
    _make_pci_card(
        drm, "card0", driver="i915", vendor="8086", device="46d1",
        render_name="renderD128",
        resource_lines=["0x00000000a0000000 0x00000000afffffff 0x00040200"],
    )
    _make_pci_card(
        drm, "card1", driver="amdgpu", vendor="1002", device="150e",
        render_name="renderD129",
        mem_info_vram_total=512 * 1024 * 1024,
    )
    _make_pci_card(
        drm, "card10", driver="virtio_gpu", vendor="1af4", device="1050",
        nested_pci=True,
    )

    out = gpuinfo.collect_host_graphics(
        sysfs_drm=drm,
        pci_ids_paths=[pci_ids],
        host_gl={"ok": True, "renderer": "AMD Radeon 890M", "version": "OpenGL ES 3.2", "software": False, "render_nodes": ["/dev/dri/renderD129"]},
        g5_gl={"ok": True, "renderer": "AMD Radeon 890M", "version": "4.6 (Core Profile)", "software": False, "render_node": "/dev/dri/renderD129", "gles_ok": True},
    )

    cards = out["cards"]
    assert [c["card"] for c in cards] == ["card0", "card1", "card10"]

    assert cards[0]["pci_id"] == "8086:46d1"
    assert cards[0]["vendor"] == "Intel"
    assert "UHD Graphics" in cards[0]["name"]
    assert cards[0]["vram_bytes"] is None
    assert cards[0]["vram_label"] == "Shared system memory"
    assert cards[0]["render_node"] == "/dev/dri/renderD128"
    assert cards[0]["virtual"] is False

    assert cards[1]["pci_id"] == "1002:150e"
    assert cards[1]["vendor"] == "AMD"
    assert "Radeon 880M / 890M" in cards[1]["name"]
    assert cards[1]["vram_bytes"] == 512 * 1024 * 1024
    assert cards[1]["vram_label"] == "512 MB"
    assert cards[1]["render_node"] == "/dev/dri/renderD129"
    assert cards[1]["virtual"] is False

    assert cards[2]["pci_id"] == "1af4:1050"
    assert cards[2]["driver"] == "virtio_gpu"
    assert cards[2]["vram_label"] == "Shared system memory"
    assert cards[2]["render_node"] is None
    assert cards[2]["virtual"] is True

    accel = out["accel_3d"]
    assert accel["supported"] is True
    assert accel["status"] == "supported"
    assert accel["gles_supported"] is True
    assert accel["gl33_supported"] is True
    assert accel["renderer"] == "AMD Radeon 890M"
    assert "no-render-node" not in accel["reason"]
    assert "gl=off" not in accel["reason"]


def test_virtualbox_vmsvga_and_vboxvga_detection_and_guidance(tmp_path):
    drm = tmp_path / "drm"
    drm.mkdir()
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "sys_vendor").write_text("innotek GmbH\n")
    (dmi / "product_name").write_text("VirtualBox\n")

    # 1. VirtualBox VMSVGA with 128 MB BAR1 and NO render node (VirtualBox 6.0 / 3D off)
    _make_pci_card(
        drm, "card0", driver="vmwgfx", vendor="15ad", device="0405",
        resource_lines=[
            "0x000000000000d000 0x000000000000d00f 0x00040101",  # I/O BAR0
            "0x00000000e0000000 0x00000000e7ffffff 0x00042208",  # 128 MB VRAM BAR1
            "0x00000000f0000000 0x00000000f07fffff 0x00040200",  # 8 MB FIFO MMIO BAR2
        ],
    )
    out_vmsvga_off = gpuinfo.collect_host_graphics(
        sysfs_drm=drm,
        pci_ids_paths=[],
        host_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
        g5_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
        dmi_dir=dmi,
    )
    c0 = out_vmsvga_off["cards"][0]
    assert c0["name"] == "VMware SVGA II Adapter"
    assert c0["vram_bytes"] == 128 * 1024 * 1024
    assert c0["vram_label"] == "128 MB"
    assert c0["virtual"] is True
    assert c0["virtualbox_controller"] == "VMSVGA"
    assert c0["render_node"] is None
    assert out_vmsvga_off["accel_3d"]["supported"] is False
    assert out_vmsvga_off["accel_3d"]["status"] == "unavailable"
    reason = out_vmsvga_off["accel_3d"]["reason"]
    assert "VMSVGA" in reason and "VBoxVGA" in reason and "128 MB" in reason
    assert "no-render-node" not in reason and "gl=off" not in reason

    # 2. VirtualBox VMSVGA WITH real SVGA3D render node
    r128 = drm / "renderD128"
    r128.mkdir()
    os.symlink((drm / "card0" / "device").resolve(), r128 / "device")
    out_vmsvga_on = gpuinfo.collect_host_graphics(
        sysfs_drm=drm,
        pci_ids_paths=[],
        host_gl={"ok": True, "renderer": "SVGA3D; build: RELEASE; LLVM;", "version": "OpenGL ES 3.0", "software": False, "render_nodes": ["/dev/dri/renderD128"]},
        g5_gl={"ok": True, "renderer": "SVGA3D; build: RELEASE; LLVM;", "version": "4.1 (Core Profile)", "software": False, "render_node": "/dev/dri/renderD128", "gles_ok": True},
        dmi_dir=dmi,
    )
    assert out_vmsvga_on["cards"][0]["render_node"] == "/dev/dri/renderD128"
    assert out_vmsvga_on["accel_3d"]["supported"] is True
    assert out_vmsvga_on["accel_3d"]["renderer"] == "SVGA3D; build: RELEASE; LLVM;"

    # 3. VirtualBox VBoxVGA (80ee:beef, vboxvideo)
    drm2 = tmp_path / "drm2"
    drm2.mkdir()
    _make_pci_card(
        drm2, "card0", driver="vboxvideo", vendor="80ee", device="beef",
        resource_lines=["0x00000000e0000000 0x00000000e3ffffff 0x00042208"],  # 64 MB BAR0
    )
    out_vboxvga = gpuinfo.collect_host_graphics(
        sysfs_drm=drm2,
        pci_ids_paths=[],
        g5_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
        dmi_dir=dmi,
    )
    vc = out_vboxvga["cards"][0]
    assert vc["name"] == "VirtualBox Graphics Adapter"
    assert vc["vram_label"] == "64 MB"
    assert vc["virtualbox_controller"] == "VBoxVGA"
    assert "VBoxVGA" in out_vboxvga["accel_3d"]["reason"]
    assert "VMSVGA" in out_vboxvga["accel_3d"]["reason"]
    assert "no-render-node" not in out_vboxvga["accel_3d"]["reason"]

    # 4. VirtualBox VBoxSVGA (80ee:beef with 15ad:0405 subsys, vboxvideo)
    drm3 = tmp_path / "drm3"
    drm3.mkdir()
    _make_pci_card(
        drm3, "card0", driver="vboxvideo", vendor="80ee", device="beef",
        sub_vendor="15ad", sub_device="0405",
        resource_lines=["0x00000000e0000000 0x00000000e7ffffff 0x00042208"],  # 128 MB BAR0
    )
    out_vboxsvga = gpuinfo.collect_host_graphics(
        sysfs_drm=drm3,
        pci_ids_paths=[],
        g5_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
        dmi_dir=dmi,
    )
    sc = out_vboxsvga["cards"][0]
    assert sc["name"] == "VirtualBox Graphics Adapter"
    assert sc["vram_label"] == "128 MB"
    assert sc["virtualbox_controller"] == "VBoxSVGA"
    assert "VBoxSVGA" in out_vboxsvga["accel_3d"]["reason"]
    assert "VMSVGA" in out_vboxsvga["accel_3d"]["reason"]

    # 5. VirtualBox 7.2 VMSVGA with 3D OFF still exposes renderD128 and fails egl-init
    out_vmsvga_egl = gpuinfo.collect_host_graphics(
        sysfs_drm=drm,
        pci_ids_paths=[],
        g5_gl={"ok": False, "reason": "egl-init", "render_nodes": ["/dev/dri/renderD128"]},
        dmi_dir=dmi,
    )
    assert out_vmsvga_egl["accel_3d"]["status"] == "unavailable"
    assert "VirtualBox VMSVGA 3D Acceleration" in out_vmsvga_egl["accel_3d"]["reason"]
    assert "128 MB" in out_vmsvga_egl["accel_3d"]["reason"]


def test_software_rasterizer_never_marked_supported_and_pi_non_pci(tmp_path):
    drm = tmp_path / "drm"
    drm.mkdir()
    dev = tmp_path / "soc_v3d"
    of_node = dev / "of_node"
    of_node.mkdir(parents=True)
    (of_node / "compatible").write_text("brcm,2712-v3d\x00")
    drv = tmp_path / "drivers" / "v3d"
    drv.mkdir(parents=True)
    card = drm / "card0"
    card.mkdir()
    os.symlink(dev, card / "device")
    os.symlink(drv, dev / "driver")
    sub_drm = dev / "drm"
    (sub_drm / "renderD128").mkdir(parents=True)

    # Even if a buggy probe claims ok=True with llvmpipe, gpuinfo rejects it as software.
    for sw_name in ("llvmpipe (LLVM 19.1.7, 256 bits)", "softpipe", "swrast", "Software Rasterizer"):
        out = gpuinfo.collect_host_graphics(
            sysfs_drm=drm,
            pci_ids_paths=[],
            host_gl={"ok": True, "renderer": sw_name, "software": False, "render_nodes": ["/dev/dri/renderD128"]},
            g5_gl={"ok": True, "renderer": sw_name, "software": False, "render_node": "/dev/dri/renderD128"},
        )
        assert out["accel_3d"]["supported"] is False
        assert out["accel_3d"]["status"] == "unavailable"
        assert out["accel_3d"]["renderer"] is None
        assert "software" in out["accel_3d"]["reason"].lower()

    assert out["cards"][0]["vendor"] == "Broadcom"
    assert "VideoCore VII" in out["cards"][0]["name"]
    assert out["cards"][0]["pci_id"] is None
    assert out["cards"][0]["vram_label"] == "Shared system memory"
    assert out["cards"][0]["render_node"] == "/dev/dri/renderD128"
    assert out["cards"][0]["virtual"] is False

    # Checking state when probes are None
    checking = gpuinfo.collect_host_graphics(sysfs_drm=drm, pci_ids_paths=[])
    assert checking["accel_3d"]["status"] == "checking"
    assert checking["accel_3d"]["supported"] is False
