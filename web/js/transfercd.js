// Power Mac 7500 uses a SCSI CD-ROM drive without a classicvirtio volume.
// A stopped session still describes the last Mac. Use the next disk only then.
export function transferTarget(status) {
  const machine = status?.guest?.state === 'stopped' && 'next_start' in status
    ? status.next_start : status?.guest;
  return machine?.family === 'oldworld-ppc' ? machine.machine : null;
}

const BLOCK = 2048;
const ROOT = 20;
const blocks = (size) => Math.ceil(size / BLOCK);

// ISO 9660 Level 1, one directory sector (68 bytes for . and .. plus
// up to 40 records of at most 48 bytes). Keep the file data as Blob parts.
export function transferCD(files) {
  if (!files.length || files.length > 40) throw new Error('Choose between 1 and 40 files to make a CD.');
  if (files.some(f => f.name.startsWith('._'))) throw new Error('Archive files with AppleDouble metadata first.');
  if (files.reduce((n, f) => n + f.size, 0) > 650 * 1024 * 1024) {
    throw new Error('Choose files totaling 650 MiB or less.');
  }
  const used = new Set();
  const entries = files.map(file => {
    const clean = s => s.toUpperCase().replace(/[^A-Z0-9_]/g, '_');
    const dot = file.name.lastIndexOf('.');
    const stem = clean(dot > 0 ? file.name.slice(0, dot) : file.name) || 'FILE';
    const ext = dot > 0 ? clean(file.name.slice(dot + 1)).slice(0, 3) : '';
    let name = stem.slice(0, 8) + '.' + ext;
    for (let i = 2; used.has(name); i++) {
      const suffix = '_' + i;
      name = stem.slice(0, 8 - suffix.length) + suffix + '.' + ext;
    }
    used.add(name);
    return { file, name };
  });
  entries.sort((a, b) => a.name < b.name ? -1 : 1);

  const header = new Uint8Array((ROOT + 1) * BLOCK);
  const view = new DataView(header.buffer);
  const encoder = new TextEncoder();
  const ascii = (at, s) => header.set(encoder.encode(s), at);
  // ISO directory records and volume descriptors store integers in both byte orders.
  function both16(at, value) {
    view.setUint16(at, value, true);
    view.setUint16(at + 2, value);
  }
  function both32(at, value) {
    view.setUint32(at, value, true);
    view.setUint32(at + 4, value);
  }
  const now = new Date();
  function record(at, id, sector, size, directory = false) {
    const length = 33 + id.length + (id.length % 2 === 0 ? 1 : 0);
    header[at] = length;
    both32(at + 2, sector);
    both32(at + 10, size);
    header.set([now.getUTCFullYear() - 1900, now.getUTCMonth() + 1, now.getUTCDate(),
      now.getUTCHours(), now.getUTCMinutes(), now.getUTCSeconds(), 0], at + 18);
    header[at + 25] = directory ? 2 : 0;
    both16(at + 28, 1);
    header[at + 32] = id.length;
    ascii(at + 33, id);
    return length;
  }

  const parts = [header];
  let offset = ROOT * BLOCK;
  for (const id of ['\x00', '\x01']) offset += record(offset, id, ROOT, BLOCK, true);
  let sector = ROOT + 1;
  for (const { file, name } of entries) {
    offset += record(offset, name + ';1', sector, file.size);
    const count = Math.max(1, blocks(file.size));
    parts.push(file, new Uint8Array(count * BLOCK - file.size));
    sector += count;
  }

  // A very small ISO can fail format detection during reader lookahead.
  // Pad to a four-second CD track and include the padding in the volume size.
  if (sector < 300) {
    parts.push(new Uint8Array((300 - sector) * BLOCK));
    sector = 300;
  }

  // Primary volume descriptor, terminator and little/big endian root path tables.
  const p = 16 * BLOCK;
  ascii(p, '\x01CD001\x01');
  header.fill(32, p + 8, p + 72);
  ascii(p + 40, 'TRANSFER');
  both32(p + 80, sector);
  both16(p + 120, 1);
  both16(p + 124, 1);
  both16(p + 128, BLOCK);
  both32(p + 132, 10);
  view.setUint32(p + 140, 18, true);
  view.setUint32(p + 148, 19);
  record(p + 156, '\x00', ROOT, BLOCK, true);
  header.fill(32, p + 190, p + 813);
  const date = now.toISOString().replace(/\D/g, '').slice(0, 16);
  for (const field of [813, 830, 847, 864]) ascii(p + field, field < 847 ? date : '0'.repeat(16));
  header[p + 881] = 1;
  header[17 * BLOCK] = 255;
  ascii(17 * BLOCK + 1, 'CD001\x01');
  for (const block of [18, 19]) {
    const at = block * BLOCK;
    header[at] = 1;
    view.setUint32(at + 2, ROOT, block === 18);
    view.setUint16(at + 6, 1, block === 18);
  }
  return new File(parts, 'Transfer.iso', { type: 'application/x-iso9660-image' });
}
