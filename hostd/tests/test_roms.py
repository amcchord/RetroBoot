"""Tests for hostd/retroboot/roms.py and /api/v1/roms endpoints."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers
from retroboot import quadra, roms
from retroboot.machines import MachineError


def _synthetic_ati_rom(vendor_id: int = 0x1002, size: int = 131_072) -> bytes:
    buf = bytearray(size)
    buf[0:2] = b"\x55\xAA"
    # PCIR table at offset 0x40
    buf[0x18] = 0x40
    buf[0x19] = 0x00
    buf[0x40:0x44] = b"PCIR"
    buf[0x44] = vendor_id & 0xFF
    buf[0x45] = (vendor_id >> 8) & 0xFF
    return bytes(buf)


class RomManagerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.store = roms.RomManager(self.root / "roms")

    def test_empty_list_and_catalog_status(self):
        self.assertEqual(self.store.list(), [])
        status = {item["kind"]: item for item in self.store.catalog_status()}
        self.assertEqual(
            set(status),
            {
                roms.QUADRA_KIND,
                roms.RADEON_9800_KIND,
                roms.RADEON_7000_KIND,
                roms.RADEON_PC_KIND,
                roms.PIPPIN_KIND,
                *roms.SYSTEM_ROM_KINDS,
            },
        )
        self.assertTrue(status[roms.QUADRA_KIND]["downloadable"])
        self.assertTrue(status[roms.QUADRA_KIND]["copyright_required"])
        self.assertTrue(status[roms.RADEON_9800_KIND]["downloadable"])
        self.assertTrue(status[roms.PIPPIN_KIND]["copyright_required"])
        for kind in roms.SYSTEM_ROM_KINDS:
            self.assertTrue(status[kind]["downloadable"])
            self.assertTrue(status[kind]["copyright_required"])
        self.assertFalse(any(item["present"] for item in status.values()))

    def test_quadra_add_bytes_preserves_single_arg_add_file_path(self):
        with helpers.test_rom():
            with mock.patch.object(quadra.RomStore, "add_file", wraps=self.store.add_file) as spy:
                res = self.store.add_bytes(helpers.TEST_ROM)
                self.assertEqual(spy.call_count, 1)
                self.assertEqual(len(spy.call_args.args), 1)
            self.assertEqual(res["kind"], roms.QUADRA_KIND)
            self.assertTrue(res["added"])
            self.assertTrue(self.store.available(roms.QUADRA_KIND))
            self.assertEqual(len(self.store.list()), 1)

    def test_pc_radeon_is_separate_from_mac_fcode(self):
        kind = roms.RADEON_PC_KIND
        data = helpers.pc_radeon_rom()
        slot = next(item for item in self.store.catalog_status() if item["kind"] == kind)
        self.assertTrue(slot["copyright_required"] and slot["downloadable"])
        self.assertEqual(slot["family"], roms.WINPC)
        self.assertEqual(roms.ROM_SPECS[kind]["size_bytes"], len(data))
        with self.assertRaises(roms.RomError):
            self.store.add_bytes(data, roms.RADEON_7000_KIND)
        with self.assertRaises(roms.RomError):
            self.store.add_bytes(_synthetic_ati_rom(), kind)
        self.store.add_bytes(_synthetic_ati_rom(), roms.RADEON_7000_KIND)
        self.store.add_bytes(data, kind)
        self.assertEqual(self.store.find(kind).read_bytes(), data)
        self.assertEqual({r["kind"] for r in self.store.list()}, {kind, roms.RADEON_7000_KIND})
        self.store.find(kind).write_bytes(data[:-1])
        self.assertFalse(self.store.available(kind))
        self.assertTrue(self.store.available(roms.RADEON_7000_KIND))
        with mock.patch.object(roms, "RADEON_PC_SHA256", hashlib.sha256(data).hexdigest()):
            self.assertEqual(self.store.add_bytes(data)["kind"], kind)
            self.assertEqual(self.store.import_file(self.store.find(kind))["kind"], kind)

    def test_pc_radeon_requires_complete_x86_image(self):
        for off in (0, 2, 0x18, 0x40, 0x44, 0x46, 0x4a, 0x4f, 0x50, 0x54, 0x55, -1):
            data = bytearray(helpers.pc_radeon_rom())
            data[off] ^= {0x4a: 8, 0x55: 0x80}.get(off, 2)
            if off != -1:
                data[-1] = -sum(data[:-1]) & 255
            with self.subTest(off=off), self.assertRaises(roms.RomError):
                self.store.add_bytes(bytes(data), roms.RADEON_PC_KIND)

    def test_ati_pci_validation_and_import(self):
        ati_bytes = _synthetic_ati_rom(0x1002)
        res = self.store.add_bytes(ati_bytes, kind=roms.RADEON_9800_KIND)
        self.assertEqual(res["kind"], roms.RADEON_9800_KIND)
        self.assertTrue(res["added"])
        self.assertTrue(self.store.available(roms.RADEON_9800_KIND))
        self.assertIsNotNone(self.store.find(roms.RADEON_9800_KIND))

        bad_pci = _synthetic_ati_rom(0x10DE)  # NVIDIA vendor ID rejected
        with self.assertRaises(roms.RomError):
            self.store.add_bytes(bad_pci, kind=roms.RADEON_7000_KIND)

        # Known ATI SHA-256 auto-detect without explicit kind
        fake_7000 = b"fake-radeon-7000-" + bytes(131_072 - 17)
        sha_7000 = hashlib.sha256(fake_7000).hexdigest()
        src = self.root / "r7000.rom"
        src.write_bytes(fake_7000)
        with mock.patch.dict(roms.KNOWN_ATI_SHA256, {sha_7000: (roms.RADEON_7000_KIND, "ATI 7000 Test")}):
            imported = self.store.import_file(src)
        self.assertEqual(imported["kind"], roms.RADEON_7000_KIND)
        self.assertEqual(imported["label"], "ATI 7000 Test")
        self.assertTrue(self.store.available(roms.RADEON_7000_KIND))

    def test_pippin_rom_validation_and_sha1_labels(self):
        with self.assertRaises(roms.RomError):
            self.store.add_bytes(b"too-short", kind=roms.PIPPIN_KIND)

        pippin_data = b"PippinDummyROM!!" * (roms.PIPPIN_ROM_BYTES // 16)
        sha1 = hashlib.sha1(pippin_data).hexdigest()
        with mock.patch.dict(roms.KNOWN_PIPPIN_SHA1, {sha1: "Pippin Kinka 1.3 Test (4 MB)"}):
            res = self.store.add_bytes(pippin_data, kind=roms.PIPPIN_KIND)
        self.assertEqual(res["kind"], roms.PIPPIN_KIND)
        self.assertEqual(res["label"], "Pippin Kinka 1.3 Test (4 MB)")
        self.assertEqual(res["size_bytes"], roms.PIPPIN_ROM_BYTES)
        self.assertTrue(self.store.available(roms.PIPPIN_KIND))

    def test_env_url_override_requires_https(self):
        with mock.patch.dict(os.environ, {"RETROBOOT_G5_RADEON9800_ROM_URL": "http://insecure.example/rom"}):
            with self.assertRaises(roms.RomError):
                roms.resolved_download_urls(roms.RADEON_9800_KIND)
        with mock.patch.dict(os.environ, {"RETROBOOT_PIPPIN_ROM_URL": "https://mirror.example/pippin.rom"}):
            self.assertEqual(roms.resolved_download_urls(roms.PIPPIN_KIND), ("https://mirror.example/pippin.rom",))
        with mock.patch.dict(os.environ, {"RETROBOOT_QUADRA_ROM_URL": "http://insecure.example/q800.rom"}):
            with self.assertRaises(roms.RomError):
                roms.resolved_download_urls(roms.QUADRA_KIND)
        with mock.patch.dict(os.environ, {"RETROBOOT_QUADRA_ROM_URL": "https://mirror.example/q800.rom"}):
            self.assertEqual(roms.resolved_download_urls(roms.QUADRA_KIND), ("https://mirror.example/q800.rom",))
        with mock.patch.dict(os.environ, {"RETROBOOT_MAC_CLASSIC_ROM_URL": "https://mirror.example/classic.rom"}):
            self.assertEqual(roms.resolved_download_urls(roms.MAC_CLASSIC_KIND), ("https://mirror.example/classic.rom",))
        with mock.patch.dict(os.environ, {"RETROBOOT_PMAC_7500_ROM_URL": "http://insecure.example/7500.rom"}):
            with self.assertRaises(roms.RomError):
                roms.resolved_download_urls(roms.PMAC_7500_KIND)

    def test_system_1_to_9_rom_validation_and_autodetect(self):
        for kind in roms.SYSTEM_ROM_KINDS:
            spec = roms.ROM_SPECS[kind]
            payload = (f"retroboot-{kind}-".encode() * (spec["size_bytes"] // 8 + 1))[:spec["size_bytes"]]
            sha = hashlib.sha256(payload).hexdigest()
            with mock.patch.dict(roms.KNOWN_SYSTEM_ROM_SHA256, {sha: (kind, spec["label"])}):
                res = self.store.add_bytes(payload)
                self.assertEqual(res["kind"], kind)
                self.assertEqual(res["family"], spec["family"])
                self.assertTrue(self.store.available(kind))
                self.assertEqual(self.store.find(kind), self.store._slot_path(kind))
                # Ensure 4 MB Old World PPC ROMs are never misidentified as Pippin.
                if spec["size_bytes"] == roms.PIPPIN_ROM_BYTES:
                    with self.assertRaises(roms.RomError):
                        roms.validate_pippin_rom_bytes(payload)
            self.store.remove_kind(kind)

        # Wrong size rejected
        with self.assertRaises(roms.RomError):
            self.store.add_bytes(b"too-short", kind=roms.MAC_128K_KIND)

        # Known 512K ROM rejected if explicitly uploaded to 128K slot (both are 64 KB)
        rom512 = b"\x55" * roms.MAC_512K_ROM_BYTES
        sha512 = hashlib.sha256(rom512).hexdigest()
        with mock.patch.dict(roms.KNOWN_SYSTEM_ROM_SHA256, {sha512: (roms.MAC_512K_KIND, "Mac 512K")}):
            with self.assertRaises(roms.RomError):
                self.store.add_bytes(rom512, kind=roms.MAC_128K_KIND)


class RomDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_download_verifies_copyright_redirect_size_and_sha256(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        import ssl
        import subprocess

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        store = roms.RomManager(root / "roms")

        payload = _synthetic_ati_rom(0x1002, size=4096)
        sha256 = hashlib.sha256(payload).hexdigest()

        with self.assertRaises(roms.RomError):
            await store.download(roms.RADEON_9800_KIND, copyright_accepted=False)

        async def handle_rom(req):
            return web.Response(body=payload, content_type="application/octet-stream")

        async def handle_good_redirect(req):
            raise web.HTTPFound("/rom-final.rom")

        async def handle_bad_redirect(req):
            raise web.HTTPFound("http://downgraded.example/rom")

        app = web.Application()
        app.router.add_get("/redir", handle_good_redirect)
        app.router.add_get("/bad-redir", handle_bad_redirect)
        app.router.add_get("/rom-final.rom", handle_rom)

        cert = root / "cert.pem"
        key = root / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "1",
                "-subj", "/CN=127.0.0.1",
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        srv_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ssl.load_cert_chain(str(cert), str(key))

        server = TestServer(app)
        await server.start_server(ssl=srv_ssl)
        self.addCleanup(server.close)

        base = f"https://127.0.0.1:{server.port}"
        updates: list[tuple[float, str]] = []
        res = await store.download(
            roms.RADEON_9800_KIND,
            copyright_accepted=True,
            progress=lambda f, m: updates.append((f, m)),
            urls=(f"{base}/redir",),
            expected_sha256=sha256,
            expected_bytes=len(payload),
            verify_tls=False,
        )
        self.assertTrue(res["added"])
        self.assertEqual(res["sha256"], sha256)
        self.assertEqual(updates[-1][0], 1.0)

        with self.assertRaisesRegex(roms.RomError, "copyright"):
            await store.download(roms.RADEON_PC_KIND, copyright_accepted=False)
        mac_payload = payload
        payload = helpers.pc_radeon_rom()
        try:
            kwargs = dict(copyright_accepted=True, urls=(f"{base}/redir",), verify_tls=False)
            with self.assertRaisesRegex(roms.RomError, "SHA-256"):
                await store.download(roms.RADEON_PC_KIND, **kwargs)
            self.assertFalse(store.available(roms.RADEON_PC_KIND))
            await store.download(roms.RADEON_PC_KIND, **kwargs,
                                 expected_sha256=hashlib.sha256(payload).hexdigest())
            self.assertEqual(store.find(roms.RADEON_PC_KIND).read_bytes(), payload)
        finally:
            payload = mac_payload
        store.remove_kind(roms.RADEON_9800_KIND)
        with self.assertRaises(roms.RomError):
            await store.download(
                roms.RADEON_9800_KIND,
                copyright_accepted=True,
                urls=(f"{base}/bad-redir",),
                expected_sha256=sha256,
                expected_bytes=len(payload),
                verify_tls=False,
            )

        with self.assertRaises(roms.RomError):
            await store.download(
                roms.RADEON_9800_KIND,
                copyright_accepted=True,
                urls=(f"{base}/rom-final.rom",),
                expected_sha256="0" * 64,
                expected_bytes=len(payload),
                verify_tls=False,
            )

    async def test_quadra_download_stores_at_romstore_path_and_verifies(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        import ssl
        import stat
        import subprocess

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        store = roms.RomManager(root / "roms")

        async def handle_q800(req):
            return web.Response(body=helpers.TEST_ROM, content_type="application/octet-stream")

        app = web.Application()
        app.router.add_get("/quadra-800-v1.rom", handle_q800)

        cert = root / "cert.pem"
        key = root / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "1",
                "-subj", "/CN=127.0.0.1",
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        srv_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ssl.load_cert_chain(str(cert), str(key))

        server = TestServer(app)
        await server.start_server(ssl=srv_ssl)
        self.addCleanup(server.close)

        url = f"https://127.0.0.1:{server.port}/quadra-800-v1.rom"
        with helpers.test_rom():
            with self.assertRaises(roms.RomError):
                await store.download(roms.QUADRA_KIND, copyright_accepted=False, urls=(url,), verify_tls=False)

            res = await store.download(
                roms.QUADRA_KIND,
                copyright_accepted=True,
                urls=(url,),
                verify_tls=False,
            )
            self.assertTrue(res["added"])
            self.assertEqual(res["kind"], roms.QUADRA_KIND)
            self.assertEqual(res["family"], roms.QUADRA800)
            self.assertEqual(res["sha256"], helpers.TEST_ROM_SHA256)

            expected_path = store.path(helpers.TEST_ROM_SHA256)
            self.assertEqual(store._slot_path(roms.QUADRA_KIND), expected_path)
            self.assertEqual(Path(res["path"]), expected_path)
            self.assertEqual(stat.S_IMODE(expected_path.stat().st_mode), 0o600)
            self.assertEqual(quadra.RomStore(store.root).find(roms.QUADRA800), expected_path)
            self.assertEqual(len(store.list()), 1)
            cat = {c["kind"]: c for c in store.catalog_status()}
            self.assertTrue(cat[roms.QUADRA_KIND]["present"])
            self.assertTrue(cat[roms.QUADRA_KIND]["downloadable"])
            self.assertTrue(cat[roms.QUADRA_KIND]["copyright_required"])

            res2 = await store.download(
                roms.QUADRA_KIND,
                copyright_accepted=True,
                urls=(url,),
                verify_tls=False,
            )
            self.assertFalse(res2["added"])

    async def test_compact_and_oldworld_roms_download_and_verify(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        import ssl
        import stat
        import subprocess

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        store = roms.RomManager(root / "roms")

        classic_payload = b"MacClassicTestROM" + bytes(roms.MAC_CLASSIC_ROM_BYTES - 17)
        classic_sha = hashlib.sha256(classic_payload).hexdigest()
        pmac_payload = b"Pmac7500TestROM!" + bytes(roms.PMAC_7500_ROM_BYTES - 16)
        pmac_sha = hashlib.sha256(pmac_payload).hexdigest()

        async def handle_classic(req):
            return web.Response(body=classic_payload, content_type="application/octet-stream")

        async def handle_pmac(req):
            return web.Response(body=pmac_payload, content_type="application/octet-stream")

        app = web.Application()
        app.router.add_get("/mac-classic-v1.rom", handle_classic)
        app.router.add_get("/pmac-7500-v2.rom", handle_pmac)

        cert = root / "cert.pem"
        key = root / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "1",
                "-subj", "/CN=127.0.0.1",
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        srv_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ssl.load_cert_chain(str(cert), str(key))

        server = TestServer(app)
        await server.start_server(ssl=srv_ssl)
        self.addCleanup(server.close)

        base = f"https://127.0.0.1:{server.port}"
        res_c = await store.download(
            roms.MAC_CLASSIC_KIND,
            copyright_accepted=True,
            urls=(f"{base}/mac-classic-v1.rom",),
            expected_sha256=classic_sha,
            expected_bytes=len(classic_payload),
            verify_tls=False,
        )
        self.assertTrue(res_c["added"])
        self.assertEqual(res_c["kind"], roms.MAC_CLASSIC_KIND)
        self.assertEqual(stat.S_IMODE(Path(res_c["path"]).stat().st_mode), 0o600)

        res_p = await store.download(
            roms.PMAC_7500_KIND,
            copyright_accepted=True,
            urls=(f"{base}/pmac-7500-v2.rom",),
            expected_sha256=pmac_sha,
            expected_bytes=len(pmac_payload),
            verify_tls=False,
        )
        self.assertTrue(res_p["added"])
        self.assertEqual(res_p["kind"], roms.PMAC_7500_KIND)
        self.assertEqual(stat.S_IMODE(Path(res_p["path"]).stat().st_mode), 0o600)
        self.assertEqual({x["kind"] for x in store.list()}, {roms.MAC_CLASSIC_KIND, roms.PMAC_7500_KIND})


if __name__ == "__main__":
    unittest.main()
