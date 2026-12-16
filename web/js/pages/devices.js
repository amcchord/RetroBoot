import { get, del, patch, post, friendlyMessage } from '../api.js';
import { h, swap, Scope, fmtDateTime, relTime, describeUserAgent } from '../util.js';
import { win, button, badge, pageHeader, loading, errorState, emptyState, confirm, toast } from '../ui.js';
import { pixelIcon } from '../icons.js';
import { store, subscribe } from '../store.js';
import { bluetoothExtras } from '../bluetooth.js';
import { hw } from '../words.js';

export const meta = { title: 'Paired Devices', icon: 'devices' };

function connectedControllers(status) {
  const seen = new Set();
  const out = [];
  const push = (item) => {
    if (!item || typeof item !== 'object') return;
    const key = String(item.devnode || item.address || item.name || '');
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push(item);
  };
  for (const p of (status?.input?.gamepads || status?.gamepads || [])) push(p);
  for (const p of (status?.bluetooth?.gamepads || [])) push({ ...p, bus: 'bluetooth' });
  return out;
}

function directUSB() {
  const body = h('div', null, loading());
  let busy = false;

  async function change(state, device) {
    if (busy) return;
    const release = device.attached;
    const verb = release ? 'Release' : 'Attach';
    const ok = await confirm({
      title: `${verb} ${device.name}?`,
      message: [release
        ? `Stop using the device and eject all its volumes in ${state.name} before releasing it.`
        : `${state.name} will control the device and can change its contents. After disconnecting or restarting, select it again.`],
      icon: 'caution', confirmLabel: verb,
    });
    if (ok) {
      const operation = release ? 'release' : 'attach';
      const data = release ? { id: device.id, ejected: true } : { id: device.id };
      await run(() => post('/api/v1/usb/' + operation, data),
        release ? 'Released.' : 'Attached. Check for a driver in the guest.');
    }
  }

  async function run(action, success) {
    if (busy) return;
    busy = true;
    try {
      await action();
      toast(success, { level: 'ok' });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      const s = await get('/api/v1/usb/devices');
      const controller = typeof s.controller === 'boolean' && button(
        s.controller ? 'Disable Controller' : 'Enable Controller', {
          onClick: () => run(() => patch('/api/v1/machines/' + encodeURIComponent(s.machine) + '/settings',
            { usb_controller: !s.controller }), 'Restart the guest to apply this change.'),
        });
      swap(body,
        h('p', null, s.name ? h('strong', null, s.name + ' · ') : null, s.note),
        controller || null,
        controller ? h('p', { class: 'small muted' }, 'Controller changes take effect after a guest restart.') : null,
        s.reason ? h('p', null, s.reason) : null,
        s.devices.length ? h('ul', { class: 'device-list' }, ...s.devices.map((d) =>
          h('li', { class: 'device' },
            h('div', { class: 'device-main' }, h('strong', null, d.name),
              h('p', { class: 'small muted' }, d.attached ? 'Attached' : d.reason || 'Available')),
            d.reason ? null : button(d.attached ? 'Release…' : 'Attach…',
              { className: 'btn-small', onClick: () => change(s, d) })))) : null);
    } catch (err) {
      swap(body, h('p', null, friendlyMessage(err)));
    } finally {
      busy = false;
    }
  }

  refresh();
  return win({ title: 'Direct USB', icon: 'storage' }, body,
    h('p', { class: 'small muted' }, 'Direct access is exclusive. Shared files and mapped input stay separate. Refresh after plugging in a device or switching systems.'),
    button('Refresh', { onClick: refresh }));
}

export function render(ctx) {
  const scope = new Scope();
  const padsEl = h('div');
  const listEl = h('div', null, loading());
  const bt = scope.add(bluetoothExtras());
  let devices = null;

  function renderControllers() {
    const pads = connectedControllers(store.status);
    swap(
      padsEl,
      pads.length
        ? h(
            'ul',
            { class: 'device-list' },
            ...pads.map((p) => {
              const isBt = p.bus === 'bluetooth';
              const parts = [isBt ? 'Bluetooth' : 'USB'];
              if (p.battery != null) parts.push(`Battery ${p.battery}%`);
              if (p.devnode) parts.push(p.devnode);
              return h(
                'li',
                { class: 'device' },
                h('span', { class: 'device-icon', html: pixelIcon(isBt ? 'bluetooth' : 'pippin', 32) }),
                h(
                  'div',
                  { class: 'device-main' },
                  h('div', { class: 'machine-head' }, h('strong', null, p.name || 'Game Controller'), badge('Connected', 'ok'), badge(isBt ? 'Bluetooth' : 'USB', 'quiet')),
                  h('p', { class: 'muted small' }, parts.join(' · ')),
                ),
              );
            }),
          )
        : emptyState('No game controllers connected right now. Plug in a USB controller or pair a Bluetooth controller below.', 'pippin'),
      h('div', { class: 'row-actions' },
        h('a', { class: 'btn btn-small', href: '#/display' }, 'AppleJack Controller Mapping…'),
      ),
    );
  }

  async function load() {
    try {
      const res = await get('/api/v1/devices');
      devices = Array.isArray(res) ? res : res.devices || [];
      paint();
    } catch (err) {
      if (err.status !== 401) swap(listEl, errorState(err, load));
    }
  }

  async function signOut() {
    const ok = await confirm({ title: 'Sign Out of This Browser?', icon: 'caution', message: [`This browser will need a new pairing code from ${hw().the} to manage RetroBoot again.`], confirmLabel: 'Sign Out' });
    if (!ok) return;
    try {
      await post('/api/v1/logout', {});
    } catch (err) {
      if (err.status !== 401) {
        toast(friendlyMessage(err), { level: 'error' });
        return;
      }
    }
    ctx.signedOut(`You signed out. Pair again with a code from ${hw().the} to continue.`);
  }

  async function revoke(d) {
    const ok = await confirm({
      title: `Remove “${d.name}”?`,
      icon: 'caution',
      message: [`${d.name} will be signed out at once and can’t manage RetroBoot until it is paired again with a new code from ${hw().the}.`],
      confirmLabel: 'Remove Device',
      danger: false,
    });
    if (!ok) return;
    try {
      await del(`/api/v1/devices/${encodeURIComponent(d.id)}`);
      toast(`Removed ${d.name}.`, { level: 'ok' });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    }
    load();
  }

  function paint() {
    if (!devices.length) return swap(listEl, emptyState('No paired devices.', 'devices'));
    const current = devices.find((d) => d.current) || devices.find((d) => store.session && d.id === store.session.device_id);
    swap(
      listEl,
      h(
        'ul',
        { class: 'device-list' },
        ...devices.map((d) => {
          const mine = d === current;
          return h(
            'li',
            { class: ['device', mine && 'is-current'] },
            h('span', { class: 'device-icon', html: pixelIcon('devices', 32) }),
            h(
              'div',
              { class: 'device-main' },
              h('div', { class: 'machine-head' }, h('strong', null, d.name), mine ? badge('This browser', 'ok') : null),
              h('p', { class: 'muted small' }, `Paired ${fmtDateTime(d.paired_at)}`, d.last_seen ? ` · last active ${mine ? 'now' : relTime(d.last_seen)}` : ''),
              d.user_agent ? h('p', { class: 'muted small' }, describeUserAgent(d.user_agent)) : null,
            ),
            mine
              ? button('Sign Out…', { icon: 'signout', className: 'btn-small', focusKey: 'dev-signout', onClick: signOut })
              : button('Remove…', { className: 'btn-small', focusKey: `dev-${d.id}`, onClick: () => revoke(d) }),
          );
        }),
      ),
    );
  }

  const el = h(
    'div',
    { class: 'page page-narrow' },
    pageHeader('devices', 'Devices & Controllers', 'USB devices, game controllers and paired browsers.'),
    directUSB(),
    win({ title: 'Bluetooth & USB Game Controllers', icon: 'pippin' }, padsEl, bt.top, bt.el),
    win({ title: 'Paired Browsers', icon: 'devices' }, listEl, h('p', { class: 'muted small' }, `To pair another phone or computer, press Ctrl+Alt+Delete and open Network & Web Access on ${hw().the} to show the web pairing code, then open this page’s address on the new device.`)),
  );
  renderControllers();
  scope.add(subscribe('status', renderControllers));
  load();
  return { el, destroy: () => scope.destroy() };
}
