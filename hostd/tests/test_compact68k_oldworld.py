"""Unit tests for hostd/retroboot/compact68k.py and hostd/retroboot/oldworld.py."""
from __future__ import annotations

import asyncio
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import helpers  # noqa: E402
from retroboot import compact68k, oldworld, roms, sparsetar  # noqa: E402
from retroboot.config import Paths  # noqa: E402
from retroboot.hostd import Hostd  # noqa: E402
from retroboot.machines import (  # noqa: E402
    COMPACT_68K,
    OLDWORLD_PPC,
    LaunchOptions,
    Machine,
    MachineError,
    MachineRegistry,
    MachineUnavailable,
    build_argv,
    default_machine_settings,
    launch_spec,
    validate_machine_settings,
)


def _base_settings() -> dict:
    return {
        "audio.enabled": False,
        "display.guest_size": "auto",
        "display.pixel_scale": "auto",
        "machine.boot_speed": "realtime",
        "machine.cpu": "7400",
        "machine.ram_mb": 512,
        "share.enabled": False,
        "share.volume_name": "Share",
        "system.timezone": "UTC",
    }


def _enable_m68k_compact(root: Path) -> Path:
    pkg = helpers.make_m68k_package(root)
    mf = pkg / "manifest.json"
    data = json.loads(mf.read_text())
    data["features"] = list(set(data.get("features", [])) | {compact68k.FEATURE, "display-retroboot"})
    mf.write_text(json.dumps(data))
    return pkg


def _enable_ppc_oldworld(root: Path) -> Path:
    pkg = helpers.make_package(root)
    mf = pkg / "manifest.json"
    data = json.loads(mf.read_text())
    data["features"] = list(set(data.get("features", [])) | {oldworld.FEATURE, "display-retroboot"})
    mf.write_text(json.dumps(data))
    return pkg


class Compact68kTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.paths = Paths(self.root)
        self.store = roms.RomManager(self.paths.roms_dir)

    def _make_machine(self, mid: str, model: str, *, with_disk: bool = True, settings: dict | None = None) -> Machine:
        d = self.paths.machines / mid
        d.mkdir(parents=True, exist_ok=True)
        if with_disk:
            (d / "disk.img").write_bytes(b"\x00" * 4096)
        meta = {
            "schema_version": 4,
            "id": mid,
            "name": f"Test {model}",
            "family": COMPACT_68K,
            "guest_os": "classic",
            "pram": "pram.img",
            "template": {"machineFamily": model, "guestOS": "classic"},
            "settings": {"model": model, **(settings or {})},
        }
        (d / "machine.json").write_text(json.dumps(meta))
        (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
        return Machine(mid, d, meta)

    def test_requires_capable_package_and_rom(self):
        helpers.make_m68k_package(self.root)
        m = self._make_machine("m128", "mac128k", with_disk=False)
        self.assertFalse(compact68k.package_capable(self.paths.qemu_m68k_package))
        with self.assertRaises(MachineUnavailable):
            build_argv(m, _base_settings(), self.paths, None, LaunchOptions())

        _enable_m68k_compact(self.root)
        self.assertTrue(compact68k.package_capable(self.paths.qemu_m68k_package))
        compact68k.prepare(m, self.paths.qemu_m68k_package, self.paths)
        with self.assertRaises(MachineUnavailable):
            build_argv(m, _base_settings(), self.paths, None, LaunchOptions())

    def test_all_compact_models_build_expected_argv_and_spec(self):
        _enable_m68k_compact(self.root)
        flp0 = self.root / "boot.dsk"
        flp1 = self.root / "app.img"
        flp0.write_bytes(b"\x00" * 4096)
        flp1.write_bytes(b"\x00" * 4096)
        cd = self.root / "sys.iso"
        cd.write_bytes(b"\x00" * 4096)

        cases = [
            ("mac128k", 10, 128, "128K", False, {}),
            ("mac512k", 10, 512, "512K", False, {}),
            ("macplus", 8, 4096, "4", True, {}),
            ("macse", 6, 2048, "2", True, {"ram_kb": 2048}),
            ("macclassic", 6, 4096, "4", True, {"rom_disk": True}),
        ]
        for model, shift, exp_kb, exp_m_arg, has_scsi, extra in cases:
            spec = compact68k.MODELS[model]
            rom_bytes = b"\xAA" * spec["rom_bytes"]
            self.store.add_bytes(rom_bytes, kind=spec["rom_kind"])
            m = self._make_machine(
                f"id-{model}",
                model,
                with_disk=has_scsi,
                settings={"floppy": str(flp0), "floppy_b": str(flp1), **extra},
            )
            prep = compact68k.prepare(m, self.paths.qemu_m68k_package, self.paths)
            self.assertTrue(prep["pram.img"])
            self.assertTrue(prep["rom"])
            self.assertEqual(m.pram.stat().st_size, 256)
            self.assertEqual(stat.S_IMODE(m.rom.stat().st_mode), 0o644)

            argv = build_argv(
                m,
                _base_settings(),
                self.paths,
                None,
                LaunchOptions(cd_image=cd if has_scsi else None, tb_size_mb=128),
            )
            self.assertTrue(compact68k.in_argv(argv))
            self.assertEqual(Path(argv[0]).name, "qemu-system-m68k")
            m_flag = argv[argv.index("-M") + 1]
            if model == "macclassic":
                self.assertEqual(m_flag, "macclassic,rom-disk=on,audiodev=snd0")
            else:
                self.assertEqual(m_flag, f"{model},audiodev=snd0")
            self.assertEqual(argv[argv.index("-m") + 1], exp_m_arg)
            accel = argv[argv.index("-accel") + 1]
            self.assertEqual(accel, "tcg,tb-size=128,thread=single")
            self.assertEqual(argv.count("-icount"), 1)
            self.assertEqual(argv[argv.index("-icount") + 1], f"shift={shift},align=on")
            self.assertEqual(argv[argv.index("-bios") + 1], str(m.rom.resolve()))
            self.assertIn(f"file={m.pram.resolve()},if=mtd,format=raw", argv)
            self.assertIn(f"file={flp0.resolve()},if=floppy,index=0,format=raw", argv)
            self.assertIn(f"file={flp1.resolve()},if=floppy,index=1,format=raw", argv)
            if has_scsi:
                self.assertIn("scsi-hd,scsi-id=0,drive=hd0", argv)
                self.assertIn("scsi-cd,scsi-id=3,drive=cd0", argv)
            else:
                self.assertFalse(any("scsi-" in a for a in argv))

            lspec = launch_spec(m, argv, self.paths, "sess1", _base_settings(), "rbguest", "retroboot")
            self.assertEqual(lspec["family"], COMPACT_68K)
            self.assertEqual(lspec["boot_speed"], "realtime")

        # Diskless compact macs stay registered and valid in MachineRegistry
        reg = MachineRegistry(self.paths)
        m128 = reg.get("id-mac128k")
        self.assertIsNotNone(m128)
        self.assertEqual(m128.cpu_label(), "Motorola 68000")
        self.assertEqual(reg.validate(m128), [])

    def test_settings_validation(self):
        m = self._make_machine("m-plus", "macplus")
        defs = default_machine_settings(m)
        self.assertEqual(defs, {"model": "macplus", "ram_kb": 4096})
        merged = validate_machine_settings(m, {"ram_mb": 2, "rom_disk": False})
        self.assertEqual(merged["ram_kb"], 2048)
        with self.assertRaises(ValueError):
            validate_machine_settings(self._make_machine("m-128", "mac128k"), {"ram_kb": 512})
        with self.assertRaises(ValueError):
            validate_machine_settings(m, {"floppy": "relative.dsk"})

    def test_floppy_and_romdisk_auto_attach(self):
        _enable_m68k_compact(self.root)
        self.store.add_bytes(b"\xAA" * compact68k.MODELS["macplus"]["rom_bytes"], kind="mac-plus")
        self.store.add_bytes(b"\xAA" * compact68k.MODELS["macclassic"]["rom_bytes"], kind="mac-classic")
        m = self._make_machine("sys11", "macplus", with_disk=False)
        (m.dir / "floppy.img").write_bytes(b"\x00" * 4096)
        (m.dir / "floppy2.img").write_bytes(b"\x00" * 4096)
        compact68k.prepare(m, self.paths.qemu_m68k_package, self.paths)
        argv = build_argv(m, _base_settings(), self.paths, None, LaunchOptions())
        self.assertEqual(argv[argv.index("-icount") + 1], "shift=8,align=on")
        self.assertIn(f"file={(m.dir / 'floppy.img').resolve()},if=floppy,index=0,format=raw", argv)
        self.assertIn(f"file={(m.dir / 'floppy2.img').resolve()},if=floppy,index=1,format=raw", argv)
        lspec = launch_spec(m, argv, self.paths, "sess-f", _base_settings(), "rbguest", "retroboot")
        self.assertIn(str(m.dir / "floppy.img"), lspec["writable"])
        self.assertIn(str(m.dir / "floppy2.img"), lspec["writable"])

        m_rom = self._make_machine("sys603", "macclassic", with_disk=False)
        m_rom.meta["template"]["romDisk"] = True
        compact68k.prepare(m_rom, self.paths.qemu_m68k_package, self.paths)
        argv_rom = build_argv(m_rom, _base_settings(), self.paths, None, LaunchOptions())
        self.assertTrue(any(a == "macclassic,rom-disk=on,audiodev=snd0" for a in argv_rom), argv_rom)
        self.assertEqual(argv_rom[argv_rom.index("-icount") + 1], "shift=9,align=on")


class OldWorldPpcTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.paths = Paths(self.root)
        self.store = roms.RomManager(self.paths.roms_dir)

    def _make_machine(self, mid: str = "pmac7500", settings: dict | None = None) -> Machine:
        d = self.paths.machines / mid
        d.mkdir(parents=True, exist_ok=True)
        (d / "disk.img").write_bytes(b"\x00" * 4096)
        meta = {
            "schema_version": 4,
            "id": mid,
            "name": "Power Mac 7500",
            "family": OLDWORLD_PPC,
            "guest_os": "classic",
            "nvram": "nvram.img",
            "pram": "pram.img",
            "template": {"machineFamily": "pmac7500", "guestOS": "classic"},
            "settings": dict(settings or {}),
        }
        (d / "machine.json").write_text(json.dumps(meta))
        (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
        return Machine(mid, d, meta)

    def test_requires_feature_and_rom(self):
        helpers.make_package(self.root)
        m = self._make_machine()
        self.assertFalse(oldworld.package_capable(self.paths.qemu_package))
        with self.assertRaises(MachineUnavailable):
            build_argv(m, _base_settings(), self.paths, None, LaunchOptions())

        _enable_ppc_oldworld(self.root)
        self.assertTrue(oldworld.package_capable(self.paths.qemu_package))
        oldworld.prepare(m, self.paths.qemu_package, self.paths)
        with self.assertRaises(MachineUnavailable):
            build_argv(m, _base_settings(), self.paths, None, LaunchOptions())

    def test_transfer_cd_is_independent_of_the_global_share_setting(self):
        _enable_ppc_oldworld(self.root)
        self.store.add_bytes(b"pmac7500test" + bytes(oldworld.ROM_BYTES - 12), kind=roms.PMAC_7500_KIND)
        m = self._make_machine()
        oldworld.prepare(m, self.paths.qemu_package, self.paths)
        cd = self.root / "Transfer.iso"
        cd.write_bytes(bytes(4096))
        for version in ("8.1", "8.6"):
            m.meta["os_version"] = version
            for enabled in (True, False):
                with self.subTest(version=version, enabled=enabled):
                    settings = {**_base_settings(), "share.enabled": enabled, "share.volume_name": "Exchange"}
                    argv = build_argv(m, settings, self.paths, None, LaunchOptions(cd_image=cd))
                    self.assertIn(f"file={cd.resolve()},if=none,id=cd0,media=cdrom,readonly=on,format=raw", argv)
                    self.assertTrue(any(a.startswith("scsi-cd,bus=mesh-scsi.0,scsi-id=3,drive=cd0,") for a in argv))
                    self.assertNotIn("-fsdev", argv)
                    self.assertFalse(any("virtio-9p" in a or "ndrvloader" in a for a in argv))

    def test_pmac7500_prepare_argv_and_launch_spec(self):
        _enable_ppc_oldworld(self.root)
        rom_data = b"pmac7500test" + bytes(oldworld.ROM_BYTES - 12)
        self.store.add_bytes(rom_data, kind=roms.PMAC_7500_KIND)

        cd = self.root / "MacOS8_1.iso"
        cd.write_bytes(b"\x00" * 4096)
        m = self._make_machine(settings={"ram_mb": 256})
        prep = oldworld.prepare(m, self.paths.qemu_package, self.paths)
        self.assertTrue(prep["nvram.img"])
        self.assertTrue(prep["pram.img"])
        self.assertTrue(prep["rom"])
        self.assertEqual(m.nvram.stat().st_size, 8192)
        self.assertEqual(m.pram.stat().st_size, 256)
        self.assertEqual(stat.S_IMODE(m.rom.stat().st_mode), 0o644)

        argv = build_argv(
            m,
            _base_settings(),
            self.paths,
            None,
            LaunchOptions(cd_image=cd, tb_size_mb=256),
        )
        self.assertTrue(oldworld.in_argv(argv))
        self.assertFalse(any("direct-usb" in arg for arg in argv))
        m.meta["os_version"] = "8.6"
        m.meta["settings"]["usb_controller"] = True
        self.assertIn("pci-ohci,id=direct-usb,addr=0xd",
                      build_argv(m, _base_settings(), self.paths, None, LaunchOptions()))
        del m.meta["settings"]["usb_controller"]
        self.assertEqual(Path(argv[0]).name, "qemu-system-ppc")
        self.assertEqual(argv[argv.index("-M") + 1], "pmac7500,audiodev=snd0")
        self.assertEqual(argv[argv.index("-m") + 1], "256")
        self.assertEqual(argv[argv.index("-bios") + 1], str(m.rom.resolve()))
        self.assertIn(f"file={m.nvram.resolve()},if=mtd,index=0,format=raw", argv)
        self.assertIn(f"file={m.pram.resolve()},if=mtd,index=1,format=raw", argv)
        self.assertIn("scsi-hd,bus=mesh-scsi.0,scsi-id=0,drive=hd0", argv)
        self.assertTrue(any("scsi-cd,bus=mesh-scsi.0,scsi-id=3,drive=cd0" in a for a in argv))

        reg = MachineRegistry(self.paths)
        loaded = reg.get("pmac7500")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.cpu_label(), "PowerPC 604e")

        lspec = launch_spec(loaded, argv, self.paths, "sess2", _base_settings(), "rbguest", "retroboot")
        self.assertEqual(lspec["family"], OLDWORLD_PPC)
        self.assertEqual(lspec["boot_speed"], "realtime")
        self.assertIn(str(loaded.nvram), lspec["writable"])
        self.assertIn(str(loaded.pram), lspec["writable"])

    def test_settings_validation(self):
        m = self._make_machine()
        self.assertEqual(default_machine_settings(m), {"ram_mb": 128})
        self.assertEqual(validate_machine_settings(m, {"ram_mb": 512})["ram_mb"], 512)
        with self.assertRaises(ValueError):
            validate_machine_settings(m, {"ram_mb": 1024})
        with self.assertRaises(ValueError):
            validate_machine_settings(m, {"cpu": "g3"})

    def test_sanitize_nvram_clears_warm_resume_and_preserves_pram_and_gprf(self):
        _enable_ppc_oldworld(self.root)
        self.store.add_bytes(b"pmac7500test" + bytes(oldworld.ROM_BYTES - 12), kind=roms.PMAC_7500_KIND)
        m = self._make_machine()
        raw = bytearray(oldworld.NVRAM_BYTES)
        raw[0x1040:0x1044] = b"\x00\x00\x00\x09"
        raw[0x117C:0x1180] = b"RobG"
        raw[0x1180:0x1184] = b"\x00\x00\x00\x02"
        raw[0x1250:0x1260] = b"\xff\xf0\x4c\x4c\xff\xf2\x01\xf8\x00\x00\x00\x00\xff\xf2\x02\x1c"
        raw[0x1300:0x1310] = b"\x00\x00OH\x00\x00\x00\x00\x1b\x88\x80\xccNuMc"
        raw[0x1400:0x1410] = b"\x14\x16\x11\x40\x00\x00\x10\x0b\x04gprf\x08\x00\x10"
        raw[0x1800:0x1808] = b"\x12\x75\x05\x08\x30\x6d\x18\x5c"
        m.nvram.write_bytes(bytes(raw))
        m.pram.write_bytes(bytes(oldworld.PRAM_BYTES))

        prep = oldworld.prepare(m, self.paths.qemu_package, self.paths)
        self.assertFalse(prep["nvram.img"])
        self.assertTrue(prep["nvram_sanitized"])
        cleaned = m.nvram.read_bytes()
        self.assertEqual(cleaned[0x1040:0x1044], b"\x00\x00\x00\x09")
        self.assertFalse(any(cleaned[oldworld.NVRAM_WARM_START:oldworld.NVRAM_WARM_END]))
        self.assertEqual(cleaned[0x1300:0x1310], raw[0x1300:0x1310])
        self.assertEqual(cleaned[0x1400:0x1410], raw[0x1400:0x1410])
        self.assertEqual(cleaned[0x1800:0x1808], raw[0x1800:0x1808])

        # Second prepare() on already-clean NVRAM leaves file untouched and reports False.
        prep2 = oldworld.prepare(m, self.paths.qemu_package, self.paths)
        self.assertFalse(prep2["nvram_sanitized"])


class FirstMacImportAndCheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_oldworld_first_import_and_diskless_compact_checkpoint(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        _enable_ppc_oldworld(root)
        _enable_m68k_compact(root)
        app = Hostd(helpers.make_config(root))
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        helpers.install_fake_prep(app)

        # Seed ROMs so prepare() runs cleanly too.
        app.roms.add_bytes(b"\xCC" * roms.PMAC_7500_ROM_BYTES, kind=roms.PMAC_7500_KIND)
        app.roms.add_bytes(b"\xAA" * roms.MAC_PLUS_ROM_BYTES, kind=roms.MAC_PLUS_KIND)

        # 1. Importing Old World PPC as the first machine (machine.active unset) must not
        # fail schema validation by stuffing ram_mb=128 into Power Mac G4's machine.ram_mb.
        ow_src = root / "ow_src"
        ow_src.mkdir()
        (ow_src / "config.json").write_text(json.dumps({
            "name": "System 7.5.5 (7500)", "machineFamily": "oldworldPpc", "ramMB": 128,
        }))
        (ow_src / "disk.img").write_bytes(b"\x00" * 4096)
        ow_arc = root / "ow.tar.gz"
        with open(ow_arc, "wb") as f:
            sparsetar.write_thin(f, [("config.json", ow_src / "config.json"), ("disk.img", ow_src / "disk.img")])

        job = app.import_job({"source": "upload", "path": str(ow_arc), "name": "System 7.5.5 (7500)"})
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        mid = job.result["machine"]
        self.assertEqual(app.settings.applied.get("machine.active"), mid)
        self.assertEqual(app.settings.applied.get("machine.ram_mb"), 512)
        self.assertEqual(app.machines.get(mid).settings().get("ram_mb"), 128)

        # 2. Importing a diskless floppy-only compact68k creates a Fresh Install checkpoint
        # cleanly without disk.img, and restore() recovers floppy.img.
        c_src = root / "c_src"
        c_src.mkdir()
        (c_src / "config.json").write_text(json.dumps({
            "name": "System 1.1", "machineFamily": "compact68k", "compactModel": "macplus",
        }))
        orig_floppy = b"SYS11" + bytes(4096)
        (c_src / "floppy.img").write_bytes(orig_floppy)
        (c_src / "pram.img").write_bytes(bytes(256))
        c_arc = root / "sys11.tar.gz"
        with open(c_arc, "wb") as f:
            sparsetar.write_thin(f, [
                ("config.json", c_src / "config.json"),
                ("floppy.img", c_src / "floppy.img"),
                ("pram.img", c_src / "pram.img"),
            ])

        cjob = app.import_job({"source": "upload", "path": str(c_arc), "name": "System 1.1"})
        await cjob.done.wait()
        self.assertEqual(cjob.state, "succeeded", cjob.error)
        cmid = cjob.result["machine"]
        cps = app.checkpoints.list(cmid)
        self.assertEqual(len(cps), 1)
        self.assertEqual(cps[0]["kind"], "fresh-install")

        cm = app.machines.get(cmid)
        (cm.dir / "floppy.img").write_bytes(b"MODIFIED" + bytes(4093))
        res = await app.checkpoints.restore(cm, cps[0]["id"])
        self.assertEqual(res["checkpoint"], cps[0]["id"])
        self.assertEqual((cm.dir / "floppy.img").read_bytes(), orig_floppy)

    async def test_oldworld_checkpoint_persists_and_restores_nvram_and_pram(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        _enable_ppc_oldworld(root)
        app = Hostd(helpers.make_config(root))
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        helpers.install_fake_prep(app)
        app.roms.add_bytes(b"\xCC" * roms.PMAC_7500_ROM_BYTES, kind=roms.PMAC_7500_KIND)

        ow_src = root / "ow_cp_src"
        ow_src.mkdir()
        (ow_src / "config.json").write_text(json.dumps({
            "name": "Mac OS 8.6 (7500)", "machineFamily": "oldworldPpc", "ramMB": 128,
        }))
        (ow_src / "disk.img").write_bytes(b"DISK_ORIG" + bytes(4087))
        orig_nvram = bytearray(oldworld.NVRAM_BYTES)
        orig_nvram[0x1300:0x1310] = b"\x00\x00OH\x00\x00\x00\x00\x1b\x88\x80\xccNuMc"
        orig_nvram[0x1400:0x1410] = b"\x14\x16\x11\x40\x00\x00\x10\x0b\x04gprf\x08\x00\x10"
        orig_pram = b"PRAM_OW" + bytes(oldworld.PRAM_BYTES - 7)
        (ow_src / "nvram.img").write_bytes(bytes(orig_nvram))
        (ow_src / "pram.img").write_bytes(orig_pram)
        ow_arc = root / "ow_cp.tar.gz"
        with open(ow_arc, "wb") as f:
            sparsetar.write_thin(f, [
                ("config.json", ow_src / "config.json"),
                ("disk.img", ow_src / "disk.img"),
                ("nvram.img", ow_src / "nvram.img"),
                ("pram.img", ow_src / "pram.img"),
            ])

        job = app.import_job({"source": "upload", "path": str(ow_arc), "name": "Mac OS 8.6 (7500)"})
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        mid = job.result["machine"]
        m = app.machines.get(mid)

        cp_meta = await app.checkpoints.create(m, "1024x768", {}, 1, None, kind="manual")
        cp_dir = app.checkpoints.get(mid, cp_meta["id"])
        self.assertIsNotNone(cp_dir)
        self.assertEqual((cp_dir / "nvram.img").read_bytes(), bytes(orig_nvram))
        self.assertEqual((cp_dir / "pram.img").read_bytes(), orig_pram)

        m.nvram.write_bytes(b"\xff" * oldworld.NVRAM_BYTES)
        m.pram.write_bytes(b"\xff" * oldworld.PRAM_BYTES)
        m.disk.write_bytes(b"DIRTY_DISK" + bytes(4086))

        res = await app.checkpoints.restore(m, cp_meta["id"])
        self.assertEqual(res["checkpoint"], cp_meta["id"])
        self.assertEqual(m.nvram.read_bytes(), bytes(orig_nvram))
        self.assertEqual(m.pram.read_bytes(), orig_pram)
        self.assertEqual(m.disk.read_bytes(), b"DISK_ORIG" + bytes(4087))


if __name__ == "__main__":
    unittest.main()
