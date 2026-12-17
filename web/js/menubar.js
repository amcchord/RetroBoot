// The Platinum menu bar: pull-down menus with the WAI-ARIA menubar keyboard model.
//
// menus: [{ id, title (string or node), label?, align?: 'right', items: () => [item] }]
// item: { label, icon?, onSelect?, href?, disabled?, checked?, key? } or 'separator'.
// Items are rebuilt each time a menu opens, so they always reflect current state.

import { h } from './util.js';
import { pixelIcon } from './icons.js';
import { led } from './ui.js';

export function menubar(menus, { right = [] } = {}) {
  const bar = h('nav', { class: 'menubar', role: 'menubar', 'aria-label': 'Menu bar' });
  const rightBox = h('div', { class: 'mb-right' });
  const entries = [];
  let open = null;

  function close({ focusTitle = false } = {}) {
    if (!open) return;
    const e = open;
    open = null;
    e.title.setAttribute('aria-expanded', 'false');
    e.panel.hidden = true;
    e.panel.replaceChildren();
    if (focusTitle) e.title.focus();
  }

  function itemsOf(e) {
    return [...e.panel.querySelectorAll('[role^="menuitem"]:not([aria-disabled="true"])')];
  }

  function openMenu(e, { focus = null } = {}) {
    if (open && open !== e) close();
    open = e;
    e.title.setAttribute('aria-expanded', 'true');
    e.panel.replaceChildren(...build(e));
    e.panel.hidden = false;
    const items = itemsOf(e);
    if (focus === 'first' && items[0]) items[0].focus();
    if (focus === 'last' && items.length) items[items.length - 1].focus();
  }

  function build(e) {
    return e.def.items().map((it) => {
      if (it === 'separator') return h('hr', { role: 'separator' });
      const role = it.checked != null ? 'menuitemradio' : 'menuitem';
      const attrs = {
        role,
        tabindex: '-1',
        'aria-disabled': it.disabled ? 'true' : null,
        'aria-checked': it.checked != null ? String(!!it.checked) : null,
        onclick: (ev) => {
          if (it.disabled) {
            ev.preventDefault();
            return;
          }
          close();
          if (it.onSelect) {
            ev.preventDefault();
            it.onSelect();
          }
        },
      };
      const content = [it.icon ? h('span', { class: 'mi-icon', html: pixelIcon(it.icon, 16) }) : null, h('span', null, it.label), it.key ? h('span', { class: 'menu-key' }, it.key) : null];
      return it.href && !it.disabled ? h('a', { ...attrs, href: it.href }, ...content) : h('button', { ...attrs, type: 'button' }, ...content);
    });
  }

  menus.forEach((def, index) => {
    const panelId = `menu-${def.id}`;
    const title = h(
      'button',
      {
        type: 'button',
        class: ['mb-title', def.className],
        role: 'menuitem',
        'aria-haspopup': 'menu',
        'aria-expanded': 'false',
        'aria-controls': panelId,
        'aria-label': def.label || null,
        tabindex: index === 0 ? '0' : '-1',
      },
      def.title,
    );
    const panel = h('div', { class: 'menu', id: panelId, role: 'menu', 'aria-label': def.label || (typeof def.title === 'string' ? def.title : null), hidden: true });
    const wrap = h('div', { class: 'mb-menu', role: 'none' }, title, panel);
    const e = { def, title, panel, wrap };
    entries.push(e);
    (def.align === 'right' ? rightBox : bar).append(wrap);
    if (def.align === 'right' && !rightBox.isConnected) bar.append(rightBox);

    title.addEventListener('mousedown', (ev) => {
      ev.preventDefault();
      if (open === e) close();
      else openMenu(e);
      title.focus();
    });
    title.addEventListener('click', (ev) => {
      // Keyboard activation (Enter/Space) fires click without mousedown.
      if (ev.detail === 0) {
        if (open === e) close();
        else openMenu(e, { focus: 'first' });
      }
    });
    title.addEventListener('mouseenter', () => {
      if (open && open !== e) openMenu(e);
    });
    title.addEventListener('keydown', (ev) => {
      const i = entries.indexOf(e);
      if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') {
        ev.preventDefault();
        const next = entries[(i + (ev.key === 'ArrowRight' ? 1 : entries.length - 1)) % entries.length];
        roving(next);
        if (open) openMenu(next);
      } else if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        openMenu(e, { focus: 'first' });
      } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        openMenu(e, { focus: 'last' });
      } else if (ev.key === 'Escape') {
        close();
      }
    });
    panel.addEventListener('keydown', (ev) => {
      const items = itemsOf(e);
      const k = items.indexOf(document.activeElement);
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        if (!items.length) return;
        const n = ev.key === 'ArrowDown' ? (k + 1) % items.length : (k - 1 + items.length) % items.length;
        items[n].focus();
      } else if (ev.key === 'Home' || ev.key === 'End') {
        ev.preventDefault();
        (ev.key === 'Home' ? items[0] : items[items.length - 1])?.focus();
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        close({ focusTitle: true });
      } else if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') {
        ev.preventDefault();
        const i = entries.indexOf(e);
        const next = entries[(i + (ev.key === 'ArrowRight' ? 1 : entries.length - 1)) % entries.length];
        roving(next);
        openMenu(next, { focus: 'first' });
      } else if (ev.key === 'Tab') {
        close();
      }
    });
    panel.addEventListener('mouseover', (ev) => {
      const item = ev.target.closest('[role^="menuitem"]');
      if (item && item.getAttribute('aria-disabled') !== 'true') item.focus({ preventScroll: true });
    });
  });

  function roving(e) {
    for (const x of entries) x.title.tabIndex = x === e ? 0 : -1;
    e.title.focus();
  }

  for (const node of right) rightBox.append(node);
  if (!rightBox.isConnected) bar.append(rightBox);

  const onDoc = (ev) => {
    if (open && !open.wrap.contains(ev.target)) close();
  };
  document.addEventListener('mousedown', onDoc);
  bar.destroy = () => document.removeEventListener('mousedown', onDoc);
  bar.close = close;
  return bar;
}

/**
 * Classic Windows 98 taskbar with Start button, interactive Start Menu,
 * Quick Launch bar, active window task button, and sunken System Tray.
 */
export function win98Taskbar({
  pages,
  visibleNavItems,
  currentPage,
  getViewItems,
  getVersion,
  getGuestItems,
  getHostItems,
  onAbout,
  onSendCad,
  canSendCad,
  onCollectEvidence,
} = {}) {
  const startIcon = h('span', { class: 'win98-start-icon', html: pixelIcon('win98_start', 16) });
  const startBtn = h(
    'button',
    {
      type: 'button',
      class: 'win98-start-btn',
      'aria-expanded': 'false',
      'aria-haspopup': 'menu',
      'aria-controls': 'win98-start-menu',
    },
    startIcon,
    h('span', {}, 'Start'),
  );

  const ql = h(
    'div',
    { class: 'win98-quicklaunch', role: 'toolbar', 'aria-label': 'Quick Launch' },
    ...[
      ['overview', 'overview', 'Overview'],
      ['screen', 'screen', 'Live Screen'],
      ['files', 'files', 'Files'],
      ['storage', 'storage', 'Storage'],
    ].map(([id, icon, label]) =>
      h('a', {
        class: 'win98-ql-btn',
        href: `#/${id}`,
        title: label,
        'aria-label': label,
        html: pixelIcon(icon, 16),
      }),
    ),
  );

  const taskBtnIcon = h('span', { class: 'win98-taskbtn-icon', html: pixelIcon('overview', 16) });
  const taskBtnLabel = h('span', {}, 'Overview');
  const taskBtn = h('a', { class: 'win98-taskbtn is-active', href: '#/overview' }, taskBtnIcon, taskBtnLabel);
  const taskList = h('div', { class: 'win98-tasklist' }, taskBtn);

  let statusLed = led('off');
  const statusText = h('span', {}, '…');
  const trayStatus = h(
    'a',
    { class: 'win98-tray-status', href: '#/overview', title: 'System status' },
    statusLed,
    statusText,
  );
  const trayNet = h('a', {
    class: 'win98-tray-icon',
    href: '#/network',
    title: 'Network',
    'aria-label': 'Network settings',
    html: pixelIcon('network', 16),
  });
  const traySound = h('a', {
    class: 'win98-tray-icon',
    href: '#/sound',
    title: 'Volume & Sound',
    'aria-label': 'Sound settings',
    html: pixelIcon('sound', 16),
  });
  const trayClock = h('span', { class: 'win98-tray-clock', 'aria-label': 'Current time' }, '');
  const updateClock = () => {
    try {
      trayClock.textContent = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    } catch {
      trayClock.textContent = '';
    }
  };
  updateClock();
  const clockTimer = setInterval(updateClock, 30000);

  const tray = h('div', { class: 'win98-tray' }, trayStatus, trayNet, traySound, trayClock);

  const startItemsBox = h('div', { class: 'win98-start-items' });
  const startMenu = h(
    'div',
    { id: 'win98-start-menu', class: 'win98-start-menu', role: 'menu', hidden: true },
    h(
      'div',
      { class: 'win98-start-banner', 'aria-hidden': 'true' },
      h('span', { class: 'win98-start-banner-text' }, 'RetroBoot ', h('span', { class: 'win98-start-banner-ver' }, '')),
    ),
    startItemsBox,
  );

  const bar = h(
    'nav',
    { class: 'win98-taskbar', role: 'navigation', 'aria-label': 'Taskbar' },
    startBtn,
    h('span', { class: 'win98-taskbar-sep', 'aria-hidden': 'true' }),
    h('span', { class: 'win98-taskbar-grip', 'aria-hidden': 'true' }),
    ql,
    h('span', { class: 'win98-taskbar-sep', 'aria-hidden': 'true' }),
    h('span', { class: 'win98-taskbar-grip', 'aria-hidden': 'true' }),
    taskList,
    tray,
    startMenu,
  );

  let isOpen = false;
  let openSub = null;

  function closeMenu({ focusStart = false } = {}) {
    if (!isOpen) return;
    isOpen = false;
    openSub = null;
    startMenu.hidden = true;
    startBtn.setAttribute('aria-expanded', 'false');
    startItemsBox.replaceChildren();
    if (focusStart) startBtn.focus();
  }

  function closeSub() {
    if (!openSub) return;
    openSub.classList.remove('is-open');
    openSub.firstElementChild.setAttribute('aria-expanded', 'false');
    openSub = null;
  }

  function buildItem(item, topLevel = false) {
    if (item === 'separator') {
      return h('div', { class: 'win98-start-sep', role: 'separator' });
    }
    if (item.children) {
      const subWrap = h('div', { class: 'win98-start-subwrap' });
      const trigger = h(
        'button',
        {
          type: 'button',
          class: 'win98-start-item',
          role: 'menuitem',
          'aria-haspopup': 'menu',
          'aria-expanded': 'false',
        },
        item.icon ? h('span', { html: pixelIcon(item.icon, topLevel ? 32 : 16) }) : null,
        h('span', {}, item.label),
        h('span', { class: 'win98-start-arrow', 'aria-hidden': 'true' }),
      );
      const subMenu = h(
        'div',
        { class: 'win98-start-submenu', role: 'menu' },
        ...item.children.map((c) => buildItem(c)),
      );
      const openThisSub = () => {
        if (openSub === subWrap) return;
        closeSub();
        openSub = subWrap;
        subWrap.classList.add('is-open');
        trigger.setAttribute('aria-expanded', 'true');
        // A tall flyout must clear both the bottom of the screen and the taskbar.
        if (getComputedStyle(subMenu).position === 'absolute') {
          subMenu.style.top = '-2px';
          const overflow = subMenu.getBoundingClientRect().bottom - bar.getBoundingClientRect().top;
          if (overflow > 0) subMenu.style.top = `-${Math.ceil(overflow) + 2}px`;
        }
      };
      subWrap.addEventListener('pointerenter', (ev) => {
        if (ev.pointerType === 'mouse') openThisSub();
      });
      trigger.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openThisSub();
        if (ev.detail === 0) subMenu.querySelector('[role="menuitem"]:not(:disabled)')?.focus();
      });
      subWrap.append(trigger, subMenu);
      return subWrap;
    }

    const dis = !!item.disabled;
    const tag = item.href && !dis ? 'a' : 'button';
    const attrs = {
      class: 'win98-start-item',
      role: 'menuitem',
      'aria-disabled': dis ? 'true' : null,
    };
    if (tag === 'a') {
      attrs.href = item.href;
    } else {
      attrs.type = 'button';
      attrs.disabled = dis;
    }
    const check = item.checked !== undefined
      ? h('span', { class: 'win98-start-check', 'aria-hidden': 'true' }, item.checked ? '✓' : '')
      : null;
    const iconEl = item.icon ? h('span', { html: pixelIcon(item.icon, topLevel ? 32 : 16) }) : null;
    const el = h(tag, attrs, check, iconEl, h('span', {}, item.label));
    if (topLevel) el.addEventListener('pointerenter', closeSub);
    el.addEventListener('click', (ev) => {
      if (dis) {
        ev.preventDefault();
        return;
      }
      closeMenu();
      item.onSelect?.();
    });
    return el;
  }

  function populateStartMenu() {
    const navItems = visibleNavItems ? visibleNavItems() : [];
    const byId = new Map(navItems.map((it) => [it.id, it]));
    const pickNav = (ids) => ids
      .filter((id) => byId.has(id))
      .map((id) => ({
        label: byId.get(id).label,
        icon: pages?.[id]?.meta?.icon || id,
        href: `#/${id}`,
      }));

    const programLinks = pickNav(['overview', 'screen', 'storage', 'files']);
    const settingsLinks = pickNav(['machine', 'display', 'sound', 'network', 'printers', 'devices']);
    const toolLinks = pickNav(['diagnostics', 'recovery', 'update', 'developer']);
    const viewChildren = (getViewItems ? getViewItems() : []).map((it) => (
      it === 'separator' ? 'separator' : { ...it }
    ));

    const guestItems = getGuestItems ? getGuestItems() : [];
    const hostItems = getHostItems ? getHostItems() : [];

    const items = [];
    if (programLinks.length) items.push({ label: 'Programs', icon: 'files', children: programLinks });
    if (settingsLinks.length) items.push({ label: 'Settings', icon: 'machine', children: settingsLinks });
    if (toolLinks.length) items.push({ label: 'System Tools', icon: 'diagnostics', children: toolLinks });
    if (viewChildren.length) items.push({ label: 'View', icon: 'display', children: viewChildren });
    if (hostItems.length) items.push({ label: 'Host Power', icon: 'power', children: hostItems });
    items.push('separator');
    if (onSendCad) items.push({ label: 'Send Ctrl+Alt+Delete…', icon: 'recovery', onSelect: onSendCad, disabled: canSendCad ? !canSendCad() : false });
    if (onCollectEvidence) items.push({ label: 'Collect Evidence', icon: 'diagnostics', onSelect: onCollectEvidence });
    if (onAbout) items.push({ label: 'About RetroBoot…', icon: 'winpc', onSelect: onAbout });
    if (guestItems.length) {
      items.push('separator');
      for (const gi of guestItems) items.push(gi);
    }

    startMenu.querySelector('.win98-start-banner-ver').textContent = getVersion?.() || '';
    startItemsBox.replaceChildren(...items.map((it) => buildItem(it, true)));
  }

  function menuChoices(menu) {
    return [...menu.querySelectorAll('[role="menuitem"]:not(:disabled)')]
      .filter((el) => el.closest('[role="menu"]') === menu);
  }

  function openMenu(direction = 0) {
    if (!isOpen) {
      populateStartMenu();
      isOpen = true;
      startMenu.hidden = false;
      startBtn.setAttribute('aria-expanded', 'true');
      startItemsBox.scrollTop = 0;
    }
    if (direction) menuChoices(startMenu).at(direction < 0 ? -1 : 0)?.focus();
  }

  startBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    if (isOpen) closeMenu({ focusStart: true });
    else openMenu(ev.detail === 0 ? 1 : 0);
  });

  bar.addEventListener('keydown', (ev) => {
    if (ev.target === startBtn && ['ArrowUp', 'ArrowDown'].includes(ev.key)) {
      ev.preventDefault();
      openMenu(ev.key === 'ArrowUp' ? -1 : 1);
      return;
    }
    if (!isOpen) return;
    if (ev.key === 'Tab') {
      closeMenu({ focusStart: true });
      return;
    }
    const menu = ev.target.closest('[role="menu"]');
    if (ev.key === 'Escape' || ev.key === 'ArrowLeft') {
      ev.preventDefault();
      if (menu && menu !== startMenu && openSub) {
        openSub.firstElementChild.focus();
        closeSub();
      } else if (ev.key === 'Escape') closeMenu({ focusStart: true });
      return;
    }
    if (!menu) return;
    if (ev.key === 'ArrowRight' && ev.target.hasAttribute('aria-haspopup')) {
      ev.preventDefault();
      ev.target.click();
    } else if (['Home', 'End', 'ArrowUp', 'ArrowDown'].includes(ev.key)) {
      ev.preventDefault();
      if (menu === startMenu) closeSub();
      const choices = menuChoices(menu);
      const index = choices.indexOf(ev.target) + (ev.key === 'ArrowUp' ? -1 : 1);
      choices[ev.key === 'Home' ? 0 : ev.key === 'End' ? choices.length - 1
        : (index + choices.length) % choices.length]?.focus();
    }
  });

  const onDoc = (ev) => {
    if (isOpen && !startMenu.contains(ev.target) && !startBtn.contains(ev.target)) closeMenu();
  };
  document.addEventListener('mousedown', onDoc);

  bar.setPage = (title, icon) => {
    closeMenu();
    const id = (currentPage && currentPage()) || 'overview';
    taskBtn.href = `#/${id}`;
    taskBtnIcon.innerHTML = pixelIcon(icon || 'overview', 16);
    taskBtnLabel.textContent = title || 'Overview';
    startIcon.innerHTML = pixelIcon('win98_start', 16);
    trayNet.innerHTML = pixelIcon('network', 16);
    traySound.innerHTML = pixelIcon('sound', 16);
  };

  bar.setStatus = ({ os, word, tone, reachable }) => {
    const nextLed = led(tone || 'off');
    statusLed.replaceWith(nextLed);
    statusLed = nextLed;
    statusText.textContent = word || '…';
    trayStatus.title = `${os} status`;
    trayStatus.setAttribute('aria-label', reachable ? `${os}: ${word}` : 'Not connected to RetroBoot');
  };

  bar.refreshIcons = () => {
    for (const btn of ql.querySelectorAll('.win98-ql-btn')) {
      const id = btn.getAttribute('href')?.replace('#/', '') || 'overview';
      btn.innerHTML = pixelIcon(id, 16);
    }
    startIcon.innerHTML = pixelIcon('win98_start', 16);
    trayNet.innerHTML = pixelIcon('network', 16);
    traySound.innerHTML = pixelIcon('sound', 16);
  };

  bar.close = closeMenu;
  bar.destroy = () => {
    document.removeEventListener('mousedown', onDoc);
    clearInterval(clockTimer);
  };
  return bar;
}
