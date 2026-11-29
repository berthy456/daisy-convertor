// The archive the page hands back: its entries, and the flag that says what their
// names are written in.

import assert from "node:assert/strict";
import { test } from "node:test";

const { readZip, writeZip } = await import("../../web/zip.js");

/** The general-purpose bit of each entry, read straight out of the central directory. */
function centralFlags(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let at = -1;
  for (let i = bytes.length - 22; i >= 0; i--) {
    if (view.getUint32(i, true) === 0x06054b50) {
      at = view.getUint32(i + 16, true);
      break;
    }
  }
  assert.ok(at >= 0, "the archive has no central directory");
  const flags = [];
  while (view.getUint32(at, true) === 0x02014b50) {
    const nameLength = view.getUint16(at + 28, true);
    flags.push({
      name: new TextDecoder("utf-8").decode(bytes.subarray(at + 46, at + 46 + nameLength)),
      central: view.getUint16(at + 8, true),
      local: view.getUint32(at + 42, true),
    });
    at += 46 + nameLength + view.getUint16(at + 30, true) + view.getUint16(at + 32, true);
  }
  for (const entry of flags) {
    entry.local = view.getUint16(entry.local + 6, true);
  }
  return flags;
}

const text = (s) => new TextEncoder().encode(s);

test("a name outside the Latin alphabet says it is UTF-8", async () => {
  const bytes = await writeZip([
    { name: "ごんぎつね/ncc.html", data: text("<html></html>") },
    { name: "ごんぎつね/book001.mp3", data: text("audio") },
  ]);
  for (const entry of centralFlags(bytes)) {
    assert.ok(entry.central & 0x800, `${entry.name}: the central directory does not say UTF-8`);
    assert.ok(entry.local & 0x800, `${entry.name}: the entry itself does not say UTF-8`);
  }
});

test("a name the whole world can read keeps the flag off", async () => {
  const bytes = await writeZip([{ name: "the-fox/ncc.html", data: text("<html></html>") }]);
  const [entry] = centralFlags(bytes);
  assert.equal(entry.central & 0x800, 0);
  assert.equal(entry.local & 0x800, 0);
});

test("the archive reads back as the entries it was written from", async () => {
  const entries = [
    { name: "ごんぎつね/ncc.html", data: text("<html>狐</html>") },
    { name: "the-fox/ncc.html", data: text("<html>fox</html>") },
    { name: "the-fox/book001.mp3", data: new Uint8Array(Array.from({ length: 4000 }, (_, i) => i % 251)) },
  ];
  const read = await readZip(await writeZip(entries));
  assert.deepEqual(
    read.map((e) => e.name),
    entries.map((e) => e.name),
  );
  for (const [written, back] of entries.map((e, i) => [e, read[i]])) {
    assert.deepEqual([...back.data], [...written.data], `${written.name} came back different`);
  }
});
