import { get } from '../api.js';
import { h, swap, Scope, uid, stamp, downloadBlob, fmtTime, formatBytes } from '../util.js';
import { win, button, badge, kv, pageHeader, loading, errorState, copyButton, progressBar } from '../ui.js';
import { store, subscribe } from '../store.js';
import { liveScreen } from '../screen.js';
import { timeline } from './overview.js';
import { collectEvidence, latestBundle, downloadBundle } from '../actions.js';
import { activeJobs } from '../jobs.js';
import { hw } from '../words.js';
import { osName } from '../theme.js';

export const meta = { title: 'Diagnostics', icon: 'diagnostics' };

const SOURCES = [
  { id: 'hostd', label: 'RetroBoot service' },
  { id: 'lifecycle', label: 'Startup and shutdown events' },
  { id: 'guest', get label() { return `${osName()} serial console`; } },
  { id: 'launcher', label: 'Emulator' },
  { id: 'presenter', label: 'Display' },
  { id: 'kernel', label: 'Host kernel' },
];

// Friendlier names for hostd's version keys; anything else is shown as sent.
const VERSION_LABELS = {
  'RetroBoot hostd': 'RetroBoot service',
  hostd: 'RetroBoot service',
  'rb-presenter': 'Display service',
  'Linux kernel': 'Host kernel',
};
const LINE_COUNTS = [100, 500, 2000];

/** Lifecycle records are JSON lines; show them as "time event key=value …" (copy/download keep the raw lines). */
function prettyLine(l) {
  if (typeof l !== 'string') return [l.time || l.t, l.level, l.message || l.msg].filter(Boolean).join(' ');
  if (!l.startsWith('{')) return l;
  try {
    // hostd's redaction can leave a bare [REDACTED] where a JSON string was.
    const r = JSON.parse(l.replace(/: \[REDACTED\]/g, ': "[REDACTED]"'));
    if (!r || typeof r !== 'object' || !r.event) return l;
    const skip = new Set(['t_mono', 't_wall', 'boot_id', 'source', 'event']);
    const rest = Object.entries(r)
      .filter(([k, v]) => !skip.has(k) && v !== null && v !== undefined)
      .map(([k, v]) => `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`);
    const t = r.t_wall ? fmtTime(r.t_wall) : '';
    return [t, r.event, ...rest].filter(Boolean).join(' ');
  } catch {
    return l;
  }
}

const RAW_3D_REASONS = {
  'no-render-node': 'No hardware 3D graphics device was detected; using built-in software graphics.',
  'software-only': 'Only software rendering is available on this graphics device; using built-in software graphics.',
  'software-renderer': 'Only software rendering is available on this graphics device; using built-in software graphics.',
  'no-libgl': 'Required host OpenGL libraries are not installed; using built-in software graphics.',
  'no-libegl': 'Required host EGL libraries are not installed; using built-in software graphics.',
  'no-libgles': 'Required host OpenGL ES libraries are not installed; using built-in software graphics.',
  'gl-context': 'Hardware 3D graphics could not be initialized on this display adapter.',
  'gles-context': 'OpenGL ES 3D graphics could not be initialized on this display adapter.',
  'egl-init': 'Host 3D graphics initialization failed on this display adapter.',
  'egl-device-api': 'Hardware 3D device selection is not supported on this display adapter.',
  'egl-device-match': 'No matching hardware 3D graphics adapter was found.',
  'egl-device-identity': 'Graphics adapter verification failed; using built-in software graphics.',
  'probe-failed': 'Graphics hardware check did not complete; using built-in software graphics.',
  'probe-timeout': 'Graphics hardware check timed out; using built-in software graphics.',
  'guest-user': 'Graphics hardware check could not start; using built-in software graphics.',
  checking: 'Checking graphics hardware support…',
  'gl=off': 'Using built-in software graphics.',
  'host-gl': 'Hardware 3D acceleration is not available on this computer.',
};

function sanitizeGpuText(text) {
  if (!text) return '';
  return String(text)
    .replace(/\(?\bno-render-node\b\)?/gi, 'no 3D graphics device')
    .replace(/\bgl=off\b/gi, 'software graphics')
    .replace(/\/dev\/dri\/\S+/g, 'graphics device')
    .replace(/,?\s*\bDRM\s+[0-9][^\s,)]*/gi, '')
    .replace(/\(\s*,\s*/g, '(')
    .replace(/,\s*\)/g, ')')
    .replace(/\(\s*\)/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function formatVramLabel(card) {
  if (card && typeof card.vram_label === 'string' && card.vram_label.trim()) {
    return sanitizeGpuText(card.vram_label.trim());
  }
  const bytes = card && typeof card.vram_bytes === 'number' ? card.vram_bytes : 0;
  if (bytes > 0) {
    if (bytes >= 1024 ** 3) {
      const gb = bytes / 1024 ** 3;
      return Math.abs(gb - Math.round(gb)) < 0.05 ? `${Math.round(gb)} GB` : `${gb.toFixed(1)} GB`;
    }
    if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`;
    return `${Math.round(bytes / 1024)} KB`;
  }
  return 'Not reported';
}

function friendly3dReason(accel, cards) {
  const raw = ((accel && accel.reason) || '').trim();
  const key = raw.toLowerCase();
  if (key === 'no-render-node') {
    const ctrls = new Set((cards || []).map((c) => c && c.virtualbox_controller).filter(Boolean));
    if (ctrls.has('VBoxSVGA')) {
      return 'VirtualBox VBoxSVGA has no 3D hardware device. Switch the VM graphics controller to VMSVGA with Enable 3D Acceleration.';
    }
    if (ctrls.has('VBoxVGA')) {
      return 'VirtualBox VBoxVGA has no 3D hardware device. Switch the VM graphics controller to VMSVGA with Enable 3D Acceleration.';
    }
    if (ctrls.has('VMSVGA')) {
      return '3D acceleration is not enabled in VirtualBox. Enable 3D Acceleration in VM Display settings to use hardware 3D.';
    }
  }
  if (RAW_3D_REASONS[key]) return RAW_3D_REASONS[key];
  if (raw) return sanitizeGpuText(raw);
  return 'Hardware 3D acceleration is not available on this computer; using built-in software graphics.';
}

function normalizeHostGraphics(s) {
  if (s && s.host_graphics && typeof s.host_graphics === 'object') {
    const hg = s.host_graphics;
    return {
      cards: Array.isArray(hg.cards) ? hg.cards : [],
      accel_3d: hg.accel_3d && typeof hg.accel_3d === 'object' ? hg.accel_3d : {},
      virtualbox_guest: hg.virtualbox_guest && typeof hg.virtualbox_guest === 'object' ? hg.virtualbox_guest : null,
    };
  }
  const g = (s && s.graphics) || {};
  const hgl = g.host_gl || {};
  const g5 = g.g5 || {};
  const supported = Boolean(hgl.ok || g5.hardware_ready);
  const renderer = sanitizeGpuText(g5.renderer || hgl.renderer || '');
  const cards = [];
  if (renderer) {
    cards.push({ name: renderer.replace(/\s*\([^)]*\)\s*$/, '').trim() || renderer, vram_label: null, vram_bytes: null });
  } else if (s && s.display && s.display.driver) {
    cards.push({ name: String(s.display.driver), vram_label: null, vram_bytes: null });
  }
  return {
    cards,
    accel_3d: {
      supported,
      status: supported ? 'supported' : hgl.checked === false && g5.checked === false ? 'checking' : 'unavailable',
      gles_supported: Boolean(hgl.ok),
      gl33_supported: Boolean(g5.hardware_ready),
      renderer: renderer || null,
      reason: supported ? null : g5.reason || hgl.reason || null,
    },
    virtualbox_guest: null,
  };
}

function accelDetailText(accel) {
  const parts = [];
  const renderer = sanitizeGpuText(accel.renderer);
  if (renderer) parts.push(renderer);
  const apis = [];
  if (accel.gl33_supported) apis.push('OpenGL 3.3 Core');
  if (accel.gles_supported) apis.push('OpenGL ES 3.0');
  if (apis.length) parts.push(apis.join(' · '));
  return parts.join(' — ') || 'Hardware OpenGL';
}

function graphicsSummaryRows(s) {
  const hg = normalizeHostGraphics(s);
  const cards = hg.cards;
  const accel = hg.accel_3d;
  const rows = [];
  if (!cards.length) {
    rows.push(['Graphics card', 'Not detected']);
    rows.push(['Graphics RAM', 'Not reported']);
  } else if (cards.length === 1) {
    rows.push(['Graphics card', sanitizeGpuText(cards[0].name) || 'Unknown graphics card']);
    rows.push(['Graphics RAM', formatVramLabel(cards[0])]);
  } else {
    cards.forEach((c, idx) => {
      rows.push([`Graphics card ${idx + 1}`, `${sanitizeGpuText(c.name) || `Card ${idx + 1}`} (VRAM: ${formatVramLabel(c)})`]);
    });
  }
  if (accel.supported) {
    rows.push(['3D acceleration', `Supported (${accelDetailText(accel)})`]);
  } else if (accel.status === 'checking') {
    rows.push(['3D acceleration', 'Checking graphics hardware support…']);
  } else {
    rows.push(['3D acceleration', `Unavailable (${friendly3dReason(accel, cards)})`]);
  }
  const vb = hg.virtualbox_guest;
  if (vb && vb.note && !(s && s.versions && s.versions['VirtualBox integration'])) {
    rows.push(['VirtualBox integration', sanitizeGpuText(vb.note)]);
  }
  return rows;
}

function graphicsHardwareBlock() {
  const s = store.status;
  if (!s) return [loading()];
  const hg = normalizeHostGraphics(s);
  const cards = hg.cards;
  const accel = hg.accel_3d;
  const rows = [];
  if (!cards.length) {
    rows.push(['Graphics card', 'Not detected']);
    rows.push(['Graphics RAM', 'Not reported']);
  } else {
    cards.forEach((c, idx) => {
      const label = cards.length > 1 ? `Graphics card ${idx + 1}` : 'Graphics card';
      const ramLabel = cards.length > 1 ? `Card ${idx + 1} RAM` : 'Graphics RAM';
      const name = sanitizeGpuText(c && c.name) || 'Unknown graphics card';
      const ctrl = c && c.virtualbox_controller ? badge(c.virtualbox_controller, 'neutral') : null;
      const driverText = c && c.driver ? sanitizeGpuText(c.driver) : '';
      const driver = driverText ? h('span', { class: 'muted small' }, ` (${driverText})`) : null;
      rows.push([label, h('span', null, name, driver, ctrl ? ' ' : null, ctrl)]);
      rows.push([ramLabel, formatVramLabel(c)]);
    });
  }
  const supported = Boolean(accel.supported);
  const checking = !supported && accel.status === 'checking';
  const statusBadge = badge(supported ? 'Supported' : checking ? 'Checking…' : 'Unavailable', supported ? 'ok' : checking ? 'pending' : 'warning');
  const statusSummary = supported ? accelDetailText(accel) : checking ? 'Probing graphics hardware…' : 'Software fallback active';
  rows.push(['3D acceleration', h('span', null, statusBadge, ' ', statusSummary)]);
  if (hg.virtualbox_guest) {
    const vb = hg.virtualbox_guest;
    const vbBadge = badge(vb.vboxguest_loaded ? 'Built-in active' : 'Module not loaded', vb.vboxguest_loaded ? 'ok' : 'warning');
    const vbText = sanitizeGpuText(vb.note || 'Built-in VirtualBox integration active; X11 Guest Additions ISO not needed. Use RetroBoot Share or Web Files for file transfer.');
    rows.push(['VirtualBox integration', h('span', null, vbBadge, ' ', vbText)]);
  }

  const out = [kv(rows)];
  if (!supported) {
    out.push(h('p', { class: 'muted small' }, friendly3dReason(accel, cards)));
  } else if (accel.version) {
    out.push(h('p', { class: 'muted small' }, `OpenGL version: ${sanitizeGpuText(accel.version)}`));
  }
  return out;
}

function versionsBlock() {
  const s = store.status;
  if (!s) return loading();
  const v = s.versions || {};
  const rows = Object.entries(v).map(([k, val]) => [VERSION_LABELS[k] || k, val]);
  if (!rows.length && s.host && s.host.version) rows.push(['RetroBoot', s.host.version]);
  const text = () => [...rows, ...graphicsSummaryRows(s)].map(([k, val]) => `${k}: ${val}`).join('\n');
  return [kv(rows.map(([k, val]) => [k, h('code', null, String(val))])), h('div', { class: 'row-actions' }, copyButton(text, 'Copy Version Info', { what: 'version info' }))];
}

function logViewer(scope) {
  const srcId = uid('src');
  const linesId = uid('lines');
  const filterId = uid('filter');
  const autoId = uid('auto');
  const wrapId = uid('wrap');
  let source = 'hostd';
  let lines = 500;
  let data = null;
  let error = null;
  let auto = false;
  let loadingNow = false;

  const pre = h('pre', { class: 'log', tabindex: '0', 'aria-label': 'Log lines' }, 'Loading…');
  const errorHost = h('div');
  const meta = h('p', { class: 'muted small log-meta', 'aria-live': 'polite' });
  const filter = h('input', { type: 'search', id: filterId, placeholder: 'Filter lines', autocomplete: 'off', spellcheck: 'false', oninput: () => paint() });
  const sourceSel = h('select', { id: srcId, onchange: (e) => ((source = e.target.value), load()) }, ...SOURCES.map((s) => h('option', { value: s.id }, s.label)));
  const linesSel = h('select', { id: linesId, onchange: (e) => ((lines = Number(e.target.value)), load()) }, ...LINE_COUNTS.map((n) => h('option', { value: String(n), selected: n === lines }, `Last ${n} lines`)));
  const autoBox = h('input', { type: 'checkbox', id: autoId, onchange: (e) => (auto = e.target.checked) });
  const wrapBox = h('input', { type: 'checkbox', id: wrapId, checked: true, onchange: (e) => pre.classList.toggle('nowrap', !e.target.checked) });
  const refreshBtn = button('Refresh', { icon: 'refresh', className: 'btn-small', onClick: () => load() });

  function paint() {
    if (error && !data) {
      swap(errorHost, errorState(error, load));
      pre.hidden = true;
      meta.textContent = '';
      return;
    }
    errorHost.replaceChildren();
    pre.hidden = false;
    if (!data) return;
    const q = filter.value.trim().toLowerCase();
    const all = Array.isArray(data.lines) ? data.lines : String(data.lines || data || '').split('\n');
    const pretty = all.map(prettyLine);
    const shown = q ? pretty.filter((l) => l.toLowerCase().includes(q)) : pretty;
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
    pre.replaceChildren(...shown.map((l) => h('span', { class: /\b(ERROR|CRIT|FATAL)\b/.test(l) ? 'log-error' : /\bWARN(ING)?\b/.test(l) ? 'log-warn' : null }, l + '\n')));
    if (!shown.length) pre.textContent = q ? 'No lines match the filter.' : 'This log is empty.';
    pre.setAttribute('aria-label', `${SOURCES.find((s) => s.id === source).label} log`);
    meta.textContent = `${shown.length}${q ? ` of ${all.length}` : ''} lines${data.truncated ? ` (older lines omitted)` : ''} · loaded ${fmtTime(new Date())}${error ? ' · last refresh failed' : ''}`;
    if (atBottom || !pre.dataset.painted) pre.scrollTop = pre.scrollHeight;
    pre.dataset.painted = '1';
  }

  async function load() {
    if (loadingNow) return;
    loadingNow = true;
    refreshBtn.disabled = true;
    try {
      data = await get(`/api/v1/logs?source=${encodeURIComponent(source)}&lines=${lines}`);
      error = null;
    } catch (err) {
      error = err;
    } finally {
      loadingNow = false;
      refreshBtn.disabled = false;
    }
    paint();
  }

  const downloadBtn = button('Download', { icon: 'download', className: 'btn-small', variant: 'quiet', onClick: () => data && downloadBlob(new Blob([(data.lines || []).join('\n') + '\n'], { type: 'text/plain' }), `retroboot-${source}-${stamp()}.log`) });
  const el = h(
    'div',
    { class: 'logs' },
    h(
      'div',
      { class: 'log-controls' },
      h('div', { class: 'field-inline' }, h('label', { for: srcId }, 'Source'), h('div', { class: 'select-wrap' }, sourceSel)),
      h('div', { class: 'field-inline' }, h('label', { for: linesId }, 'Show'), h('div', { class: 'select-wrap' }, linesSel)),
      h('div', { class: 'field-inline grow' }, h('label', { for: filterId }, 'Filter'), filter),
    ),
    h(
      'div',
      { class: 'log-toolbar' },
      refreshBtn,
      h('label', { class: 'check', for: autoId }, autoBox, h('span', null, 'Refresh every 5 s')),
      h('label', { class: 'check', for: wrapId }, wrapBox, h('span', null, 'Wrap lines')),
      h('span', { class: 'grow' }),
      copyButton(() => (data ? (data.lines || []).join('\n') : ''), 'Copy', { what: 'log' }),
      downloadBtn,
    ),
    errorHost,
    pre,
    meta,
    h('p', { class: 'muted small' }, 'Logs are redacted: passwords, pairing secrets and Wi-Fi keys never appear.'),
  );
  load();
  scope.interval(() => auto && document.visibilityState === 'visible' && load(), 5000);
  return el;
}

function evidenceBlock(scope) {
  const out = h('div');
  const render = () => {
    const running = activeJobs('diagnostics.bundle')[0];
    const last = latestBundle();
    swap(
      out,
      h('p', { class: 'win-intro' }, 'An evidence bundle gathers logs, both screenshots, versions, settings and the startup timeline into one file you can attach to a bug report. Passwords and other credentials are removed.'),
      running ? h('div', { class: 'inline-job', role: 'status' }, progressBar(typeof running.progress === 'number' ? running.progress : null, 'Collecting evidence'), h('p', { class: 'muted small' }, running.message || 'Collecting…')) : null,
      h(
        'div',
        { class: 'row-actions' },
        button(running ? 'Collecting…' : 'Collect Evidence', { variant: last ? null : 'default', icon: 'box', busy: !!running, focusKey: 'ev-collect', onClick: () => collectEvidence({ announce: false }).then(render) }),
        last ? button('Download', { variant: 'default', icon: 'download', focusKey: 'ev-download', onClick: () => downloadBundle(last) }) : null,
      ),
      last ? h('p', { class: 'muted small' }, `${last.filename || last.id} · ${last.size_bytes ? formatBytes(last.size_bytes) : ''} · collected ${fmtTime(last.at)}`) : null,
    );
  };
  render();
  scope.add(subscribe('jobs', render));
  return out;
}

function screenshots(scope) {
  const outer = scope.add(liveScreen({ what: 'composed', interval: 0, allowPause: false }));
  const inner = scope.add(
    liveScreen({
      what: 'guest',
      interval: 0,
      allowPause: false,
      placeholder: () => {
        const g = store.status && store.status.guest;
        const os = osName();
        return g && (g.state === 'stopped' || g.state === 'failed') ? `${os} isn't running, so there's no ${os} screen.` : null;
      },
    }),
  );
  const both = async () => {
    await Promise.all([outer.refresh(), inner.refresh()]);
  };
  const cell = (title, desc, shot) =>
    h(
      'div',
      { class: 'shot' },
      h('h3', null, title),
      h('p', { class: 'muted small' }, desc),
      shot.el,
      h('div', { class: 'row-actions' }, button('Download', { icon: 'download', className: 'btn-small', variant: 'quiet', onClick: () => shot.download() })),
    );
  return h(
    'div',
    null,
    h('div', { class: 'shots' }, cell(`${hw().screenLower} (outer)`, `Exactly what the ${hw().display} shows, including borders and RetroBoot panels.`, outer), cell(`${osName()} screen (inner)`, `The ${osName()} framebuffer at its own resolution.`, inner)),
    h('div', { class: 'row-actions' }, button('Capture Both Again', { icon: 'camera', onClick: both })),
  );
}

export function render() {
  const scope = new Scope();
  const versionsEl = h('div');
  const gfxEl = h('div');
  const tlEl = h('div');
  const el = h(
    'div',
    { class: 'page' },
    pageHeader('diagnostics', 'Diagnostics', `Versions, graphics hardware, screenshots, logs and evidence for troubleshooting. Works even when ${osName()} is not responding.`),
    h(
      'div',
      { class: 'two-col' },
      h('div', { class: 'col' }, win({ title: 'Evidence Bundle', icon: 'storage' }, evidenceBlock(scope)), win({ title: 'Screenshots', icon: 'display' }, screenshots(scope))),
      h('div', { class: 'col' }, win({ title: 'Versions', icon: 'machine' }, versionsEl), win({ title: 'Graphics Hardware', icon: 'display' }, gfxEl), win({ title: 'Startup Timeline', icon: 'diagnostics' }, tlEl)),
    ),
    win({ title: 'Logs', icon: 'diagnostics', className: 'win-logs' }, logViewer(scope)),
  );
  let sig = null;
  const update = () => {
    const s = store.status;
    const next = JSON.stringify([s && s.versions, s && s.host_graphics, s && s.graphics, s && s.boot]);
    if (next === sig) return;
    sig = next;
    swap(versionsEl, ...[].concat(versionsBlock()));
    swap(gfxEl, ...[].concat(graphicsHardwareBlock()));
    swap(tlEl, s ? timeline(s) : loading());
  };
  update();
  scope.add(subscribe('status', update));
  return { el, destroy: () => scope.destroy() };
}
