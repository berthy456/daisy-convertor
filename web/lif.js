// The picture a Flam draws itself: a `.lif`. Port of src/daisy2telmi/lif.py.
//
// A `.lif` is a header, a stream of one-byte opcodes and an end marker. The opcodes
// walk a colour state forward: one states a colour outright, one nudges it by a
// delta, one repeats it, and one points at a slot of the sixty-four colours the
// reader keeps.

import { png } from "./png.js";

const MAGIC = "liff";
const CHANNELS = 0xa2;
const END_BYTES = 8;
const MAX_DIM = 2047;
const CACHE_SIZE = 64;
const START = [0, 0, 0, 255];
const EMPTY = [0, 0, 0, 0];
export const TALL_FROM = 64;
const SMOOTHER = 0.12;

export class LifError extends Error {}

const wide5 = (value) => (value * 256) >> 5;
const wide6 = (value) => (value * 256) >> 6;

// Eight bits down to five or six, so that `wide5`/`wide6` give back the nearest eight.
const to5 = (value) => Math.min(31, (value + 4) >> 3);
const to6 = (value) => Math.min(63, (value + 2) >> 2);

/** The two bytes of a colour: blue, then the green split around the red. */
const pack = (red, green, blue) => [
  (blue & 0x1f) | ((green & 0x07) << 5),
  ((green >> 3) & 0x07) | ((red & 0x1f) << 3),
];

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

/** The picture as the launcher draws it: its transparent pixels over black.
 *
 * A `.lif` leaves its empty pixels transparent and the Flam draws them on a black
 * screen. The store's own pictures hold a near-white colour under that transparency,
 * so a picture taken out of that world and laid onto anything else shows a white
 * field where the store drew none. */
function onBlack(rows) {
  return rows.map((row) => {
    const out = new Uint8Array((row.length / 4) * 3);
    for (let at = 0, to = 0; at < row.length; at += 4, to += 3) {
      const alpha = row[at + 3];
      out[to] = Math.round((row[at] * alpha) / 255);
      out[to + 1] = Math.round((row[at + 1] * alpha) / 255);
      out[to + 2] = Math.round((row[at + 2] * alpha) / 255);
    }
    return out;
  });
}

/** A `.lif` as a PNG, which is the only one of these a browser can show. */
export async function lifPng(data) {
  const { width, height, rows } = decode(data);
  return png(width, height, onBlack(rows));
}

/** The move along one channel: the short way round, which may be backwards. */
const shift = (step, width, half) => (step >= half ? step - width : step);

const same = (pixels, at, colour) =>
  to5(pixels[at]) === colour[0] && to6(pixels[at + 1]) === colour[1] && to5(pixels[at + 2]) === colour[2] && pixels[at + 3] === colour[3];

/**
 * A picture as a `.lif`: `pixels` is its RGBA bytes, row by row, at eight bits
 * per channel; the format keeps five, six and five, so each is stepped down here.
 */
export function encode(width, height, pixels) {
  if (!(0 < width && width <= MAX_DIM) || !(0 < height && height <= MAX_DIM)) {
    throw new LifError(`a .lif is at most ${MAX_DIM} px on a side, not ${width}x${height}`);
  }
  const total = width * height;
  if (pixels.length < total * 4) throw new LifError(`${width}x${height} needs ${total * 4} bytes of pixels, got ${pixels.length}`);

  const out = [];
  const cache = Array.from({ length: CACHE_SIZE }, () => [...EMPTY]);
  const colourAt = (at) => [to5(pixels[at]), to6(pixels[at + 1]), to5(pixels[at + 2]), pixels[at + 3]];

  // The first pixel is always stated outright: a reader that starts on another
  // colour, or on a hidden alpha, would draw the whole picture wrong from there.
  const first = colourAt(0);
  out.push(0xff, ...pack(first[0], first[1], first[2]), first[3]);
  let [red, green, blue, alpha] = first;
  cache[hash(red, green, blue)] = [...first];

  let index = 1;
  while (index < total) {
    const colour = colourAt(index * 4);

    if (colour[0] === red && colour[1] === green && colour[2] === blue && colour[3] === alpha) {
      // Sixty-two repeats is the most one opcode can carry: the byte that would
      // say sixty-three is the byte that states a colour.
      let run = 1;
      while (index + run < total && run < 62 && same(pixels, (index + run) * 4, colour)) run += 1;
      out.push(0xc0 | (run - 1));
      cache[hash(red, green, blue)] = [red, green, blue, alpha];
      index += run;
      continue;
    }

    const slot = hash(colour[0], colour[1], colour[2]);
    const held = cache[slot];
    if (held[0] === colour[0] && held[1] === colour[1] && held[2] === colour[2] && held[3] === colour[3]) {
      out.push(slot);
    } else if (colour[3] === alpha) {
      // Two bytes of colour, or one byte saying how far the colour moved since the
      // last pixel, or two saying how far the green moved and letting the other two
      // channels ride on it. Cheapest first.
      const steps = [
        shift(wrap(colour[0] - red, 32), 32, 16),
        shift(wrap(colour[1] - green, 64), 64, 32),
        shift(wrap(colour[2] - blue, 32), 32, 16),
      ];
      // The one-byte nudge carries two bits per channel, which the reader reads as
      // the two bits minus two: the moves it can say are -2, -1, 0, +1.
      if (steps.every((step) => step >= -2 && step <= 1)) {
        out.push(0x40 | ((steps[2] + 2) << 4) | ((steps[1] + 2) << 2) | (steps[0] + 2));
      } else {
        const greenDelta = steps[1];
        const redOffset = wrap(steps[0] - greenDelta + 8, 32);
        const blueOffset = wrap(steps[2] - greenDelta + 8, 32);
        if (redOffset <= 15 && blueOffset <= 15) {
          out.push(0x80 | (greenDelta + 32), (blueOffset << 4) | redOffset);
        } else {
          out.push(0xfe, ...pack(colour[0], colour[1], colour[2]));
        }
      }
    } else {
      out.push(0xff, ...pack(colour[0], colour[1], colour[2]), colour[3]);
    }

    [red, green, blue, alpha] = colour;
    cache[slot] = [...colour];
    index += 1;
  }

  const bytes = new Uint8Array(13 + out.length + END_BYTES);
  const view = new DataView(bytes.buffer);
  bytes.set(new TextEncoder().encode(MAGIC), 0);
  view.setUint32(4, width, false);
  view.setUint32(8, height, false);
  bytes[12] = CHANNELS;
  bytes.set(out, 13);
  bytes[bytes.length - 1] = 0x01;
  return bytes;
}
