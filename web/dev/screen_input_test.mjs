#!/usr/bin/env node
// Unit test of the Screen page's mouse and touch buttons (web/js/kvm/input.js) without a browser.
//
//   node web/dev/screen_input_test.mjs
//
// Browser buttons go to Mac OS as a local USB mouse's: left is button 0, middle 1 and right 2
// (USB Overdrive's Control-click, or the tablet driver's; apps/reports/mouse-2026-10-11.md).
// A long press and a two-finger tap are right clicks too.  Chorded presses and releases reach
// the page as pointermove events, so every case below must end with no key and no button held.

globalThis.window = { addEventListener() {}, removeEventListener() {} };
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;

const { InputController } = await import('../js/kvm/input.js');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sent = [];
const canvas = { addEventListener() {}, removeEventListener() {}, focus() {}, setPointerCapture() {} };
const sinkListeners = new Map();
const sink = {
  value: '',
  addEventListener: (t, fn) => {
    if (!sinkListeners.has(t)) sinkListeners.set(t, []);
    sinkListeners.get(t).push(fn);
  },
  removeEventListener() {},
  focus() {},
};
const pinches = [];
const stream = { send: (m) => (sent.push(m), true), hello: {}, platform: 'other', surface: { w: 640, h: 480, gen: 1 } };
const c = new InputController({
  canvas,
  stream,
  keyboardSink: sink,
  canControl: () => true,
  canPan: () => true,
  onPinch: (ev) => pinches.push(ev),
});
c.pos = () => ({ x: 5, y: 5, gen: 1 });
const ev = (buttons) => ({ pointerType: 'mouse', buttons, pointerId: 1, preventDefault() {} });
const touch = (id, x = 100, y = 100) => ({ pointerType: 'touch', pointerId: id, clientX: x, clientY: y, buttons: 1, preventDefault() {} });
const log = () =>
  sent
    .filter((m) => m.t === 'key' || m.t === 'button')
    .map((m) => (m.t === 'key' ? m.code : `b${m.b}`) + (m.down ? '+' : '-'))
    .join(' ');

let failures = 0;
function check(name, want) {
  const got = log();
  const ok = got === want && !c.pressed.size && !c.buttons.size;
  if (!ok) failures++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: ${got}${ok ? '' : ` (want ${want}; held ${[...c.pressed, ...c.buttons]})`}`);
  sent.length = 0;
}

// ---- mouse
c.pointerDown(ev(2));
c.pointerUp(ev(0));
check('right click', 'b2+ b2-');

c.pointerDown(ev(2));
c.pointerMove(ev(3));
c.pointerMove(ev(1));
c.pointerUp(ev(0));
check('right then left, right released first', 'b2+ b0+ b2- b0-');

c.pointerDown(ev(2));
c.pointerMove(ev(3));
c.pointerMove(ev(2));
c.pointerUp(ev(0));
check('right then left, left released first', 'b2+ b0+ b0- b2-');

c.pointerDown(ev(1));
c.pointerMove(ev(3));
c.pointerMove(ev(1));
c.pointerUp(ev(0));
check('right pressed during a left drag', 'b0+ b2+ b2- b0-');

c.pointerDown(ev(1));
c.pointerMove(ev(5));
c.pointerUp(ev(0));
check('left then middle', 'b0+ b1+ b0- b1-');

c.pointerDown(ev(2));
c.pointerCancel(ev(0));
check('cancelled right press', 'b2+ b2-');

c.pointerDown(ev(3));
c.releaseAll();
check('focus lost with both buttons down', 'b0+ b2+ b0- b2-');

c.pointerDown(ev(2));
c.releaseAll();
c.pointerUp(ev(0));
check('focus lost during a right click, then the release', 'b2+ b2-');

c.key('ControlLeft', true);
sent.length = 0;
c.pointerDown(ev(2));
c.pointerUp(ev(0));
c.key('ControlLeft', false);
check('right click while Control is held', 'b2+ b2- ControlLeft-');

c.toggleLatch('control');
c.pointerDown(ev(1));
c.pointerUp(ev(0));
check('latched Control, then a left click (a Control-click)', 'ControlLeft+ b0+ b0- ControlLeft-');

// ---- touch
c.pointerDown(touch(1));
await sleep(700); // past the long press
c.pointerUp(touch(1));
check('long press', 'b2+ b2-');

c.pointerDown(touch(2));
c.pointerUp(touch(2));
await sleep(80);
check('tap', 'b0+ b0-');

await sleep(400); // not a double tap
c.trackpad = true;
c.pointerDown(touch(3));
c.pointerDown(touch(4, 140, 100));
c.pointerUp(touch(3));
c.pointerUp(touch(4, 140, 100));
await sleep(80);
check('trackpad two-finger tap', 'b2+ b2-');

// After a guest resolution switch, the first tap has no move to refresh the coordinates.
c.vp = { x: 620, y: 410, gen: 1 };
stream.surface = { w: 512, h: 342, gen: 2 };
c.pointerDown(touch(11));
c.pointerUp(touch(11));
await sleep(80);
const down = sent.find((m) => m.t === 'button' && m.down);
if (!down || down.gen !== 2 || down.x !== 256 || down.y !== 171) {
  console.log('FAIL trackpad used a position from the previous display');
  failures++;
}
check('first trackpad tap on the new display', 'b0+ b0-');
stream.surface = { w: 0, h: 0, gen: 3 };
c.pointerDown(touch(12));
c.pointerUp(touch(12));
await sleep(80);
check('a held picture during a mode switch accepts no tap', '');
stream.surface = { w: 640, h: 480, gen: 4 };

// direct mode two-finger tap is right-click too
c.trackpad = false;
c.pointerDown(touch(5, 100, 100));
c.pointerDown(touch(6, 140, 100));
c.pointerUp(touch(5, 100, 100));
c.pointerUp(touch(6, 140, 100));
await sleep(80);
check('direct mode two-finger tap', 'b2+ b2-');

// TAP_SLOP = 10: tiny quick wobble (8px) counts as a tap, not an accidental icon drag
c.pointerDown(touch(7, 100, 100));
c.pointerMove(touch(7, 106, 105));
c.pointerUp(touch(7, 106, 105));
await sleep(40);
check('direct tap within slop stays tap', 'b0+ b0-');

// large drag (> DRAG_SLOP 18px) becomes drag
c.pointerDown(touch(8, 100, 100));
c.pointerMove(touch(8, 125, 100));
c.pointerUp(touch(8, 125, 100));
await sleep(40);
check('direct drag past slop drags cleanly', 'b0+ b0-');

// pinch spread calls onPinch cleanly without sending mouse clicks
pinches.length = 0;
c.pointerDown(touch(9, 100, 100));
c.pointerDown(touch(10, 150, 100));
c.pointerMove(touch(10, 190, 100));
c.pointerUp(touch(9, 100, 100));
c.pointerUp(touch(10, 190, 100));
await sleep(40);
const pinchOk = pinches.some((p) => p.phase === 'move' && p.scaleRatio > 1) && !log();
if (!pinchOk) failures++;
console.log(`${pinchOk ? 'ok  ' : 'FAIL'} pinch-to-zoom avoids spurious clicks`);
sent.length = 0;

// Gboard / Samsung Android IME composition -> single text commit on compositionend
const emitSink = (type, detail = {}) => {
  const ev = { preventDefault() {}, ...detail };
  for (const fn of sinkListeners.get(type) || []) fn(ev);
};
emitSink('compositionstart');
emitSink('beforeinput', { inputType: 'insertCompositionText', data: 'h', isComposing: true });
emitSink('compositionupdate', { data: 'h' });
emitSink('beforeinput', { inputType: 'insertCompositionText', data: 'hi', isComposing: true });
emitSink('compositionupdate', { data: 'hi' });
sink.value = 'hi';
emitSink('compositionend', { data: 'hi' });
const imeText = sent.filter((m) => m.t === 'type').map((m) => m.text).join('');
const imeOk = imeText === 'hi' && !c.composing;
if (!imeOk) failures++;
console.log(`${imeOk ? 'ok  ' : 'FAIL'} IME insertCompositionText commits once: ${JSON.stringify(imeText)}`);
sent.length = 0;

// Standalone insertText + deleteContentBackward
emitSink('beforeinput', { inputType: 'insertText', data: '!', isComposing: false });
emitSink('beforeinput', { inputType: 'deleteContentBackward', isComposing: false });
await sleep(80); // tapKey holds briefly before release
const textMsgs = sent.filter((m) => m.t === 'type').map((m) => m.text).join('');
const keyLog = log();
const standOk = textMsgs === '!' && keyLog === 'Backspace+ Backspace-';
if (!standOk) failures++;
console.log(`${standOk ? 'ok  ' : 'FAIL'} direct text & backspace: ${JSON.stringify(textMsgs)} / ${keyLog}`);

// An input release or a new picture cannot complete an old gesture.
sent.length = 0;
let captured = true;
let prevented = 0;
c.canControl = () => captured;
c.pos = () => ({ x: 12, y: 34, gen: stream.surface.gen });
stream.surface.winpc = true;
canvas.ownerDocument = { activeElement: canvas };
const wheel = (deltaY, deltaMode = 0) =>
  c.wheel({ deltaY, deltaMode, preventDefault() { prevented++; } });
wheel(100);
wheel(300);
wheel(-3, 1);
wheel(-1, 2);
for (let i = 0; i < 10; ++i) wheel(10);
wheel(90);
wheel(-100);
wheel(90);
c.releaseAll();
captured = false;
wheel(100);
captured = true;
wheel(10);
stream.surface.gen++;
wheel(90);
wheel(10);
for (let i = 0; i < 5; ++i) wheel(120);
canvas.ownerDocument.activeElement = null;
wheel(100);
const messages = sent.filter((e) => e.t === 'wheel');
if (prevented !== 25 || messages.map((e) => e.dy).join() !== '1,3,-1,-1,1,-1,1,1,1,1,1,1' ||
    messages.some((e) => e.x !== 12 || e.y !== 34) || messages.at(-1).gen !== stream.surface.gen || log()) {
  console.error('FAIL wheel', prevented, sent);
  failures++;
}

sent.length = 0;
c.canPan = () => false;
c.trackpad = false;
c.touchDown(touch(1, 120, 150));
c.touchDown(touch(2, 200, 150));
for (let y = 148; y >= 126; y -= 2) {
  c.touchMove(touch(1, 120, y));
  c.touchMove(touch(2, 200, y));
}
if (sent.length !== 1 || sent[0].t !== 'wheel' || sent[0].dy !== 1 || sent[0].x !== 12) {
  console.error('FAIL two-finger scroll', sent);
  failures++;
}
c.releaseAll();
sent.length = 0;
stream.surface.winpc = false;
wheel(-60);
if (sent.length !== 1 || sent[0].dy !== -1) failures++;

process.exit(failures ? 1 : 0);
