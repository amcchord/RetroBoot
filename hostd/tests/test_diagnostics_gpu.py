"""Tests for Issue #19: host graphics info in hostd, Platinum Diagnostics/OOBE, and Web Diagnostics."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import helpers
from retroboot import g5_graphics, graphics, osx_graphics
from retroboot.hostd import Hostd
from retroboot.panel.controller import Diagnostics, DisplaySound, MacOptions, Panel
from retroboot.panel.g5_oobe import (
    G5HardwareGraphicsScreen,
    format_3d_status_text,
    format_vram_label,
    friendly_3d_reason,
    sanitize_panel_text,
)


def _flatten_text(node) -> str:
    parts: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k in ("text", "label", "title", "message", "detail"):
                v = x.get(k)
                if isinstance(v, str):
                    parts.append(v)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for item in x:
                walk(item)

    walk(node)
    return "\n".join(parts)


def _make_drm_card(
    drm_root: Path,
    card_name: str,
    *,
    vendor: str,
    device: str,
    driver: str,
    vram_bytes: int | None = None,
    render_node: str | None = None,
) -> Path:
    card = drm_root / card_name
    dev = card / "device"
    dev.mkdir(parents=True, exist_ok=True)
    (dev / "vendor").write_text(f"0x{vendor}\n")
    (dev / "device").write_text(f"0x{device}\n")
    (dev / "uevent").write_text(f"DRIVER={driver}\nPCI_ID={vendor.upper()}:{device.upper()}\n")
    if vram_bytes is not None:
        (dev / "mem_info_vram_total").write_text(f"{vram_bytes}\n")
    if render_node:
        rdir = drm_root / render_node
        rdir.mkdir(parents=True, exist_ok=True)
        try:
            (rdir / "device").symlink_to(dev)
        except OSError:
            pass
    return card


def _make_panel_app(
    root: Path,
    *,
    host_graphics_data: dict | None = None,
    g5_gl_st: dict | None = None,
    machine_family: str = "powermac-g5",
) -> SimpleNamespace:
    from retroboot import schema

    defaults = schema.defaults()
    settings = SimpleNamespace(
        desired=dict(defaults),
        applied=dict(defaults),
        revision=1,
        pending_keys=lambda: [],
        pending_by_policy=lambda *, win311_native=False: {schema.GUEST_RESTART: [], schema.HOST_REBOOT: [], schema.LIVE: []},
        patch=lambda rev, ch, ctx=None: ch,
    )
    machine = SimpleNamespace(
        id="tiger",
        name="Mac OS X 10.4.11 Tiger",
        family=machine_family,
        quadra=False,
        pippin=False,
        osx=True,
        g5=(machine_family == "powermac-g5"),
        oldworld=False,
        ram_choices=[1024, 2048, 4096],
        meta={"guest_os": "macosx-10.4", "os_version": "10.4.11"},
        settings=lambda: {"g5_graphics": "ati-radeon9800", "g5_gl_mode": "on", "g5_cpus": 2, "g5_ram_mb": 2048},
        available=lambda: True,
    )
    sup = SimpleNamespace(
        active=False,
        paused=False,
        machine=machine,
        state="stopped",
        timeline=lambda: [],
        active_machine=lambda: machine,
        available=lambda: True,
    )
    app = SimpleNamespace(
        loop=asyncio.get_event_loop(),
        cfg=SimpleNamespace(sysfs_path=None),
        paths=SimpleNamespace(roms_dir=root / "roms", qemu_g5_package=root / "qemu-g5"),
        settings=settings,
        supervisor=sup,
        machines=SimpleNamespace(get=lambda mid: machine, list=lambda: [machine]),
        package=SimpleNamespace(summary=lambda: {"qemu": "9.2.0", "files": {"bin/qemu-system-ppc": "abcdef123456"}}),
        presenter=SimpleNamespace(hello={"version": "6.0.1"}, display={"mode": [1280, 800, 60], "suggested_scale": 1}),
        diagnostics=SimpleNamespace(last_evidence=None),
        network=SimpleNamespace(all_addresses=lambda: asyncio.sleep(0, result=["192.168.1.40"])),
        audio=SimpleNamespace(public=lambda: {"outputs": []}),
        speakers=None,
        bluetooth=SimpleNamespace(capable=lambda: False),
        wifi=SimpleNamespace(capable=lambda: False),
        webproxy=SimpleNamespace(available=lambda: False),
        updates=SimpleNamespace(public=lambda: {"available": False}),
        rpi_display=SimpleNamespace(enabled=False, public=lambda: {"available": False}),
        capabilities=lambda: {"display_modes": True, "ati_radeon": True, "accelerometer": False, "cpu_limit": False},
        computer_rows=lambda: {"Computer": "Test Workstation"},
        available_families=lambda: {"powermac", "powermac-g5"},
        roms=SimpleNamespace(available=lambda kind: True),
        graphics=SimpleNamespace(
            ui_context=lambda: {
                "available": True,
                "capable": True,
                "requested": "standard",
                "effective": "standard",
                "host_gl": {"ok": bool((g5_gl_st or {}).get("hardware_ready")), "renderer": (g5_gl_st or {}).get("renderer")},
                "g5": dict(g5_gl_st or {}),
            },
            exact=lambda: False,
        ),
        g5_graphics=SimpleNamespace(
            hardware_ready=lambda: bool((g5_gl_st or {}).get("hardware_ready")),
            status=lambda: dict(g5_gl_st or {"hardware_ready": False, "reason": "no-render-node"}),
        ),
        host_graphics=(lambda: dict(host_graphics_data)) if host_graphics_data is not None else None,
        display=SimpleNamespace(modes=lambda: [[1280, 800, 60]], host_mode=lambda: (1280, 800, 60)),
        display_mode=lambda: (1280, 800),
        host_modes=lambda: ["1280x800@60", "1024x768@60"],
        scene={},
        panel_doc=lambda *a, **kw: None,
        panel_hide=lambda *a, **kw: None,
        lifecycle=SimpleNamespace(event=lambda *a, **kw: None),
        mode="normal",
    )
    if host_graphics_data is None:
        delattr(app, "host_graphics")
    return app


class HostdGraphicsWiringTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        self.cfg = helpers.make_config(self.root)
        self._old_gl = (graphics.host_gl(), g5_graphics.host_gl(), osx_graphics.host_gl())

    def tearDown(self):
        graphics.set_host_gl(self._old_gl[0])
        g5_graphics.set_host_gl(self._old_gl[1])
        osx_graphics.set_host_gl(self._old_gl[2])

    def _make_hostd(self) -> Hostd:
        if not hasattr(os, "sched_setaffinity"):
            with (
                mock.patch("os.sched_setaffinity", create=True),
                mock.patch("os.sched_getaffinity", return_value={0, 1}, create=True),
            ):
                app = Hostd(self.cfg)
        else:
            app = Hostd(self.cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        try:
            import aiohttp  # noqa: F401
        except ImportError:
            app.web = SimpleNamespace(fingerprint="AA:BB:CC:DD", url_for=lambda a: f"https://{a or '127.0.0.1'}/")
        return app

    async def test_status_and_bundle_include_multi_gpu_host_graphics(self):
        drm = Path(self.cfg.sysfs_path) / "class" / "drm"
        _make_drm_card(
            drm,
            "card0",
            vendor="8086",
            device="9a49",
            driver="i915",
            vram_bytes=256 * 1024 * 1024,
            render_node="renderD128",
        )
        _make_drm_card(
            drm,
            "card1",
            vendor="10de",
            device="2882",
            driver="nouveau",
            vram_bytes=8 * 1024 ** 3,
            render_node="renderD129",
        )
        g5_graphics.set_host_gl({
            "ok": True,
            "software": False,
            "renderer": "NVIDIA GeForce RTX 4060",
            "version": "4.6 (Core Profile) Mesa 25.0.0",
            "render_node": "/dev/dri/renderD129",
            "gles_ok": True,
        })
        app = self._make_hostd()
        st = await app.status()
        hg = st["host_graphics"]
        self.assertEqual(len(hg["cards"]), 2)
        self.assertEqual(hg["cards"][0]["card"], "card0")
        self.assertEqual(hg["cards"][0]["vram_label"], "256 MB")
        self.assertEqual(hg["cards"][1]["card"], "card1")
        self.assertEqual(hg["cards"][1]["vram_label"], "8 GB")
        self.assertTrue(hg["accel_3d"]["supported"])
        self.assertEqual(hg["accel_3d"]["renderer"], "NVIDIA GeForce RTX 4060")

        job = app.bundle_job(origin="test")
        await job.task
        self.assertEqual(job.state, "succeeded")
        bundle_path = app.diagnostics.bundle_path(job.result["id"])
        self.assertIsNotNone(bundle_path)
        bid = job.result["id"]
        with tarfile.open(bundle_path, "r:gz") as tf:
            manifest = json.loads(tf.extractfile(f"{bid}/manifest.json").read().decode())
            bundled_status = json.loads(tf.extractfile(f"{bid}/status.json").read().decode())
        self.assertEqual(manifest["host_graphics"]["cards"][1]["vram_label"], "8 GB")
        self.assertEqual(bundled_status["host_graphics"]["cards"][0]["vram_label"], "256 MB")
        self.assertTrue(bundled_status["host_graphics"]["accel_3d"]["supported"])

    async def test_vbox_vmsvga_no_render_node_status_has_no_raw_jargon(self):
        drm = Path(self.cfg.sysfs_path) / "class" / "drm"
        dmi = Path(self.cfg.sysfs_path) / "class" / "dmi" / "id"
        dmi.mkdir(parents=True, exist_ok=True)
        (dmi / "sys_vendor").write_text("innotek GmbH\n")
        (dmi / "product_name").write_text("VirtualBox\n")
        _make_drm_card(
            drm,
            "card0",
            vendor="15ad",
            device="0405",
            driver="vmwgfx",
            vram_bytes=128 * 1024 * 1024,
        )
        g5_graphics.set_host_gl({"ok": False, "reason": "no-render-node", "render_nodes": []})
        app = self._make_hostd()
        st = await app.status()
        hg = st["host_graphics"]
        self.assertEqual(len(hg["cards"]), 1)
        self.assertEqual(hg["cards"][0]["vram_label"], "128 MB")
        self.assertEqual(hg["cards"][0]["virtualbox_controller"], "VMSVGA")
        self.assertFalse(hg["accel_3d"]["supported"])
        reason = hg["accel_3d"]["reason"] or ""
        self.assertNotIn("no-render-node", reason)
        self.assertNotIn("gl=off", reason)

    async def test_virtualbox_guest_integration_status_bundle_and_no_jargon(self):
        from retroboot import gpuinfo

        sysfs = Path(self.cfg.sysfs_path)
        drm = sysfs / "class" / "drm"
        dmi = sysfs / "class" / "dmi" / "id"
        dmi.mkdir(parents=True, exist_ok=True)
        (dmi / "sys_vendor").write_text("innotek GmbH\n")
        (dmi / "product_name").write_text("VirtualBox\n")
        (sysfs / "module" / "vboxguest").mkdir(parents=True, exist_ok=True)
        (sysfs / "module" / "vboxsf").mkdir(parents=True, exist_ok=True)
        _make_drm_card(
            drm,
            "card0",
            vendor="15ad",
            device="0405",
            driver="vmwgfx",
            vram_bytes=128 * 1024 * 1024,
        )
        g5_graphics.set_host_gl({"ok": False, "reason": "no-render-node", "render_nodes": []})
        app = self._make_hostd()
        st = await app.status()

        vb = st["host_graphics"]["virtualbox_guest"]
        self.assertIsNotNone(vb)
        self.assertTrue(vb["vboxguest_loaded"])
        self.assertTrue(vb["vboxsf_loaded"])
        self.assertEqual(vb["controller"], "VMSVGA")
        self.assertEqual(vb["driver"], "vmwgfx")
        self.assertIn("mainline vboxguest", vb["note"])
        self.assertIn("vmwgfx", vb["note"])
        self.assertIn("RetroBoot Share", vb["note"])
        self.assertIn("Web Files", vb["note"])
        self.assertNotIn("linux", vb["note"].lower())
        self.assertIsNone(re.search(r"#\d+", vb["note"]))
        self.assertEqual(st["versions"]["VirtualBox integration"], vb["note"])

        job = app.bundle_job(origin="test")
        await job.task
        self.assertEqual(job.state, "succeeded")
        bundle_path = app.diagnostics.bundle_path(job.result["id"])
        bid = job.result["id"]
        with tarfile.open(bundle_path, "r:gz") as tf:
            manifest = json.loads(tf.extractfile(f"{bid}/manifest.json").read().decode())
            bundled_status = json.loads(tf.extractfile(f"{bid}/status.json").read().decode())
        self.assertTrue(manifest["virtualbox_guest"]["vboxguest_loaded"])
        self.assertEqual(manifest["virtualbox_guest"]["controller"], "VMSVGA")
        self.assertEqual(bundled_status["versions"]["VirtualBox integration"], vb["note"])

        # Without /sys/module/vboxguest loaded
        shutil.rmtree(sysfs / "module" / "vboxguest")
        hg_nol = gpuinfo.collect_host_graphics(
            sysfs_drm=drm,
            pci_ids_paths=[],
            dmi_dir=dmi,
            sysfs_module=sysfs / "module",
        )
        self.assertFalse(hg_nol["virtualbox_guest"]["vboxguest_loaded"])
        self.assertIn("not loaded", hg_nol["virtualbox_guest"]["note"])
        self.assertNotIn("linux", hg_nol["virtualbox_guest"]["note"].lower())

        # Non-VirtualBox host reports None
        (dmi / "sys_vendor").write_text("Dell Inc.\n")
        (dmi / "product_name").write_text("OptiPlex 7010\n")
        hg_dell = gpuinfo.collect_host_graphics(
            sysfs_drm=drm,
            pci_ids_paths=[],
            dmi_dir=dmi,
            sysfs_module=sysfs / "module",
        )
        self.assertIsNone(hg_dell["virtualbox_guest"])


class PlatinumDiagnosticsAndOobeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

    def test_helpers_sanitize_jargon_and_linux_words(self):
        self.assertEqual(format_vram_label({"vram_bytes": 128 * 1024 * 1024}), "128 MB")
        self.assertEqual(format_vram_label({"vram_label": "4 GB"}), "4 GB")
        self.assertEqual(format_vram_label({}), "Not reported")
        msg = friendly_3d_reason("no-render-node", cards=[{"virtualbox_controller": "VBoxVGA"}])
        self.assertIn("VMSVGA", msg)
        self.assertNotIn("no-render-node", msg)
        self.assertNotIn("gl=off", msg)
        self.assertNotIn("linux", sanitize_panel_text("Linux DRM 3.59 /dev/dri/renderD128 (no-render-node)").lower())

        txt = format_3d_status_text({"hardware_ready": False, "reason": "no-render-node"})
        self.assertTrue(txt.startswith("3D acceleration: Unavailable ("))
        self.assertNotIn("no-render-node", txt)
        self.assertNotIn("gl=off", txt)

        self.assertEqual(
            format_3d_status_text(host_gfx={"cards": [], "accel_3d": {"supported": False, "status": "checking"}}),
            "3D acceleration: Checking…",
        )

    def test_vbox_end_to_end_guidance_survives_diagnostics_formatting(self):
        from retroboot.gpuinfo import collect_host_graphics

        # Real VirtualBox VBoxSVGA: 80ee:beef + subsystem 15ad:0405, vboxvideo, no render node
        drm_svga = self.root / "drm_vboxsvga"
        dev_svga = drm_svga / "card0" / "device"
        dev_svga.mkdir(parents=True)
        (dev_svga / "vendor").write_text("0x80ee\n")
        (dev_svga / "device").write_text("0xbeef\n")
        (dev_svga / "subsystem_vendor").write_text("0x15ad\n")
        (dev_svga / "subsystem_device").write_text("0x0405\n")
        (dev_svga / "uevent").write_text("DRIVER=vboxvideo\nPCI_ID=80EE:BEEF\nPCI_SUBSYS_ID=15AD:0405\n")
        (dev_svga / "resource").write_text("0x00000000e0000000 0x00000000e7ffffff 0x00042208\n")
        hg_svga = collect_host_graphics(
            sysfs_drm=drm_svga,
            pci_ids_paths=[],
            g5_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
            dmi_dir=self.root / "missing-dmi",
        )
        txt_svga = format_3d_status_text(host_gfx=hg_svga)
        self.assertIn("VBoxSVGA", txt_svga)
        self.assertIn("VMSVGA", txt_svga)
        self.assertNotIn("linux", txt_svga.lower())

        # Real VirtualBox VMSVGA 3D OFF: 15ad:0405 + renderD128 + egl-init
        drm_vm = self.root / "drm_vmsvga_off"
        dmi = self.root / "dmi_vbox"
        dmi.mkdir(parents=True)
        (dmi / "sys_vendor").write_text("innotek GmbH\n")
        (dmi / "product_name").write_text("VirtualBox\n")
        _make_drm_card(
            drm_vm, "card0", vendor="15ad", device="0405", driver="vmwgfx",
            vram_bytes=128 * 1024 * 1024, render_node="renderD128",
        )
        hg_vm = collect_host_graphics(
            sysfs_drm=drm_vm,
            pci_ids_paths=[],
            g5_gl={"ok": False, "reason": "egl-init", "render_nodes": ["/dev/dri/renderD128"]},
            dmi_dir=dmi,
        )
        txt_vm = format_3d_status_text(host_gfx=hg_vm)
        self.assertIn("VirtualBox VMSVGA 3D Acceleration", txt_vm)
        self.assertIn("128 MB", txt_vm)
        self.assertNotIn("linux", txt_vm.lower())

    async def test_diagnostics_single_and_multi_gpu_and_no_leaks(self):
        multi_hg = {
            "cards": [
                {"card": "card0", "name": "Intel Iris Xe Graphics", "vram_label": "Shared system memory"},
                {"card": "card1", "name": "AMD Radeon RX 7600", "vram_bytes": 8 * 1024 ** 3, "vram_label": "8 GB"},
            ],
            "accel_3d": {
                "supported": True,
                "status": "supported",
                "renderer": "AMD Radeon RX 7600 (radeonsi, DRM 3.59, 6.12.48-amd64)",
                "reason": None,
            },
        }
        app = _make_panel_app(self.root, host_graphics_data=multi_hg, g5_gl_st={"hardware_ready": True, "renderer": "AMD Radeon RX 7600"})
        panel = Panel(app)
        diag = Diagnostics(panel)
        doc = diag.doc()
        txt = _flatten_text(doc)
        self.assertIn("Intel Iris Xe Graphics", txt)
        self.assertIn("Shared system memory", txt)
        self.assertIn("AMD Radeon RX 7600", txt)
        self.assertIn("8 GB", txt)
        self.assertIn("3D acceleration: Supported (AMD Radeon RX 7600", txt)
        self.assertNotIn("linux", txt.lower())
        self.assertNotIn("DRM 3.59", txt)
        self.assertNotIn("no-render-node", txt)
        self.assertNotIn("gl=off", txt)

    async def test_local_diagnostics_surfaces_virtualbox_integration_row(self):
        from retroboot.gpuinfo import collect_host_graphics

        sysfs = self.root / "sysfs-vbox"
        drm = sysfs / "class" / "drm"
        dmi = sysfs / "class" / "dmi" / "id"
        dmi.mkdir(parents=True)
        (dmi / "sys_vendor").write_text("Oracle Corporation\n")
        (dmi / "product_name").write_text("VirtualBox\n")
        (sysfs / "module" / "vboxguest").mkdir(parents=True)
        _make_drm_card(
            drm, "card0", vendor="15ad", device="0405", driver="vmwgfx",
            vram_bytes=128 * 1024 * 1024,
        )
        hg = collect_host_graphics(
            sysfs_drm=drm,
            pci_ids_paths=[],
            g5_gl={"ok": False, "reason": "no-render-node", "render_nodes": []},
            dmi_dir=dmi,
        )
        app = _make_panel_app(self.root, host_graphics_data=hg, g5_gl_st={"hardware_ready": False, "reason": "no-render-node"})
        app.computer_rows = lambda: {
            "Computer": "Oracle Corporation VirtualBox",
            "VirtualBox integration": hg["virtualbox_guest"]["note"],
        }
        txt = _flatten_text(Diagnostics(Panel(app)).doc())
        self.assertIn("VirtualBox integration:", txt)
        self.assertIn("mainline vboxguest", txt)
        self.assertIn("vmwgfx", txt)
        self.assertIn("RetroBoot Share", txt)
        self.assertNotIn("linux", txt.lower())
        self.assertIsNone(re.search(r"#\d+", txt))

    async def test_display_mac_options_and_g5_oobe_hide_raw_gl_jargon(self):
        hg = {
            "cards": [{"card": "card0", "name": "VMware SVGA II Adapter", "vram_label": "128 MB", "virtualbox_controller": "VMSVGA"}],
            "accel_3d": {"supported": False, "status": "unavailable", "reason": "no-render-node"},
        }
        app = _make_panel_app(
            self.root,
            host_graphics_data=hg,
            g5_gl_st={"hardware_ready": False, "reason": "no-render-node"},
        )
        panel = Panel(app)

        disp_txt = _flatten_text(DisplaySound(panel).doc())
        self.assertIn("3D acceleration: Unavailable", disp_txt)
        self.assertNotIn("no-render-node", disp_txt)
        self.assertNotIn("gl=off", disp_txt)
        self.assertNotIn("Host GL unavailable", disp_txt)
        self.assertNotIn("linux", disp_txt.lower())

        opt_txt = _flatten_text(MacOptions(panel, "tiger", SimpleNamespace()).doc())
        self.assertIn("3D acceleration: Unavailable", opt_txt)
        self.assertNotIn("no-render-node", opt_txt)
        self.assertNotIn("gl=off", opt_txt)
        self.assertNotIn("linux", opt_txt.lower())

        oobe_txt = _flatten_text(
            G5HardwareGraphicsScreen(
                panel,
                "Mac OS X 10.4.11 Tiger",
                back=lambda: asyncio.sleep(0),
                on_selected=lambda f, s: asyncio.sleep(0),
            ).doc()
        )
        self.assertIn("VMware SVGA II Adapter (128 MB)", oobe_txt)
        self.assertIn("3D acceleration: Unavailable", oobe_txt)
        self.assertNotIn("no-render-node", oobe_txt)
        self.assertNotIn("gl=off", oobe_txt)
        self.assertNotIn("linux", oobe_txt.lower())

    async def test_diagnostics_renders_cleanly_at_1280x800_and_640x480_via_rbui(self):
        rbui_render = Path(__file__).resolve().parents[2] / "presenter" / "ui" / "build-make" / "rbui-render"
        if not rbui_render.is_file():
            self.skipTest("rbui-render not built in presenter/ui/build-make")
        hg = {
            "cards": [
                {"card": "card0", "name": "Intel UHD Graphics 630", "vram_label": "Shared system memory"},
                {"card": "card1", "name": "AMD Radeon RX 6600", "vram_label": "8 GB"},
            ],
            "accel_3d": {"supported": True, "status": "supported", "renderer": "AMD Radeon RX 6600"},
        }
        app = _make_panel_app(self.root, host_graphics_data=hg, g5_gl_st={"hardware_ready": True, "renderer": "AMD Radeon RX 6600"})
        doc = Diagnostics(Panel(app)).doc()
        doc_path = self.root / "diag.json"
        doc_path.write_text(json.dumps(doc))
        env = dict(os.environ)
        env.pop("RBUI_ASSETS", None)
        env.pop("RB_PLATINUM_BUNDLE", None)
        for size in ("1280x800", "640x480"):
            w_lim, h_lim = (int(x) for x in size.split("x"))
            out_png = self.root / f"diag-{size}.png"
            raw = subprocess.check_output(
                [str(rbui_render), str(doc_path), str(out_png), "--size", size, "--background", "checkerboard", "--no-cursor", "--describe"],
                env=env,
                text=True,
            )
            desc = json.loads(raw)
            x, y, w, h = desc["window"]
            self.assertGreater(w, 200)
            self.assertGreater(h, 150)
            self.assertLessEqual(w, w_lim)
            self.assertLessEqual(h, h_lim)
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertTrue(out_png.is_file() and out_png.stat().st_size > 0)


class WebDiagnosticsUiTests(unittest.TestCase):
    def test_web_diagnostics_graphics_hardware_and_copy_version_info(self):
        if not shutil.which("node"):
            self.skipTest("node is not available")
        repo = Path(__file__).resolve().parents[2]
        node_script = r'''
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

const REPO = process.argv[1];
function findChrome() {
  if (process.env.PLAYWRIGHT_CHROMIUM && fs.existsSync(process.env.PLAYWRIGHT_CHROMIUM)) return process.env.PLAYWRIGHT_CHROMIUM;
  for (const dir of [path.join(os.homedir(), 'Library/Caches/ms-playwright'), path.join(os.homedir(), '.cache/ms-playwright')]) {
    if (!fs.existsSync(dir)) continue;
    for (const ent of fs.readdirSync(dir).sort()) {
      if (!ent.startsWith('chromium')) continue;
      for (const rel of ['chrome-mac/headless_shell', 'chrome-mac-arm64/headless_shell', 'chrome-linux/headless_shell', 'chrome-mac/Chromium.app/Contents/MacOS/Chromium', 'chrome-linux/chrome']) {
        const p = path.join(dir, ent, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const bin of ['google-chrome', 'chromium', 'chromium-browser']) {
    try { const p = execFileSync('which', [bin], { encoding: 'utf8' }).trim(); if (p) return p; } catch {}
  }
  return null;
}

const chromeBin = findChrome();
if (!chromeBin) { console.log('SKIP_NO_CHROME'); process.exit(0); }

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const mockPort = await freePort();
const cdpPort = await freePort();
const shareDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-diag-share-'));
const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-diag-chrome-'));
const mock = spawn('python3', [path.join(REPO, 'web/dev/mock_server.py'), '--port', String(mockPort), '--code', '123456', '--quiet'], {
  cwd: REPO, env: { ...process.env, RB_MOCK_SHARE: shareDir }, stdio: 'ignore'
});
let chrome = null;
let ws = null;
try {
  const base = `http://127.0.0.1:${mockPort}`;
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(base + '/')).ok) break; } catch {}
    await sleep(100);
  }
  const isShell = chromeBin.includes('headless_shell') || chromeBin.includes('headless-shell');
  chrome = spawn(chromeBin, [
    ...(isShell ? [] : ['--headless=new']),
    '--no-sandbox', '--disable-gpu',
    `--remote-debugging-port=${cdpPort}`,
    `--user-data-dir=${userDataDir}`,
    '--window-size=1280,900', 'about:blank'
  ], { stdio: 'ignore' });
  let target = null;
  for (let i = 0; i < 100; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json();
      target = list.find((t) => t.type === 'page');
      if (target) break;
    } catch {}
    await sleep(100);
  }
  if (!target) throw new Error('No CDP target');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener('open', res, { once: true }); ws.addEventListener('error', rej, { once: true }); });
  let nid = 1;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id); pending.delete(m.id);
      if (m.error) p.rej(new Error(m.error.message)); else p.res(m.result);
    }
  });
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = nid++; pending.set(id, { res, rej });
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evalJs = async (fn, ...args) => {
    const r = await send('Runtime.evaluate', {
      expression: `(${fn.toString()})(${args.map((a) => JSON.stringify(a)).join(',')})`,
      awaitPromise: true, returnByValue: true
    });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result?.value;
  };
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `
      window.__mockHostGraphics = {
        cards: [
          { card: 'card0', name: 'Intel UHD Graphics 630', vendor: 'Intel', driver: 'i915', vram_label: 'Shared system memory' },
          { card: 'card1', name: 'AMD Radeon RX 7600', vendor: 'AMD', driver: 'amdgpu', vram_bytes: 8589934592, vram_label: '8 GB' }
        ],
        accel_3d: { supported: true, status: 'supported', gl33_supported: true, gles_supported: true, renderer: 'AMD Radeon RX 7600 (radeonsi, DRM 3.59)', version: '4.6 Mesa 25.0' }
      };
      window.__copied = [];
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText: async (t) => { window.__copied.push(String(t)); } }
      });
      const origFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const res = await origFetch(input, init);
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        if (url.endsWith('/api/v1/status') && res.ok) {
          const data = await res.json();
          if (window.__mockHostGraphics) data.host_graphics = window.__mockHostGraphics;
          return new Response(JSON.stringify(data), { status: res.status, headers: res.headers });
        }
        return res;
      };
    `
  });
  await send('Page.navigate', { url: base + '/' });
  await sleep(600);
  await evalJs(async () => {
    const inp = document.querySelector('input[autocomplete="one-time-code"], input[type="text"], input');
    if (inp) {
      inp.value = '123456';
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      const form = inp.closest('form');
      if (form) form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    }
  });
  for (let i = 0; i < 50; i++) {
    const paired = await evalJs(() => Boolean(document.querySelector('a[href="#/diagnostics"]')));
    if (paired) break;
    await sleep(100);
  }
  await evalJs(() => { location.hash = '#/diagnostics'; });
  for (let i = 0; i < 50; i++) {
    const ready = await evalJs(() => document.body.innerText.includes('Graphics Hardware') && document.body.innerText.includes('AMD Radeon RX 7600'));
    if (ready) break;
    await sleep(100);
  }
  const multiText = await evalJs(() => {
    const btn = Array.from(document.querySelectorAll('button')).find((b) => b.textContent.includes('Copy Version Info'));
    if (btn) btn.click();
    return { text: document.body.innerText, sw: document.documentElement.scrollWidth, iw: window.innerWidth };
  });
  await sleep(100);
  const copiedMulti = await evalJs(() => window.__copied[window.__copied.length - 1] || '');

  await evalJs(() => {
    window.__mockHostGraphics = {
      cards: [
        { card: 'card0', name: 'VMware SVGA II Adapter', vendor: 'VMware', driver: 'vmwgfx', vram_bytes: 134217728, vram_label: '128 MB', virtual: true, virtualbox_controller: 'VMSVGA' }
      ],
      accel_3d: { supported: false, status: 'unavailable', gl33_supported: false, gles_supported: false, reason: 'no-render-node' },
      virtualbox_guest: {
        hypervisor: 'virtualbox',
        vboxguest_loaded: true,
        vboxsf_loaded: true,
        controller: 'VMSVGA',
        driver: 'vmwgfx',
        note: 'Built-in VirtualBox integration (mainline vboxguest + vmwgfx (VMSVGA) active; X11 Guest Additions ISO not needed). Use RetroBoot Share or Web Files for file transfer.'
      }
    };
  });
  await evalJs(() => fetch('/api/v1/status').then(() => document.querySelector('a[href="#/overview"]')?.click()));
  await sleep(200);
  await evalJs(() => { location.hash = '#/diagnostics'; });
  for (let i = 0; i < 50; i++) {
    const ok = await evalJs(() => document.body.innerText.includes('VMware SVGA II Adapter') && document.body.innerText.includes('128 MB'));
    if (ok) break;
    await sleep(100);
  }
  const vboxText = await evalJs(() => document.body.innerText);
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await sleep(150);
  const mobile = await evalJs(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  console.log(JSON.stringify({ multiText, copiedMulti, vboxText, mobile }));
} finally {
  if (ws) ws.close();
  if (chrome) {
    await new Promise((res) => {
      const t = setTimeout(res, 1500);
      chrome.once('exit', () => { clearTimeout(t); res(); });
      chrome.kill('SIGKILL');
    });
  }
  mock.kill('SIGKILL');
  for (const dir of [shareDir, userDataDir]) {
    try { fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 }); } catch {}
  }
}
'''
        out = subprocess.check_output(["node", "--input-type=module", "-e", node_script, str(repo)], text=True)
        if out.strip() == "SKIP_NO_CHROME":
            self.skipTest("No headless Chromium available")
        data = json.loads(out)
        multi = data["multiText"]["text"]
        self.assertIn("Graphics Hardware", multi)
        self.assertIn("Intel UHD Graphics 630", multi)
        self.assertIn("Shared system memory", multi)
        self.assertIn("AMD Radeon RX 7600", multi)
        self.assertIn("8 GB", multi)
        self.assertIn("Supported", multi)
        self.assertNotIn("DRM 3.59", multi)

        copied = data["copiedMulti"]
        self.assertIn("Intel UHD Graphics 630", copied)
        self.assertIn("AMD Radeon RX 7600", copied)
        self.assertIn("8 GB", copied)
        self.assertIn("3D acceleration: Supported", copied)

        vbox = data["vboxText"]
        self.assertIn("VMware SVGA II Adapter", vbox)
        self.assertIn("128 MB", vbox)
        self.assertIn("VMSVGA", vbox)
        self.assertIn("Unavailable", vbox)
        self.assertIn("VirtualBox integration", vbox)
        self.assertIn("Built-in active", vbox)
        self.assertIn("mainline vboxguest", vbox)
        self.assertIn("RetroBoot Share", vbox)
        self.assertNotIn("no-render-node", vbox)
        self.assertNotIn("gl=off", vbox)
        self.assertIsNone(re.search(r"#\d+", vbox))
        self.assertLessEqual(data["mobile"]["sw"], data["mobile"]["iw"])


if __name__ == "__main__":
    unittest.main()
