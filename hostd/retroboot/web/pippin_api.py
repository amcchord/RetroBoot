"""Apple Pippin game library and launch REST endpoints."""
from __future__ import annotations

import asyncio
import secrets
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import web

from .. import pippin, roms
from ..machines import PIPPIN

if TYPE_CHECKING:  # pragma: no cover
    from .server import WebServer

MAX_PIPPIN_UPLOAD_BYTES = 800 * 1024 * 1024
PIPPIN_RESERVE_BYTES = 64 * 1024 * 1024
ALLOWED_UPLOAD_EXTS = {".iso", ".zip", ".bin", ".cue", ".img"}


def register(server: "WebServer", router: web.UrlDispatcher) -> None:
    api = PippinApi(server)
    router.add_get("/api/v1/pippin/games", api.games_list)
    router.add_get("/api/v1/pippin/catalog", api.games_list)
    router.add_post("/api/v1/pippin/games/download", api.games_download)
    router.add_post("/api/v1/pippin/games/upload", api.games_upload)
    router.add_post("/api/v1/pippin/games/import-usb", api.games_import_usb)
    router.add_delete("/api/v1/pippin/games/{id}", api.games_delete)
    router.add_post("/api/v1/pippin/games/{id}/play", api.games_play)
    router.add_post("/api/v1/pippin/play", api.play)


class PippinApi:
    """HTTP handlers for Archive.org Pippin games, local/USB imports, and Pippin launch."""

    def __init__(self, server: "WebServer"):
        self.server = server
        self.hostd = server.hostd

    async def games_list(self, request):
        h = self.hostd
        catalog = []
        catalog_error = None
        refresh = request.query.get("refresh") == "1"
        try:
            catalog = await h.pippin_catalog.list_catalog(refresh=refresh)
        except Exception as exc:
            catalog_error = str(exc)
        active_disc = h.settings.applied.get("pippin.active_disc")
        installed = await asyncio.to_thread(h.pippin_catalog.list_installed, active_disc)
        usb_discs = await asyncio.to_thread(h.pippin_catalog.scan_usb_discs, h._pippin_usb_drives())
        rom_slot = next((slot for slot in h.roms.catalog_status() if slot["kind"] == roms.PIPPIN_KIND), None)
        return web.json_response({
            "catalog": catalog,
            "catalog_error": catalog_error,
            "installed": installed,
            "usb_discs": usb_discs,
            "rom": rom_slot,
            "emulator_pippin": (h.platform.machine_unavailable(PIPPIN) is None) and pippin.package_capable(h.paths.qemu_package),
        })

    async def games_download(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin games can't be downloaded while the installer is running.")
        data = await self.server.body(request, required=True)
        ids = data.get("ids")
        if ids is None and isinstance(data.get("id"), str):
            ids = [data["id"]]
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i.strip() for i in ids):
            raise ApiError(422, "invalid", "Choose at least one Pippin game to download.",
                           {"ids": "Provide a non-empty list of game IDs."})
        copyright_accepted = bool(data.get("copyright_accepted"))
        if not copyright_accepted:
            raise ApiError(422, "copyright_required",
                           "Confirm copyright and ownership acceptance before downloading.")
        return self.server.jobres(self.server.begin(
            lambda: self.hostd.pippin_download_job(ids, copyright_accepted=True, origin="web")
        ))

    async def games_upload(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin games can't be uploaded while the installer is running.")
        length = request.content_length
        if length is None or not 1 <= length <= MAX_PIPPIN_UPLOAD_BYTES:
            raise ApiError(411 if length is None else 413, "bad_length",
                           "Send the disc file with a valid Content-Length.")
        raw_name = Path(request.query.get("filename") or request.query.get("name") or "pippin-disc.iso").name
        ext = Path(raw_name).suffix.lower() or ".iso"
        if ext not in ALLOWED_UPLOAD_EXTS:
            raise ApiError(415, "unsupported_media_type",
                           "Upload a Pippin .iso, .zip, or .bin disc image.")
        downloads = self.hostd.paths.downloads / "pippin"
        downloads.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(downloads).free < length + PIPPIN_RESERVE_BYTES:
            raise ApiError(507, "no_space", "There isn't enough free space for this disc image.")
        dest = downloads / f"upload-{secrets.token_hex(6)}{ext}"
        got = 0
        with open(dest, "xb") as out:
            async for chunk in request.content.iter_chunked(1024 * 1024):
                got += len(chunk)
                if got > length:
                    break
                out.write(chunk)
        if got != length:
            dest.unlink(missing_ok=True)
            raise ApiError(400, "incomplete", "The upload did not complete.")
        try:
            return self.server.jobres(self.server.begin(
                lambda: self.hostd.pippin_upload_job(dest, raw_name, origin="web")
            ))
        except ApiError:
            dest.unlink(missing_ok=True)
            raise

    async def games_import_usb(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin games can't be imported while the installer is running.")
        data = await self.server.body(request, required=True)
        source = data.get("path") or data.get("id")
        if not isinstance(source, str) or not source.strip():
            raise ApiError(422, "invalid", "Specify a disc path or USB disc ID.",
                           {"path": "Provide path or id."})
        return self.server.jobres(self.server.begin(
            lambda: self.hostd.pippin_import_usb_job(source.strip(), origin="web")
        ))

    async def games_delete(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin games can't be removed while the installer is running.")
        gid = request.match_info["id"]
        h = self.hostd
        sup = h.supervisor
        running_pippin = bool(sup.active and sup.machine is not None and getattr(sup.machine, "pippin", False))
        if running_pippin and h.settings.applied.get("pippin.active_disc") == gid:
            raise ApiError(409, "disc-in-use",
                           "Pippin is running this disc. Stop Pippin or switch discs before removing it.")
        removed = await asyncio.to_thread(h.pippin_catalog.delete_disc, gid)
        if not removed:
            raise ApiError(404, "not_found", "That Pippin game is not installed.")
        if h.settings.desired.get("pippin.active_disc") == gid:
            if not sup.active:
                h.settings.set_desired_and_applied({"pippin.active_disc": "none"}, h.validation_context())
            else:
                h.settings.patch(h.settings.revision, {"pippin.active_disc": "none"}, h.validation_context())
        return web.json_response({"deleted": gid})

    async def games_play(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin can't start while the installer is running.")
        gid = request.match_info["id"]
        data = await self.server.body(request, required=False)
        machine_id = data.get("machine_id") if isinstance(data, dict) else None
        return self.server.jobres(self.server.begin(
            lambda: self.hostd.launch_pippin_game(gid, machine_id=machine_id, origin="web")
        ))

    async def play(self, request):
        from .server import ApiError
        if self.hostd.mode != "normal":
            raise ApiError(409, "installer", "Pippin can't start while the installer is running.")
        data = await self.server.body(request, required=False)
        disc_id = data.get("id") if isinstance(data, dict) else None
        machine_id = data.get("machine_id") if isinstance(data, dict) else None
        return self.server.jobres(self.server.begin(
            lambda: self.hostd.launch_pippin_game(disc_id, machine_id=machine_id, origin="web")
        ))
