// Writing a story onto a card from the page: the same questions tests/test_flam_device.py,
// tests/test_lunii_device.py and tests/test_merlin_device.py ask of the window, answered
// against a card held in memory.
//
// The card here is a stand-in for a folder the browser was asked for: same names, same
// `getDirectoryHandle` / `getFileHandle` / `removeEntry`, no disk and no USB.

import assert from "node:assert/strict";
import { test } from "node:test";

const {
  CardError,
  cardMachine,
  deleteFlamStory,
  deleteLuniiStory,
  flamStories,
  installFlam,
  installLunii,
  installMerlin,
  luniiStories,
  saveFlamStory,
  saveLuniiStory,
} =
  await import("../../web/card.js");
const { cbcEncrypt, pad } = await import("../../web/aes.js");
const {
  IMPORT_NOTE,
  KIND_FOLDER,
  KIND_ROOT,
  MAX_NAME,
  Playlist,
  RECORD_SIZE,
  pack: packRecord,
  readPlaylist,
} = await import("../../web/merlin.js");
const { cipherHead, encrypt: teaEncrypt } = await import("../../web/tea.js");
const { readZip, writeZip } = await import("../../web/zip.js");

const hex = (data) => [...data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const bytes = (text) => Uint8Array.from(text.match(/../g).map((pair) => parseInt(pair, 16)));
const range = (size, seed = 0) => Uint8Array.from(Array.from({ length: size }, (_, at) => (at + seed) % 256));

class FakeFile {
  constructor(name) {
    this.name = name;
    this.kind = "file";
    this.bytes = new Uint8Array(0);
  }

  async getFile() {
    const data = this.bytes;
    return {
      size: data.length,
      arrayBuffer: async () => data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength),
    };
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
    this.kind = "directory";
    this.folders = new Map();
    this.files = new Map();
  }

  async *entries() {
    for (const [name, child] of this.folders) yield [name, child];
    for (const [name, file] of this.files) yield [name, file];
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

async function heldBytes(folder) {
  let total = 0;
  for (const child of folder.files.values()) total += child.bytes.length;
  for (const child of folder.folders.values()) total += await heldBytes(child);
  return total;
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

test("a lunii pack this page cannot cipher leaves the story the card holds where it was", async () => {
  const card = await luniiCard();
  await installLunii(await pack(luniiEntries()), card);
  const story = await card.getDirectoryHandle(".content").then((content) => content.getDirectoryHandle(FOLDER));
  const before = await held(story);
  const ri = hex(await read(card, `.content/${FOLDER}/ri`));

  const broken = luniiEntries().map(([name, data]) => (name === "si.plain" ? [name, new Uint8Array(4)] : [name, data]));
  await assert.rejects(async () => installLunii(await pack(broken), card), /si\.plain cannot be ciphered/);

  assert.deepEqual(await held(story), before, "the story the card held was taken off the card");
  assert.equal(hex(await read(card, `.content/${FOLDER}/ri`)), ri, "the story the card held was written over");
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

// Reading a card back.

const FOREIGN = "00112233-4455-6677-8899-aabbccddeeff";
const SECOND = "99887766-5544-3322-1100-ffeeddccbbaa";
const SECOND_KEY = bytes("11111111222222223333333344444444");

async function flamStoryFolder(card) {
  return card.getDirectoryHandle("str").then((str) => str.getDirectoryHandle(UUID_TEXT));
}

const STORE_BT = bytes("0f0e0d0c0b0a09080706050403020100f0e1d2c3b4a5968778695a4b3c2d1e0f");

/** A story folder the Flam's own store sold: ciphered on the `bt` it keeps, and no graph of ours. */
async function storeStory(card, uuid, title, keep = true) {
  const key = STORE_BT.subarray(0, 16);
  const iv = STORE_BT.subarray(16);
  const ciphered = (text) => cbcEncrypt(pad(new TextEncoder().encode(text)), key, iv);
  if (keep) await seed(card, `str/${uuid}/bt`, STORE_BT);
  await seed(card, `str/${uuid}/info`, ciphered(title));
  await seed(card, `str/${uuid}/main.lsf`, ciphered("return require('script/story.lua')\n"));
  await seed(card, `str/${uuid}/script/story.lsf`, ciphered("return {}\n"));
  await seed(card, `str/${uuid}/version`, new TextEncoder().encode("1"));
}

test("the flam stories are listed with the title their ciphered info carries", async () => {
  const card = await flamCard();
  await installFlam(await pack(flamEntries()), card);
  assert.deepEqual(await flamStories(card), [
    {
      uuid: UUID_TEXT,
      title: "Le loup et le renard",
      origin: "converter",
      bytes: await heldBytes(await flamStoryFolder(card)),
    },
  ]);
});

test("each flam story is marked by the tool that wrote it", async () => {
  const card = await flamCard();
  await installFlam(await pack(flamEntries()), card);
  await storeStory(card, FOREIGN, "L'hôtel fantastique");
  await seed(card, `str/${SECOND}/li`, new TextEncoder().encode("x"));
  await seed(card, `str/${SECOND}/ni`, new TextEncoder().encode("x"));

  assert.deepEqual(
    (await flamStories(card, {}, { [SECOND]: "community" })).map((story) => [story.uuid, story.origin]),
    [
      [FOREIGN, "flam"],
      [UUID_TEXT, "converter"],
      [SECOND, "unofficial"],
    ],
  );
  // A story in the Lunii layout that the store's own list names is the store's own.
  assert.deepEqual(
    (await flamStories(card, {}, { [SECOND]: "official" })).map((story) => story.origin),
    ["flam", "converter", "lunii"],
  );
});

/** Saves one story through a rewrite that only says it was given the story. */
const savedThrough = async (card, uuid) => {
  const given = [];
  const saved = await saveFlamStory(card, uuid, (story) => {
    given.push(story);
    return { name: "built.pk", bytes: new TextEncoder().encode("built") };
  });
  return { saved, story: given[0] };
};
const entryOf = (story, name) => story.entries.find((entry) => entry.name === name);

test("a story the flam store sold is opened on its own key, not the card's", async () => {
  const card = await flamCard();
  await storeStory(card, FOREIGN, "L'hôtel fantastique");
  const [story] = await flamStories(card);
  assert.equal(story.title, "L'hôtel fantastique");

  const { saved, story: unpacked } = await savedThrough(card, FOREIGN);
  assert.equal(saved.name, "L_h_tel_fantastique.flam.00112233.plain.pk");
  assert.deepEqual(unpacked.entries.map((entry) => entry.name), [
    "info.plain",
    "main.lua",
    "script/story.lua",
    "uuid.bin",
    "version",
  ]);
  assert.equal(new TextDecoder().decode(entryOf(unpacked, "main.lua").data), "return require('script/story.lua')\n");
  assert.equal(unpacked.entries.some((entry) => entry.name === "bt"), false, "the story's own key stays on the card");
  assert.equal(new TextDecoder().decode(saved.bytes), "built", "the pack is the one built from the story");
});

test("a story the store wrote is not saved as it stands", async () => {
  const card = await flamCard();
  await storeStory(card, FOREIGN, "L'hôtel fantastique");

  await assert.rejects(async () => saveFlamStory(card, FOREIGN), /written by the store/);
});

test("a store story whose key a sibling folder holds is opened on that key", async () => {
  const card = await flamCard();
  await storeStory(card, FOREIGN, "L'hôtel fantastique");
  // The store wrote both stories with one key and left that `bt` in only one of the folders.
  await storeStory(card, SECOND, "Le Louvre", false);

  assert.deepEqual(
    (await flamStories(card)).map((story) => story.title),
    ["L'hôtel fantastique", "Le Louvre"],
  );

  const { saved, story: unpacked } = await savedThrough(card, SECOND);
  assert.equal(saved.name, "Le_Louvre.flam.99887766.plain.pk");
  assert.equal(unpacked.title, "Le Louvre");
  assert.equal(new TextDecoder().decode(entryOf(unpacked, "main.lua").data), "return require('script/story.lua')\n");
  assert.equal(new TextDecoder().decode(entryOf(unpacked, "script/story.lua").data), "return {}\n");
});

test("a store story no key on the card opens is refused, and still listed", async () => {
  const card = await flamCard();
  await storeStory(card, FOREIGN, "L'hôtel fantastique");
  // A story bought on another account: the key its folder was written with did not come over.
  const foreign = bytes("22222222333333334444444455555555");
  const ciphered = (text) => cbcEncrypt(pad(new TextEncoder().encode(text)), foreign, foreign);
  await seed(card, `str/${SECOND}/info`, ciphered("Le Louvre"));
  await seed(card, `str/${SECOND}/main.lsf`, ciphered("return require('script/story.lua')\n"));
  await seed(card, `str/${SECOND}/version`, new TextEncoder().encode("1"));

  assert.equal((await flamStories(card)).find((story) => story.uuid === SECOND).title, "");
  assert.equal(
    (await flamStories(card, { [SECOND]: "Le Louvre" })).find((story) => story.uuid === SECOND).title,
    "Le Louvre",
  );
  await assert.rejects(async () => saveFlamStory(card, SECOND), /key this card does not keep/);
});

test("a flam story this card's keys cannot open is named from the story lists", async () => {
  const card = await flamCard();
  await installFlam(await pack(flamEntries()), card);
  await seed(card, `str/${FOREIGN}/version`, new TextEncoder().encode("1"));
  await seed(card, `str/${FOREIGN}/info`, range(64));

  const named = await flamStories(card, { [FOREIGN]: "Une histoire" });
  assert.deepEqual(
    named.map((story) => [story.uuid, story.title]),
    [
      [FOREIGN, "Une histoire"],
      [UUID_TEXT, "Le loup et le renard"],
    ],
  );
  // No list knows the other folder either: it keeps its uuid, which is all the card has.
  assert.equal((await flamStories(card)).find((story) => story.uuid === FOREIGN).title, "");
});

test("a story folder is named only when it is a story id", async () => {
  const card = await flamCard();
  await seed(card, `str/${UUID_TEXT}/version`, new TextEncoder().encode("1"));
  await seed(card, "str/.remplace-old/version", new TextEncoder().encode("1"));
  await seed(card, `str/${FOREIGN.slice(0, -1)}z/version`, new TextEncoder().encode("1"));
  assert.deepEqual((await flamStories(card)).map((story) => story.uuid), [UUID_TEXT]);
});

test("a folder that is not a mounted flam gives no story list", async () => {
  const root = new FakeFolder("SD");
  await assert.rejects(async () => flamStories(root), /not a mounted Flam/);
  const noStories = new FakeFolder("FLAM");
  await seed(noStories, ".mdf", mdf());
  await assert.rejects(async () => flamStories(noStories), /no str folder/);
});

test("a flam story saved off the card is the pack it was written from", async () => {
  const card = await flamCard();
  const entries = flamEntries();
  await installFlam(await pack(entries), card);

  const saved = await saveFlamStory(card, UUID_TEXT);
  assert.equal(saved.name, "Le_loup_et_le_renard.flam.3F2A1B4C.plain.pk");
  const back = new Map((await readZip(saved.bytes)).map((entry) => [entry.name, entry.data]));
  assert.deepEqual([...back.keys()], [
    "img/a.lif",
    "info.plain",
    "main.lua",
    "script/nodes.lua",
    "sounds/a.mp3",
    "sounds/a.mp3map",
    "uuid.bin",
    "version",
  ]);
  for (const [name, data] of entries) assert.equal(hex(back.get(name)), hex(data), name);
  assert.equal(hex(await read(card, `str/${UUID_TEXT}/key`)).length, 64, "the card's own key came along");
});

test("a flam story saved off one card installs on another", async () => {
  const first = await flamCard();
  await installFlam(await pack(flamEntries()), first);
  const saved = await saveFlamStory(first, UUID_TEXT);

  const second = await flamCard({ serial: "ffeeddccbbaa99", key: range(16, 64), iv: range(16, 80) });
  assert.equal(await installFlam(saved, second), UUID_TEXT);
  assert.deepEqual((await flamStories(second)).map((story) => story.title), ["Le loup et le renard"]);
});

test("a flam folder holding no launcher is not saved", async () => {
  const card = await flamCard();
  await seed(card, `str/${UUID_TEXT}/version`, new TextEncoder().encode("1"));
  await assert.rejects(async () => saveFlamStory(card, UUID_TEXT), /holds no main\.lsf/);
  await assert.rejects(async () => saveFlamStory(card, "not-a-story-id"), CardError);
  await assert.rejects(async () => saveFlamStory(new FakeFolder("SD"), UUID_TEXT), /not a mounted Flam/);
});

// A story the Lunii tools wrote onto the Flam: the same five stages tests/lunii_tables_story.py holds.

const LUNII_TITLE = "Le loup et le renard";
const LUNII_HEAD = 0x200;
const LUNII_PICTURES = ["AAAAAAAA", "BBBBBBBB", "CCCCCCCC", "DDDDDDDD"];
const LUNII_SOUNDS = ["11111111", "22222222", "33333333", "44444444", "55555555"];
// image, sound, ok (start, count, option), home (start, count, option)
const LUNII_STAGES = [
  [0, 0, 0, 1, 0, -1, -1, -1],
  [1, 1, 1, 2, 0, -1, -1, -1],
  [2, 2, 3, 1, 0, 1, 2, 0],
  [3, 3, 4, 1, 0, 1, 2, 0],
  [-1, 4, -1, -1, -1, 1, 2, 0],
];
const LUNII_INDEX = [1, 2, 3, 4, 4];
const LUNII_PICTURE = Uint8Array.from([
  66, 77,
  ...Array.from({ length: 512 }, (_, at) => at % 256),
  ...new TextEncoder().encode("tail".repeat(20)),
]);
const LUNII_SOUND = Uint8Array.from([255, 251, 80, 192, ...new Uint8Array(508), ...new TextEncoder().encode("audio".repeat(16))]);
const LUNII_INFO = new TextEncoder().encode(`${LUNII_TITLE}\r\n${LUNII_TITLE}\r\n0\r\n${LUNII_TITLE}`);

/** The same 16 bytes with each 4-byte word written back to front: how the Lunii layout writes a key. */
const luniiWords = (block) => {
  const out = new Uint8Array(block.length);
  for (let start = 0; start + 4 <= block.length; start += 4) {
    for (let step = 0; step < 4; step += 1) out[start + step] = block[start + 3 - step];
  }
  return out;
};

/** The four tables, under the names a `.plain.pk` holds them under. */
function luniiTables() {
  const ni = new Uint8Array(LUNII_HEAD + LUNII_STAGES.length * 44);
  const view = new DataView(ni.buffer);
  view.setUint16(0, 1, true);
  view.setUint16(2, 1, true);
  view.setUint32(4, LUNII_HEAD, true);
  view.setUint32(8, 44, true);
  view.setUint32(12, LUNII_STAGES.length, true);
  view.setUint32(16, LUNII_PICTURES.length, true);
  view.setUint32(20, LUNII_SOUNDS.length, true);
  // The records start where the header says they do, 512 bytes in, not where the header ends.
  let at = LUNII_HEAD;
  for (const row of LUNII_STAGES) {
    for (const value of row) {
      view.setInt32(at, value, true);
      at += 4;
    }
    for (const value of [0, 0, 0, 0, 1, 0]) {
      view.setUint16(at, value, true);
      at += 2;
    }
  }
  const words = (values) =>
    Uint8Array.from(values.flatMap((value) => [value & 0xff, (value >>> 8) & 0xff, (value >>> 16) & 0xff, (value >>> 24) & 0xff]));
  const records = (stems) => new TextEncoder().encode(stems.map((stem) => `000\\${stem}`).join(""));
  return {
    ni,
    "li.plain": words(LUNII_INDEX),
    "ri.plain": records(LUNII_PICTURES),
    "si.plain": records(LUNII_SOUNDS),
  };
}

/** The story as a Flam card holds it: the tables ciphered whole with the card's keys written back to front. */
async function luniiStory(card, uuid = UUID_TEXT) {
  const tables = luniiTables();
  const key = luniiWords(KEY);
  const iv = luniiWords(IV);
  const head = (data) => {
    const ciphered = cbcEncrypt(data.subarray(0, LUNII_HEAD), key, iv);
    const out = new Uint8Array(data.length);
    out.set(ciphered);
    out.set(data.subarray(LUNII_HEAD), ciphered.length);
    return out;
  };
  const folder = `str/${uuid}`;
  await seed(card, `${folder}/ni`, tables.ni);
  await seed(card, `${folder}/info`, LUNII_INFO);
  for (const name of ["li", "ri", "si"]) {
    await seed(card, `${folder}/${name}`, cbcEncrypt(pad(tables[`${name}.plain`]), key, iv));
  }
  for (const stem of LUNII_PICTURES) await seed(card, `${folder}/rf/000/${stem}`, head(LUNII_PICTURE));
  for (const stem of LUNII_SOUNDS) await seed(card, `${folder}/sf/000/${stem}`, head(LUNII_SOUND));
  await seed(card, `${folder}/key`, new TextEncoder().encode(SERIAL.toLowerCase() + "\x00".repeat(10) + SERIAL.slice(0, 8)));
  await seed(card, "etc/library/list", new TextEncoder().encode(`00112233-4455-6677-8899-aabbccddeeff\n${uuid}\n`));
  return tables;
}

test("a story the lunii tools wrote onto the flam comes back as the pack they wrote it from", async () => {
  const card = await flamCard();
  const tables = await luniiStory(card);

  const saved = await saveFlamStory(card, UUID_TEXT);
  assert.equal(saved.name, `Le loup et le renard.lunii.${FOLDER}.plain.pk`);
  const back = new Map((await readZip(saved.bytes)).map((entry) => [entry.name, entry.data]));

  assert.equal(hex(back.get("ni")), hex(tables.ni), "`ni` stays plain on the card");
  // The other three are ciphered whole, so the zero words the card padded them to a whole
  // block with come back as part of the table.
  for (const name of ["li", "ri", "si"]) {
    assert.equal(hex(back.get(`${name}.plain`)), hex(pad(tables[`${name}.plain`])), `${name}.plain`);
  }
  assert.equal(hex(back.get("info.plain")), hex(LUNII_INFO));
  assert.equal(hex(back.get("rf/000/AAAAAAAA.bmp")), hex(LUNII_PICTURE), "only the first block is ciphered");
  assert.equal(hex(back.get("sf/000/11111111.mp3")), hex(LUNII_SOUND));
  assert.equal(hex(back.get("uuid.bin")), hex(UUID));
  for (const name of ["key", "bt"]) assert.equal(back.has(name), false, `the card's own ${name} came along`);
  const head = new DataView(saved.bytes.buffer, saved.bytes.byteOffset, saved.bytes.byteLength);
  assert.equal(head.getUint16(8, true), 0, "the lunii tools store a pack whole");
});

test("a story the lunii tools wrote is named from the info the card leaves plain", async () => {
  const card = await flamCard();
  await luniiStory(card);

  // The card's own keys turn a Lunii story's `info` into noise: the Lunii tools wrote it plain.
  const [story] = await flamStories(card);
  assert.equal(story.uuid, UUID_TEXT);
  assert.equal(story.title, LUNII_TITLE);
  assert.equal(story.origin, "lunii");
});

test("a flam folder is read through the lunii tables only when both tables are there", async () => {
  const card = await flamCard();
  await luniiStory(card);
  const str = await card.getDirectoryHandle("str");
  await (await str.getDirectoryHandle(UUID_TEXT)).removeEntry("li");
  // Without its stage index the folder is read as a Flam story again, and the plain `info`
  // the Lunii tools left behind is what no key on this card can have written.
  await assert.rejects(async () => saveFlamStory(card, UUID_TEXT), /key this card does not keep/);
});

test("a story taken off the flam takes its line on the list with it", async () => {
  const card = await flamCard();
  await installFlam(await pack(flamEntries()), card);

  assert.equal(await deleteFlamStory(card, UUID_TEXT), UUID_TEXT);
  assert.deepEqual(await held(await card.getDirectoryHandle("str")), []);
  // The menu reads the list, not the folders: the story's own line is gone with its folder,
  // and the firmware's cache goes so the menu is rebuilt from what is left on the list.
  assert.equal(new TextDecoder().decode(await read(card, "etc/library/list")), "00112233-4455-6677-8899-aabbccddeeff\n");
  await assert.rejects(async () => read(card, "usr/0/library.cache"), /no file/);
  assert.deepEqual(await flamStories(card), []);
});

test("the stories the flam keeps are left on its list", async () => {
  const card = await flamCard();
  await seed(card, "etc/library/list", new TextEncoder().encode(`00112233-4455-6677-8899-aabbccddeeff\n${SECOND}\n`));
  await installFlam(await pack(flamEntries()), card);
  await storeStory(card, SECOND, "Le Louvre");
  assert.deepEqual((await flamStories(card)).map((story) => story.uuid), [UUID_TEXT, SECOND]);

  await deleteFlamStory(card, UUID_TEXT);
  assert.deepEqual(
    (await flamStories(card)).map((story) => [story.uuid, story.title]),
    [[SECOND, "Le Louvre"]],
  );
  assert.equal(
    new TextDecoder().decode(await read(card, "etc/library/list")),
    `00112233-4455-6677-8899-aabbccddeeff\n${SECOND}\n`,
  );
});

test("a flam story folder is found whatever case the card spells it in", async () => {
  const card = await flamCard();
  const spelled = UUID_TEXT.toUpperCase();
  await seed(card, `str/${spelled}/version`, new TextEncoder().encode("1"));
  assert.equal(await deleteFlamStory(card, UUID_TEXT), spelled);
  assert.deepEqual(await held(await card.getDirectoryHandle("str")), []);
});

test("a story the flam does not hold is left alone, list and all", async () => {
  const card = await flamCard();
  // FOREIGN is on the list but holds no folder: the folder is looked for first, so a story
  // this page cannot find does not rewrite the list behind it.
  await assert.rejects(async () => deleteFlamStory(card, FOREIGN), /holds no story/);
  assert.equal(new TextDecoder().decode(await read(card, "etc/library/list")), "00112233-4455-6677-8899-aabbccddeeff\n");
  await assert.rejects(async () => deleteFlamStory(card, "not-a-story-id"), CardError);
  await assert.rejects(async () => deleteFlamStory(new FakeFolder("SD"), UUID_TEXT), /not a mounted Flam/);
});

test("the lunii stories are the ones its own list names", async () => {
  const card = await luniiCard();
  await installLunii(await pack(luniiEntries()), card);

  // `.pi` holds two uuids; only the story this page wrote has a folder under `.content`.
  const stories = await luniiStories(card);
  assert.deepEqual(stories.map((story) => [story.uuid, story.folder]), [[UUID_TEXT, FOLDER]]);
  const content = await card.getDirectoryHandle(".content");
  assert.equal(
    stories[0].bytes,
    await heldBytes(await content.getDirectoryHandle(FOLDER)),
  );
});

test("a lunii story is named by the story lists", async () => {
  const card = await luniiCard();
  await installLunii(await pack(luniiEntries()), card);
  assert.equal((await luniiStories(card, { [UUID_TEXT]: "Le trésor" }))[0].title, "Le trésor");
  assert.equal((await luniiStories(card))[0].title, "");
});

test("a lunii story saved off the card is the pack it was written from", async () => {
  const card = await luniiCard();
  const entries = luniiEntries();
  await installLunii(await pack(entries), card);

  const saved = await saveLuniiStory(card, UUID_TEXT);
  assert.equal(saved.name, `story.lunii.${FOLDER}.plain.pk`);
  const back = new Map((await readZip(saved.bytes)).map((entry) => [entry.name, entry.data]));
  assert.deepEqual([...back.keys()], [
    "li.plain",
    "ni",
    "nm",
    ...[...STEMS].sort().map((stem) => `rf/000/${stem.toUpperCase()}.bmp`),
    "ri.plain",
    ...[...STEMS].sort().map((stem) => `sf/000/${stem.toUpperCase()}.mp3`),
    "si.plain",
    "uuid.bin",
  ]);
  const plain = Object.fromEntries(entries);
  for (const [name, data] of back) {
    // The card's names are the pack's, but for the eight characters of a media uuid.
    const want = name === "uuid.bin" ? UUID : plain[name.toLowerCase()];
    assert.equal(hex(data), hex(want), name);
  }
  assert.equal(back.has("bt"), false, "the card's own save slot came along");
  assert.equal(Buffer.from(saved.bytes).includes(Buffer.from(DEVICE_KEY)), false, "the card's key is in the pack");
});

test("a lunii story saved off one card installs on another", async () => {
  const first = await luniiCard();
  await installLunii(await pack(luniiEntries()), first);
  const saved = await saveLuniiStory(first, UUID_TEXT);

  const second = await luniiCard({ key: SECOND_KEY });
  assert.equal(await installLunii(saved, second), FOLDER);
  const ri = await read(second, `.content/${FOLDER}/ri`);
  assert.equal(hex(await read(second, `.content/${FOLDER}/bt`)), hex(teaEncrypt(ri.subarray(0, 0x40), SECOND_KEY)));
  assert.notEqual(
    hex(await read(first, `.content/${FOLDER}/bt`)),
    hex(await read(second, `.content/${FOLDER}/bt`)),
    "the second card was given the first card's save slot",
  );
});

test("a folder that is not a mounted lunii gives no story list", async () => {
  const root = new FakeFolder("SD");
  await assert.rejects(async () => luniiStories(root), /not a mounted Lunii/);
  await assert.rejects(async () => saveLuniiStory(root, UUID_TEXT), /not a mounted Lunii/);
  await assert.rejects(async () => saveLuniiStory(await luniiCard(), FOREIGN), /holds no story/);
});

test("a story taken off the lunii takes its record off the list with it", async () => {
  const card = await luniiCard();
  await seed(card, ".pi.hidden", OTHER);
  await installLunii(await pack(luniiEntries()), card);
  assert.equal(hex(await read(card, ".pi")).length, 64, "the card's own record and the one this page added");

  assert.equal(await deleteLuniiStory(card, UUID_TEXT), FOLDER);
  assert.deepEqual(await held(await card.getDirectoryHandle(".content")), []);
  // Only the record this page added came off: the card's own record and its hidden list are
  // the device's, and a story the menu still names is worse than one it no longer names.
  assert.equal(hex(await read(card, ".pi")), hex(OTHER));
  assert.equal(hex(await read(card, ".pi.hidden")), hex(OTHER));
  assert.deepEqual(await luniiStories(card), []);
});

test("a lunii story the card does not hold is left alone, list and all", async () => {
  const card = await luniiCard();
  await assert.rejects(async () => deleteLuniiStory(card, FOREIGN), /holds no story/);
  assert.equal(hex(await read(card, ".pi")), hex(OTHER));
  await assert.rejects(async () => deleteLuniiStory(card, "not-a-story-id"), CardError);
  await assert.rejects(async () => deleteLuniiStory(new FakeFolder("SD"), UUID_TEXT), /not a mounted Lunii/);
});

// A Merlin card: the flat root, and the one file that is its whole menu.

const CARD_BOOK = "Le loup et les sept chevreaux";
const CARD_PARTS = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"];
const OUR_PARTS = ["33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444"];

const text = (value) => new TextEncoder().encode(value);

/** A card as the device left it: its own files at the root, and a story already on it. */
async function merlinCard({ onlyRoot = false, broken = false } = {}) {
  const root = new FakeFolder("MERLIN");
  await seed(root, "sleep.cfg", text("the device made this"));
  await seed(root, "wifi.cfg", text("the device made this"));
  await seed(root, "default/sleep.mp3", text("the device made this"));
  const card = new Playlist();
  const book = card.folder(card.add(0, KIND_ROOT, "Root").id, CARD_BOOK);
  for (const [at, name] of CARD_PARTS.entries()) {
    card.audio(book.id, `Partie ${at + 1}`, name).addTime = 1_700_000_000 + at;
    await seed(root, `${name}.mp3`, text(`mp3-${name}`));
  }
  const menu = broken ? text("not a whole record") : card.bytes();
  await seed(root, "playlist.bin", onlyRoot ? menu.subarray(0, RECORD_SIZE) : menu);
  return root;
}

/** The records the export writes for one story: a root, the book, one record per part. */
function ourPlaylist(items = []) {
  const card = new Playlist(items);
  const root = card.root() ?? card.add(0, KIND_ROOT, "Root");
  const book = card.folder(root.id, "Calico Jack");
  for (const [at, name] of OUR_PARTS.entries()) {
    card.audio(book.id, `Part ${at + 1}`, name).addTime = 1_800_000_000 + at;
  }
  return card;
}

/** The zip the export writes: the card's files flat, its playlist, and the note for a copy by hand. */
async function merlinPack(playlist, extra = {}) {
  const entries = [
    { name: "playlist.bin", data: playlist.bytes() },
    { name: "IMPORT.txt", data: text(IMPORT_NOTE) },
  ];
  for (const name of OUR_PARTS) {
    entries.push({ name: `${name}.mp3`, data: text(`mp3-${name}`) });
    entries.push({ name: `${name}.jpg`, data: text(`jpg-${name}`) });
  }
  for (const [name, data] of Object.entries(extra)) entries.push({ name, data: text(data) });
  return { name: "calico-jack-merlin.zip", bytes: await writeZip(entries) };
}

const sendOnto = async (card, extra = {}, playlist = null) =>
  installMerlin(await merlinPack(playlist ?? ourPlaylist(), extra), card);

const menuOf = async (card) => readPlaylist(await read(card, "playlist.bin"));

test("a card is the one carrying the menu the device reads", async () => {
  assert.equal(await cardMachine(await merlinCard()), "merlin");

  const stick = new FakeFolder("USB");
  await seed(stick, "notes.txt", text("x"));
  assert.equal(await cardMachine(stick), null);

  const broken = new FakeFolder("BROKEN");
  await seed(broken, "playlist.bin", text("not a whole record"));
  assert.equal(await cardMachine(broken), null, "a file the device cannot read is not a card's menu");

  const menu = new FakeFolder("MENU");
  await seed(
    menu,
    "playlist.bin",
    packRecord({ id: 1, parent: 0, order: 0, kind: KIND_FOLDER, title: "Contes" }),
  );
  assert.equal(await cardMachine(menu), null, "a playlist with no root record is not a card's menu");
});

test("the story's records join the card's own", async () => {
  const card = await merlinCard();
  const before = await menuOf(card);

  await sendOnto(card);

  const written = await menuOf(card);
  assert.equal(written.length, before.length + 1 + OUR_PARTS.length);
  assert.deepEqual(written.slice(1, before.length), before.slice(1), "the card's own come back as they were");
  assert.equal(written[0].children, before[0].children + 1, "the card's root gained our story");

  const [book, ...parts] = written.slice(before.length);
  assert.equal(book.title, "Calico Jack");
  assert.equal(book.parent, before[0].id, "our story hangs under the card's own root");
  assert.equal(book.order, 1, "and after the story the card already held");
  assert.equal(book.children, OUR_PARTS.length);
  assert.deepEqual(
    parts.map((part) => part.parent),
    [book.id, book.id],
  );
  assert.deepEqual(
    parts.map((part) => part.order),
    [0, 1],
  );
  assert.deepEqual(
    parts.map((part) => part.name),
    OUR_PARTS,
  );
  assert.equal(new Set(written.map((item) => item.id)).size, written.length, "no two records share an id");
});

test("a playlist written over the card's own is installed as it stands", async () => {
  const card = await merlinCard();
  const own = await menuOf(card);
  const before = own.map((item) => ({ ...item }));

  await sendOnto(card, {}, ourPlaylist(own));

  const written = await menuOf(card);
  assert.equal(written.length, before.length + 1 + OUR_PARTS.length);
  assert.deepEqual(written.slice(1, before.length), before.slice(1), "the card's own records appear once each");
  assert.equal(written[0].children, before[0].children + 1, "and the merged file already counted ours");
});

test("a card holding nothing but its root still takes the story", async () => {
  const card = await merlinCard({ onlyRoot: true });

  await sendOnto(card);

  const written = await menuOf(card);
  assert.deepEqual(
    written.map((item) => item.title),
    ["Root", "Calico Jack", "Part 1", "Part 2"],
  );
  assert.equal(written[1].order, 0);
});

test("the card files land at its root and the note for a copy by hand stays off it", async () => {
  const card = await merlinCard();

  await sendOnto(card);

  for (const name of OUR_PARTS) {
    assert.equal(hex(await read(card, `${name}.mp3`)), hex(text(`mp3-${name}`)));
    assert.equal(hex(await read(card, `${name}.jpg`)), hex(text(`jpg-${name}`)));
  }
  const names = await held(card);
  for (const left of ["IMPORT.txt", "playlist.bin.new", "playlist.bin.bak"]) {
    assert.ok(!names.includes(left), `${left} was left on the card`);
  }
});

test("the files the device made are left alone", async () => {
  const card = await merlinCard();
  const kept = { "sleep.cfg": hex(await read(card, "sleep.cfg")), "wifi.cfg": hex(await read(card, "wifi.cfg")) };

  await sendOnto(card);

  assert.equal(hex(await read(card, "sleep.cfg")), kept["sleep.cfg"]);
  assert.equal(hex(await read(card, "wifi.cfg")), kept["wifi.cfg"]);
  assert.equal(hex(await read(card, "default/sleep.mp3")), hex(text("the device made this")));
});

test("the install names the story it added", async () => {
  assert.equal(await sendOnto(await merlinCard()), "Calico Jack");
});

test("a pack naming a file the device made is refused", async () => {
  await assert.rejects(async () => sendOnto(await merlinCard(), { "sleep.cfg": "ours" }), /the device made/);
  await assert.rejects(
    async () => sendOnto(await merlinCard(), { "SLEEP.CFG": "ours" }),
    /the device made/,
    "the device's own names are refused whatever their case",
  );
});

test("a pack naming a file the card already holds is refused", async () => {
  const card = await merlinCard();
  await assert.rejects(() => sendOnto(card, { [`${CARD_PARTS[0]}.mp3`]: "ours" }), /already on the card/);
  assert.equal(hex(await read(card, `${CARD_PARTS[0]}.mp3`)), hex(text(`mp3-${CARD_PARTS[0]}`)));
});

test("a pack holding a folder is refused", async () => {
  await assert.rejects(async () => sendOnto(await merlinCard(), { "audios/one.mp3": "ours" }), /a Merlin card has none/);
});

test("a card file name the device cannot hold is refused", async () => {
  const long = `${"x".repeat(MAX_NAME + 1)}.mp3`;
  await assert.rejects(async () => sendOnto(await merlinCard(), { [long]: "ours" }), /is over 57 characters/);
});

test("a pack with no playlist is refused", async () => {
  const pack = { name: "story.zip", bytes: await writeZip([{ name: `${OUR_PARTS[0]}.mp3`, data: text("mp3") }]) };
  await assert.rejects(async () => installMerlin(pack, await merlinCard()), /missing from the pack/);
});

test("a pack whose menu the device cannot read is refused by name", async () => {
  const pack = { name: "story.zip", bytes: await writeZip([{ name: "playlist.bin", data: text("not a whole record") }]) };
  await assert.rejects(
    async () => installMerlin(pack, await merlinCard()),
    /story\.zip: .*not a whole number of records/,
  );
});

test("a card that is not a card refuses the pack", async () => {
  const stick = new FakeFolder("USB");
  await seed(stick, "notes.txt", text("x"));
  await assert.rejects(async () => installMerlin(await merlinPack(ourPlaylist()), stick), /not a mounted Merlin/);
  await assert.rejects(
    async () => installMerlin(await merlinPack(ourPlaylist()), await merlinCard({ broken: true })),
    /not a mounted Merlin/,
    "a card whose menu cannot be read is not a card",
  );
});

test("a card left with the wreck of an interrupted write is refused", async () => {
  const card = await merlinCard();
  await seed(card, "playlist.bin.new", text("half a menu"));
  await assert.rejects(() => sendOnto(card), /interrupted write/);
});

test("a menu the card will not take takes its media back off the card", async () => {
  const card = await merlinCard();
  const before = hex(await read(card, "playlist.bin"));
  const menu = card.files.get("playlist.bin");
  menu.createWritable = async () => {
    throw new Error("Read-only file system");
  };

  await assert.rejects(() => sendOnto(card), /Read-only file system/);

  assert.equal(hex(await read(card, "playlist.bin")), before, "the card's own menu is untouched");
  const names = await held(card);
  for (const name of OUR_PARTS) {
    assert.ok(!names.includes(`${name}.mp3`), "and the story's files are not left on it");
  }
  assert.ok(names.includes(`${CARD_PARTS[0]}.mp3`));
  assert.ok(!names.includes("playlist.bin.bak"), "and the spare is not left behind either");
});

test("a card that answers a different menu gets its own back", async () => {
  const card = await merlinCard();
  const before = hex(await read(card, "playlist.bin"));
  const menu = card.files.get("playlist.bin");
  const writable = menu.createWritable.bind(menu);
  let once = true;
  menu.createWritable = async () => {
    const handle = await writable();
    if (once) {
      once = false;
      handle.close = async () => {
        menu.bytes = text("the card answered something else");
      };
    }
    return handle;
  };

  await assert.rejects(() => sendOnto(card), /the card's own menu is back/);

  assert.equal(hex(await read(card, "playlist.bin")), before);
  const names = await held(card);
  assert.ok(!names.includes("playlist.bin.bak"));
  for (const name of OUR_PARTS) assert.ok(!names.includes(`${name}.mp3`), "its media was taken back too");
});

test("the page tells which machine a picked folder is a card of", async () => {
  assert.equal(await cardMachine(await flamCard()), "flam");
  assert.equal(await cardMachine(await luniiCard()), "lunii");
  assert.equal(await cardMachine(await merlinCard()), "merlin");
  const folder = new FakeFolder("Downloads");
  await seed(folder, "story.pk", new TextEncoder().encode("a pack, not a card"));
  assert.equal(await cardMachine(folder), null);
});
