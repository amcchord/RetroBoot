"""Audio-only RFB transport tests using a local stub server, no guest assets."""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from retroboot.remote import guest_audio as audio


def packet(data: bytes) -> bytes:
    return b"\xff\x01\x00\x02" + struct.pack(">I", len(data)) + data


class GuestAudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "a"
        self.clients = asyncio.Queue()
        self.server = await asyncio.start_unix_server(
            lambda r, w: self.clients.put_nowait((r, w)), self.path)
        self.stream = None
        self.first = None
        self.writer = None

    async def _connect(self):
        self.stream = audio.guest_audio(self.path)
        self.first = asyncio.create_task(anext(self.stream))
        self.reader, self.writer = await asyncio.wait_for(self.clients.get(), 1)

    async def _read(self, expected: bytes):
        data = await asyncio.wait_for(self.reader.readexactly(len(expected)), 1)
        self.assertEqual(data, expected)

    async def _security(self):
        await self._connect()
        self.writer.write(b"RFB 003.008\n")
        await self._read(b"RFB 003.008\n")
        self.writer.write(b"\x02\x02\x01")
        await self._read(b"\x01")  # None, no credentials
        self.writer.write(b"\0" * 4)
        await self._read(b"\x01")  # shared, preserve other connections

    async def _encoding(self):
        await self._security()
        self.writer.write(struct.pack(">HH16xI", 800, 600, 4) + b"QEMU")
        await self._read(b"\x02\x00\x00\x01\xff\xff\xfe\xfd")

    async def _handshake(self):
        await self._encoding()
        self.writer.write(struct.pack(">BBHHHHHi", 0, 0, 1, 0, 0, 800, 600, -259))
        await self._read(b"\xff\x01\x00\x02\x03\x02\x00\x00\xac\x44")
        await self._read(b"\xff\x01\x00\x00")

    async def asyncTearDown(self):
        self.server.close()
        if self.first is not None:
            if not self.first.done():
                self.first.cancel()
            with contextlib.suppress(asyncio.CancelledError, ConnectionError, asyncio.TimeoutError, StopAsyncIteration):
                await self.first
            await self.stream.aclose()
        if self.writer is not None:
            self.writer.close()
            with contextlib.suppress(ConnectionError):
                await self.writer.wait_closed()
        await self.server.wait_closed()

    async def test_fragmented_playback_stops_and_resumes_without_video_or_input(self):
        await self._handshake()
        pcm = b"\x88\xff\x23\x01" * 200
        data = b"\xff\x01\x00\x01" + packet(pcm)
        for part in (data[:2], data[2:9], data[9:37], data[37:]):
            self.writer.write(part)
            await asyncio.sleep(0)
        self.assertEqual(await asyncio.wait_for(self.first, 1), (44100, 2, pcm))
        self.writer.write(b"\xff\x01\x00\x00\xff\x01\x00\x01" + packet(pcm[:4]))
        self.assertEqual(await asyncio.wait_for(anext(self.stream), 1), (44100, 2, pcm[:4]))
        await self.stream.aclose()
        await self._read(b"\xff\x01\x00\x01")  # disable capture
        self.assertEqual(await asyncio.wait_for(self.reader.read(1), 1), b"")

    async def test_silent_desktop_can_resume_playback_minutes_later(self):
        await self._handshake()
        pcm = b"\x03\x00\x05\x00"
        self.writer.write(packet(pcm))
        await asyncio.wait_for(self.first, 1)
        resumed = asyncio.create_task(anext(self.stream))
        await asyncio.sleep(0)  # Begin waiting for the next message.
        # Advance the event loop clock without making the test wait two minutes.
        loop = asyncio.get_running_loop()
        clock = loop.time
        with (
            mock.patch.object(loop, "slow_callback_duration", 180),
            mock.patch.object(loop, "time", side_effect=lambda: clock() + 120),
        ):
            await asyncio.sleep(0.01)
            self.writer.write(packet(pcm))
            self.assertEqual(await asyncio.wait_for(resumed, 1), (44100, 2, pcm))
        self.assertTrue(self.clients.empty())

    async def test_clean_eof_stops_without_reconnecting(self):
        await self._handshake()
        self.writer.write_eof()
        with self.assertRaises(StopAsyncIteration):
            await asyncio.wait_for(self.first, 1)
        self.assertTrue(self.clients.empty())

    async def test_cancel_during_silence_disconnects(self):
        await self._handshake()
        await asyncio.sleep(0.01)
        self.first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(self.first, 0.5)
        await self._read(b"\xff\x01\x00\x01")
        self.assertEqual(await asyncio.wait_for(self.reader.read(1), 1), b"")

    async def test_unsupported_version(self):
        await self._connect()
        self.writer.write(b"RFB 003.003\n")
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(self.first, 1)

    async def test_does_not_try_vnc_password(self):
        await self._connect()
        self.writer.write(b"RFB 003.008\n\x01\x02")
        await self._read(b"RFB 003.008\n")
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(self.first, 1)
        self.assertEqual(await self.reader.read(1), b"")

    async def test_oversized_server_name_rejected_before_body(self):
        await self._security()
        self.writer.write(struct.pack(">HH16xI", 800, 600, 0xffffffff))
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(self.first, 1)

    async def test_requires_exact_encoding_acknowledgement(self):
        await self._encoding()
        self.writer.write(struct.pack(">BBHHHHHi", 0, 0, 1, 0, 0, 640, 480, 0))
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(self.first, 1)

    async def test_rejects_unsafe_sizes_and_non_audio_messages(self):
        for data in (b"\x00", b"\xff\x02\x00\x02", b"\xff\x01\x12\x34",
                     packet(b""), packet(b"\x00\x01"), b"\xff\x01\x00\x02\xff\xff\xff\xff"):
            with self.subTest(data=data):
                await self._handshake()
                self.writer.write(data)
                with self.assertRaises(ConnectionError):
                    await asyncio.wait_for(self.first, 1)
                self.writer.close()
                await self.writer.wait_closed()

    async def test_truncated_pcm_is_not_forwarded(self):
        await self._handshake()
        self.writer.write(packet(b"\0" * 16)[:-1])
        self.writer.write_eof()
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(self.first, 1)

    async def test_silent_handshake_times_out(self):
        with mock.patch.object(audio, "_HANDSHAKE_TIMEOUT", 0.1):
            await self._connect()
            with self.assertRaises(asyncio.TimeoutError):
                await self.first
        self.assertEqual(await asyncio.wait_for(self.reader.read(1), 1), b"")

    async def test_stalled_packet_times_out(self):
        with mock.patch.object(audio, "_PACKET_TIMEOUT", 0.1):
            await self._handshake()
            self.writer.write(packet(b"\0" * 16)[:-1])
            with self.assertRaises(asyncio.TimeoutError):
                await self.first
        await self._read(b"\xff\x01\x00\x01")
        self.assertEqual(await asyncio.wait_for(self.reader.read(1), 1), b"")
