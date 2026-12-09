import { get, post, patch, friendlyMessage } from '../api.js';
import { h, swap, Scope, uid, plural } from '../util.js';
import { win, button, badge, kv, led, notice, pageHeader, confirm, toast, copyButton, loading } from '../ui.js';
import { store, subscribe, refreshSettings, refreshStatus } from '../store.js';
import { lifecycle, lifecycleAvailability } from '../actions.js';

export const meta = { title: 'Developer Tools', icon: 'diagnostics' };

const ALLOWED_KEY_RE = /^(ssh-ed25519|ssh-rsa|sk-ssh-ed25519@openssh\.com|ecdsa-sha2-[a-z0-9-]+)$/;

function countKeys(text) {
  return String(text || '')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean).length;
}

function clientValidateKeys(text) {
  const lines = String(text || '').split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const parts = line.split(/\s+/);
    if (parts.length < 2) return `Line ${i + 1}: expected "<key-type> <base64-key>".`;
    if (!ALLOWED_KEY_RE.test(parts[0])) {
      return `Line ${i + 1}: unsupported key type "${parts[0]}". Use ssh-ed25519, ssh-rsa, ecdsa-sha2-*, or sk-ssh-ed25519@openssh.com.`;
    }
    if (!/^[A-Za-z0-9+/]+={0,2}$/.test(parts[1]) || parts[1].length < 20) {
      return `Line ${i + 1}: invalid base64 public key data.`;
    }
  }
  return null;
}

/** Lightweight client-side shell-quoting preview matching Python shlex.split rules. */
function tokenizeArgs(raw) {
  const s = String(raw || '');
  if (/[\x00-\x1f\x7f]/.test(s)) return { error: 'Arguments cannot contain NUL bytes or control characters.', tokens: [] };
  const tokens = [];
  let cur = '';
  let inToken = false;
  let quote = null;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quote === "'") {
      if (ch === "'") quote = null;
      else cur += ch;
      inToken = true;
    } else if (quote === '"') {
      if (ch === '"') quote = null;
      else if (ch === '\\' && i + 1 < s.length && ('"\\$`'.includes(s[i + 1]))) cur += s[++i];
      else cur += ch;
      inToken = true;
    } else if (ch === "'" || ch === '"') {
      quote = ch;
      inToken = true;
    } else if (ch === '\\') {
      if (i + 1 >= s.length) return { error: 'Trailing backslash in QEMU arguments.', tokens: [] };
      cur += s[++i];
      inToken = true;
    } else if (/\s/.test(ch)) {
      if (inToken) {
        tokens.push(cur);
        cur = '';
        inToken = false;
      }
    } else {
      cur += ch;
      inToken = true;
    }
  }
  if (quote) return { error: `Unterminated ${quote} quote in QEMU arguments.`, tokens: [] };
  if (inToken) tokens.push(cur);
  return { error: null, tokens };
}

function fallbackStateFromStore() {
  const m = store.settings;
  const d = (m && m.desired) || {};
  const a = (m && m.applied) || {};
  const keys = String(d['developer.ssh_authorized_keys'] || '');
  const extra = String(d['developer.qemu_extra_args'] || '');
  const parsed = tokenizeArgs(extra);
  const wantSsh = !!(a['developer.enabled'] && a['developer.ssh_enabled'] && countKeys(a['developer.ssh_authorized_keys']) > 0);
  return {
    enabled: !!d['developer.enabled'],
    ssh_enabled: !!d['developer.ssh_enabled'],
    ssh_authorized_keys: keys,
    qemu_extra_args: extra,
    applied: {
      'developer.enabled': !!a['developer.enabled'],
      'developer.ssh_enabled': !!a['developer.ssh_enabled'],
      'developer.ssh_authorized_keys': String(a['developer.ssh_authorized_keys'] || ''),
      'developer.qemu_extra_args': String(a['developer.qemu_extra_args'] || ''),
    },
    desired: {
      'developer.enabled': !!d['developer.enabled'],
      'developer.ssh_enabled': !!d['developer.ssh_enabled'],
      'developer.ssh_authorized_keys': keys,
      'developer.qemu_extra_args': extra,
    },
    revision: m ? m.revision : 0,
    pending: m ? [...m.pending].filter((k) => k.startsWith('developer.')) : [],
    ssh: {
      unit: 'retroboot-dev-ssh.service',
      active: wantSsh,
      desired_active: wantSsh,
      key_count: countKeys(keys),
      authorized_keys_present: wantSsh,
      host_key_fingerprint: null,
      password_auth: false,
    },
    qemu: {
      extra_args: extra,
      parsed_args: parsed.error ? [] : parsed.tokens,
      pending_restart: d['developer.qemu_extra_args'] !== a['developer.qemu_extra_args'],
    },
  };
}

const isUnsupportedEndpoint = (err) => err && (err.status === 404 || err.status === 501);

async function applySettingsFallback(changes) {
  const m = store.settings || (await refreshSettings());
  const full = {};
  for (const [k, v] of Object.entries(changes)) {
    full[k.startsWith('developer.') ? k : `developer.${k}`] = v;
  }
  const patched = await patch('/api/v1/settings', { revision: m.revision, changes: full });
  try {
    await post('/api/v1/settings/apply', { revision: patched.revision, restart: false });
  } catch (err) {
    if (!err || err.status < 500) throw err;
  }
  await refreshSettings();
  return fallbackStateFromStore();
}

export async function enableDeveloperAccess() {
  try {
    const res = await post('/api/v1/developer', { enabled: true });
    await refreshSettings().catch(() => {});
    return res;
  } catch (err) {
    if (isUnsupportedEndpoint(err)) {
      return applySettingsFallback({ enabled: true });
    }
    throw err;
  }
}

export function render() {
  const scope = new Scope();
  const rootEl = h('div');
  let dev = null;
  let loadError = null;
  let busy = false;
  let sshDraftEnabled = null;
  let sshDraftKeys = null;
  let qemuDraftArgs = null;
  let sshError = null;
  let qemuError = null;

  const sshCheckId = uid('dev-ssh');
  const sshKeysId = uid('dev-keys');
  const qemuInputId = uid('dev-qemu');

  function syncDrafts(next, force = false) {
    if (!next) return;
    if (force || sshDraftEnabled === null) sshDraftEnabled = !!next.ssh_enabled;
    if (force || sshDraftKeys === null) sshDraftKeys = String(next.ssh_authorized_keys || '');
    if (force || qemuDraftArgs === null) qemuDraftArgs = String(next.qemu_extra_args || '');
  }

  async function load(forceDrafts = false) {
    try {
      dev = await get('/api/v1/developer');
      loadError = null;
    } catch (err) {
      if (isUnsupportedEndpoint(err)) {
        if (!store.settings) await refreshSettings().catch(() => {});
        dev = fallbackStateFromStore();
        loadError = null;
      } else {
        loadError = err;
      }
    }
    syncDrafts(dev, forceDrafts);
    paint();
  }

  async function updateDev(body) {
    try {
      return await post('/api/v1/developer', body);
    } catch (err) {
      if (isUnsupportedEndpoint(err)) {
        return applySettingsFallback(body);
      }
      throw err;
    }
  }

  async function onEnableClick() {
    const ok = await confirm({
      title: 'Enable Developer Tools?',
      icon: 'caution',
      message: [
        'Developer Tools unlock key-only Linux SSH access and custom QEMU launch arguments for debugging and development.',
        'Normal Mac OS use does not require these options.',
      ],
      acknowledge: 'I understand these tools are for debugging and development.',
      confirmLabel: 'Enable Developer Tools',
    });
    if (!ok) return;
    busy = true;
    paint();
    try {
      dev = await enableDeveloperAccess();
      syncDrafts(dev, true);
      toast('Developer Tools enabled.', { level: 'ok' });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      busy = false;
      paint();
    }
  }

  async function saveSsh() {
    sshError = clientValidateKeys(sshDraftKeys);
    if (!sshError && sshDraftEnabled && countKeys(sshDraftKeys) === 0) {
      sshError = 'Add at least one valid OpenSSH public key before enabling SSH.';
    }
    if (sshError) {
      paint();
      return;
    }
    busy = true;
    paint();
    try {
      dev = await updateDev({
        enabled: true,
        ssh_enabled: !!sshDraftEnabled,
        ssh_authorized_keys: String(sshDraftKeys || ''),
      });
      await refreshSettings().catch(() => {});
      syncDrafts(dev, true);
      sshError = null;
      toast(dev.ssh?.active ? 'Key-only SSH server enabled.' : 'SSH settings saved (SSH server stopped).', { level: 'ok' });
    } catch (err) {
      const fields = err && err.fields;
      sshError = (fields && (fields['developer.ssh_enabled'] || fields['developer.ssh_authorized_keys'])) || friendlyMessage(err);
    } finally {
      busy = false;
      paint();
    }
  }

  async function saveQemu(andRestart = false) {
    const parsed = tokenizeArgs(qemuDraftArgs);
    if (parsed.error) {
      qemuError = parsed.error;
      paint();
      return;
    }
    qemuError = null;
    busy = true;
    paint();
    try {
      dev = await updateDev({
        enabled: true,
        qemu_extra_args: String(qemuDraftArgs || '').trim(),
      });
      await refreshSettings().catch(() => {});
      await refreshStatus().catch(() => {});
      syncDrafts(dev, true);
      if (andRestart) {
        toast('Custom QEMU arguments saved. Restarting Mac OS…', { level: 'ok' });
        await lifecycle('restart');
      } else {
        toast(dev.qemu?.pending_restart ? 'Custom QEMU arguments saved. They take effect when Mac OS restarts.' : 'Custom QEMU arguments saved.', { level: 'ok' });
      }
    } catch (err) {
      const fields = err && err.fields;
      qemuError = (fields && fields['developer.qemu_extra_args']) || friendlyMessage(err);
    } finally {
      busy = false;
      paint();
    }
  }

  async function onReset() {
    busy = true;
    paint();
    try {
      try {
        dev = await post('/api/v1/developer/reset', {});
      } catch (err) {
        if (isUnsupportedEndpoint(err)) {
          dev = await applySettingsFallback({
            enabled: false,
            ssh_enabled: false,
            ssh_authorized_keys: '',
            qemu_extra_args: '',
          });
        } else {
          throw err;
        }
      }
      await refreshSettings().catch(() => {});
      sshError = null;
      qemuError = null;
      syncDrafts(dev, true);
      toast('Developer access turned off and keys cleared.', { level: 'ok' });
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      busy = false;
      paint();
    }
  }

  function renderDisabled() {
    return win(
      { title: 'Developer Tools Are Off', icon: 'diagnostics' },
      h('p', null, 'Developer Tools are hidden from normal RetroBoot menus and turned off by default so the Classic Mac experience stays clean.'),
      h('p', { class: 'muted' }, 'Turn them on to configure key-only SSH access or custom QEMU arguments for debugging and development.'),
      h('div', { class: 'row-actions' }, button('Enable Developer Tools…', { variant: 'default', icon: 'power', disabled: busy, focusKey: 'dev-enable', onClick: onEnableClick })),
    );
  }

  function renderEnabled() {
    const s = store.status;
    const g = (s && s.guest) || {};
    const a = lifecycleAvailability(s);
    const hn = (s && s.host && s.host.hostname) || (store.session && store.session.hostname) || 'retroboot';
    const sshInfo = dev.ssh || {};
    const qemuInfo = dev.qemu || {};
    const sshCmd = `ssh root@${hn}.local`;
    const tokPreview = tokenizeArgs(qemuDraftArgs);
    const keyCount = countKeys(sshDraftKeys);
    const appliedExtra = dev.applied ? dev.applied['developer.qemu_extra_args'] : '';

    const sshBody = [
      h(
        'p',
        { class: 'state-line' },
        led(sshInfo.active ? 'ok' : 'off'),
        h('strong', null, sshInfo.active ? 'SSH server running on port 22 (key-only)' : 'SSH server stopped'),
        badge(sshInfo.unit || 'retroboot-dev-ssh.service', 'quiet'),
      ),
      sshInfo.active
        ? h(
            'div',
            { class: 'row-actions' },
            h('code', null, sshCmd),
            copyButton(sshCmd, 'Copy SSH Command', { what: 'SSH command' }),
          )
        : null,
      sshInfo.host_key_fingerprint ? h('p', { class: 'muted small' }, 'Host key: ', h('code', null, sshInfo.host_key_fingerprint)) : null,
      notice({
        level: 'info',
        title: 'Key-only authentication',
        message: 'Password and keyboard-interactive logins are permanently disabled. At least one valid OpenSSH public key is required.',
      }),
      h(
        'div',
        { class: 'setting' },
        h(
          'label',
          { class: 'check setting-check', for: sshCheckId },
          h('input', {
            type: 'checkbox',
            id: sshCheckId,
            checked: !!sshDraftEnabled,
            disabled: busy,
            onchange: (e) => {
              sshDraftEnabled = e.target.checked;
              sshError = null;
              paint();
            },
          }),
          h('span', { class: 'setting-label' }, 'Enable key-only SSH server'),
        ),
      ),
      h(
        'div',
        { class: 'setting' },
        h('label', { class: 'setting-label', for: sshKeysId }, 'Authorized SSH public keys'),
        h(
          'div',
          { class: 'text-wrap' },
          h('textarea', {
            id: sshKeysId,
            rows: 5,
            disabled: busy,
            spellcheck: 'false',
            autocomplete: 'off',
            placeholder: 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA... user@host',
            value: sshDraftKeys,
            oninput: (e) => {
              sshDraftKeys = e.target.value;
              sshError = null;
            },
          }),
        ),
        h('p', { class: 'setting-help' }, 'Accepted types: ssh-ed25519, ssh-rsa, ecdsa-sha2-*, sk-ssh-ed25519@openssh.com (one per line).'),
      ),
      sshError ? notice({ level: 'error', title: 'Invalid SSH configuration', message: sshError }) : null,
      h(
        'div',
        { class: 'row-actions' },
        button('Save SSH Settings', { variant: 'default', icon: 'ok', disabled: busy, busy, focusKey: 'dev-save-ssh', onClick: saveSsh }),
      ),
    ].filter(Boolean);

    const qemuBody = [
      h('p', { class: 'win-intro' }, 'Extra command-line arguments appended to QEMU when Mac OS launches. Leave blank for standard launch arguments.'),
      h(
        'div',
        { class: 'setting' },
        h('div', { class: 'setting-head' }, h('label', { class: 'setting-label', for: qemuInputId }, 'Extra QEMU arguments'), qemuInfo.pending_restart ? badge('Pending Mac OS restart', 'pending') : null),
        h(
          'div',
          { class: 'text-wrap' },
          h('input', {
            type: 'text',
            id: qemuInputId,
            disabled: busy,
            spellcheck: 'false',
            autocomplete: 'off',
            placeholder: '-d guest_errors -S',
            value: qemuDraftArgs,
            oninput: (e) => {
              qemuDraftArgs = e.target.value;
              qemuError = null;
              paint();
            },
          }),
        ),
        h('p', { class: 'setting-help' }, 'Parsed with shell-style quoting (shlex). NUL bytes and control characters are rejected.'),
      ),
      !tokPreview.error && tokPreview.tokens.length
        ? h('p', { class: 'muted small' }, 'Parsed tokens: ', h('code', null, JSON.stringify(tokPreview.tokens)))
        : !tokPreview.error
          ? h('p', { class: 'muted small' }, 'No extra tokens configured (normal launch arguments are unchanged).')
          : null,
      qemuError ? notice({ level: 'error', title: 'Invalid QEMU arguments', message: qemuError }) : null,
      h(
        'div',
        { class: 'row-actions' },
        button('Save QEMU Arguments', { variant: 'default', icon: 'ok', disabled: busy, busy, focusKey: 'dev-save-qemu', onClick: () => saveQemu(false) }),
        g.state && g.state !== 'stopped' && g.state !== 'failed'
          ? button('Save & Restart Mac OS', { icon: 'restart', disabled: busy || !a.canRestart, focusKey: 'dev-save-restart', onClick: () => saveQemu(true) })
          : null,
      ),
    ].filter(Boolean);

    const resetBody = [
      kv([
        ['Developer mode', dev.enabled ? 'Enabled' : 'Off'],
        ['SSH service', sshInfo.active ? 'Running (key-only)' : 'Stopped'],
        ['Authorized keys', keyCount ? plural(keyCount, 'key') : 'None'],
        ['QEMU extra args', appliedExtra ? h('code', null, appliedExtra) : 'None'],
      ]),
      h('p', { class: 'muted small' }, 'Immediately disables Developer Tools, stops the SSH server, deletes all stored SSH public keys, and clears custom QEMU arguments.'),
      h(
        'div',
        { class: 'row-actions' },
        button('Turn Off Developer Access & Clear Keys', { variant: 'danger', icon: 'stop', disabled: busy, busy, focusKey: 'dev-reset', onClick: onReset }),
      ),
    ];

    return h(
      'div',
      { class: 'two-col' },
      h('div', { class: 'col' }, win({ title: 'SSH Server Access', icon: 'network' }, ...sshBody)),
      h(
        'div',
        { class: 'col' },
        win({ title: 'Custom QEMU Arguments', icon: 'machine' }, ...qemuBody),
        win({ title: 'Developer Access & Reset', icon: 'recovery', className: 'win-danger' }, ...resetBody),
      ),
    );
  }

  function paint() {
    if (loadError && !dev) {
      swap(rootEl, notice({ level: 'error', title: 'Could not load Developer Tools', message: friendlyMessage(loadError), actions: [button('Try Again', { icon: 'refresh', onClick: () => load(true) })] }));
      return;
    }
    if (!dev) {
      swap(rootEl, loading());
      return;
    }
    swap(rootEl, dev.enabled ? renderEnabled() : renderDisabled());
  }

  const el = h(
    'div',
    { class: 'page' },
    pageHeader('diagnostics', 'Developer Tools', 'Key-only Linux SSH access and custom QEMU launch arguments for debugging and development.'),
    rootEl,
  );
  paint();
  load(true);
  scope.add(subscribe('status', () => dev && paint()));
  scope.add(
    subscribe('settings', () => {
      if (dev && store.settings && store.settings.applied && !store.settings.applied['developer.enabled'] && dev.enabled) {
        load(true);
      }
    }),
  );
  return { el, destroy: () => scope.destroy() };
}
