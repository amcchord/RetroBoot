import { h, swap, Scope, uid } from '../util.js';
import { win, kv, pageHeader, loading, button, badge, confirm, dialog, toast } from '../ui.js';
import { store, subscribe, refreshStatus, refreshSettings, guestRunning } from '../store.js';
import { get, post, patch, asJob, friendlyMessage } from '../api.js';
import { track, doneMessage } from '../jobs.js';
import { settingsPanels, startupFamily, currentValue, setDraft } from '../settings.js';
import { liveScreen } from '../screen.js';
import { hw } from '../words.js';
import { hostPower } from '../actions.js';
import { openRomModal, isG5CompatibleOsx } from '../roms.js';
import { formatValue } from '../schema.js';
import { isWindows, isMac, osName } from '../theme.js';

export const meta = { title: 'Display & Input', icon: 'display' };

const TURNS = { 0: 'Standard', 90: '90° clockwise', 180: '180°', 270: '90° counterclockwise' };

const APPLEJACK_TARGETS = [
  ['dpad_up', 'D-Pad Up'],
  ['dpad_down', 'D-Pad Down'],
  ['dpad_left', 'D-Pad Left'],
  ['dpad_right', 'D-Pad Right'],
  ['red', 'Red (Bottom)'],
  ['green', 'Green (Right)'],
  ['yellow', 'Yellow (Left)'],
  ['blue', 'Blue (Top)'],
  ['ltrigger', 'Left Trigger'],
  ['rtrigger', 'Right Trigger'],
  ['square', 'Square (Left)'],
  ['circle', 'Circle (Center)'],
  ['triangle', 'Triangle (Right)'],
  ['none', 'Unmapped'],
];

const DEFAULT_GAMEPAD_MAP = {
  dpad_up: 'dpad_up',
  dpad_down: 'dpad_down',
  dpad_left: 'dpad_left',
  dpad_right: 'dpad_right',
  south: 'red',
  east: 'green',
  west: 'yellow',
  north: 'blue',
  tl2: 'ltrigger',
  tr2: 'rtrigger',
  select: 'square',
  tl: 'circle',
  start: 'triangle',
};

const GAMEPAD_INPUT_LABELS = {
  dpad_up: 'D-Pad Up',
  dpad_down: 'D-Pad Down',
  dpad_left: 'D-Pad Left',
  dpad_right: 'D-Pad Right',
  south: 'A / Cross',
  east: 'B / Circle',
  west: 'X / Square',
  north: 'Y / Triangle',
  tl: 'LB / L1',
  tr: 'RB / R1',
  tl2: 'LT / L2',
  tr2: 'RT / R2',
  select: 'Select / View',
  start: 'Start / Menu',
};

// The AppleJack button chart (hostd/retroboot/panel/pippin_oobe.py applejack_reference): each
// AppleJack button, the controller buttons that press it and its keyboard key (presenter
// rb_pippin_keyboard_bit). Numbered-button pads (Logitech Dual Action) use DirectInput order.
const APPLEJACK_CHART = [
  ['dpad_up', 'D-Pad Up', 'Up Arrow'],
  ['dpad_down', 'D-Pad Down', 'Down Arrow'],
  ['dpad_left', 'D-Pad Left', 'Left Arrow'],
  ['dpad_right', 'D-Pad Right', 'Right Arrow'],
  ['red', 'Red (bottom)', 'Z'],
  ['yellow', 'Yellow (left)', 'X'],
  ['green', 'Green (right)', 'C'],
  ['blue', 'Blue (top)', 'V'],
  ['ltrigger', 'Left Trigger', 'Q'],
  ['rtrigger', 'Right Trigger', 'E'],
  ['square', 'Square', '1'],
  ['circle', 'Circle', '2'],
  ['triangle', 'Triangle', '3'],
];
const JOYSTICK_BUTTON_NUMBERS = { west: 1, south: 2, east: 3, north: 4, tl: 5, tr: 6, tl2: 7, tr2: 8, select: 9, start: 10 };
const TRACKBALL_SOURCES = {
  bothTrackball: 'Left or right stick',
  leftTrackball: 'Left stick',
  rightTrackball: 'Right stick',
  leftDpadRightTrackball: 'Right stick',
  disabled: 'Not used',
};

function appleJackChart(map, stick, kbd, numbered) {
  const dpadDefault = ['dpad_up', 'dpad_down', 'dpad_left', 'dpad_right'].every((d) => map[d] === d)
    && !Object.entries(map).some(([k, v]) => String(v).startsWith('dpad_') && k !== v);
  const leftDpad = stick === 'leftDpadRightTrackball';
  const source = (target) => {
    const names = Object.keys(GAMEPAD_INPUT_LABELS).filter((b) => map[b] === target)
      .map((b) => GAMEPAD_INPUT_LABELS[b] + (numbered && JOYSTICK_BUTTON_NUMBERS[b] ? `, button ${JOYSTICK_BUTTON_NUMBERS[b]}` : ''));
    if (leftDpad && target.startsWith('dpad_')) names.push('left stick');
    return names.length ? names.join(' or ') : 'Not mapped';
  };
  const rows = [];
  for (const [target, label, key] of APPLEJACK_CHART) {
    if (dpadDefault && target.startsWith('dpad_')) {
      if (target === 'dpad_up') rows.push(['D-Pad', leftDpad ? 'D-Pad or left stick' : 'D-Pad', kbd ? 'Arrow keys' : '—']);
      continue;
    }
    rows.push([label, source(target), kbd ? key : '—']);
  }
  rows.push(['Trackball', TRACKBALL_SOURCES[stick] || TRACKBALL_SOURCES.bothTrackball, 'Mouse or trackpad']);
  const chord = currentValue('input.recovery_chord') || 'ctrl+alt+delete';
  const chordDef = store.settings?.defs.get('input.recovery_chord');
  const chordText = chordDef ? formatValue(chordDef, chord) : (chord === 'ctrl+alt+delete' ? 'Control-Alt-Delete' : chord);
  rows.push(['RetroBoot menu', `Home, or Select + Start${numbered ? ' (9 + 10)' : ''}`, chordText]);
  return h('div', { class: 'aj-table-wrap' },
    h('table', { class: 'aj-table' },
      h('caption', { class: 'muted small' }, 'AppleJack buttons and what presses them'),
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'AppleJack'), h('th', { scope: 'col' }, 'Game controller'), h('th', { scope: 'col' }, 'Keyboard'))),
      h('tbody', null, ...rows.map(([a, c, k]) => h('tr', null, h('th', { scope: 'row' }, a), h('td', null, c), h('td', null, k))))));
}

function rotationText(s) {
  const d = s.display || {};
  const r = s.rotation || {};
  if (d.user_rotation == null) return null;
  let how = r.setting === 'auto' ? 'automatic' : 'fixed';
  if (r.setting === 'auto' && r.sensor && r.sensor.available) how = r.lock ? 'automatic, locked' : 'automatic, follows the tilt sensor';
  const pending = d.user_rotation_pending != null ? ` (turning to ${TURNS[d.user_rotation_pending]})` : '';
  return `${TURNS[d.user_rotation] || `${d.user_rotation}°`}${pending} — ${how}${d.orientation ? `, ${d.orientation}` : ''}`;
}

function touchDeviceLabel(t) {
  const kind = t.kind === 'pen' ? (t.direct ? 'Display pen' : 'Graphics tablet') : 'Touchscreen';
  const name = t.name ? `${t.name} (${kind})` : kind;
  return t.output ? `${name} on ${t.output}` : name;
}

function touchText(s) {
  const devs = (s.input && s.input.touch_devices) || [];
  if (!devs.length) return null;
  return devs.map(touchDeviceLabel).join(', ');
}

const size = (a) => (a ? `${a[0]} × ${a[1]}` : null);

/** 3D acceleration (ATI Radeon G4 / G5): what Mac OS uses now, host GL readiness, and ROM setup. */
function graphicsInfo(onInstall) {
  const g = (store.status || {}).graphics;
  if (!g) return loading();
  const fam = store.status.guest?.family;
  if (!guestRunning()) return h('p', { class: 'muted' }, 'No machine is running.');
  if (isWindows()) {
    const modeVal = currentValue('display.winpc_3d') || g.mode || 'auto';
    const video = { cirrus: 'Cirrus GD5446', std: 'Standard VGA', voodoo2: '3dfx Voodoo2' };
    const is3d = g.running === 'voodoo2';
    const host = g.host_gl || {};
    const enabled = store.settings?.defs.get('display.winpc_3d')?.available !== false;
    const request = { auto: 'Automatic', on: 'On', off: 'Off' };
    return h(
      'div',
      null,
      kv([
        ['Windows uses', g.running ? video[g.running] || g.card || 'Unknown' : 'Not running'],
        enabled ? ['3D Acceleration', request[modeVal] || modeVal] : null,
        is3d ? ['Voodoo2 renderer', g.voodoo2_gl ? 'Hardware requested (EGL)' : 'Software'] : null,
        enabled ? ['Host GPU', host.ok ? host.renderer || 'Ready' : host.reason || 'Unavailable'] : null,
      ]),
      enabled ? h('p', { class: 'muted small' }, 'Windows 95 and 98 games can use Glide or Direct3D. Changes to 3D Acceleration take effect when Windows restarts.') : null,
    );
  }
  if (fam === 'quadra800') {
    return h('p', { class: 'muted small' }, '3D acceleration needs a PowerPC Mac. This is a 68k Mac (Quadra 800), which uses its own graphics card.');
  }
  if (fam === 'pippin') {
    const vout = currentValue('pippin.video_out') || 'ntsc';
    return h('div', null,
      kv([
        ['Console graphics', 'Pippin Taos Video'],
        ['Video output', vout.toUpperCase()],
      ]),
      h('p', { class: 'muted small' }, 'Pippin video output (NTSC / PAL / VGA) is shared with Machine & Startup and the Pippin Game Chooser.'),
    );
  }
  const m = store.settings;
  if (!isMac()) return h('p', { class: 'muted' }, 'Graphics information unavailable.');
  const activeId = store.status.guest?.machine;
  const activeChoice = m?.defs.get('machine.active')?.choices?.find((c) => c.value === activeId);
  const g5 = g.g5 || null;
  const isG5 = fam === 'powermac-g5' || (g5 && activeChoice && isG5CompatibleOsx({ id: activeChoice.value, name: activeChoice.label, guest_os: activeChoice.guest_os }));
  if (isG5 && g5) {
    const card = currentValue('display.g5_graphics') || g5.default_graphics || 'ati-radeon9800';
    const glMode = currentValue('display.g5_gl_mode') || g5.default_gl_mode || 'on';
    const r9800 = g5.radeon9800_rom ? 'Installed (SHA-256 verified)' : 'Not installed';
    const r7000 = g5.radeon7000_rom ? 'Installed (SHA-256 verified)' : 'Not installed';
    const formatCard = (c) => (c === 'ati-radeon9800' ? 'ATI Radeon 9800 (3D)' : c === 'ati-radeon7000' ? 'ATI Radeon 7000 (3D)' : 'Standard VGA');
    const formatGl = (c, mode) => (c === 'standard' ? 'Off (Standard VGA)' : mode === 'fast' ? 'Fast (OpenGL)' : mode === 'on' ? 'Full GL (OpenGL)' : 'Off (Software)');
    const cardLabel = formatCard(card);
    const effCard = g5.effective_card || card;
    const effGl = g5.effective_gl_mode || (effCard === 'standard' ? 'off' : glMode);
    const activeCard = g5.running_card;
    const activeGl = g5.running_gl_mode;
    const romKind = card === 'ati-radeon7000' ? 'ati-radeon-7000' : 'ati-radeon-9800';
    const activeGlLabel = activeGl === 'fast' ? 'Fast GL' : activeGl === 'on' ? 'Full GL' : 'Software';
    const activeText = activeCard
      ? `${formatCard(activeCard)}${activeCard !== 'standard' ? ` · ${activeGlLabel}` : ''}`
      : 'Not running';
    const glFallbackWhy = g5.reason || (effCard === 'ati-radeon7000' && g5.hardware_ready && g5.rv100_hardware_ready === false ? 'OpenGL ES 3.0 unavailable' : 'host 3D acceleration unavailable');
    const effNote = (effCard !== card)
      ? `Next launch falls back to ${formatCard(effCard)} (${g5.fallback || 'missing ROM'})`
      : (effGl !== glMode && effCard !== 'standard')
        ? `Next launch falls back to software graphics (${glFallbackWhy})`
        : null;
    return h('div', null,
      kv([
        ['Mac OS uses', activeText],
        ['G5 graphics card', cardLabel],
        ['3D GL mode', formatGl(card, glMode)],
        effNote ? ['Effective next start', effNote] : null,
        ['Host GPU acceleration', g5.hardware_ready ? `Ready (${g5.renderer || 'OpenGL 3.3 Core'})` : `Unavailable (${g5.reason || 'software fallback'})`],
        ['Radeon 9800 ROM', r9800],
        ['Radeon 7000 ROM', r7000],
      ]),
      h('div', { class: 'button-row' },
        button('Download / Upload Radeon ROM…', {
          icon: 'powermac_g5',
          focusKey: 'display-g5-rom',
          onClick: () => openRomModal({ kind: romKind, machineName: activeChoice?.label || 'Power Mac G5' }),
        }),
      ),
    );
  }
  const running = g.running ? (g.running === 'ati-radeon' ? '3D acceleration (ATI Radeon)' : 'Standard') : null;
  const start = g.startup_screen && size(g.startup_screen) !== size(g.ati_screen)
    ? ` (starts at ${size(g.startup_screen)})` : '';
  const rows = [
    ['Mac OS uses', running || 'Not running'],
    ['3D acceleration', g.requested === 'ati-radeon' ? (g.effective === 'ati-radeon' ? 'On' : 'On, but not available') : 'Off'],
    g.ati_screen && g.requested === 'ati-radeon' ? ['Mac screen with it', `${size(g.ati_screen)}${start}`] : null,
    g.host_gl && g.host_gl.checked ? ['Graphics chip', g.host_gl.ok ? g.host_gl.renderer || 'Ready' : 'Not usable for 3D'] : null,
    ['ATI software in Mac OS', g.guest_software === 'present' ? (g.helper === false ? 'Installed (without RetroBoot Display)' : 'Installed') : g.guest_software === 'absent' ? 'Not installed' : 'Not checked yet'],
  ];
  const parts = [kv(rows)];
  if (!g.available && g.unavailable_message) parts.push(h('p', { class: 'muted small' }, g.unavailable_message));
  if (g.capable && (g.guest_software === 'absent' || g.helper === false)) {
    parts.push(h('div', { class: 'button-row' }, button('Install ATI Software…', { onClick: onInstall })));
  }
  return h('div', null, ...parts);
}

function appleJackWindow() {
  const m = store.settings;
  const fam = startupFamily();
  const mode = currentValue('input.gamepad_mode');
  const hasPippin = fam === 'pippin' || mode === 'pippin' || (m?.defs.get('machine.active')?.choices || []).some((c) => c.family === 'pippin');
  if (!hasPippin) return null;
  const stick = currentValue('input.pippin_stick_mode') || 'bothTrackball';
  const kbd = currentValue('input.pippin_keyboard_mode');
  const curMap = { ...DEFAULT_GAMEPAD_MAP, ...(typeof currentValue('input.pippin_gamepad_map') === 'object' ? currentValue('input.pippin_gamepad_map') : {}) };
  const editMapping = async () => {
    const draftMap = { ...curMap };
    const rows = Object.entries(GAMEPAD_INPUT_LABELS).map(([btnKey, btnLabel]) => {
      const selId = uid('aj');
      const sel = h('select', { id: selId, onchange: (e) => { draftMap[btnKey] = e.target.value; } },
        ...APPLEJACK_TARGETS.map(([val, lbl]) => h('option', { value: val, selected: (draftMap[btnKey] || 'none') === val }, lbl)));
      return h('div', { class: 'field-inline' }, h('label', { for: selId }, btnLabel), h('div', { class: 'select-wrap' }, sel));
    });
    const choice = await dialog({
      title: 'AppleJack Button Mapping',
      icon: 'pippin',
      wide: true,
      message: ['Map each physical controller button to an AppleJack Pippin input.'],
      content: h('div', { class: 'aj-map-grid' }, ...rows),
      buttons: [
        { label: 'Reset Defaults', value: 'reset' },
        { label: 'Cancel', value: 'cancel' },
        { label: 'Save Mapping', value: 'save', variant: 'default', primary: true },
      ],
    });
    if (choice === 'cancel' || !choice) return;
    const nextMap = choice === 'reset' ? { ...DEFAULT_GAMEPAD_MAP } : draftMap;
    if (m?.defs.has('input.pippin_gamepad_map')) {
      setDraft('input.pippin_gamepad_map', nextMap);
      toast('AppleJack mapping staged. Click Apply in the changes bar to save.', { level: 'info', timeout: 6000 });
    } else if (m) {
      try {
        await patch('/api/v1/settings', { revision: m.revision, changes: { 'input.pippin_gamepad_map': nextMap } });
        toast('AppleJack mapping saved.', { level: 'ok' });
        await refreshSettings();
      } catch (err) {
        toast(friendlyMessage(err), { level: 'error' });
      }
    }
  };
  const pads = ((store.status || {}).input || {}).gamepads || [];
  const numbered = pads.some((p) => p && p.layout === 'joystick');
  return win({ title: 'AppleJack Pippin Controller', icon: 'pippin' },
    kv([
      ['Controller mode on the Pippin', mode === 'off' ? 'Off' : 'AppleJack (Pippin)'],
      ['Analog sticks', stick],
      ['Keyboard mapping', kbd === false ? 'Off' : 'On (Arrows + Z/X/C/V + Q/E + 1/2/3)'],
    ]),
    appleJackChart(Object.fromEntries(Object.entries(curMap).filter(([, v]) => v && v !== 'none')), stick, kbd !== false, numbered),
    numbered ? null : h('p', { class: 'muted small' }, 'Pads with numbered buttons (such as the Logitech Dual Action): 1 = X, 2 = A, 3 = B, 4 = Y, 5/6 = LB/RB, 7/8 = LT/RT, 9 = Select, 10 = Start.'),
    h('p', { class: 'muted small' }, 'Home / Guide or Select + Start opens the in-game Pippin menu. Edit stick mode and keyboard mapping under Keyboard and Pointer, or customize button bindings below.'),
    h('div', { class: 'row-actions' },
      button('Configure Button Mapping…', { icon: 'pippin', className: 'btn-small', focusKey: 'aj-map-btn', onClick: editMapping }),
      h('a', { class: 'btn btn-small', href: '#/devices' }, 'Connected Controllers…'),
    ),
  );
}

function current() {
  const s = store.status || {};
  const d = s.display || null;
  if (!d) return loading();
  const mode = d.mode ? `${d.mode[0]} × ${d.mode[1]}${d.mode[2] ? `, ${d.mode[2]} Hz` : ''}` : '—';
  return kv([
    [hw().Display, mode],
    [isWindows() ? 'Windows screen' : 'Guest screen', d.guest_size ? `${d.guest_size[0]} × ${d.guest_size[1]}` : guestRunning() ? 'Waiting for video' : 'Not running'],
    d.target_size && (!d.guest_size || d.target_size.some((n, i) => n !== d.guest_size[i]))
      ? [s.guest?.guest_os?.startsWith('macosx-') ? 'OS X startup request' : 'Requested size', d.target_size.join(' × ')] : null,
    d.combined ? ['Desktop', 'Both screens on one display'] : null,
    ...(d.outputs || []).filter((o) => o.role !== 'primary').map((o) => [
      o.connector, o.on === false ? 'Off' : [d.combined ? 'Combined' : o.role === 'extended' ? 'Extended' : 'Mirrored',
        o.mode?.slice(0, 2).join(' × '), o.guest_size && ('Guest ' + o.guest_size.join(' × '))].filter(Boolean).join(' · '),
    ]),
    [!isWindows() && d.target_size ? 'RetroBoot scale' : 'Pixel scale', d.scale ? `${d.scale}×` : null],
    rotationText(s) ? ['Rotation', rotationText(s)] : null,
    touchText(s) ? ['Touch', touchText(s)] : null,
    d.connector || d.driver ? ['Output', [d.connector, d.driver].filter(Boolean).join(' · ')] : null,
  ]);
}

function brightnessControl() {
  const slider = h('input', { id: uid('brightness'), type: 'range', min: 2, max: 100, step: 1 });
  const value = h('output', { class: 'range-value', for: slider.id, 'aria-hidden': 'true' });
  const el = h('div', { class: 'field', hidden: true },
    h('label', { for: slider.id }, 'Built-in display brightness'),
    h('div', { class: 'range-wrap' }, h('span', null, 'Dim'), slider, h('span', null, 'Bright'), value));
  let saving = false;
  let pending = null;

  function show(pct) {
    slider.value = String(Math.round(pct));
    value.textContent = Math.round(pct) + '%';
    slider.setAttribute('aria-valuetext', value.textContent);
  }
  function update() {
    const pct = store.status?.power?.backlight_percent;
    el.hidden = !Number.isFinite(pct);
    if (!el.hidden && !slider.matches(':active') && !saving) show(pct);
  }
  slider.addEventListener('input', () => show(slider.valueAsNumber));
  slider.addEventListener('change', async () => {
    pending = slider.valueAsNumber;
    if (saving) return;
    saving = true;
    // Keep keyboard focus and serialize rapid changes so the last one wins.
    try {
      while (pending != null) {
        const percent = pending;
        pending = null;
        const result = await post('/api/v1/display/brightness', { percent });
        if (pending == null && !slider.matches(':active')) show(result.backlight_percent);
      }
    } catch (err) {
      pending = null;
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      saving = false;
      await refreshStatus().catch(update);
    }
  });
  return { el, update };
}

export function render() {
  const scope = new Scope();
  const curEl = h('div');
  const brightness = brightnessControl();
  const gfxEl = h('div');
  const ajEl = h('div');
  const piEl = h('div');
  let piSelected = null;
  let piBusy = false;
  const touchExtra = () => {
    const box = h('div', { class: 'touch-summary', hidden: true });
    const renderTouch = () => {
      const s = store.status || {};
      const m = store.settings;
      const hasTouchCap = !!(m && (m.defs.get('input.touch_gestures')?.available || m.defs.get('input.touch_transform')?.available));
      const devsText = touchText(s);
      if (!hasTouchCap && !devsText) {
        box.hidden = true;
        box.replaceChildren();
        return;
      }
      box.hidden = false;
      box.replaceChildren(
        devsText ? h('p', { class: 'muted small' }, `Detected touch devices: ${devsText}`) : null,
        h('p', { class: 'muted small' }, 'Touch gestures: tap to click, drag to move, touch and hold or tap with two fingers for menus, drag two fingers to scroll, and tap with three fingers to open the RetroBoot menu.'),
      );
    };
    renderTouch();
    const off = subscribe('status', renderTouch);
    return { el: box, update: renderTouch, destroy: off };
  };
  const panels = scope.add(settingsPanels('display', { extras: { 'Keyboard and Pointer': touchExtra } }));
  const outer = scope.add(liveScreen({ what: 'composed', interval: 3000, placeholder: () => null }));
  const el = h(
    'div',
    { class: 'page' },
    pageHeader(
      'display',
      'Display & Input',
      isWindows()
        ? `Adjust the Windows picture, mouse and keyboard.`
        : `How ${osName()} appears on the ${hw().screen}, 3D acceleration, and how controllers and pointers behave.`,
    ),
    h(
      'div',
      { class: 'two-col' },
      h('div', { class: 'col' }, panels.el, ajEl, piEl),
      h(
        'div',
        { class: 'col' },
        win({ title: hw().Screen, icon: 'display' }, outer.el, h('p', { class: 'muted small' }, `What the ${hw().display} shows right now. Watch it here when you change the display mode.`)),
        win({ title: 'Current Display', icon: 'display' }, curEl, brightness.el),
        win({ title: '3D Acceleration & Graphics', icon: 'display' }, gfxEl),
      ),
    ),
  );
  let installing = false;
  async function installATI() {
    if (installing) return;
    installing = true;
    try {
      await installFlow();
    } finally {
      installing = false;
    }
  }

  async function installFlow() {
    let cds = [];
    try {
      const lib = await get('/api/v1/media');
      cds = (lib.media || []).filter((m) => m.can_insert);
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
      return;
    }
    if (!cds.length) {
      await dialog({
        title: 'Add the Mac OS 9.2.1 CD first',
        icon: 'note',
        message: ["RetroBoot copies ATI's graphics software from your Mac OS 9.2.1 CD. Add its disc image (.iso or .toast) under Storage & Media, then choose Install ATI Software… again."],
        buttons: [{ label: 'OK', value: 'ok', variant: 'default', autofocus: true }],
      });
      return;
    }
    const pick = h('select', { 'aria-label': 'Mac OS 9.2.1 CD image' }, ...cds.map((c, i) => h('option', { value: String(i) }, c.label || c.name)));
    const running = guestRunning();
    const ok = await confirm({
      title: 'Install ATI graphics software?',
      icon: 'note',
      message: [
        "RetroBoot copies ATI Driver Update, ATI Radeon 3D Accelerator, ATI Resource Manager and its own RetroBoot Display from your Mac OS 9.2.1 CD into Mac OS's Extensions folder, and turns on Apple's OpenGL renderer for ATI.",
        running ? 'Mac OS shuts down while RetroBoot installs, then starts again.' : 'Mac OS is not running, so nothing else changes.',
      ],
      content: h('label', { class: 'field' }, h('span', null, 'CD image: '), pick),
      confirmLabel: 'Install',
    });
    if (!ok) return;
    const cd = cds[Number(pick.value)];
    try {
      const job = asJob(await post('/api/v1/graphics/install', { cd: cd.id, restart: running }));
      if (!job) return;
      const final = await track(job, { label: 'Installing ATI graphics software' });
      if (final.state === 'succeeded') toast(doneMessage(final, "ATI's graphics software is installed."), { level: 'ok', timeout: 8000 });
      else toast(doneMessage(final, "ATI's graphics software wasn't installed."), { level: 'error', timeout: 8000 });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    await Promise.all([refreshStatus().catch(() => {}), refreshSettings().catch(() => {})]);
  }

  function piDisplay() {
    const d = (store.status || {}).pi_display;
    if (!d) return null;
    if (!d.available) return win({ title: 'Raspberry Pi Display', icon: 'display' },
      h('p', null, d.message || 'Display presets are unavailable on this startup card.'));
    const profiles = d.profiles || [];
    const selected = piSelected || d.trial || d.pending || d.profile || 'auto';
    const pick = h('select', { 'aria-label': 'Raspberry Pi display', disabled: !!d.trial || piBusy,
      onChange: () => { piSelected = pick.value; swap(piEl, piDisplay()); } },
      ...profiles.map((p) => h('option', { value: p.id, selected: p.id === selected }, p.label)));
    const note = (profiles.find((p) => p.id === selected) || {}).note;
    async function save(keep) {
      if (piBusy) return;
      piBusy = true;
      swap(piEl, piDisplay());
      try {
        await post(keep == null ? '/api/v1/pi-display' : '/api/v1/pi-display/confirm',
          keep == null ? { profile: pick.value, revision: d.revision } : { keep, revision: d.revision });
        piSelected = null;
        await refreshStatus();
        toast(keep == null ? 'Display saved for the next computer start.' : keep ? 'Display kept.' : 'The previous display will be used at the next start.', { level: 'ok' });
      } catch (err) {
        toast(friendlyMessage(err), { level: 'error' });
        await refreshStatus().catch(() => {});
      } finally {
        piBusy = false;
        swap(piEl, piDisplay());
      }
    }
    const controls = d.trial
      ? [h('p', null, 'This display is being tried for one start. Keep it to use it at every start.'),
        h('div', { class: 'button-row' },
          button('Use Previous Next Start', { disabled: piBusy, onClick: () => save(false) }),
          button('Keep Display', { disabled: piBusy, onClick: () => save(true) }))]
      : [h('div', { class: 'button-row' },
          button('Try Next Start', { disabled: piBusy || selected === d.profile || d.custom, onClick: () => save(null) }),
          button('Restart Computer…', { disabled: piBusy || !d.restart_required, onClick: () => hostPower('reboot') }))];
    return win({ title: 'Raspberry Pi Display', icon: 'display' },
      h('label', { class: 'field' }, h('span', null, 'Display: '), pick),
      note ? h('p', { class: 'muted small' }, note) : null,
      d.custom ? h('p', null, 'The card has custom display settings. Restore auto.txt before using this picker.') : null,
      ...controls,
      h('p', { class: 'muted small' }, 'Restart the computer to try a display. Until you click Keep Display after that start, a further power cycle restores the previous preset.'),
      h('p', { class: 'muted small' }, 'If startup stops before RetroBoot opens, move the SD card to another computer and copy auto.txt from retroboot/displays to retroboot/display.txt.'));
  }

  const update = () => {
    swap(piEl, piDisplay());
    swap(ajEl, appleJackWindow());
    swap(curEl, current());
    brightness.update();
    swap(gfxEl, graphicsInfo(installATI));
  };
  update();
  scope.add(subscribe('status', update));
  scope.add(subscribe('settings', update));
  return { el, destroy: () => scope.destroy() };
}
