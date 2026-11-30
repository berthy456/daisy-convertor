// The DAISY 2.02 pack in the browser. Its files are checked against what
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
const { buildDaisyFiles, clock, dur, ncc, npt, prefix, smil, synced } = await import("../../web/daisy2.js");

const decode = (bytes) => new TextDecoder().decode(bytes);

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

const span = (text, begin, end) => ({ text, src: "c.mp3", begin, end });

const metas = (text) =>
  Object.fromEntries(
    parseXml(text)
      .find("meta")
      .map((meta) => [meta.get("name"), meta.get("content")]),
  );

test("the part files are named after the title's letters", () => {
  assert.equal(prefix("Gon Ruby no Kitsune"), "gonrub");
  assert.equal(prefix("Le loup : chapitre 1"), "leloup");
  assert.equal(prefix("ごんぎつね"), "book");
});

test("the times are written the way a DAISY pack writes them", () => {
  assert.equal(clock(1376.0), "00:22:56");
  assert.equal(clock(7.197, true), "00:00:07.197");
  assert.equal(npt(83.5), "npt=83.500s");
  assert.equal(dur(7.197), "7.197s");
});

test("the marks are laid end to end on the chapter's own audio", () => {
  const chapter = { spans: [span("Un loup dormait.", 0.0, 2.0), span("Il rêvait.", 2.0, 5.0)] };
  assert.deepEqual(synced(chapter, () => new Uint8Array()), [
    ["Un loup dormait.", 0.0, 2.0],
    ["Il rêvait.", 2.0, 5.0],
  ]);
});

test("a heading repeated on every clip of its level covers them all", () => {
  const chapter = { spans: [span("Chapitre 1", 0.0, 1.0), span("Chapitre 1", 1.0, 3.0)] };
  assert.deepEqual(synced(chapter, () => new Uint8Array()), [["Chapitre 1", 0.0, 3.0]]);
});

test("a mark without words or length leaves the chapter unsynced", () => {
  const chapter = { spans: [span("Un loup dormait.", 0.0, 2.0), span("", 2.0, 5.0)] };
  assert.deepEqual(synced(chapter, () => new Uint8Array()), []);
});

test("a pause between two marks leaves the second where the pack put it", () => {
  const chapter = {
    segments: [
      { src: "a.mp3", begin: 0.0, end: 5.0 },
      { src: "pause.mp3", begin: 0.0, end: 3.0 },
      { src: "b.mp3", begin: 0.0, end: 4.0 },
    ],
    spans: [
      { text: "Un loup dormait.", src: "a.mp3", begin: 0.0, end: 5.0 },
      { text: "Il rêvait.", src: "b.mp3", begin: 0.0, end: 4.0 },
    ],
  };
  assert.deepEqual(synced(chapter, () => new Uint8Array()), [
    ["Un loup dormait.", 0.0, 5.0],
    ["Il rêvait.", 8.0, 12.0],
  ]);
});

test("the ncc carries the book and its outline", () => {
  const text = ncc(book(), null, [part()], 3, "daisy-convertor 1.6");
  assert.equal(metas(text)["dc:format"], "Daisy 2.02");
  assert.equal(metas(text)["dc:title"], "Le loup et l'agneau");
  assert.equal(metas(text)["dc:creator"], "Jean de La Fontaine");
  assert.equal(metas(text)["dc:publisher"], "ATDO");
  assert.equal(metas(text)["dc:language"], "fr");
  assert.equal(metas(text)["dc:identifier"], "1234567890");
  assert.equal(metas(text)["ncc:generator"], "daisy-convertor 1.6");
  assert.equal(metas(text)["ncc:charset"], "utf-8");
  assert.equal(metas(text)["ncc:totalTime"], "00:00:05");
  assert.equal(metas(text)["ncc:tocItems"], "1");
  assert.equal(metas(text)["ncc:depth"], "1");
  assert.equal(metas(text)["ncc:files"], "3");
  assert.equal(metas(text)["ncc:setInfo"], "1 of 1");
  assert.ok(text.startsWith('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr">'));
  assert.ok(!text.includes("ncc:narrator"), "no narrator, no ncc:narrator");
});

test("the ncc holds the book's text under the heading it was read over", () => {
  const text = ncc(book(), null, [part()], 3, "daisy-convertor");
  assert.match(text, /<h1 class="title">Le loup et l'agneau<\/h1>/);
  assert.match(text, /<h2 id="louph1">\n      <a href="loup001\.smil#loup001">Un loup<\/a>\n    <\/h2>/);
  assert.match(text, /<p id="loup001p1">Un loup dormait\.<\/p>/);
  assert.match(text, /<p id="loup001p2">Il rêvait\.<\/p>/);
});

test("the front matter is a part of its own, ahead of the chapters", () => {
  const front = part({ stem: "loup0000", title: "Le loup et l'agneau", heading: "louph0", audio: "loup0000.mp3", smil: "loup0000.smil", paragraphs: [], marks: [] });
  const text = ncc(book(), front, [part()], 5, "daisy-convertor");
  assert.equal(metas(text)["ncc:depth"], "2");
  assert.match(text, /<h1 class="title" id="louph0">\n      <a href="loup0000\.smil#loup0000">Le loup et l'agneau<\/a>\n    <\/h1>/);
});

test("the smil cuts the audio at the words the ncc holds", () => {
  const text = smil(part(), "daisy-convertor");
  assert.equal(metas(text)["ncc:timeInThisSmil"], "00:00:05.000");
  assert.match(text, /<seq id="loup001" dur="5\.000s">/);
  assert.match(text, /<par id="loup001p1">\n        <audio src="loup001\.mp3" clip-begin="npt=0\.000s" clip-end="npt=2\.000s" \/>\n        <text src="ncc\.html#loup001p1" \/>\n      <\/par>/);
  // The last paragraph holds to the end of the audio, so its tail is not left silent.
  assert.match(text, /<par id="loup001p2">\n        <audio src="loup001\.mp3" clip-begin="npt=2\.000s" clip-end="npt=5\.000s" \/>/);
});

test("a chapter that cannot be timed is one clip with no text beside it", () => {
  const text = smil(part({ marks: [], paragraphs: ["Un loup dormait."] }), "daisy-convertor");
  assert.match(text, /<par id="loup001p1">\n        <audio src="loup001\.mp3" clip-begin="npt=0\.000s" clip-end="npt=5\.000s" \/>\n      <\/par>/);
  assert.ok(!text.includes("<text"), "no sync, no text anchor");
});

test("the pack the page writes is a DAISY pack the page can read back", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const { dirName, files } = await buildDaisyFiles(entries, () => {}, { version: "1.6" });
  const before = extractBook(entries);
  const written = extractBook(files);

  assert.equal(dirName, "ごんぎつね");
  assert.equal(written.title, before.title);
  assert.deepEqual(written.chapters.map((chapter) => chapter.title), before.chapters.map((chapter) => chapter.title));

  const names = files.map((file) => file.name.split("/").pop());
  assert.equal(names.filter((name) => name.endsWith(".mp3")).length, before.chapters.length + 1);
  assert.equal(names.filter((name) => name.endsWith(".smil")).length, before.chapters.length + 1);
  assert.ok(names.includes("ncc.html"));

  const nccText = decode(files.find((file) => file.name.endsWith("ncc.html")).data);
  assert.equal(metas(nccText)["ncc:tocItems"], String(before.chapters.length));
  assert.equal(metas(nccText)["ncc:depth"], "2");
  assert.equal(metas(nccText)["ncc:files"], String(files.length));
});

test("every smil points at an audio file and a paragraph the ncc holds", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const { files } = await buildDaisyFiles(entries, () => {}, { version: "1.6" });
  const names = new Set(files.map((file) => file.name.split("/").pop()));
  const ids = new Set(
    parseXml(decode(files.find((file) => file.name.endsWith("ncc.html")).data))
      .find("p")
      .map((p) => p.get("id")),
  );
  for (const file of files.filter((entry) => entry.name.endsWith(".smil"))) {
    const root = parseXml(decode(file.data));
    for (const audio of root.find("audio")) {
      assert.ok(names.has(audio.get("src")), `${file.name} points at a missing ${audio.get("src")}`);
    }
    for (const text of root.find("text")) {
      assert.ok(ids.has(text.get("src").split("#")[1]), `${file.name} points at a paragraph the ncc does not hold`);
    }
  }
});

test("a part the user drops is left out, and the rest keep their order", async () => {
  const entries = await readZip(new Uint8Array(await readFile(PACK)));
  const before = extractBook(entries);
  const { files } = await buildDaisyFiles(entries, () => {}, { version: "1.6", drop: [2] });
  const nccText = decode(files.find((file) => file.name.endsWith("ncc.html")).data);
  const kept = before.chapters.filter((_, k) => k !== 1);

  assert.equal(metas(nccText)["ncc:tocItems"], String(kept.length));
  assert.deepEqual(extractBook(files).chapters.map((chapter) => chapter.title), kept.map((chapter) => chapter.title));
  const headings = parseXml(nccText)
    .find("h2")
    .map((heading) => (heading.find("a")[0]?.children ?? []).map((child) => child.value ?? "").join(""));
  assert.deepEqual(headings, kept.map((chapter) => chapter.title));
});
