"""Tests for Pippin Archive.org catalog and streaming BIN/CUE/ZIP -> ISO extractor."""
from __future__ import annotations

import hashlib
import io
import json
import os
import ssl
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from retroboot import pippin_catalog
from retroboot.pippin_catalog import (
    PippinCatalog,
    PippinCatalogError,
    convert_raw_bin_to_iso,
    extract_zip_to_iso,
    is_safe_archive_name,
    merge_and_sort,
    parse_archive_files,
)


def _make_raw_2352_sector(payload_2048: bytes, mode: int = 1) -> bytes:
    assert len(payload_2048) == 2048
    sec = bytearray(2352)
    sec[0:12] = b"\x00" + b"\xff" * 10 + b"\x00"
    sec[12:15] = b"\x00\x02\x00"
    sec[15] = mode
    if mode == 1:
        sec[16:16 + 2048] = payload_2048
    else:
        sec[24:24 + 2048] = payload_2048
    return bytes(sec)


class PippinCatalogUnitTests(unittest.TestCase):
    def test_redump_dedup_and_featured_sorting(self):
        redump_json = json.dumps({
            "result": [
                {
                    "name": "Super Marathon (USA).zip",
                    "source": "original",
                    "format": "ZIP",
                    "size": "12345678",
                    "sha1": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                }
            ]
        })
        non_redump_json = json.dumps({
            "result": [
                {
                    "name": "Super Marathon (USA) [Alt].zip",
                    "source": "original",
                    "format": "ZIP",
                    "size": "12345000",
                    "sha1": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                },
                {
                    "name": "Pippin Demo Disc (Japan).zip",
                    "source": "original",
                    "format": "ZIP",
                    "size": "6543210",
                    "sha1": "cccccccccccccccccccccccccccccccccccccccc",
                },
            ]
        })
        r_list = parse_archive_files(redump_json, "redump.pippin", "Redump")
        nr_list = parse_archive_files(non_redump_json, "pippin-non-redump", "Non-Redump")
        merged = merge_and_sort([r_list, nr_list])
        titles = [e["title"] for e in merged]
        # Redump duplicate suppresses non-Redump copy of Super Marathon
        self.assertEqual(titles.count("Super Marathon"), 1)
        self.assertEqual(merged[0]["collection"], "redump.pippin")
        self.assertTrue(merged[0]["featured"])
        self.assertIn("Pippin Demo Disc", titles)

    def test_env_url_override_and_unsafe_paths(self):
        with mock.patch.dict(os.environ, {"RETROBOOT_PIPPIN_GAMES_URL": "https://mirror.example/files.xml"}):
            feeds = pippin_catalog.resolved_feed_urls()
            self.assertEqual(feeds[0][0], "https://mirror.example/files.xml")
        self.assertFalse(is_safe_archive_name("../escape.iso"))
        self.assertFalse(is_safe_archive_name("/etc/passwd"))
        self.assertTrue(is_safe_archive_name("Game (Track 1).bin"))

    def test_streaming_extract_zip_cue_bin_mode1_and_raw_convert(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sec0 = b"APPLE_PIPPIN_ISO_" + bytes(2048 - 17)
            sec1 = b"SECOND_SECTOR____" + bytes(2048 - 17)
            raw_bin = _make_raw_2352_sector(sec0, mode=1) + _make_raw_2352_sector(sec1, mode=1)

            zpath = root / "game.zip"
            with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("Game (USA).cue", 'FILE "Game (USA) (Track 1).bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
                zf.writestr("Game (USA) (Track 1).bin", raw_bin)

            dest_iso = root / "out" / "Game (Pippin).iso"
            updates: list[tuple[int, int]] = []
            extract_zip_to_iso(zpath, dest_iso, progress=lambda d, t: updates.append((d, t)))
            self.assertEqual(dest_iso.read_bytes(), sec0 + sec1)
            self.assertTrue(updates)

            # Direct .cue + .bin conversion
            cue_file = root / "direct.cue"
            bin_file = root / "direct_track1.bin"
            bin_file.write_bytes(_make_raw_2352_sector(sec0, mode=2) + _make_raw_2352_sector(sec1, mode=2))
            cue_file.write_text('FILE "direct_track1.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n')
            dest2 = root / "out" / "Direct (Pippin).iso"
            convert_raw_bin_to_iso(cue_file, dest2)
            self.assertEqual(dest2.read_bytes(), sec0 + sec1)

            # Reject path traversal inside ZIP
            bad_zip = root / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../evil.iso", sec0)
            with self.assertRaises(PippinCatalogError):
                extract_zip_to_iso(bad_zip, root / "evil.iso")


class PippinCatalogDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_resumable_range_download_sha1_and_usb_scan(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        games_dir = root / "pippin-games"
        dl_dir = root / "downloads"
        cat = PippinCatalog(games_dir, dl_dir)
        cat.verify_tls = False

        sec0 = b"PIPPIN_DISC_HDR__" + bytes(2048 - 17)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Disc.iso", sec0 * 4)
        zip_bytes = buf.getvalue()
        zip_sha1 = hashlib.sha1(zip_bytes).hexdigest()

        range_headers: list[str | None] = []

        async def handle_zip(req):
            rng = req.headers.get("Range")
            range_headers.append(rng)
            if rng and rng.startswith("bytes="):
                start = int(rng.split("=", 1)[1].split("-", 1)[0])
                chunk = zip_bytes[start:]
                return web.Response(
                    status=206,
                    body=chunk,
                    headers={
                        "Content-Range": f"bytes {start}-{len(zip_bytes) - 1}/{len(zip_bytes)}",
                        "Content-Length": str(len(chunk)),
                    },
                )
            return web.Response(body=zip_bytes, headers={"Content-Length": str(len(zip_bytes))})

        app = web.Application()
        app.router.add_get("/game.zip", handle_zip)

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

        entry = {
            "id": "test-game",
            "title": "Test Game",
            "display_name": "Test Game (USA)",
            "file_name": "Test Game (USA).zip",
            "archive_bytes": len(zip_bytes),
            "sha1": zip_sha1,
            "download_url": f"https://127.0.0.1:{server.port}/game.zip",
        }
        # Seed a partial download to verify Range resume
        dl_dir.mkdir(parents=True, exist_ok=True)
        part_path = dl_dir / f"{zip_sha1}.zip.part"
        split = len(zip_bytes) // 2
        part_path.write_bytes(zip_bytes[:split])

        updates: list[tuple[float, str]] = []
        installed = await cat.download_and_extract(
            entry, copyright_accepted=True, progress=lambda f, m: updates.append((f, m))
        )
        self.assertEqual(range_headers[0], f"bytes={split}-")
        self.assertTrue(Path(installed["path"]).is_file())
        self.assertEqual(len(cat.list_installed()), 1)
        self.assertIsNotNone(cat.resolve_disc(installed["id"]))
        self.assertTrue(cat.delete_disc(installed["id"]))
        self.assertEqual(cat.list_installed(), [])

        # USB disc discovery + local import
        usb = root / "usb"
        usb.mkdir()
        (usb / "Local Game.iso").write_bytes(sec0 * 2)
        found_usb = cat.scan_usb_discs([{"path": str(usb), "label": "USB"}])
        self.assertEqual(len(found_usb), 1)
        imported = await cat.import_local_disc(Path(found_usb[0]["path"]))
        self.assertEqual(imported["title"], "Local Game")
        self.assertTrue(Path(imported["path"]).is_file())

    async def test_fetch_decompresses_gzip_catalog_responses(self):
        import gzip
        from aiohttp import web
        from aiohttp.test_utils import TestServer

        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        cat = PippinCatalog(root / "games", root / "dl")
        cat.verify_tls = False

        payload = json.dumps({
            "games": [{
                "id": "marathon-pippin",
                "title": "Super Marathon",
                "displayName": "Super Marathon (USA)",
                "archiveBytes": 12_345_678,
                "sha1": "a" * 40,
                "downloadURL": "https://archive.org/download/bandai-pippin-redump/Super%20Marathon%20(USA).zip",
            }]
        }).encode("utf-8")
        gz_payload = gzip.compress(payload)

        async def handle_gzip_catalog(req):
            return web.Response(
                body=gz_payload,
                headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
            )

        app = web.Application()
        app.router.add_get("/catalog.json", handle_gzip_catalog)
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

        with mock.patch.dict(os.environ, {"RETROBOOT_PIPPIN_GAMES_URL": f"https://127.0.0.1:{server.port}/catalog.json"}):
            entries = await cat.fetch(force=True)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["title"], "Super Marathon")

    def test_multitrack_cue_generates_cdda_and_reanchored_cue_and_cleans_up(self):
        sec0 = b"PIPPIN_DATA_0____" + bytes(2048 - 17)
        sec1 = b"PIPPIN_DATA_1____" + bytes(2048 - 17)
        track1_bin = _make_raw_2352_sector(sec0, mode=1) + _make_raw_2352_sector(sec1, mode=1)
        track2_audio = b"\x11\x22" * (2352 * 4 // 2)  # 4 frames (2352B each)
        track3_audio = b"\x33\x44" * (2352 * 3 // 2)  # 3 frames (2352B each)
        cue_text = (
            'FILE "Multi (Track 1).bin" BINARY\n'
            '  TRACK 01 MODE1/2352\n'
            '    INDEX 01 00:00:00\n'
            'FILE "Multi (Track 2).bin" BINARY\n'
            '  TRACK 02 AUDIO\n'
            '    INDEX 00 00:00:00\n'
            '    INDEX 01 00:01:00\n'
            'FILE "Multi (Track 3).bin" BINARY\n'
            '  TRACK 03 AUDIO\n'
            '    INDEX 01 00:00:00\n'
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            games_dir = root / "games"
            zpath = root / "multi.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("Multi.cue", cue_text)
                zf.writestr("Multi (Track 1).bin", track1_bin)
                zf.writestr("Multi (Track 2).bin", track2_audio)
                zf.writestr("Multi (Track 3).bin", track3_audio)

            dest_iso = games_dir / "Multi (Pippin).iso"
            extract_zip_to_iso(zpath, dest_iso)

            cdda = Path(str(dest_iso) + ".cdda")
            cue_out = Path(str(dest_iso) + ".cue")
            self.assertEqual(dest_iso.read_bytes(), sec0 + sec1)
            self.assertTrue(cdda.is_file())
            self.assertEqual(cdda.read_bytes(), track2_audio + track3_audio)
            cue_body = cue_out.read_text()
            self.assertIn('FILE "Multi (Pippin).iso" BINARY', cue_body)
            self.assertIn('FILE "Multi (Pippin).iso.cdda" BINARY', cue_body)
            self.assertIn("TRACK 02 AUDIO", cue_body)
            self.assertIn("TRACK 03 AUDIO", cue_body)
            # Track 2 is 4 frames; Track 3 starts at frame 4 -> 00:00:04
            self.assertIn("INDEX 01 00:00:04", cue_body)

            cat = PippinCatalog(games_dir, root / "dl")
            cat.delete_disc(dest_iso.name)
            self.assertFalse(dest_iso.exists())
            self.assertFalse(cdda.exists())
            self.assertFalse(cue_out.exists())


if __name__ == "__main__":
    unittest.main()
