"""Tests for per-machine extra_disks (#60): validation, QEMU argv, checkpoints, and Web API."""
from __future__ import annotations

import asyncio
import json
import struct
import unittest
from pathlib import Path
from unittest import mock

from aiohttp.test_utils import TestClient, TestServer

import helpers
from retroboot import checkpoints, g5, hostd as hostd_mod, machines as machines_mod, osx, quadra, schema, winpc
from retroboot.hostd import Hostd
from retroboot.web import server as web_server
from retroboot.machines import (
    G5_SCHEMA,
    OSX_SCHEMA,
    WIN_SCHEMA,
    ExtraDiskError,
    LaunchOptions,
    Machine,
    MachineError,
    MachineRegistry,
    build_argv,
    disk_format,
    family_fields,
    launch_spec,
    supports_extra_disks,
    validate_extra_disks,
)


def _write_fake_mbr_disk(path: Path, size: int = 2 * 1024 * 1024) -> Path:
    with open(path, "wb") as f:
        f.truncate(size)
        f.seek(510)
        f.write(b"\x55\xaa")
    return path


def _write_fake_qcow2(path: Path, *, backing: bool = False) -> Path:
    # Minimal QCOW2 header (>= 512 bytes): magic QFI\xfb, version=3, optional backing_file
    hdr = bytearray(512)
    hdr[0:4] = b"QFI\xfb"
    struct.pack_into(">I", hdr, 4, 3)
    if backing:
        struct.pack_into(">QI", hdr, 8, 104, 9)
        hdr[104:113] = b"/base.img"
    path.write_bytes(bytes(hdr))
    return path


class ExtraDiskUnitTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        self.cfg = helpers.make_config(self.root)
        self.paths = self.cfg.paths
        self.paths.ensure()
        helpers.make_machine(self.root)
        self.reg = MachineRegistry(self.paths)
        self.m = self.reg.get("mac-os-9")

    def test_validate_extra_disks_rules_and_family_support(self):
        self.assertTrue(supports_extra_disks("powermac"))
        self.assertTrue(supports_extra_disks("quadra800"))
        self.assertTrue(supports_extra_disks("powermac-g5"))
        self.assertTrue(supports_extra_disks("winpc"))
        self.assertFalse(supports_extra_disks("pippin"))
        self.assertFalse(supports_extra_disks("oldworld-ppc"))
        self.assertFalse(supports_extra_disks("compact68k"))

        self.assertEqual(validate_extra_disks({"extra_disks": ["data.img", "scratch.qcow2"]}), ["data.img", "scratch.qcow2"])
        self.assertEqual(disk_format(Path("scratch.qcow2")), "qcow2")
        self.assertEqual(disk_format(Path("data.img")), "raw")

        for bad in (
            ["/tmp/abs.img"],
            ["../escape.img"],
            ["sub/disk.img"],
            ["disk.img"],
            ["a.iso"],
            ["dup.img", "dup.img"],
            [f"d{i}.img" for i in range(5)],
        ):
            with self.assertRaises(MachineError, msg=repr(bad)):
                validate_extra_disks({"extra_disks": bad})

        with self.assertRaises(MachineError):
            from retroboot.machines import validate_meta
            validate_meta({**self.m.meta, "family": "oldworld-ppc", "extra_disks": ["a.img"]}, self.m.id)
        with self.assertRaises(MachineError):
            from retroboot.machines import validate_meta
            validate_meta({**self.m.meta, "family": "pippin", "extra_disks": ["a.img"]}, self.m.id)

    def test_extra_disks_in_launcher_argv_and_writable_paths(self):
        settings = schema.defaults()
        disks = []
        for idx in range(1, 5):
            ext = "qcow2" if idx == 4 else "img"
            p = self.m.dir / f"extra-{idx}.{ext}"
            if ext == "qcow2":
                _write_fake_qcow2(p)
            else:
                _write_fake_mbr_disk(p)
            disks.append(p.name)
        self.m.update_meta(extra_disks=disks)
        m = self.reg.get("mac-os-9")

        # 1. PowerMac mac99 (IDE index=1 + 3 virtio-blk-pci)
        argv_pm = build_argv(m, settings, self.paths, None, LaunchOptions())
        drives_pm = [argv_pm[i + 1] for i, a in enumerate(argv_pm) if a == "-drive"]
        self.assertTrue(any(f"file={(m.dir / 'extra-1.img').resolve()},format=raw,media=disk,index=1" in d for d in drives_pm))
        self.assertTrue(any("id=extra1" in d and "format=raw" in d for d in drives_pm))
        self.assertTrue(any("id=extra3" in d and "format=qcow2" in d for d in drives_pm))
        spec = launch_spec(m, argv_pm, self.paths, "run1", settings, None, "retroboot")
        for name in disks:
            self.assertIn(str((m.dir / name).resolve()), spec["writable"])

        # 2. Quadra 800 (SCSI IDs 1, 2, 5, 6)
        q_pkg = self.root / "usr/lib/retroboot/qemu-m68k"
        (q_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (q_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (q_pkg / "bin/qemu-system-m68k").write_text("#!/bin/sh\n")
        (q_pkg / "share/qemu/classicvirtio-68k.rom").write_bytes(b"rom")
        (q_pkg / "share/qemu/mac_qfb.rom").write_bytes(b"rom")
        t_q = {"machineFamily": "quadra800"}
        m_q = Machine("mac-os-9", m.dir, {**m.meta, "template": t_q, **family_fields(t_q)})
        (m_q.dir / "Quadra800.rom").write_bytes(b"\x00" * 1024 * 1024)
        (m_q.dir / "pram.img").write_bytes(b"\x00" * 256)
        with mock.patch.object(quadra, "check_rom", return_value=None):
            argv_q = quadra.build_argv(m_q, settings, self.paths, None, LaunchOptions())
            joined_q = " ".join(argv_q)
            for sid in (1, 2, 5, 6):
                self.assertIn(f"scsi-id={sid},", joined_q)

        # 3. OS X PowerPC
        osx_pkg = Path(self.paths.qemu_osx_package)
        (osx_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (osx_pkg / "bin/qemu-system-ppc").write_text("#!/bin/sh\n")
        (osx_pkg / "share/qemu/openbios-ppc-osx").write_bytes(b"fw")
        (osx_pkg / "manifest.json").write_text(json.dumps({"features": [osx.FEATURE, osx.QEMU_FEATURE, osx.NVRAM_FEATURE]}))
        t_ox = {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"}
        m_ox = Machine("mac-os-9", m.dir, {**m.meta, "schema_version": OSX_SCHEMA, "template": t_ox,
                                          "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_ox)})
        (m_ox.dir / "nvram.img").write_bytes(b"\x00" * 16384)
        with mock.patch.object(osx, "package_capable", return_value=True), \
             mock.patch.object(osx, "read_nvram", return_value=b"\x00" * 16384), \
             mock.patch.object(osx, "rtc_base", return_value="base=utc"):
            argv_ox = osx.build_argv(m_ox, settings, self.paths, None, LaunchOptions())
            joined_ox = " ".join(argv_ox)
            self.assertIn("media=disk,index=1", joined_ox)
            self.assertIn("usb-hub,id=osx-hub", joined_ox)
            self.assertIn("usb-storage,bus=osx-usb.0,port=3.3", joined_ox)

        # 4. G5 PowerPC
        g5_pkg = self.root / "usr/lib/retroboot/qemu-g5"
        (g5_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "bin/qemu-system-ppc64").write_text("#!/bin/sh\n")
        (g5_pkg / "share/qemu/openbios-ppc64-g5").write_bytes(b"fw")
        (g5_pkg / "share/qemu/openbios-ppc32").write_bytes(b"fw")
        t_g5 = {"machineFamily": "powerMacG5", "guestOS": "macosx-10.4"}
        m_g5 = Machine("mac-os-9", m.dir, {**m.meta, "schema_version": G5_SCHEMA, "template": t_g5,
                                          "os_version": "10.4.6", "os_build": "8I128", **family_fields(t_g5)})
        with mock.patch.object(g5, "package_capable", return_value=True), \
             mock.patch.object(g5, "rtc_base_for_nvram", return_value="base=utc"):
            argv_g5 = g5.build_argv(m_g5, settings, self.paths, None, LaunchOptions())
            joined_g5 = " ".join(argv_g5)
            self.assertIn("bus=sata.1,drive=sata1", joined_g5)
            self.assertIn("bus=ide.2,unit=1,drive=extra1", joined_g5)
            self.assertIn("bus=usb-bus.2,drive=extra3", joined_g5)

        # 5. WinPC
        x86_pkg = self.root / "usr/lib/retroboot/qemu-x86"
        (x86_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (x86_pkg / "bin/qemu-system-i386").write_text("#!/bin/sh\n")
        (x86_pkg / "share/qemu/bios-256k.bin").write_bytes(b"bios")
        t_w = {"machineFamily": "winpc", "guestOS": "win98"}
        m_w_meta = {k: v for k, v in m.meta.items() if k not in ("nvram", "os_version", "os_build")}
        m_w_meta.update(template=t_w, **family_fields(t_w))
        m_w = Machine("mac-os-9", m.dir, m_w_meta)
        with mock.patch.object(winpc, "package_features", return_value=set()):
            argv_w = winpc.build_argv(m_w, settings, self.paths, None, LaunchOptions())
            joined_w = " ".join(argv_w)
            self.assertIn("ich9-ahci,id=ahci0", joined_w)
            self.assertIn("bus=ahci0.0,drive=extra1", joined_w)
            self.assertIn("bus=ahci0.2,drive=extra3", joined_w)

    def test_checkpoints_preserve_and_restore_extra_disks(self):
        p = _write_fake_mbr_disk(self.m.dir / "work.img")
        self.m.update_meta(extra_disks=["work.img"])
        m = self.reg.get("mac-os-9")
        mgr = checkpoints.Checkpoints(self.paths.checkpoints)
        cp = asyncio.run(mgr.create(m, "with extra disk", schema.defaults(), 0, None))
        meta = json.loads((self.paths.checkpoints / m.id / cp["id"] / "checkpoint.json").read_text())
        self.assertEqual(meta["extra_disks"], ["work.img"])
        self.assertTrue((self.paths.checkpoints / m.id / cp["id"] / "work.img").is_file())

        # Remove extra disk from machine, then restore checkpoint
        p.unlink()
        m.update_meta(extra_disks=[])
        asyncio.run(mgr.restore(self.reg.get("mac-os-9"), cp["id"]))
        restored = self.reg.get("mac-os-9")
        self.assertEqual(restored.extra_disk_names(), ["work.img"])
        self.assertTrue((restored.dir / "work.img").is_file())


class ExtraDiskApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        helpers.make_machine(self.root)
        self.cfg = helpers.make_config(self.root)
        self.app = Hostd(self.cfg)
        self.app.loop = asyncio.get_running_loop()
        self.app.settings.store.load()
        helpers.install_fake_prep(self.app)
        self.app.settings.set_desired_and_applied(
            {"machine.active": "mac-os-9"},
            schema.ValidationContext(machines={"mac-os-9"}, check_capabilities=False),
        )
        self.app.web.tls()
        self.client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        code, _ = self.app.pairing.current_code()
        r = await self.client.post("/api/v1/pair", json={"code": code, "device_name": "t"})
        self.cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        self.csrf = (await r.json())["csrf"]

    def h(self, **extra):
        return {"Cookie": f"rb_session={self.cookie}", "X-RetroBoot-CSRF": self.csrf, **extra}

    async def test_extra_disks_crud_and_limits(self):
        # 1. GET initial state
        r = await self.client.get("/api/v1/machines/mac-os-9/extra-disks", headers=self.h())
        self.assertEqual(r.status, 200)
        body = await r.json()
        self.assertTrue(body["supported"])
        self.assertEqual(body["max_disks"], 4)
        self.assertEqual(body["extra_disks"], [])

        # 2. POST mode=blank creates sparse image
        r = await self.client.post(
            "/api/v1/machines/mac-os-9/extra-disks",
            json={"mode": "blank", "name": "scratch.img", "size_gb": 2},
            headers=self.h(),
        )
        self.assertEqual(r.status, 201, await r.text())
        disk = (await r.json())["disk"]
        self.assertEqual(disk["name"], "scratch.img")
        self.assertEqual(disk["bytes"], 2 * 1024**3)
        self.assertTrue((self.app.machines.get("mac-os-9").dir / "scratch.img").is_file())

        # 3. POST mode=media copies valid image from media library
        _write_fake_mbr_disk(self.app.paths.media_library / "Games.img")
        r = await self.client.post(
            "/api/v1/machines/mac-os-9/extra-disks",
            json={"mode": "media", "media": "Games.img", "name": "games.img"},
            headers=self.h(),
        )
        self.assertEqual(r.status, 201, await r.text())
        self.assertEqual((await r.json())["disk"]["name"], "games.img")

        # 4. Reject QCOW2 with external backing file
        _write_fake_qcow2(self.app.paths.media_library / "backed.qcow2", backing=True)
        r = await self.client.post(
            "/api/v1/machines/mac-os-9/extra-disks",
            json={"mode": "media", "media": "backed.qcow2"},
            headers=self.h(),
        )
        self.assertEqual(r.status, 422)

        # 5. Enforce max 4 limit
        for n in ("d3.img", "d4.img"):
            r = await self.client.post(
                "/api/v1/machines/mac-os-9/extra-disks",
                json={"mode": "blank", "name": n, "size_gb": 1},
                headers=self.h(),
            )
            self.assertEqual(r.status, 201, await r.text())
        r = await self.client.post(
            "/api/v1/machines/mac-os-9/extra-disks",
            json={"mode": "blank", "name": "d5.img", "size_gb": 1},
            headers=self.h(),
        )
        self.assertEqual(r.status, 409)

        # 6. DELETE removes file and metadata entry
        r = await self.client.delete("/api/v1/machines/mac-os-9/extra-disks/scratch.img", headers=self.h())
        self.assertEqual(r.status, 200, await r.text())
        self.assertFalse((self.app.machines.get("mac-os-9").dir / "scratch.img").exists())
        self.assertEqual(len((await r.json())["extra_disks"]), 3)

    async def test_extra_disk_error_identity_and_running_409(self):
        from retroboot.supervisor import RUNNING

        self.assertIs(machines_mod.ExtraDiskError, ExtraDiskError)
        self.assertIs(hostd_mod.ExtraDiskError, ExtraDiskError)
        self.assertIs(web_server.ExtraDiskError, ExtraDiskError)

        r = await self.client.post(
            "/api/v1/machines/mac-os-9/extra-disks",
            json={"mode": "blank", "name": "live.img", "size_gb": 1},
            headers=self.h(),
        )
        self.assertEqual(r.status, 201, await r.text())

        self.app.supervisor.state = RUNNING
        self.app.supervisor.machine = self.app.machines.get("mac-os-9")
        r = await self.client.delete("/api/v1/machines/mac-os-9/extra-disks/live.img", headers=self.h())
        self.assertEqual(r.status, 409, await r.text())
        body = await r.json()
        self.assertEqual(body["error"]["code"], "guest-running")
        self.assertTrue((self.app.machines.get("mac-os-9").dir / "live.img").is_file())


if __name__ == "__main__":
    unittest.main()
