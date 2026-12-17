// Shared Copyright-confirmed ROM Download/Upload modal and G5 OS X helper for Web UI pages.

import { get, post, uploadFile, asJob, friendlyMessage } from './api.js';
import { h, uid } from './util.js';
import { dialog, button, badge, toast } from './ui.js';
import { track, doneMessage } from './jobs.js';
import { store, refreshStatus, refreshSettings } from './store.js';

export const ROM_DESCRIPTIONS = {
  quadra800: {
    title: 'Quadra 800 ROM',
    icon: 'mac',
    copyright: 'The Macintosh Quadra 800 ROM (1 MB, shared with the Quadra 610 and 650) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 1 MB Quadra 800 ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'mac-128k': {
    title: 'Macintosh 128K ROM',
    icon: 'mac',
    copyright: 'The Macintosh 128K ROM (64 KB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 64 KB Macintosh 128K ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'mac-512k': {
    title: 'Macintosh 512K ROM',
    icon: 'mac',
    copyright: 'The Macintosh 512K ROM (64 KB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 64 KB Macintosh 512K ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'mac-plus': {
    title: 'Macintosh Plus ROM',
    icon: 'mac',
    copyright: 'The Macintosh Plus v3 ROM (128 KB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 128 KB Macintosh Plus ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'mac-se-fdhd': {
    title: 'Macintosh SE (FDHD) ROM',
    icon: 'mac',
    copyright: 'The Macintosh SE (FDHD) ROM (256 KB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 256 KB Macintosh SE FDHD ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'mac-classic': {
    title: 'Macintosh Classic ROM',
    icon: 'mac',
    copyright: 'The Macintosh Classic ROM (512 KB, including the System 6.0.3 ROM disk) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 512 KB Macintosh Classic ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'pmac-7500': {
    title: 'Power Mac 7500/8500/9500 ROM',
    icon: 'mac',
    copyright: 'The Power Macintosh 7200/7500/8500/9500 v2 ROM (4 MB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 4 MB Power Mac 7500 ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'pmac-g3-beige': {
    title: 'Power Mac G3 (Beige) ROM',
    icon: 'mac',
    copyright: 'The Power Macintosh G3 (Beige) v3 ROM (4 MB) is copyrighted system firmware originally distributed by Apple Inc.',
    detail: 'RetroBoot does not bundle Apple ROMs. Download ROM fetches the verified 4 MB Power Mac G3 Beige ROM over HTTPS from mcchord.net and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'ati-radeon-9800': {
    title: 'ATI Radeon 9800 Mac ROM',
    icon: 'powermac_g5',
    copyright: 'The ATI Radeon 9800 Mac FCode video ROM (128 KB) is copyrighted firmware originally distributed by Apple Inc. and ATI Technologies Inc. (AMD).',
    detail: 'RetroBoot does not bundle proprietary video ROMs. Download ROM fetches the verified 128 KB FCode ROM over HTTPS and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'ati-radeon-7000': {
    title: 'ATI Radeon 7000 Mac ROM',
    icon: 'powermac_g5',
    copyright: 'The ATI Radeon 7000 Mac FCode video ROM (128 KB) is copyrighted firmware originally distributed by Apple Inc. and ATI Technologies Inc. (AMD).',
    detail: 'RetroBoot does not bundle proprietary video ROMs. Download ROM fetches the verified 128 KB FCode ROM over HTTPS and verifies its SHA-256 checksum, or you can upload your own .rom file.',
  },
  'ati-radeon-7000-pc': {
    title: 'ATI Radeon 7000 PC ROM',
    icon: 'winpc',
    intro: 'For Windows 95 and 98 SE with the experimental Radeon 7000 PCI adapter.',
    copyright: 'The ATI Radeon 7000 PC video BIOS (36 KB) is copyrighted firmware originally distributed by ATI Technologies Inc. (AMD).',
    detail: 'Download ROM fetches the PC video BIOS over HTTPS and verifies its SHA-256 checksum. You can also upload a compatible PC ROM. Windows needs a separate ATI display driver.',
  },
  pippin: {
    title: 'Apple / Bandai Pippin Kinka 1.3 ROM',
    icon: 'pippin',
    copyright: 'The Apple / Bandai Pippin boot ROM (Kinka 1.3, 1996, 4 MB) is copyrighted firmware owned by Apple Inc. and Bandai Co., Ltd.',
    detail: 'RetroBoot does not bundle Pippin firmware. Download ROM fetches Kinka 1.3 directly from the Internet Archive (archive.org) over HTTPS and verifies its SHA-256 checksum, or you can upload your own 4 MB ROM file.',
  },
};

export function isG5CompatibleOsx(item) {
  if (!item) return false;
  if (typeof item.g5_compatible === 'boolean') return item.g5_compatible;
  const go = String(item.guestOS || item.guest_os || '').toLowerCase();
  if (go === 'macosx-10.4') return true;
  if (go) return false;
  const ver = String(item.osVersion || item.os_version || item.system || '').trim().toLowerCase();
  if (ver.startsWith('10.4')) return true;
  if (ver) return false;
  const hay = `${item.id || ''} ${item.name || ''}`.toLowerCase();
  return /10[.-]4|tiger/.test(hay);
}

export function isTigerOrPanther(item) {
  if (!item) return false;
  const go = String(item.guestOS || item.guest_os || '').toLowerCase();
  if (go === 'macosx-10.3' || go === 'macosx-10.4') return true;
  const ver = String(item.osVersion || item.os_version || item.system || '').trim().toLowerCase();
  if (ver.startsWith('10.3') || ver.startsWith('10.4')) return true;
  const hay = `${item.id || ''} ${item.name || ''}`.toLowerCase();
  return /10[.-][34]|panther|tiger/.test(hay);
}

export function isX86Host() {
  const arch = ((store.status && store.status.host && store.status.host.arch) || '').toLowerCase();
  return !arch || arch === 'x86_64' || arch === 'amd64';
}

export async function openRomModal({ kind = 'ati-radeon-9800', machineName = '', onDone } = {}) {
  const meta = ROM_DESCRIPTIONS[kind] || ROM_DESCRIPTIONS['ati-radeon-9800'];
  const fileInput = h('input', { type: 'file', accept: '.rom,.bin,.fd', class: 'visually-hidden', 'aria-label': `${meta.title} file` });
  let uploaded = false;
  let modalRef = null;
  fileInput.addEventListener('change', async () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = '';
    if (!file) return;
    try {
      const res = await uploadFile(`/api/v1/roms?kind=${encodeURIComponent(kind)}`, file, 'application/octet-stream');
      const r = res && res.rom;
      toast(`${(r && r.label) || meta.title} uploaded and verified.`, { level: 'ok', timeout: 8000 });
      uploaded = true;
      if (modalRef && modalRef.open) modalRef.close('uploaded');
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
  });
  const intro = machineName
    ? `“${machineName}” uses ${meta.title.replace(/ Mac ROM$/, '')}.`
    : meta.intro;
  const choice = await dialog({
    title: meta.title,
    icon: meta.icon,
    wide: true,
    message: [intro, meta.copyright, meta.detail].filter(Boolean),
    content: h('div', { class: 'rom-modal-extra' }, fileInput),
    acknowledge: 'I understand the copyright notice and confirm I am responsible for my right to use this ROM.',
    buttons: [
      { label: 'Upload ROM File…', value: 'upload' },
      { label: 'Cancel', value: 'cancel' },
      { label: 'Download ROM', value: 'download', variant: 'default', needsAck: true, primary: true },
    ],
    onOpen: (d) => { modalRef = d; },
    validate: (val) => {
      if (val === 'upload') {
        fileInput.click();
        return false;
      }
      return true;
    },
  });
  if (uploaded) {
    await Promise.all([refreshStatus().catch(() => {}), refreshSettings().catch(() => {})]);
    if (onDone) await onDone();
    return true;
  }
  if (choice !== 'download') return false;
  try {
    const job = asJob(await post('/api/v1/roms/download', { kind, copyright_accepted: true }));
    if (job) {
      const final = await track(job, { label: `Downloading ${meta.title}` });
      if (final.state === 'succeeded') {
        toast(doneMessage(final, `${meta.title} downloaded and verified.`), { level: 'ok', timeout: 8000 });
        await Promise.all([refreshStatus().catch(() => {}), refreshSettings().catch(() => {})]);
        if (onDone) await onDone();
        return true;
      }
      toast(doneMessage(final, `Could not download ${meta.title}.`), { level: 'error', timeout: 8000 });
    }
  } catch (err) {
    toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
  }
  return false;
}

export async function openG5ImportModal(c) {
  let romsResp = null;
  try {
    romsResp = await get('/api/v1/roms');
  } catch {
    romsResp = null;
  }
  const hasRom = (kind) => !!(romsResp && (romsResp.roms || []).some((r) => r.kind === kind || r.family === kind));
  const g5Status = (store.status && store.status.graphics && store.status.graphics.g5) || {};
  const glReady = !!g5Status.hardware_ready;
  let family = 'powermac-g5';
  let g5Graphics = 'ati-radeon9800';
  const famName = uid('g5f');
  const gfxName = uid('g5g');
  const gfxBox = h('div', { class: 'field' });
  const glNote = h('p', { class: 'muted small' }, glReady ? `Host GPU acceleration: Ready (${g5Status.renderer || 'OpenGL 3.3 Core'})` : `Host GPU acceleration: ${g5Status.reason || 'Unavailable (using built-in software graphics)'}`);
  const romRow = h('div', { class: 'rom-inline-note' });

  const renderGfx = () => {
    gfxBox.hidden = family !== 'powermac-g5';
    const cardKind = g5Graphics === 'ati-radeon9800' ? 'ati-radeon-9800' : g5Graphics === 'ati-radeon7000' ? 'ati-radeon-7000' : null;
    if (!cardKind) {
      romRow.replaceChildren(h('p', { class: 'muted small' }, 'Standard VGA uses RetroBoot’s built-in display driver (no ROM needed).'));
      return;
    }
    const ok = hasRom(cardKind);
    romRow.replaceChildren(
      h('p', { class: 'muted small' }, ok ? '128 KB Mac FCode ROM: Installed and SHA-256 verified.' : '128 KB Mac FCode ROM: Not installed yet — you can download/upload it before or after import.'),
      !ok
        ? h('div', { class: 'row-actions' }, button('Download / Upload ROM…', {
            className: 'btn-small',
            onClick: async () => {
              await openRomModal({
                kind: cardKind,
                machineName: c.name,
                onDone: async () => {
                  try { romsResp = await get('/api/v1/roms'); } catch { /* ignore */ }
                  renderGfx();
                },
              });
            },
          }))
        : null,
    );
  };

  gfxBox.append(
    h('span', { class: 'setting-label' }, 'G5 Graphics Card'),
    h('div', { class: 'radio-row' },
      ...[
        ['ati-radeon9800', 'ATI Radeon 9800 (3D — Recommended)'],
        ['ati-radeon7000', 'ATI Radeon 7000 (3D)'],
        ['standard', 'Standard VGA'],
      ].map(([val, label]) =>
        h('label', { class: 'radio' },
          h('input', { type: 'radio', name: gfxName, value: val, checked: val === g5Graphics, onchange: () => { g5Graphics = val; renderGfx(); } }),
          h('span', null, label),
        ),
      ),
    ),
    glNote,
    romRow,
  );
  renderGfx();

  const content = h(
    'div',
    null,
    h('div', { class: 'field', role: 'radiogroup', 'aria-label': 'Power Mac Hardware' },
      h('span', { class: 'setting-label' }, 'Mac Hardware'),
      h('div', { class: 'radio-row' },
        h('label', { class: 'radio' },
          h('input', { type: 'radio', name: famName, value: 'powermac-g5', checked: true, onchange: () => { family = 'powermac-g5'; renderGfx(); } }),
          h('span', null, 'Power Mac G5 (Recommended · 2 CPUs · 2048 MB)'),
        ),
        h('label', { class: 'radio' },
          h('input', { type: 'radio', name: famName, value: 'powermac', onchange: () => { family = 'powermac'; renderGfx(); } }),
          h('span', null, 'Power Mac G4'),
        ),
      ),
    ),
    gfxBox,
  );

  const choice = await dialog({
    title: `Import ${c.name}`,
    icon: 'powermac_g5',
    wide: true,
    message: ['Choose Power Mac hardware and graphics for Mac OS X.'],
    content,
    buttons: [
      { label: 'Cancel', value: 'cancel' },
      { label: 'Import', value: 'ok', variant: 'default', primary: true },
    ],
  });
  if (choice !== 'ok') return null;
  if (family === 'powermac-g5') {
    const settings = {
      g5_cpus: 2,
      g5_ram_mb: 2048,
      g5_graphics: g5Graphics,
    };
    if (glReady) settings.g5_gl_mode = 'on';
    return {
      family: 'powermac-g5',
      settings,
    };
  }
  return { family: 'powermac', settings: { osx_ram_mb: 1024, graphics: 'standard' } };
}
