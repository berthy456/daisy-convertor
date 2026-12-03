// The picture a Flam draws itself: a `.lif`. Reading side of src/daisy2telmi/lif.py.
//
// A `.lif` is a header, a stream of one-byte opcodes and an end marker. The opcodes
// walk a colour state forward: one states a colour outright, one nudges it by a
// delta, one repeats it, and one points at a slot of the sixty-four colours the
// reader keeps.

import { png } from "./png.js";

const MAGIC = "liff";
const END_BYTES = 8;
const MAX_DIM = 2047;
const CACHE_SIZE = 64;
const START = [0, 0, 0, 255];
const EMPTY = [0, 0, 0, 0];
const TALL_FROM = 64;
const SMOOTHER = 0.12;

export class LifError extends Error {}

const wide5 = (value) => (value * 256) >> 5;
const wide6 = (value) => (value * 256) >> 6;

/** The cache slot a colour belongs to. Two colours landing on one slot overwrite
 *  each other, which is why the slot is checked and not trusted. */
const hash = (red, green, blue) => (red * 7 + green * 5 + blue * 3) & 0x3f;

const unpack = (low, high) => [low & 0x1f, ((low >> 5) & 0x07) | ((high << 3) & 0x38), (high >> 3) & 0x1f];

/** A colour channel wraps around its own width, in both directions. */
const wrap = (value, width) => ((value % width) + width) % width;

/** How far the colour moves along the stream, which is how the reader decides
 *  whether a tall picture was written a row at a time or a column. */
function coherence(rgba, width, height) {
  const line = width * 4;
  let score = 0;
  for (let row = 0; row < height; row += 1) {
    const base = row * line;
    for (let channel = 0; channel < 3; channel += 1) {
      for (let at = base + channel; at + 4 < base + line; at += 4) score += Math.abs(rgba[at] - rgba[at + 4]);
    }
  }
  return score;
}

/** The same stream read a column at a time, laid back out as rows. */
function columns(rgba, width, height) {
  const out = new Uint8Array(rgba.length);
  let at = 0;
  for (let row = 0; row < height; row += 1) {
    for (let column = 0; column < width; column += 1) {
      const source = (column * height + row) * 4;
      out[at] = rgba[source];
      out[at + 1] = rgba[source + 1];
      out[at + 2] = rgba[source + 2];
      out[at + 3] = rgba[source + 3];
      at += 4;
    }
  }
  return out;
}

function turns(rgba, width, height) {
  const rows = coherence(rgba, width, height);
  if (!rows) return false;
  const tall = coherence(columns(rgba, width, height), width, height);
  return tall < rows && 1.0 - tall / rows >= SMOOTHER;
}

/** A `.lif` read the way the device reads it: its size and its pixels, row by row. */
export function decode(data) {
  const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
  if (bytes.length < 13 + END_BYTES) throw new LifError("this .lif is shorter than its own header and end marker");
  const name = String.fromCharCode(...bytes.slice(0, 4));
  if (name !== MAGIC && name !== MAGIC.toUpperCase()) throw new LifError("this .lif does not start with 'liff'");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const width = view.getUint32(4, false);
  const height = view.getUint32(8, false);
  if (!(0 < width && width <= MAX_DIM) || !(0 < height && height <= MAX_DIM)) {
    throw new LifError(`a .lif is at most ${MAX_DIM} px on a side, not ${width}x${height}`);
  }
  const size = bytes.length - END_BYTES;
  if (size <= 13) throw new LifError("this .lif holds no picture");

  const total = width * height;
  const rgba = new Uint8Array(total * 4);
  const cache = Array.from({ length: CACHE_SIZE }, () => [...EMPTY]);
  let [red, green, blue, alpha] = START;
  let run = 0;
  let at = 13;
  let pixel = 0;

  while (pixel < total) {
    if (run) {
      run -= 1;
    } else if (at < size) {
      const opcode = bytes[at];
      at += 1;
      if (opcode === 0xfe) {
        [blue, green, red] = unpack(bytes[at], bytes[at + 1]);
        at += 2;
      } else if (opcode === 0xff) {
        [blue, green, red] = unpack(bytes[at], bytes[at + 1]);
        alpha = bytes[at + 2];
        at += 3;
      } else {
        const tag = opcode & 0xc0;
        if (tag === 0x00) {
          [red, green, blue, alpha] = cache[opcode & 0x3f];
        } else if (tag === 0x40) {
          red = wrap(red + (opcode & 0x03) - 2, 32);
          green = wrap(green + ((opcode >> 2) & 0x03) - 2, 64);
          blue = wrap(blue + ((opcode >> 4) & 0x03) - 2, 32);
        } else if (tag === 0x80) {
          const follow = bytes[at];
          at += 1;
          const delta = (opcode & 0x3f) - 32;
          blue = wrap(blue + delta - 8 + (follow >> 4), 32);
          green = wrap(green + delta, 64);
          red = wrap(red + delta - 8 + (follow & 0x0f), 32);
        } else {
          run = opcode & 0x3f;
        }
      }
    } else {
      break;
    }

    cache[hash(red, green, blue)] = [red, green, blue, alpha];
    const offset = pixel * 4;
    rgba[offset] = wide5(red);
    rgba[offset + 1] = wide6(green);
    rgba[offset + 2] = wide5(blue);
    rgba[offset + 3] = alpha;
    pixel += 1;
  }

  // One taller than it is wide may have been written a column at a time, which the
  // reader tells apart by which reading is the smoother.
  const pixels = height > width && Math.max(width, height) > TALL_FROM && turns(rgba, width, height)
    ? columns(rgba, width, height)
    : rgba;
  const rows = [];
  for (let row = 0; row < height; row += 1) rows.push(pixels.subarray(row * width * 4, (row + 1) * width * 4));
  return { width, height, rows };
}

/** A `.lif` as a PNG, which is the only one of these a browser can show. */
export async function lifPng(data) {
  const { width, height, rows } = decode(data);
  return png(width, height, rows, true);
}
