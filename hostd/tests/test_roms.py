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
            {roms.QUADRA_KIND, roms.RADEON_9800_KIND, roms.RADEON_7000_KIND, roms.PIPPIN_KIND},
        )
        self.assertFalse(status[roms.QUADRA_KIND]["downloadable"])
        self.assertTrue(status[roms.RADEON_9800_KIND]["downloadable"])
        self.assertTrue(status[roms.PIPPIN_KIND]["copyright_required"])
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


if __name__ == "__main__":
    unittest.main()
