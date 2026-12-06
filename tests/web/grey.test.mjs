// The Lunii's sixteen grey levels: which shade lands where, and which pictures get flattened.

import assert from "node:assert/strict";
import { test } from "node:test";

import { DRAWS, FILLS, FLATTENS, TEXTS, StubCanvas, installCanvasStub } from "./canvas-stub.mjs";

const {
  CARD_NUMBER_PLACE,
  CARD_TITLE_PLACE,
  GREY_LEVELS,
  cardPng,
  coverPng,
  drawPreview,
  greyLevel,
} = await import("../../web/cover.js");

// The desktop build's ffmpeg chain lands on the same sixteen: 255 in fifteen steps.
const LEVELS = Array.from({ length: GREY_LEVELS }, (_, level) => level * 17);

test("every brightness lands on one of the sixteen levels", () => {
  const levels = new Set();
  for (let value = 0; value <= 255; value++) levels.add(greyLevel(value));
  assert.deepEqual([...levels].sort((a, b) => a - b), LEVELS);
  assert.equal(greyLevel(0), 0);
  assert.equal(greyLevel(255), 255);
  // The card's white ground has to stay white: contrast 1.6 pushes it past the
  // ceiling, and the top level is that ceiling.
  assert.equal(greyLevel(240), 255);
  // The levels are set on the contrasted value, so the card's own shades move.
  assert.equal(greyLevel(128), 136);
});

test("a negative reads the other way round, on the same levels", () => {
  const levels = new Set();
  for (let value = 0; value <= 255; value++) levels.add(greyLevel(value, true));
  assert.deepEqual([...levels].sort((a, b) => a - b), LEVELS);
  assert.equal(greyLevel(255, true), 0);
  assert.equal(greyLevel(0, true), 255);
});

test("a Lunii card is flattened, a colour card is left alone", async () => {
  installCanvasStub();

  FLATTENS.length = 0;
  await cardPng("Chapitre 1/6", "il etait une fois", null, "center", 640, 480, "bw");
  assert.deepEqual(FLATTENS.map(([width, height]) => [width, height]), [[640, 480]]);
  assert.deepEqual(FLATTENS[0][2].sort((a, b) => a - b), LEVELS);
  assert.ok(FLATTENS[0][3][0] < FLATTENS[0][3][479], "the ramp starts dark and ends light");

  FLATTENS.length = 0;
  await cardPng("7", "il etait une fois", null, "center", 640, 480, "bw", true);
  assert.deepEqual(FLATTENS[0][2].sort((a, b) => a - b), LEVELS);
  assert.ok(FLATTENS[0][3][0] > FLATTENS[0][3][479], "a negative card starts light");

  FLATTENS.length = 0;
  await cardPng("Chapter 1/6", "once upon a time");
  assert.deepEqual(FLATTENS, [], "a Telmi card keeps its colour");
});

test("a Lunii card with no number paints no ground behind it", async () => {
  installCanvasStub();

  FILLS.length = 0;
  TEXTS.length = 0;
  await cardPng("", "il etait une fois", null, "center", 320, 240, "bw");
  assert.deepEqual(FILLS, [[0, 0, 320, 240, 320, 240]], "the ground behind a number is painted only for a number");
  assert.deepEqual(TEXTS, [], "and a card lettered with nothing writes nothing on it");

  FILLS.length = 0;
  await cardPng("7", "il etait une fois", null, "center", 320, 240, "bw");
  assert.equal(FILLS.length, 2, "a card that carries its number paints the ground behind it");
  assert.equal(FILLS[1][0], 0, "as wide as the screen");
  assert.equal(FILLS[1][2], 320);
});

test("the crop preview is drawn in the card's own colours", async () => {
  installCanvasStub();
  const cover = { width: 600, height: 400, close: () => {} };
  const frame = (width, height) => new StubCanvas(width, height).getContext();

  FILLS.length = 0;
  DRAWS.length = 0;
  FLATTENS.length = 0;
  drawPreview(frame(160, 120), cover, 160, 120, { crop: "center" }, "colour");
  assert.deepEqual(FILLS, [[0, 0, 160, 120, 160, 120]], "the frame is painted over before the cover goes on it");
  assert.equal(DRAWS.length, 1, "and the cover is drawn on top of it");
  assert.deepEqual(FLATTENS, [], "a Telmi preview keeps the cover's colours");

  FLATTENS.length = 0;
  drawPreview(frame(160, 120), cover, 160, 120, { crop: "center" }, "bw");
  assert.deepEqual(FLATTENS.map(([width, height]) => [width, height]), [[160, 120]], "the frame is flattened");
  assert.ok(FLATTENS[0][3][0] < FLATTENS[0][3][119], "and it starts dark, like the card");

  FLATTENS.length = 0;
  drawPreview(frame(160, 120), cover, 160, 120, { crop: "center" }, "bw", true);
  assert.ok(FLATTENS[0][3][0] > FLATTENS[0][3][119], "a negative preview starts light");
});

test("the Lunii cover is flattened too", async () => {
  installCanvasStub();
  const cover = { width: 1000, height: 1500, close: () => {} };

  FLATTENS.length = 0;
  await coverPng(cover, 512, 512, "top", "bw");
  assert.deepEqual(FLATTENS.map(([width, height]) => [width, height]), [[512, 512]]);

  FLATTENS.length = 0;
  await coverPng(cover, 512, 512, "top");
  assert.deepEqual(FLATTENS, []);
});

// The Display page's contrast slider, which moves every shade off the middle the way
// the desktop build's ffmpeg `eq=contrast` does.
test("the contrast slider moves the cover's shades away from the middle", async () => {
  installCanvasStub();
  const cover = { width: 600, height: 400, close: () => {} };

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour");
  assert.deepEqual(FLATTENS, [], "the slider's middle leaves the picture alone");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1.5);
  assert.equal(FLATTENS.length, 1, "the cover is written back once");
  const row = FLATTENS[0][3];
  assert.equal(row[80], 128, "the middle shade does not move");
  assert.ok(row[40] < 64, "a shade below it moves down");
  assert.ok(row[120] > 192, "and a shade above it moves up");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 4);
  assert.deepEqual(FLATTENS[0][3], row, "the drawing stops at the slider's ceiling");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 0.2);
  assert.ok(FLATTENS[0][3][40] > 40, "and at its floor, which pulls the shades back");
});

// The Display page's luminosity slider, which moves every shade the same way the
// desktop build's ffmpeg `eq=brightness` does.
test("the luminosity slider moves the whole cover up or down", async () => {
  installCanvasStub();
  const cover = { width: 600, height: 400, close: () => {} };

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 1);
  assert.deepEqual(FLATTENS, [], "the slider's middle leaves the picture alone");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 1.4);
  const lifted = FLATTENS[0][3];
  assert.ok(lifted[80] > 128, "every shade moves up by the same amount");
  assert.equal(lifted[120], 255, "a shade near the top stops at white");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 0.6);
  const sunk = FLATTENS[0][3];
  assert.ok(sunk[80] < 128, "the other way brings them all down");
  assert.equal(sunk[40], 0, "and a shade near the bottom stops at black");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 1.5);
  const ceiling = FLATTENS[0][3];
  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 3);
  assert.deepEqual(FLATTENS[0][3], ceiling, "the drawing stops at the slider's ceiling");

  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 0.5);
  const floor = FLATTENS[0][3];
  FLATTENS.length = 0;
  await coverPng(cover, 160, 120, "center", "colour", false, 1, 0.1);
  assert.deepEqual(FLATTENS[0][3], floor, "and at its floor");
});

test("a card is contrasted on its cover, before its number and its greys", async () => {
  installCanvasStub();
  const cover = { width: 600, height: 400, close: () => {} };

  FLATTENS.length = 0;
  await cardPng("3", "il etait une fois", cover, "center", 160, 120, "bw", false, "", 1.5);
  assert.equal(FLATTENS.length, 2, "the crop is written back, then the card is flattened");
  assert.deepEqual(FLATTENS[1][2].sort((a, b) => a - b), LEVELS, "the levels are set last");

  FLATTENS.length = 0;
  await cardPng("3", "il etait une fois", null, {}, 160, 120, "bw", false, "", 1.5);
  assert.equal(FLATTENS.length, 1, "a card with no cover has nothing to contrast");
});

test("a card lifts its cover before its number and its greys", async () => {
  installCanvasStub();
  const cover = { width: 600, height: 400, close: () => {} };

  FLATTENS.length = 0;
  await cardPng(
    "3",
    "il etait une fois",
    cover,
    "center",
    160,
    120,
    "bw",
    false,
    "",
    1,
    CARD_NUMBER_PLACE,
    CARD_TITLE_PLACE,
    1.4,
  );
  assert.equal(FLATTENS.length, 2, "the cover is lifted, then the card is flattened");
  assert.deepEqual(FLATTENS[1][2].sort((a, b) => a - b), LEVELS, "the levels are set last");
});
