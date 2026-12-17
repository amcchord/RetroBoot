"""One private, replaceable running state per Quadra, separate from clean checkpoints.

Only hostd opens the migration stream. QEMU gets an fd, never a path into the
checkpoint store. Stop before migration and copy both raw drives while QEMU
has drained and inactivated them. Restore only in a fresh, paused process.
"""
from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import os
import shutil
import stat

from . import graphics, quadra
from .checkpoints import CheckpointError, copy_disk, exchange_directories, fsync_directory
from .jobs import JobFailed
from .machines import LaunchOptions, MachineError, verify_package
from .qmp import QMPError
from .util import atomic_write_json, mono, read_json, wall

MIB = 1024 * 1024
FILES = ("disk.img", "pram.img", "memory")
SHARE = "Turn off Shared volume and restart Mac OS before using save states."
MEDIA = "Eject CDs and disconnect extra drives before using save states."
MISMATCH = ("This state needs the same Mac, emulator, ROM, memory, display and network settings "
            "as when it was saved.")


def require(ok, message=MISMATCH, code="state_incompatible"):
    if not ok:
        raise JobFailed(message, code=code)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return info


def digest(path):
    with os.fdopen(quadra.open_regular(path), "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sync_file(path):
    with os.fdopen(quadra.open_regular(path), "rb") as f:
        os.fsync(f.fileno())


def space(directory, disk, ram_mb=0, backup=None):
    # Allow for sparse-copy fallback, QFB video RAM, migration overhead and
    # a reserve for normal host writes. ENOSPC during the job is still handled.
    info = regular(disk)
    needed = min(info.st_size, info.st_blocks * 512) + (ram_mb + 192) * MIB
    if backup:
        needed += regular(backup).st_blocks * 512
    require(shutil.disk_usage(directory).free >= needed,
            f"Free at least {needed // MIB + 1} MB for this operation.", "state_space")


def state_package(root):
    # Older packages resume sound at full gain regardless of the guest setting.
    manifest = read_json(root / "manifest.json", 16 * MIB)
    require("asc-resume-volume" in manifest.get("features", []),
            "This emulator needs an update to support save states.")
    return verify_package(root, quadra.PACKAGE_FILES)


def profile(machine, argv, package):
    """Hash the actual virtual hardware, excluding host output paths and the session."""
    require(machine.quadra and machine.disk.name == "disk.img")
    require(not machine.extra_disk_names(), MEDIA)
    require("-fsdev" not in argv, SHARE)
    if argv[-3:] == ["-incoming", "defer", "-S"]:
        argv = argv[:-3]
    require(len(argv) % 2 == 1)
    args = list(zip(argv[1::2], argv[2::2]))
    require([v for k, v in args if k == "-M"] == ["q800,fb=none,audiodev=snd0"])
    require(all(k in ("-accel", "-M", "-m", "-bios", "-L", "-drive", "-device", "-nic",
                      "-name", "-audiodev", "-display", "-vnc", "-qmp", "-action", "-rtc", "-serial")
                for k, _ in args))
    nics = [v for k, v in args if k == "-nic"]
    require(len(nics) == 1 and (nics[0] in ("none", "user,model=dp83932")
                                or nics[0].startswith("user,model=dp83932,hostfwd=")))
    devices = [v.split(",")[0] for k, v in args if k == "-device"]
    require(devices == ["nubus-virtio-mmio", "nubus-qfb", "virtio-tablet-device", "scsi-hd", "scsi-cd"],
            "Save states need one Quadra display and the standard input and disk devices.")
    require([v for k, v in args if k == "-drive"] == [
        f"file={machine.pram},format=raw,if=mtd",
        f"file={machine.disk},format=raw,if=none,id=hd0",
        "if=none,id=cd0,media=cdrom,readonly=on"], MEDIA)
    hardware = [(k, v) for k, v in args if k not in
                ("-name", "-display", "-vnc", "-serial", "-qmp", "-audiodev")]
    return {"family": machine.family, "machine": machine.id, "os": machine.meta.get("os_version"),
            "bytes": regular(machine.disk).st_size, "rom": quadra.check_rom(machine.rom),
            "package": package, "hardware": hashlib.sha256(json.dumps(hardware).encode()).hexdigest()}


async def check_drives(qmp, machine):
    drives = {b["device"]: b["inserted"] for b in await qmp.query_block() if b.get("inserted")}
    require(set(drives) == {"hd0", "mtd0"}, MEDIA)
    for device, path in (("hd0", machine.disk), ("mtd0", machine.pram)):
        drive = drives[device]
        require(drive.get("file") == str(path) and drive.get("drv") == "raw"
                and not drive.get("ro") and not drive.get("cache", {}).get("no-flush"), MEDIA)
    require(regular(machine.pram).st_size in quadra.PRAM_SIZES)


async def migrate(qmp, stream, *, incoming=False):
    # QEMU 11 requires the file transport for seekable descriptors.
    fdset = await qmp.execute("add-fd", fd=stream.fileno())
    ident = fdset["fdset-id"]
    try:
        await qmp.execute("migrate-incoming" if incoming else "migrate",
                          {"uri": f"file:/dev/fdset/{ident}"})
        deadline = mono() + 180
        while mono() < deadline:
            status = (await qmp.execute("query-migrate")).get("status")
            if status == "completed":
                return
            if status in ("failed", "cancelled"):
                raise QMPError("State transfer failed")
            await asyncio.sleep(0.1)
        raise QMPError("State transfer timed out")
    finally:
        await qmp.execute("remove-fd", {"fdset-id": ident})


async def continue_guest(qmp):
    """Never continue a source that is still transferring its blocks."""
    status = (await qmp.execute("query-migrate")).get("status")
    terminal = (None, "none", "failed", "cancelled", "completed")
    if status not in terminal:
        try:
            await qmp.execute("migrate_cancel")
        except QMPError:
            # Completion can race cancellation. Check the final state.
            pass
        for _ in range(100):
            if (await qmp.execute("query-migrate")).get("status") in terminal:
                break
            await asyncio.sleep(.1)
        else:
            raise QMPError("State transfer did not stop")
    if (await qmp.query_status())["status"] in ("paused", "postmigrate", "finish-migrate"):
        try:
            await qmp.cont()
        except QMPError:
            # A timeout may have lost just the reply. Retry only while paused.
            if (await qmp.query_status())["status"] in ("paused", "postmigrate"):
                await qmp.cont()
    if not (await qmp.query_status())["running"]:
        raise QMPError("Mac OS did not continue")


class Slot:
    def __init__(self, app, machine):
        self.app = app
        self.machine = machine
        self.root = app.checkpoints.dir_for(machine.id) / ".state"
        self.saved = self.root / "current"
        self.writing = self.root / "writing"
        self.swap = self.root / "restore"
        self.pending = self.root / "pending.json"
        self.source = self.writing / "source.json"

    def info(self):
        if not self.saved.exists():
            return None
        try:
            data = read_json(self.saved / "state.json", 65536)
            if isinstance(data, dict) and data.get("schema") == 1 and isinstance(data.get("created"), str):
                return data
        except (OSError, ValueError):
            pass
        return {"created": "Unreadable state"}

    def prepare(self, session=None):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(stat.S_ISDIR(self.root.lstat().st_mode))
        fsync_directory(self.root.parent.parent)
        fsync_directory(self.root.parent)
        if session and self.source.exists():
            require(read_json(self.source).get("session") != session,
                    "Mac OS could not continue. Check the Mac in Diagnostics.")
        if self.writing.exists():
            shutil.rmtree(self.writing)
        require(not self.pending.exists(), "Start this Mac normally to recover the interrupted restore.")

    def publish(self, identity):
        require(regular(self.writing / "disk.img").st_size == identity["bytes"])
        files = {}
        for name in FILES:
            path = self.writing / name
            require(regular(path).st_size > 0)
            sync_file(path)
            files[name] = digest(path)
        atomic_write_json(self.writing / "state.json", {
            "schema": 1, "profile": identity, "created": wall(), "files": files}, 0o600)
        fsync_directory(self.writing)
        replacing = self.saved.exists()
        if replacing:
            exchange_directories(self.writing, self.saved)
        else:
            os.rename(self.writing, self.saved)
        try:
            fsync_directory(self.root)
        except OSError:
            # Do not discard the old generation if publication could not sync.
            if replacing:
                exchange_directories(self.writing, self.saved)
            else:
                os.rename(self.saved, self.writing)
            fsync_directory(self.root)
            raise

    async def save(self, job, session):
        sup, m = self.app.supervisor, self.machine
        q = sup.qmp
        require(sup.active and sup.state == "running" and not sup.paused and sup.mac_os_up
                and q and q.connected and sup.machine.id == m.id, "Wait for Mac OS to finish starting.")
        spec = read_json(self.app.paths.argv_json, MIB)
        require(spec.get("session") == session and spec.get("machine") == m.id)
        argv = spec["argv"]
        pkg = await asyncio.to_thread(state_package, self.app.paths.qemu_m68k_package)
        identity = profile(m, argv, pkg)
        require(identity["package"] == spec.get("state_package"))
        space(self.root, m.disk, int(argv[argv.index("-m") + 1]))
        await check_drives(q, m)
        require(sup.session == session and (await q.query_status())["running"])
        self.writing.mkdir(mode=0o700)
        atomic_write_json(self.source, {"session": session}, 0o600)
        job.update(.1, "Saving memory…")
        try:
            await q.stop()
            require((await q.query_status())["status"] == "paused")
            await check_drives(q, m)
            with (self.writing / "memory").open("xb") as stream:
                await migrate(q, stream)
            require((await q.query_status())["status"] == "postmigrate")
            job.update(.4, "Copying the disk and startup memory…")
            await copy_disk(m.disk, self.writing / "disk.img")
            quadra.write_new(self.writing, self.writing / "pram.img", quadra.read_regular(m.pram, 512), 0o600)
            require(sup.session == session and (await q.query_status())["status"] == "postmigrate")
        finally:
            try:
                await continue_guest(q)
            except (QMPError, OSError) as exc:
                # Preserve the marker for service recovery, never the partial stream.
                raise JobFailed("Mac OS could not continue. Check the Mac in Diagnostics.",
                                code="state_paused") from exc
            self.source.unlink()
        job.update(.8, "Checking the saved files…")
        await asyncio.to_thread(self.publish, identity)
        job.outcome = "State saved."

    def verify(self, info):
        m, app = self.machine, self.app
        require(info and info.get("schema") == 1, "No readable state is available.")
        require(not app.media.inserted and not app.supervisor.cd_request
                and app.settings.applied.get("media.cd", "none") == "none", MEDIA)
        require(regular(m.pram).st_size in quadra.PRAM_SIZES)
        require(regular(self.saved / "pram.img").st_size in quadra.PRAM_SIZES)
        require(regular(self.saved / "disk.img").st_size == regular(m.disk).st_size)
        self.identity = info["profile"]
        pkg = state_package(app.paths.qemu_m68k_package)
        settings = graphics.machine_settings(app.settings.applied, m)
        argv = quadra.build_argv(m, settings, app.paths, app.presenter.display,
                                 LaunchOptions(display_backend=app.cfg.display_backend,
                                               tb_size_mb=app.platform.tcg_tb_size_mb))
        require(profile(m, argv, pkg) == self.identity)
        space(self.root, self.saved / "disk.img", backup=m.disk)
        for name in FILES:
            path = self.saved / name
            require(regular(path).st_size > 0 and digest(path) == info["files"][name],
                    "The saved state is damaged. The Mac has not been changed.", "state_corrupt")

    def exchange(self):
        exchange_directories(self.swap, self.machine.dir)
        fsync_directory(self.machine.dir.parent)
        fsync_directory(self.root)

    def recover(self):
        """Before a cold launch undo an uncommitted exchange, even after power loss."""
        if self.pending.exists():
            old = read_json(self.pending)["original"]
            if self.machine.dir.stat().st_ino != old:
                require(self.swap.stat().st_ino == old, "The previous Mac could not be located.")
                self.exchange()
            self.pending.unlink()
            fsync_directory(self.root)
        if self.swap.exists():
            shutil.rmtree(self.swap)

    def before_boot(self):
        if self.writing.exists():
            shutil.rmtree(self.writing)
        self.recover()

    def stage(self):
        m = self.machine
        require(m.state().get("clean"), "Start this Mac and shut it down cleanly before restoring.")
        require(self.root.stat().st_dev == m.dir.stat().st_dev)
        self.recover()
        # Preserve unrelated files. Never dereference a guest-owned symlink.
        def skip(name, entries):
            return {"disk.img", "pram.img", "state.json"} if os.fspath(name) == str(m.dir) else set()
        shutil.copytree(m.dir, self.swap, symlinks=True, ignore=skip)
        os.chmod(self.swap, 0o700)
        quadra.write_new(self.swap, self.swap / "pram.img",
                         quadra.read_regular(self.saved / "pram.img", 512), 0o660)
        atomic_write_json(self.swap / "state.json", dict(m.state(), clean=False, dirty_since=wall(),
                                                        running_session=None))

    def install(self):
        m = self.machine
        for directory, _, files in os.walk(self.swap, topdown=False):
            for name in files:
                path = os.path.join(directory, name)
                if not os.path.islink(path):
                    sync_file(path)
            fsync_directory(directory)
        atomic_write_json(self.pending, {"original": m.dir.stat().st_ino}, 0o600)
        fsync_directory(self.root)
        self.exchange()

    def launch(self, machine, argv, package):
        require(profile(machine, argv, package) == self.identity)
        argv.extend(["-incoming", "defer", "-S"])

    async def load(self, q):
        require((await q.query_status())["status"] == "inmigrate")
        await check_drives(q, self.machine)
        with (self.saved / "memory").open("rb") as stream:
            await migrate(q, stream, incoming=True)
        require((await q.query_status())["status"] == "paused")
        await q.cont()
        require((await q.query_status())["running"])
        self.commit()

    def commit(self):
        self.pending.unlink()
        fsync_directory(self.root)

    async def restore(self, job, info, session):
        app, m = self.app, self.machine
        sup = app.supervisor
        job.update(.05, "Checking the saved state…")
        await asyncio.to_thread(self.verify, info)
        require(session == sup.session and not sup.paused and not sup.launch_pending)
        if sup.active:
            require(sup.machine.id == m.id and sup.state == "running" and sup.qmp and sup.qmp.connected)
            await check_drives(sup.qmp, m)
            await sup.ensure_stopped_clean(job)
        async with sup.launch_lock:
            current = sup.active_machine()
            require(not sup.active and not sup.relaunching and current and current.id == m.id
                    and current.meta == m.meta and session == sup.session)
            require(m.state().get("clean"), "Start this Mac and shut it down cleanly before restoring.")
            job.update(.4, "Keeping the current disk as a checkpoint…")
            cp = await app.checkpoints.create(m, "Before Restore State", dict(app.settings.applied),
                                              app.settings.revision, self.identity["package"], kind="before-state")
            space(self.root, self.saved / "disk.img")
            job.update(.6, "Restoring memory and disk…")
            try:
                await asyncio.to_thread(self.stage)
                await copy_disk(self.saved / "disk.img", self.swap / "disk.img")
                await asyncio.to_thread(self.install)
                require(await sup._start_locked("restore", resume=self),
                        "The saved Mac could not start.", "state_launch")
            finally:
                # A failed launch must have fully exited before exchanging the
                # original back. Leave the journal intact if exit is uncertain.
                if not sup.active or not self.pending.exists():
                    await asyncio.to_thread(self.recover)
        job.outcome = "State restored."
        return {"checkpoint": cp["id"]}


def start_job(app, machine_id, session, expected, action):
    """Bind confirmation to the displayed Mac, guest session and saved generation."""
    async def run(job):
        sup = app.supervisor
        m = sup.active_machine()
        require(m and m.quadra and m.id == machine_id and sup.session == session and not sup.launch_pending
                and app.settings.desired.get("machine.active") == machine_id and not sup.intent,
                "The startup Mac changed. Open Save States again.")
        slot = Slot(app, m)
        info = slot.info()
        require((info or {}).get("created") == expected, "The saved state changed. Open Save States again.")
        try:
            await asyncio.to_thread(slot.prepare, session if sup.active else None)
            if action == "delete":
                require(info, "No saved state is available.")
                os.rename(slot.saved, slot.writing)
                fsync_directory(slot.root)
                job.outcome = "Saved state deleted."
                result = {}
            elif action == "restore":
                result = await slot.restore(job, info, session)
            else:
                require(action == "save")
                await slot.save(job, session)
                result = {}
            app.lifecycle.event("state_" + action, machine=m.id, session=session, **result)
            return result
        except CheckpointError as exc:
            raise JobFailed("The disk could not be copied. Check free space and shut down cleanly.",
                            code=exc.code) from exc
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise JobFailed("There is not enough free space.", code="state_space") from exc
            raise JobFailed("Could not read or write the state. Check the disk.", code="state_io") from exc
        except (QMPError, MachineError, KeyError, ValueError, TypeError, asyncio.TimeoutError) as exc:
            raise JobFailed("The state could not be transferred. Check the Mac and its devices.",
                            code="state_failed") from exc
        finally:
            if slot.source.exists():
                for name in FILES:
                    (slot.writing / name).unlink(missing_ok=True)
            elif slot.writing.exists():
                await asyncio.to_thread(shutil.rmtree, slot.writing, True)

    return app.jobs.start("state." + action, run, resources=("guest", "settings", "machines"),
                          params={"machine": machine_id}, dedupe=False)
