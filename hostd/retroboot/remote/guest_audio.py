"""Read QEMU guest playback over its private local RFB audio extension.

The launcher supplies a Unix socket in the machine's private runtime directory.
Only hostd connects. The browser gets PCM, never the RFB transport. This client
shares the session and sends no framebuffer requests, input or clipboard data.
"""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
import struct
from typing import AsyncIterator


_RFB = b"RFB 003.008\n"
_AUDIO_ENCODING = -259
_RATE = 44100
_CHANNELS = 2
_MAX_NAME = 4096
_MAX_PCM = 64 * 1024
_HANDSHAKE_TIMEOUT = 3.0
_PACKET_TIMEOUT = 2.0


async def _negotiate(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    if await reader.readexactly(12) != _RFB:
        raise ConnectionError("Expected RFB 3.8")
    writer.write(_RFB)
    await writer.drain()
    count = (await reader.readexactly(1))[0]
    # The private socket uses RFB None security. Never send credentials or
    # fall back to another transport when the endpoint requires authentication.
    if not 1 <= count <= 32 or 1 not in await reader.readexactly(count):
        raise ConnectionError("Unsupported guest audio security types")
    writer.write(b"\x01")
    await writer.drain()
    if await reader.readexactly(4) != bytes(4):
        raise ConnectionError("Guest audio connection refused")
    writer.write(b"\x01")  # ClientInit: shared
    await writer.drain()
    header = await reader.readexactly(24)
    name_size = struct.unpack_from(">I", header, 20)[0]
    if name_size > _MAX_NAME:
        raise ConnectionError("Guest audio server name too long")
    await reader.readexactly(name_size)

    # QEMU acknowledges the audio pseudo-encoding with one empty rectangle.
    writer.write(struct.pack(">BBHi", 2, 0, 1, _AUDIO_ENCODING))
    await writer.drain()
    kind, count, encoding = struct.unpack(">BxH8xi", await reader.readexactly(16))
    if (kind, count, encoding) != (0, 1, _AUDIO_ENCODING):
        raise ConnectionError("Guest did not acknowledge RFB audio")
    writer.write(struct.pack(">BBHBBI", 255, 1, 2, 3, _CHANNELS, _RATE))  # S16LE
    writer.write(struct.pack(">BBH", 255, 1, 0))  # Enable capture
    await writer.drain()


async def _packet(reader: asyncio.StreamReader) -> bytes:
    subtype, command = struct.unpack(">BH", await reader.readexactly(3))
    if subtype != 1 or command not in (0, 1, 2):
        raise ConnectionError("Unexpected QEMU audio message")
    if command != 2:  # End and begin refer to playback, not the connection.
        return b""
    length = struct.unpack(">I", await reader.readexactly(4))[0]
    if not 0 < length <= _MAX_PCM or length % (2 * _CHANNELS):
        raise ConnectionError("Invalid guest PCM packet length")
    return await reader.readexactly(length)


async def guest_audio(path: Path) -> AsyncIterator[tuple[int, int, bytes]]:
    """Yield (sample rate, channels, signed little-endian 16-bit PCM).

    One connection only. Clean EOF ends the iterator. A timeout, transport
    error or malformed response lets the caller decide whether to reconnect.
    """
    reader, writer = await asyncio.wait_for(
        asyncio.open_unix_connection(path, limit=_MAX_PCM), _HANDSHAKE_TIMEOUT)
    enabled = False
    try:
        await asyncio.wait_for(_negotiate(reader, writer), _HANDSHAKE_TIMEOUT)
        enabled = True
        while True:
            # QEMU sends no keepalives during silence. Only time out partial
            # messages. EOF or viewer cancellation still ends an idle stream.
            kind = await reader.read(1)
            if not kind:
                return
            if kind != b"\xff":
                raise ConnectionError("Unexpected RFB message on guest audio socket")
            pcm = await asyncio.wait_for(_packet(reader), _PACKET_TIMEOUT)
            if pcm:
                yield _RATE, _CHANNELS, pcm
    except asyncio.IncompleteReadError as exc:
        raise ConnectionError("Truncated guest audio response") from exc
    finally:
        if enabled and not writer.is_closing():
            with contextlib.suppress(OSError):
                writer.write(struct.pack(">BBH", 255, 1, 1))  # Disable capture
        writer.close()
        with contextlib.suppress(OSError, asyncio.TimeoutError):
            await asyncio.wait_for(writer.wait_closed(), 0.2)
