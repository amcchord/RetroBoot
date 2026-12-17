import { get, post, patch, del, asJob, friendlyMessage, uploadFile } from '../api.js';
import { h, swap, Scope, formatBytes, fmtDateTime, relTime, uid, createTransferMeter, formatTransferText } from '../util.js';
import { win, kv, button, badge, pageHeader, notice, loading, errorState, emptyState, progressBar, dialog, confirm, toast, copyButton } from '../ui.js';
import { pixelIcon } from '../icons.js';
import { store, subscribe, refreshSettings, refreshStatus } from '../store.js';
import { settingsPanels, setDraft, currentValue, goToSetting } from '../settings.js';
import { FAMILY_TEXT } from '../schema.js';
import { track, activeJobs, doneMessage } from '../jobs.js';
import { lifecycle } from '../actions.js';
import { openRomModal, openG5ImportModal, isG5CompatibleOsx, isX86Host } from '../roms.js';
import { isWinTheme, isWinFamily, osName } from '../theme.js';

export const meta = { title: 'Storage & Media', icon: 'storage' };

const importJobs = new Map(); // "catalog:id" (lab or internet) -> job id (this browser)
const entryKey = (c) => `${c.catalog || 'internet'}:${c.id}`;
const osxMachine = (m) => ['macosx-10.2', 'macosx-10.3', 'macosx-10.4'].includes(m.guest_os);
const winMachine = (m) => isWinFamily(m?.family) || /^win/i.test(String(m?.guest_os || ''));

/** "9.2.2" -> "Mac OS 9.2.2"; "1.1".."7.5.5" -> "System ..."; "10.2.8" -> "Mac OS X 10.2.8"; Windows -> "Windows ...". */
const systemName = (s, guestOs = null, family = null) => {
  if (typeof s !== 'string') return s;
  const v = s.trim();
  if (isWinFamily(family) || /^win/i.test(String(guestOs || '')) || /^windows\b/i.test(v)) {
    if (!v) return '';
    if (/^windows\b/i.test(v)) return v;
    if (v === '98' || /^win98/i.test(v)) return 'Windows 98 SE';
    if (v === '95' || /^win95/i.test(v)) return 'Windows 95';
    if (v === '3.11' || /^win311/i.test(v)) return 'Windows 3.11';
    return `Windows ${v}`;
  }
  if (/^10\.[2345](\.\d+)*$/.test(v)) return `Mac OS X ${v}`;
  if (/^\d+(\.\d+)*$/.test(v)) {
    const parts = v.split('.').map(Number);
    const key = (parts[0] || 0) * 10000 + (parts[1] || 0) * 100 + (parts[2] || 0);
    return key <= 70599 ? `System ${v}` : `Mac OS ${v}`;
  }
  return s;
};
/** A machine family suffix where distinct from a classic Power Mac. */
const withFamily = (text, family) => {
  if (family === 'winpc') return [text, 'Windows PC'].filter(Boolean).join(' · ');
  if (family === 'quadra800') return [text, 'Color 68k'].filter(Boolean).join(' · ');
  if (family === 'compact68k') return [text, 'Compact Mac'].filter(Boolean).join(' · ');
  if (family === 'oldworld-ppc') return [text, 'Power Mac'].filter(Boolean).join(' · ');
  if (family === 'powermac-g5') return [text, 'Power Mac G5'].filter(Boolean).join(' · ');
  if (family === 'pippin') return [text, 'Apple Pippin'].filter(Boolean).join(' · ');
  return text;
};

const COMPACT_MODEL_TO_ROM = {
  mac128k: 'mac-128k',
  mac512k: 'mac-512k',
  macplus: 'mac-plus',
  macse: 'mac-se-fdhd',
  macclassic: 'mac-classic',
};

function romKindForCatalog(c) {
  if (!c) return null;
  if (c.machine_family === 'quadra800') return 'quadra800';
  if (c.machine_family === 'oldworld-ppc') return 'pmac-7500';
  if (c.machine_family === 'compact68k') {
    const rs = c.recommendedSettings || {};
    const m = c.compactModel || rs.model || c.machineFamily;
    if (COMPACT_MODEL_TO_ROM[m]) return COMPACT_MODEL_TO_ROM[m];
    const id = String(c.id || '').toLowerCase();
    if (id.includes('128k')) return 'mac-128k';
    if (id.includes('512k')) return 'mac-512k';
    if (id.includes('plus')) return 'mac-plus';
    if (id.includes('se')) return 'mac-se-fdhd';
    return 'mac-classic';
  }
  return null;
}

function romKindForMachine(m) {
  if (!m) return null;
  if (m.family === 'quadra800') return 'quadra800';
  if (m.family === 'oldworld-ppc') return 'pmac-7500';
  if (m.family === 'compact68k') {
    const model = m.settings?.model || 'macclassic';
    return COMPACT_MODEL_TO_ROM[model] || 'mac-classic';
  }
  return null;
}

const OS_GROUPS = [
  { id: 'os9', label: 'Mac OS 9', pill: 'Mac OS 9', subtitle: 'Recommended · Best all-around Classic Mac experience' },
  { id: 'os8', label: 'Mac OS 8', pill: 'Mac OS 8', subtitle: 'Platinum desktop · Fast on all hardware incl. Pi Zero 2 W' },
  { id: 'sys7', label: 'System 7', pill: 'System 7', subtitle: 'Classic 1990s Macs · Color 68k, Power Mac & Compact' },
  { id: 'sys6', label: 'System 6', pill: 'System 6', subtitle: 'Fast classic black-and-white Macintosh' },
  { id: 'early', label: 'Early Macs (System 1–5)', pill: 'System 1–5', subtitle: 'Original 1984–1987 black-and-white Macs' },
  { id: 'osx', label: 'Mac OS X', pill: 'Mac OS X', subtitle: 'Aqua desktop & Power Mac G5 3D (PC only)' },
  { id: 'win98', label: 'Windows 98', pill: 'Windows 98', subtitle: 'Windows 98 SE · Pentium II & 3dfx Voodoo2 3D' },
  { id: 'win95', label: 'Windows 95', pill: 'Windows 95', subtitle: 'Classic 32-bit Windows · Fast on all hardware incl. Pi Zero 2 W' },
  { id: 'win311', label: 'Windows 3.11', pill: 'Windows 3.11', subtitle: 'Windows for Workgroups 3.11 · Lightweight 16-bit desktop' },
  { id: 'pippin', label: 'Apple / Bandai Pippin', pill: 'Pippin', subtitle: 'Classic game console · Archive.org & USB games' },
];

function osGroup(c) {
  const mf = c.machine_family || c.machineFamily || c.family;
  const gos = String(c.guest_os || c.guestOS || '').toLowerCase();
  if (mf === 'pippin' || gos === 'pippin') return 'pippin';
  if (gos === 'win98' || gos === 'win98se') return 'win98';
  if (gos === 'win95') return 'win95';
  if (gos === 'win311' || gos === 'win3.11') return 'win311';
  const text = `${c.name || ''} ${c.id || ''} ${c.system || c.osVersion || ''}`.toLowerCase();
  if (mf === 'winpc' || mf === 'windowspc' || gos.startsWith('win') || /\bwindows\b/.test(text)) {
    if (text.includes('3.11') || text.includes('311')) return 'win311';
    if (text.includes('95')) return 'win95';
    return 'win98';
  }
  if (mf === 'powermac-osx' || mf === 'powermac-g5' || gos.startsWith('macosx-')) return 'osx';
  const v = String(c.system || c.osVersion || gos || '').trim();
  const nums = (v.match(/\d+/g) || []).map(Number);
  if (nums.length) {
    const maj = nums[0];
    if (maj >= 10) return 'osx';
    if (maj === 9) return 'os9';
    if (maj === 8) return 'os8';
    if (maj === 7) return 'sys7';
    if (maj === 6) return 'sys6';
    if (maj >= 1 && maj <= 5) return 'early';
  }
  if (text.includes('mac os x') || text.includes('os x')) return 'osx';
  if (text.includes('pippin')) return 'pippin';
  if (text.includes('mac os 9') || text.includes('os9')) return 'os9';
  if (text.includes('mac os 8') || text.includes('os8')) return 'os8';
  if (text.includes('system 7') || text.includes('sys7')) return 'sys7';
  if (text.includes('system 6') || text.includes('sys6')) return 'sys6';
  if (/\bsystem\s*[1-5]\b|\bsys[1-5]\b/.test(text)) return 'early';
  if (mf === 'compact68k') return 'early';
  if (mf === 'quadra800' || mf === 'oldworld-ppc') return 'sys7';
  return 'os9';
}

const EXTRA_DISK_FAMILIES = new Set(['powermac', 'quadra800', 'powermac-g5', 'winpc']);
const EXTRA_DISK_EXT_RE = /\.(img|dsk|raw|qcow2)$/i;
const EXTRA_DISK_BLANK_EXT_RE = /\.(img|dsk|raw)$/i;
const EXTRA_DISK_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,63}$/;

export function render() {
  const scope = new Scope();
  let data = null;
  let loadError = null;
  let selected = null;
  let cps = null;
  let cpError = null;
  let cpLoading = false;
  let mediaData = null;
  let mediaError = null;
  let cdBusy = false;
  let cdBlocked = null; // { action: 'eject'|'change', cd?, label?, message }
  let extraDisks = null;
  let extraDiskError = null;
  let extraDiskLoading = false;
  let extraDiskBusy = false;
  let catalogWait = null; // hostd answers catalog_state "loading" until it has fetched the catalog
  let catalogError = null;
  let appliedImageServers = JSON.stringify(store.settings?.applied?.['catalog.urls'] || []);
  let showOlder = false; // older versions of a family (Deluxe v1–v3 beside v4) stay hidden until asked
  let catalogGroupFilter = 'all';
  const openGroups = new Set(['os9']);
  let defaultGroupInitialized = false;

  const machinesEl = h('div', null, loading());
  const catalogEl = h('div', null, loading());
  const fileEl = h('div');
  const cpEl = h('div', null, loading());
  const extraEl = h('div', null, loading());
  const cdPanelEl = h('div', { class: 'cdrom-panel' }, loading());
  const cdromExtras = () => ({
    top: cdPanelEl,
    el: h('div'),
    update: () => renderCdPanel(),
  });
  const shared = scope.add(settingsPanels('storage', { extras: { 'CD-ROM': cdromExtras } }));
  let fileImport = null; // {name, fraction (upload), job}
  const fileInput = h('input', { type: 'file', accept: '.tar.gz,.tgz,application/gzip', class: 'visually-hidden', 'aria-label': 'Machine archive', 'data-machine-file': '' });
  fileInput.addEventListener('change', () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = '';
    if (file) importFile(file);
  });
  const fileWin = win({ title: 'Import from a File', icon: 'box' }, fileEl, fileInput);
  // 68k Macs (Quadra 800): the ROM a new 68k Mac needs (GET/POST /api/v1/roms; never its bytes back).
  let roms = null;
  const romEl = h('div');
  const romInput = h('input', { type: 'file', class: 'visually-hidden', 'aria-label': 'Quadra 800 ROM file', 'data-rom-file': '' });
  romInput.addEventListener('change', () => {
    const file = romInput.files && romInput.files[0];
    romInput.value = '';
    if (file) addRom(file);
  });
  const romWin = win({ title: 'Mac & Hardware ROMs', icon: 'mac' }, romEl, romInput);

  // Apple Pippin Console & Games
  let pippinData = null;
  let pippinError = null;
  let pippinSearch = '';
  let pippinRegion = 'all';
  const pippinEl = h('div', null, loading());
  const pippinRomInput = h('input', { type: 'file', class: 'visually-hidden', 'aria-label': 'Pippin Kinka ROM file', 'data-pippin-rom-file': '' });
  pippinRomInput.addEventListener('change', () => {
    const file = pippinRomInput.files && pippinRomInput.files[0];
    pippinRomInput.value = '';
    if (file) addPippinRom(file);
  });
  const pippinDiscInput = h('input', { type: 'file', accept: '.iso,.bin,.cue,.zip', class: 'visually-hidden', 'aria-label': 'Pippin game disc image', 'data-pippin-disc-file': '' });
  pippinDiscInput.addEventListener('change', () => {
    const file = pippinDiscInput.files && pippinDiscInput.files[0];
    pippinDiscInput.value = '';
    if (file) uploadPippinDisc(file);
  });
  const pippinWin = win({ title: 'Apple Pippin Console & Games', icon: 'pippin' }, pippinEl, pippinRomInput, pippinDiscInput);

  const el = h(
    'div',
    { class: 'page' },
    pageHeader(
      'storage',
      'Storage & Media',
      isWinTheme()
        ? 'Windows PCs, Mac OS machines, Apple Pippin consoles, checkpoints, and the shared volume.'
        : 'Mac OS machines, Apple Pippin consoles and games, checkpoints, and the shared volume.',
    ),
    h(
      'div',
      { class: 'two-col' },
      h('div', { class: 'col' }, win({ title: 'Machines', icon: 'storage' }, machinesEl), win({ title: 'Checkpoints', icon: 'storage' }, cpEl), win({ title: 'Additional Hard Drives', icon: 'disk' }, extraEl)),
      h('div', { class: 'col' }, win({ title: 'Import from Catalog', icon: 'network' }, catalogEl), fileWin, pippinWin, romWin, shared.el),
    ),
  );

  async function load() {
    try {
      data = await get('/api/v1/machines');
      loadError = null;
      const ids = (data.machines || []).map((m) => m.id);
      if (!selected || !ids.includes(selected)) selected = (data.machines || []).find((m) => m.active)?.id || ids[0] || null;
    } catch (err) {
      loadError = err;
    }
    renderMachines();
    renderCatalog();
    renderFileImport();
    if (data && data.catalog_state === 'loading' && !catalogError) waitForCatalog();
    await Promise.all([loadMedia(), loadRoms(), loadPippin(), loadCheckpoints(), loadExtraDisks()]);
    renderCatalog();
    renderMachines();
  }

  async function loadMedia() {
    try {
      mediaData = await get('/api/v1/media');
      mediaError = null;
    } catch (err) {
      mediaError = err;
    }
    renderCdPanel();
  }

  function renderCdPanel() {
    if (mediaError && !mediaData) {
      swap(cdPanelEl, errorState(mediaError, loadMedia));
      return;
    }
    if (!mediaData) {
      swap(cdPanelEl, loading());
      return;
    }
    const cdrom = mediaData.cdrom || {};
    const cdState = mediaData.cd || {};
    const drives = mediaData.cd_drives || [];
    const mediaList = (mediaData.media || []).filter((it) => it.can_insert);
    const os = osName();
    const insertedId = cdrom.inserted !== undefined ? cdrom.inserted : (cdState.inserted || null);
    const isPhysical = typeof insertedId === 'string' && insertedId.startsWith('drive:');
    const matchedDrive = isPhysical ? drives.find((d) => `drive:${d.id}` === insertedId) : null;
    const matchedMedia = !isPhysical && insertedId ? mediaList.find((it) => it.id === insertedId) : null;
    const discLabel = cdrom.label || matchedDrive?.label || matchedMedia?.label || insertedId || 'No disc inserted';
    const desiredCd = cdState.desired && cdState.desired !== 'none' ? cdState.desired : null;

    const tags = [
      insertedId ? badge(isPhysical ? 'Physical Drive' : 'ISO Inserted', 'ok') : badge('Empty', 'quiet'),
      cdrom.tray_open ? badge('Tray open', 'pending') : badge('Tray closed', 'quiet'),
      cdrom.tray_locked ? badge('Locked by guest', 'pending') : null,
      cdrom.guest_active ? (cdrom.live_supported ? badge('Live hot-swap', 'ok') : badge('Restart required', 'quiet')) : null,
    ].filter(Boolean);

    const driveInfo = drives.length
      ? drives.map((d) => `${d.label || d.kind}${d.product ? ` (${d.product})` : ''}: ${d.status === 'disc' ? 'disc ready' : d.status || 'empty'}`).join(' · ')
      : null;

    const detailRows = [
      ['Current disc', insertedId ? discLabel : 'No disc in drive'],
      ['Tray status', `${cdrom.tray_open ? 'Open' : 'Closed'}${cdrom.tray_locked ? ` · Locked by ${os}` : ''}`],
      cdrom.active_device ? ['Optical device', cdrom.active_device] : null,
      !cdrom.guest_active && desiredCd && desiredCd !== insertedId ? ['Next startup', desiredCd] : null,
      driveInfo ? ['Physical drive', driveInfo] : null,
    ].filter(Boolean);

    const blockedNotice = cdBlocked
      ? notice({
          level: 'warning',
          title: `${os} has locked the CD-ROM tray`,
          message: cdBlocked.message,
          actions: [
            cdBlocked.action === 'eject'
              ? button('Force Eject', {
                  variant: 'danger',
                  className: 'btn-small',
                  focusKey: 'cd-force-eject',
                  disabled: cdBusy,
                  onClick: () => ejectCd(true),
                })
              : button('Force Replace', {
                  variant: 'danger',
                  className: 'btn-small',
                  focusKey: 'cd-force-replace',
                  disabled: cdBusy,
                  onClick: () => changeCd(cdBlocked.cd, true, cdBlocked.label),
                }),
            button('Dismiss', {
              className: 'btn-small',
              focusKey: 'cd-force-dismiss',
              disabled: cdBusy,
              onClick: () => {
                cdBlocked = null;
                renderCdPanel();
              },
            }),
          ],
        })
      : null;

    swap(
      cdPanelEl,
      h(
        'div',
        { class: 'cdrom-head' },
        h('span', { class: 'cdrom-icon', html: pixelIcon('cd', 32) }),
        h(
          'div',
          { class: 'cdrom-meta' },
          h('div', { class: 'machine-head' }, h('strong', null, insertedId ? discLabel : 'CD-ROM Drive Empty'), h('span', { class: 'tag-row' }, ...tags)),
          h('p', { class: 'muted small' }, cdrom.paused
            ? `${os} is paused. Resume ${os} before changing discs.`
            : cdrom.guest_active && cdrom.live_supported
              ? `Swap or eject discs live without restarting ${os}.`
              : `Choose a disc image or connected physical CD/DVD drive.`),
        ),
      ),
      kv(detailRows, 'kv-compact'),
      blockedNotice,
      h(
        'div',
        { class: 'row-actions' },
        button(insertedId ? 'Swap Disc…' : 'Insert Disc…', {
          icon: 'cd',
          className: 'btn-small',
          focusKey: 'cd-swap',
          disabled: cdBusy || !!cdrom.paused,
          onClick: () => openSwapCdDialog(),
        }),
        button('Eject', {
          className: 'btn-small',
          focusKey: 'cd-eject',
          disabled: cdBusy || !insertedId || !!cdrom.paused,
          onClick: () => ejectCd(false),
        }),
      ),
    );
  }

  async function ejectCd(force = false) {
    if (cdBusy) return;
    cdBusy = true;
    renderCdPanel();
    try {
      const res = await post('/api/v1/media/cd/eject', force ? { force: true } : {});
      if (res) {
        mediaData = { ...(mediaData || {}), cd: res.cd || mediaData?.cd, cdrom: res.cdrom || mediaData?.cdrom };
      }
      cdBlocked = null;
      toast('CD-ROM ejected.', { level: 'ok', timeout: 5000 });
      await Promise.all([loadMedia(), refreshSettings().catch(() => {})]);
    } catch (err) {
      if (err && (err.code === 'tray-locked' || (err.status === 409 && err.body?.error?.tray_locked))) {
        cdBlocked = {
          action: 'eject',
          message: err.message || `${osName()} currently has the disc mounted and locked the tray. Put the disc away inside ${osName()} first, or use Force Eject.`,
        };
      } else {
        toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
      }
    } finally {
      cdBusy = false;
      renderCdPanel();
    }
  }

  async function changeCd(cdValue, force = false, label = null) {
    if (cdBusy || !cdValue) return;
    cdBusy = true;
    renderCdPanel();
    try {
      const body = force ? { cd: cdValue, force: true } : { cd: cdValue };
      const res = await post('/api/v1/media/cd/change', body);
      if (res) {
        mediaData = { ...(mediaData || {}), cd: res.cd || mediaData?.cd, cdrom: res.cdrom || mediaData?.cdrom };
      }
      cdBlocked = null;
      const cdrom = res && res.cdrom;
      const shown = label || cdrom?.label || cdValue;
      toast(cdValue === 'none' ? 'CD-ROM ejected.' : `Inserted ${shown} into CD-ROM drive.`, { level: 'ok', timeout: 6000 });
      await Promise.all([loadMedia(), refreshSettings().catch(() => {})]);
    } catch (err) {
      if (err && (err.code === 'tray-locked' || (err.status === 409 && err.body?.error?.tray_locked))) {
        cdBlocked = {
          action: 'change',
          cd: cdValue,
          label: label || cdValue,
          message: err.message || `${osName()} currently has the disc mounted and locked the tray. Eject inside ${osName()} first, or use Force Replace.`,
        };
      } else {
        toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
      }
    } finally {
      cdBusy = false;
      renderCdPanel();
    }
  }

  async function openSwapCdDialog() {
    await loadMedia();
    const drives = (mediaData && mediaData.cd_drives) || [];
    const mediaList = ((mediaData && mediaData.media) || []).filter((it) => it.can_insert);
    const cdrom = (mediaData && mediaData.cdrom) || {};
    const curVal = cdrom.inserted || (mediaData && mediaData.cd && mediaData.cd.desired) || 'none';
    const options = [
      ...drives.map((d) => ({
        value: `drive:${d.id}`,
        label: `${d.label || d.kind}${d.product ? ` — ${d.product}` : ''}${d.disc ? '' : ' (empty)'}`,
      })),
      ...mediaList.map((it) => ({
        value: it.id,
        label: `${it.label || it.name} (${formatBytes(it.bytes)})`,
      })),
    ];
    if (!options.length) {
      await dialog({
        title: 'No Discs Available',
        icon: 'cd',
        message: [
          'No CD/DVD images are in the media library and no physical optical drive was found.',
          'Drag an .iso, .toast, or .cdr image onto the Files page and choose Mount as CD, or insert a disc into a USB CD/DVD drive.',
        ],
        buttons: [{ label: 'OK', value: 'ok', variant: 'default', autofocus: true }],
      });
      return;
    }
    const selId = uid('cd-swap-pick');
    const sel = h(
      'select',
      { id: selId },
      ...options.map((o) => h('option', { value: o.value, selected: o.value === curVal }, o.label)),
    );
    const os = osName();
    const choice = await dialog({
      title: cdrom.inserted ? 'Swap CD-ROM Disc' : 'Insert CD-ROM Disc',
      icon: 'cd',
      message: [
        cdrom.guest_active && cdrom.live_supported
          ? `Select a disc image or physical drive to swap into the CD-ROM drive without restarting ${os}.`
          : `Select a disc image or physical drive for the CD-ROM drive.`,
      ],
      content: h('div', { class: 'field' }, h('label', { for: selId }, 'Disc or drive'), h('div', { class: 'select-wrap' }, sel)),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: cdrom.inserted ? 'Swap Disc' : 'Insert Disc', value: 'ok', variant: 'default', primary: true },
      ],
      onOpen: () => sel.focus(),
    });
    if (choice !== 'ok') return;
    const chosen = options.find((o) => o.value === sel.value);
    await changeCd(sel.value, false, chosen ? chosen.label : sel.value);
  }

  async function loadRoms() {
    try {
      roms = await get('/api/v1/roms');
    } catch {
      roms = null;
    }
    renderRoms();
  }

  function hasRomKind(kind) {
    if (!kind || !roms) return true;
    const byKinds = (roms.kinds || []).find((k) => k.kind === kind);
    if (byKinds) return !!byKinds.present;
    return (roms.roms || []).some((r) => r.kind === kind || r.family === kind);
  }

  function renderRoms() {
    if (!roms) return swap(romEl, h('p', { class: 'muted small' }, 'Not available.'));
    const kindsById = new Map((roms.kinds || []).map((k) => [k.kind, k]));
    const haveQuadra = (roms.roms || []).find((r) => r.family === 'quadra800') || kindsById.get('quadra800')?.present;
    const groups = [
      {
        title: 'Compact 68k (System 1–7.5.5)',
        kinds: ['mac-128k', 'mac-512k', 'mac-plus', 'mac-se-fdhd', 'mac-classic'],
      },
      {
        title: 'Quadra 68k (System 7.1–Mac OS 8.1)',
        kinds: ['quadra800'],
      },
      {
        title: 'Old World PowerPC (System 7.5.2–Mac OS 8.1)',
        kinds: ['pmac-7500', 'pmac-g3-beige'],
      },
      {
        title: 'Power Mac G5 (ATI 3D Graphics)',
        kinds: ['ati-radeon-9800', 'ati-radeon-7000'],
      },
      {
        title: 'Apple / Bandai Pippin',
        kinds: ['pippin'],
      },
    ];
    const groupEls = groups
      .map((g) => {
        const rows = g.kinds.map((id) => kindsById.get(id)).filter(Boolean);
        if (!rows.length) return null;
        return h(
          'div',
          { class: 'rom-group' },
          h('p', { class: 'rom-group-title' }, g.title),
          ...rows.map((k) =>
            h(
              'div',
              { class: 'rom-row' },
              h('div', { class: 'rom-row-meta' }, h('span', null, k.label), badge(k.present ? 'Installed' : 'Not installed', k.present ? 'ok' : 'quiet')),
              button(k.present ? 'Replace…' : 'Get ROM…', {
                className: 'btn-small',
                focusKey: k.kind === 'quadra800' ? 'download-quadra-rom' : `rom-${k.kind}`,
                onClick: () => openRomModal({ kind: k.kind, onDone: () => load() }),
              }),
            ),
          ),
        );
      })
      .filter(Boolean);

    swap(
      romEl,
      h('p', { class: 'win-intro' }, 'Apple system and video ROMs are copyrighted firmware and are not bundled in RetroBoot. Download verified ROMs over HTTPS or upload your own .rom files.'),
      kv([
        ['68k emulator', roms.emulator_68k ? 'Installed' : 'Not in this version of RetroBoot'],
        ['Quadra 800 ROM', haveQuadra ? 'On this computer' : 'Not added yet'],
      ]),
      h(
        'div',
        { class: 'row-actions' },
        button(haveQuadra ? 'Replace Quadra ROM…' : 'Add Quadra ROM File…', {
          className: 'btn-small',
          focusKey: 'add-rom',
          onClick: () => romInput.click(),
        }),
      ),
      ...groupEls,
    );
  }

  async function addRom(file) {
    if (file.size > 4 * 1024 * 1024) {
      toast('That file is too large to be a Mac ROM.', { level: 'error' });
      return;
    }
    try {
      const res = await uploadFile('/api/v1/roms', file, 'application/octet-stream');
      const r = res && res.rom;
      toast(r && r.added === false ? 'This computer already has that ROM.' : `${(r && r.label) || 'The ROM'} was added. You can now make a 68k Mac with New Blank Disk.`, { level: 'ok', timeout: 8000 });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
    await load();
  }

  async function loadPippin() {
    try {
      pippinData = await get('/api/v1/pippin/games');
      pippinError = null;
    } catch (err) {
      pippinError = err;
    }
    renderPippin();
    renderCatalog();
  }

  async function addPippinRom(file) {
    if (file.size > 8 * 1024 * 1024) {
      toast('That file is too large to be a Pippin Kinka ROM.', { level: 'error' });
      return;
    }
    try {
      const res = await uploadFile('/api/v1/roms?kind=pippin', file, 'application/octet-stream');
      const r = res && res.rom;
      toast(`${(r && r.label) || 'Pippin Kinka ROM'} added.`, { level: 'ok', timeout: 8000 });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
    await load();
  }

  async function uploadPippinDisc(file) {
    try {
      const job = asJob(await uploadFile(`/api/v1/pippin/games/upload?filename=${encodeURIComponent(file.name)}`, file, 'application/octet-stream'));
      if (job) {
        const final = await track(job, { label: `Adding ${file.name}` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${file.name} added to Pippin library.`), { level: 'ok', timeout: 8000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
    await loadPippin();
  }

  async function createPippinConsole() {
    try {
      const res = await post('/api/v1/machines/create-pippin', { ram_mb: 13, video_out: 'ntsc', boot_mode: 'chooser', activate: true });
      const name = (res && res.machine && res.machine.name) || 'Apple Pippin';
      toast(`${name} created and set as the startup system.`, { level: 'ok', timeout: 8000 });
      await Promise.all([load(), refreshSettings(), refreshStatus()]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
  }

  async function playPippinGame(game) {
    try {
      const job = asJob(await post(`/api/v1/pippin/games/${encodeURIComponent(game.id)}/play`, {}));
      if (job) {
        const final = await track(job, { label: `Launching ${game.title || game.id}` });
        if (final.state === 'succeeded') toast(doneMessage(final, `Playing ${game.title || game.id}.`), { level: 'ok', timeout: 7000 });
      }
      await Promise.all([load(), refreshStatus()]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
  }

  async function deletePippinGame(game) {
    const ok = await confirm({
      title: `Remove “${game.title || game.id}”?`,
      icon: 'stop',
      danger: true,
      message: [`Removes the Pippin disc image ${game.file_name || game.id} from this computer.`],
      confirmLabel: 'Remove Game',
    });
    if (!ok) return;
    try {
      await del(`/api/v1/pippin/games/${encodeURIComponent(game.id)}`);
      toast(`Removed ${game.title || game.id}.`, { level: 'ok', timeout: 6000 });
      await loadPippin();
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
  }

  async function downloadPippinGame(game) {
    let accepted = false;
    const chkId = uid('pippin-copy');
    const chk = h('input', { type: 'checkbox', id: chkId });
    const content = h(
      'div',
      { class: 'stack' },
      h('p', null, `Download “${game.display_name || game.title}” (${game.region_label || game.region || 'Pippin'}${game.archive_bytes ? `, ${formatBytes(game.archive_bytes)}` : ''}) from Archive.org and verify its SHA-1 checksum before adding it to your Pippin library.`),
      h(
        'div',
        { class: 'notice notice-info' },
        h('div', { class: 'notice-title' }, 'Copyright & Software License Notice'),
        h('p', { class: 'small' }, 'Bandai / Apple Pippin disc images are archived by third parties. Confirm you are authorized under applicable law or own the original media before downloading.'),
      ),
      h('label', { class: 'check', for: chkId }, chk, h('span', null, 'I confirm I am authorized to download and use this Pippin software.')),
    );
    let modal;
    chk.addEventListener('change', () => {
      accepted = !!chk.checked;
      const dlBtn = modal && modal.querySelector('[data-dl-confirm]');
      if (dlBtn) dlBtn.disabled = !accepted;
    });
    const choice = await dialog({
      title: `Download ${game.display_name || game.title}`,
      icon: 'pippin',
      content,
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Download Game', value: 'download', variant: 'default', primary: true, disabled: true, attrs: { 'data-dl-confirm': '' } },
      ],
      onOpen: (dlg) => {
        modal = dlg;
      },
    });
    if (choice !== 'download' || !accepted) return;
    try {
      const job = asJob(await post('/api/v1/pippin/games/download', { ids: [game.id], copyright_accepted: true }));
      if (job) {
        const final = await track(job, { label: `Downloading ${game.display_name || game.title}` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${game.display_name || game.title} is ready to play.`), { level: 'ok', timeout: 8000 });
      }
      await loadPippin();
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    }
  }

  function pippinSupported() {
    return Boolean(pippinData && pippinData.emulator_pippin !== false);
  }

  async function setupPippinFromCatalog() {
    pippinWin.scrollIntoView({ behavior: 'smooth', block: 'start' });
    const romOk = !!(pippinData && pippinData.rom && pippinData.rom.present);
    if (!romOk) {
      openRomModal({
        kind: 'pippin',
        machineName: 'Apple / Bandai Pippin',
        onDone: async () => {
          await loadRoms();
          await loadPippin();
          if (!((data && data.machines) || []).some((m) => m.family === 'pippin')) {
            await createPippinConsole();
          }
        },
      });
      return;
    }
    if (!((data && data.machines) || []).some((m) => m.family === 'pippin')) {
      await createPippinConsole();
    }
  }

  async function switchToPippin(m) {
    try {
      const mSet = store.settings || (await refreshSettings());
      if (!mSet) throw new Error('Settings are not available yet.');
      const res = await patch('/api/v1/settings', { revision: mSet.revision, changes: { 'machine.active': m.id } });
      await post('/api/v1/settings/apply', { revision: res.revision, restart: false });
      toast(`${m.name || 'Apple Pippin'} selected at startup. Restart Mac OS or Pippin to switch now.`, { level: 'ok', timeout: 8000 });
      await Promise.all([load(), refreshSettings().catch(() => {}), refreshStatus().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
  }

  function renderPippin() {
    if (pippinData && pippinData.emulator_pippin === false) {
      pippinWin.hidden = true;
      return;
    }
    pippinWin.hidden = false;
    if (pippinError && !pippinData) return swap(pippinEl, errorState(pippinError, loadPippin));
    if (!pippinData) return swap(pippinEl, loading());
    const haveConsole = !!(data && (data.machines || []).some((m) => m.family === 'pippin'));
    const romOk = !!(pippinData.rom && pippinData.rom.present);
    const installed = pippinData.installed || [];
    const catalog = [...(pippinData.catalog || [])];
    catalog.sort((a, b) => {
      const fa = a.featured ? (a.featured_rank ?? 0) : 9999;
      const fb = b.featured ? (b.featured_rank ?? 0) : 9999;
      if (fa !== fb) return fa - fb;
      return String(a.display_name || a.title || '').localeCompare(String(b.display_name || b.title || ''));
    });
    const q = pippinSearch.trim().toLowerCase();
    const filtered = catalog.filter((g) => {
      if (pippinRegion !== 'all' && String(g.region || 'other').toLowerCase() !== pippinRegion) return false;
      if (!q) return true;
      return `${g.display_name || ''} ${g.title || ''} ${g.source_label || ''}`.toLowerCase().includes(q);
    });

    const installedEl = installed.length
      ? h(
          'div',
          { class: 'pippin-game-list' },
          ...installed.map((g) =>
            h(
              'div',
              { class: 'pippin-game-row' },
              h(
                'div',
                { class: 'pippin-game-meta' },
                h('div', { class: 'tag-row' }, h('strong', null, g.title || g.file_name || g.id), g.active ? badge('Loaded', 'ok') : null),
                g.size_bytes ? h('span', { class: 'muted small' }, formatBytes(g.size_bytes)) : null,
              ),
              h(
                'div',
                { class: 'row-actions' },
                button('Play', { className: 'btn-small', onClick: () => playPippinGame(g) }),
                button('Remove', { className: 'btn-small', onClick: () => deletePippinGame(g) }),
              ),
            ),
          ),
        )
      : h('p', { class: 'muted small' }, 'No Pippin games installed yet. Download one from Archive.org below or upload an .iso/.bin/.cue/.zip disc.');

    const searchInput = h('input', {
      type: 'search',
      value: pippinSearch,
      placeholder: 'Search Archive.org Pippin library…',
      'aria-label': 'Search Pippin games',
      oninput: (e) => {
        pippinSearch = e.target.value;
        renderPippin();
      },
    });
    const regionSelect = h(
      'select',
      {
        'aria-label': 'Filter Pippin games by region',
        onchange: (e) => {
          pippinRegion = e.target.value;
          renderPippin();
        },
      },
      ...[
        ['all', 'All Regions'],
        ['usa', 'USA'],
        ['japan', 'Japan'],
        ['europe', 'Europe'],
        ['other', 'Other'],
      ].map(([v, label]) => h('option', { value: v, selected: pippinRegion === v }, label)),
    );

    const browserEl = filtered.length
      ? h(
          'div',
          { class: 'pippin-game-list' },
          ...filtered.slice(0, 40).map((g) =>
            h(
              'div',
              { class: 'pippin-game-row' },
              h(
                'div',
                { class: 'pippin-game-meta' },
                h(
                  'div',
                  { class: 'tag-row' },
                  h('strong', null, g.display_name || g.title),
                  g.featured ? badge('Featured', 'ok') : null,
                  g.region_label ? badge(g.region_label, 'neutral') : null,
                ),
                h('span', { class: 'muted small' }, [g.source_label, g.archive_bytes ? formatBytes(g.archive_bytes) : null].filter(Boolean).join(' · ')),
              ),
              h(
                'div',
                { class: 'row-actions' },
                g.installed
                  ? badge('Installed', 'ok')
                  : button('Download…', { className: 'btn-small', onClick: () => downloadPippinGame(g) }),
              ),
            ),
          ),
        )
      : h('p', { class: 'muted small' }, pippinData.catalog_error ? `Archive.org catalog unavailable: ${pippinData.catalog_error}` : 'No Pippin titles match your filter.');

    swap(
      pippinEl,
      h('p', { class: 'win-intro' }, 'Emulate an Apple / Bandai Pippin console powered by Taos PowerPC. Requires the Kinka 1.3 Boot ROM and Pippin CD-ROM disc images.'),
      kv([
        ['Pippin emulator', pippinData.emulator_pippin ? 'Installed' : 'Not available on this host'],
        ['Kinka 1.3 Boot ROM', romOk ? 'Installed' : 'Required — download or upload'],
        ['Installed games', String(installed.length)],
      ]),
      h(
        'div',
        { class: 'row-actions' },
        button(romOk ? 'Replace Kinka ROM…' : 'Download Kinka 1.3 ROM…', {
          className: 'btn-small',
          onClick: () => openRomModal({ kind: 'pippin', status: roms, onDone: () => { loadRoms(); loadPippin(); } }),
        }),
        button('Upload ROM File…', { className: 'btn-small', onClick: () => pippinRomInput.click() }),
        button('Upload Disc (.iso/.bin/.cue/.zip)…', { className: 'btn-small', onClick: () => pippinDiscInput.click() }),
        !haveConsole ? button('Create Pippin Console', { className: 'btn-small', onClick: createPippinConsole }) : null,
      ),
      h('h3', { class: 'subhead' }, 'Installed Games'),
      installedEl,
      h('h3', { class: 'subhead' }, 'Archive.org Pippin Game Library'),
      h('div', { class: 'pippin-filters' }, searchInput, h('div', { class: 'select-wrap' }, regionSelect), button('Refresh', { className: 'btn-small', onClick: async () => { pippinData = await get('/api/v1/pippin/games?refresh=1'); renderPippin(); } })),
      browserEl,
    );
  }

  /** GET /machines/catalog waits for the download (or reports why it failed); then reload the list. */
  function waitForCatalog() {
    if (catalogWait) return;
    catalogError = null;
    catalogWait = get('/api/v1/machines/catalog', { timeout: 60000 })
      .then(() => {
        catalogWait = null;
        return load();
      })
      .catch((err) => {
        catalogWait = null;
        catalogError = err;
        renderCatalog();
      });
  }

  async function loadCheckpoints() {
    if (!selected) {
      cps = null;
      renderCheckpoints();
      return;
    }
    cpLoading = true;
    renderCheckpoints();
    try {
      cps = await get(`/api/v1/machines/${encodeURIComponent(selected)}/checkpoints`);
      cpError = null;
    } catch (err) {
      cpError = err;
    }
    cpLoading = false;
    renderCheckpoints();
  }

  function supportsExtraDisks(m) {
    if (!m) return false;
    if (m.supports_extra_disks !== undefined) return !!m.supports_extra_disks;
    return EXTRA_DISK_FAMILIES.has(m.family || 'powermac');
  }

  async function loadExtraDisks() {
    if (!selected) {
      extraDisks = null;
      renderExtraDisks();
      return;
    }
    extraDiskLoading = true;
    renderExtraDisks();
    try {
      extraDisks = await get(`/api/v1/machines/${encodeURIComponent(selected)}/extra-disks`);
      extraDiskError = null;
    } catch (err) {
      extraDiskError = err;
    }
    extraDiskLoading = false;
    renderExtraDisks();
  }

  function renderExtraDisks() {
    if (loadError) return swap(extraEl, errorState(loadError, load));
    if (!data) return;
    const machines = data.machines || [];
    if (!machines.length) return swap(extraEl, emptyState('No machines to configure.', 'disk'));
    const m = machines.find((x) => x.id === selected) || machines[0];
    const pickId = uid('edm');
    const picker =
      machines.length > 1
        ? h(
            'div',
            { class: 'field-inline' },
            h('label', { for: pickId }, 'Machine'),
            h('div', { class: 'select-wrap' }, h('select', {
              id: pickId,
              'data-focus-key': 'ed-machine',
              onchange: (e) => {
                selected = e.target.value;
                loadCheckpoints();
                loadExtraDisks();
              },
            }, ...machines.map((x) => h('option', { value: x.id, selected: x.id === m.id }, x.name)))),
          )
        : null;

    const edOs = winMachine(m) ? 'Windows' : osName();
    const info = extraDisks && extraDisks.machine === m.id ? extraDisks : null;
    const supported = info ? !!info.supported : supportsExtraDisks(m);
    const maxDisks = (info && info.max_disks) || m.max_extra_disks || 4;
    const list = (info && info.extra_disks) || m.extra_disks || [];

    if (extraDiskLoading && !info && !m.extra_disks) {
      swap(extraEl, picker, loading());
      return;
    }
    if (extraDiskError && !info && !m.extra_disks) {
      swap(extraEl, picker, errorState(extraDiskError, loadExtraDisks));
      return;
    }
    if (!supported) {
      const famName = (FAMILY_TEXT[m.family] && FAMILY_TEXT[m.family].machine) || m.family || 'This machine';
      swap(
        extraEl,
        picker,
        notice({
          level: 'info',
          title: 'Additional hard drives are not supported',
          message: `${m.name} (${famName}) supports only its startup drive. Additional hard drives are available on Power Mac G4 / Mac OS X, Quadra 800, Power Mac G5, and Windows PCs.`,
        }),
      );
      return;
    }

    const running = !!m.in_use;
    const blockNote = running
      ? notice({
          level: 'info',
          title: `Shut down ${edOs} first`,
          message: `Shut down ${m.name} before adding or removing additional hard drives.`,
          actions: [button(`Shut Down ${edOs}…`, { icon: 'power', focusKey: 'ed-shutdown', onClick: async () => { await lifecycle('shutdown'); refreshStatus().catch(() => {}); load(); } })],
        })
      : null;

    const listEl = list.length
      ? h(
          'ul',
          { class: 'cp-list extra-disk-list' },
          ...list.map((d) =>
            h(
              'li',
              { class: 'cp extra-disk-row' },
              h(
                'div',
                null,
                h('div', { class: 'machine-head' }, h('strong', null, d.name), badge(String(d.format || 'raw').toUpperCase(), 'quiet')),
                h('p', { class: 'muted small' }, `${formatBytes(d.bytes)}${d.allocated_bytes != null ? ` · ${formatBytes(d.allocated_bytes)} used on disk` : ''}`),
              ),
              button('Remove…', {
                className: 'btn-small',
                variant: 'quiet',
                focusKey: `extra-remove-${d.name}`,
                disabled: running || extraDiskBusy,
                onClick: () => removeExtraDisk(m, d),
              }),
            ),
          ),
        )
      : emptyState(`${m.name} has no additional hard drives attached.`, 'disk');

    swap(
      extraEl,
      h('p', { class: 'win-intro' }, `Attach up to ${maxDisks} additional hard drives (${list.length} of ${maxDisks} used) alongside ${m.name}’s startup disk.`),
      picker,
      blockNote,
      listEl,
      h(
        'div',
        { class: 'row-actions' },
        button('Add Hard Drive…', {
          icon: 'plus',
          className: 'btn-small',
          focusKey: 'extra-disk-add',
          disabled: running || extraDiskBusy || list.length >= maxDisks,
          onClick: () => addExtraDiskDialog(m, info),
        }),
      ),
    );
  }

  async function addExtraDiskDialog(m, info) {
    const sizes = (info && info.blank_sizes_gb) || (m.family === 'quadra800' ? [1, 2, 4] : m.family === 'winpc' ? [1, 2, 4, 8, 16, 32] : [2, 4, 8, 16, 32, 64]);
    const existingNames = new Set(['disk.img', ...((info && info.extra_disks) || m.extra_disks || []).map((d) => d.name.toLowerCase())]);

    const [shareRes, mediaRes] = await Promise.all([
      get('/api/v1/share/list?path=').catch(() => ({ items: [] })),
      get('/api/v1/media').catch(() => ({ media: [] })),
    ]);
    const fileCandidates = [];
    for (const it of (shareRes && shareRes.items) || []) {
      if (it.kind === 'file' && EXTRA_DISK_EXT_RE.test(it.path || it.mac_name || '')) {
        fileCandidates.push({ key: `share:${it.path}`, mode: 'share', path: it.path, label: `${it.mac_name || it.path} (Files · ${formatBytes(it.bytes || 0)})`, defaultName: (it.path || '').split('/').pop() });
      }
    }
    for (const it of (mediaRes && mediaRes.media) || []) {
      if (EXTRA_DISK_EXT_RE.test(it.id || it.name || '')) {
        fileCandidates.push({ key: `media:${it.id}`, mode: 'media', media: it.id, label: `${it.label || it.name} (Media Library · ${formatBytes(it.bytes || 0)})`, defaultName: it.id });
      }
    }

    const modeName = uid('ed-mode');
    const blankRadio = h('input', { type: 'radio', name: modeName, id: uid('ed-rb'), value: 'blank', checked: true });
    const copyRadio = h('input', { type: 'radio', name: modeName, id: uid('ed-rc'), value: 'copy', disabled: !fileCandidates.length });
    const sizeId = uid('ed-size');
    const sizeSel = h('select', { id: sizeId }, ...sizes.map((g, i) => h('option', { value: String(g), selected: i === Math.min(1, sizes.length - 1) }, `${g} GB`)));
    const fileId = uid('ed-file');
    const fileSel = h(
      'select',
      { id: fileId, disabled: !fileCandidates.length },
      ...(fileCandidates.length ? fileCandidates.map((c) => h('option', { value: c.key }, c.label)) : [h('option', { value: '' }, 'No .img, .dsk, .raw, or .qcow2 files in Files')]),
    );
    const nameId = uid('ed-name');
    const nameInput = h('input', { type: 'text', id: nameId, maxlength: '64', placeholder: 'Optional (e.g. Games.img)', autocomplete: 'off', spellcheck: 'false' });
    const errEl = h('p', { class: 'field-error', hidden: true, role: 'alert' });
    const blankWrap = h('div', { class: 'field' }, h('label', { for: sizeId }, 'Blank disk size'), h('div', { class: 'select-wrap' }, sizeSel));
    const copyWrap = h('div', { class: 'field', hidden: true }, h('label', { for: fileId }, 'Disk image in Files or Media Library'), h('div', { class: 'select-wrap' }, fileSel));

    const syncMode = () => {
      const isBlank = blankRadio.checked;
      blankWrap.hidden = !isBlank;
      copyWrap.hidden = isBlank;
      errEl.hidden = true;
    };
    blankRadio.addEventListener('change', syncMode);
    copyRadio.addEventListener('change', syncMode);

    let payload = null;
    const choice = await dialog({
      title: `Add Hard Drive to “${m.name}”`,
      icon: 'disk',
      message: ['Create a new empty sparse disk image, or attach a copy of a .img, .dsk, .raw, or .qcow2 image from Files.'],
      content: h(
        'div',
        { class: 'subsection' },
        h(
          'div',
          { class: 'radio-row', role: 'radiogroup', 'aria-label': 'Drive source' },
          h('label', { class: 'radio', for: blankRadio.id }, blankRadio, h('span', null, 'Create blank disk')),
          h('label', { class: 'radio', for: copyRadio.id }, copyRadio, h('span', null, fileCandidates.length ? 'Copy from Files' : 'Copy from Files (none found)')),
        ),
        blankWrap,
        copyWrap,
        h('div', { class: 'field' }, h('label', { for: nameId }, 'File name (optional)'), nameInput, h('p', { class: 'muted small' }, 'Allowed extensions: .img, .dsk, .raw (plus .qcow2 when copying).')),
        errEl,
      ),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Attach Drive', value: 'ok', variant: 'default', primary: true },
      ],
      validate: () => {
        const isBlank = blankRadio.checked;
        let customName = nameInput.value.trim();
        let msg = null;
        if (customName) {
          if (/[\/\\,]|\.\./.test(customName) || customName.startsWith('.')) {
            msg = 'Use a plain file name without slashes, commas, or "..".';
          } else if (!EXTRA_DISK_NAME_RE.test(customName)) {
            msg = 'File name must start with a letter or digit and use only standard characters (max 64).';
          } else {
            const hasExt = /\.[A-Za-z0-9]+$/.test(customName);
            if (!hasExt) customName = `${customName}.img`;
            if (isBlank && !EXTRA_DISK_BLANK_EXT_RE.test(customName)) {
              msg = 'Blank disks must end in .img, .dsk, or .raw.';
            } else if (!isBlank && !EXTRA_DISK_EXT_RE.test(customName)) {
              msg = 'Copied disks must end in .img, .dsk, .raw, or .qcow2.';
            } else if (existingNames.has(customName.toLowerCase())) {
              msg = `“${customName}” is already attached to ${m.name}.`;
            }
          }
        }
        if (!isBlank && !fileCandidates.find((c) => c.key === fileSel.value)) {
          msg = 'Choose a disk image from Files.';
        }
        if (msg) {
          errEl.hidden = false;
          errEl.textContent = msg;
          return false;
        }
        if (isBlank) {
          payload = { mode: 'blank', size_gb: Number(sizeSel.value), ...(customName ? { name: customName } : {}) };
        } else {
          const picked = fileCandidates.find((c) => c.key === fileSel.value);
          payload = picked.mode === 'share'
            ? { mode: 'share', path: picked.path, ...(customName ? { name: customName } : {}) }
            : { mode: 'media', media: picked.media, ...(customName ? { name: customName } : {}) };
        }
        return true;
      },
    });
    if (choice !== 'ok' || !payload) return;
    extraDiskBusy = true;
    renderExtraDisks();
    try {
      const res = await post(`/api/v1/machines/${encodeURIComponent(m.id)}/extra-disks`, payload);
      const diskName = (res && res.disk && res.disk.name) || payload.name || 'Extra drive';
      toast(`Attached ${diskName} to ${m.name}.`, { level: 'ok', timeout: 7000 });
      await Promise.all([load(), refreshSettings().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 9000 });
    } finally {
      extraDiskBusy = false;
      renderExtraDisks();
    }
  }

  async function removeExtraDisk(m, d) {
    const ok = await confirm({
      title: `Remove “${d.name}” from ${m.name}?`,
      icon: 'stop',
      danger: true,
      message: [
        `Detaches and deletes the extra drive ${d.name} (${formatBytes(d.bytes)}) from ${m.name}.`,
        'This cannot be undone. Files on the startup disk or in the shared volume are not affected.',
      ],
      acknowledge: `I understand that ${d.name} and its contents will be deleted.`,
      confirmLabel: 'Remove Drive',
    });
    if (!ok) return;
    extraDiskBusy = true;
    renderExtraDisks();
    try {
      await del(`/api/v1/machines/${encodeURIComponent(m.id)}/extra-disks/${encodeURIComponent(d.name)}`);
      toast(`Removed ${d.name} from ${m.name}.`, { level: 'ok', timeout: 6000 });
      await Promise.all([load(), refreshSettings().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    } finally {
      extraDiskBusy = false;
      renderExtraDisks();
    }
  }

  function machineCard(m) {
    const activeDesired = currentValue('machine.active');
    const appliedActive = store.settings && store.settings.applied['machine.active'];
    const tags = [];
    if (m.in_use) tags.push(badge('Running', 'ok'));
    if (m.id === appliedActive) tags.push(badge('Startup machine', 'neutral'));
    if (m.id === activeDesired && m.id !== appliedActive) tags.push(badge('Next start', 'pending'));
    const used = m.disk_used_bytes;
    const total = m.disk_bytes;
    const pct = used != null && total ? used / total : null;
    const cap = pct != null ? progressBar(pct, `${m.name} disk usage`) : null;
    if (cap) cap.classList.add('capacity');
    const canChoose = m.id !== activeDesired && store.settings && store.settings.defs.has('machine.active');
    const winPc = winMachine(m);
    const machineIcon = winPc ? 'winpc' : m.family === 'pippin' ? 'pippin' : m.family === 'powermac-g5' ? 'powermac_g5' : 'storage';
    const sysDisplay = systemName(m.system, m.guest_os, m.family);
    return h(
      'li',
      { class: 'machine' },
      h('span', { class: 'machine-icon', html: pixelIcon(machineIcon, 32) }),
      h(
        'div',
        { class: 'machine-main' },
        h('div', { class: 'machine-head' }, h('strong', null, m.name), h('span', { class: 'tag-row' }, ...tags)),
        m.blank && m.startup_volume !== 'system'
          ? h('p', { class: 'muted' }, withFamily(winPc ? 'No Windows yet: start it up from a Windows install CD to install Windows.' : osxMachine(m) ? 'No Mac OS X yet: start it up from an install disc.' : 'No Mac OS yet: start it up from a Mac OS CD to install Mac OS.', m.family))
          : sysDisplay && sysDisplay !== m.name
            ? h('p', { class: 'muted' }, withFamily(sysDisplay, m.family))
            : m.family === 'quadra800' ? h('p', { class: 'muted' }, 'Color 68k Mac (Quadra 800)') : null,
        cap,
        h('p', { class: 'muted small' }, used != null ? `${formatBytes(used)} used of ${formatBytes(total)}` : `${formatBytes(total)} disk`, m.checkpoints != null ? ` · ${m.checkpoints} checkpoint${m.checkpoints === 1 ? '' : 's'}` : '', (m.extra_disks && m.extra_disks.length) ? ` · ${m.extra_disks.length} extra drive${m.extra_disks.length === 1 ? '' : 's'}` : ''),
        h(
          'div',
          { class: 'row-actions' },
          canChoose
            ? button('Use at Startup', {
                className: 'btn-small',
                focusKey: `use-${m.id}`,
                onClick: async () => {
                  const needRom = romKindForMachine(m);
                  if (needRom && !hasRomKind(needRom)) {
                    const got = await openRomModal({ kind: needRom, machineName: m.name, onDone: () => loadRoms() });
                    if (!got) return;
                  }
                  setDraft('machine.active', m.id);
                  toast(`${m.name} will be the startup machine after you apply and restart. Review the change at the bottom of the page.`, { level: 'info', timeout: 7000 });
                  renderMachines();
                },
              })
            : null,
          button('Options…', {
            className: 'btn-small',
            variant: 'quiet',
            focusKey: `options-${m.id}`,
            onClick: () => openMachineOptions(m),
          }),
          button('Checkpoints', {
            className: 'btn-small',
            variant: 'quiet',
            focusKey: `cps-${m.id}`,
            onClick: () => {
              selected = m.id;
              loadCheckpoints();
              loadExtraDisks();
              cpEl.closest('.win').scrollIntoView({ behavior: 'smooth', block: 'start' });
            },
          }),
          supportsExtraDisks(m)
            ? button('Extra Drives', {
                className: 'btn-small',
                variant: 'quiet',
                focusKey: `extra-disks-${m.id}`,
                onClick: () => {
                  selected = m.id;
                  loadCheckpoints();
                  loadExtraDisks();
                  extraEl.closest('.win').scrollIntoView({ behavior: 'smooth', block: 'start' });
                },
              })
            : null,
          button(osxMachine(m) ? 'Start Up from Disc…' : 'Start Up from CD…', { className: 'btn-small', variant: 'quiet', focusKey: `cd-${m.id}`, onClick: () => startFromCd(m) }),
          button('Remove…', { className: 'btn-small', variant: 'quiet', focusKey: `remove-${m.id}`, onClick: () => removeMachine(m) }),
        ),
      ),
    );
  }

  function renderMachines() {
    if (loadError) return swap(machinesEl, errorState(loadError, load));
    if (!data) return;
    const list = data.machines || [];
    const hasWinBlank = (data.blank_kinds || []).some((k) => k.family === 'winpc' && k.supported !== false);
    swap(
      machinesEl,
      list.length ? h('ul', { class: 'machine-list' }, ...list.map(machineCard)) : emptyState('No machines yet. Import one from the catalog.', 'storage'),
      h(
        'div',
        { class: 'row-actions' },
        button('New Blank Disk…', { icon: 'plus', className: 'btn-small', focusKey: 'new-blank', onClick: () => newBlankDisk() }),
        hasWinBlank ? button('New Blank Windows PC Disk…', { icon: 'winpc', className: 'btn-small', focusKey: 'new-blank-winpc', onClick: () => newBlankDisk('winpc') }) : null,
      ),
      h('p', { class: 'muted small' }, 'The startup machine is chosen in ', h('a', { href: '#/machine', onclick: (e) => (e.preventDefault(), goToSetting('machine.active')) }, 'Machine & Startup'), `. Changing it takes effect when ${osName()} restarts.`),
    );
  }

  function tagBadge(label) {
    const b = badge(label, 'quiet');
    if (/kids/i.test(label)) b.classList.add('badge-kids');
    else if (/ready to play/i.test(label)) b.classList.add('badge-ready');
    else if (/color 68k|compact mac|power mac|mac os x|windows pc|3dfx|pippin|classic/i.test(label)) b.classList.add('badge-arch');
    return b;
  }

  function friendlyTagsForCatalog(c) {
    const rawTags = Array.isArray(c.tags) ? c.tags : [];
    const out = [];
    const seen = new Set();
    const push = (label) => {
      if (!label) return;
      const key = label.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      out.push(label);
    };
    for (const raw of rawTags) {
      const t = String(raw || '').trim();
      const low = t.toLowerCase();
      if (!t || low === 'recommended' || low === 'os9' || low === 'retro') continue;
      if (low === '68k') push(c.machine_family === 'compact68k' ? 'Compact Mac' : 'Color 68k');
      else if (low === 'compact' || low === 'compact68k' || low === 'compact 68k') push('Compact Mac');
      else if (low === 'oldworld' || low === 'oldworld-ppc' || low === 'ppc' || low === 'power mac 7500') push('Power Mac');
      else if (low === 'powermac-g5' || low === 'powermacg5') push('Power Mac G5');
      else if (low === 'winpc' || low === 'windowspc') push('Windows PC');
      else if (low === 'win98' || low === 'win98se') push('Windows 98');
      else if (low === 'win95') push('Windows 95');
      else if (low === 'win311' || low === 'win3.11') push('Windows 3.11');
      else if (low === '3dfx' || low === 'voodoo2') push('3dfx Voodoo2');
      else if (low === 'clean') push('Clean Install');
      else if (low === 'deluxe' || low === 'superdeluxe' || low === 'mega-deluxe' || low === 'period') push('Ready to Play');
      else if (low === 'kids' || low === 'family' || low === 'kids & family') push('Kids & Family');
      else if (low === 'games') push('Games');
      else if (low === 'creative') push('Creative');
      else if (low === 'audio') push('Music & Audio');
      else if (low === 'educational') push('Educational');
      else if (low === 'classic') push('Classic');
      else if (low === 'osx' || low === 'mac os x') push('Mac OS X');
      else if (low === 'jaguar') push('Jaguar');
      else if (low === 'panther') push('Panther');
      else if (low === 'tiger') push('Tiger');
      else push(t);
    }
    if (c.machine_family === 'quadra800') push('Color 68k');
    else if (c.machine_family === 'compact68k') push('Compact Mac');
    else if (c.machine_family === 'oldworld-ppc') push('Power Mac');
    else if (c.machine_family === 'powermac-g5') push('Power Mac G5');
    else if (c.machine_family === 'winpc') push('Windows PC');
    return out;
  }

  function catalogItem(c, several) {
    const myJobId = importJobs.get(entryKey(c)) || c.job;
    const job = activeJobs('machines.import').find((j) => j.id === myJobId);
    const displayTags = friendlyTagsForCatalog(c);
    const romKind = romKindForCatalog(c);
    const romMissing = romKind && roms ? !hasRomKind(romKind) : false;
    const paused = !job && !c.imported && c.partial_bytes > 0 && !c.partial_complete;
    const pctPartial = paused && c.download_bytes ? Math.min(1, c.partial_bytes / c.download_bytes) : null;
    const highlights = Array.isArray(c.highlights) ? c.highlights : [];
    const familySuffix = c.machine_family === 'quadra800'
      ? ' · Color 68k'
      : c.machine_family === 'compact68k'
        ? ' · Compact Mac'
        : c.machine_family === 'oldworld-ppc'
          ? ' · Power Mac'
          : c.machine_family === 'powermac-g5'
            ? ' · Power Mac G5'
            : c.machine_family === 'winpc'
              ? ' · Windows PC'
              : '';
    return h(
      'li',
      { class: 'catalog-item' },
      h(
        'div',
        { class: 'machine-head' },
        h('strong', null, c.name),
        h(
          'span',
          { class: 'tag-row' },
          several && c.catalog_label ? badge(c.catalog_label, 'quiet') : null,
          c.recommended ? badge('Recommended', 'ok') : null,
          ...displayTags.map((t) => tagBadge(t)),
          romMissing ? badge('Needs ROM', 'pending') : null,
          c.older ? badge('Older version', 'quiet') : null,
          c.imported ? badge('Installed', 'ok') : null,
        ),
      ),
      c.description || c.summary ? h('p', null, c.description || c.summary) : null,
      highlights.length
        ? h('div', { class: 'catalog-highlights' }, ...highlights.map((item) => badge(item, 'quiet')))
        : null,
      h('p', { class: 'muted small' }, `Download ${formatBytes(c.download_bytes)}`, c.disk_bytes || c.installed_bytes ? ` · ${formatBytes(c.disk_bytes || c.installed_bytes)} ${c.machine_family === 'compact68k' && !c.diskCapacityBytes ? 'installed' : 'disk'}` : '', familySuffix),
      paused
        ? h(
            'div',
            { class: 'catalog-paused', role: 'status' },
            h('p', { class: 'muted small' }, `Paused · ${formatBytes(c.partial_bytes)}${c.download_bytes ? ` of ${formatBytes(c.download_bytes)}` : ''} downloaded`),
            pctPartial != null ? progressBar(pctPartial, `Paused download of ${c.name}`) : null,
          )
        : null,
      c.sha256
        ? h(
            'details',
            { class: 'disclosure catalog-details' },
            h('summary', null, h('span', { class: 'small muted' }, 'Verification details')),
            h('p', { class: 'hash' }, h('span', { class: 'muted small' }, 'SHA-256 '), h('code', { title: c.sha256 }, c.sha256), copyButton(c.sha256, 'Copy', { what: 'checksum', ariaLabel: `Copy SHA-256 for ${c.name}`, compact: true })),
          )
        : null,
      job
        ? h('div', { class: 'inline-job', role: 'status' }, progressBar(typeof job.progress === 'number' ? job.progress : null, `Importing ${c.name}`), h('p', { class: 'muted small' }, job.message || 'Importing…'))
        : c.imported
          ? null
          : h('div', { class: 'row-actions' }, button(paused ? 'Resume' : 'Import', { icon: 'download', className: 'btn-small', focusKey: `import-${entryKey(c)}`, onClick: () => startImport(c) })),
    );
  }

  function pippinCatalogItem() {
    const existing = ((data && data.machines) || []).find((m) => m.family === 'pippin');
    const isActive = !!(existing && existing.active);
    const actions = [];
    if (!existing) {
      actions.push(button('Set Up Pippin…', { icon: 'pippin', className: 'btn-small', focusKey: 'catalog-setup-pippin', onClick: setupPippinFromCatalog }));
    } else if (!isActive) {
      actions.push(button('Use at Startup', { icon: 'pippin', className: 'btn-small', focusKey: 'catalog-use-pippin', onClick: () => switchToPippin(existing) }));
    }
    actions.push(button('Open Pippin Library', { className: 'btn-small', focusKey: 'catalog-open-pippin', onClick: () => pippinWin.scrollIntoView({ behavior: 'smooth', block: 'start' }) }));
    return h(
      'li',
      { class: 'catalog-item' },
      h(
        'div',
        { class: 'machine-head' },
        h('strong', null, 'Apple / Bandai Pippin'),
        h(
          'span',
          { class: 'tag-row' },
          badge('Console', 'quiet'),
          badge('Pippin', 'badge-arch'),
          existing ? badge(isActive ? 'Active' : 'Installed', 'ok') : null,
        ),
      ),
      h('p', null, 'Turn RetroBoot into an Apple / Bandai Pippin game console with Archive.org or USB games. Switch between Mac OS and Pippin anytime.'),
      h('p', { class: 'muted small' }, '4 MB Kinka 1.3 ROM + Archive.org / USB games · 640×480'),
      h('div', { class: 'row-actions' }, ...actions),
    );
  }

  function renderCatalog() {
    if (loadError) return swap(catalogEl, errorState(loadError, load));
    if (!data) return;
    const all = data.catalog || [];
    const catalogs = data.catalogs || [];
    const several = catalogs.length > 1;
    const olderCount = all.filter((c) => c.older).length;
    const baseItems = all.filter((c) => showOlder || !c.older || importJobs.has(entryKey(c)));
    const fetching = data.catalog_state === 'loading' && !all.length;
    const pippinOk = pippinSupported();
    const existingPippin = ((data && data.machines) || []).find((m) => m.family === 'pippin');

    const grouped = new Map();
    for (const c of baseItems) {
      const gid = osGroup(c);
      if (!grouped.has(gid)) grouped.set(gid, []);
      grouped.get(gid).push(c);
    }

    const groups = [];
    for (const g of OS_GROUPS) {
      if (g.id === 'pippin') {
        if (pippinOk) {
          groups.push({
            ...g,
            count: 1,
            installedCount: existingPippin ? 1 : 0,
            renderList: () => h('ul', { class: 'catalog-list' }, pippinCatalogItem()),
          });
        }
        continue;
      }
      const list = grouped.get(g.id) || [];
      if (!list.length) continue;
      groups.push({
        ...g,
        count: list.length,
        installedCount: list.filter((c) => c.imported).length,
        renderList: () => h('ul', { class: 'catalog-list' }, ...list.map((c) => catalogItem(c, several))),
      });
    }

    if (!defaultGroupInitialized && groups.length) {
      const preferred = isWinTheme() ? 'win98' : 'os9';
      if (groups.some((g) => g.id === preferred)) {
        openGroups.clear();
        openGroups.add(preferred);
      } else if (!groups.some((g) => openGroups.has(g.id))) {
        openGroups.clear();
        openGroups.add(groups[0].id);
      }
      defaultGroupInitialized = true;
    }

    if (catalogGroupFilter !== 'all' && !groups.some((g) => g.id === catalogGroupFilter)) {
      catalogGroupFilter = 'all';
    }

    const totalCount = groups.reduce((acc, g) => acc + g.count, 0);
    const makeOsPill = (id, label) => {
      const b = button(label, {
        className: `btn-small era-pill${catalogGroupFilter === id ? ' is-selected' : ''}`,
        focusKey: `os-pill-${id}`,
        onClick: () => {
          catalogGroupFilter = id;
          if (id !== 'all') openGroups.add(id);
          renderCatalog();
          if (id !== 'all') {
            const sec = catalogEl.querySelector(`.catalog-os-group[data-os-group="${id}"]`);
            if (sec) sec.focus();
          }
        },
      });
      b.setAttribute('aria-pressed', String(catalogGroupFilter === id));
      b.dataset.osPill = id;
      return b;
    };
    const pillBar = groups.length > 1
      ? h(
          'div',
          { class: 'catalog-eras', role: 'group', 'aria-label': isWinTheme() ? 'Filter systems by OS version' : 'Filter Macs by OS version' },
          makeOsPill('all', `All (${totalCount})`),
          ...groups.map((g) => makeOsPill(g.id, `${g.pill} (${g.count})`)),
        )
      : null;

    const olderId = 'catalog-older';
    const olderToggle = olderCount
      ? h(
          'p',
          { class: 'small' },
          h('input', { type: 'checkbox', id: olderId, checked: showOlder, onchange: (e) => ((showOlder = e.target.checked), renderCatalog()) }),
          ' ',
          h('label', { for: olderId }, `Show older versions (${olderCount})`),
        )
      : null;
    // A catalog that failed while another loaded: say which one (RetroBoot downloads, Internet).
    const failed = all.length ? catalogs.filter((k) => k.state === 'error') : [];
    const err = catalogError || (data.catalog_state === 'error' ? { message: data.catalog_error || 'The catalog could not be loaded.' } : null);

    const visibleGroups = catalogGroupFilter === 'all' ? groups : groups.filter((g) => g.id === catalogGroupFilter);
    const renderGroupSection = (g) => {
      const isOpen = catalogGroupFilter !== 'all' || openGroups.has(g.id);
      const countLabel = g.id === 'pippin' ? 'Console' : `${g.count} edition${g.count === 1 ? '' : 's'}`;
      const det = h(
        'details',
        {
          class: 'disclosure catalog-os-group',
          open: isOpen,
          tabindex: '-1',
          'data-os-group': g.id,
          ontoggle: () => {
            if (catalogGroupFilter === 'all') {
              if (det.open) openGroups.add(g.id);
              else openGroups.delete(g.id);
            }
          },
        },
        h(
          'summary',
          { class: 'catalog-os-summary' },
          h(
            'div',
            { class: 'catalog-os-head' },
            h(
              'div',
              { class: 'catalog-os-title-row' },
              h('strong', null, g.label),
              h(
                'span',
                { class: 'tag-row' },
                badge(countLabel, 'quiet'),
                g.installedCount ? badge(`${g.installedCount} installed`, 'ok') : null,
              ),
            ),
            h('span', { class: 'catalog-os-sub muted small' }, g.subtitle),
          ),
        ),
        h('div', { class: 'catalog-os-body' }, g.renderList()),
      );
      return det;
    };

    let body;
    if (baseItems.length && visibleGroups.length) {
      body = h('div', { class: 'catalog-os-groups' }, ...visibleGroups.map(renderGroupSection));
    } else if (err) {
      const errBlock = notice({ level: 'warning', title: 'The catalog couldn’t be loaded', message: friendlyMessage(err), actions: [button('Try Again', { icon: 'refresh', className: 'btn-small', focusKey: 'catalog-retry', onClick: () => (renderCatalogLoading(), waitForCatalog()) })] });
      body = pippinOk ? h('div', null, errBlock, ...visibleGroups.map(renderGroupSection)) : errBlock;
    } else if (fetching) {
      body = loading(isWinTheme() ? 'Loading the machine library…' : 'Loading the Mac library…');
    } else if (visibleGroups.length) {
      body = h('div', { class: 'catalog-os-groups' }, ...visibleGroups.map(renderGroupSection));
    } else {
      body = emptyState('The catalog has no machines right now.', 'network');
    }

    swap(
      catalogEl,
      h(
        'p',
        { class: 'win-intro' },
        catalogs.some((k) => k.id === 'lab')
          ? (isWinTheme()
            ? 'Download a ready-made Windows PC or Mac from RetroBoot downloads or the internet catalog. Pick an OS group below to browse editions; your current machine keeps running while it downloads.'
            : 'Download a ready-made Mac from RetroBoot downloads or the internet catalog. Pick an OS group below to browse editions; your current Mac keeps running while it downloads.')
          : (isWinTheme()
            ? 'Download a ready-made Windows PC or Mac. Pick an OS group below to browse editions; imports need an internet connection, and your current machine keeps running meanwhile.'
            : 'Download a ready-made Mac. Pick an OS group below to browse editions; imports need an internet connection, and your current Mac keeps running meanwhile.'),
      ),
      pillBar,
      body,
      olderToggle,
      ...failed.map((k) => notice({ level: 'warning', title: `${k.label} couldn’t be loaded`, message: k.error || '' })),
      data.upload_supported ? null : h('p', { class: 'muted small planned' }, badge('Planned', 'quiet'), ' Importing a disk archive from this device is not available yet.'),
    );
  }

  function renderCatalogLoading() {
    catalogError = null;
    renderCatalog();
  }

  /** Machine archives: a .tar.gz with config.json and disk.img (the catalog's format, sparse-friendly). */
  function renderFileImport() {
    fileWin.hidden = !(data && data.upload_supported);
    if (fileWin.hidden) return;
    const job = fileImport && fileImport.job ? activeJobs('machines.import').find((j) => j.id === fileImport.job.id) || fileImport.job : null;
    let body;
    if (fileImport && !fileImport.job) {
      body = [h('p', null, formatTransferText(`Uploading ${fileImport.name}…`, fileImport)), progressBar(fileImport.fraction, `Uploading ${fileImport.name}`)];
    } else if (job) {
      body = [h('p', null, job.message || `Importing ${fileImport.name}…`), progressBar(typeof job.progress === 'number' ? job.progress : null, `Importing ${fileImport.name}`)];
    } else {
      body = [
        h('div', { class: 'row-actions' }, button('Choose a File…', { icon: 'box', className: 'btn-small', focusKey: 'import-file', onClick: () => fileInput.click() })),
      ];
    }
    swap(
      fileEl,
      h('p', { class: 'win-intro' }, `Add a ${osName()} machine from a machine archive (a .tar.gz file with config.json and disk.img, as in the catalog). RetroBoot checks the archive and adds a new machine; your current machine isn’t changed.${isWinTheme() ? '' : ' OS X archives may include startup memory and require RetroBoot with OS X support.'}`),
      ...body,
    );
  }

  async function importFile(file) {
    if (fileImport) return;
    if (!/\.(tar\.gz|tgz)$/i.test(file.name)) {
      toast('Choose a machine archive (its name ends in .tar.gz).', { level: 'error' });
      return;
    }
    const ok = await confirm({
      title: `Import ${file.name}?`,
      icon: 'note',
      message: [`RetroBoot uploads ${formatBytes(file.size)}, checks the archive, and adds it as a new machine. Your current machine isn't changed. ${osName()} keeps running meanwhile.`],
      confirmLabel: 'Import',
    });
    if (!ok) return;
    const name = file.name.replace(/\.(tar\.gz|tgz)$/i, '').slice(0, 100);
    const meter = createTransferMeter(file.size);
    fileImport = { name: file.name, fraction: 0, loaded: 0, total: file.size, speed: null, eta: null, job: null };
    renderFileImport();
    try {
      const res = await uploadFile(`/api/v1/machines/import?name=${encodeURIComponent(name)}`, file, 'application/gzip', (f, info) => {
        fileImport.fraction = f;
        if (info && typeof info.loaded === 'number') {
          fileImport.loaded = info.loaded;
          fileImport.total = info.total;
          const r = meter.update(info.loaded);
          fileImport.speed = r.speed;
          fileImport.eta = r.eta;
        }
        renderFileImport();
      });
      const job = asJob(res);
      if (job) {
        fileImport.job = job;
        renderFileImport();
        const final = await track(job, { label: `Importing ${name}` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${name} was imported. Choose Use at Startup to start up from it.`), { level: 'ok', timeout: 8000 });
        else toast(doneMessage(final, `${name} wasn't imported.`), { level: 'error', timeout: 8000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    fileImport = null;
    renderFileImport();
    await Promise.all([load(), refreshSettings().catch(() => {})]);
  }

  async function startImport(c) {
    const resuming = !c.imported && c.partial_bytes > 0 && !c.partial_complete;
    const rem = resuming && c.download_bytes ? Math.max(0, c.download_bytes - c.partial_bytes) : c.download_bytes;
    const payload = c.catalog ? { catalog_id: c.id, catalog: c.catalog } : { catalog_id: c.id };
    const needRom = romKindForCatalog(c);
    if (!resuming && needRom && roms && !hasRomKind(needRom)) {
      const got = await openRomModal({ kind: needRom, machineName: c.name, onDone: () => loadRoms() });
      if (!got) return;
    }
    const isWinPkg = c.machine_family === 'winpc'
      || c.machineFamily === 'windowsPC'
      || String(c.guest_os || c.guestOS || '').toLowerCase().startsWith('win')
      || /^win/i.test(String(c.id || ''));
    if (isWinPkg) payload.copyright_accepted = true;
    if (!resuming && isG5CompatibleOsx(c) && isX86Host()) {
      const g5Choice = await openG5ImportModal(c, { status: store.status });
      if (!g5Choice) return;
      payload.family = g5Choice.family;
      if (g5Choice.settings) payload.settings = g5Choice.settings;
    } else if (!resuming && isWinPkg) {
      const ok = await confirm({
        title: `Copyright & Software License Notice — ${c.name}`,
        icon: 'caution',
        message: [
          'Microsoft Windows operating systems, bundled software, and drivers remain copyright Microsoft Corporation and their respective authors.',
          'RetroBoot is not affiliated with Microsoft. By downloading or installing this Windows image, you confirm that you understand the copyright notice and are responsible for your right to use the software.',
          `RetroBoot downloads ${formatBytes(c.download_bytes)}, verifies it, and adds ${c.name} as a new machine. Your current machine isn’t changed.`,
        ],
        acknowledge: 'I understand the copyright notice and confirm I am responsible for my right to use this software.',
        confirmLabel: 'Download & Import',
      });
      if (!ok) return;
    } else {
      const ok = await confirm({
        title: `${resuming ? 'Resume downloading' : 'Import'} ${c.name}?`,
        icon: 'note',
        message: [
          resuming
            ? `RetroBoot continues the paused download (${formatBytes(rem)} remaining), verifies the download, and adds ${c.name}. Your current machine isn't changed.`
            : `RetroBoot downloads ${formatBytes(c.download_bytes)}, verifies it, and adds it as a new machine. Your current machine isn't changed.`,
        ],
        confirmLabel: resuming ? 'Resume' : 'Import',
      });
      if (!ok) return;
    }
    try {
      const job = asJob(await post('/api/v1/machines/import', payload));
      if (!job) return;
      importJobs.set(entryKey(c), job.id);
      renderCatalog();
      const final = await track(job, { label: `Importing ${c.name}` });
      importJobs.delete(entryKey(c));
      if (final.state === 'succeeded') toast(doneMessage(final, `${c.name} was imported. Choose it in Machine & Startup to use it.`), { level: 'ok', timeout: 8000 });
      await Promise.all([load(), refreshSettings().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
      load();
    }
  }

  function renderCheckpoints() {
    if (loadError) return swap(cpEl, errorState(loadError, load));
    if (!data) return;
    const machines = data.machines || [];
    if (!machines.length) return swap(cpEl, emptyState('No machines to checkpoint.', 'storage'));
    const m = machines.find((x) => x.id === selected) || machines[0];
    const pickId = uid('cpm');
    const picker =
      machines.length > 1
        ? h(
            'div',
            { class: 'field-inline' },
            h('label', { for: pickId }, 'Machine'),
            h('div', { class: 'select-wrap' }, h('select', { id: pickId, 'data-focus-key': 'cp-machine', onchange: (e) => ((selected = e.target.value), loadCheckpoints(), loadExtraDisks()) }, ...machines.map((x) => h('option', { value: x.id, selected: x.id === m.id }, x.name)))),
          )
        : null;
    const cpOs = winMachine(m) ? 'Windows' : osName();
    const explain = h('p', { class: 'win-intro' }, m.guest_os?.startsWith('macosx-')
      ? 'A checkpoint keeps this Mac’s disk and startup memory together. Restoring brings both back. Mac OS X must shut down cleanly first.'
      : `A checkpoint is a copy of a machine’s disk that you can go back to later. RetroBoot takes and restores checkpoints only while ${cpOs} is shut down cleanly, so the disk is never copied halfway through a write.`);
    let body;
    if (cpLoading && !cps) body = loading();
    else if (cpError) body = errorState(cpError, loadCheckpoints);
    else if (cps) {
      const blocked = cps.blocked_reason;
      const running = m.in_use;
      const blockNote = blocked
        ? notice({
            level: 'info',
            title: running ? `Shut down ${cpOs} first` : 'Checkpoints are unavailable right now',
            message: blocked,
            actions: running ? [button(`Shut Down ${cpOs}…`, { icon: 'power', focusKey: 'cp-shutdown', onClick: async () => { await lifecycle('shutdown'); refreshStatus().catch(() => {}); load(); } })] : null,
          })
        : null;
      const isFresh = (cp) => cp.label === 'Fresh Install' || cp.kind === 'fresh';
      const list = (cps.checkpoints || []).length
        ? h(
            'ul',
            { class: 'cp-list' },
            ...cps.checkpoints.map((cp) => {
              const fresh = isFresh(cp);
              return h(
                'li',
                { class: 'cp' },
                h(
                  'div',
                  null,
                  h('div', { class: 'machine-head' }, h('strong', null, cp.label || 'Checkpoint'), fresh ? badge('Automatic', 'quiet') : null),
                  h('p', { class: 'muted small' }, `${fmtDateTime(cp.created_at)} · ${relTime(cp.created_at)}${cp.size_bytes ? ` · ${formatBytes(cp.size_bytes)}` : ''}`),
                ),
                button(fresh ? 'Reset to Fresh Install…' : 'Restore…', {
                  className: 'btn-small',
                  focusKey: `restore-${cp.id}`,
                  disabled: !!blocked || cps.can_restore === false,
                  onClick: () => (fresh ? resetFresh(m, cp) : restore(m, cp)),
                }),
              );
            }),
          )
        : emptyState(`${m.name} has no checkpoints yet.`, 'storage');
      body = h(
        'div',
        null,
        blockNote,
        list,
        h('div', { class: 'row-actions' }, button('Create Checkpoint…', { icon: 'plus', focusKey: 'cp-create', disabled: !!blocked || cps.can_create === false, onClick: () => create(m) })),
      );
    }
    swap(cpEl, explain, picker, body);
  }

  async function openMachineOptions(m) {
    let info;
    try {
      info = await get(`/api/v1/machines/${encodeURIComponent(m.id)}/settings`);
    } catch {
      info = { family: m.family, guest_os: m.guest_os, settings: m.settings || {}, gl_available: false };
    }
    const fam = info.family || m.family || 'powermac';
    const gos = info.guest_os || m.guest_os || 'classic';
    const cur = info.settings || m.settings || {};
    const glAvail = !!info.gl_available;
    const fields = [];
    let buildChanges = () => ({});

    const mkSelect = (label, choices, currentVal, disabled = false) => {
      const id = uid('opt');
      const sel = h(
        'select',
        { id, disabled },
        ...choices.map(([val, text]) => h('option', { value: String(val), selected: String(val) === String(currentVal) }, text)),
      );
      fields.push(h('div', { class: 'field' }, h('label', { for: id }, label), h('div', { class: 'select-wrap' }, sel)));
      return sel;
    };

    if (fam === 'oldworld-ppc') {
      const ramSel = mkSelect('Memory (RAM)', [64, 128, 256, 512].map((v) => [v, `${v} MB`]), cur.ram_mb || 128);
      fields.push(h('p', { class: 'muted small' }, 'Power Macintosh 7500 (PowerPC 604e) · Built-in Control display.'));
      buildChanges = () => ({ ram_mb: Number(ramSel.value) });
    } else if (fam === 'compact68k') {
      const model = cur.model || 'macclassic';
      const kbChoices = model === 'mac128k' ? [128] : model === 'mac512k' ? [512] : [1024, 2048, 4096];
      const ramSel = mkSelect(
        'Memory (RAM)',
        kbChoices.map((kb) => [kb, kb < 1024 ? `${kb} KB` : `${kb / 1024} MB`]),
        cur.ram_kb || kbChoices[kbChoices.length - 1],
        kbChoices.length <= 1,
      );
      let romDiskChk = null;
      if (model === 'macclassic') {
        const rid = uid('opt-rd');
        romDiskChk = h('input', { type: 'checkbox', id: rid, checked: !!cur.rom_disk });
        fields.push(h('label', { class: 'check', for: rid }, romDiskChk, h('span', null, 'Boot built-in System 6.0.3 ROM disk')));
      }
      buildChanges = () => ({
        ram_kb: Number(ramSel.value),
        ...(romDiskChk ? { rom_disk: !!romDiskChk.checked } : {}),
      });
    } else if (fam === 'quadra800') {
      const ramSel = mkSelect('Memory (RAM)', [64, 128, 256].map((v) => [v, `${v} MB`]), cur.ram_mb || 128);
      fields.push(h('p', { class: 'muted small' }, 'Quadra 800 (Motorola 68040) · Built-in 68k display.'));
      buildChanges = () => ({ ram_mb: Number(ramSel.value) });
    } else if (fam === 'pippin') {
      const ramSel = mkSelect('Memory (RAM)', [5, 6, 8, 13, 16].map((v) => [v, `${v} MB`]), cur.ram_mb || 13);
      const vidSel = mkSelect('Video Output', [['ntsc', 'NTSC'], ['pal', 'PAL'], ['vga', 'VGA']], cur.video_out || 'ntsc');
      const bootSel = mkSelect('Startup Mode', [['chooser', 'Show Pippin Game Chooser'], ['direct', 'Boot straight into game']], cur.boot_mode || 'chooser');
      buildChanges = () => ({ ram_mb: Number(ramSel.value), video_out: vidSel.value, boot_mode: bootSel.value });
    } else if (fam === 'powermac-g5') {
      const cpuOpts = gos === 'macosx-10.3' ? [[1, '1 CPU'], [2, '2 CPUs']] : [[1, '1 CPU'], [2, '2 CPUs'], [4, '4 CPUs']];
      const cpuSel = mkSelect('Processors', cpuOpts, cur.g5_cpus || 2);
      const ramSel = mkSelect('Memory (RAM)', [512, 1024, 1536, 2048, 3072, 4096, 6144, 8192].map((v) => [v, `${v} MB`]), cur.g5_ram_mb || 2048);
      const gfxSel = mkSelect('Graphics', [['ati-radeon9800', 'ATI Radeon 9800'], ['ati-radeon7000', 'ATI Radeon 7000'], ['standard', 'Standard VGA']], cur.g5_graphics || 'ati-radeon9800');
      const glSel = mkSelect('3D Acceleration', [['on', 'Full GL'], ['fast', 'Fast'], ['off', 'Software (Off)']], cur.g5_gl_mode || 'on');
      buildChanges = () => ({
        g5_cpus: Number(cpuSel.value),
        g5_ram_mb: Number(ramSel.value),
        g5_graphics: gfxSel.value,
        g5_gl_mode: glSel.value,
      });
    } else if (fam === 'winpc') {
      const ramVal = cur.winpc_ram_mb ?? cur.ram_mb ?? 'auto';
      const ramChoices = [['auto', 'Automatic'], ...[16, 32, 64, 128, 256, 512].map((v) => [v, `${v} MB`])];
      const ramSel = mkSelect('Memory (RAM)', ramChoices, ramVal);
      const gfxSel = mkSelect(
        '3D Acceleration (3dfx Voodoo2)',
        [
          ['auto', 'Automatic (Hardware EGL when available)'],
          ['on', 'On (Hardware EGL)'],
          ['off', 'Off (Standard VGA / 2D)'],
        ],
        cur.winpc_3d || 'auto',
      );
      const accelSel = gos === 'win98' ? mkSelect(
        'Processor mode',
        [
          ['auto', 'Automatic'],
          ['tcg', 'Compatibility'],
          ['kvm', 'Prefer hardware virtualization'],
        ],
        cur.winpc_accel || 'auto',
      ) : null;
      if (accelSel) {
        fields.push(h('p', { class: 'muted small' }, 'If hardware virtualization is unavailable, RetroBoot uses Compatibility.'));
      }
      buildChanges = () => ({
        winpc_ram_mb: ramSel.value === 'auto' ? 'auto' : Number(ramSel.value),
        winpc_3d: gfxSel.value,
        ...(accelSel ? { winpc_accel: accelSel.value } : {}),
      });
    } else if (gos.startsWith('macosx-')) {
      const choices = (gos === 'macosx-10.4' ? [256, 384, 512, 768, 896, 1024, 1536, 2048] : [128, 256, 384, 512, 768, 896, 1024, 1536, 2048]).map((v) => [v, `${v} MB`]);
      const ramSel = mkSelect('Memory (RAM)', choices, cur.osx_ram_mb || 1024);
      const gfxOpts = glAvail || cur.graphics === 'ati-radeon' ? [['vga', 'Standard VGA'], ['ati-radeon', 'ATI Radeon (3D)']] : [['vga', 'Standard VGA']];
      const gfxSel = mkSelect('Graphics', gfxOpts, cur.graphics || 'vga');
      buildChanges = () => ({ osx_ram_mb: Number(ramSel.value), graphics: gfxSel.value });
    } else {
      const ramSel = mkSelect('Memory (RAM)', [256, 384, 512, 768, 896].map((v) => [v, `${v} MB`]), cur.ram_mb || 512);
      const cpuSel = mkSelect('Processor', [['7400', 'PowerPC G4 (7400)'], ['g3', 'PowerPC G3']], cur.cpu || '7400');
      const gfxOpts = glAvail || cur.graphics === 'ati-radeon' ? [['vga', 'Standard VGA'], ['ati-radeon', 'ATI Radeon (3D)']] : [['vga', 'Standard VGA']];
      const gfxSel = mkSelect('Graphics', gfxOpts, cur.graphics || 'vga');
      const netSel = mkSelect('Network Adapter', [['ethernet', 'Ethernet'], ['airport', 'AirPort']], cur.guest_adapter || 'ethernet');
      buildChanges = () => ({ ram_mb: Number(ramSel.value), cpu: cpuSel.value, graphics: gfxSel.value, guest_adapter: netSel.value });
    }

    const winPc = isWinFamily(fam);
    const kindLabel = winPc ? 'Windows PC' : 'Mac';
    const choice = await dialog({
      title: `Options for “${m.name}”`,
      icon: winPc ? 'winpc' : m.family === 'pippin' ? 'pippin' : m.family === 'powermac-g5' ? 'powermac_g5' : 'mac',
      message: [`Changes are saved for this ${kindLabel} and take effect the next time it starts.`],
      content: h('div', null, ...fields),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Save', value: 'ok', variant: 'default', primary: true },
      ],
    });
    if (choice !== 'ok') return;
    try {
      await patch(`/api/v1/machines/${encodeURIComponent(m.id)}/settings`, buildChanges());
      toast(`${m.name} options saved. Changes take effect the next time this ${kindLabel} starts.`, { level: 'ok', timeout: 7000 });
      await Promise.all([load(), refreshSettings().catch(() => {}), refreshStatus().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
  }

  /** DELETE /api/v1/machines/{id}: never the running, startup or only machine (hostd says why). */
  async function removeMachine(m) {
    const winPc = winMachine(m);
    const kindLabel = winPc ? 'Windows PC' : 'Mac';
    if (m.can_remove === false) {
      await dialog({
        title: `“${m.name}” can’t be removed`,
        icon: 'caution',
        message: [m.remove_blocked_reason || `RetroBoot can’t remove this ${kindLabel} right now.`],
        buttons: [{ label: 'OK', value: 'ok', variant: 'default', autofocus: true }],
      });
      return;
    }
    const used = m.disk_used_bytes;
    const disk = used != null ? `${formatBytes(used)} used of ${formatBytes(m.disk_bytes)}` : formatBytes(m.disk_bytes);
    const n = m.checkpoints || 0;
    const what = n
      ? `its disk (${disk}) and its ${n} checkpoint${n === 1 ? '' : 's'}${m.checkpoints_bytes ? ` (${formatBytes(m.checkpoints_bytes)})` : ''}`
      : `its disk (${disk}); it has no checkpoints`;
    const sysName = systemName(m.system, m.guest_os, m.family);
    const sys = sysName && sysName !== m.name ? ` (${sysName})` : '';
    const ok = await confirm({
      title: `Remove “${m.name}”?`,
      icon: 'stop',
      danger: true,
      message: [
        `RetroBoot deletes this ${kindLabel}${sys} from this computer: ${what}.`,
        `This can’t be undone. Documents, applications and settings saved on this ${kindLabel}’s disk are lost. Files in the shared volume are not affected.`,
      ],
      acknowledge: `I understand that ${m.name} and the documents on it will be deleted.`,
      confirmLabel: 'Remove',
    });
    if (!ok) return;
    try {
      const job = asJob(await del(`/api/v1/machines/${encodeURIComponent(m.id)}`));
      if (job) {
        const final = await track(job, { label: `Removing ${m.name}` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${m.name} was removed.`), { level: 'ok', timeout: 8000 });
        else toast(doneMessage(final, `${m.name} wasn’t removed.`), { level: 'error', timeout: 8000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    if (selected === m.id) selected = null;
    await Promise.all([load(), refreshSettings().catch(() => {})]);
  }

  /** POST /api/v1/machines/blank: a Mac or Windows PC with an empty disk; OS is installed from a CD. */
  async function newBlankDisk(preferredFamily = null) {
    const nameId = uid('bn');
    const sizeId = uid('bs');
    const osId = uid('bo');
    const names = new Set(((data && data.machines) || []).map((m) => m.name));
    const defaultNameFor = (fam) => {
      const base = fam === 'winpc' ? 'Untitled Windows PC' : 'Untitled Mac';
      let d = base;
      for (let n = 2; names.has(d); n++) d = `${base} ${n}`;
      return d;
    };
    const rawKinds = (data && data.blank_kinds) || [{ family: 'powermac', label: 'PowerPC: Mac OS 8.5–9.2.2', available: true, supported: true, sizes_gb: (data && data.blank_sizes_gb) || [2, 4, 8, 16, 32, 64], default_gb: 8 }];
    const supportedKinds = rawKinds.filter((k) => k.supported !== false);
    const kinds = supportedKinds.length ? supportedKinds : rawKinds;
    let kind = (preferredFamily && kinds.find((k) => k.family === preferredFamily && k.available !== false))
      || (isWinTheme() && !preferredFamily && kinds.find((k) => k.family === 'winpc' && k.available !== false))
      || kinds.find((k) => k.available !== false)
      || kinds[0];
    let lastAutoName = defaultNameFor(kind.family);
    const input = h('input', { type: 'text', id: nameId, maxlength: '63', value: lastAutoName, autocomplete: 'off' });
    const select = h('select', { id: sizeId });
    const note = h('p', { class: 'muted small' });
    const osSelect = h('select', { id: osId });
    const osRow = h('div', { class: 'field' }, h('label', { for: osId }, 'Operating system'), h('div', { class: 'select-wrap' }, osSelect));
    const how = h('p', { class: 'muted small' });
    const introP = h('p', { class: 'dialog-msg' });
    const fillOsHelp = () => {
      if (kind.family === 'winpc') {
        how.textContent = 'Install Windows from a Windows 98 / 95 / 3.11 install CD in a connected drive, or an .iso CD image in Files.';
        introP.textContent = 'Makes an empty disk for a new Windows PC. The disk takes space on the RetroBoot computer only as Windows fills it.';
        return;
      }
      how.textContent = osSelect.value !== 'classic'
        ? 'Install Mac OS X from an install CD or DVD in a connected drive, or a disc image in Files.'
        : 'Install Mac OS from a Mac OS CD in a connected CD-ROM drive, or a CD image in Files.';
      introP.textContent = 'Makes an empty disk for a new Mac. The disk takes space on the RetroBoot computer only as Mac OS fills it.';
    };
    osSelect.addEventListener('change', fillOsHelp);
    const sizeField = h('div', { class: 'field' }, h('label', { for: sizeId }, 'Size'), h('div', { class: 'select-wrap' }, select));
    const modelId = uid('bcm');
    const modelSelect = h('select', { id: modelId });
    const modelRow = h('div', { class: 'field' }, h('label', { for: modelId }, 'Model'), h('div', { class: 'select-wrap' }, modelSelect));
    const inlineRomRow = h('div', { class: 'rom-inline-note' });
    const fillModelHelp = () => {
      const models = kind.compact_models || [];
      const cm = models.find((m) => m.value === modelSelect.value) || models[models.length - 1];
      const hasScsi = cm ? cm.has_scsi : true;
      sizeField.hidden = !hasScsi;
      const missingKind = kind.family === 'compact68k' && cm && !hasRomKind(cm.rom_kind)
        ? cm.rom_kind
        : (kind.family === 'oldworld-ppc' && !hasRomKind(kind.rom_kind || 'pmac-7500'))
          ? (kind.rom_kind || 'pmac-7500')
          : null;
      if (missingKind) {
        inlineRomRow.replaceChildren(
          h('p', { class: 'muted small' }, 'Requires its Apple ROM before creating.'),
          button('Download / Upload ROM…', {
            className: 'btn-small',
            onClick: () => openRomModal({ kind: missingKind, onDone: async () => { await loadRoms(); await load(); fillModelHelp(); } }),
          }),
        );
      } else {
        inlineRomRow.replaceChildren();
      }
    };
    modelSelect.addEventListener('change', fillModelHelp);
    const fillSizes = () => {
      if (input.value === lastAutoName) {
        lastAutoName = defaultNameFor(kind.family);
        input.value = lastAutoName;
      }
      select.replaceChildren(...(kind.sizes_gb || [4, 8, 16]).map((g) => h('option', { value: String(g), selected: g === kind.default_gb }, `${g} GB`)));
      note.textContent = kind.note || '';
      note.hidden = !kind.note;
      osRow.hidden = !kind.guest_os_choices;
      osSelect.replaceChildren(...(kind.guest_os_choices || [{ value: 'classic', label: 'Mac OS' }]).map((c) => h('option', { value: c.value }, c.label)));
      const models = kind.compact_models || [];
      modelRow.hidden = !models.length;
      modelSelect.replaceChildren(...models.map((m) => h('option', { value: m.value, selected: m.value === 'macclassic' }, m.label)));
      fillOsHelp();
      fillModelHelp();
    };
    const kindName = uid('bk');
    const kindRows = kinds.map((k) =>
      h(
        'label',
        { class: 'radio' },
        h('input', {
          type: 'radio', name: kindName, value: k.family, checked: k.family === kind.family,
          disabled: !(k.available || k.family === 'compact68k' || k.family === 'oldworld-ppc'),
          onchange: () => ((kind = k), fillSizes()),
        }),
        h('span', null, k.label),
      ),
    );
    const why = kinds.filter((k) => !k.available && k.reason && (k.family === 'quadra800' || k.family === 'winpc')).map((k) => h('p', { class: 'muted small' }, k.reason));
    fillSizes();
    const kindHeading = kinds.some((k) => k.family === 'winpc') ? 'Kind of Computer' : 'Kind of Mac';
    const kindField = kinds.length > 1
      ? h('div', { class: 'field', role: 'radiogroup', 'aria-label': kindHeading }, h('span', { class: 'setting-label' }, kindHeading), h('div', { class: 'radio-row' }, ...kindRows), ...why)
      : h('div', { class: 'field' }, h('span', { class: 'setting-label' }, kindHeading), h('p', { class: 'muted small' }, kind.label), ...why);
    const choice = await dialog({
      title: preferredFamily === 'winpc' ? 'New Blank Windows PC Disk' : 'New Blank Disk',
      icon: preferredFamily === 'winpc' ? 'winpc' : 'note',
      content: h(
        'div',
        null,
        introP,
        h('div', { class: 'field' }, h('label', { for: nameId }, 'Name'), input),
        kindField,
        modelRow,
        inlineRomRow,
        osRow,
        how,
        sizeField,
        note,
      ),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Create', value: 'ok', variant: 'default', primary: true },
      ],
      onOpen: () => input.select(),
    });
    if (choice !== 'ok') return;
    const reqBody = { name: input.value.trim(), size_gb: Number(select.value), family: kind.family, guest_os: osSelect.value };
    if (kind.family === 'compact68k') reqBody.compact_model = modelSelect.value || 'macclassic';
    try {
      const res = await post('/api/v1/machines/blank', reqBody);
      const m = res && res.machine;
      const winPc = kind.family === 'winpc';
      const osx = !winPc && osSelect.value !== 'classic';
      const targetOs = winPc ? 'Windows' : osx ? 'Mac OS X' : 'Mac OS';
      const fallbackName = winPc ? 'The new Windows PC' : 'The new Mac';
      toast(`${m ? m.name : fallbackName} is ready. Choose Start Up from ${osx ? 'Disc' : 'CD'} to install ${targetOs} on it.`, { level: 'ok', timeout: 9000 });
      if (m) selected = m.id;
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    await Promise.all([load(), refreshSettings().catch(() => {})]);
  }

  /** POST /api/v1/machines/{id}/start-cd: starts up from a CD once (guest restarts if it runs). */
  async function startFromCd(m) {
    const needRom = romKindForMachine(m);
    if (needRom && !hasRomKind(needRom)) {
      const got = await openRomModal({ kind: needRom, machineName: m.name, onDone: () => loadRoms() });
      if (!got) return;
    }
    await load();
    const winPc = winMachine(m);
    const osx = !winPc && osxMachine(m);
    const disc = osx ? 'disc' : 'CD';
    const system = winPc ? 'Windows' : osx ? 'Mac OS X' : 'Mac OS';
    const cds = (data && data.cds) || [];
    const running = store.status && store.status.guest && ['running', 'starting', 'paused'].includes(store.status.guest.state);
    if (!cds.length) {
      const drives = (data && data.cd_drives) || [];
      await dialog({
        title: `No ${disc} to start up from`,
        icon: 'caution',
        message: [
          winPc
            ? (drives.length ? 'The CD-ROM drive connected to the RetroBoot computer is empty. Put a Windows install CD in it, then try again.' : 'Connect a USB CD-ROM drive with a Windows install CD, or add a Windows .iso image in Files, then try again.')
            : osx
              ? (drives.length ? 'The disc drive is empty. Put a Mac OS X install disc in it, then try again.' : 'Connect a USB CD or DVD drive with a Mac OS X install disc, or add a disc image in Files, then try again.')
              : drives.length ? 'The CD-ROM drive connected to the RetroBoot computer is empty. Put a Mac OS CD in it, then try again.' : 'Connect a CD-ROM drive (USB) with a Mac OS CD in it to the RetroBoot computer, or add a CD image in Files, then try again.',
        ],
        buttons: [{ label: 'OK', value: 'ok', variant: 'default', autofocus: true }],
      });
      return;
    }
    const pickId = uid('cdp');
    const select = h('select', { id: pickId }, ...cds.map((c) => h('option', { value: c.id }, `${c.title} (${c.where})`)));
    const blank = m.blank && m.startup_volume !== 'system';
    const choice = await dialog({
      title: `Start Up “${m.name}” from a ${disc}`,
      icon: winPc ? 'winpc' : 'note',
      message: [
        blank ? `${m.name} has no ${system} yet. The installer on the ${disc} can install ${system} on its empty disk.` : `${m.name} starts up from the ${disc} once; its own disk stays available.`,
        running ? `${system} restarts. Unsaved work in ${system} is lost unless you save it first.` : `${m.name} becomes the startup machine.`,
      ],
      content: h('div', { class: 'field' }, h('label', { for: pickId }, osx ? 'Disc' : 'CD'), h('div', { class: 'select-wrap' }, select)),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: running ? `Restart from ${disc}` : 'Start Up', value: 'ok', variant: 'default', primary: true },
      ],
    });
    if (choice !== 'ok') return;
    try {
      const job = asJob(await post(`/api/v1/machines/${encodeURIComponent(m.id)}/start-cd`, { source: select.value }));
      if (job) {
        const final = await track(job, { label: `Starting ${m.name} from the CD` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${m.name} started up from the CD.`), { level: 'ok', timeout: 8000 });
        else toast(doneMessage(final, `${m.name} didn’t start up from the CD.`), { level: 'error', timeout: 9000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    await Promise.all([load(), refreshSettings().catch(() => {}), refreshStatus().catch(() => {})]);
  }

  async function create(m) {
    const inputId = uid('cpl');
    const input = h('input', { type: 'text', id: inputId, maxlength: '60', placeholder: 'e.g. Before installing Myst', autocomplete: 'off' });
    const choice = await dialog({
      title: 'Create a Checkpoint',
      icon: 'note',
      message: [`Saves a copy of ${m.name}’s disk as it is now. ${winMachine(m) ? 'Windows' : osName()} stays shut down while the copy is made.`],
      content: h('div', { class: 'field' }, h('label', { for: inputId }, 'Name (optional)'), input),
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Create', value: 'ok', variant: 'default', primary: true },
      ],
      onOpen: () => input.focus(),
    });
    if (choice !== 'ok') return;
    try {
      const job = asJob(await post(`/api/v1/machines/${encodeURIComponent(m.id)}/checkpoints`, { label: input.value.trim() }));
      if (job) {
        const final = await track(job);
        if (final.state === 'succeeded') toast(doneMessage(final, 'Checkpoint created.'), { level: 'ok', timeout: 8000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    load();
  }

  async function resetFresh(m, cp) {
    const ok = await confirm({
      title: `Reset “${m.name}” to Fresh Install?`,
      icon: 'stop',
      danger: true,
      message: [
        `${m.name}’s ${m.guest_os?.startsWith('macosx-') ? 'disk and startup memory go' : 'disk goes'} back to how it was right after it was installed.`,
        `Everything saved on that disk since then is lost, including documents, installed applications and settings made in ${winMachine(m) ? 'Windows' : osName()}. Files in the shared volume are not affected.`,
      ],
      acknowledge: 'I understand that changes since Fresh Install will be lost.',
      confirmLabel: 'Reset to Fresh Install',
    });
    if (!ok) return;
    try {
      const res = await post(`/api/v1/machines/${encodeURIComponent(m.id)}/reset-fresh`, {})
        .catch((err) => (err.status === 404 && cp ? post(`/api/v1/machines/${encodeURIComponent(m.id)}/checkpoints/${encodeURIComponent(cp.id)}/restore`, {}) : Promise.reject(err)));
      const job = asJob(res);
      if (job) {
        const final = await track(job, { label: `Resetting ${m.name} to Fresh Install` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${m.name} reset to Fresh Install.`), { level: 'ok', timeout: 9000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    load();
  }

  async function restore(m, cp) {
    const ok = await confirm({
      title: `Restore “${cp.label || 'checkpoint'}”?`,
      icon: 'stop',
      danger: true,
      message: [
        `${m.name}’s ${m.guest_os?.startsWith('macosx-') ? 'disk and startup memory go' : 'disk goes'} back to how ${m.guest_os?.startsWith('macosx-') ? 'they were' : 'it was'} on ${fmtDateTime(cp.created_at)}.`,
        `Everything saved on that disk since then is lost, including documents, installed applications and settings made in ${winMachine(m) ? 'Windows' : osName()}. Files in the shared volume are not affected.`,
      ],
      acknowledge: 'I understand that changes since this checkpoint will be lost.',
      confirmLabel: 'Restore',
    });
    if (!ok) return;
    try {
      const job = asJob(await post(`/api/v1/machines/${encodeURIComponent(m.id)}/checkpoints/${encodeURIComponent(cp.id)}/restore`, {}));
      if (job) {
        const final = await track(job);
        if (final.state === 'succeeded') toast(doneMessage(final, 'Checkpoint restored.'), { level: 'ok', timeout: 9000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    load();
  }

  load();
  scope.add(subscribe('jobs', () => data && (renderCatalog(), renderFileImport())));
  scope.add(subscribe('settings', () => {
    const configured = JSON.stringify(store.settings?.applied?.['catalog.urls'] || []);
    if (configured !== appliedImageServers) {
      appliedImageServers = configured;
      load();
    } else if (data) {
      renderMachines();
      if (mediaData) renderCdPanel();
    }
  }));
  let lastGuest = store.status && store.status.guest && store.status.guest.state;
  scope.add(
    subscribe('status', (s) => {
      const st = s && s.guest && s.guest.state;
      if (st !== lastGuest) {
        lastGuest = st;
        load();
      }
    }),
  );
  return { el, destroy: () => scope.destroy() };
}
