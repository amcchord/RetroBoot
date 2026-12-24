import { h, swap, Scope, uid } from '../util.js';
import { get, patch, post, friendlyMessage } from '../api.js';
import { win, kv, button, pageHeader, loading, toast } from '../ui.js';
import { pixelIcon } from '../icons.js';
import { store, subscribe, refreshStatus, refreshSettings } from '../store.js';
import { settingsPanels, startupFamily, currentValue } from '../settings.js';
import { formatValue, machineFamily, FAMILY_TEXT } from '../schema.js';
import { isG5CompatibleOsx, openRomModal } from '../roms.js';
import { lifecycleAvailability, sendCtrlAltDelete } from '../actions.js';
import { isWindows, isWinFamily, osName, windowsGraphics } from '../theme.js';

export const meta = { title: 'Machine & Startup', icon: 'machine' };

function summary(machineSettingsCache) {
  const m = store.settings;
  const s = store.status;
  if (!m) return loading();
  const row = (key, label) => {
    const def = m.defs.get(key);
    return def ? [label || def.label, formatValue(def, m.applied[key])] : null;
  };
  const g = (s && s.guest) || {};
  if (!g.state) return loading();
  if (['stopped', 'failed'].includes(g.state)) {
    return kv([['Running now', 'None'], ['Next startup', s.next_start?.machine_name]]);
  }
  const fam = g.family;
  const appliedId = g.machine || m.applied['machine.active'];
  if (!fam) return kv([['Machine', g.machine_name || 'Unknown']]);
  const appliedMachine = m.defs.get('machine.active')?.choices?.find((c) => c.value === appliedId);
  const cachedSettings = (appliedId && machineSettingsCache.get(appliedId)) || appliedMachine?.settings || {};
  const osx = (appliedMachine?.guest_os || '').startsWith('macosx-');
  const osxRam = m.applied['machine.osx_ram_mb'];
  const ram = osx && osxRam != null && osxRam !== 'auto' ? osxRam : m.applied['machine.ram_mb'];
  const memory = ['Memory', `${ram} MB`];
  const cpuLabel = g.cpu || g.cpu_label || appliedMachine?.cpu_label;
  let rows;
  if (fam === 'quadra800') {
    rows = [['Computer', FAMILY_TEXT.quadra800.machine], ['Processor', cpuLabel || FAMILY_TEXT.quadra800.cpu], row('machine.quadra_ram_mb')];
  } else if (fam === 'compact68k') {
    const model = cachedSettings.model || 'macclassic';
    const ramKb = cachedSettings.ram_kb;
    const ramStr = ramKb ? (ramKb < 1024 ? `${ramKb} KB` : `${ramKb / 1024} MB`) : null;
    rows = [['Computer', FAMILY_TEXT.compact68k.machine], ['Model', model], ['Processor', cpuLabel || FAMILY_TEXT.compact68k.cpu], ramStr ? ['Memory', ramStr] : null];
  } else if (fam === 'oldworld-ppc') {
    const ramMb = cachedSettings.ram_mb || 128;
    rows = [['Computer', FAMILY_TEXT['oldworld-ppc'].machine], ['Processor', cpuLabel || FAMILY_TEXT['oldworld-ppc'].cpu], ['Memory', `${ramMb} MB`]];
  } else if (fam === 'powermac-g5') {
    rows = [
      ['Computer', FAMILY_TEXT['powermac-g5'].machine],
      ['Processor', cpuLabel || FAMILY_TEXT['powermac-g5'].cpu],
      row('machine.g5_cpus', 'Processors'),
      row('machine.g5_ram_mb', 'Memory'),
      row('display.g5_graphics', 'Graphics'),
    ].filter(Boolean);
  } else if (fam === 'winpc') {
    const ramVal = m.applied['machine.winpc_ram_mb'];
    const ramFallback = ramVal === 'auto' || ramVal == null ? 'Automatic' : `${ramVal} MB`;
    rows = [
      ['Computer', FAMILY_TEXT.winpc.machine],
      ['Processor', cpuLabel || FAMILY_TEXT.winpc.cpu],
      row('machine.winpc_ram_mb', 'Memory') || ['Memory', ramFallback],
      ['Graphics', windowsGraphics(s.graphics)],
    ].filter(Boolean);
  } else if (fam === 'pippin') {
    rows = [
      ['Console', FAMILY_TEXT.pippin.machine],
      ['Processor', cpuLabel || FAMILY_TEXT.pippin.cpu],
      row('pippin.ram_mb', 'Memory'),
      row('pippin.video_out', 'Video Output'),
      row('pippin.boot_mode', 'Startup Mode'),
    ].filter(Boolean);
  } else if (osx) {
    rows = [memory, cpuLabel ? ['Processor', cpuLabel] : row('machine.cpu')].filter(Boolean);
  } else {
    rows = [memory, cpuLabel ? ['Processor', cpuLabel] : row('machine.cpu'), row('machine.boot_speed')].filter(Boolean);
  }
  const cpuLimitDef = m.defs.get('machine.cpu_limit');
  const cpuLimitVal = m.applied['machine.cpu_limit'];
  const cpuLimitCap = m.capabilities?.get('cpu_limit');
  if (cpuLimitDef && ((cpuLimitVal != null && cpuLimitVal < 100) || (cpuLimitCap && cpuLimitCap.present))) {
    const waiting = s?.cpu_limit?.waiting_for_boot;
    const label = formatValue(cpuLimitDef, cpuLimitVal);
    rows.push([cpuLimitDef.label, waiting ? `${label} (after startup)` : label]);
  }
  rows = rows.filter(Boolean);
  return [
    kv([
      [g.state === 'starting' ? 'Starting' : 'Running now', g.machine_name || g.system || 'Unknown'],
      s.next_start?.machine && s.next_start.machine !== appliedId ? ['Next startup', s.next_start.machine_name] : null,
      g.system && g.system !== g.machine_name ? ['System', g.system] : null,
      ...rows,
    ]),
    h('p', { class: 'muted small' }, 'These are the values in use now. Changes to the machine take effect on restart. ', isWindows() ? 'Disks, extra drives, CDs, and Windows installers are on ' : 'Disks, extra drives, CDs, Pippin games, and ROMs are on ', h('a', { href: '#/storage' }, 'Storage & Media'), '.'),
  ];
}

export function render() {
  const scope = new Scope();
  const sumEl = h('div');
  const machineSettingsCache = new Map();
  const machineSettingsInflight = new Set();
  let switching = false;
  let savingMachineOpt = false;

  const ensureMachineSettings = (machineId, onLoaded) => {
    if (!machineId || machineSettingsCache.has(machineId) || machineSettingsInflight.has(machineId)) return;
    machineSettingsInflight.add(machineId);
    get(`/api/v1/machines/${encodeURIComponent(machineId)}/settings`)
      .then((res) => {
        if (res && res.settings) machineSettingsCache.set(machineId, res.settings);
        onLoaded();
      })
      .catch(() => {})
      .finally(() => machineSettingsInflight.delete(machineId));
  };

  async function savePerMachineSetting(machineId, changes, label) {
    if (savingMachineOpt || !machineId) return;
    savingMachineOpt = true;
    try {
      const res = await patch(`/api/v1/machines/${encodeURIComponent(machineId)}/settings`, changes);
      if (res && res.settings) machineSettingsCache.set(machineId, res.settings);
      const fam = machineFamily(store.settings?.defs, machineId);
      const kindWord = isWinFamily(fam) ? 'Windows PC' : osName({ family: fam }) === 'Mac OS' ? 'Mac' : 'machine';
      toast(`${label} saved. Changes take effect the next time this ${kindWord} starts.`, { level: 'ok', timeout: 7000 });
      await Promise.all([refreshSettings().catch(() => {}), refreshStatus().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    } finally {
      savingMachineOpt = false;
    }
  }

  async function switchFamily(machineId, targetFamily) {
    if (switching || !machineId) return;
    switching = true;
    try {
      await post(`/api/v1/machines/${encodeURIComponent(machineId)}/family`, { family: targetFamily });
      toast(`Switched machine hardware to ${targetFamily === 'powermac-g5' ? 'Power Mac G5' : 'Power Mac G4'}.`, { level: 'ok', timeout: 7000 });
      await Promise.all([refreshSettings().catch(() => {}), refreshStatus().catch(() => {})]);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    } finally {
      savingMachineOpt = false;
      switching = false;
    }
  }

  let refreshSummary = () => {};

  const panels = scope.add(
    settingsPanels('machine', {
      extras: {
        Machine: () => {
          const el = h('div');
          let lastOptSig = null;
          const update = () => {
            const m = store.settings;
            const fam = startupFamily();
            if (fam === 'winpc') {
              lastOptSig = null;
              const avail = lifecycleAvailability(store.status);
              swap(
                el,
                h('p', { class: 'muted small' }, `Hardware: ${FAMILY_TEXT.winpc.machine} (${FAMILY_TEXT.winpc.cpu}). Automatic memory picks the safest RAM size for this Windows version and host hardware.`),
                h('div', { class: 'row-actions' },
                  isWindows() && avail.on ? button('Send Ctrl+Alt+Delete to Windows', {
                    icon: 'recovery',
                    className: 'btn-small',
                    focusKey: 'machine-send-cad',
                    disabled: avail.busy,
                    onClick: () => sendCtrlAltDelete(),
                  }) : null,
                  h('a', { class: 'btn btn-small', href: '#/storage' }, 'Storage & Media…'),
                ),
              );
              return;
            }
            if (fam === 'quadra800') {
              lastOptSig = null;
              swap(el, h('p', { class: 'muted small' }, `Processor: ${FAMILY_TEXT.quadra800.cpu} (a 68k Mac is a ${FAMILY_TEXT.quadra800.machine}).`));
              return;
            }
            const activeId = currentValue('machine.active');
            if (fam === 'oldworld-ppc') {
              ensureMachineSettings(activeId, () => { update(); refreshSummary(); });
              const cur = (activeId && machineSettingsCache.get(activeId)) || {};
              const curRam = Number(cur.ram_mb || 128);
              const sig = `ow:${activeId}:${curRam}`;
              if (sig === lastOptSig) return;
              lastOptSig = sig;
              const selId = uid('ow-ram');
              const sel = h(
                'select',
                { id: selId },
                ...[64, 128, 256, 512].map((v) => h('option', { value: String(v), selected: v === curRam }, `${v} MB`)),
              );
              const saveBtn = button('Save Memory', {
                className: 'btn-small',
                focusKey: 'save-oldworld-ram',
                disabled: savingMachineOpt,
                onClick: async () => {
                  await savePerMachineSetting(activeId, { ram_mb: Number(sel.value) }, 'Memory');
                  lastOptSig = null;
                  update();
                  refreshSummary();
                },
              });
              swap(
                el,
                h('p', { class: 'muted small' }, `Processor: ${FAMILY_TEXT['oldworld-ppc'].cpu} (${FAMILY_TEXT['oldworld-ppc'].machine}).`),
                h(
                  'div',
                  { class: 'setting' },
                  h('div', { class: 'setting-head' }, h('label', { class: 'setting-label', for: selId }, 'Memory')),
                  h('div', { class: 'row-actions' }, h('div', { class: 'select-wrap' }, sel), saveBtn),
                  h('p', { class: 'setting-help' }, 'Memory available to Power Mac 7500 (64, 128, 256, or 512 MB). Takes effect when Mac OS restarts.'),
                ),
              );
              return;
            }
            if (fam === 'compact68k') {
              ensureMachineSettings(activeId, () => { update(); refreshSummary(); });
              const cur = (activeId && machineSettingsCache.get(activeId)) || {};
              const model = cur.model || 'macclassic';
              const kbChoices = model === 'mac128k' ? [128] : model === 'mac512k' ? [512] : [1024, 2048, 4096];
              const curKb = Number(cur.ram_kb || kbChoices[kbChoices.length - 1]);
              const sig = `c68k:${activeId}:${model}:${curKb}`;
              if (sig === lastOptSig) return;
              lastOptSig = sig;
              const selId = uid('c68k-ram');
              const sel = h(
                'select',
                { id: selId, disabled: kbChoices.length <= 1 },
                ...kbChoices.map((kb) => h('option', { value: String(kb), selected: kb === curKb }, kb < 1024 ? `${kb} KB` : `${kb / 1024} MB`)),
              );
              const saveBtn = kbChoices.length > 1
                ? button('Save Memory', {
                    className: 'btn-small',
                    focusKey: 'save-compact-ram',
                    disabled: savingMachineOpt,
                    onClick: async () => {
                      await savePerMachineSetting(activeId, { ram_kb: Number(sel.value) }, 'Memory');
                      lastOptSig = null;
                      update();
                      refreshSummary();
                    },
                  })
                : null;
              swap(
                el,
                h('p', { class: 'muted small' }, `Processor: ${FAMILY_TEXT.compact68k.cpu} (${FAMILY_TEXT.compact68k.machine}).`),
                h(
                  'div',
                  { class: 'setting' },
                  h('div', { class: 'setting-head' }, h('label', { class: 'setting-label', for: selId }, 'Memory')),
                  h('div', { class: 'row-actions' }, h('div', { class: 'select-wrap' }, sel), saveBtn),
                  h('p', { class: 'setting-help' }, 'Memory available to this Compact Macintosh. Takes effect the next time it starts.'),
                ),
              );
              return;
            }
            lastOptSig = null;
            const choice = m?.defs.get('machine.active')?.choices?.find((c) => c.value === activeId);
            const osxEligible = fam === 'powermac-g5' || (choice && isG5CompatibleOsx({ id: choice.value, name: choice.label, guest_os: choice.guest_os }));
            if (!osxEligible) {
              swap(el, null);
              return;
            }
            const nextFam = fam === 'powermac-g5' ? 'powermac' : 'powermac-g5';
            const g5Graphics = currentValue('display.g5_graphics') || 'ati-radeon9800';
            const romKind = g5Graphics === 'ati-radeon7000' ? 'ati-radeon-7000' : 'ati-radeon-9800';
            swap(
              el,
              h('div', { class: 'g5-switch-box' },
                h('p', { class: 'muted small' },
                  fam === 'powermac-g5'
                    ? 'Running as Power Mac G5 (PowerMac7,3 · PowerPC 970FX). Switch back to Power Mac G4 anytime.'
                    : 'This Mac OS X 10.4 Tiger machine can run as a Power Mac G5 (PowerMac7,3) with ATI Radeon 9800 3D acceleration.'),
                h('div', { class: 'row-actions' },
                  button(fam === 'powermac-g5' ? 'Switch to Power Mac G4' : 'Switch to Power Mac G5 (Recommended)', {
                    icon: 'powermac_g5',
                    className: 'btn-small',
                    focusKey: 'switch-g4-g5',
                    disabled: switching,
                    onClick: () => switchFamily(activeId, nextFam),
                  }),
                  fam === 'powermac-g5'
                    ? button('Download / Upload Radeon ROM…', {
                        className: 'btn-small',
                        focusKey: 'machine-g5-rom',
                        onClick: () => openRomModal({ kind: romKind, machineName: choice?.label || 'Power Mac G5' }),
                      })
                    : null,
                ),
              ),
            );
          };
          update();
          return { el, update };
        },
        'Apple Pippin': () => {
          const el = h('div');
          const update = () => {
            if (startupFamily() !== 'pippin') {
              swap(el, null);
              return;
            }
            swap(
              el,
              h('div', { class: 'row-actions' },
                h('a', { class: 'btn btn-small', href: '#/storage' }, 'Manage Pippin Games & ROM…'),
                h('a', { class: 'btn btn-small', href: '#/display' }, 'AppleJack Stick & Button Config…'),
              ),
            );
          };
          update();
          return { el, update };
        },
      },
    }),
  );
  const el = h(
    'div',
    { class: 'page' },
    pageHeader(
      'machine',
      'Machine & Startup',
      'Choose which machine starts when RetroBoot turns on.',
    ),
    h('div', { class: 'two-col' }, h('div', { class: 'col' }, panels.el), h('div', { class: 'col' }, win({ title: 'In Use Now', icon: isWindows() ? 'winpc' : 'mac' }, sumEl))),
  );
  refreshSummary = () => {
    const m = store.settings;
    const s = store.status;
    const appliedId = s?.guest?.machine || m?.applied?.['machine.active'];
    const fam = s?.guest?.family || (m ? machineFamily(m.defs, appliedId) : null);
    if (appliedId && (fam === 'oldworld-ppc' || fam === 'compact68k')) {
      ensureMachineSettings(appliedId, () => refreshSummary());
    }
    swap(sumEl, ...[].concat(summary(machineSettingsCache)));
  };
  refreshSummary();
  scope.add(subscribe('settings', refreshSummary));
  scope.add(subscribe('status', refreshSummary));
  return { el, destroy: () => scope.destroy() };
}
