#!/usr/bin/env node
// End-to-end headless Chrome CDP verification against web/dev/mock_server.py.
// Runs all 3.1.0 Web UI, responsive layout (390x844 + 1440->390 resize),
// theme meta, focus restoration, Web KVM controls, Web Files preview/zip/move/USB,
// print-to-PDF toast, Sound test, Display, Storage, Machine, Recovery, Devices,
// and Update checks without requiring the Python playwright pip package.

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '../..');

function findChrome() {
  if (process.env.PLAYWRIGHT_CHROMIUM && fs.existsSync(process.env.PLAYWRIGHT_CHROMIUM)) {
    return process.env.PLAYWRIGHT_CHROMIUM;
  }
  const caches = [
    path.join(os.homedir(), 'Library/Caches/ms-playwright'),
    path.join(os.homedir(), '.cache/ms-playwright'),
  ];
  for (const dir of caches) {
    if (!fs.existsSync(dir)) continue;
    const entries = fs.readdirSync(dir).sort((a, b) => {
      const aShell = a.includes('headless_shell') ? 0 : 1;
      const bShell = b.includes('headless_shell') ? 0 : 1;
      return aShell - bShell || a.localeCompare(b);
    });
    for (const ent of entries) {
      if (!ent.startsWith('chromium')) continue;
      for (const rel of [
        'chrome-mac/headless_shell',
        'chrome-mac-arm64/headless_shell',
        'chrome-linux/headless_shell',
        'chrome-mac/Chromium.app/Contents/MacOS/Chromium',
        'chrome-linux/chrome',
      ]) {
        const p = path.join(dir, ent, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const bin of ['google-chrome', 'chromium', 'chromium-browser']) {
    try {
      const p = execFileSync('which', [bin], { encoding: 'utf8' }).trim();
      if (p) return p;
    } catch {
      /* ignore */
    }
  }
  throw new Error('No headless Chromium/headless_shell binary found (set PLAYWRIGHT_CHROMIUM).');
}

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
    s.on('error', reject);
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.events = new Map();
    this.opened = new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id) {
        const p = this.pending.get(msg.id);
        if (!p) return;
        this.pending.delete(msg.id);
        if (msg.error) p.reject(new Error(`${msg.error.code}: ${msg.error.message}`));
        else p.resolve(msg.result);
      } else if (msg.method) {
        const list = this.events.get(msg.method);
        if (list) for (const fn of list) fn(msg.params);
      }
    });
  }
  on(method, fn) {
    if (!this.events.has(method)) this.events.set(method, []);
    this.events.get(method).push(fn);
  }
  async send(method, params = {}) {
    await this.opened;
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(fnOrExpr, ...args) {
    const expr = typeof fnOrExpr === 'function'
      ? `(${fnOrExpr.toString()})(${args.map((a) => JSON.stringify(a)).join(',')})`
      : fnOrExpr;
    const r = await this.send('Runtime.evaluate', {
      expression: expr,
      awaitPromise: true,
      returnByValue: true,
    });
    if (r.exceptionDetails) {
      throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    }
    return r.result ? r.result.value : undefined;
  }
  async waitFor(fn, arg = null, timeoutMs = 8000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const v = await this.eval(fn, arg);
      if (v) return v;
      await sleep(80);
    }
    throw new Error(`waitFor timeout after ${timeoutMs}ms: ${fn.toString().slice(0, 120)}`);
  }
  close() {
    this.ws.close();
  }
}

// Exercise the real update page and dialogs without submitting a restart.
async function updatePrompts(cdp, check, os) {
  await cdp.eval(() => { location.hash = '#/update'; });
  await cdp.waitFor(() => !!document.querySelector('.page-window-update .page'));
  const results = await cdp.eval(async (os) => {
    const { store, emit, refreshStatus } = await import('/js/store.js');
    await refreshStatus();
    const page = document.querySelector('.page-window-update');
    const original = store.status.update;
    const staged = { version: '2.0', label: '2.0', status: 'ready', build_id: 'test', restart_id: 'normal' };
    const realFetch = window.fetch;
    let mode, saved;
    // The mode is saved on the host, then read back with a new restart ID.
    window.fetch = async (path, options) => {
      if (path === '/api/v1/update/mode' && options.method === 'POST') {
        mode = JSON.parse(options.body);
        saved = { ...store.status.update, staged: { ...staged, clean: mode.clean, restart_id: 'clean' } };
        return Response.json(saved);
      }
      if (path === '/api/v1/status') return Response.json({ ...store.status, update: saved || store.status.update });
      return realFetch(path, options);
    };
    const warns = (text) => /all machines/i.test(text) && /saved Wi-Fi networks/i.test(text);
    const prompt = (label) => {
      [...page.querySelectorAll('button')].find(b => b.innerText.trim() === label).click();
      const dialog = document.querySelector('dialog[open]');
      const text = dialog.innerText;
      const ack = dialog.querySelector('.ack');
      const guarded = ack && warns(ack.innerText) && dialog.querySelector('[value="ok"]').disabled;
      dialog.close('cancel');
      return { text, guarded };
    };
    try {
      store.status.update = {
        available: true, can_install: true, staged, previous: { version: '1.0', label: '1.0' },
        usb: [{ ...staged, disk: 'USB', bytes: 500 }], url: '/mock', check: { latest: staged },
      };
      emit('status', store.status);
      const normal = prompt('Restart to Update…').text;
      const rollback = prompt('Go Back to 1.0…').text;
      const labels = [...page.querySelectorAll('label.check')].filter(l => l.innerText.includes('Clean Update'));
      const upload = labels.find(l => l.closest('.win-body').querySelector('input[type=file]'));
      upload.querySelector('input').click();
      const stage = labels.find(l => l !== upload);
      stage.querySelector('input').click();
      const ready = () => [...page.querySelectorAll('button')].some(b => b.innerText.trim() === 'Restart for Clean Update…' && !b.disabled);
      for (let i = 0; !ready() && i < 50; i++) await new Promise(resolve => setTimeout(resolve, 20));
      if (!ready()) throw new Error('Clean Update was not enabled after saving the mode.');
      const clean = prompt('Restart for Clean Update…');
      return {
        mode: mode?.clean === true && mode.restart_id === 'normal',
        shutdown: [normal, rollback, clean.text].every(t => t.includes('Any running system shuts down first') && !t.includes('Shut Down from Shut Down')),
        kept: [normal, rollback].every(t => /all machines/i.test(t) && /kept/i.test(t)),
        scope: labels.length === 2 && labels.every(l => warns(l.textContent)) && !/\bMacs\b/.test(page.innerText),
        guarded: clean.guarded && warns(clean.text) && clean.text.includes('checkpoints'),
        sources: (page.innerText.match(/A Clean Update erases all machines/g) || []).length === 4,
      };
    } finally {
      window.fetch = realFetch;
      store.status.update = original;
      emit('status', store.status);
    }
  }, os);
  check(`${os} Software Update explains all machines and saved Wi-Fi`, Object.values(results).every(Boolean), JSON.stringify(results));
}

async function run() {
  const chromeBin = findChrome();
  const mockPort = await freePort();
  const cdpPort = await freePort();
  const shareDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-ui-check-share-'));
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-ui-check-chrome-'));

  const mock = spawn('python3', [path.join(HERE, 'mock_server.py'), '--port', String(mockPort), '--code', '123456', '--quiet'], {
    cwd: REPO,
    env: { ...process.env, RB_MOCK_SHARE: shareDir },
    stdio: 'ignore',
  });
  let chrome = null;
  let cdp = null;
  let failures = 0;

  const check = (name, ok, detail = '') => {
    if (!ok) failures++;
    console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ` — ${detail}` : ''}`);
  };

  try {
    const base = `http://127.0.0.1:${mockPort}`;
    for (let i = 0; i < 60; i++) {
      try {
        const res = await fetch(base + '/');
        if (res.ok) break;
      } catch {
        /* wait */
      }
      await sleep(100);
    }

    const isShell = chromeBin.includes('headless_shell') || chromeBin.includes('headless-shell');
    const chromeStderr = [];
    chrome = spawn(chromeBin, [
      ...(isShell ? [] : ['--headless=new']),
      '--no-sandbox',
      '--disable-gpu',
      `--remote-debugging-port=${cdpPort}`,
      `--user-data-dir=${userDataDir}`,
      '--window-size=1440,900',
      'about:blank',
    ], { stdio: ['ignore', 'ignore', 'pipe'] });
    chrome.stderr.on('data', (d) => chromeStderr.push(d.toString()));

    let pageTarget = null;
    for (let i = 0; i < 120; i++) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json();
        pageTarget = list.find((t) => t.type === 'page');
        if (pageTarget) break;
      } catch {
        /* wait */
      }
      await sleep(100);
    }
    if (!pageTarget) throw new Error(`Chrome CDP target did not appear (bin=${chromeBin}): ${chromeStderr.join('')}`);

    cdp = new CDP(pageTarget.webSocketDebuggerUrl);
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

    const pageErrors = [];
    cdp.on('Runtime.exceptionThrown', (p) => pageErrors.push(p.exceptionDetails?.text || 'exception'));

    await cdp.send('Page.navigate', { url: `${base}/__mock/login?next=/%23/overview` });
    await cdp.waitFor(() => !!document.querySelector('.page-window'));
    check('No stray desktop text when the Windows taskbar is absent', await cdp.eval(() =>
      [...document.getElementById('app').childNodes]
        .every((node) => node.nodeType !== Node.TEXT_NODE || !node.textContent.trim())));

    // 1. Theme meta & color-scheme (#37)
    const meta = await cdp.eval(() => ({
      cs: document.querySelector('meta[name="color-scheme"]')?.content,
      tc: document.querySelector('meta[name="theme-color"]')?.content,
    }));
    check('#37 color-scheme and theme-color are Platinum light', meta.cs === 'light' && meta.tc === '#ececec', JSON.stringify(meta));

    // 2. Dynamic desktop (1440) -> mobile (390) resize across ALL key routes (#36)
    const routes = ['overview', 'files', 'network', 'printers', 'storage', 'screen', 'sound', 'display', 'machine', 'recovery', 'devices', 'update'];
    for (const r of routes) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
      await cdp.eval((route) => { location.hash = `#/${route}`; }, r);
      await cdp.waitFor((route) => location.hash.startsWith(`#/${route}`) && !!document.querySelector('.page'), r);
      await sleep(220);

      // Shrink desktop -> 390x844
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
      await cdp.waitFor(() => document.documentElement.classList.contains('mac-narrow'));
      await sleep(150);

      const m = await cdp.eval(() => {
        const doc = document.documentElement;
        const nav = document.querySelector('.sidenav');
        const mnav = document.querySelector('.mobile-nav');
        const signout = [...document.querySelectorAll('.mb-whoami button, .mb-whoami a')].find((el) => /sign out/i.test(el.textContent || ''));
        const app = document.querySelector('.mb-app');
        const sr = signout ? signout.getBoundingClientRect() : null;
        const ar = app ? app.getBoundingClientRect() : null;
        const overlaps = !!(sr && ar && sr.width && ar.width && sr.left < ar.right && sr.right > ar.left && sr.top < ar.bottom && sr.bottom > ar.top);
        const ips = [...document.querySelectorAll('.ip-row code, .kv td code')];
        const tallIp = ips.some((el) => el.getBoundingClientRect().height > 32);
        return {
          sw: doc.scrollWidth,
          iw: window.innerWidth,
          navVisible: nav ? getComputedStyle(nav).display !== 'none' : false,
          mnavVisible: mnav ? getComputedStyle(mnav).display !== 'none' : false,
          overlaps,
          tallIp,
        };
      });
      check(`#36 390x844 layout & resize on #/${r}`, m.sw <= m.iw && !m.navVisible && m.mnavVisible && !m.overlaps && !m.tallIp, JSON.stringify(m));
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 320, height: 800, deviceScaleFactor: 1, mobile: true });
      await sleep(120);
      const narrow = await cdp.eval(() => document.documentElement.scrollWidth);
      check(`Platinum 320px layout on #/${r}`, narrow <= 320, String(narrow));
    }

    // Restore desktop width for functional checks
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 860, deviceScaleFactor: 1, mobile: false });
    await sleep(150);

    // 3. Stale wording + CPU checks (#38)
    await cdp.eval(() => { location.hash = '#/devices'; });
    await cdp.waitFor(() => /paired/i.test(document.body.innerText));
    const devText = await cdp.eval(() => document.body.innerText);
    check('#38 devices.js mentions Ctrl+Alt+Delete and Network & Web Access (not Recovery)',
      devText.includes('Ctrl+Alt+Delete') && !devText.includes('open RetroBoot Recovery'));

    await updatePrompts(cdp, check, 'Mac OS');
    const updText = await cdp.eval(() => document.body.innerText);
    check('#38 update.js removes stale downloads sign-in wording', !/signed in to RetroBoot downloads/i.test(updText));

    await cdp.eval(() => { location.hash = '#/machine'; });
    await cdp.waitFor(() => !!document.querySelector('.kv'));
    const machText = await cdp.eval(() => document.body.innerText);
    check('#38 machine.js shows CPU from API', machText.includes('PowerPC G4 (7400)'));

    // 4. Display & Input controls (#12, #38)
    await cdp.eval(() => { location.hash = '#/display'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-input-gamepad_mode'));
    const disp = await cdp.eval(() => {
      const gp = document.querySelector('#ctl-input-gamepad_mode');
      const ns = document.querySelector('#ctl-input-natural_scroll');
      const dpi = document.querySelector('#ctl-input-mouse_dpi');
      const gpText = gp ? gp.closest('.setting')?.innerText || '' : '';
      return {
        hasGamepad: !!gp,
        gpText,
        hasNatural: !!ns,
        dpiHint: dpi ? dpi.closest('.setting')?.innerText || '' : '',
      };
    });
    check('#12/#38 display.js renders Game controller, Natural scrolling, and 0 = automatic DPI hint',
      disp.hasGamepad && /Arrow keys/i.test(disp.gpText) && /WASD/i.test(disp.gpText) && disp.hasNatural && disp.dpiHint.includes('0 = automatic'), JSON.stringify(disp));

    // 5. Sound controls + Test Sound (#41)
    await cdp.eval(() => { location.hash = '#/sound'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-audio-startup_chime'));
    const soundRes = await cdp.eval(async () => {
      const hasChime = !!document.querySelector('#ctl-audio-startup_chime');
      const hasOut = !!document.querySelector('#ctl-audio-output');
      const btn = [...document.querySelectorAll('button')].find((b) => /Test Sound/i.test(b.textContent || ''));
      if (!btn) return { hasChime, hasOut, btn: false };
      btn.click();
      return { hasChime, hasOut, btn: true };
    });
    const soundToast = await cdp.waitFor(() => {
      const t = document.querySelector('.toast');
      return t ? t.innerText : '';
    });
    check('#41 sound.js renders Startup chime, Sound output, and Test Sound plays cleanly',
      soundRes.hasChime && soundRes.hasOut && soundRes.btn && /Played test sound/i.test(soundToast), JSON.stringify({ soundRes, soundToast }));

    // 6. Storage catalog OS groups, filter pills, tags, Recommended, Paused Resume, SHA-256 <details>, Fresh Install
    await cdp.eval(() => { location.hash = '#/storage'; });
    // Storage loads the Pippin catalog and checkpoints separately from Mac disks.
    await cdp.waitFor(() => !!document.querySelector('.catalog-item')
      && !!document.querySelector('.era-pill[data-os-pill="pippin"]')
      && !!document.querySelector('.cp'));
    const st = await cdp.eval(() => {
      const pills = [...document.querySelectorAll('.catalog-eras .era-pill')].map((b) => b.dataset.osPill);
      const os9Group = document.querySelector('.catalog-os-group[data-os-group="os9"]');
      const osxGroup = document.querySelector('.catalog-os-group[data-os-group="osx"]');
      const items = [...document.querySelectorAll('.catalog-item')];
      const deluxe = items.find((i) => i.innerText.includes('Deluxe v4'));
      const os921 = items.find((i) => i.innerText.includes('9.2.1'));
      const clean = items.find((i) => i.innerText.includes('Clean Install'));
      const openDetails = items.some((i) => i.querySelector('details.catalog-details[open]'));
      const hasFresh = [...document.querySelectorAll('.cp')].some((c) => c.innerText.includes('Fresh Install') && c.innerText.includes('Reset to Fresh Install'));
      const signedInStale = /stored sign-in/i.test(document.body.innerText);
      return {
        pills,
        os9Open: !!os9Group?.open,
        osxCollapsed: !!osxGroup && !osxGroup.open,
        os9InstalledBadge: !!(os9Group && /1 installed/.test(os9Group.querySelector('summary')?.innerText || '')),
        hasKidsBadge: !!deluxe?.querySelector('.badge-kids'),
        hasClassicBadge: !!(deluxe && /Classic/.test(deluxe.innerText)),
        hasHighlights: !!(deluxe && deluxe.querySelector('.catalog-highlights') && deluxe.innerText.includes('Kid Pix')),
        deluxeRecommended: !!(deluxe && /Recommended/.test(deluxe.innerText)),
        os921Recommended: !!(os921 && /Recommended/.test(os921.innerText)),
        hasPausedResume: !!(clean && /Paused/.test(clean.innerText) && /Resume/.test(clean.innerText)),
        shaCollapsed: !openDetails && items.some((i) => i.querySelector('details.catalog-details')),
        hasFresh,
        signedInStale,
      };
    });
    // Clicking the Mac OS X pill focuses and expands the Mac OS X group cleanly
    await cdp.eval(() => { document.querySelector('.catalog-eras .era-pill[data-os-pill="osx"]')?.click(); });
    await cdp.waitFor(() => {
      const grp = document.querySelector('.catalog-os-group[data-os-group="osx"]');
      return !!(grp && grp.open && grp.innerText.includes('Mac OS X 10.4 Tiger'));
    });
    await cdp.eval(() => { document.querySelector('.catalog-eras .era-pill[data-os-pill="all"]')?.click(); });
    await cdp.waitFor(() => !!document.querySelector('.catalog-os-group[data-os-group="os9"][open]'));
    check('Storage OS-group catalog pills, collapsible groups, tags, Recommended, Paused Resume, Fresh Install',
      st.pills.includes('all') && st.pills.includes('os9') && st.pills.includes('osx') && st.pills.includes('pippin')
        && st.os9Open && st.osxCollapsed && st.os9InstalledBadge
        && st.hasKidsBadge && st.hasClassicBadge && st.hasHighlights && st.deluxeRecommended && !st.os921Recommended
        && st.hasPausedResume && st.shaCollapsed && st.hasFresh && !st.signedInStale,
      JSON.stringify(st));

    // 7. Recovery Fresh Install checkpoint (#48)
    await cdp.eval(() => { location.hash = '#/recovery'; });
    await cdp.waitFor(() => document.body.innerText.includes('Reset to Fresh Install'));
    const recOk = await cdp.eval(() => {
      const btn = [...document.querySelectorAll('button')].find((b) => /Reset to Fresh Install/i.test(b.textContent || ''));
      return !!btn;
    });
    check('#48 Recovery surfaces Fresh Install Checkpoint reset', recOk);

    // 8. Files: preview PICT/PDF/Text + Download inside modal, folder .zip, Move, USB Eject, Dialog focus restoration (#38, #50, #53)
    await cdp.eval(() => { location.hash = '#/files'; });
    await cdp.waitFor(() => !!document.querySelector('.finder-list .fl-row') && !!document.querySelector('.usb-drive'));

    // Focus restoration check on New Folder dialog (#38)
    await cdp.eval(() => {
      const btn = [...document.querySelectorAll('.files-buttons button')].find((b) => b.textContent.includes('New Folder'));
      btn.focus();
      btn.click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="cancel"]').click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    const restoredLabel = await cdp.eval(() => document.activeElement?.textContent?.trim() || '');
    check('#38 Dialog restores focus cleanly to triggering button', restoredLabel.includes('New Folder'), restoredLabel);

    // Text preview lightbox ('Read Me')
    await cdp.eval(() => {
      const row = [...document.querySelectorAll('.fl-row')].find((r) => r.textContent.includes('Read Me'));
      row.click();
      [...document.querySelectorAll('.files-buttons button')].find((b) => b.textContent.trim() === 'Preview').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] .preview-text'));
    const txtPreview = await cdp.eval(() => document.querySelector('dialog.dlg[open] .preview-text').textContent);
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="close"]').click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    check('#38 Files SimpleText lightbox preview works', txtPreview.includes('Welcome to RetroBoot Share'));

    // PDF preview lightbox ('Drawing.pdf')
    await cdp.eval(() => {
      const row = [...document.querySelectorAll('.fl-row')].find((r) => r.textContent.includes('Drawing.pdf'));
      row.click();
      [...document.querySelectorAll('.files-buttons button')].find((b) => b.textContent.trim() === 'Preview').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] .preview-pdf'));
    const pdfHasDl = await cdp.eval(() => !!document.querySelector('dialog.dlg[open] button[value="download"]'));
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="close"]').click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    check('#50 Files PDF lightbox preview + Download button', pdfHasDl);

    // PICT preview lightbox ('Pictures' -> 'Sketch.pict')
    await cdp.eval(() => {
      const picRow = [...document.querySelectorAll('.fl-row')].find((r) => r.textContent.includes('Pictures'));
      picRow.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    });
    await cdp.waitFor(() => [...document.querySelectorAll('.fl-row')].some((r) => r.textContent.includes('Sketch.pict')));
    await cdp.eval(() => {
      const pict = [...document.querySelectorAll('.fl-row')].find((r) => r.textContent.includes('Sketch.pict'));
      pict.click();
      [...document.querySelectorAll('.files-buttons button')].find((b) => b.textContent.trim() === 'Preview').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] .preview-img'));
    const imgLoaded = await cdp.waitFor(() => {
      const img = document.querySelector('dialog.dlg[open] .preview-img');
      return img && img.complete && img.naturalWidth > 0;
    });
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="close"]').click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    check('#38 Files Apple PICT preview converts to PNG and renders in lightbox', !!imgLoaded);

    // Folder zip endpoint + Move + USB eject (#38, #53)
    const zipStatus = await cdp.eval(async () => (await fetch('/api/v1/files/zip?path=Pictures')).status);
    check('#38 Files folder .zip download returns 200', zipStatus === 200);

    await cdp.eval(() => {
      document.querySelector('button[aria-label="Folder"]')?.value;
      [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Enclosing Folder')).click();
    });
    await cdp.waitFor(() => [...document.querySelectorAll('.fl-row')].some((r) => r.textContent.includes('Old Projects')));
    await cdp.eval(() => {
      const row = [...document.querySelectorAll('.fl-row')].find((r) => r.textContent.includes('Drawing.pdf'));
      row.click();
      [...document.querySelectorAll('.files-buttons button')].find((b) => b.textContent.trim() === 'Move…').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] select'));
    await cdp.eval(() => {
      const sel = document.querySelector('dialog.dlg[open] select');
      sel.value = 'Old Projects';
      document.querySelector('dialog.dlg[open] button[value="ok"]').click();
    });
    await cdp.waitFor(() => ![...document.querySelectorAll('.fl-row')].some((r) => r.textContent.includes('Drawing.pdf')));
    check('#38 Files Move moves Drawing.pdf into Old Projects', fs.existsSync(path.join(shareDir, 'Old Projects', 'Drawing.pdf')));

    await cdp.eval(() => {
      [...document.querySelectorAll('.usb-drive button')].find((b) => b.textContent.includes('Eject USB')).click();
    });
    await cdp.waitFor(() => !document.querySelector('.usb-drive'));
    check('#53 Files Eject USB ejects mounted drive cleanly', true);

    // 9. Print-to-PDF toast notification + 1-click preview (#50)
    await cdp.eval(() => { location.hash = '#/overview'; });
    await cdp.waitFor(() => location.hash.startsWith('#/overview'));
    await fetch(`${base}/__mock/action?do=print-pdf&json=1`, { method: 'POST' });
    const toastHasPreview = await cdp.waitFor(() => {
      const t = [...document.querySelectorAll('.toast')].find((x) => x.innerText.includes('Printed Drawing'));
      return t && !!t.querySelector('button');
    }, null, 6000);
    await cdp.eval(() => {
      const t = [...document.querySelectorAll('.toast')].find((x) => x.innerText.includes('Printed Drawing'));
      t.querySelector('button').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] .preview-pdf'));
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="close"]').click());
    check('#50 Print-to-PDF toast shows and Preview opens PDF lightbox', !!toastHasPreview);

    // 10. Screen Sound toggle + Game Keys toolbar (#38)
    await cdp.eval(() => { location.hash = '#/screen'; });
    await cdp.waitFor(() => !!document.querySelector('.screen-toolbar'));
    const screenBtns = await cdp.eval(() => {
      const snd = [...document.querySelectorAll('.screen-toolbar button')].find((b) => b.textContent.includes('Sound:'));
      const gbtn = [...document.querySelectorAll('.screen-toolbar button')].find((b) => b.textContent.includes('Game Keys'));
      const gb = document.querySelector('.screen-gamebar');
      return {
        hasSound: !!snd,
        soundPressed0: snd?.getAttribute('aria-pressed'),
        hasGameBtn: !!gbtn,
        hasGamebar: !!gb,
        dpadKeys: gb ? gb.querySelectorAll('.game-dpad .game-key').length : 0,
        actionKeys: gb ? gb.querySelectorAll('.game-actions .game-key').length : 0,
      };
    });
    check('#38 Screen toolbar has Sound mute toggle and collapsible Game Keys D-pad/actions',
      screenBtns.hasSound && screenBtns.soundPressed0 === 'false' && screenBtns.hasGameBtn && screenBtns.dpadKeys === 4 && screenBtns.actionKeys === 3,
      JSON.stringify(screenBtns));

    // 11. Network page rework: quick-jump strip, Modern Web Helper first on right column, and bypass whitelist
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await cdp.eval(() => { location.hash = '#/network'; });
    await cdp.waitFor(() => !!document.querySelector('#net-webhelper .wb-add-row'));
    const netCheck = await cdp.eval(() => {
      const jump = document.querySelector('.net-jump');
      const wh = document.querySelector('#net-webhelper');
      const guest = document.querySelector('#net-guest');
      const whRect = wh?.getBoundingClientRect();
      const guestRect = guest?.getBoundingClientRect();
      return {
        jumpCount: jump ? jump.querySelectorAll('button').length : 0,
        whAboveGuest: !!(whRect && guestRect && whRect.top < guestRect.top),
        hasBypassInput: !!document.querySelector('#net-webhelper .wb-add-row input'),
      };
    });
    await cdp.eval(() => {
      const inp = document.querySelector('#net-webhelper .wb-add-row input');
      inp.value = 'https://vintage.example.org/test';
      const addBtn = [...document.querySelectorAll('#net-webhelper .wb-add-row button')].find((b) => b.textContent === 'Add');
      addBtn.click();
    });
    await cdp.waitFor(() => [...document.querySelectorAll('#net-webhelper .wb-host')].some((el) => el.textContent === 'vintage.example.org'));
    const hasAdded = await cdp.eval(() => [...document.querySelectorAll('#net-webhelper .wb-host')].some((el) => el.textContent === 'vintage.example.org'));
    await cdp.eval(() => {
      const btn = document.querySelector('button[aria-label="Remove vintage.example.org from whitelist"]');
      btn?.click();
    });
    await cdp.waitFor(() => ![...document.querySelectorAll('#net-webhelper .wb-host')].some((el) => el.textContent === 'vintage.example.org'));
    check('3.2.0 Network quick-jump, Web Helper top order, and bypass whitelist work',
      netCheck.jumpCount >= 5 && netCheck.whAboveGuest && netCheck.hasBypassInput && hasAdded,
      JSON.stringify({ ...netCheck, hasAdded }));

    // 12. Printers page: starts on by default (printer.enabled=true), checkmark toggles it off/on, discover, add by address, switch target, print test page, recent job, remove printer
    await cdp.eval(() => { location.hash = '#/printers'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="discover-printers"]') && !!document.querySelector('[data-focus-key="enable-mac-printing"]'));

    const printerInit = await cdp.eval(() => ({
      checked: document.querySelector('[data-focus-key="enable-mac-printing"]')?.checked,
      testDisabled: document.querySelector('[data-focus-key="test-mac-printer"]')?.disabled,
    }));
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="enable-mac-printing"]').click();
    });
    await cdp.waitFor(() => document.querySelector('[data-focus-key="enable-mac-printing"]')?.checked === false
      && document.querySelector('[data-focus-key="test-mac-printer"]')?.disabled === true);
    const printerToggledOff = await cdp.eval(() => ({
      checked: document.querySelector('[data-focus-key="enable-mac-printing"]')?.checked,
      testDisabled: document.querySelector('[data-focus-key="test-mac-printer"]')?.disabled,
    }));
    check('Printers page starts enabled by default with Test Printer active, and toggling off disables it',
      printerInit.checked === true && printerInit.testDisabled === false && printerToggledOff.checked === false && printerToggledOff.testDisabled === true,
      JSON.stringify({ printerInit, printerToggledOff }));

    await cdp.eval(() => {
      document.querySelector('[data-focus-key="enable-mac-printing"]').click();
    });
    await cdp.waitFor(() => document.querySelector('[data-focus-key="enable-mac-printing"]')?.checked === true
      && document.querySelector('[data-focus-key="test-mac-printer"]')?.disabled === false);

    // Click Find Nearby & USB Printers
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="discover-printers"]').click();
    });
    await cdp.waitFor(() => document.body.innerText.includes('Brother HL-L2350DW'));

    // Add printer via Add Printer by Address...
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="add-printer-manual"]').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const inputs = [...dlg.querySelectorAll('input[type="text"]')];
      inputs[0].value = 'Studio_Color_Laser';
      inputs[1].value = '192.168.1.99';
      inputs[1].dispatchEvent(new Event('input', { bubbles: true }));
      const chk = dlg.querySelector('input[type="checkbox"]');
      chk.checked = false;
      dlg.querySelector('button[value="ok"]').click();
    });
    // The success toast can arrive before the refreshed printer list.
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]')
      && !!document.querySelector('[data-focus-key="use-printer-Studio_Color_Laser"]'));

    // Switch target with Use for Mac
    await cdp.eval(() => {
      const btn = document.querySelector('[data-focus-key="use-printer-Studio_Color_Laser"]');
      btn.click();
    });
    await cdp.waitFor(() => document.querySelector('[data-focus-key="printer-target"]')?.value === 'cups:Studio_Color_Laser');

    // Print test page (Test Mac Printer) and verify recent job renders
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="test-mac-printer"]').click();
    });
    await cdp.waitFor(() => document.body.innerText.includes('RetroBoot Test Page') && document.body.innerText.includes('Studio_Color_Laser'));

    // Remove the newly added printer cleanly
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="remove-printer-Studio_Color_Laser"]').click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    await cdp.eval(() => {
      document.querySelector('dialog.dlg[open] button[value="ok"]').click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && !document.querySelector('[data-focus-key="remove-printer-Studio_Color_Laser"]'));
    const printerAfterRemove = await cdp.eval(() => ({
      target: document.querySelector('[data-focus-key="printer-target"]')?.value,
      hasJob: document.body.innerText.includes('RetroBoot Test Page'),
    }));
    check('Printers page discover, manual add, switch target, test page, recent job, and remove work',
      printerAfterRemove.target === 'pdf' && printerAfterRemove.hasJob,
      JSON.stringify(printerAfterRemove));

    // 13. 3.4.0 delighters: transfer speed/ETA formatters & Web quick-detect timezone button
    await cdp.eval(() => { location.hash = '#/machine'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-system-timezone'));
    const tzButtonOk = await cdp.eval(async () => {
      const { formatSpeed, formatEta, formatTransferText } = await import('/js/util.js');
      const spd = formatSpeed(14.2 * 1024 * 1024);
      const eta = formatEta(125);
      const txt = formatTransferText('Uploading test.rbu…', {
        fraction: 0.5,
        loaded: 50 * 1000 * 1000,
        total: 100 * 1000 * 1000,
        speed: 10 * 1024 * 1024,
        eta: 5,
      });
      const sel = document.querySelector('#ctl-system-timezone');
      const btn = document.querySelector('[data-focus-key="use-browser-tz"]');
      const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
      let matchedOnClick = false;
      if (btn && browserTz) {
        const before = sel.value;
        btn.click();
        matchedOnClick = btn.closest('.setting-tz-detect')?.hidden === true && (sel.value !== before || sel.selectedOptions[0]?.textContent?.includes(browserTz.split('/').pop().replace(/_/g, ' ')));
      }
      return {
        spd,
        eta,
        txt,
        hasBtnOrMatches: Boolean(btn || !browserTz),
        matchedOnClick: btn ? matchedOnClick : true,
      };
    });
    check('3.4.0 transfer speed/ETA helpers and Web device time zone quick-detect work',
      tzButtonOk.spd === '14.2 MB/s'
        && tzButtonOk.eta === '2m 05s left'
        && tzButtonOk.txt.includes('10.0 MB/s')
        && tzButtonOk.txt.includes('5 s left')
        && tzButtonOk.hasBtnOrMatches
        && tzButtonOk.matchedOnClick,
      JSON.stringify(tzButtonOk));

    // 14. 4.0.0 Web UI: MIT pippin/powermac_g5 icons, G5 switcher & ROM modal, Pippin Storage manager, Game Controllers
    const iconSvgCheck = await cdp.eval(async () => {
      const { pixelIcon } = await import('/js/icons.js');
      const { builtinIconSvg, bundleIcon } = await import('/js/platinum.js');
      async function renders(name) {
        const slot = document.createElement('div');
        slot.innerHTML = builtinIconSvg(name, 32);
        if (!slot.querySelector('svg path[d]')) return false;
        slot.innerHTML = pixelIcon(name, 32);
        const expected = bundleIcon(name, 32);
        if (!expected) return !!slot.querySelector(`svg[data-platinum-icon="${name}"] path[d]`);
        const image = slot.querySelector('img.pt-icon');
        if (image?.getAttribute('src') !== expected.src) return false;
        await image.decode();
        return image.naturalWidth === expected.px && image.naturalHeight === expected.px;
      }
      return { pipOk: await renders('pippin'), g5Ok: await renders('powermac_g5') };
    });
    check('Pippin and Power Mac G5 icons render with the active theme and fallback', iconSvgCheck.pipOk && iconSvgCheck.g5Ok, JSON.stringify(iconSvgCheck));

    await cdp.eval(() => { location.hash = '#/devices'; });
    await cdp.waitFor(() => document.body.innerText.includes('Bluetooth & USB Game Controllers') && document.body.innerText.includes('8BitDo Pro 2'));
    const dev400 = await cdp.eval(() => ({
      hasCtrlTitle: document.body.innerText.includes('Bluetooth & USB Game Controllers'),
      hasPad: document.body.innerText.includes('8BitDo Pro 2'),
      hasAppleJackLink: [...document.querySelectorAll('button, a')].some((el) => /AppleJack/i.test(el.textContent || '')),
    }));
    check('4.0.0 devices.js shows Bluetooth & USB Game Controllers with live controller & AppleJack link',
      dev400.hasCtrlTitle && dev400.hasPad && dev400.hasAppleJackLink,
      JSON.stringify(dev400));

    await cdp.eval(() => { location.hash = '#/storage'; });
    await cdp.waitFor(() => document.body.innerText.includes('Apple Pippin Console & Games') && document.body.innerText.includes('Super Marathon'));
    const stor400 = await cdp.eval(() => {
      const reg = document.querySelector('select[aria-label="Filter Pippin games by region"]');
      const regionValues = reg ? [...reg.options].map((o) => o.value) : [];
      let japanFiltered = false;
      if (reg) {
        reg.value = 'japan';
        reg.dispatchEvent(new Event('change', { bubbles: true }));
        japanFiltered = document.body.innerText.includes('Gundam Tactics') && !document.body.innerText.includes('Super Marathon');
        reg.value = 'all';
        reg.dispatchEvent(new Event('change', { bubbles: true }));
      }
      return {
        hasPippinWin: document.body.innerText.includes('Apple Pippin Console & Games'),
        hasKinka: document.body.innerText.includes('Kinka 1.3'),
        hasSearch: !!document.querySelector('input[aria-label="Search Pippin games"]'),
        hasRegion: !!reg,
        regionValues,
        japanFiltered,
        hasTigerCat: document.body.innerText.includes('Mac OS X 10.4 Tiger'),
      };
    });
    check('4.0.0 storage.js renders Apple Pippin Console & Games browser, usa/japan/europe/other filter, + OS X Tiger catalog entry',
      stor400.hasPippinWin && stor400.hasKinka && stor400.hasSearch && stor400.hasRegion
        && ['all', 'usa', 'japan', 'europe', 'other'].every((v) => stor400.regionValues.includes(v))
        && stor400.japanFiltered && stor400.hasTigerCat,
      JSON.stringify(stor400));

    // Switch startup machine to Power Mac G5 OS X 10.4 Tiger in #/machine & open Radeon ROM modal
    await cdp.eval(() => { location.hash = '#/machine'; });
    await cdp.waitFor(() => !!document.querySelector('#setting-machine-active'));
    await cdp.eval(() => {
      const sel = document.querySelector('#ctl-machine-active');
      if (sel && sel.tagName === 'SELECT') {
        const opt = [...sel.options].find((o) => /10\.4|Tiger/i.test(o.textContent || ''));
        if (opt) {
          sel.value = opt.value;
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
      } else {
        const lbl = [...document.querySelectorAll('#setting-machine-active label.radio')].find((l) => /10\.4|Tiger/i.test(l.textContent || ''));
        lbl?.querySelector('input')?.click();
      }
    });
    await cdp.waitFor(() => !!document.querySelector('#ctl-machine-g5_cpus') && !!document.querySelector('[data-focus-key="switch-g4-g5"]'));
    const mach400 = await cdp.eval(() => ({
      hasG5Cpus: !!document.querySelector('#ctl-machine-g5_cpus'),
      hasG5Ram: !!document.querySelector('#ctl-machine-g5_ram_mb'),
      hasSwitchBtn: [...document.querySelectorAll('button')].some((b) => /Switch to Power Mac G4/i.test(b.textContent || '')),
      hasRomBtn: [...document.querySelectorAll('button')].some((b) => /Download \/ Upload Radeon ROM/i.test(b.textContent || '')),
    }));
    await cdp.eval(() => {
      [...document.querySelectorAll('button')].find((b) => /Download \/ Upload Radeon ROM/i.test(b.textContent || ''))?.click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    const romDlgOk = await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const dlBtn = dlg?.querySelector('button[value="download"]');
      const chk = dlg?.querySelector('input[type="checkbox"]');
      const before = dlBtn ? dlBtn.disabled : null;
      if (chk) { chk.checked = true; chk.dispatchEvent(new Event('change', { bubbles: true })); }
      const after = dlBtn ? dlBtn.disabled : null;
      return { hasText: /copyright notice/i.test(dlg?.innerText || ''), before, after };
    });
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="close"], dialog.dlg[open] button[value="cancel"]')?.click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    check('4.0.0 machine.js shows Power Mac G5 controls, G4/G5 switcher, and Copyright-gated Radeon ROM modal',
      mach400.hasG5Cpus && mach400.hasG5Ram && mach400.hasSwitchBtn && mach400.hasRomBtn && romDlgOk.hasText && romDlgOk.before === true && romDlgOk.after === false,
      JSON.stringify({ mach400, romDlgOk }));

    // Check #/display G5 Graphics card & host GPU status + AppleJack editor
    await cdp.eval(() => { location.hash = '#/display'; });
    // A pending Tiger selection changes the configuration controls only.
    // The live status should keep showing the G4 until the guest switches.
    await cdp.waitFor(() => !!document.querySelector('#ctl-display-g5_graphics') && document.body.innerText.includes('ATI software in Mac OS'));
    const disp400 = await cdp.eval(async () => {
      const { store, emit } = await import('/js/store.js');
      const active = store.status.guest;
      const stillG4 = !document.body.innerText.includes('Host GPU acceleration');
      try {
        store.status.guest = { ...active, machine: 'osx104', guest_os: 'macosx-10.4', family: 'powermac-g5' };
        emit('status', store.status);
        return {
          stillG4,
          hasAcceleration: document.body.innerText.includes('Host GPU acceleration'),
          hasG5Gfx: !!document.querySelector('#ctl-display-g5_graphics'),
          hasG5Gl: !!document.querySelector('#ctl-display-g5_gl_mode'),
          hasG5Card: document.body.innerText.includes('G5 graphics card'),
          hasGpuStatus: document.body.innerText.includes('AMD Radeon 890M'),
          hasAppleJack: document.body.innerText.includes('AppleJack Pippin Controller'),
          hasStickMode: !!document.querySelector('#ctl-input-pippin_stick_mode'),
          ajRows: [...document.querySelectorAll('.aj-table tbody tr')].map((tr) => [...tr.children].map((c) => c.textContent.trim())),
          ajWide: (() => { const t = document.querySelector('.aj-table-wrap'); return t ? t.scrollWidth > t.clientWidth + 1 : null; })(),
        };
      } finally {
        store.status.guest = active;
        emit('status', store.status);
      }
    });
    check('4.0.0 display.js renders Power Mac G5 graphics controls, host GPU, and AppleJack controller mapping',
      disp400.stillG4 && disp400.hasAcceleration && disp400.hasG5Gfx && disp400.hasG5Gl && disp400.hasG5Card && disp400.hasGpuStatus && disp400.hasAppleJack && disp400.hasStickMode,
      JSON.stringify(disp400));
    check('#14 display.js AppleJack button chart: AppleJack -> controller -> keyboard rows',
      disp400.ajRows.length === 12 && JSON.stringify(disp400.ajRows[1]) === JSON.stringify(['Red (bottom)', 'A / Cross', 'Z'])
        && JSON.stringify(disp400.ajRows[0]) === JSON.stringify(['D-Pad', 'D-Pad', 'Arrow keys']) && disp400.ajWide === false,
      JSON.stringify({ ajRows: disp400.ajRows, ajWide: disp400.ajWide }));

    // Check #/machine CPU speed limit int enum selection, apply, and In Use Now summary
    await cdp.eval(() => { location.hash = '#/machine'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-machine-cpu_limit') && !!document.querySelector('.kv'));
    await cdp.eval(() => document.querySelector('[data-focus-key="bar-discard"]')?.click());
    await cdp.waitFor(() => !document.querySelector('[data-focus-key="bar-discard"]'));
    const cpuSelOk = await cdp.eval(() => {
      const sel = document.querySelector('#ctl-machine-cpu_limit');
      if (!sel) return { hasSel: false };
      const opts = [...sel.options].map((o) => o.textContent.trim());
      const idx50 = [...sel.options].findIndex((o) => o.textContent.includes('50% CPU'));
      if (idx50 < 0) return { hasSel: true, opts, idx50 };
      sel.selectedIndex = idx50;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      return { hasSel: true, opts, idx50 };
    });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="bar-apply"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="bar-apply"]')?.click());
    await cdp.waitFor(() => {
      const sel = document.querySelector('#ctl-machine-cpu_limit');
      return (document.querySelector('.kv')?.innerText || '').includes('50% CPU') && sel && !sel.disabled;
    });
    const cpuApplied = await cdp.eval(() => ({
      kvText: document.querySelector('.kv')?.innerText || '',
      selIdx: document.querySelector('#ctl-machine-cpu_limit')?.selectedIndex,
    }));
    await cdp.eval(() => {
      const sel = document.querySelector('#ctl-machine-cpu_limit');
      if (sel) {
        sel.selectedIndex = 0;
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="bar-apply"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="bar-apply"]')?.click());
    await cdp.waitFor(() => {
      const sel = document.querySelector('#ctl-machine-cpu_limit');
      return (document.querySelector('.kv')?.innerText || '').includes('Full speed (no limit)') && sel && !sel.disabled;
    });
    check('Issue #3 machine.js cpu_limit renders, selects, saves int enum, and updates In Use Now',
      cpuSelOk.hasSel && cpuSelOk.idx50 >= 0 && cpuApplied.kvText.includes('50% CPU') && cpuApplied.selIdx === cpuSelOk.idx50,
      JSON.stringify({ cpuSelOk, cpuApplied }));

    // ---- Wave 2: Live CD-ROM, Additional Hard Drives & Port Forwarding (Platinum) ----
    await cdp.eval(() => { location.hash = '#/storage'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="cd-swap"]') && !!document.querySelector('[data-focus-key="ed-machine"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-swap"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] select'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const sel = dlg.querySelector('select');
      const opt = [...sel.options].find((o) => o.value === 'Myst.toast');
      if (opt) sel.value = opt.value;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && document.querySelector('.cdrom-panel')?.innerText.includes('Myst'));
    await cdp.eval(async () => {
      await fetch('/__mock/action?do=lock-tray', { method: 'POST', headers: { Accept: 'application/json' } });
    });
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-eject"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="cd-force-eject"]'));
    const hasForceEject = await cdp.eval(() => !!document.querySelector('[data-focus-key="cd-force-eject"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-force-eject"]')?.click());
    await cdp.waitFor(() => !document.querySelector('[data-focus-key="cd-force-eject"]') && document.querySelector('[data-focus-key="cd-eject"]')?.disabled === true);
    // Test Force Replace when tray is locked during Swap Disc
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-swap"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] select'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const sel = dlg.querySelector('select');
      const opt = [...sel.options].find((o) => o.value === 'Myst.toast');
      if (opt) sel.value = opt.value;
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && document.querySelector('.cdrom-panel')?.innerText.includes('Myst'));
    await cdp.eval(async () => {
      await fetch('/__mock/action?do=lock-tray', { method: 'POST', headers: { Accept: 'application/json' } });
    });
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-swap"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] select'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const sel = dlg.querySelector('select');
      const opt = [...sel.options].find((o) => o.value === 'Speedometer.iso');
      if (opt) sel.value = opt.value;
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && !!document.querySelector('[data-focus-key="cd-force-replace"]'));
    const cdLockedOk = await cdp.eval(() => ({
      hasForceEject: true,
      hasForceReplace: !!document.querySelector('[data-focus-key="cd-force-replace"]'),
    }));
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-force-replace"]')?.click());
    await cdp.waitFor(() => !document.querySelector('[data-focus-key="cd-force-replace"]') && document.querySelector('.cdrom-panel')?.innerText.includes('Speedometer'));
    await cdp.eval(() => document.querySelector('[data-focus-key="cd-eject"]')?.click());
    await cdp.waitFor(() => document.querySelector('[data-focus-key="cd-eject"]')?.disabled === true);
    check('Platinum #/storage Live CD-ROM swaps live, handles 409 tray-locked inline (Force Eject & Force Replace)',
      hasForceEject && cdLockedOk.hasForceReplace, JSON.stringify(cdLockedOk));

    // Additional Hard Drives: Pippin unsupported gate, blank add on os904, attach from #/files, remove on #/storage
    await cdp.eval(() => {
      const sel = document.querySelector('[data-focus-key="ed-machine"]');
      sel.value = 'pippin0';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await cdp.waitFor(() => document.body.innerText.includes('Additional hard drives are not supported'));
    const pippinGateOk = await cdp.eval(() => !document.querySelector('[data-focus-key="extra-disk-add"]'));
    await cdp.eval(() => {
      const sel = document.querySelector('[data-focus-key="ed-machine"]');
      sel.value = 'os904';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="extra-disk-add"]') && !document.querySelector('[data-focus-key="extra-disk-add"]').disabled);
    await cdp.eval(() => document.querySelector('[data-focus-key="extra-disk-add"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] input[type="text"]'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const inp = dlg.querySelector('input[type="text"]');
      inp.value = 'Work.img';
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && document.querySelector('.extra-disk-list')?.innerText.includes('Work.img'));

    fs.writeFileSync(path.join(shareDir, 'DiskCopy.img'), Buffer.alloc(4096));
    await cdp.eval(() => { location.hash = '#/files'; });
    await cdp.waitFor(() => [...document.querySelectorAll('.fl-row')].some((r) => (r.dataset.path || '').includes('DiskCopy.img')));
    await cdp.eval(() => {
      const row = [...document.querySelectorAll('.fl-row')].find((r) => (r.dataset.path || '').includes('DiskCopy.img'));
      row?.click();
    });
    await cdp.waitFor(() => [...document.querySelectorAll('button')].some((b) => /Attach as Extra Drive/i.test(b.textContent || '')));
    await cdp.eval(() => {
      const btn = [...document.querySelectorAll('button')].find((b) => /Attach as Extra Drive/i.test(b.textContent || ''));
      btn?.click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] select'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const sel = dlg.querySelector('select');
      const opt = [...sel.options].find((o) => o.value === 'os904');
      if (opt) sel.value = opt.value;
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    await cdp.eval(() => { location.hash = '#/storage'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="ed-machine"]'));
    await cdp.eval(() => {
      const sel = document.querySelector('[data-focus-key="ed-machine"]');
      sel.value = 'os904';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await cdp.waitFor(() => document.querySelector('.extra-disk-list')?.innerText.includes('DiskCopy.img') && document.querySelector('.extra-disk-list')?.innerText.includes('Work.img'));
    await cdp.eval(() => document.querySelector('[data-focus-key="extra-remove-Work.img"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] input[type="checkbox"]'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const chk = dlg.querySelector('input[type="checkbox"]');
      if (chk) { chk.checked = true; chk.dispatchEvent(new Event('change', { bubbles: true })); }
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && !document.querySelector('.extra-disk-list')?.innerText.includes('Work.img'));
    await cdp.eval(() => document.querySelector('[data-focus-key="extra-remove-DiskCopy.img"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open] input[type="checkbox"]'));
    await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const chk = dlg.querySelector('input[type="checkbox"]');
      if (chk) { chk.checked = true; chk.dispatchEvent(new Event('change', { bubbles: true })); }
      dlg.querySelector('button[value="ok"]')?.click();
    });
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]') && !document.querySelector('.extra-disk-list')?.innerText.includes('DiskCopy.img'));
    check('Platinum #/storage & #/files Additional Hard Drives gate Pippin, create blank, attach from Files, and remove',
      pippinGateOk, JSON.stringify({ pippinGateOk }));

    // Port Forwarding (#/network): client validation, add/save/display, remove
    await cdp.eval(() => { location.hash = '#/network'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="pf-details"]'));
    await cdp.eval(() => {
      const det = document.querySelector('[data-focus-key="pf-details"]');
      if (!det.open) det.querySelector('summary')?.click();
    });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="pf-add"]'));
    const pfChecks = await cdp.eval(() => {
      const hp = document.querySelector('[data-focus-key="pf-host-port"]');
      const gp = document.querySelector('[data-focus-key="pf-guest-port"]');
      const add = document.querySelector('[data-focus-key="pf-add"]');
      const errEl = document.querySelector('.pf-extras .field-error');
      hp.value = '80'; gp.value = '80'; add.click();
      const lowPortErr = !errEl.hidden && /1024/.test(errEl.textContent);
      hp.value = '8443'; gp.value = '443'; add.click();
      const reservedErr = !errEl.hidden && /reserved/i.test(errEl.textContent);
      hp.value = '8080'; gp.value = '80'; add.click();
      const addedText = document.querySelector('.pf-list')?.innerText || '';
      hp.value = '8080'; gp.value = '81'; add.click();
      const dupErr = !errEl.hidden && /already forwarded/i.test(errEl.textContent);
      return { lowPortErr, reservedErr, addedOk: addedText.includes(':8080') && addedText.includes(':80'), dupErr };
    });
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="bar-apply-later"]')?.click();
    });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="bar-discard-pending"]:enabled')
      && document.body.innerText.includes('will take effect after'));
    const pfSaved = await cdp.eval(() => ({
      hasPending: document.body.innerText.includes('will take effect after'),
      rowCount: document.querySelectorAll('.pf-list .pf-row').length,
    }));
    await cdp.eval(() => {
      const rm = document.querySelector('.pf-list .pf-row button');
      rm?.click();
    });
    await cdp.waitFor(() => document.querySelectorAll('.pf-list .pf-row').length === 0
      && !!document.querySelector('[data-focus-key="bar-apply-later"]:enabled, [data-focus-key="bar-apply"]:enabled'));
    await cdp.eval(() => {
      document.querySelector('[data-focus-key="bar-apply"]:enabled, [data-focus-key="bar-apply-later"]:enabled').click();
    });
    await cdp.waitFor(() => !document.querySelector('.changes-bar .is-dirty, [data-focus-key="bar-discard"]'));
    check('Platinum #/network Port Forwarding validates <1024, reserved, duplicates, saves rule, and removes cleanly',
      pfChecks.lowPortErr && pfChecks.reservedErr && pfChecks.addedOk && pfChecks.dupErr && pfSaved.hasPending && pfSaved.rowCount === 1,
      JSON.stringify({ pfChecks, pfSaved }));

    // ---- RetroBoot 7.0 Windows 98 theme + Windows-aware UX checks --------
    await cdp.eval(async () => {
      await fetch('/__mock/action?do=win98-startup', { method: 'POST', headers: { Accept: 'application/json' } });
    });
    await cdp.waitFor(() => document.documentElement.classList.contains('win98') && !document.documentElement.classList.contains('pt'), null, 10000);
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.eval(() => { location.hash = '#/overview'; });
    await cdp.waitFor(() => document.body.innerText.includes('Restart Windows') && !!document.querySelector('.win98-taskbar'));

    const winThemeOk = await cdp.eval(() => {
      const bodyBg = getComputedStyle(document.body).backgroundColor;
      const tb = document.querySelector('.win98-taskbar');
      const sb = document.querySelector('.win98-start-btn');
      const tray = document.querySelector('.win98-tray');
      const clk = document.querySelector('.win98-tray-clock');
      const titleBg = getComputedStyle(document.querySelector('.page-window .doc-title')).backgroundImage;
      const statusbar = document.querySelector('.page-window .win98-statusbar');
      const cs = document.querySelector('meta[name="color-scheme"]')?.content;
      const tc = document.querySelector('meta[name="theme-color"]')?.content;
      const text = document.body.innerText;
      return {
        bodyBg,
        hasTaskbar: !!tb && tb.getBoundingClientRect().height > 20,
        hasStartBtn: !!sb && /Start/.test(sb.textContent || ''),
        hasTray: !!tray && !!clk && clk.textContent.trim().length > 0,
        hasBlueGradient: /linear-gradient/i.test(titleBg) && /0, 0, 128|16, 132, 208/.test(titleBg),
        hasStatusbar: !!statusbar && statusbar.textContent.includes('Windows'),
        cs,
        tc,
        hasWinOverview: text.includes('Restart Windows') && text.includes('Shut Down Windows') && text.includes('Start → Shut Down') && text.includes('Use Windows from This Browser'),
        noStaleMacOverview: !text.includes('Restart Mac OS') && !text.includes('Special menu'),
      };
    });
    check('7.0.0 Win98 theme switches live, renders #008080 desktop, gradient titlebar, taskbar, tray, statusbar & Windows Overview',
      winThemeOk.bodyBg === 'rgb(0, 128, 128)' && winThemeOk.hasTaskbar && winThemeOk.hasStartBtn && winThemeOk.hasTray
        && winThemeOk.hasBlueGradient && winThemeOk.hasStatusbar && winThemeOk.tc === '#008080'
        && winThemeOk.hasWinOverview && winThemeOk.noStaleMacOverview,
      JSON.stringify(winThemeOk));

    // Start Menu open/close check
    await cdp.eval(() => document.querySelector('.win98-start-btn')?.click());
    await cdp.waitFor(() => {
      const m = document.querySelector('#win98-start-menu');
      return !!m && !m.hidden;
    });
    const startMenuOk = await cdp.eval(() => {
      const m = document.querySelector('#win98-start-menu');
      const banner = m?.querySelector('.win98-start-banner-text')?.textContent || '';
      const txt = m?.innerText || '';
      return {
        open: !!m && !m.hidden,
        hasBanner: banner.trim() === document.querySelector('.nav-foot .muted')?.textContent,
        hasPrograms: txt.includes('Programs'),
        hasSettings: txt.includes('Settings'),
        hasCad: txt.includes('Send Ctrl+Alt+Delete'),
        hasShutdown: txt.includes('Shut Down Windows'),
      };
    });
    await cdp.eval(() => document.querySelector('.win98-start-btn')?.click());
    await cdp.waitFor(() => document.querySelector('#win98-start-menu')?.hidden === true);
    check('Win98 Start Menu shows the host version, Programs/Settings, Send Ctrl+Alt+Delete & Shut Down Windows',
      startMenuOk.open && startMenuOk.hasBanner && startMenuOk.hasPrograms && startMenuOk.hasSettings && startMenuOk.hasCad && startMenuOk.hasShutdown,
      JSON.stringify(startMenuOk));

    const keys = await cdp.eval(() => {
      const start = document.querySelector('.win98-start-btn');
      const press = (key) => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
      start.focus();
      press('ArrowDown');
      press('ArrowDown');
      const settings = document.activeElement;
      press('ArrowRight');
      const submenu = document.activeElement.closest('.win98-start-submenu');
      const opened = settings.textContent.includes('Settings') && submenu?.getBoundingClientRect().width > 0;
      press('Escape');
      const back = document.activeElement === settings && settings.getAttribute('aria-expanded') === 'false';
      press('Escape');
      return opened && back && document.activeElement === start && start.getAttribute('aria-expanded') === 'false';
    });
    check('Win98 keyboard navigation opens Settings and restores focus on Escape', keys);

    // #/machine: winpc_ram_mb + Send Ctrl+Alt+Delete
    await cdp.eval(() => { location.hash = '#/machine'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-machine-winpc_ram_mb') && !!document.querySelector('[data-focus-key="machine-send-cad"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="machine-send-cad"]')?.click());
    await cdp.waitFor(() => document.body.innerText.includes('Sent Ctrl+Alt+Delete to Windows'));
    const winMachineOk = await cdp.eval(() => ({
      hasRamSel: !!document.querySelector('#ctl-machine-winpc_ram_mb'),
      ramOpts: [...(document.querySelector('#ctl-machine-winpc_ram_mb')?.options || [])].map((o) => o.textContent.trim()),
      hasPentium: (document.querySelector('.kv')?.innerText || '').includes('Pentium II'),
      hasCadToast: document.body.innerText.includes('Sent Ctrl+Alt+Delete to Windows'),
    }));
    check('7.0.0 machine.js exposes machine.winpc_ram_mb and Send Ctrl+Alt+Delete to Windows',
      winMachineOk.hasRamSel && winMachineOk.ramOpts.includes('Automatic') && winMachineOk.ramOpts.includes('256 MB')
        && winMachineOk.hasPentium && winMachineOk.hasCadToast,
      JSON.stringify(winMachineOk));

    // #/display: winpc_3d + Voodoo2 status
    await cdp.eval(() => { location.hash = '#/display'; });
    await cdp.waitFor(() => !!document.querySelector('#ctl-display-winpc_3d') && document.body.innerText.includes('3dfx Voodoo2'));
    const winDispOk = await cdp.eval(() => ({
      has3dSel: !!document.querySelector('#ctl-display-winpc_3d'),
      opts: [...document.querySelectorAll('#setting-display-winpc_3d label.radio, #ctl-display-winpc_3d option')].map((o) => o.textContent.trim()),
      hasVoodoo: document.body.innerText.includes('3dfx Voodoo2'),
      hasWinScreen: document.body.innerText.includes('Windows screen'),
    }));
    check('7.0.0 display.js exposes display.winpc_3d and 3dfx Voodoo2 Hardware EGL status',
      winDispOk.has3dSel && winDispOk.opts.length === 3 && winDispOk.hasVoodoo && winDispOk.hasWinScreen,
      JSON.stringify(winDispOk));

    // #/recovery & #/screen: Send Ctrl+Alt+Delete to Windows
    await cdp.eval(() => { location.hash = '#/recovery'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="rc-send-cad"]'));
    const winRecOk = await cdp.eval(() => ({
      hasCadBtn: !!document.querySelector('[data-focus-key="rc-send-cad"]'),
      hasWinTitle: document.body.innerText.includes('Force Windows to Stop'),
    }));
    await cdp.eval(() => { location.hash = '#/screen'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="screen-send-cad"]'));
    const winScreenOk = await cdp.eval(() => ({
      hasCadBtn: !!document.querySelector('[data-focus-key="screen-send-cad"]'),
    }));
    check('7.0.0 recovery.js & screen.js expose Send Ctrl+Alt+Delete to Windows',
      winRecOk.hasCadBtn && winRecOk.hasWinTitle && winScreenOk.hasCadBtn,
      JSON.stringify({ winRecOk, winScreenOk }));

    // #/storage: Windows 98 / 95 / 3.11 OS groups, copyright confirmation modal, New Blank Windows PC Disk
    await cdp.eval(() => { location.hash = '#/storage'; });
    await cdp.waitFor(() => !!document.querySelector('.catalog-os-group[data-os-group="win98"]') && !!document.querySelector('[data-focus-key="new-blank-winpc"]'));
    await cdp.eval(() => document.querySelector('[data-focus-key="os-pill-win95"]')?.click());
    await cdp.waitFor(() => {
      const grp = document.querySelector('.catalog-os-group[data-os-group="win95"]');
      return !!grp && grp.open && /Windows 95/i.test(grp.innerText);
    });
    await cdp.eval(() => {
      const grp = document.querySelector('.catalog-os-group[data-os-group="win95"]');
      const btn = [...(grp?.querySelectorAll('button') || [])].find((b) => /Import/i.test(b.textContent || ''));
      btn?.click();
    });
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    const winCopyDlg = await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const okBtn = [...(dlg?.querySelectorAll('button') || [])].find((b) => /Download & Import/i.test(b.textContent || ''));
      const chk = dlg?.querySelector('input[type="checkbox"]');
      const before = okBtn ? okBtn.disabled : null;
      if (chk) { chk.checked = true; chk.dispatchEvent(new Event('change', { bubbles: true })); }
      const after = okBtn ? okBtn.disabled : null;
      return { hasNotice: /Copyright & Software License Notice/i.test(dlg?.innerText || ''), before, after };
    });
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="cancel"]')?.click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));

    await cdp.eval(() => document.querySelector('[data-focus-key="new-blank-winpc"]')?.click());
    await cdp.waitFor(() => !!document.querySelector('dialog.dlg[open]'));
    const winBlankDlg = await cdp.eval(() => {
      const dlg = document.querySelector('dialog.dlg[open]');
      const nameVal = dlg?.querySelector('input[type="text"]')?.value || '';
      const hasWinRadio = [...(dlg?.querySelectorAll('input[type="radio"]') || [])].some((r) => r.value === 'winpc' && r.checked);
      return { titleOk: /New Blank Windows PC Disk/i.test(dlg?.innerText || ''), nameVal, hasWinRadio };
    });
    await cdp.eval(() => document.querySelector('dialog.dlg[open] button[value="cancel"]')?.click());
    await cdp.waitFor(() => !document.querySelector('dialog.dlg[open]'));
    check('7.0.0 storage.js renders Win98/95/3.11 groups, copyright-gated Windows import, and New Blank Windows PC Disk',
      winCopyDlg.hasNotice && winCopyDlg.before === true && winCopyDlg.after === false
        && winBlankDlg.titleOk && /^Untitled Windows PC/.test(winBlankDlg.nameVal) && winBlankDlg.hasWinRadio,
      JSON.stringify({ winCopyDlg, winBlankDlg }));

    // Win98 checks for Live CD-ROM, Additional Hard Drives & Port Forwarding
    const winStorageExtraOk = await cdp.eval(() => ({
      hasCdSwap: !!document.querySelector('[data-focus-key="cd-swap"]'),
      hasCdEject: !!document.querySelector('[data-focus-key="cd-eject"]'),
      hasExtraWin: document.body.innerText.includes('Additional Hard Drives'),
      hasEdMachine: !!document.querySelector('[data-focus-key="ed-machine"]'),
    }));
    await cdp.eval(() => { location.hash = '#/network'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="pf-details"]'));
    await cdp.eval(() => {
      const det = document.querySelector('[data-focus-key="pf-details"]');
      if (!det.open) det.querySelector('summary')?.click();
    });
    const winPfOk = await cdp.eval(() => ({
      hasWinNetTitle: document.body.innerText.includes('Windows Networking'),
      hasPfAdd: !!document.querySelector('[data-focus-key="pf-add"]'),
      mentionsWindows: document.querySelector('.pf-extras')?.innerText.includes('Windows') || false,
    }));
    check('7.0.0 Win98 renders Live CD-ROM, Additional Hard Drives & Windows Networking Port Forwarding',
      winStorageExtraOk.hasCdSwap && winStorageExtraOk.hasCdEject && winStorageExtraOk.hasExtraWin && winStorageExtraOk.hasEdMachine
        && winPfOk.hasWinNetTitle && winPfOk.hasPfAdd && winPfOk.mentionsWindows,
      JSON.stringify({ winStorageExtraOk, winPfOk }));

    // Win98 Printers copy check: RetroBoot Print to PDF pre-configured, Mac OS 9 Desktop Printer auto-setup hidden
    await cdp.eval(() => { location.hash = '#/printers'; });
    await cdp.waitFor(() => !!document.querySelector('[data-focus-key="enable-mac-printing"]'));
    const winPrintersOk = await cdp.eval(() => {
      const txt = document.body.innerText;
      return {
        hasPreconfigured: txt.includes('RetroBoot Print to PDF') && txt.includes('On prepared Windows 98 SE disks'),
        noMacAutoSetup: !txt.includes('Auto-configure Mac OS 9 Desktop Printer'),
        noDpuSummary: !txt.includes('Desktop Printer Utility'),
        hasEnableLabel: txt.includes('Enable printing'),
      };
    });
    check('7.1.0 Win98 Printers shows RetroBoot Print to PDF for prepared disks and hides Mac-only Desktop Printer setup',
      winPrintersOk.hasPreconfigured && winPrintersOk.noMacAutoSetup && winPrintersOk.noDpuSummary && winPrintersOk.hasEnableLabel,
      JSON.stringify(winPrintersOk));

    await updatePrompts(cdp, check, 'Windows');

    // Win98 mobile (390x844) responsive checks across key pages
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
    for (const pg of ['overview', 'storage', 'machine', 'display', 'network']) {
      await cdp.eval((p) => { location.hash = `#/${p}`; }, pg);
      await cdp.waitFor((p) => document.querySelector(`.page-window-${p}`) !== null, pg);
      const mob = await cdp.eval(() => {
        const nav = document.querySelector('.sidenav');
        const mnav = document.querySelector('.mobile-nav');
        const tb = document.querySelector('.win98-taskbar');
        const navVis = !!(nav && nav.offsetParent !== null && getComputedStyle(nav).display !== 'none');
        const mnavVis = !!(mnav && getComputedStyle(mnav).display !== 'none');
        const tbVis = !!(tb && getComputedStyle(tb).display !== 'none');
        return { sw: document.documentElement.scrollWidth, iw: window.innerWidth, navVis, mnavVis, tbVis };
      });
      check(`7.0.0 Win98 390x844 mobile layout on #/${pg}`, mob.sw <= mob.iw && !mob.navVis && mob.mnavVis && mob.tbVis, JSON.stringify(mob));
    }

    // Restore Platinum startup to verify clean switch back
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.eval(async () => {
      await fetch('/__mock/action?do=platinum-startup', { method: 'POST', headers: { Accept: 'application/json' } });
    });
    await cdp.waitFor(() => document.documentElement.classList.contains('pt') && !document.documentElement.classList.contains('win98'), null, 10000);
    check('7.0.0 Theme switches cleanly back from Win98 to Platinum', true);

    check('No uncaught browser runtime exceptions', pageErrors.length === 0, pageErrors.slice(0, 3).join('; '));
  } finally {
    try { cdp?.close(); } catch {}
    try { chrome?.kill('SIGTERM'); } catch {}
    try { mock.kill('SIGTERM'); } catch {}
    await new Promise((r) => setTimeout(r, 200));
    try { chrome?.kill('SIGKILL'); } catch {}
    try { fs.rmSync(shareDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 }); } catch {}
    try { fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }); } catch {}
  }
  console.log(failures ? `FAILED (${failures})` : 'ALL PASSED');
  process.exit(failures ? 1 : 0);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
