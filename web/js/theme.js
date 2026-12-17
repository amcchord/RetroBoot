// UI theme state and OS-aware copy helpers: Apple Platinum ('platinum') vs Windows 98 ('win98').
// Kept decoupled from store.js so icons, ui, actions, and pages can import it without circular deps.

export const THEME_PLATINUM = 'platinum';
export const THEME_WIN98 = 'win98';

const root = document.documentElement;
let current = root.classList.contains('win98') ? THEME_WIN98 : THEME_PLATINUM;
let guestOS = '';
const listeners = new Set();

export function getTheme() {
  return current;
}

export function isWinTheme() {
  return current === THEME_WIN98;
}

/** Subscribe to theme changes ('win98' | 'platinum'). Returns unsubscribe function. */
export function onThemeChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Apply 'win98' or 'platinum' onto <html> and update <meta name="theme-color">. */
export function applyTheme(next) {
  const normalized = next === THEME_WIN98 ? THEME_WIN98 : THEME_PLATINUM;
  const changed = normalized !== current;
  current = normalized;
  if (normalized === THEME_WIN98) {
    root.classList.remove('pt');
    root.classList.add('win98');
    void loadWin98Bundle();
  } else {
    root.classList.remove('win98');
    root.classList.add('pt');
  }
  root.dataset.uiTheme = normalized;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', normalized === THEME_WIN98 ? '#008080' : '#ececec');
  if (changed) {
    for (const fn of [...listeners]) {
      try {
        fn(normalized);
      } catch {
        /* listener errors must not break theme switching */
      }
    }
  }
  return changed;
}

/** Update theme from GET /api/v1/session payload (used on Pairing and bootstrap). */
export function syncThemeFromSession(session) {
  if (!session || typeof session !== 'object') return false;
  if (session.ui_theme === THEME_WIN98 || session.ui_theme === THEME_PLATINUM) {
    return applyTheme(session.ui_theme);
  }
  return false;
}

/** Update theme from GET /api/v1/status payload (updates live when switching Startup Disk). */
export function syncThemeFromStatus(status) {
  if (!status || typeof status !== 'object') return false;
  guestOS = status.guest?.guest_os || '';
  if (status.ui_theme === THEME_WIN98 || status.ui_theme === THEME_PLATINUM) {
    return applyTheme(status.ui_theme);
  }
  if (status.startup_style === 'winpc' || (status.guest && status.guest.family === 'winpc')) {
    return applyTheme(THEME_WIN98);
  }
  if (status.startup_style) {
    return applyTheme(THEME_PLATINUM);
  }
  return false;
}

/** Dynamic OS copy helper for Windows vs Mac OS. */
export function osName() {
  return isWinTheme() ? 'Windows' : 'Mac OS';
}

export function osMenuPhrase() {
  if (guestOS === 'win311') return 'File → Exit Windows in Program Manager';
  if (guestOS.startsWith('macosx-')) return 'Shut Down from the Apple menu';
  return isWinTheme() ? 'Shut Down from the Start menu' : 'Shut Down from the Special menu';
}

export function osRestartMenuPhrase() {
  if (guestOS === 'win311') return 'File → Exit Windows in Program Manager';
  if (guestOS.startsWith('macosx-')) return 'Restart from the Apple menu';
  return isWinTheme() ? 'Restart from the Start menu' : 'Restart from the Special menu';
}

export function isWinFamily(family) {
  return family === 'winpc' || family === 'windowsPC' || family === 'win311' || family === 'win95' || family === 'win98';
}

// ---- Optional /assets/win98/ extracted Win98 icon bundle --------------------

const WIN98_BASE = '/assets/win98/';
export const win98Bundle = { ready: false, loading: false, promise: null, version: '', icons: {} };
const bundleListeners = new Set();
export const onWin98Bundle = (fn) => (bundleListeners.add(fn), () => bundleListeners.delete(fn));

const WIN98_ICON_MAP = {
  win98_start: 'win98_start',
  start: 'win98_start',
  menu: 'win98_start',
  winpc: 'winpc',
  overview: 'winpc',
  mac: 'winpc',
  machine: 'machine',
  startup: 'machine',
  display: 'display',
  screen: 'screen',
  monitor_page: 'monitor-page',
  'monitor-page': 'monitor-page',
  sound: 'sound',
  sound_page: 'sound-page',
  'sound-page': 'sound-page',
  speaker_low: 'speaker-low',
  speaker_high: 'speaker-high',
  speaker_mute: 'speaker-mute',
  sun_low: 'sun-low',
  sun_high: 'sun-high',
  storage: 'storage',
  disk: 'disk',
  cd: 'cd',
  floppy: 'floppy',
  folder: 'folder',
  files: 'files',
  network: 'network',
  ethernet: 'ethernet',
  wifi: 'wifi',
  web: 'web',
  printer: 'printer',
  diagnostics: 'diagnostics',
  profiler: 'diagnostics',
  developer: 'developer',
  recovery: 'recovery',
  wrench: 'wrench',
  general: 'general',
  update: 'update',
  devices: 'devices',
  keyboard: 'keyboard',
  bluetooth: 'bluetooth',
  caution: 'caution',
  alert: 'caution',
  stop: 'stop',
  note: 'note',
  info: 'info',
  pippin: 'pippin',
  powermac_g5: 'powermac_g5',
  document: 'document',
  text: 'text',
  picture: 'picture',
  movie: 'movie',
  sound_file: 'sound-file',
  'sound-file': 'sound-file',
  archive: 'archive',
  application: 'application',
  trash: 'trash',
  usb: 'usb',
  battery: 'battery',
  datetime: 'datetime',
  clock: 'datetime',
  lock: 'lock',
  search: 'search',
  memory: 'memory',
  chip: 'memory',
  gamepad: 'gamepad',
  box: 'box',
  power: 'power',
  restart: 'restart',
  refresh: 'refresh',
  play: 'play',
  pause: 'pause',
  plus: 'plus',
  upload: 'upload',
  download: 'download',
  copy: 'copy',
  close: 'close',
  check: 'check',
  signout: 'signout',
  camera: 'camera',
  appearance: 'appearance',
};

export function win98BundleIcon(name, size = 32) {
  if (!win98Bundle.ready) return null;
  const key = WIN98_ICON_MAP[name] || name;
  const files = win98Bundle.icons[key] || (key === 'winpc' ? win98Bundle.icons.overview : null);
  if (!files) return null;
  const want = size <= 20 ? '16' : (size >= 56 && files['64']) ? '64' : (size >= 38 && files['40']) ? '40' : '32';
  const rel = files[want] || files['32'] || files['16'] || files['64'] || files['40'];
  if (!rel) return null;
  const px = size <= 20 ? 16 : size >= 64 ? 64 : size >= 48 ? 48 : size >= 40 ? 40 : 32;
  return { src: `${WIN98_BASE}${rel}?v=${encodeURIComponent(win98Bundle.version)}`, px };
}

export async function loadWin98Bundle() {
  if (win98Bundle.ready) return true;
  if (win98Bundle.promise) return win98Bundle.promise;
  win98Bundle.loading = true;
  win98Bundle.promise = (async () => {
    try {
      const r = await fetch(`${WIN98_BASE}manifest.json`, { credentials: 'same-origin', cache: 'no-cache' });
      if (!r.ok) return false;
      const manifest = await r.json();
      if (!manifest || (manifest.format != null && manifest.format !== 1)) return false;
      win98Bundle.version = String(manifest.created || manifest.generator || '1');
      win98Bundle.icons = manifest.icons || {};
      win98Bundle.ready = Object.keys(win98Bundle.icons).length > 0;
      if (win98Bundle.ready) {
        for (const fn of [...bundleListeners]) {
          try {
            fn(win98Bundle);
          } catch {
            /* ignore listener error */
          }
        }
      }
      return win98Bundle.ready;
    } catch {
      return false;
    } finally {
      win98Bundle.loading = false;
    }
  })();
  return win98Bundle.promise;
}

