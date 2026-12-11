"""Tests for Issue #24: Old World PowerPC (64-512 MB) and Compact 68k (512 KB-4 MB) per-machine RAM."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import helpers
from retroboot import compact68k, oldworld, roms, schema
from retroboot.hostd import Hostd
from retroboot.machines import (
    COMPACT_68K,
    OLDWORLD_PPC,
    LaunchOptions,
    Machine,
    build_argv,
)
from retroboot.panel.controller import MacOptions, Panel, StartupDisk

try:
    from aiohttp.test_utils import TestClient, TestServer
except ImportError:  # pragma: no cover
    TestClient = TestServer = None


def _enable_oldworld_pkg(root: Path) -> None:
    pkg = helpers.make_package(root)
    mf = pkg / "manifest.json"
    data = json.loads(mf.read_text())
    data["features"] = list(set(data.get("features", [])) | {oldworld.FEATURE, "display-retroboot"})
    mf.write_text(json.dumps(data))


def _make_oldworld_machine(machines_dir: Path, mid: str = "pmac7500", settings: dict | None = None) -> Machine:
    d = machines_dir / mid
    d.mkdir(parents=True, exist_ok=True)
    (d / "disk.img").write_bytes(b"\x00" * 4096)
    meta = {
        "schema_version": 4,
        "id": mid,
        "name": "Mac OS 8.1 (7500)",
        "family": OLDWORLD_PPC,
        "guest_os": "classic",
        "nvram": "nvram.img",
        "pram": "pram.img",
        "template": {"machineFamily": "pmac7500", "guestOS": "classic"},
    }
    if settings is not None:
        meta["settings"] = dict(settings)
    (d / "machine.json").write_text(json.dumps(meta))
    (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
    return Machine(mid, d, meta)


def _make_compact_machine(
    machines_dir: Path,
    mid: str = "macclassic",
    model: str = "macclassic",
    settings: dict | None = None,
) -> Machine:
    d = machines_dir / mid
    d.mkdir(parents=True, exist_ok=True)
    if compact68k.MODELS[model]["has_scsi"]:
        (d / "disk.img").write_bytes(b"\x00" * 4096)
    meta = {
        "schema_version": 4,
        "id": mid,
        "name": f"Compact {model}",
        "family": COMPACT_68K,
        "guest_os": "classic",
        "pram": "pram.img",
        "template": {"machineFamily": "compact68k", "compactModel": model, "guestOS": "classic"},
    }
    if settings is not None:
        meta["settings"] = dict(settings)
    (d / "machine.json").write_text(json.dumps(meta))
    (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
    return Machine(mid, d, meta)


def _make_powermac_machine(machines_dir: Path, mid: str = "os9") -> Machine:
    d = machines_dir / mid
    d.mkdir(parents=True, exist_ok=True)
    (d / "disk.img").write_bytes(b"\x00" * 4096)
    meta = {
        "schema_version": 1,
        "id": mid,
        "name": "Mac OS 9.2.2",
        "template": {"machineFamily": "powerMacG4", "guestOS": "classic"},
    }
    (d / "machine.json").write_text(json.dumps(meta))
    (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
    return Machine(mid, d, meta)


class OldWorldAndCompactRamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        _enable_oldworld_pkg(self.root)
        self.cfg = helpers.make_config(self.root)
        self.store = roms.RomManager(self.cfg.paths.roms_dir)
        self.store.add_bytes(b"pmac7500test" + bytes(oldworld.ROM_BYTES - 12), kind=roms.PMAC_7500_KIND)

    def _make_hostd(self) -> Hostd:
        if not hasattr(os_mod := __import__("os"), "sched_setaffinity"):
            with (
                mock.patch("os.sched_setaffinity", create=True),
                mock.patch("os.sched_getaffinity", return_value={0, 1}, create=True),
            ):
                app = Hostd(self.cfg)
        else:
            app = Hostd(self.cfg)
        del os_mod
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.apply_engine.apply = mock.AsyncMock(return_value=None)
        app.apply_engine.apply_restart_keys = mock.AsyncMock(return_value=None)
        return app

    async def test_oldworld_active_and_inactive_ram_64_to_512_does_not_sync_global(self):
        machines_dir = self.cfg.paths.machines
        _make_powermac_machine(machines_dir, "os9")
        ow_active = _make_oldworld_machine(machines_dir, "pmac7500-a")
        ow_inactive = _make_oldworld_machine(machines_dir, "pmac7500-b")
        app = self._make_hostd()
        ctx = app.validation_context()
        ctx.check_capabilities = False
        ctx.graphics = {"available": True}
        app.settings.set_desired_and_applied(
            {
                "machine.active": ow_active.id,
                "machine.ram_mb": 512,
                "display.graphics": "ati-radeon",
                "network.guest_adapter": "airport",
                "machine.cpu": "g3",
            },
            ctx,
        )

        # With empty m.settings() and active machine, machine_settings() must keep 128 MB
        # and must not overwrite from global machine.ram_mb (512) or display.graphics.
        initial = app.machine_settings(ow_active.id)
        self.assertEqual(initial, {"ram_mb": 128})

        # Updating active oldworld machine across all choices (64, 128, 256, 512 MB)
        # saves to machine.json["settings"] and leaves global New World keys untouched.
        for ram_mb in (64, 128, 256, 512):
            res = await app.update_machine_settings(ow_active.id, {"ram_mb": ram_mb})
            self.assertEqual(res, {"ram_mb": ram_mb})
            saved = json.loads((ow_active.dir / "machine.json").read_text())["settings"]
            self.assertEqual(saved, {"ram_mb": ram_mb})
            self.assertEqual(app.settings.desired["machine.ram_mb"], 512)
            self.assertEqual(app.settings.applied["machine.ram_mb"], 512)
            self.assertEqual(app.settings.desired["display.graphics"], "ati-radeon")
            self.assertEqual(app.settings.desired["network.guest_adapter"], "airport")
            self.assertEqual(app.settings.desired["machine.cpu"], "g3")

        # Also works when supervisor is active (running).
        with mock.patch.object(type(app.supervisor), "active", new_callable=mock.PropertyMock, return_value=True):
            res_running = await app.update_machine_settings(ow_active.id, {"ram_mb": 64})
        self.assertEqual(res_running, {"ram_mb": 64})
        self.assertEqual(app.settings.desired["machine.ram_mb"], 512)

        # Inactive oldworld machine updates cleanly too.
        for ram_mb in (64, 128, 256, 512):
            res = await app.update_machine_settings(ow_inactive.id, {"ram_mb": ram_mb})
            self.assertEqual(res, {"ram_mb": ram_mb})
            saved = json.loads((ow_inactive.dir / "machine.json").read_text())["settings"]
            self.assertEqual(saved, {"ram_mb": ram_mb})

        # Invalid values (like 32 or 1024) are rejected.
        with self.assertRaises(ValueError):
            await app.update_machine_settings(ow_active.id, {"ram_mb": 32})
        with self.assertRaises(ValueError):
            await app.update_machine_settings(ow_active.id, {"ram_mb": 1024})

    async def test_compact68k_active_and_inactive_ram_512kb_to_4mb(self):
        machines_dir = self.cfg.paths.machines
        m_512 = _make_compact_machine(machines_dir, "mac-512k", "mac512k")
        m_classic = _make_compact_machine(machines_dir, "mac-classic", "macclassic")
        app = self._make_hostd()
        ctx = app.validation_context()
        ctx.check_capabilities = False
        ctx.graphics = {"available": True}
        app.settings.set_desired_and_applied(
            {
                "machine.active": m_classic.id,
                "machine.ram_mb": 512,
                "display.graphics": "ati-radeon",
            },
            ctx,
        )

        # Empty m.settings() when active must not pick up New World machine.ram_mb or display.graphics.
        self.assertEqual(app.machine_settings(m_classic.id), {"model": "macclassic", "ram_kb": 4096})
        self.assertEqual(app.machine_settings(m_512.id), {"model": "mac512k", "ram_kb": 512})

        # Active compact68k saves 1 MB, 2 MB, 4 MB without touching global machine.ram_mb.
        for kb in (1024, 2048, 4096):
            res = await app.update_machine_settings(m_classic.id, {"ram_kb": kb})
            self.assertEqual(res["ram_kb"], kb)
            self.assertEqual(app.settings.desired["machine.ram_mb"], 512)
            self.assertEqual(app.settings.desired["display.graphics"], "ati-radeon")

        # Inactive mac512k saves 512 KB cleanly.
        res_512 = await app.update_machine_settings(m_512.id, {"ram_kb": 512})
        self.assertEqual(res_512, {"model": "mac512k", "ram_kb": 512})

        # Active mac512k with empty settings stays 512 KB.
        app.settings.set_desired_and_applied({"machine.active": m_512.id}, app.validation_context())
        self.assertEqual(app.machine_settings(m_512.id), {"model": "mac512k", "ram_kb": 512})
        res_512_active = await app.update_machine_settings(m_512.id, {"ram_kb": 512})
        self.assertEqual(res_512_active, {"model": "mac512k", "ram_kb": 512})

    async def test_oldworld_build_argv_emits_64_and_128_mb(self):
        m = _make_oldworld_machine(self.cfg.paths.machines, "pmac7500-argv")
        oldworld.prepare(m, self.cfg.paths.qemu_package, self.cfg.paths)
        app = self._make_hostd()
        app.settings.set_desired_and_applied({"machine.active": m.id}, app.validation_context())
        base_settings = schema.defaults()

        for ram_mb in (64, 128, 256, 512):
            await app.update_machine_settings(m.id, {"ram_mb": ram_mb})
            loaded = app.machines.get(m.id)
            argv = build_argv(loaded, base_settings, self.cfg.paths, None, LaunchOptions())
            self.assertEqual(argv[argv.index("-m") + 1], str(ram_mb))

    async def test_mac_options_panel_flow_oldworld_and_compact68k(self):
        ow = _make_oldworld_machine(self.cfg.paths.machines, "pmac7500-panel")
        c68 = _make_compact_machine(self.cfg.paths.machines, "macclassic-panel", "macclassic")
        app = self._make_hostd()
        app.settings.set_desired_and_applied(
            {"machine.active": ow.id, "machine.ram_mb": 512},
            app.validation_context(),
        )
        app.panel_doc = lambda *a, **kw: None
        app.panel_hide = lambda *a, **kw: None
        app.roms = self.store
        app.graphics = SimpleNamespace(ui_context=lambda: {"available": False, "message": "Unavailable"}, capable=lambda: False)
        panel = Panel(app)
        sd = StartupDisk(panel, back=panel.show_recovery, selected=ow.id)
        sd.reopen = mock.AsyncMock(return_value=None)

        mo_ow = MacOptions(panel, ow.id, sd)
        ram_opt_ids = [o["id"] for o in mo_ow.doc()["items"][1]["options"]]
        self.assertEqual(ram_opt_ids, ["64", "128", "256", "512"])
        await mo_ow.action("save", {"ram": "64"})
        self.assertIsNone(mo_ow.error)
        self.assertEqual(app.machine_settings(ow.id)["ram_mb"], 64)

        mo_ow2 = MacOptions(panel, ow.id, sd)
        await mo_ow2.action("save", {"ram": "128"})
        self.assertIsNone(mo_ow2.error)
        self.assertEqual(app.machine_settings(ow.id)["ram_mb"], 128)
        self.assertEqual(app.settings.desired["machine.ram_mb"], 512)

        mo_c68 = MacOptions(panel, c68.id, sd)
        await mo_c68.action("save", {"compact_ram_kb": "1024", "compact_rom_disk": False})
        self.assertIsNone(mo_c68.error)
        self.assertEqual(app.machine_settings(c68.id)["ram_kb"], 1024)

    @unittest.skipIf(TestClient is None, "aiohttp not installed")
    async def test_http_api_machine_settings_oldworld_active_and_inactive(self):
        ow_active = _make_oldworld_machine(self.cfg.paths.machines, "pmac7500-web1")
        ow_inactive = _make_oldworld_machine(self.cfg.paths.machines, "pmac7500-web2")
        app = self._make_hostd()
        app.settings.set_desired_and_applied(
            {"machine.active": ow_active.id, "machine.ram_mb": 512},
            app.validation_context(),
        )
        helpers.install_fake_prep(app)
        app.web.tls()
        server = TestServer(app.web.web_app, host="127.0.0.1")
        client = TestClient(server)
        await client.start_server()
        self.addAsyncCleanup(client.close)

        code, _ = app.pairing.current_code()
        pair = await client.post("/api/v1/pair", json={"code": code, "device_name": "Test"})
        self.assertEqual(pair.status, 200, await pair.text())
        sc = pair.headers.getall("Set-Cookie")[0]
        cookie = sc.split("rb_session=", 1)[1].split(";", 1)[0]
        csrf = (await pair.json())["csrf"]
        headers = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": csrf}

        for mid in (ow_active.id, ow_inactive.id):
            g = await client.get(f"/api/v1/machines/{mid}/settings", headers=headers)
            self.assertEqual(g.status, 200)
            self.assertEqual((await g.json())["settings"]["ram_mb"], 128)

            for ram_mb in (64, 128, 256, 512):
                p = await client.patch(
                    f"/api/v1/machines/{mid}/settings",
                    json={"ram_mb": ram_mb},
                    headers=headers,
                )
                self.assertEqual(p.status, 200, await p.text())
                self.assertEqual((await p.json())["settings"]["ram_mb"], ram_mb)

            bad = await client.patch(
                f"/api/v1/machines/{mid}/settings",
                json={"ram_mb": 1024},
                headers=headers,
            )
            self.assertEqual(bad.status, 422)


class WebOldWorldOptionsUiTests(unittest.TestCase):
    def test_web_storage_and_machine_oldworld_options_offer_and_save_64_to_512(self):
        if not shutil.which("node"):
            self.skipTest("node is not available")
        repo = Path(__file__).resolve().parents[2]
        node_script = r'''
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

const REPO = process.argv[1];
function findChrome() {
  if (process.env.PLAYWRIGHT_CHROMIUM && fs.existsSync(process.env.PLAYWRIGHT_CHROMIUM)) return process.env.PLAYWRIGHT_CHROMIUM;
  for (const dir of [path.join(os.homedir(), 'Library/Caches/ms-playwright'), path.join(os.homedir(), '.cache/ms-playwright')]) {
    if (!fs.existsSync(dir)) continue;
    for (const ent of fs.readdirSync(dir).sort()) {
      if (!ent.startsWith('chromium')) continue;
      for (const rel of ['chrome-mac/headless_shell', 'chrome-mac-arm64/headless_shell', 'chrome-linux/headless_shell', 'chrome-mac/Chromium.app/Contents/MacOS/Chromium', 'chrome-linux/chrome']) {
        const p = path.join(dir, ent, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const bin of ['google-chrome', 'chromium', 'chromium-browser']) {
    try { const p = execFileSync('which', [bin], { encoding: 'utf8' }).trim(); if (p) return p; } catch {}
  }
  return null;
}

const chromeBin = findChrome();
if (!chromeBin) { console.log('SKIP_NO_CHROME'); process.exit(0); }

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const mockPort = await freePort();
const cdpPort = await freePort();
const shareDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-ow-share-'));
const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-ow-chrome-'));
const mock = spawn('python3', [path.join(REPO, 'web/dev/mock_server.py'), '--port', String(mockPort), '--code', '123456', '--quiet'], {
  cwd: REPO, env: { ...process.env, RB_MOCK_SHARE: shareDir }, stdio: 'ignore'
});
let chrome = null;
let ws = null;
try {
  const base = `http://127.0.0.1:${mockPort}`;
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(base + '/')).ok) break; } catch {}
    await sleep(100);
  }
  const isShell = chromeBin.includes('headless_shell') || chromeBin.includes('headless-shell');
  chrome = spawn(chromeBin, [
    ...(isShell ? [] : ['--headless=new']),
    '--no-sandbox', '--disable-gpu',
    `--remote-debugging-port=${cdpPort}`,
    `--user-data-dir=${userDataDir}`,
    '--window-size=1280,900', 'about:blank'
  ], { stdio: 'ignore' });
  let target = null;
  for (let i = 0; i < 100; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json();
      target = list.find((t) => t.type === 'page');
      if (target) break;
    } catch {}
    await sleep(100);
  }
  if (!target) throw new Error('No CDP target');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener('open', res, { once: true }); ws.addEventListener('error', rej, { once: true }); });
  let nid = 1;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id); pending.delete(m.id);
      if (m.error) p.rej(new Error(m.error.message)); else p.res(m.result);
    }
  });
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = nid++; pending.set(id, { res, rej });
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evalJs = async (fn, ...args) => {
    const r = await send('Runtime.evaluate', {
      expression: `(${fn.toString()})(${args.map((a) => JSON.stringify(a)).join(',')})`,
      awaitPromise: true, returnByValue: true
    });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result?.value;
  };
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `
      window.__owSettings = {
        'pmac7500-active': { ram_mb: 128 },
        'pmac7500-inactive': { ram_mb: 256 }
      };
      window.__patches = [];
      const origFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const method = (init && init.method) || 'GET';
        const mMatch = url.match(/\\/api\\/v1\\/machines\\/(pmac7500-(?:active|inactive))\\/settings$/);
        if (mMatch) {
          const id = mMatch[1];
          if (method === 'PATCH') {
            const body = JSON.parse(init.body || '{}');
            const ram = Number(body.ram_mb);
            if (![64, 128, 256, 512].includes(ram)) {
              return new Response(JSON.stringify({ error: { code: 'invalid', message: 'Invalid RAM' } }), { status: 422, headers: { 'Content-Type': 'application/json' } });
            }
            window.__owSettings[id] = { ram_mb: ram };
            window.__patches.push({ id, body });
          }
          return new Response(JSON.stringify({
            machine: id,
            family: 'oldworld-ppc',
            guest_os: 'classic',
            settings: window.__owSettings[id],
            gl_available: false
          }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        const res = await origFetch(input, init);
        if (!res.ok) return res;
        if (url.endsWith('/api/v1/machines')) {
          const data = await res.json();
          data.active = 'pmac7500-active';
          data.desired_active = 'pmac7500-active';
          data.machines = [
            { id: 'pmac7500-active', name: 'Mac OS 8.1 (7500)', system: '8.1', family: 'oldworld-ppc', guest_os: 'classic', active: true, in_use: false, disk_bytes: 2e9, disk_used_bytes: 5e8, checkpoints: 0, settings: window.__owSettings['pmac7500-active'], can_remove: false },
            { id: 'pmac7500-inactive', name: 'System 7.5.5 (7500)', system: '7.5.5', family: 'oldworld-ppc', guest_os: 'classic', active: false, in_use: false, disk_bytes: 2e9, disk_used_bytes: 4e8, checkpoints: 0, settings: window.__owSettings['pmac7500-inactive'], can_remove: true }
          ];
          return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (url.endsWith('/api/v1/settings')) {
          const data = await res.json();
          data.desired['machine.active'] = 'pmac7500-active';
          data.applied['machine.active'] = 'pmac7500-active';
          const schemaList = Array.isArray(data.schema) ? data.schema : [];
          for (const item of schemaList) {
            if (item.key === 'machine.active') {
              item.choices = [
                { value: 'pmac7500-active', label: 'Mac OS 8.1 (7500)', family: 'oldworld-ppc', guest_os: 'classic' },
                { value: 'pmac7500-inactive', label: 'System 7.5.5 (7500)', family: 'oldworld-ppc', guest_os: 'classic' }
              ];
            }
          }
          return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (url.endsWith('/api/v1/status')) {
          const data = await res.json();
          data.guest = { ...(data.guest || {}), machine: 'pmac7500-active', machine_name: 'Mac OS 8.1 (7500)', family: 'oldworld-ppc', cpu: 'PowerPC 604e' };
          return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        return res;
      };
    `
  });
  await send('Page.navigate', { url: base + '/' });
  await sleep(600);
  await evalJs(async () => {
    const inp = document.querySelector('input[autocomplete="one-time-code"], input[type="text"], input');
    if (inp) {
      inp.value = '123456';
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      const form = inp.closest('form');
      if (form) form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    }
  });
  for (let i = 0; i < 50; i++) {
    const paired = await evalJs(() => Boolean(document.querySelector('a[href="#/storage"]')));
    if (paired) break;
    await sleep(100);
  }

  // 1. Storage page: Options… on inactive & active oldworld-ppc offers 64, 128, 256, 512 and saves cleanly
  await evalJs(() => { location.hash = '#/storage'; });
  for (let i = 0; i < 50; i++) {
    const ready = await evalJs(() => Boolean(document.querySelector('[data-focus-key="options-pmac7500-inactive"]')));
    if (ready) break;
    await sleep(100);
  }
  await evalJs(() => document.querySelector('[data-focus-key="options-pmac7500-inactive"]').click());
  for (let i = 0; i < 50; i++) {
    const open = await evalJs(() => Boolean(document.querySelector('dialog[open] select')));
    if (open) break;
    await sleep(50);
  }
  const storageOpts = await evalJs(() => {
    const sel = document.querySelector('dialog[open] select');
    const opts = Array.from(sel.options).map((o) => o.value);
    sel.value = '64';
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    const save = Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.trim() === 'Save');
    save.click();
    return opts;
  });
  await sleep(300);

  // 2. Machine & Startup page: shows 64/128/256/512 MB and saves active machine to 64 MB, reflecting in In Use Now
  await evalJs(() => { location.hash = '#/machine'; });
  for (let i = 0; i < 50; i++) {
    const ready = await evalJs(() => Boolean(document.querySelector('[data-focus-key="save-oldworld-ram"]')));
    if (ready) break;
    await sleep(100);
  }
  const machineOpts = await evalJs(() => {
    const btn = document.querySelector('[data-focus-key="save-oldworld-ram"]');
    const sel = btn.closest('.row-actions').querySelector('select');
    const opts = Array.from(sel.options).map((o) => o.value);
    sel.value = '64';
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    btn.click();
    return opts;
  });
  for (let i = 0; i < 50; i++) {
    const updated = await evalJs(() => document.body.innerText.includes('64 MB') && window.__owSettings['pmac7500-active'].ram_mb === 64);
    if (updated) break;
    await sleep(100);
  }
  const machineText = await evalJs(() => document.body.innerText);
  const patches = await evalJs(() => window.__patches);
  console.log(JSON.stringify({ storageOpts, machineOpts, machineText, patches }));
} finally {
  if (ws) ws.close();
  if (chrome) {
    await new Promise((res) => {
      const t = setTimeout(res, 1500);
      chrome.once('exit', () => { clearTimeout(t); res(); });
      chrome.kill('SIGKILL');
    });
  }
  mock.kill('SIGKILL');
  for (const dir of [shareDir, userDataDir]) {
    try { fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 }); } catch {}
  }
}
'''
        out = subprocess.check_output(["node", "--input-type=module", "-e", node_script, str(repo)], text=True)
        if out.strip() == "SKIP_NO_CHROME":
            self.skipTest("No headless Chromium available")
        data = json.loads(out)
        self.assertEqual(data["storageOpts"], ["64", "128", "256", "512"])
        self.assertEqual(data["machineOpts"], ["64", "128", "256", "512"])
        self.assertEqual(
            data["patches"],
            [
                {"id": "pmac7500-inactive", "body": {"ram_mb": 64}},
                {"id": "pmac7500-active", "body": {"ram_mb": 64}},
            ],
        )
        self.assertIn("64 MB", data["machineText"])
        self.assertIsNone(re.search(r"#\d+", data["machineText"]))


if __name__ == "__main__":
    unittest.main()
