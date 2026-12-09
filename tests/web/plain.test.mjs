// A Flam's own pack, read back by the page: `info.plain`, `version` and `script/nodes.lua`.
// Each case mirrors the one in tests/test_flam_pk.py.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { extractBook } = await import("../../web/daisy.js");
const { coverBitmap } = await import("../../web/cover.js");
const { findStoryCover, findStoryDir } = await import("../../web/story.js");

const bytes = (text) => new TextEncoder().encode(text);
const lif = (name) => readFileSync(new URL(`./fixtures/${name}.lif`, import.meta.url));

const GRAPH = `-- written by daisy2telmi, do not edit by hand
return {
  meta = { title = "Wesh la f\\233e" },
  totalChapters = 3,
  start = { action = "m", index = 0 },
  title = { image = "title.lif", audio = "title.mp3" },
  inventory = { { image = "item.lif", name = "\\201p\\233e", init = 1, max = 3, display = 1 } },
  stages = {
    m0 = { image = "m0.lif", audio = "c0.mp3", ok = { action = "s0", index = 0 },
      ctrl = { ok = true, home = true, autoplay = false }, text = "Menu 0" },
    s0 = { image = "s0.lif", audio = "a0.mp3", ok = { action = "n", index = 0 },
      home = { action = "m", index = 0 }, ctrl = { ok = false, home = true, autoplay = true },
      items = { { type = 1, item = 0, number = 2 } }, text = "Partie 0", role = "chapter" },
    m1 = { image = "m1.lif", audio = "c1.mp3", ok = { action = "s1", index = 0 },
      ctrl = { ok = true, home = true, autoplay = false }, text = "Menu 1" },
    s1 = { audio = "a1.mp3", ok = { action = "m", index = 2 }, home = { action = "m", index = 1 },
      ctrl = { ok = false, home = true, autoplay = true }, reset = true, text = "Partie 1", role = "chapter" },
    m2 = { image = "m2.lif", audio = "c2.mp3", ok = { action = "s2", index = 0 },
      ctrl = { ok = true, home = true, autoplay = false }, text = "Menu 2" },
    s2 = { audio = "a2.mp3", home = { action = "m", index = 2 },
      ctrl = { ok = false, home = true, autoplay = true }, text = "Partie 2", role = "chapter" },
  },
  actions = {
    m = { { stage = "m0" }, { stage = "m1" }, { stage = "m2" } },
    n = { { stage = "s1" }, { stage = "s2" } },
    s0 = { { stage = "s0" } }, s1 = { { stage = "s1" } }, s2 = { { stage = "s2" } },
  },
}
`;

const UUID = "01234567-89ab-cdef-0123-456789abcdef";
const uuidBytes = () => {
  const hex = UUID.replace(/-/g, "");
  return new Uint8Array(Array.from({ length: 16 }, (_, i) => parseInt(hex.slice(i * 2, i * 2 + 2), 16)));
};

const PACK = [
  { name: "info.plain", data: bytes("plain.pk") },
  { name: "version", data: bytes("1.0") },
  { name: "uuid.bin", data: uuidBytes() },
  { name: "script/nodes.lua", data: bytes(GRAPH) },
  { name: "img/title.lif", data: lif("card") },
  { name: "img/thumbnail.lif", data: lif("card") },
  { name: "img/item.lif", data: lif("flat") },
  { name: "img/s0.lif", data: lif("flat") },
  { name: "sounds/title.mp3", data: bytes("title") },
  { name: "sounds/c0.mp3", data: bytes("c0") },
  { name: "sounds/c1.mp3", data: bytes("c1") },
  { name: "sounds/c2.mp3", data: bytes("c2") },
  { name: "sounds/a0.mp3", data: bytes("a0") },
  { name: "sounds/a1.mp3", data: bytes("a1") },
  { name: "sounds/a2.mp3", data: bytes("a2") },
  {
    name: "text/a0.srt",
    data: bytes("1\n00:00:00,000 --> 00:00:04,000\nLe lac gelé\n\n2\n00:00:04,000 --> 00:00:09,000\nattendait.\n"),
  },
];

const without = (...names) => PACK.filter((entry) => !names.includes(entry.name));

test("the pack is read as a Flam story", () => {
  assert.deepEqual(findStoryDir(PACK), { root: "", layout: "plain" });
});

test("the pack gives back the parts it was written from", () => {
  const book = extractBook(PACK);
  assert.equal(book.title, "Wesh la fée");
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.title),
    ["Partie 0", "Partie 1", "Partie 2"],
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.segments[0].src),
    ["sounds/a0.mp3", "sounds/a1.mp3", "sounds/a2.mp3"],
  );
  assert.deepEqual(
    book.frontMatter.map((segment) => segment.src),
    ["sounds/title.mp3"],
  );
});

test("the pack gives back the id its launcher lists it under", () => {
  assert.equal(extractBook(PACK).identifier, UUID);
  assert.equal(extractBook(PACK).cardUuid, UUID);
});

test("the inventory comes back from the pack with its icon", () => {
  const book = extractBook(PACK);
  assert.deepEqual(
    book.inventory.map((item) => [item.name, item.initialNumber, item.maxNumber, item.display]),
    [["Épée", 1, 3, 1]],
  );
  assert.equal(book.inventory[0].image.name, "img/item.lif");
  assert.deepEqual(book.chapters[0].items, [{ type: 1, item: 0, number: 2, assignItem: null, playingTime: false }]);
  assert.equal(book.chapters[1].inventoryReset, true);
});

test("a choice survives the trip onto the card and back", () => {
  assert.deepEqual(
    extractBook(PACK).chapters.map((chapter) => chapter.next),
    [[1, 2], null, []],
  );
});

test("the text beside a part's sound comes back with it", () => {
  const book = extractBook(PACK);
  assert.equal(book.chapters[0].text, "Le lac gelé");
  assert.equal(book.chapters[0].body, "Le lac gelé attendait.");
  assert.deepEqual(extractBook(PACK, "sentence").chapters[0].segments, [
    { src: "sounds/a0.mp3", begin: 0, end: 4 },
    { src: "sounds/a0.mp3", begin: 4, end: 9 },
  ]);
});

test("the cover comes back as the bigger of the two cards it was drawn into", async () => {
  const cover = findStoryCover(PACK);
  assert.equal(cover.name, "img/thumbnail.lif");

  const seen = [];
  globalThis.createImageBitmap = async (body) => {
    seen.push(new Uint8Array(await body.arrayBuffer()));
    return { width: 24, height: 18 };
  };
  assert.deepEqual(await coverBitmap(cover), { width: 24, height: 18 });
  const [png] = seen;
  assert.deepEqual([...png.slice(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
  assert.equal(view.getUint32(16, false), 24, "the PNG is not the size of the .lif it came from");
  assert.equal(view.getUint32(20, false), 18, "the PNG is not the size of the .lif it came from");
});

test("a pack holding only its title card still gives up a cover", () => {
  assert.equal(findStoryCover(without("img/thumbnail.lif")).name, "img/title.lif");
});

test("a pack holding nothing the launcher reads is not a story", () => {
  assert.equal(findStoryDir(without("script/nodes.lua")), null);
});
