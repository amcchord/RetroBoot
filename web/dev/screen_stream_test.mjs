#!/usr/bin/env node
// Test the Screen page's display handoff and sound controls without a browser.
//
//   node web/dev/screen_stream_test.mjs
//
// While the presenter holds its last good frame, hostd announces a picture-less surface
// ("switching", 0 x 0); then the complete new screen arrives as a new surface and one full
// frame.  The canvas must keep the old picture until that frame is decoded, then take the
// new size and the new picture in one step: never a cleared (black) or half-painted canvas,
// and never a resize without the picture that goes with it.

import { deflateSync } from 'node:zlib';

globalThis.document = { documentElement: { classList: { contains: () => false } }, addEventListener() {}, visibilityState: 'visible' };
globalThis.window = { addEventListener() {}, removeEventListener() {} };
globalThis.WebSocket = { OPEN: 1 };
globalThis.ImageData = class {
  constructor(data, w, h) {
    if (!(data instanceof Uint8ClampedArray) || data.length !== w * h * 4) throw new Error('Bad pixels');
    this.width = w;
    this.height = h;
    this.data = data;
  }
};

const { ScreenStream, WebAudioSink, parseAudioFrame } = await import('../js/kvm/stream.js');

let failures = 0;
function check(name, ok, detail = '') {
  if (!ok) failures++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${ok ? '' : ` ${detail}`}`);
}

// A canvas that records what the page would show: its size and every operation in order.
const ops = [];
let firstPixel;
const canvas = {
  _w: 640,
  _h: 480,
  get width() { return this._w; },
  set width(v) { this._w = v; ops.push(`width=${v}`); },
  get height() { return this._h; },
  set height(v) { this._h = v; ops.push(`height=${v}`); },
  getContext() {
    return {
      putImageData: (img, x, y) => {
        firstPixel = img.data.slice(0, 4);
        ops.push(`put ${img.width}x${img.height}@${x},${y}`);
      },
      drawImage: () => ops.push('drawImage'),
      fillRect: () => ops.push('fillRect'),
    };
  },
};
const resized = [];
const stream = new ScreenStream({ canvas, onResize: (s) => resized.push([s.w, s.h, canvas.width, canvas.height, ops.length]) });
const acks = [];
const ws = { readyState: 1, send: (m) => acks.push(JSON.parse(m).seq) };
stream.ws = ws;

const tile = (x, y, w, h, color) => {
  const raw = new Uint8Array(w * h * 4);
  new Uint32Array(raw.buffer).fill(color);
  return { x, y, w, h, enc: 1, data: new Uint8Array(deflateSync(raw)) };
};
const frame = (seq, gen, tiles) => ({ seq, gen, flags: 0, tiles });

// Before: the Finder at 640 x 480 (gen 1).
stream.applySurface({ gen: 1, w: 640, h: 480, view: 'guest', kind: 'guest' });
await stream.draw(frame(1, 1, [tile(0, 0, 640, 480, 0x5c5c99)]), ws);
check('the first picture is drawn at its size', canvas.width === 640 && ops.join() === 'put 640x480@0,0', ops.join());
check('BGRX converts to opaque RGBA in the decoded buffer', firstPixel.join() === '92,92,153,255');
ops.length = 0;

// Mac OS switches to 832 x 624: the presenter holds, hostd announces no picture.
stream.applySurface({ gen: 2, w: 0, h: 0, view: 'switching', kind: 'none' });
check('the held picture stays: no resize, nothing painted', canvas.width === 640 && canvas.height === 480 && !ops.length, ops.join());
// A late frame of the old picture is not drawn over the hold.
await stream.draw(frame(2, 1, [tile(0, 0, 8, 8, 0)]), ws);
check('a frame of an earlier picture is dropped', !ops.length, ops.join());

// The complete new screen: a new surface, then its full frame.
stream.applySurface({ gen: 3, w: 832, h: 624, view: 'guest', kind: 'guest' });
check('the size waits for the new picture', canvas.width === 640 && canvas.height === 480 && !ops.length, ops.join());
await stream.draw(frame(3, 3, [tile(0, 0, 832, 312, 0x5c5c99), tile(0, 312, 832, 312, 0x6a6aa8)]), ws);
check('resize and picture in one step', ops.join() === 'width=832,height=624,put 832x312@0,0,put 832x312@0,312', ops.join());
check('the page lays out at the new size before the picture is painted',
  resized.length === 1 && resized[0].join() === '832,624,832,624,2', JSON.stringify(resized));
ops.length = 0;

// Later frames of the same picture: no resize.
await stream.draw(frame(4, 3, [tile(16, 16, 16, 16, 0)]), ws);
check('a damage frame paints only its tile', ops.join() === 'put 16x16@16,16', ops.join());
ops.length = 0;

// A new picture of the same size (another source): drawn without a resize.
stream.applySurface({ gen: 4, w: 832, h: 624, view: 'panel', kind: 'frame' });
await stream.draw(frame(5, 4, [tile(0, 0, 832, 624, 0xdddddd)]), ws);
check('the same size is not reset', ops.join() === 'put 832x624@0,0' && resized.length === 1, ops.join());

check('every frame is acknowledged, drawn or not', acks.join() === '1,2,3,4,5', acks.join());

ops.length = 0;
stream.applySurface({ gen: 5, w: 640, h: 480, view: 'guest', kind: 'guest' });
const late = stream.draw(frame(6, 5, [tile(0, 0, 640, 480, 0)]), ws);
stream.ws = { readyState: 1, send: () => ops.push('wrong socket') };
await late;
check('a disconnect during decode discards the previous connection’s picture',
  !ops.length && canvas.width === 832 && acks.length === 5, ops.join());
stream.ws = ws;
ops.length = 0;
const short = { ...tile(0, 240, 640, 1, 0), h: 240 };
await stream.draw(frame(7, 5, [tile(0, 0, 640, 240, 0), short]), ws).catch(() => {});
check('a short tile never clears or partially paints the display', !ops.length && acks.at(-1) === 7);
let closed = 0;
globalThis.createImageBitmap = async () => ({ width: 640, height: 480, close() { closed++; } });
await stream.draw(frame(8, 5, [{ x: 0, y: 0, w: 640, h: 480, enc: 2, data: new Uint8Array() }]), ws);
check('a complete PNG restores the screen and releases the bitmap',
  ops.join() === 'width=640,height=480,drawImage' && closed === 1 && !stream.awaitingPicture);

// Audio frame (0x41 'A', uint32be rate=44100, uint8 ch=2, int16le samples)
const ab = new ArrayBuffer(6 + 8);
const dv = new DataView(ab);
dv.setUint8(0, 0x41);
dv.setUint32(1, 44100, false);
dv.setUint8(5, 2);
dv.setInt16(6, 16384, true);
dv.setInt16(8, -16384, true);
dv.setInt16(10, 8192, true);
dv.setInt16(12, -8192, true);
const af = parseAudioFrame(ab);
check('a truncated PCM sample is discarded', parseAudioFrame(ab.slice(0, -1)) === null);
dv.setUint32(1, 1, false);
check('an invalid playback rate does not reach Web Audio', parseAudioFrame(ab) === null);
dv.setUint32(1, 44100, false);
check('parses 0x41 PCM audio frame header and samples',
  af && af.sampleRate === 44100 && af.channels === 2 && af.sampleFrames === 2
  && af.dv.getInt16(af.offset, true) === 16384 && af.dv.getInt16(af.offset + 2, true) === -16384,
  JSON.stringify(af));

// Deterministic audio clock. Suspended contexts retain scheduled sources until stopped.
const scheduled = new Set();
window.AudioContext = class {};
const audio = new WebAudioSink();
audio.ctx = {
  state: 'running', currentTime: 1,
  createBuffer: (_, frames, rate) => ({ duration: frames / rate, getChannelData: () => new Float32Array(frames) }),
  createBufferSource: () => ({
    connect() {}, disconnect() {},
    start(at) { this.at = at; scheduled.add(this); },
    stop() { scheduled.delete(this); this.onended?.(); },
  }),
  async suspend() { this.state = 'suspended'; },
  async resume() { this.state = 'running'; },
  async close() { this.state = 'closed'; },
};
audio.gain = { gain: { value: 0 } };
await audio.enable();
audio.feed(af);
audio.feed(af);
check('steady PCM is scheduled back to back', scheduled.size === 2 &&
  [...scheduled][1].at === [...scheduled][0].at + 2 / 44100);
audio.disable();
await audio.enable();
audio.feed(af);
check('unmuting cannot replay audio from before mute', scheduled.size === 1);
audio.nextTime = audio.ctx.currentTime + 0.36;
audio.feed(af);
check('a playback backlog is discarded before sound restarts', scheduled.size === 1);
audio.destroy();
check('leaving Screen clears queued audio', scheduled.size === 0);

// Mount the Screen page with an in-memory toolbar and socket. Exercise the
// actual click handler, host replies and audio sink without a browser or sound card.
const { render } = await import('../js/pages/screen.js');
const elements = [];
globalThis.Node = class extends EventTarget {
  constructor(tag) {
    super();
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.classList = {
      toggle: (name, value) => { this[name] = value; },
      contains: (name) => !!this[name],
    };
  }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(key, value) { this[key] = value; }
  querySelector(selector) { return this.children.find((el) => '.' + el.className === selector); }
  querySelectorAll() { return []; }
  getContext() { return canvas.getContext(); }
};
document.createElement = (tag) => {
  const el = new Node(tag);
  elements.push(el);
  return el;
};
document.createTextNode = (textContent) => ({ textContent });
document.removeEventListener = () => {};
window.matchMedia = () => ({ matches: false });
globalThis.location = { protocol: 'https:', host: 'test.invalid' };
Object.defineProperty(globalThis, 'localStorage', { value: { getItem: () => null } });
globalThis.requestAnimationFrame = globalThis.cancelAnimationFrame = () => {};
const requests = [];
globalThis.WebSocket = class {
  static OPEN = 1;
  readyState = 1;
  send(data) { requests.push(JSON.parse(data)); }
  close() {}
};
const gain = { gain: { value: 0 }, connect() {} };
window.AudioContext = class {
  state = 'running';
  createGain() { return gain; }
  async suspend() { this.state = 'suspended'; }
  async resume() { this.state = 'running'; }
  async close() {}
};

const page = render();
const remote = window.__rbScreen.stream;
const reply = (msg) => remote.ws.onmessage({ data: JSON.stringify(msg) });
const hello = () => reply({ t: 'hello', mode: 'control' });
hello();
const sound = elements.find((el) => el.tag === 'button' && el.title?.includes('sound'));
const status = elements.find((el) => el.className === 'kvm-status-extra');
const state = (label, pressed = false) => sound.querySelector('.btn-label').textContent === label
  && sound['aria-pressed'] === String(pressed) && sound.classList.contains('is-pressed') === pressed;
const clickSound = async () => {
  if (sound.disabled) throw new Error('Sound control is disabled');
  sound.dispatchEvent(new Event('click'));
  await new Promise((resolve) => setImmediate(resolve));
};
const unavailable = { t: 'audio', on: false, available: false };
const accepted = { t: 'audio', on: true, available: true };
check('browser sound starts muted', state('Sound: Off') && !remote.audioWanted);
await clickSound();
check('requesting sound waits for host acceptance', state('Sound: Starting…')
  && requests.at(-1).t === 'audio' && requests.at(-1).on);
reply(unavailable);
check('unavailable sound clears playback and offers retry', state('Sound: Retry')
  && status.children[0]?.children[0]?.textContent.includes('unavailable')
  && sound.title.includes('unavailable') && !remote.audioWanted && gain.gain.value === 0);
await clickSound();
reply(accepted);
check('retry with host confirmation turns sound on', state('Sound: On', true)
  && !status.children.length && gain.gain.value === 1 && requests.filter((m) => m.on).length === 2);
remote.stop();
remote.start();
hello();
check('a reconnected stream waits for fresh confirmation', state('Sound: Starting…') && requests.at(-1).on);
reply({ ...accepted, available: false });
check('unavailable audio on older hosts unsubscribes', state('Sound: Retry')
  && requests.at(-1).on === false && gain.gain.value === 0);
reply(unavailable);
check('a mute acknowledgment keeps the retry action', state('Sound: Retry'));
await clickSound();
reply(accepted);
await clickSound();
reply(accepted);
check('a late host reply cannot undo a local mute', state('Sound: Off')
  && requests.at(-1).on === false && gain.gain.value === 0);
await clickSound();
reply({ t: 'audio', on: false, available: true });
reply(accepted);
check('a delayed mute acknowledgment cannot cancel a retry', state('Sound: On', true));
await clickSound();
reply({ t: 'audio', on: false, available: true });
const beforeFailure = requests.length;
window.AudioContext.prototype.resume = async () => { throw new Error('playback denied'); };
await clickSound();
check('browser playback failure does not request sound', state('Sound: Retry')
  && sound.title.includes('browser') && requests.length === beforeFailure && gain.gain.value === 0);
page.destroy();

console.log(failures ? `${failures} failed` : 'all passed');
process.exit(failures ? 1 : 0);
