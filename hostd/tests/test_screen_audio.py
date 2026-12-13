"""Paired browser audio uses a local guest-only source, never a host recording device."""
import asyncio
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from retroboot.launcher import guest_audio_args
from retroboot.remote.hub import RemoteScreen, Viewer, add_guest_audio


class ScreenAudio(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name)
        self.path = p / "guest-audio.sock"
        self.settings = {"audio.enabled": True, "remote.screen": "view"}
        self.app = SimpleNamespace(
            cfg=SimpleNamespace(), settings=SimpleNamespace(applied=self.settings),
            paths=SimpleNamespace(remote_sock=p / "remote.sock", guest_audio_sock=self.path),
            _is_audio_muted=lambda: False,
        )
        self.hub = RemoteScreen(self.app)
        self.addAsyncCleanup(self.hub.close)
        self.viewer = self.join()

    def join(self):
        viewer = Viewer(AsyncMock(), None, {"id": "test"}, {}, False, "view")
        self.hub.viewers[viewer.id] = viewer
        return viewer

    async def test_local_only_and_capability_probe(self):
        spec = {"argv": ["qemu", "-audiodev", "alsa,id=snd0"], "sockets": [],
                "qmp_events": str(self.path.with_name("qmp-events.sock"))}
        add_guest_audio(spec, self.path, self.settings)
        self.assertEqual(spec["sockets"], [str(self.path)])
        proc = SimpleNamespace(returncode=1, communicate=AsyncMock(return_value=(b"", None)))
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)) as spawn:
            self.assertEqual(await guest_audio_args(spec, {}, {"user": 999}), [])
            proc.communicate.return_value = (b"  audiodev=<str>\n", None)
            self.assertEqual(await guest_audio_args(spec, {}, {"user": 999}),
                             ["-vnc", f"unix:{self.path},audiodev=snd0"])
            self.assertEqual(spawn.call_args.kwargs["user"], 999)
            self.assertEqual(spawn.call_args.kwargs["umask"], 7)

    async def test_no_listener_without_audio_or_remote_access(self):
        audio = ["-audiodev", "none,id=snd0"]
        for args, settings, path in [
            (audio, {"remote.screen": "off"}, self.path), (audio, {"audio.enabled": False}, self.path),
            ([], {}, self.path), (audio + ["-vnc", "none"], {}, self.path),
            (audio, {}, Path("relative")), (audio, {}, Path("/tmp/unsafe,option")),
        ]:
            spec = {"argv": ["qemu"] + args, "sockets": []}
            add_guest_audio(spec, path, settings)
            self.assertNotIn("guest_audio", spec)
            self.assertEqual(spec["sockets"], [])

    async def test_unavailable_and_world_writable(self):
        v = self.viewer
        await self.hub.on_message(v, {"t": "audio", "on": True})
        self.assertFalse(v.audio_on)
        v.ws.send_json.assert_awaited_with({"t": "audio", "available": False, "on": False})
        self.assertIsNone(self.hub._audio_task)
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(self.path))
            self.path.chmod(0o777)
            self.assertFalse(self.hub._audio_available())
            self.path.chmod(0o770)
            self.assertTrue(self.hub._audio_available())

    async def test_shared_stream_mute_privacy_and_cancel(self):
        v, other = self.viewer, self.join()
        started, stopped = asyncio.Event(), asyncio.Event()

        async def source():
            started.set()
            try:
                await asyncio.Event().wait()
                yield 44100, 2, b""
            finally:
                stopped.set()

        self.hub.audio_provider = source
        await self.hub.on_message(v, {"t": "audio", "on": True})
        task = self.hub._audio_task
        await asyncio.wait_for(started.wait(), 1)
        await self.hub.on_message(other, {"t": "audio", "on": True})
        self.assertIs(task, self.hub._audio_task)
        for _ in range(3):
            self.hub._broadcast_audio(44100, 2, bytes(100))
        self.app._is_audio_muted = lambda: True
        self.hub._broadcast_audio(44100, 2, bytes(100))
        self.app._is_audio_muted = lambda: False
        self.app.is_pairing_visible = lambda: True
        self.hub._broadcast_audio(44100, 2, bytes(100))
        await asyncio.gather(v._tail, other._tail)
        for viewer in [v, other]:
            self.assertEqual(viewer.ws.send_bytes.await_count, 3)
            await self.hub.on_message(viewer, {"t": "audio", "on": False})
        await asyncio.wait_for(stopped.wait(), 1)
        self.assertIsNone(self.hub._audio_task)
