// Writing a story onto a card from the page: the same questions tests/test_flam_device.py
// and tests/test_lunii_device.py ask of the window, answered against a card held in memory.
//
// The card here is a stand-in for a folder the browser was asked for: same names, same
// `getDirectoryHandle` / `getFileHandle` / `removeEntry`, no disk and no USB.

import assert from "node:assert/strict";
import { test } from "node:test";

const { CardError, installFlam, installLunii } = await import("../../web/card.js");
const { cbcEncrypt, pad } = await import("../../web/aes.js");
const { cipherHead, encrypt: teaEncrypt } = await import("../../web/tea.js");
const { writeZip } = await import("../../web/zip.js");

const hex = (data) => [...data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const bytes = (text) => Uint8Array.from(text.match(/../g).map((pair) => parseInt(pair, 16)));
const range = (size, seed = 0) => Uint8Array.from(Array.from({ length: size }, (_, at) => (at + seed) % 256));

class FakeFile {
  constructor(name) {
    this.name = name;
    this.bytes = new Uint8Array(0);
  }

  async getFile() {
    const data = this.bytes;
    return { arrayBuffer: async () => data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) };
  }

  async createWritable() {
    const parts = [];
    const file = this;
    return {
      write: async (blob) => parts.push(blob),
      close: async () => {
        file.bytes = new Uint8Array(await new Blob(parts).arrayBuffer());
      },
    };
  }
}

class FakeFolder {
  constructor(name) {
    this.name = name;
    this.folders = new Map();
    this.files = new Map();
  }

  async getDirectoryHandle(name, { create = false } = {}) {
    if (!this.folders.has(name)) {
      if (!create) throw new Error(`no folder ${name}`);
      this.folders.set(name, new FakeFolder(name));
    }
    return this.folders.get(name);
  }

  async getFileHandle(name, { create = false } = {}) {
    if (!this.files.has(name)) {
      if (!create) throw new Error(`no file ${name}`);
      this.files.set(name, new FakeFile(name));
    }
    return this.files.get(name);
  }

  async removeEntry(name) {
    if (this.folders.delete(name) || this.files.delete(name)) return;
    throw new Error(`nothing named ${name}`);
  }
}

async function seed(root, path, data) {
  const parts = path.split("/");
  let folder = root;
  for (const part of parts.slice(0, -1)) folder = await folder.getDirectoryHandle(part, { create: true });
  const file = await folder.getFileHandle(parts.at(-1), { create: true });
  const writable = await file.createWritable();
  await writable.write(new Blob([data]));
  await writable.close();
}

async function read(root, path) {
  const parts = path.split("/");
  let folder = root;
  for (const part of parts.slice(0, -1)) folder = await folder.getDirectoryHandle(part, { create: false });
  const file = await folder.getFileHandle(parts.at(-1), { create: false });
  return new Uint8Array(await (await file.getFile()).arrayBuffer());
}

async function held(folder, prefix = "") {
  const out = [];
  for (const [name, child] of folder.folders) out.push(...(await held(child, `${prefix}${name}/`)));
  for (const name of folder.files.keys()) out.push(`${prefix}${name}`);
  return out.sort();
}

async function pack(entries) {
  return { name: "story.plain.pk", bytes: await writeZip(entries.map(([name, data]) => ({ name, data }))) };
}

// The Flam.

const UUID = bytes("3f2a1b4c5d6e7f8091a2b3c4d5e6f708");
const UUID_TEXT = "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f708";
const SERIAL = "0123456789abcd";
const KEY = range(16);
const IV = range(16, 16);

function mdf({ version = "main: 2.4.2-1199", serial = SERIAL, key = KEY, iv = IV, header = [1, 0] } = {}) {
  const field = new Uint8Array(126);
  field.set(header, 0);
  field.set(new TextEncoder().encode(version).slice(0, 48), 2);
  field.set(new TextEncoder().encode(serial).slice(0, 24), 0x32);
  field.set(key, 0x4e);
  field.set(iv, 0x5e);
  return field;
}

function flamEntries() {
  return [
    ["info.plain", new TextEncoder().encode("Le loup et le renard\nLe loup et le renard\n000000\nLe loup et le renard")],
    ["version", new TextEncoder().encode("1")],
    ["main.lua", new TextEncoder().encode("return require('script/story.lua')\n")],
    ["script/nodes.lua", new TextEncoder().encode("-- written by daisy2telmi, do not edit by hand\nreturn {}\n")],
    ["img/a.lif", Uint8Array.from([108, 105, 102, 102, ...range(512, 0)])],
    ["sounds/a.mp3", Uint8Array.from([255, 251, 144, 0, ...new Uint8Array(40)])],
    ["sounds/a.mp3map", Uint8Array.from([109, 112, 51, 109, 97, 112, ...new Uint8Array(20)])],
    ["uuid.bin", UUID],
  ];
}

async function flamCard(options = {}) {
  const root = new FakeFolder("FLAM");
  await seed(root, ".mdf", mdf(options));
  await seed(root, "etc/library/list", new TextEncoder().encode("00112233-4455-6677-8899-aabbccddeeff\n"));
  await seed(root, "usr/0/library.cache", new TextEncoder().encode("the firmware's cache"));
  await root.getDirectoryHandle("str", { create: true });
  return root;
}

test("a flam pack is written whole into the story folder", async () => {
  const card = await flamCard();
  const entries = flamEntries();
  const folder = await installFlam(await pack(entries), card);
  assert.equal(folder, UUID_TEXT);

  const story = await card.getDirectoryHandle("str").then((str) => str.getDirectoryHandle(UUID_TEXT));
  assert.deepEqual(await held(story), [
    "img/a.lif",
    "info",
    "key",
    "main.lsf",
    "script/nodes.lsf",
    "sounds/a.mp3",
    "sounds/a.mp3map",
    "version",
  ]);

  const plain = Object.fromEntries(entries);
  const cipher = (data) => cbcEncrypt(pad(data), KEY, IV);
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/info`)), hex(cipher(plain["info.plain"])));
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/main.lsf`)), hex(cipher(plain["main.lua"])));
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/script/nodes.lsf`)), hex(cipher(plain["script/nodes.lua"])));
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/img/a.lif`)), hex(plain["img/a.lif"]));
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/version`)), "31");

  const keyFile = await read(card, `str/${UUID_TEXT}/key`);
  assert.equal(keyFile.length, 32);
  assert.equal(new TextDecoder().decode(keyFile.subarray(0, 14)), SERIAL.toLowerCase());
  assert.equal(hex(keyFile.subarray(14, 24)), "00".repeat(10));
  assert.equal(new TextDecoder().decode(keyFile.subarray(24)), SERIAL.slice(0, 8));
});

test("the flam story joins the list and the cache is dropped", async () => {
  const card = await flamCard();
  await installFlam(await pack(flamEntries()), card);
  assert.equal(
    new TextDecoder().decode(await read(card, "etc/library/list")),
    `00112233-4455-6677-8899-aabbccddeeff\n${UUID_TEXT}\n`,
  );
  const usr = await card.getDirectoryHandle("usr");
  const zero = await usr.getDirectoryHandle("0");
  assert.equal(zero.files.has("library.cache"), false);
});

test("installing a flam story twice replaces the folder and leaves the list alone", async () => {
  const card = await flamCard();
  const built = await pack(flamEntries());
  await installFlam(built, card);
  await seed(card, `str/${UUID_TEXT}/left.over`, new TextEncoder().encode("from the first run"));
  await installFlam(built, card);
  const story = await card.getDirectoryHandle("str").then((str) => str.getDirectoryHandle(UUID_TEXT));
  assert.deepEqual(await held(story), [
    "img/a.lif",
    "info",
    "key",
    "main.lsf",
    "script/nodes.lsf",
    "sounds/a.mp3",
    "sounds/a.mp3map",
    "version",
  ]);
  assert.equal(new TextDecoder().decode(await read(card, "etc/library/list")).split("\n").filter(Boolean).length, 2);
});

test("installing a flam story over a listed one drops the cache again", async () => {
  const card = await flamCard();
  const built = await pack(flamEntries());
  await installFlam(built, card);
  await seed(card, "usr/0/library.cache", new TextEncoder().encode("rebuilt by the firmware"));
  await installFlam(built, card);
  const zero = await card.getDirectoryHandle("usr").then((usr) => usr.getDirectoryHandle("0"));
  assert.equal(zero.files.has("library.cache"), false);
});

test("an incomplete flam pack is refused", async () => {
  const card = await flamCard();
  for (const missing of ["uuid.bin", "info.plain", "main.lua", "version"]) {
    const entries = flamEntries().filter(([name]) => name !== missing);
    await assert.rejects(async () => installFlam(await pack(entries), card), CardError, missing);
  }
});

test("a folder that is not a mounted flam is refused", async () => {
  const root = new FakeFolder("SD");
  await assert.rejects(async () => installFlam(await pack(flamEntries()), root), /not a mounted Flam/);
  const noStories = new FakeFolder("FLAM");
  await seed(noStories, ".mdf", mdf());
  await assert.rejects(async () => installFlam(await pack(flamEntries()), noStories), /no str folder/);
});

test("a flam that is not 2.x is refused", async () => {
  const card = await flamCard({ version: "main: 1.9.0-1" });
  await assert.rejects(async () => installFlam(await pack(flamEntries()), card), /only a 2.x Flam/);
});

test("a name the flam cannot hold is refused", async () => {
  const card = await flamCard();
  for (const name of ["../escape", "img/a:b", "CON", "com1.lua", "key", "img/ "]) {
    const entries = [...flamEntries(), [name, new TextEncoder().encode("x")]];
    await assert.rejects(async () => installFlam(await pack(entries), card), CardError, name);
  }
});

test("two flam names that collide are refused", async () => {
  const card = await flamCard();
  const entries = [...flamEntries(), ["script/nodes.LUA", new TextEncoder().encode("return {}\n")]];
  await assert.rejects(async () => installFlam(await pack(entries), card), /both land on/);
});

// The Lunii.

const FOLDER = "D5E6F708";
const OTHER = bytes("00112233445566778899aabbccddeeff");
const DEVICE_KEY = bytes("9e3779b9c2b2ae3549f2f0b8c1c2d3e4");
const GENERIC_KEY = bytes("0a7abd91a94054a76c9dd4bbe3c0dce0");
const STEMS = ["0a1b2c3d", "1e2f3a4b", "5c6d7e8f", "90a1b2c3", "44d5e6f7", "88a9b0c1"];

const block = (size, seed) => Uint8Array.from(Array.from({ length: size }, (_, at) => (at * 13 + seed * 29 + 7) % 256));
const records = () => new TextEncoder().encode(STEMS.map((stem) => `000\\${stem}`).join(""));

function md({ version = 1, vid = 0x0c45, pid = 0x6820, key = DEVICE_KEY, size = 512 } = {}) {
  const field = new Uint8Array(Math.max(size, 512));
  const le = (value) => [value & 0xff, (value >> 8) & 0xff];
  field.set(le(version), 0);
  field.set(le(1), 6);
  field.set(le(0), 8);
  field.set(range(8, 1), 0x0a);
  field.set(le(vid), 0x12);
  field.set(le(pid), 0x14);
  field.set(teaEncrypt(Uint8Array.from([...key.subarray(8, 16), ...key.subarray(0, 8), ...new Uint8Array(240)]), GENERIC_KEY), 0x100);
  return field.subarray(0, size);
}

function luniiEntries() {
  return [
    ["nm", new Uint8Array(0)],
    ["li.plain", new TextEncoder().encode("Le loup et le renard".padEnd(512, "\x00"))],
    ["ni", block(96, 1)],
    ["ri.plain", records()],
    ["si.plain", records()],
    ["bt", new Uint8Array(64)],
    ...STEMS.map((stem, index) => [`rf/000/${stem}.bmp`, block(600, index)]),
    ...STEMS.map((stem, index) => [`sf/000/${stem}.mp3`, block(700, index)]),
    ["uuid.bin", UUID],
    ["_metadata.json", new TextEncoder().encode("{}")],
    ["_thumbnail.png", Uint8Array.from([137, 80, 78, 71])],
  ];
}

async function luniiCard(options = {}) {
  const root = new FakeFolder("LUNII");
  await seed(root, ".md", md(options));
  await seed(root, ".pi", OTHER);
  await root.getDirectoryHandle(".content", { create: true });
  return root;
}

test("a lunii pack is written ciphered onto the card", async () => {
  const card = await luniiCard();
  const entries = luniiEntries();
  const folder = await installLunii(await pack(entries), card);
  assert.equal(folder, FOLDER);

  const story = await card.getDirectoryHandle(".content").then((content) => content.getDirectoryHandle(FOLDER));
  assert.deepEqual(await held(story), [
    "bt",
    "li",
    "ni",
    "nm",
    "ri",
    "si",
    ...STEMS.map((stem) => `rf/000/${stem.toUpperCase()}`),
    ...STEMS.map((stem) => `sf/000/${stem.toUpperCase()}`),
  ].sort());

  const plain = Object.fromEntries(entries);
  assert.equal(hex(await read(card, `.content/${FOLDER}/ni`)), hex(plain.ni));
  assert.equal(hex(await read(card, `.content/${FOLDER}/nm`)), "");
  assert.equal(hex(await read(card, `.content/${FOLDER}/li`)), hex(cipherHead(plain["li.plain"], GENERIC_KEY)));
  const cipheredRi = cipherHead(plain["ri.plain"], GENERIC_KEY);
  assert.equal(hex(await read(card, `.content/${FOLDER}/ri`)), hex(cipheredRi));
  assert.equal(hex(await read(card, `.content/${FOLDER}/bt`)), hex(teaEncrypt(cipheredRi.subarray(0, 0x40), DEVICE_KEY)));
  for (const stem of STEMS) {
    const source = plain[`rf/000/${stem}.bmp`];
    const written = await read(card, `.content/${FOLDER}/rf/000/${stem.toUpperCase()}`);
    assert.equal(hex(written.subarray(0, 0x200)), hex(teaEncrypt(source.subarray(0, 0x200), GENERIC_KEY)));
    assert.equal(hex(written.subarray(0x200)), hex(source.subarray(0x200)));
  }
  const content = await card.getDirectoryHandle(".content");
  assert.deepEqual([...content.files.keys()], []);
});

test("the lunii story joins the story list", async () => {
  const card = await luniiCard();
  await installLunii(await pack(luniiEntries()), card);
  assert.equal(hex(await read(card, ".pi")), hex(OTHER) + hex(UUID));
});

test("installing a lunii story twice replaces the folder and leaves the list alone", async () => {
  const card = await luniiCard();
  const built = await pack(luniiEntries());
  await installLunii(built, card);
  await seed(card, `.content/${FOLDER}/left.over`, new TextEncoder().encode("from the first run"));
  await installLunii(built, card);
  const story = await card.getDirectoryHandle(".content").then((content) => content.getDirectoryHandle(FOLDER));
  assert.equal(story.files.has("left.over"), false);
  assert.equal(hex(await read(card, ".pi")), hex(OTHER) + hex(UUID));
});

test("a folder that is not a mounted lunii is refused", async () => {
  const root = new FakeFolder("SD");
  await assert.rejects(async () => installLunii(await pack(luniiEntries()), root), /not a mounted Lunii/);
});

test("a v3 lunii is refused", async () => {
  const card = await luniiCard({ version: 6, size: 112 });
  await assert.rejects(async () => installLunii(await pack(luniiEntries()), card), /v3 Lunii/);
});

test("a card this page does not write for is refused", async () => {
  const card = await luniiCard({ vid: 0x1234 });
  await assert.rejects(async () => installLunii(await pack(luniiEntries()), card), /USB 0x1234/);
});

test("an incomplete lunii pack is refused", async () => {
  const card = await luniiCard();
  for (const missing of ["uuid.bin", "li.plain", "ni", "ri.plain", "si.plain"]) {
    const entries = luniiEntries().filter(([name]) => name !== missing);
    await assert.rejects(async () => installLunii(await pack(entries), card), CardError, missing);
  }
});

test("a name the lunii cannot hold is refused", async () => {
  const card = await luniiCard();
  for (const name of ["../escape", "/absolute", ".hidden", "rf/../escape", "rf/000/a:b.bmp", "rf//a.bmp"]) {
    const entries = [...luniiEntries(), [name, new TextEncoder().encode("x")]];
    await assert.rejects(async () => installLunii(await pack(entries), card), CardError, name);
  }
});
