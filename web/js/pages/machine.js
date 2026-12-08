import { h, swap, Scope } from '../util.js';
import { post, friendlyMessage } from '../api.js';
import { win, kv, button, pageHeader, loading, toast } from '../ui.js';
import { pixelIcon } from '../icons.js';
import { store, subscribe, refreshStatus, refreshSettings } from '../store.js';
import { settingsPanels, startupFamily, currentValue } from '../settings.js';
import { formatValue, machineFamily, FAMILY_TEXT } from '../schema.js';
import { isG5CompatibleOsx, openRomModal } from '../roms.js';

export const meta = { title: 'Machine & Startup', icon: 'machine' };

function summary() {
  const m = store.settings;
  const s = store.status;
  if (!m) return loading();
  const row = (key, label) => {
    const def = m.defs.get(key);
    return def ? [label || def.label, formatValue(def, m.applied[key])] : null;
  };
  const g = (s && s.guest) || {};
  const fam = g.family || machineFamily(m.defs, m.applied['machine.active']);
  const appliedMachine = m.defs.get('machine.active')?.choices?.find((c) => c.value === m.applied['machine.active']);
  const osx = (appliedMachine?.guest_os || '').startsWith('macosx-');
  const osxRam = m.applied['machine.osx_ram_mb'];
  const ram = osx && osxRam != null && osxRam !== 'auto' ? osxRam : m.applied['machine.ram_mb'];
  const memory = ['Memory', `${ram} MB`];
  const cpuLabel = g.cpu || g.cpu_label || appliedMachine?.cpu_label;
  let rows;
  if (fam === 'quadra800') {
    rows = [['Computer', FAMILY_TEXT.quadra800.machine], ['Processor', cpuLabel || FAMILY_TEXT.quadra800.cpu], row('machine.quadra_ram_mb')];
  } else if (fam === 'compact68k') {
    const model = appliedMachine?.settings?.model || 'macclassic';
    const ramKb = appliedMachine?.settings?.ram_kb;
    const ramStr = ramKb ? (ramKb < 1024 ? `${ramKb} KB` : `${ramKb / 1024} MB`) : null;
    rows = [['Computer', FAMILY_TEXT.compact68k.machine], ['Model', model], ['Processor', cpuLabel || FAMILY_TEXT.compact68k.cpu], ramStr ? ['Memory', ramStr] : null];
  } else if (fam === 'oldworld-ppc') {
    const ramMb = appliedMachine?.settings?.ram_mb || 128;
    rows = [['Computer', FAMILY_TEXT['oldworld-ppc'].machine], ['Processor', cpuLabel || FAMILY_TEXT['oldworld-ppc'].cpu], ['Memory', `${ramMb} MB`]];
  } else if (fam === 'powermac-g5') {
    rows = [
      ['Computer', FAMILY_TEXT['powermac-g5'].machine],
      ['Processor', cpuLabel || FAMILY_TEXT['powermac-g5'].cpu],
      row('machine.g5_cpus', 'Processors'),
      row('machine.g5_ram_mb', 'Memory'),
      row('display.g5_graphics', 'Graphics'),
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
      ['Running now', g.machine_name || g.system || formatValue(m.defs.get('machine.active'), m.applied['machine.active'])],
      g.system && g.system !== g.machine_name ? ['System', g.system] : null,
      ...rows,
    ]),
    h('p', { class: 'muted small' }, 'These are the values in use now. Changes to the machine take effect on restart. Disks, Pippin games, and ROMs are on ', h('a', { href: '#/storage' }, 'Storage & Media'), '.'),
  ];
}

export function render() {
  const scope = new Scope();
  const sumEl = h('div');
  let switching = false;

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
      switching = false;
    }
  }

  const panels = scope.add(
    settingsPanels('machine', {
      extras: {
        Machine: () => {
          const el = h('div');
          const update = () => {
            const m = store.settings;
            const fam = startupFamily();
            if (fam === 'quadra800') {
              swap(el, h('p', { class: 'muted small' }, `Processor: ${FAMILY_TEXT.quadra800.cpu} (a 68k Mac is a ${FAMILY_TEXT.quadra800.machine}).`));
              return;
            }
            if (fam === 'compact68k' || fam === 'oldworld-ppc') {
              const ft = FAMILY_TEXT[fam];
              swap(el, h('p', { class: 'muted small' }, `Processor: ${ft.cpu} (${ft.machine}).`));
              return;
            }
            const activeId = currentValue('machine.active');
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
    pageHeader('machine', 'Machine & Startup', 'The emulated Mac or Apple Pippin console that runs at startup, and what happens when RetroBoot powers on.'),
    h('div', { class: 'two-col' }, h('div', { class: 'col' }, panels.el), h('div', { class: 'col' }, win({ title: 'In Use Now', icon: 'mac' }, sumEl))),
  );
  const update = () => swap(sumEl, ...[].concat(summary()));
  update();
  scope.add(subscribe('settings', update));
  scope.add(subscribe('status', update));
  return { el, destroy: () => scope.destroy() };
}
