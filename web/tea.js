// XXTEA, the cipher a Lunii card's files are written with.
// Port of src/daisy2telmi/tea.py.
//
// The Lunii does not use XXTEA as published. It ciphers only the first 512 bytes of a
// file, and runs `1 + 52 / words` rounds over them instead of the `6 + 52 / words` the
// published algorithm asks for.
//
// Key and data are read as little-endian 32-bit words, like the device reads them.

const DELTA = 0x9e3779b9;
const MASK = 0xffffffff;
const KEY_SIZE = 16;
const HEAD_SIZE = 0x200;

export class TeaError extends Error {}

/** How many rounds the device runs over a block of `size` bytes. */
export function teaRounds(size) {
  if (size < 8 || size % 4) throw new TeaError(lengthMessage(size));
  return 1 + Math.floor(52 / (size / 4));
}

const lengthMessage = (size) => `${size} bytes is not a block XXTEA can take: 8 bytes at least, in fours`;

function words(data, key) {
  if (key.length !== KEY_SIZE) throw new TeaError(`the key is ${key.length} bytes, not ${KEY_SIZE}`);
  if (data.length < 8 || data.length % 4) throw new TeaError(lengthMessage(data.length));
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const out = new Uint32Array(data.length / 4);
  for (let at = 0; at < out.length; at++) out[at] = view.getUint32(4 * at, true);
  return out;
}

function keyWords(key) {
  const view = new DataView(key.buffer, key.byteOffset, key.byteLength);
  return [view.getUint32(0, true), view.getUint32(4, true), view.getUint32(8, true), view.getUint32(12, true)];
}

const pack = (words) => {
  const out = new Uint8Array(words.length * 4);
  const view = new DataView(out.buffer);
  words.forEach((word, at) => view.setUint32(4 * at, word, true));
  return out;
};

const mx = (total, y, z, p, e, keys) =>
  ((((z >>> 5) ^ ((y << 2) >>> 0)) + ((y >>> 3) ^ ((z << 4) >>> 0))) & MASK) >>> 0 ^
  ((((total ^ y) + (keys[(p & 3) ^ e] ^ z)) & MASK) >>> 0);

/** `data` ciphered. `rounds` XXTEA rounds, or the device's own count for its size. */
export function encrypt(data, key, rounds) {
  const block = words(data, key);
  const keys = keyWords(key);
  const last = block.length - 1;
  let total = 0;
  let z = block[last];
  for (let step = 0; step < (rounds === undefined ? teaRounds(data.length) : rounds); step++) {
    total = (total + DELTA) >>> 0;
    const e = (total >> 2) & 3;
    for (let p = 0; p < last; p++) {
      const y = block[p + 1];
      z = block[p] = (block[p] + mx(total, y, z, p, e, keys)) >>> 0;
    }
    const y = block[0];
    z = block[last] = (block[last] + mx(total, y, z, last, e, keys)) >>> 0;
  }
  return pack(block);
}

/** `data` deciphered, the inverse of `encrypt`. */
export function decrypt(data, key, rounds) {
  const block = words(data, key);
  const keys = keyWords(key);
  const last = block.length - 1;
  const times = rounds === undefined ? teaRounds(data.length) : rounds;
  let total = (times * DELTA) >>> 0;
  let y = block[0];
  for (let step = 0; step < times; step++) {
    const e = (total >> 2) & 3;
    for (let p = last; p > 0; p--) {
      const z = block[p - 1];
      y = block[p] = (block[p] - mx(total, y, z, p, e, keys)) >>> 0;
    }
    const z = block[last];
    y = block[0] = (block[0] - mx(total, y, z, 0, e, keys)) >>> 0;
    total = (total - DELTA) >>> 0;
  }
  return pack(block);
}

/**
 * Cipher only the first `size` bytes of `data`, and leave the rest as it is.
 *
 * The device only ever reads a file's head deciphered, so only its head is ciphered.
 */
export function cipherHead(data, key, size = HEAD_SIZE) {
  const head = data.subarray(0, size);
  const ciphered = encrypt(head, key);
  return head.length < data.length ? Uint8Array.from([...ciphered, ...data.subarray(size)]) : ciphered;
}

/** Undo `cipherHead`. */
export function decipherHead(data, key, size = HEAD_SIZE) {
  const head = data.subarray(0, size);
  const plain = decrypt(head, key);
  return head.length < data.length ? Uint8Array.from([...plain, ...data.subarray(size)]) : plain;
}
