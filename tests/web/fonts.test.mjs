// The typefaces the page letters its cards with, and which of them it picks for a line.

import assert from "node:assert/strict";
import { test } from "node:test";

const { family, lettered, scriptOf, scriptHere } = await import("../../web/fonts.js");
const { cardPng, captionPng } = await import("../../web/cover.js");
const { installCanvasStub, TEXTS } = await import("./canvas-stub.mjs");

installCanvasStub();

test("the typeface is the one that can write the line", async () => {
  const asked = [
    ["Chapter 1/6", "latin"],
    ["Le lapin", "latin"],
    ["עברית", "latin"],
    ["الفصل ١/٦", "arabic"],
    ["これは私が小さいときに", "chinese"],
    ["一", "chinese"],
    // None of the three carries Hangul, so the line keeps the first typeface.
    ["한국어", "latin"],
  ];
  for (const [line, script] of asked) {
    assert.equal(await scriptOf(line), script, line);
  }
});

test("a line the typeface has no letters for gets no words", async () => {
  await scriptOf("한국어");
  assert.equal(lettered("latin", "한국어"), "");
  // A number is not a word: a card or a caption of one number says nothing.
  assert.equal(lettered("latin", "1/6"), "");
  assert.equal(lettered("latin", ""), "");
  assert.equal(lettered("chinese", "一"), "一");
  assert.equal(lettered("arabic", "الفصل ١/٦"), "الفصل ١/٦");
});

test("the card is lettered with the typeface that can write each of its lines", async () => {
  const from = TEXTS.length;
  await cardPng(
    "الفصل ١/٦",
    "ごんは、村の小川まで出て来ました。",
    null,
    {},
    640,
    480,
    "colour",
    false,
    "第一章",
  );
  const drawn = TEXTS.slice(from).map(([line, , , , , font]) => [line, font]);
  assert.deepEqual(
    drawn.map(([line, font]) => [line, /px (.*)$/.exec(font)[1]]),
    [
      ["الفصل ١/٦", family("arabic")],
      ["第一章", family("chinese")],
      ["ごんは、村の小川まで出て来ました。", family("chinese")],
    ],
  );
});

test("a caption is lettered with the typeface that can write its sentence", async () => {
  const from = TEXTS.length;
  await captionPng("兵十は物置で縄をなっていました。", 640, 480);
  const drawn = TEXTS.slice(from);
  assert.ok(drawn.length);
  for (const [line, , , , , font] of drawn) {
    assert.ok(line, "no empty line is drawn");
    assert.equal(/px (.*)$/.exec(font)[1], family(scriptHere(line)), line);
  }
});

test("a caption the typeface cannot letter draws nothing", async () => {
  const from = TEXTS.length;
  assert.equal(await captionPng("1-2", 640, 480), null);
  assert.equal(TEXTS.length, from, "no line was drawn");
});
