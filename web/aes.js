// AES-128 in CBC mode, the cipher a Flam card holds its story scripts with.
// Port of src/daisy2telmi/aes.py.
//
// A story written onto a Flam has its `info` and its `script/*.lua` ciphered with the
// key and the IV the device itself carries in `.mdf`. The browser's own crypto has no
// AES-CBC with a caller's IV, and no way to ask for a single block either.

const BLOCK = 16;
const KEY_LEN = 16;
const ROUNDS = 10;

function buildSbox() {
  const exponent = new Array(256).fill(0);
  const logarithm = new Array(256).fill(0);
  let value = 1;
  for (let step = 0; step < 255; step++) {
    exponent[step] = value;
    logarithm[value] = step;
    value = (value ^ ((value << 1) & 0xff) ^ (value & 0x80 ? 0x1b : 0)) & 0xff;
  }
  const box = new Uint8Array(256);
  for (let byte = 0; byte < 256; byte++) {
    const inverse = byte === 0 ? 0 : exponent[(255 - logarithm[byte]) % 255];
    let out = inverse;
    for (let shift = 1; shift < 5; shift++) out ^= ((inverse << shift) & 0xff) | (inverse >> (8 - shift));
    box[byte] = out ^ 0x63;
  }
  return box;
}

export const SBOX = buildSbox();
export const INV_SBOX = Uint8Array.from(
  Array.from({ length: 256 }, (_, byte) => byte).sort((a, b) => SBOX[a] - SBOX[b]),
);
export const ROUND_CONSTANT = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36];

const timesTwo = (byte) => (byte & 0x80 ? ((byte << 1) ^ 0x1b) & 0xff : (byte << 1) & 0xff);

/** The 11 round keys of a 128-bit key, as the rounds read them. */
export function expandKey(key) {
  if (key.length !== KEY_LEN) throw new Error(`the key is ${key.length} bytes, not ${KEY_LEN}`);
  const words = [];
  for (let start = 0; start < KEY_LEN; start += 4) words.push([...key.subarray(start, start + 4)]);
  for (let index = 4; index < 4 * (ROUNDS + 1); index++) {
    let previous = [...words[index - 1]];
    if (index % 4 === 0) {
      previous = [...previous.slice(1), ...previous.slice(0, 1)];
      previous = previous.map((byte) => SBOX[byte]);
      previous[0] ^= ROUND_CONSTANT[index / 4 - 1];
    }
    words.push(Array.from({ length: 4 }, (_, column) => words[index - 4][column] ^ previous[column]));
  }
  return Array.from({ length: ROUNDS + 1 }, (_, round) =>
    Uint8Array.from(words.slice(round * 4, round * 4 + 4).flat()),
  );
}

/** Row `r` moves left by `r`. The state is read column by column, as the spec lays it out. */
function shiftRows(state) {
  const out = new Array(16);
  for (let column = 0; column < 4; column++) {
    for (let row = 0; row < 4; row++) out[4 * column + row] = state[4 * ((column + row) % 4) + row];
  }
  return out;
}

function shiftRowsBack(state) {
  const out = new Array(16);
  for (let column = 0; column < 4; column++) {
    for (let row = 0; row < 4; row++) {
      out[4 * column + row] = state[4 * (((column - row) % 4 + 4) % 4) + row];
    }
  }
  return out;
}

function mixColumns(state) {
  const mixed = [];
  for (let column = 0; column < 4; column++) {
    const [a0, a1, a2, a3] = state.slice(4 * column, 4 * column + 4);
    const doubled = [a0, a1, a2, a3].map(timesTwo);
    mixed.push(
      doubled[0] ^ a1 ^ doubled[1] ^ a2 ^ a3,
      a0 ^ doubled[1] ^ a2 ^ doubled[2] ^ a3,
      a0 ^ a1 ^ doubled[2] ^ a3 ^ doubled[3],
      a0 ^ doubled[0] ^ a1 ^ a2 ^ doubled[3],
    );
  }
  return mixed;
}

// Each column of the inverse is the same four factors, slid one step each row.
const INVERSE_MIX = [[14, 11, 13, 9], [9, 14, 11, 13], [13, 9, 14, 11], [11, 13, 9, 14]];

/** `byte` times `factor` in the field: the multiply the inverse column needs. */
function times(byte, factor) {
  let out = 0;
  let power = byte;
  for (let bit = 0; bit < 8; bit++) {
    if ((factor >> bit) & 1) out ^= power;
    power = timesTwo(power);
  }
  return out;
}

function mixColumnsBack(state) {
  const out = [];
  for (let column = 0; column < 4; column++) {
    const a = state.slice(4 * column, 4 * column + 4);
    for (const row of INVERSE_MIX) {
      out.push(times(a[0], row[0]) ^ times(a[1], row[1]) ^ times(a[2], row[2]) ^ times(a[3], row[3]));
    }
  }
  return out;
}

const xor = (state, key) => state.map((byte, at) => byte ^ key[at]);

/** One 16-byte block. */
export function encryptBlock(block, roundKeys) {
  if (block.length !== BLOCK) throw new Error(`the block is ${block.length} bytes, not ${BLOCK}`);
  let state = xor([...block], roundKeys[0]);
  for (let round = 1; round <= ROUNDS; round++) {
    state = state.map((byte) => SBOX[byte]);
    state = shiftRows(state);
    if (round !== ROUNDS) state = mixColumns(state);
    state = xor(state, roundKeys[round]);
  }
  return Uint8Array.from(state);
}

/** One 16-byte block, the rounds run backwards. */
export function decryptBlock(block, roundKeys) {
  if (block.length !== BLOCK) throw new Error(`the block is ${block.length} bytes, not ${BLOCK}`);
  let state = xor([...block], roundKeys[ROUNDS]);
  for (let round = ROUNDS - 1; round >= 1; round--) {
    state = shiftRowsBack(state);
    state = state.map((byte) => INV_SBOX[byte]);
    state = xor(state, roundKeys[round]);
    state = mixColumnsBack(state);
  }
  state = shiftRowsBack(state);
  state = state.map((byte) => INV_SBOX[byte]);
  state = xor(state, roundKeys[0]);
  return Uint8Array.from(state);
}

/** Zeros up to the next block. An aligned length adds nothing, an empty file stays empty. */
export function pad(data) {
  const remainder = data.length % BLOCK;
  return remainder ? Uint8Array.from([...data, ...new Uint8Array(BLOCK - remainder)]) : data;
}

/** `data`, already a whole number of blocks, chained on `iv`. */
export function cbcEncrypt(data, key, iv) {
  if (iv.length !== BLOCK) throw new Error(`the IV is ${iv.length} bytes, not ${BLOCK}`);
  if (data.length % BLOCK) throw new Error(`${data.length} bytes is not a whole number of blocks`);
  const roundKeys = expandKey(key);
  const out = new Uint8Array(data.length);
  let previous = iv;
  for (let start = 0; start < data.length; start += BLOCK) {
    const block = xor([...data.subarray(start, start + BLOCK)], previous);
    previous = encryptBlock(block, roundKeys);
    out.set(previous, start);
  }
  return out;
}

/** `data`, a whole number of blocks, unchained from `iv`. */
export function cbcDecrypt(data, key, iv) {
  if (iv.length !== BLOCK) throw new Error(`the IV is ${iv.length} bytes, not ${BLOCK}`);
  if (data.length % BLOCK) throw new Error(`${data.length} bytes is not a whole number of blocks`);
  const roundKeys = expandKey(key);
  const out = new Uint8Array(data.length);
  let previous = iv;
  for (let start = 0; start < data.length; start += BLOCK) {
    const block = data.subarray(start, start + BLOCK);
    out.set(xor([...decryptBlock(block, roundKeys)], previous), start);
    previous = block;
  }
  return out;
}

/** The zeros `pad` added come back off.
 *
 *  The card reports the padded length, not the length it wrote: only the scripts and
 *  `info` are ever decrypted, and neither ends in a zero byte. */
export function unpad(data) {
  let end = data.length;
  while (end > 0 && data[end - 1] === 0) end--;
  return data.subarray(0, end);
}
