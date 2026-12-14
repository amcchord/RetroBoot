import { post, friendlyMessage } from '../api.js';
import { h, Scope } from '../util.js';
import { pageHeader, notice, button, toast } from '../ui.js';
import { store, subscribe } from '../store.js';
import { settingsPanels, currentValue } from '../settings.js';
import { hw } from '../words.js';
import { osName, isWinTheme } from '../theme.js';

export const meta = { title: 'Sound', icon: 'sound' };

export function render() {
  const scope = new Scope();
  const capEl = h('div', { class: 'notices' });
  let testing = false;
  let testBtn = null;

  const audioPresent = () => {
    const caps = store.settings && store.settings.capabilities;
    if (!caps) return true;
    const outCap = caps.get('audio_output');
    if (outCap) return outCap.present !== false;
    const cap = caps.get('audio');
    return !cap || cap.present !== false;
  };

  const syncTestBtn = () => {
    if (!testBtn) return;
    testBtn.disabled = testing || !audioPresent();
    testBtn.querySelector('.btn-label').textContent = testing ? 'Playing…' : 'Test Sound';
  };

  async function testSound() {
    if (testing) return;
    testing = true;
    syncTestBtn();
    try {
      const output = currentValue('audio.output');
      const body = output ? { output } : {};
      const res = await post('/api/v1/audio/test', body);
      if (res && res.ok === false) {
        toast(res.error || 'Could not play test sound on RetroBoot.', { level: 'error' });
      } else {
        const where = res && res.device ? ` (${res.device})` : '';
        toast(`Played test sound on RetroBoot${where}.`, { level: 'ok', timeout: 3000 });
      }
    } catch (err) {
      toast(friendlyMessage(err), { level: 'error' });
    } finally {
      testing = false;
      syncTestBtn();
    }
  }

  const updateNote = h('p', { class: 'muted small', role: 'status' });
  const copy = button('Copy Sound Update to Z:', {
    className: 'btn-small',
    onClick: async () => {
      copy.disabled = true;
      try {
        const item = await post('/api/v1/share/lego-audio', {});
        updateNote.textContent = `In Windows, quit LEGO Island and open Z:\\${item.name}. Choose OK to install the update.`;
      } catch (err) {
        toast(friendlyMessage(err), { level: 'error' });
      } finally {
        copy.disabled = false;
      }
    },
  });
  const game = h('div', { class: 'notices' });

  const panels = scope.add(
    settingsPanels('sound', {
      extras: {
        Sound: () => {
          testBtn = button('Test Sound', { icon: 'play', className: 'btn-small', focusKey: 'sound-test', onClick: testSound });
          const row = h('div', { class: 'row-actions' }, testBtn, h('span', { class: 'muted small' }, `Plays ${isWinTheme() ? "a test tone" : "the selected startup chime"} through ${hw().sound}.`));
          syncTestBtn();
          return { el: row, update: syncTestBtn };
        },
      },
    }),
  );

  const el = h(
    'div',
    { class: 'page page-narrow' },
    pageHeader('sound', 'Sound', `${osName()} sound plays through ${hw().sound}.`),
    capEl,
    panels.el,
    game,
  );
  const update = () => {
    const m = store.settings;
    const cap = m && (m.capabilities.get('audio_output') || m.capabilities.get('audio'));
    game.replaceChildren();
    const active = m?.defs.get('machine.active')?.choices?.find((c) => c.value === m.applied['machine.active']);
    if (active?.guest_os === 'win98') {
      const sharing = m.applied['share.enabled'] !== false;
      game.append(notice({
        title: 'LEGO Island sound',
        message: sharing
          ? 'If audio skips or is silent in Windows 98 SE Deluxe, copy the update and run it in Windows. The installer backs up the original sound file.'
          : 'To install the sound update, enable the shared drive in Storage & Media and restart Windows.',
        actions: sharing ? [copy] : [],
      }));
      if (sharing) game.append(updateNote);
    }
    capEl.replaceChildren();
    if (cap && !cap.present) capEl.append(notice({ level: 'info', title: 'Sound is not available', message: cap.reason || 'This RetroBoot has no supported sound output.' }));
    syncTestBtn();
  };
  update();
  scope.add(subscribe('settings', update));
  return { el, destroy: () => scope.destroy() };
}
