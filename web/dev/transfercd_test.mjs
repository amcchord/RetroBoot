// Run with node --test web/dev/transfercd_test.mjs (Node 22+).
import assert from 'node:assert/strict';
import test from 'node:test';
import { transferCD, transferTarget } from '../js/transfercd.js';

test('target follows the active machine, then the selected disk after shutdown', () => {
  const old = { machine: 'ppc', family: 'oldworld-ppc' };
  const quadra = { machine: 'q800', family: 'quadra800' };
  for (const state of ['running', 'paused', 'starting', 'stopping']) {
    assert.equal(transferTarget({ guest: { ...old, state }, next_start: quadra }), 'ppc');
    assert.equal(transferTarget({ guest: { ...quadra, state }, next_start: old }), null);
  }
  assert.equal(transferTarget({ guest: { ...old, state: 'stopped' }, next_start: quadra }), null);
  assert.equal(transferTarget({ guest: { ...quadra, state: 'stopped' }, next_start: old }), 'ppc');
  assert.equal(transferTarget({ guest: { ...old, state: 'stopped' }, next_start: null }), null);
  assert.equal(transferTarget({ guest: { machine: 'other', system: '8.6' } }), null);
  assert.equal(transferTarget(null), null);
});

const block = 2048;
async function readCD(files) {
  const iso = transferCD(files);
  const b = Buffer.from(await iso.arrayBuffer());
  const p = 16 * block;
  assert.equal(b.toString('ascii', p + 1, p + 6), 'CD001');
  assert.equal(b.readUInt32LE(p + 80) * block, iso.size);
  assert.equal(b.readUInt32BE(p + 84) * block, iso.size);
  assert.equal(b[17 * block], 255);
  const root = b.readUInt32LE(p + 158);
  assert.equal(b.readUInt32LE(b.readUInt32LE(p + 140) * block + 2), root);
  assert.equal(b.readUInt32BE(b.readUInt32BE(p + 148) * block + 2), root);
  const result = new Map();
  for (let at = root * block; at < (root + 1) * block && b[at]; at += b[at]) {
    assert.ok(at + b[at] <= (root + 1) * block);
    if (b[at + 25] & 2) continue; // self and parent
    const name = b.toString('ascii', at + 33, at + 33 + b[at + 32]);
    const start = b.readUInt32LE(at + 2) * block;
    const size = b.readUInt32BE(at + 14);
    assert.equal(b.readUInt32BE(at + 6) * block, start);
    assert.equal(b.readUInt32LE(at + 10), size);
    assert.match(name, /^[A-Z0-9_]{1,8}\.[A-Z0-9_]{0,3};1$/);
    result.set(name, b.subarray(start, start + size));
  }
  assert.equal(result.size, files.length);
  return result;
}

test('a tiny disc includes padding and the original bytes', async () => {
  const files = [new File(['a\rb'], 'readme.txt')];
  assert.ok(transferCD(files).size >= 300 * block);
  assert.equal((await readCD(files)).get('README.TXT;1').toString(), 'a\rb');
});

test('collisions, empty files, sector boundaries and a full directory', async () => {
  const files = Array.from({ length: 40 }, (_, i) =>
    new File([Buffer.alloc(i === 0 ? 0 : block + i - 2, i)], 'Long filename ' + i + '.binary'));
  const result = await readCD(files);
  assert.equal(result.get('LONG_FIL.BIN;1').length, 0);
  assert.deepEqual(result.get('LONG_F_3.BIN;1'), Buffer.alloc(block, 2));
  assert.deepEqual(result.get('LONG__40.BIN;1'), Buffer.alloc(block + 37, 39));
  assert.throws(() => transferCD([...files, files[0]]), /40/);
  assert.throws(() => transferCD([{ name: 'big', size: 651 * 1024 * 1024 }]), /650/);
  assert.throws(() => transferCD([new File([], '._resource')]), /AppleDouble/);
});
