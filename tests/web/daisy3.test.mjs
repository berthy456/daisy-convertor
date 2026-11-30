// The DAISY 3 pack in the browser. Its files are checked against what
// src/daisy2telmi/daisy_writer.py writes, because the two builds have to hand the
// same layout to the same player.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const PACK = join(ROOT, "gon-ruby-mp3.zip");

const { readZip } = await import("../../web/zip.js");
const { extractBook } = await import("../../web/daisy.js");
const { parseXml } = await import("../../web/xml.js");
const { buildDaisy3Files, dtbook, identifier, ncx, opf, smil3 } = await import("../../web/daisy3.js");

const decode = (bytes) => new TextDecoder().decode(bytes);
const xml = (text) => parseXml(text);

const book = (overrides = {}) => ({
  title: "Le loup et l'agneau",
  author: "Jean de La Fontaine",
  narrator: "",
  publisher: "ATDO",
  language: "fr",
  identifier: "1234567890",
  source: "",
  chapters: [],
  frontMatter: [],
  ...overrides,
});

const part = (overrides = {}) => ({
  stem: "loup001",
  title: "Un loup",
  heading: "louph1",
  audio: "loup001.mp3",
  smil: "loup001.smil",
  duration: 5.0,
  elapsed: 0.0,
  paragraphs: ["Un loup dormait.", "Il rêvait."],
  marks: [
    ["Un loup dormait.", 0.0, 2.0],
    ["Il rêvait.", 2.0, 5.0],
  ],
  ...overrides,
});

const metas = (text) =>
  Object.fromEntries(
    xml(text)
      .find("meta")
      .map((meta) => [meta.get("name"), meta.get("content")]),
  );

const dcFields = (text) =>
  Object.fromEntries(
    xml(text)
      .find("dc-metadata")[0]
      .children.map((element) => [element.tagName.replace("dc:", ""), element.children[0]?.value ?? ""]),
  );

test("the package document lists every file the pack is made of", () => {
  const root = xml(opf(book(), null, [part()], "loup.xml", "loup.ncx", "loup", "daisy-convertor 1.6"));
  assert.equal(root.tagName, "package");
  assert.equal(root.get("unique-identifier"), "dtb:uid");
  const items = Object.fromEntries(root.find("item").map((i) => [i.get("href"), i.get("media-type")]));
  assert.deepEqual(items, {
    "loup.ncx": "application/x-dtbncx+xml",
    "loup.xml": "application/x-dtbook+xml",
    "loup001.smil": "application/smil+xml",
    "loup001.mp3": "audio/mpeg",
  });
  assert.deepEqual(
    root.find("itemref").map((ref) => ref.get("idref")),
    ["text"],
  );
});

test("the package names the book's own identifier, or this tool's mark on it", () => {
  assert.equal(dcFields(opf(book(), null, [part()], "loup.xml", "loup.ncx", "loup", "g"))["Identifier"], "1234567890");
  assert.equal(
    dcFields(opf(book({ identifier: "" }), null, [part()], "loup.xml", "loup.ncx", "leloup", "g"))["Identifier"],
    "daisy-convertor-leloup",
  );
  assert.equal(identifier(book(), "loup"), "1234567890");
});

test("the package says which book it is and who reads it", () => {
  const text = opf(book({ narrator: "Voix ATDO" }), null, [part()], "loup.xml", "loup.ncx", "loup", "daisy-convertor 1.6");
  const dc = dcFields(text);
  assert.equal(dc["Title"], "Le loup et l'agneau");
  assert.equal(dc["Creator"], "Jean de La Fontaine");
  assert.equal(dc["Publisher"], "ATDO");
  assert.equal(dc["Language"], "fr");
  assert.equal(dc["Format"], "ANSI/NISO Z39.86-2005");
  assert.equal(metas(text)["dtb:narrator"], "Voix ATDO");
});

test("the outline gives one navPoint per chapter, pointing at its smil", () => {
  const second = part({ stem: "loup002", audio: "loup002.mp3", smil: "loup002.smil" });
  const root = xml(ncx(book(), null, [part(), second], "g"));
  const points = root.find("navPoint");
  assert.deepEqual(
    points.map((point) => point.get("class")),
    ["h1", "h1"],
  );
  assert.deepEqual(
    points.map((point) => point.get("playOrder")),
    ["1", "2"],
  );
  assert.deepEqual(
    points.map((point) => point.find("text")[0].children[0].value),
    ["Un loup", "Un loup"],
  );
  assert.deepEqual(
    points.map((point) => point.get("src") ?? point.find("content")[0].get("src")),
    ["loup001.smil#loup001", "loup002.smil#loup002"],
  );
  assert.equal(root.get("xml:lang"), "fr");
});

test("the front matter is said in the outline's header, not as a chapter", () => {
  const front = part({ stem: "loup0000", audio: "loup0000.mp3", smil: "loup0000.smil" });
  const root = xml(ncx(book(), front, [part()], "g"));
  const clip = root.find("docTitle")[0].find("audio")[0];
  assert.equal(clip.get("src"), "loup0000.mp3");
  assert.equal(clip.get("clipBegin"), "00:00:00.000");
  assert.equal(clip.get("clipEnd"), "00:00:05.000");
  assert.equal(root.find("navPoint").length, 1);
  assert.equal(root.find("docAuthor")[0].find("text")[0].children[0].value, "Jean de La Fontaine");
});

test("the dtbook holds the book's words, each anchored for the audio read over it", () => {
  const root = xml(dtbook(book(), [part()], "g"));
  assert.equal(root.get("version"), "2005-3");
  assert.equal(root.get("xml:lang"), "fr");
  const paragraphs = root.find("p");
  assert.deepEqual(
    paragraphs.map((p) => p.children[0].value),
    ["Un loup dormait.", "Il rêvait."],
  );
  assert.deepEqual(
    paragraphs.map((p) => p.get("id")),
    ["loup001p1", "loup001p2"],
  );
  assert.deepEqual(
    paragraphs.map((p) => p.get("smilref")),
    ["loup001.smil#loup001p1", "loup001.smil#loup001p2"],
  );
  assert.equal(root.find("doctitle")[0].children[0].value, "Le loup et l'agneau");
  assert.equal(root.find("docauthor")[0].children[0].value, "Jean de La Fontaine");
});

test("the smil anchors its words in the dtbook", () => {
  const pairs = xml(smil3(part(), "loup.xml", "g")).find("par");
  assert.deepEqual(
    pairs.map((pair) => pair.find("text")[0].get("src")),
    ["loup.xml#loup001p1", "loup.xml#loup001p2"],
  );
  const clips = pairs.map((pair) => pair.find("audio")[0]);
  assert.deepEqual(
    clips.map((clip) => clip.get("clipBegin")),
    ["00:00:00.000", "00:00:02.000"],
  );
  assert.deepEqual(
    clips.map((clip) => clip.get("clipEnd")),
    ["00:00:02.000", "00:00:05.000"],
  );
});

test("a chapter that cannot be timed still gets one clip", () => {
  const pair = xml(smil3(part({ marks: [], paragraphs: [] }), "loup.xml", "g")).find("par")[0];
  assert.equal(pair.find("text").length, 0);
  assert.equal(pair.find("audio")[0].get("clipBegin"), "00:00:00.000");
  assert.equal(pair.find("audio")[0].get("clipEnd"), "00:00:05.000");
});

test("the DAISY 3 pack the page writes reads back as the book it came from", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const { dirName, files } = await buildDaisy3Files(entries, () => {}, { version: "1.6" });
  const before = extractBook(entries);
  const written = extractBook(files);

  assert.equal(dirName, "ごんぎつね");
  assert.equal(written.title, before.title);
  assert.deepEqual(written.chapters.map((chapter) => chapter.title), before.chapters.map((chapter) => chapter.title));
  assert.deepEqual(written.chapters.map((chapter) => chapter.body), before.chapters.map((chapter) => chapter.body));

  const names = files.map((file) => file.name.split("/").pop());
  assert.ok(names.includes("book.opf"));
  assert.ok(names.includes("book.ncx"));
  assert.ok(names.includes("book.xml"));
  assert.equal(names.filter((name) => name.endsWith(".mp3")).length, before.chapters.length + 1);
  assert.equal(names.filter((name) => name.endsWith(".smil")).length, before.chapters.length + 1);

  const outline = decode(files.find((file) => file.name.endsWith(".ncx")).data);
  assert.equal(metas(outline)["dtb:depth"], "1");
});

test("every smil points at an audio file and a paragraph the dtbook holds", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const { files } = await buildDaisy3Files(entries, () => {}, { version: "1.6" });
  const names = new Set(files.map((file) => file.name.split("/").pop()));
  const ids = new Set(
    parseXml(decode(files.find((file) => file.name.endsWith(".xml")).data))
      .find("p")
      .map((p) => p.get("id")),
  );
  for (const file of files.filter((entry) => entry.name.endsWith(".smil"))) {
    const root = parseXml(decode(file.data));
    for (const audio of root.find("audio")) {
      assert.ok(names.has(audio.get("src")), `${file.name} points at a missing ${audio.get("src")}`);
    }
    for (const text of root.find("text")) {
      assert.ok(ids.has(text.get("src").split("#")[1]), `${file.name} points at a paragraph the dtbook does not hold`);
    }
  }
});

test("a part the user drops is left out, and the rest keep their order", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const before = extractBook(entries);
  const { files } = await buildDaisy3Files(entries, () => {}, { version: "1.6", drop: [2] });
  const kept = before.chapters.filter((_, k) => k !== 1);
  const outline = decode(files.find((file) => file.name.endsWith(".ncx")).data);

  assert.equal(parseXml(outline).find("navPoint").length, kept.length);
  assert.deepEqual(extractBook(files).chapters.map((chapter) => chapter.title), kept.map((chapter) => chapter.title));
});
