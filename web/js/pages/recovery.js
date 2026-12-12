import { get, post, asJob, friendlyMessage } from '../api.js';
import { h, swap, Scope, fmtDateTime, sameValue, plural } from '../util.js';
import { win, button, pageHeader, guestStateInfo, led, loading, confirm, toast } from '../ui.js';
import { pixelIcon } from '../icons.js';
import { store, subscribe, refreshStatus, refreshSettings } from '../store.js';
import { lifecycle, lifecycleAvailability, collectEvidence, hostPower, sendCtrlAltDelete } from '../actions.js';
import { restoreKnownGood } from '../settings.js';
import { track, doneMessage } from '../jobs.js';
import { formatValue } from '../schema.js';
import { hw } from '../words.js';
import { enableDeveloperAccess } from './developer.js';
import { isWinTheme, osName, osMenuPhrase } from '../theme.js';

export const meta = { title: 'Recovery', icon: 'recovery' };

function actionRow(title, text, btn) {
  return h('div', { class: 'action-row' }, h('div', { class: 'action-text' }, h('h3', null, title), h('p', null, text)), h('div', { class: 'action-btn' }, btn));
}

function cleanBlock(status) {
  const a = lifecycleAvailability(status);
  const info = guestStateInfo(status);
  const g = (status && status.guest) || {};
  const os = osName();
  const menuPhrase = osMenuPhrase();
  const isWin = isWinTheme() || g.family === 'winpc';
  const healthy = g.state === 'running' && g.responsive !== false;
  const secondary = healthy ? g.machine_name || g.system : info.detail;
  const rows = [h('p', { class: 'state-line' }, led(info.tone), h('strong', null, info.word), healthy && secondary ? h('span', { class: 'muted' }, `· ${secondary}`) : null)];
  if (!healthy && secondary) rows.push(h('p', { class: 'muted state-sub' }, secondary));
  if (a.busy) rows.push(h('p', { class: 'busy-line', role: 'status' }, h('span', { class: 'spinner spinner-small', 'aria-hidden': 'true' }), `${a.busyLabel || info.word}…`));
  if (g.state === 'stopped' || g.state === 'failed') {
    rows.push(actionRow(`Start ${os}`, `Starts ${os} on ${hw().the}, the same as at power on.`, button(`Start ${os}`, { variant: 'default', icon: 'power', disabled: !a.canStart, focusKey: 'rc-start', onClick: () => lifecycle('start') })));
  }
  rows.push(
    actionRow('Restart', `Asks ${os} to restart, as if you chose Restart from ${menuPhrase}. Applications can ask to save documents first.`, button(`Restart ${os}`, { icon: 'restart', disabled: !a.canRestart, focusKey: 'rc-restart', onClick: () => lifecycle('restart') })),
    actionRow('Shut Down', `Asks ${os} to shut down, as if you chose Shut Down from ${menuPhrase}. RetroBoot stays on unless you also choose to turn it off.`, button(`Shut Down ${os}…`, { icon: 'power', disabled: !a.canShutdown, focusKey: 'rc-shutdown', onClick: () => lifecycle('shutdown') })),
  );
  if (isWin) {
    rows.push(
      actionRow(
        'Send Ctrl+Alt+Delete',
        'Sends Ctrl+Alt+Delete directly to Windows to open security options, Task Manager, or log in.',
        button('Send Ctrl+Alt+Delete to Windows', { icon: 'recovery', disabled: !a.on || a.busy, focusKey: 'rc-send-cad', onClick: () => sendCtrlAltDelete() }),
      ),
    );
  }
  return rows;
}

function forceBlock(status) {
  const a = lifecycleAvailability(status);
  const g = (status && status.guest) || {};
  const os = osName();
  const hung = g.state === 'running' && g.responsive === false;
  return [
    h(
      'div',
      { class: 'danger-intro' },
      h('span', { html: pixelIcon('stop', 32) }),
      h('p', null, h('strong', null, 'Unsaved work is lost. '), `These stop ${os} immediately, like pulling the power cord. Use them only when ${os} is frozen and a clean restart or shut down hasn’t worked. `, hung ? h('strong', null, `${os} is not responding right now.`) : null),
    ),
    actionRow('Force Restart', `Stops ${os} at once and starts it again. The disk may be checked at startup.`, button('Force Restart…', { variant: 'danger', disabled: !a.canForce, focusKey: 'rc-force-restart', onClick: () => lifecycle('force-restart') })),
    actionRow('Force Shut Down', `Stops ${os} at once. RetroBoot stays on.`, button('Force Shut Down…', { variant: 'danger', disabled: !a.canForce || g.state === 'stopped', focusKey: 'rc-force-stop', onClick: () => lifecycle('force-stop') })),
    a.busy && a.canForce ? h('p', { class: 'muted small' }, `A request is still waiting for ${os}. If ${os} is frozen, you can force it now instead of waiting.`) : null,
  ];
}

function powerBlock(status) {
  const a = lifecycleAvailability(status);
  const on = a.on;
  const os = osName();
  return [
    h('p', { class: 'win-intro' }, on ? `Both shut down ${os} cleanly first, as if you chose Shut Down from ${osMenuPhrase()}. Applications can ask to save open documents; answer those questions on ${hw().the}.` : `${os} is shut down, so RetroBoot turns off or restarts right away.`),
    actionRow('Restart RetroBoot', `Restarts the whole ${hw().Title.toLowerCase()}. This page loses its connection for a minute or two and reconnects by itself.`, button('Restart RetroBoot…', { icon: 'restart', disabled: !a.canPower, focusKey: 'rc-host-reboot', onClick: () => hostPower('reboot') })),
    actionRow('Turn Off RetroBoot', `Turns ${hw().the} off. To use it again, press its power button; this page can’t turn it back on.`, button('Turn Off RetroBoot…', { icon: 'power', disabled: !a.canPower, focusKey: 'rc-host-poweroff', onClick: () => hostPower('poweroff') })),
    !a.canPower ? h('p', { class: 'muted small' }, 'Available when the current action finishes.') : null,
  ];
}

function settingsBlock() {
  const m = store.settings;
  if (!m) return loading();
  const kg = m.knownGood;
  const os = osName();
  if (!kg || !kg.values) return h('p', { class: 'muted' }, `RetroBoot hasn’t recorded a known working configuration yet. It records one after ${os} starts successfully.`);
  const diff = Object.keys(kg.values).filter((k) => m.defs.has(k) && !sameValue(kg.values[k], m.desired[k]));
  return [
    h('p', null, `The last configuration that started ${os} successfully is revision ${kg.revision}${kg.at ? `, recorded ${fmtDateTime(kg.at)}` : ''}.`),
    diff.length
      ? h('ul', { class: 'change-list' }, ...diff.map((k) => h('li', null, h('strong', null, m.defs.get(k).label), `: now ${formatValue(m.defs.get(k), m.desired[k])}, known working ${formatValue(m.defs.get(k), kg.values[k])}`)))
      : h('p', { class: 'muted' }, 'Current settings match it.'),
    h('div', { class: 'row-actions' }, button(diff.length ? `Restore ${plural(diff.length, 'Setting')}…` : 'Restore Known Working Settings', { disabled: !diff.length, focusKey: 'rc-kg', onClick: restoreKnownGood })),
  ];
}

const CHORD_TEXT = { 'ctrl+alt+delete': 'Control-Alt-Delete', 'ctrl+alt+backspace': 'Control-Alt-Backspace', 'ctrl+alt+escape': 'Control-Alt-Escape', 'ctrl+shift+delete': 'Control-Shift-Delete', f12: 'F12', f13: 'F13 or Print Screen', pause: 'Pause/Break' };

function laptopBlock(status, onBadgeClick) {
  const m = store.settings;
  const chord = m && (m.applied['input.recovery_chord'] || m.desired['input.recovery_chord']);
  const def = m && m.defs.get('input.recovery_chord');
  const keys = chord ? (def ? formatValue(def, chord) : CHORD_TEXT[chord] || chord) : 'the recovery keys';
  const ver = (status && ((status.update && status.update.current && status.update.current.label) || (status.host && status.host.version) || (status.versions && status.versions['RetroBoot service']))) || '';
  const buildId = status && status.host && status.host.boot_id ? String(status.host.boot_id).slice(0, 8) : '';
  const badgeText = ver ? (buildId ? `RetroBoot ${ver} (${buildId})` : `RetroBoot ${ver}`) : 'RetroBoot';
  const os = osName();
  return [
    h('p', null, 'Press ', h('kbd', null, keys), ` on ${hw().the} to open the RetroBoot window, even if ${os} is frozen. It works without a network or this page.`),
    h('p', { class: 'muted' }, `From there you can restart ${os}, restore a checkpoint, collect evidence, and show this page’s address and a new pairing code.`),
    h(
      'p',
      { class: 'row-actions' },
      h('button', { type: 'button', class: 'badge', dataset: { versionBadge: '1' }, onclick: onBadgeClick }, badgeText),
    ),
  ];
}

export function render() {
  const scope = new Scope();
  const cleanEl = h('div');
  const forceEl = h('div');
  const powerEl = h('div');
  const settingsEl = h('div');
  const freshEl = h('div', null, loading());
  const laptopEl = h('div');
  let activeMachine = null;
  let freshCp = null;
  let freshBlocked = null;
  let freshLoaded = false;
  let badgeTaps = 0;
  let badgeLastTap = 0;
  let unlockingDev = false;

  async function onVersionBadgeClick() {
    if (unlockingDev) return;
    const now = Date.now();
    if (now - badgeLastTap > 5000) badgeTaps = 0;
    badgeLastTap = now;
    badgeTaps += 1;
    if (badgeTaps < 5) return;
    badgeTaps = 0;
    unlockingDev = true;
    try {
      const ok = await confirm({
        title: 'Enable Developer Tools?',
        icon: 'caution',
        message: [
          'Developer Tools unlock key-only Linux SSH access and custom QEMU launch arguments for debugging and development.',
          `Normal ${osName()} use does not require these options.`,
        ],
        acknowledge: 'I understand these tools are for debugging and development.',
        confirmLabel: 'Enable & Open',
      });
      if (!ok) return;
      await enableDeveloperAccess();
      location.hash = '#/developer';
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      unlockingDev = false;
    }
  }

  async function loadFresh() {
    try {
      const mRes = await get('/api/v1/machines');
      const list = (mRes && mRes.machines) || [];
      const activeId = store.settings && store.settings.applied['machine.active'];
      activeMachine = list.find((m) => m.in_use) || list.find((m) => m.id === activeId) || list.find((m) => m.active) || list[0] || null;
      if (activeMachine) {
        const cpRes = await get(`/api/v1/machines/${encodeURIComponent(activeMachine.id)}/checkpoints`);
        const cps = (cpRes && cpRes.checkpoints) || [];
        freshCp = cps.find((cp) => cp.label === 'Fresh Install' || cp.kind === 'fresh') || null;
        freshBlocked = (cpRes && cpRes.blocked_reason) || null;
      } else {
        freshCp = null;
        freshBlocked = null;
      }
    } catch {
      /* ignore */
    }
    freshLoaded = true;
    update();
  }

  async function resetFresh() {
    if (!activeMachine) return;
    const m = activeMachine;
    const ok = await confirm({
      title: `Reset “${m.name}” to Fresh Install?`,
      icon: 'stop',
      danger: true,
      message: [
        `${m.name}’s ${m.guest_os?.startsWith('macosx-') ? 'disk and startup memory go' : 'disk goes'} back to how it was right after it was installed.`,
        `Everything saved on that disk since then is lost, including documents, installed applications and settings made in ${osName()}. Files in the shared volume are not affected.`,
      ],
      acknowledge: 'I understand that changes since Fresh Install will be lost.',
      confirmLabel: 'Reset to Fresh Install',
    });
    if (!ok) return;
    try {
      const res = await post(`/api/v1/machines/${encodeURIComponent(m.id)}/reset-fresh`, {})
        .catch((err) => (err.status === 404 && freshCp ? post(`/api/v1/machines/${encodeURIComponent(m.id)}/checkpoints/${encodeURIComponent(freshCp.id)}/restore`, {}) : Promise.reject(err)));
      const job = asJob(res);
      if (job) {
        const final = await track(job, { label: `Resetting ${m.name} to Fresh Install` });
        if (final.state === 'succeeded') toast(doneMessage(final, `${m.name} reset to Fresh Install.`), { level: 'ok', timeout: 9000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error', timeout: 8000 });
    }
    loadFresh();
    refreshStatus().catch(() => {});
  }

  function freshBlock(status) {
    if (!freshLoaded) return [loading()];
    if (!activeMachine || !freshCp) {
      return [
        h('p', { class: 'muted' }, 'Automatic Fresh Install checkpoints are created when machines are imported. View all checkpoints on ', h('a', { href: '#/storage' }, 'Storage & Media'), '.'),
      ];
    }
    const g = (status && status.guest) || {};
    const running = g.state && g.state !== 'stopped' && g.state !== 'failed';
    const disabled = running || !!freshBlocked;
    return [
      h('p', null, `Restore ${activeMachine.name} to its original Fresh Install state (${fmtDateTime(freshCp.created_at)}). Files in RetroBoot Share are kept.`),
      disabled ? h('p', { class: 'muted small' }, freshBlocked || `Shut down ${osName()} first before resetting to Fresh Install.`) : null,
      h(
        'div',
        { class: 'row-actions' },
        button('Reset to Fresh Install…', { variant: 'danger', className: 'btn-small', disabled, focusKey: 'rc-fresh', onClick: resetFresh }),
        h('a', { class: 'btn btn-small', href: '#/storage' }, 'All Checkpoints'),
      ),
    ].filter(Boolean);
  }

  const os = osName();
  const winIcon = isWinTheme() ? 'winpc' : 'mac';
  const el = h(
    'div',
    { class: 'page' },
    pageHeader('recovery', 'Recovery', `Restart or shut down ${os}, force it when it is frozen, turn off or restart RetroBoot, or go back to settings that worked.`),
    h(
      'div',
      { class: 'two-col' },
      h('div', { class: 'col' }, win({ title: 'Restart or Shut Down', icon: winIcon }, cleanEl), win({ title: `Force ${os} to Stop`, icon: 'recovery', className: 'win-danger' }, forceEl)),
      h(
        'div',
        { class: 'col' },
        win({ title: 'Turn Off or Restart RetroBoot', icon: winIcon }, powerEl),
        win({ title: 'Known Working Settings', icon: 'machine' }, settingsEl),
        win({ title: 'Fresh Install Checkpoint', icon: 'storage' }, freshEl),
        win({ title: `Recovery on the ${hw().Title}`, icon: 'devices' }, laptopEl),
        win({ title: 'Before You Force', icon: 'diagnostics' }, h('p', null, 'Collecting evidence first records logs and screenshots of the problem.'), h('div', { class: 'row-actions' }, button('Collect Evidence', { icon: 'box', onClick: () => collectEvidence() }))),
      ),
    ),
  );
  const sigs = {};
  const patch = (k, target, sig, build) => {
    if (sigs[k] === sig) return;
    sigs[k] = sig;
    swap(target, ...[].concat(build()));
  };
  let lastGuestState = store.status && store.status.guest && store.status.guest.state;
  const update = () => {
    const s = store.status;
    const g = (s && s.guest) || {};
    const a = lifecycleAvailability(s);
    if (g.state !== lastGuestState) {
      lastGuestState = g.state;
      loadFresh();
    }
    patch('clean', cleanEl, JSON.stringify([g.state, g.responsive, g.detail, a]), () => cleanBlock(s));
    patch('force', forceEl, JSON.stringify([g.state, g.responsive, a]), () => forceBlock(s));
    patch('power', powerEl, JSON.stringify([a.on, a.canPower]), () => powerBlock(s).filter(Boolean));
    const m = store.settings;
    patch('settings', settingsEl, JSON.stringify(m ? [m.knownGood, m.desired] : null), settingsBlock);
    patch('fresh', freshEl, JSON.stringify([freshLoaded, activeMachine && activeMachine.id, freshCp && freshCp.id, freshBlocked, g.state]), () => freshBlock(s));
    const vSig = s ? [s.host && s.host.version, s.host && s.host.boot_id, s.update && s.update.current && s.update.current.label] : null;
    patch('laptop', laptopEl, JSON.stringify([m ? m.applied['input.recovery_chord'] : null, vSig]), () => laptopBlock(s, onVersionBadgeClick));
  };
  update();
  loadFresh();
  scope.add(subscribe('status', update));
  scope.add(subscribe('settings', update));
  scope.add(subscribe('jobs', update));
  return { el, destroy: () => scope.destroy() };
}
