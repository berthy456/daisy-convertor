// The picture a Flam draws itself, read by the page.
// Each `.lif` fixture was written by src/daisy2telmi/lif.py, and its `.json` beside it
// holds what Python's own reader got out of it: `rgba` for the pixels, and `rgb` for
// the same pixels as the launcher draws them, over black.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { inflateSync } from "node:zlib";

const { decode, LifError, lifPng } = await import("../../web/lif.js");

const fixture = (name) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url));

const expected = (name) => {
  const meta = JSON.parse(fixture(`${name}.json`).toString("utf8"));
  return { ...meta, rgba: Buffer.from(meta.rgba, "base64"), rgb: meta.rgb && Buffer.from(meta.rgb, "base64") };
};

const rows = (picture) => Buffer.concat(picture.rows).toString("base64");

for (const name of ["card", "flat", "tall", "turned"]) {
  test(`the ${name} picture comes back as Python read it`, async () => {
    const want = expected(name);
    const got = decode(fixture(`${name}.lif`));
    assert.equal(got.width, want.width);
    assert.equal(got.height, want.height);
    assert.equal(rows(got), want.rgba.toString("base64"), `${name}: the pixels differ`);
  });
}

// The pixels of a PNG this page wrote: png.js leaves every row unfiltered, so one
// zero byte stands in front of each row of pixels.
const pixels = (bytes) => {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const width = view.getUint32(16, false);
  const height = view.getUint32(20, false);
  const channels = bytes[25] === 6 ? 4 : 3; // the colour type says how many channels follow
  const body = [];
  let at = 8;
  while (at < bytes.length) {
    const length = view.getUint32(at, false);
    if (String.fromCharCode(...bytes.slice(at + 4, at + 8)) === "IDAT") body.push(bytes.slice(at + 8, at + 8 + length));
    at += 12 + length;
  }
  const raw = inflateSync(Buffer.concat(body));
  assert.equal(raw.length, height * (width * channels + 1), "the PNG holds a different number of pixels");
  const stride = width * channels + 1;
  assert.deepEqual([...raw.filter((_, at) => at % stride === 0)], new Array(height).fill(0), "a row was filtered");
  return Buffer.from(raw.filter((_, at) => at % stride !== 0));
};

/** The same pixels with the alpha taken out, which is how the launcher draws them. */
const opaque = (rgba) => {
  const out = Buffer.alloc((rgba.length / 4) * 3);
  for (let at = 0, to = 0; at < rgba.length; at += 4, to += 3) rgba.copy(out, to, at, at + 3);
  return out;
};

test("a .lif becomes a PNG the browser can show", async () => {
  const want = expected("card");
  const bytes = await lifPng(fixture("card.lif"));
  assert.deepEqual([...bytes.slice(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  assert.equal(view.getUint32(16, false), want.width, "the PNG is not as wide as the .lif");
  assert.equal(view.getUint32(20, false), want.height, "the PNG is not as tall as the .lif");
  assert.equal(bytes[25], 2, "the PNG is drawn over black, so it keeps no alpha");
  assert.equal(pixels(bytes).toString("base64"), opaque(want.rgba).toString("base64"), "the pixels differ");
});

test("a .lif's empty field is drawn on black", async () => {
  const want = expected("field");
  const bytes = await lifPng(fixture("field.lif"));
  assert.equal(bytes[25], 2, "the PNG is drawn over black, so it keeps no alpha");
  assert.equal(
    pixels(bytes).toString("base64"),
    want.rgb.toString("base64"),
    "the field the store left empty is not drawn the way the Flam draws it",
  );
});

const header = (width, height, body = new Uint8Array(0)) => {
  const bytes = new Uint8Array(13 + body.length + 8);
  const view = new DataView(bytes.buffer);
  bytes.set(new TextEncoder().encode("liff"), 0);
  view.setUint32(4, width, false);
  view.setUint32(8, height, false);
  bytes.set(body, 13);
  bytes[bytes.length - 1] = 0x01;
  return bytes;
};

test("a file shorter than its own header is refused", async () => {
  assert.throws(() => decode(header(4, 4).slice(0, 20)), (e) => e instanceof LifError && /shorter than/.test(e.message));
});

test("a file that is not a .lif is refused", async () => {
  const bytes = header(4, 4, new Uint8Array([0xfe, 0x00, 0x00]));
  bytes.set(new TextEncoder().encode("png!"), 0);
  assert.throws(() => decode(bytes), (e) => e instanceof LifError && /liff/.test(e.message));
});

test("a picture bigger than the device can draw is refused", async () => {
  assert.throws(
    () => decode(header(2048, 4)),
    (e) => e instanceof LifError && /at most 2047/.test(e.message),
  );
});

test("a header with no picture under it is refused", async () => {
  assert.throws(() => decode(header(4, 4)), (e) => e instanceof LifError && /no picture/.test(e.message));
});
