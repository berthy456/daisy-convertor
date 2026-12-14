// Node test runner suite for the browser modules: node --test tests/web/

import assert from "node:assert/strict";
import { readFile, mkdtemp, access } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const PACK = join(ROOT, "gon-ruby-mp3.zip");

const { readZip, writeZip } = await import("../../web/zip.js");
const { extractBook } = await import("../../web/daisy.js");
const { buildStoryFiles, buildStoryZip, pausePoints, partTitle } = await import("../../web/convert.js");
const { buildDaisyZip } = await import("../../web/daisy2.js");
const { buildNodes, buildNotes, normalizeFileName, slugify, storyDirName, storyUuid } = await import("../../web/telmi.js");
const { mp3Frames, trimFrames } = await import("../../web/mp3.js");
const { findStoryCover } = await import("../../web/story.js");
const { cardWords, screen } = await import("../../web/cover.js");
const { lettered, scriptHere } = await import("../../web/fonts.js");
const { chapterWords } = await import("../../web/i18n.js");

const { DRAWS, FILLS, FILL_INK, installCanvasStub } = await import("./canvas-stub.mjs");

installCanvasStub();

async function pack(name) {
  return readZip(new Uint8Array(await readFile(join(ROOT, name))));
}

// The Rachel pack is a copyrighted sample kept out of the repository, so CI
// only has the gon pack.
async function present(name) {
  try {
    await access(join(ROOT, name));
    return true;
  } catch {
    return false;
  }
}

test("folder naming reproduces a real published Telmi story", () => {
  assert.equal(
    storyDirName("La reine des pirates", "fffffd-19d14f92f57", 0, ""),
    "_00_La reine des pirates_fffffd-19d14f92f57",
  );
});

test("a title that normalizes to nothing takes the pack's own name", () => {
  assert.equal(storyDirName("ごんぎつね", "8f2c-44", 0, "", "gon-ruby-mp3"), "_00_gon-ruby-mp3_8f2c-44");
  assert.equal(storyDirName("ごんぎつね", "8f2c-44"), "_00_story_8f2c-44");
});

test("normalising and slugifying match Telmi-Sync's Strings.js", () => {
  // Values taken from the Python implementation, which was diffed against Strings.js.
  assert.equal(normalizeFileName("L'île  à   Vélo!!"), "L ile a Velo ");
  assert.equal(slugify("  Wesh  la fée 1234 "), "-wesh-la-fee-1234-");
  assert.equal(normalizeFileName("ごんぎつね"), " ");
  assert.equal(slugify("ごんぎつね"), "-");
});

test("the uuid matches the command line converter", async () => {
  const book = extractBook(await pack("gon-ruby-mp3.zip"));
  assert.equal(await storyUuid(book), "fe3ea2d2-4b0d-55eb-b18a-9a4d143ae318");
});

test("the outline splits on top-level chapters", async () => {
  const book = extractBook(await pack("gon-ruby-mp3.zip"));
  assert.equal(book.title, "ごんぎつね");
  assert.equal(book.chapters.length, 6);
  assert.deepEqual(book.chapters.map((c) => c.segments.length), [9, 5, 4, 3, 2, 2]);
  assert.equal(book.frontMatter.length, 1);
});

test("the cut levels follow the marks the pack itself carries", async () => {
  const entries = await pack("gon-ruby-mp3.zip");
  assert.equal(extractBook(entries, "chapter").chapters.length, 6);
  assert.equal(extractBook(entries, "paragraph").chapters.length, 25);
  assert.equal(extractBook(entries, "sentence").chapters.length, 213);
  assert.throws(() => extractBook(entries, "verse"), /unknown cut level/);
});

test("a part carries the words the pack read over it", async () => {
  const entries = await pack("gon-ruby-mp3.zip");
  const sentences = extractBook(entries, "sentence");
  assert.deepEqual(sentences.chapters.slice(0, 2).map((part) => part.text), ["一", "1"]);
  assert.ok(sentences.chapters[2].text.startsWith("これは、私（わたし）"), sentences.chapters[2].text);
  // A chapter card shows the first real sentence, not the section number read out before it.
  assert.ok(extractBook(entries, "chapter").chapters[0].text.startsWith("これは、私（わたし）"));
});

test("a sentence-cut part knows the chapter it was read under", async () => {
  const entries = await pack("gon-ruby-mp3.zip");
  const sentences = extractBook(entries, "sentence").chapters;
  const chapters = extractBook(entries, "chapter").chapters;
  const owners = sentences.map((part) => part.chapter);
  assert.deepEqual(
    [...new Set(owners)],
    chapters.map((_, index) => index),
    "the book's own chapters, in the order they play",
  );
  assert.equal(
    owners.filter((value, index) => index === 0 || value !== owners[index - 1]).length,
    chapters.length,
    "a chapter's sentences stay together in the list",
  );
  assert.equal(sentences[0].chapterTitle, chapters[0].title);
  assert.deepEqual(
    chapters.map((part) => part.chapter),
    chapters.map((_, index) => index),
    "at chapter level a part is its own chapter",
  );
});

test("a card below chapter level plays the opening seconds of its part", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "paragraph",
    autoplay: true,
    pauseAfter: "paragraph",
  });
  const bytes = new Map(story.files.map((file) => [file.name.replace(`${story.dirName}/`, ""), file.data.length]));

  // A paragraph runs about a minute, so the card clip is a fraction of its part.
  assert.ok(bytes.get("audios/c0.mp3") > 0);
  assert.equal(bytes.get("audios/c0.mp3") < bytes.get("audios/s0.mp3"), true);
  assert.equal(story.files.filter((file) => file.name.includes("/audios/c")).length, story.book.chapters.length);
});

test("a part shorter than the card clip is not stored twice", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "sentence",
    autoplay: true,
    pauseAfter: "sentence",
  });
  const nodes = JSON.parse(new TextDecoder().decode(story.files.find((file) => file.name.endsWith("nodes.json")).data));
  const cards = story.book.chapters.map((_, k) => nodes.stages[`m${k}`].audio);

  assert.ok(cards.every((audio) => audio !== null), "every card should have sound to navigate by");
  // The first sentence lasts under three seconds, so its card plays the part itself.
  assert.equal(cards[0], "s0.mp3");
  assert.equal(story.files.some((file) => file.name.endsWith("/audios/c0.mp3")), false);
  assert.ok(story.files.filter((file) => file.name.includes("/audios/c")).length < story.book.chapters.length);
});

test("a chapter card can play its part's opening instead of a recorded clip", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  let asked = 0;
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "chapter",
    cardAudioSource: "snippet",
    cardAudio: async () => {
      asked += 1;
      return silent;
    },
  });
  const bytes = new Map(story.files.map((file) => [file.name.replace(`${story.dirName}/`, ""), file.data.length]));

  assert.equal(asked, 0, "no recorded clip is asked for");
  assert.ok(bytes.get("audios/c0.mp3") > 0);
  assert.equal(bytes.get("audios/c0.mp3") < bytes.get("audios/s0.mp3"), true);
});

test("the card audio length is the one typed in", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const entries = await pack("gon-ruby-mp3.zip");
  const clip = async (seconds) => {
    const story = await buildStoryFiles(entries, silent, () => {}, {
      cut: "paragraph",
      cardAudioSource: "snippet",
      cardSeconds: seconds,
    });
    return story.files.find((file) => file.name.endsWith("/audios/c0.mp3")).data.length;
  };
  const short = await clip(1);
  const long = await clip(6);
  assert.ok(short < long, `${short} bytes for 1 s, ${long} for 6 s`);
});

test("a silent card is given no audio at all", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "chapter",
    cardAudioSource: "off",
    cardAudio: async () => silent,
  });
  const nodes = JSON.parse(new TextDecoder().decode(story.files.find((file) => file.name.endsWith("nodes.json")).data));

  assert.equal(story.files.some((file) => file.name.includes("/audios/c")), false);
  assert.ok(story.book.chapters.every((_, k) => nodes.stages[`m${k}`].audio === null));
  assert.ok(
    story.book.chapters.every((_, k) => nodes.stages[`m${k}`].control.autoplay),
    "a card with nothing to play is not a stop",
  );
});

test("a story cut at sentences carries a picture of each part's own words", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "sentence",
    player: "telmi",
    captions: true,
  });
  const scenes = story.files.filter((file) => /\/images\/s\d+\.png$/.test(file.name));
  const worded = story.book.chapters.filter((part) => lettered(scriptHere(part.text), part.text));
  assert.equal(scenes.length, worded.length, "one picture per part that has words to draw");
  // The pack's outline parts say only which part they are. A number is not a word, so
  // those parts keep the card's own picture, as they do in the app.
  assert.equal(story.book.chapters[1].text, "1");
  assert.equal(story.files.some((file) => file.name.endsWith("/images/s1.png")), false);
  assert.equal(story.nodes.stages.s1.image, "m1.png");
  assert.equal(story.nodes.stages.s0.image, "s0.png");
  // The card keeps its own picture: only the part being played shows its words.
  assert.equal(story.nodes.stages.m0.image, "m0.png");
});

test("a screen too small for a sentence, or a cut too coarse, gets no caption pictures", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  for (const asked of [{ player: "lunii", cut: "sentence" }, { player: "telmi", cut: "chapter" }]) {
    const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, { ...asked, captions: true });
    assert.equal(story.files.some((file) => /\/images\/s\d+\.png$/.test(file.name)), false, asked.player);
    assert.equal(story.nodes.stages.s0.image, "m0.png");
  }
});

test("the capitals tick draws a picture only where the words are drawn", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const source = await pack("gon-ruby-mp3.zip");
  const scenes = (story) => story.files.filter((file) => /\/images\/s\d+\.png$/.test(file.name)).length;
  const plain = await buildStoryFiles(source, silent, () => {}, { cut: "sentence", player: "telmi", captions: true });
  const loud = await buildStoryFiles(source, silent, () => {}, {
    cut: "sentence",
    player: "telmi",
    captions: true,
    captionsUpper: true,
  });
  assert.ok(scenes(plain) > 0, "the plain run drew the parts' words");
  assert.equal(scenes(loud), scenes(plain), "the capitals tick drew a different number of pictures");
  // Capitals letter words, so a story drawing no words draws no capitals either.
  const quiet = await buildStoryFiles(source, silent, () => {}, { cut: "sentence", player: "telmi", captionsUpper: true });
  assert.equal(scenes(quiet), 0, "capitals drew a picture no part asked for");
});

test("a chapter can carry its own picture", () => {
  const nodes = buildNodes(["s0", "s1"], ["c0.mp3", null], ["s0.png", null]);
  assert.equal(nodes.stages.s0.image, "s0.png");
  assert.equal(nodes.stages.s1.image, null);
  assert.equal(nodes.stages.m1.audio, null);
});

test("a Flam export marks its cards the titles they announce", () => {
  const nodes = buildNodes(["s0", "s1"], ["c0.mp3", "c1.mp3"], [], false, [], null, null, null, true, null, null, null, "title");
  assert.deepEqual(
    ["m0", "m1"].map((name) => nodes.stages[name].role),
    ["title", "title"],
  );
  assert.ok(["s0", "s1"].every((name) => nodes.stages[name].role === undefined), "a part was marked a title");
});

test("a Telmi export gives its cards no role", () => {
  const nodes = buildNodes(["s0", "s1"], ["c0.mp3", "c1.mp3"]);
  assert.ok(["m0", "m1"].every((name) => nodes.stages[name].role === undefined));
});

test("the page's Flam export marks its cards, its Telmi export does not", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  for (const player of ["telmi", "flam-pk"]) {
    const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, { player });
    assert.equal(story.nodes.stages.m0.role, player === "flam-pk" ? "title" : undefined, player);
    assert.equal(story.nodes.stages.s0.role, undefined, player);
  }
});

const HIDDEN = [false, false, true];
const BEHIND = [null, 2, null];

test("a part only the back button reaches gets no card", () => {
  const nodes = buildNodes(["s0", "s1", "h0"], [], [], false, [], null, null, null, true, HIDDEN, BEHIND);
  assert.deepEqual(nodes.actions.m, [{ stage: "m0" }, { stage: "m1" }]);
  assert.equal(nodes.stages.m2, undefined);
  assert.deepEqual(nodes.stages.s1.home, { action: "s2", index: 0 });
});

test("the hidden part leads back to the chapter that kept it", () => {
  const hint = buildNodes(["s0", "s1", "h0"], [], [], false, [], null, null, null, true, HIDDEN, BEHIND).stages.s2;
  assert.deepEqual(hint.ok, { action: "s1", index: 0 });
  assert.deepEqual(hint.home, { action: "m", index: 1 });
  assert.deepEqual(hint.control, { ok: true, home: true, autoplay: false });
});

test("a chapter running on leads to the next card, not the part after it", () => {
  const nodes = buildNodes(["s0", "h0", "s2"], [], [], false, [], null, null, null, true, [false, true, false], [1, null, null]);
  assert.deepEqual(nodes.stages.s0.ok, { action: "m2", index: 0 });
  assert.equal(nodes.stages.s2.ok, null);
});

test("a card that runs on does not wait for ok", () => {
  const once = buildNodes(["s0", "s1"], [], [], [false, true]);
  assert.equal(once.stages.m0.control.autoplay, false);
  assert.equal(once.stages.m1.control.autoplay, true);
  const all = buildNodes(["s0", "s1"], [], [], true);
  assert.deepEqual(
    ["m0", "m1"].map((name) => all.stages[name].control.autoplay),
    [true, true],
  );
});

test("a part that waits for an answer waits for ok", () => {
  const nodes = buildNodes(["s0", "s1", "s2"], [], [], false, [], null, null, null, [true, false, true]);
  assert.deepEqual(nodes.stages.s1.control, { ok: true, home: true, autoplay: false });
  assert.deepEqual(nodes.stages.s0.control, { ok: false, home: true, autoplay: true });
});

test("a choice becomes an action of its own", () => {
  const nodes = buildNodes(["s0", "s1", "s2"], [], [], false, [], null, null, [[1, 2], [2], []]);
  assert.deepEqual(nodes.actions.c0, [{ stage: "m1" }, { stage: "m2" }]);
  assert.deepEqual(nodes.stages.s0.ok, { action: "c0", index: 0 });
  assert.deepEqual(nodes.stages.s1.ok, { action: "m2", index: 0 });
  assert.equal(nodes.stages.s2.ok, null);
});

test("an option the story only takes when an item is missing is gated", () => {
  const gates = [[[{ comparator: 2, item: 0, number: 0 }], [{ comparator: 4, item: 0, number: 1 }]], [], []];
  const nodes = buildNodes(["s0", "s1", "s2"], [], [], false, [], null, null, [[1, 2], [2], []], true, null, null, null, null, true, null, gates);
  assert.deepEqual(nodes.actions.c0, [
    { stage: "m1", conditions: [{ comparator: 2, item: 0, number: 0 }] },
    { stage: "m2", conditions: [{ comparator: 4, item: 0, number: 1 }] },
  ]);
  assert.deepEqual(nodes.stages.s0.ok, { action: "c0", index: 0 });
});

test("a part leading to one other part is taken straight to its card", () => {
  const nodes = buildNodes(["s0", "s1", "s2"], [], [], false, [], null, null, [[2], null, []]);
  assert.deepEqual(nodes.stages.s0.ok, { action: "m2", index: 0 });
  assert.deepEqual(nodes.stages.s1.ok, { action: "m2", index: 0 });
  assert.deepEqual(nodes.actions.m2, [{ stage: "m2" }]);
  assert.equal(nodes.actions.c1, undefined);
});

test("a card the player reaches by choosing never runs on", () => {
  const nodes = buildNodes(["s0", "s1", "s2"], [], [], true, [], null, null, [[1, 2], [2], []]);
  assert.deepEqual(
    ["m0", "m1", "m2"].map((name) => nodes.stages[name].control.autoplay),
    [true, false, false],
  );
});

test("where a story stops for ok follows its cut and the pause asked for", () => {
  const parts = [0, 0, 1, 2, 2].map((group) => ({ chapter: group }));
  assert.deepEqual(pausePoints(parts, "chapter", "paragraph"), [true, true, true, true, true]);
  assert.deepEqual(pausePoints(parts, "chapter", "never"), [false, false, false, false, false]);
  assert.deepEqual(pausePoints(parts, "sentence", "sentence"), [true, true, true, true, true]);
  assert.deepEqual(pausePoints(parts, "sentence", "never"), [false, false, false, false, false]);
  for (const pause of ["chapter", "paragraph"]) {
    assert.deepEqual(pausePoints(parts, "sentence", pause), [true, false, true, true, false], pause);
  }
});

test("a story cut below its chapters stops at the end of each one", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "sentence",
    autoplay: true,
    pauseAfter: "chapter",
    cardAudioSource: "snippet",
  });
  const cards = Object.keys(story.nodes.stages).filter((name) => name.startsWith("m"));
  const stops = cards.filter((name) => !story.nodes.stages[name].control.autoplay);
  const spoken = cards.filter((name) => story.nodes.stages[name].audio !== null);
  assert.ok(stops.length > 0 && stops.length < cards.length, `${stops.length} stops over ${cards.length} cards`);
  assert.deepEqual(spoken, stops, "only the cards the story stops on have something to play");
});

test("a story that does not autoplay waits at its chapters, whatever pause was asked for", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, {
    cut: "sentence",
    pauseAfter: "never",
    cardAudioSource: "snippet",
  });
  const cards = Object.keys(story.nodes.stages).filter((name) => name.startsWith("m"));
  const stops = cards.filter((name) => !story.nodes.stages[name].control.autoplay);
  assert.ok(stops.length > 0 && stops.length < cards.length, `${stops.length} stops over ${cards.length} cards`);
});

test("trimming an MP3 keeps whole frames inside the asked range", async () => {
  const data = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const whole = mp3Frames(data);
  assert.ok(whole.length > 0);
  assert.equal(trimFrames(data, null, null).length, whole.length);
  const part = trimFrames(data, 0.2, 0.6);
  assert.ok(part.length > 0 && part.length < whole.length);
  // The same range cut twice gives the same bytes: the cut is on frame boundaries.
  assert.equal(trimFrames(data, 0.2, 0.6).length, part.length);
});

test("card words wrap to three lines and break a run with no spaces", () => {
  const ctx = { measureText: (line) => ({ width: [...line].length * 10 }) };
  assert.deepEqual(cardWords(ctx, "one two", 200), ["one two"]);
  assert.equal(cardWords(ctx, "abcdefghij ".repeat(30), 100).length, 3);
  assert.deepEqual(cardWords(ctx, "これは私が小さいときに", 60), ["これは私が小", "さいときに"]);
  assert.deepEqual(cardWords(ctx, "", 100), []);
});

test(
  "a second, structurally different pack also parses",
  { skip: !(await present("Rachel-Corenblit-Wesh-la-fee.zip")) ? "sample pack not in the repo" : false },
  async () => {
    const book = extractBook(await pack("Rachel-Corenblit-Wesh-la-fee.zip"));
    assert.equal(book.chapters.length, 23);
  },
);

test("the story zip carries every entry Telmi-Sync requires", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const names = new Set(story.files.map((file) => file.name.replace(`${story.dirName}/`, "")));

  for (const required of ["audios", "images", "metadata.json", "nodes.json", "title.mp3", "title.png"]) {
    assert.ok([...names].some((name) => name.startsWith(`${required}/`) || name === required), `missing ${required}`);
  }
  assert.equal([...names].filter((name) => name.startsWith("audios/")).length, 6);
  assert.equal([...names].filter((name) => name.startsWith("images/")).length, 7);
  assert.ok(names.has("images/play.png"), "the unlettered cover beside the cards");
});

test("the story keeps the book's own words in text/", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const named = new Map(story.files.map((file) => [file.name.replace(`${story.dirName}/`, ""), file.data]));
  const spanned = story.book.chapters.map((chapter, k) => (chapter.spans.length ? k : -1)).filter((k) => k >= 0);
  assert.ok(spanned.length, "the test pack carries no synced text to keep");

  assert.ok(new TextDecoder().decode(named.get("text/book.txt")).trim());
  for (const k of spanned) {
    for (const extension of [".lrc", ".srt"]) {
      assert.ok(named.has(`text/s${k}${extension}`), `missing text/s${k}${extension}`);
    }
  }
  const lyric = new TextDecoder().decode(named.get("text/s0.lrc")).split("\n");
  assert.ok(lyric[0].startsWith("[ti:"), lyric[0]);
  assert.ok(lyric.slice(1).some((line) => line.startsWith("[0")), lyric.slice(1)[0]);

  const inZip = new Set((await readZip(story.zip)).map((entry) => entry.name.replace(`${story.dirName}/`, "")));
  assert.ok(inZip.has("text/book.txt"));
});

// The desktop Chapters window lets parts be left out; the page's boxes do the
// same, so the numbers stay in order after the removal.
test("leaving parts out renumbers the story", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const entries = await pack("gon-ruby-mp3.zip");
  const whole = extractBook(entries, "chapter").chapters;
  const kept = await buildStoryFiles(entries, silent, () => {}, { drop: [2, 5] });
  const names = new Set(kept.files.map((file) => file.name.replace(`${kept.dirName}/`, "")));

  assert.equal(kept.book.chapters.length, 4);
  assert.deepEqual(kept.book.chapters.map((part) => part.title), [0, 2, 3, 5].map((k) => whole[k].title));
  for (const k of [0, 1, 2, 3]) {
    assert.ok(names.has(`audios/s${k}.mp3`), `missing s${k}`);
    assert.ok(names.has(`images/m${k}.png`), `missing m${k}`);
  }
  assert.equal(names.has("audios/s4.mp3"), false, "a dropped part left its audio behind");
  assert.equal(names.has("images/m5.png"), false, "a dropped part left its image behind");

  const nodes = JSON.parse(new TextDecoder().decode(kept.files.find((file) => file.name.endsWith("nodes.json")).data));
  assert.deepEqual(Object.keys(nodes.stages).sort(), ["m0", "m1", "m2", "m3", "s0", "s1", "s2", "s3"]);
});

const utf8 = (value) => new TextEncoder().encode(value);

const DESCRIPTION = "Author: 新美南吉 - Narrator: 持田怜香 - Publisher: ATDO - Language: ja\n- 一 (1/2)\n- 二 (2/2)";
const STUDIO = {
  format: "v1",
  version: 1,
  title: "ごんぎつね",
  description: DESCRIPTION,
  nightModeAvailable: true,
  stageNodes: [
    { uuid: "cover", type: "cover", name: "ごんぎつね", image: "A1.png", audio: "A0.mp3", okTransition: { actionNode: "m", optionIndex: 0 }, homeTransition: null },
    { uuid: "u0", type: "stage", name: "m0", image: "B1.png", audio: "B0.mp3", okTransition: { actionNode: "s0", optionIndex: 0 }, homeTransition: null },
    { uuid: "u1", type: "stage", name: "s0", image: null, audio: "C0.mp3", okTransition: { actionNode: "m", optionIndex: 1 }, homeTransition: { actionNode: "m", optionIndex: 0 } },
    { uuid: "u2", type: "stage", name: "m1", image: "D1.png", audio: "D0.mp3", okTransition: { actionNode: "s1", optionIndex: 0 }, homeTransition: null },
    { uuid: "u3", type: "stage", name: "s1", image: null, audio: "E0.mp3", okTransition: null, homeTransition: { actionNode: "m", optionIndex: 1 } },
  ],
  actionNodes: [
    { id: "m", name: "menu", options: ["u0", "u2"] },
    { id: "s0", name: "s0", options: ["u1"] },
    { id: "s1", name: "s1", options: ["u3"] },
  ],
};

/** A Lunii archive: story.json, its thumbnail and the assets its graph names. */
function studioEntries() {
  const entries = [{ name: "story.json", data: utf8(JSON.stringify(STUDIO)) }, { name: "thumbnail.png", data: utf8("x") }];
  for (const node of STUDIO.stageNodes) {
    for (const asset of [node.image, node.audio]) {
      if (asset) entries.push({ name: `assets/${asset}`, data: utf8("x") });
    }
  }
  return entries;
}

test("a story this page wrote reads back as the parts it plays", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const back = await readZip(story.zip);
  const book = extractBook(back, "chapter");

  assert.deepEqual(book.chapters.map((part) => part.title), story.book.chapters.map((part) => part.title));
  assert.deepEqual(
    book.chapters.map((part) => part.segments[0].src),
    story.files.filter((file) => /\/audios\/s\d+\.mp3$/.test(file.name)).map((file) => file.name),
  );
  assert.equal(book.frontMatter[0].src, `${story.dirName}/title.mp3`);
  assert.equal(book.identifier, story.uuid);
  assert.equal(book.storyDir, story.dirName);
});

test("re-converting a story lands in the folder its player knows", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const again = await buildStoryZip(await readZip(story.zip), silent);

  assert.equal(again.dirName, story.dirName, "re-converting a story makes a second story");
  assert.equal(again.uuid, story.uuid);
});

test("the story folder is named after the pack, not after its archive", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);

  assert.ok(story.dirName.includes("gon-ruby-mp3"), story.dirName);
  assert.ok(!story.dirName.includes(".zip"), `${story.dirName}: the archive suffix was kept`);
});

test("the DAISY pack this page writes is not named after the tag that zipped it", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const daisy = await buildDaisyZip(await pack("gon-ruby-mp3.zip"), () => {}, { cut: "chapter" });
  const story = await buildStoryZip(await readZip(daisy.zip), silent);

  assert.ok(story.dirName.startsWith("_00_story_"), story.dirName);
});

test("an archive with no folder of its own is named after itself", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const entries = (await pack("gon-ruby-mp3.zip")).map((entry) => ({ ...entry, name: entry.name.replace(/^[^/]+\//, "") }));
  const story = await buildStoryZip(entries, silent, () => {}, { pack: "gon-flat.zip" });

  assert.ok(story.dirName.startsWith("_00_gon-flat_"), story.dirName);
});

test("a story cut at sentences uses the timings it ships", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const back = await readZip(story.zip);

  const whole = extractBook(back, "chapter");
  const cut = extractBook(back, "sentence");

  assert.deepEqual(cut.chapters.map((part) => part.title), whole.chapters.map((part) => part.title));
  assert.deepEqual(cut.chapters.map((part) => part.segments[0].src), whole.chapters.map((part) => part.segments[0].src));
  assert.ok(whole.chapters.every((part) => part.segments.length === 1), "a part was cut without being asked");
  assert.ok(cut.chapters.every((part) => part.segments.length > 1), "the story's own text cut nothing finer");
  for (const part of cut.chapters) {
    assert.equal(part.segments[0].begin, 0, `${part.title}: its first clip does not start at the top`);
    part.segments.slice(1).forEach((clip, index) => {
      assert.equal(clip.begin, part.segments[index].end, `${part.title}: a clip starts late after ${index}`);
    });
  }
});

test("a Lunii archive reads back as the same story", () => {
  const book = extractBook(studioEntries(), "chapter");

  assert.equal(book.title, "ごんぎつね");
  assert.equal(book.author, "新美南吉");
  assert.equal(book.language, "ja");
  assert.deepEqual(book.chapters.map((part) => part.title), ["一", "二"]);
  assert.deepEqual(book.chapters.map((part) => part.segments[0].src), ["assets/C0.mp3", "assets/E0.mp3"]);
  assert.equal(book.frontMatter[0].src, "assets/A0.mp3");
  assert.deepEqual(book.inventory, []);
});

const INVENTORY = [
  { name: "Renard", initialNumber: 1, maxNumber: 3, display: 1, image: "i0.png" },
  { name: "Clé", initialNumber: 0, maxNumber: 0, display: 0 },
];

/** The story the page wrote, with an inventory written onto it the way a Telmi pack carries one. */
function inventoryStory(story) {
  const files = new Map(story.files.map((file) => [file.name, file]));
  const nodes = JSON.parse(new TextDecoder().decode(files.get(`${story.dirName}/nodes.json`).data));
  nodes.inventory = INVENTORY;
  nodes.stages.m0.items = [{ type: 1, item: 0, number: 2 }];
  nodes.stages.s1.items = [{ type: 3, item: 1, assignItem: 0 }];
  nodes.stages.s1.inventoryReset = true;
  files.set(`${story.dirName}/nodes.json`, { name: `${story.dirName}/nodes.json`, data: utf8(JSON.stringify(nodes)) });
  files.set(`${story.dirName}/images/i0.png`, { name: `${story.dirName}/images/i0.png`, data: utf8("x") });
  return [...files.values()];
}

const nodesOf = (story) => JSON.parse(new TextDecoder().decode(story.files.find((file) => file.name.endsWith("nodes.json")).data));

test("a pack with no inventory says nothing about one", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const nodes = nodesOf(story);

  assert.equal(nodes.inventory, undefined);
  for (const stage of Object.values(nodes.stages)) {
    assert.equal(stage.items, undefined);
    assert.equal(stage.inventoryReset, undefined);
  }
});

test("the inventory a story carries reads back with its parts", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const book = extractBook(inventoryStory(story), "chapter");

  assert.deepEqual(
    book.inventory.map((item) => [item.name, item.initialNumber, item.maxNumber, item.display]),
    [
      ["Renard", 1, 3, 1],
      ["Clé", 0, 0, 0],
    ],
  );
  assert.equal(book.inventory[0].image.name, `${story.dirName}/images/i0.png`);
  assert.equal(book.inventory[1].image, null);
  assert.deepEqual(book.chapters[0].items, [{ type: 1, item: 0, number: 2, assignItem: null, playingTime: false }]);
  assert.deepEqual(book.chapters[1].items, [{ type: 3, item: 1, number: null, assignItem: 0, playingTime: false }]);
  assert.equal(book.chapters[1].inventoryReset, true);
  assert.equal(book.chapters[0].inventoryReset, false);
});

test("the operations written on a card move onto the part that plays", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const book = extractBook(inventoryStory(story), "chapter");

  assert.ok(book.chapters[0].segments[0].src.endsWith("/audios/s0.mp3"));
  assert.deepEqual(book.chapters.slice(2).map((part) => part.items), [[], [], [], []]);
});

test("the inventory and its icons are written back into the story", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const again = await buildStoryZip(inventoryStory(story), silent);
  const nodes = nodesOf(again);

  assert.deepEqual(nodes.inventory, [
    ...INVENTORY,
    { name: "progression", initialNumber: 0, maxNumber: 9999, display: 2 },
  ]);
  assert.deepEqual(nodes.stages.s0.items, [{ type: 1, item: 0, number: 2 }, { type: 2, item: 2, number: 0 }]);
  assert.deepEqual(nodes.stages.s1.items, [{ type: 3, item: 1, assignItem: 0 }, { type: 2, item: 2, number: 1 }]);
  assert.equal(nodes.stages.s1.inventoryReset, true);
  assert.equal(nodes.stages.s0.inventoryReset, undefined);

  const names = new Set((await readZip(again.zip)).map((entry) => entry.name.replace(`${again.dirName}/`, "")));
  assert.ok(names.has("images/i0.png"), "the inventory icon was left out of the story");
});

/** The story the page wrote, with its first part turned into a choice between two parts. */
function branchingStory(story) {
  const files = new Map(story.files.map((file) => [file.name, file]));
  const nodes = story.nodes;
  nodes.actions.c0 = [{ stage: "m1" }, { stage: "m2" }];
  nodes.stages.s0.ok = { action: "c0", index: 0 };
  nodes.stages.m1.control.autoplay = false;
  nodes.stages.m2.control.autoplay = false;
  const name = `${story.dirName}/nodes.json`;
  files.set(name, { name, data: utf8(JSON.stringify(nodes)) });
  return [...files.values()];
}

const silence = async () => new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
const gonStory = async (entries) => buildStoryZip(entries ?? (await pack("gon-ruby-mp3.zip")), await silence());

test("a story that walks from part to part says nothing about it", async () => {
  const book = extractBook((await gonStory()).files, "chapter");
  assert.deepEqual(book.chapters.map((part) => part.next), [null, null, null, null, null, []]);
});

test("a story with a choice says which parts it offers", async () => {
  const book = extractBook(branchingStory(await gonStory()), "chapter");
  assert.deepEqual(book.chapters.map((part) => part.next), [[1, 2], null, null, null, null, []]);
});

test("the choice a story carries is written back into it", async () => {
  const again = await gonStory(branchingStory(await gonStory()));
  assert.deepEqual(
    again.nodes.actions.m,
    [0, 1, 2, 3, 4, 5].map((k) => ({ stage: `m${k}` })),
    "the pack holds its parts in its own chapter list, so branching among them keeps it",
  );
  assert.deepEqual(again.nodes.startAction, { action: "m", index: 0 });
  assert.deepEqual(again.nodes.actions.c0, [{ stage: "m1" }, { stage: "m2" }]);
  assert.deepEqual(again.nodes.stages.s0.ok, { action: "c0", index: 0 });
  assert.deepEqual(again.nodes.stages.s1.ok, { action: "m2", index: 0 });
  assert.equal(again.nodes.stages.s5.ok, null);
  assert.deepEqual(
    again.nodes.stages.m1.control,
    { ok: true, home: true, autoplay: false },
    "the cards a choice offers wait to be scrolled onto",
  );
  assert.deepEqual(
    again.nodes.stages.s1.control,
    { ok: false, home: true, autoplay: true },
    "the part behind a card runs on as the story was cut",
  );
  assert.deepEqual(
    again.nodes.stages.s0.control,
    { ok: false, home: true, autoplay: true },
    "the part asking the choice runs on to it",
  );
});

test("dropping a part a choice offers leaves the choice a plain way on", async () => {
  const kept = await buildStoryFiles(branchingStory(await gonStory()), await silence(), () => {}, { drop: [3] });
  assert.equal(kept.nodes.actions.c0, undefined);
  assert.deepEqual(kept.nodes.stages.s0.ok, { action: "m1", index: 0 });
  assert.equal(kept.nodes.stages.s4.ok, null);
});

const PARTS = ["s0", "s1", "s2"];
const CHOICE = [[1], [0, 2], []];
const held = (menuParts, next = null, back = false) =>
  buildNodes(PARTS, [], [], false, [], null, null, next, true, null, null, null, null, true, menuParts, null, back);

test("the menu holds only the parts the story lists", () => {
  const nodes = held([true, false, true]);
  assert.deepEqual(nodes.actions.m, [{ stage: "m0" }, { stage: "m2" }]);
  assert.deepEqual(
    Object.keys(nodes.stages)
      .filter((name) => name.startsWith("m"))
      .sort(),
    ["m0", "m2"],
  );
  assert.deepEqual(nodes.stages.s1.home, { action: "s1", index: 0 }, "a part the story's list does not hold leaves Back to the player");
});

test("a listed chapter holds the slot the menu counts", () => {
  assert.deepEqual(held([true, false, true]).stages.s2.home, { action: "m", index: 1 }, "the slots are counted over the cards the menu holds");
});

test("home walks the story to its own chapter list", () => {
  const nodes = held([true, false, true], null, true);
  assert.deepEqual(nodes.stages.s0.home, { action: "backAction", index: 0 });
  assert.deepEqual(nodes.stages.s1.home, { action: "backAction", index: 0 });
  assert.deepEqual(nodes.stages.m0.home, { action: "backAction", index: 0 });
  assert.deepEqual(nodes.actions.backAction, [{ stage: "backStage" }]);
  assert.deepEqual(nodes.stages.backStage, {
    image: null,
    audio: null,
    ok: { action: "backChildAction", indexItem: 0 },
    home: { action: "backAction", index: 0 },
    control: { ok: true, home: false, autoplay: true },
  });
});

test("the chapter list under home holds the chapters the story reached", () => {
  assert.deepEqual(held([true, false, true], null, true).actions.backChildAction, [
    { stage: "m0" },
    { stage: "m2", conditions: [{ comparator: 4, item: 0, number: 1 }] },
  ]);
});

test("the chapter list follows the numbers the story gives its chapters", () => {
  const nodes = buildNodes(
    PARTS,
    [],
    [],
    false,
    [],
    null,
    null,
    null,
    true,
    null,
    null,
    null,
    null,
    true,
    null,
    null,
    true,
    [3, 1, 2],
  );
  assert.deepEqual(nodes.actions.m, [{ stage: "m1" }, { stage: "m2" }, { stage: "m0" }]);
  assert.deepEqual(nodes.startAction, { action: "m", index: 2 });
  assert.deepEqual(nodes.stages.s0.ok, { action: "m1", index: 0 }, "the story still runs in its own order");
  assert.deepEqual(nodes.stages.s0.items, [{ type: 2, item: 0, number: 2 }]);
  assert.deepEqual(nodes.stages.s1.items, [{ type: 2, item: 0, number: 0 }]);
  assert.deepEqual(nodes.stages.s2.items, [{ type: 2, item: 0, number: 1 }]);
  assert.deepEqual(nodes.actions.backChildAction, [
    { stage: "m1" },
    { stage: "m2", conditions: [{ comparator: 4, item: 0, number: 1 }] },
    { stage: "m0", conditions: [{ comparator: 4, item: 0, number: 2 }] },
  ]);
});

test("a story that numbers only some of its chapters keeps its own order", () => {
  const nodes = buildNodes(
    PARTS,
    [],
    [],
    false,
    [],
    null,
    null,
    null,
    true,
    null,
    null,
    null,
    null,
    true,
    null,
    null,
    false,
    [3, null, 1],
  );
  assert.deepEqual(nodes.actions.m, [{ stage: "m0" }, { stage: "m1" }, { stage: "m2" }]);
});

test("each chapter marks its own place in the list", () => {
  const nodes = held([true, false, true], null, true);
  assert.deepEqual(nodes.inventory.at(-1), { name: "progression", initialNumber: 0, maxNumber: 9999, display: 2 });
  assert.deepEqual(nodes.stages.s0.items, [{ type: 2, item: 0, number: 0 }]);
  assert.deepEqual(nodes.stages.s2.items, [{ type: 2, item: 0, number: 1 }]);
  assert.equal(nodes.stages.s1.items, undefined, "a part the list does not hold marks nothing");
});

test("a story with one chapter needs no way back to it", () => {
  const nodes = held([true, false, false], null, true);
  assert.equal(nodes.actions.backAction, undefined);
  assert.equal((nodes.inventory ?? []).some((item) => item.name === "progression"), false);
  assert.deepEqual(nodes.stages.s0.home, { action: "m", index: 0 });
});

test("a story the player never lists keeps its own back", () => {
  const nodes = held([true, false, true], null, false);
  assert.equal(nodes.actions.backAction, undefined);
  assert.equal((nodes.inventory ?? []).some((item) => item.name === "progression"), false);
});

test("a story whose list starts later opens on its first part", () => {
  const nodes = held([false, true, true]);
  assert.deepEqual(nodes.startAction, { action: "s0", index: 0 }, "the parts before the first listed chapter would have nothing leading to them");
  assert.deepEqual(nodes.actions.m, [{ stage: "m1" }, { stage: "m2" }]);
});

test("a move to an unlisted part names the part itself", () => {
  assert.deepEqual(
    held([true, false, true], CHOICE).stages.s0.ok,
    { action: "s1", index: 0 },
    "the player is pressed through no card the story never showed",
  );
});

test("a choice names the card of one option and the stage of another", () => {
  assert.deepEqual(held([true, false, false], CHOICE).actions.c1, [{ stage: "m0" }, { stage: "s2" }]);
});

test("the notes name only the parts the menu holds", () => {
  const notes = buildNotes({ chapters: [{ title: "Un" }, { title: "Deux" }, { title: "Trois" }] }, true, [true, false, true]);
  assert.deepEqual(Object.keys(notes).sort(), ["m0", "m2", "s0", "s1", "s2"]);
  assert.equal(notes.m0.notes, "Un");
});

/**
 * A Telmi-layout story whose first part keeps a hint behind its Back button.
 * Without it, that Back button leads to the other part's card, a stage the story
 * walks to anyway.
 */
/** A Telmi-layout pack: its graph, its notes, and the assets its stages name. */
function telmiPack(nodes, notes) {
  const entries = [
    { name: "story/metadata.json", data: utf8(JSON.stringify({ title: "épreuve", image: "cover.png" })) },
    { name: "story/nodes.json", data: utf8(JSON.stringify(nodes)) },
    { name: "story/notes.json", data: utf8(JSON.stringify(notes)) },
    { name: "story/title.mp3", data: utf8("x") },
    { name: "story/title.png", data: utf8("x") },
  ];
  for (const stage of Object.values(nodes.stages)) {
    if (stage.audio) entries.push({ name: `story/audios/${stage.audio}`, data: utf8("x") });
    if (stage.image) entries.push({ name: `story/images/${stage.image}`, data: utf8("x") });
  }
  return entries;
}

function hintPack(withHint = true) {
  const nodes = {
    startAction: { action: "m", index: 0 },
    stages: {
      m0: { image: "m0.png", audio: "c0.mp3", ok: { action: "s0", index: 0 }, home: null, control: { ok: true, home: true, autoplay: false } },
      s0: { image: null, audio: "s0.mp3", ok: { action: "m", index: 1 }, home: { action: "h0", index: 0 }, control: { ok: true, home: true, autoplay: true } },
      m1: { image: "m1.png", audio: "c1.mp3", ok: { action: "s1", index: 0 }, home: null, control: { ok: true, home: true, autoplay: false } },
      s1: { image: null, audio: "s1.mp3", ok: null, home: { action: "m", index: 1 }, control: { ok: true, home: true, autoplay: true } },
      h0: { image: "hint.png", audio: "h0.mp3", ok: { action: "s0", index: 0 }, home: { action: "m", index: 0 }, control: { ok: true, home: true, autoplay: false } },
    },
    actions: { m: [{ stage: "m0" }, { stage: "m1" }], s0: [{ stage: "s0" }], s1: [{ stage: "s1" }], h0: [{ stage: "h0" }] },
  };
  const notes = { m0: { title: "m0", notes: "Un" }, s0: { title: "Un", notes: "" }, m1: { title: "m1", notes: "Deux" }, s1: { title: "Deux", notes: "" }, h0: { title: "Indice", notes: "" } };
  if (!withHint) {
    delete nodes.stages.h0;
    delete nodes.actions.h0;
    delete notes.h0;
    nodes.stages.s0.home = { action: "m", index: 1 };
  }
  return telmiPack(nodes, notes);
}

test("the hint a chapter keeps behind its back button reads back as a hidden part", () => {
  const book = extractBook(hintPack(), "chapter");
  assert.deepEqual(book.chapters.map((part) => part.title), ["Un", "Deux", "Indice"]);
  assert.deepEqual(book.chapters.map((part) => part.hidden), [false, false, true]);
  assert.deepEqual(book.chapters.map((part) => part.back), [2, null, null]);
});

test("a back menu made of the story's own parts adds no part", () => {
  const book = extractBook(hintPack(false), "chapter");
  assert.deepEqual(book.chapters.map((part) => part.title), ["Un", "Deux"]);
  assert.deepEqual(book.chapters.map((part) => part.hidden), [false, false]);
  assert.deepEqual(book.chapters.map((part) => part.back), [null, null]);
});

/** A two-part story whose chapter menu holds only the card before its first part. */
function halfMenuPack() {
  const nodes = {
    startAction: { action: "m", index: 0 },
    stages: {
      m0: { image: "m0.png", audio: "c0.mp3", ok: { action: "s0", index: 0 }, home: null, control: { ok: true, home: true, autoplay: false } },
      s0: { image: null, audio: "s0.mp3", ok: { action: "s1", index: 0 }, home: { action: "m", index: 0 }, control: { ok: true, home: true, autoplay: true } },
      s1: { image: "s1.png", audio: "s1.mp3", ok: null, home: { action: "s1", index: 0 }, control: { ok: true, home: true, autoplay: true } },
    },
    actions: { m: [{ stage: "m0" }], s0: [{ stage: "s0" }], s1: [{ stage: "s1" }] },
  };
  return telmiPack(nodes, { m0: { title: "m0", notes: "Un" }, s0: { title: "Un", notes: "" }, s1: { title: "Deux", notes: "" } });
}

/** A story whose stages say nothing about Back: no cards to tell apart. */
function noMenuPack() {
  const nodes = {
    startAction: { action: "a", index: 0 },
    stages: {
      a0: { image: "0.png", audio: "0.mp3", ok: { action: "a", index: 1 }, control: { ok: true, home: true, autoplay: true } },
      a1: { image: "1.png", audio: "1.mp3", control: { ok: true, home: true, autoplay: true } },
    },
    actions: { a: [{ stage: "a0" }, { stage: "a1" }] },
  };
  return telmiPack(nodes, {});
}

test("a story whose menu holds some of its parts lists only those", () => {
  assert.deepEqual(
    extractBook(halfMenuPack(), "chapter").chapters.map((part) => part.listed),
    [true, false],
    "the screens the story runs straight through are not chapters of its own list",
  );
});

test("a story whose menu holds every card lists every part", () => {
  assert.deepEqual(
    extractBook(hintPack(false), "chapter").chapters.map((part) => part.listed),
    [true, true],
  );
});

test("a story that numbers nothing leaves its parts unmarked", () => {
  assert.deepEqual(
    extractBook(noMenuPack(), "chapter").chapters.map((part) => part.listed),
    [false, false],
  );
});

/** A branching story whose chapter menu holds two of its three parts. */
function listedBranchPack() {
  const nodes = {
    startAction: { action: "m", index: 0 },
    stages: {
      m0: { image: "m0.png", audio: "c0.mp3", ok: { action: "s0", index: 0 }, home: null, control: { ok: true, home: true, autoplay: false } },
      m1: { image: "m1.png", audio: "c1.mp3", ok: { action: "s1", index: 0 }, home: null, control: { ok: true, home: true, autoplay: false } },
      s0: { image: "s0.png", audio: "s0.mp3", ok: { action: "c0", index: 0 }, home: { action: "m", index: 0 }, control: { ok: false, home: true, autoplay: true } },
      s1: { image: "s1.png", audio: "s1.mp3", ok: null, home: { action: "m", index: 1 }, control: { ok: true, home: true, autoplay: false } },
      s2: { image: "s2.png", audio: "s2.mp3", ok: null, home: { action: "s2", index: 0 }, control: { ok: true, home: true, autoplay: false } },
    },
    actions: {
      m: [{ stage: "m0" }, { stage: "m1" }],
      c0: [{ stage: "s1" }, { stage: "s2" }],
      s0: [{ stage: "s0" }],
      s1: [{ stage: "s1" }],
      s2: [{ stage: "s2" }],
    },
  };
  const notes = {
    m0: { title: "m0", notes: "Un" },
    m1: { title: "m1", notes: "Deux" },
    s0: { title: "Un", notes: "" },
    s1: { title: "Deux", notes: "" },
    s2: { title: "Trois", notes: "" },
  };
  return telmiPack(nodes, notes);
}

test("a branching story that lists its own chapters keeps its menu", async () => {
  const book = extractBook(listedBranchPack(), "chapter");
  assert.deepEqual(book.chapters.map((part) => part.listed), [true, true, false]);
  assert.deepEqual(book.chapters.map((part) => part.next), [[1, 2], [], []]);

  const story = await buildStoryFiles(listedBranchPack(), await silence(), () => {}, {});
  assert.deepEqual(story.nodes.actions.m, [{ stage: "m0" }, { stage: "m1" }], "branching among the listed parts takes the story's own list away from no part");
  assert.deepEqual(
    story.nodes.actions.c0,
    [{ stage: "m1" }, { stage: "s2" }],
    "the choice names the card of the option the story lists, and the part itself for the one it does not",
  );
});

test("a part that waits for an answer keeps that through the web export", async () => {
  const pack = hintPack(false);
  const at = pack.findIndex((entry) => entry.name.endsWith("nodes.json"));
  const graph = JSON.parse(new TextDecoder().decode(pack[at].data));
  graph.stages.s1.control.autoplay = false;
  pack[at] = { ...pack[at], data: utf8(JSON.stringify(graph)) };

  const book = extractBook(pack, "chapter");
  assert.deepEqual(
    book.chapters.map((part) => part.autoplay),
    [true, false],
    "the pack said this part waits, and the read book lost it",
  );

  const story = await buildStoryFiles(pack, await silence(), () => {}, {});
  assert.deepEqual(
    story.nodes.stages.s1.control,
    { ok: true, home: true, autoplay: false },
    "the story written back out runs on past a part that waits for its answer",
  );
  assert.deepEqual(story.nodes.stages.s0.control, { ok: false, home: true, autoplay: true });
});

test("a part that carries only its picture stays in the story", async () => {
  const pack = hintPack(false);
  const at = pack.findIndex((entry) => entry.name.endsWith("nodes.json"));
  const graph = JSON.parse(new TextDecoder().decode(pack[at].data));
  graph.stages.s1.audio = null;
  pack[at] = { ...pack[at], data: utf8(JSON.stringify(graph)) };
  pack.splice(pack.findIndex((entry) => entry.name.endsWith("audios/s1.mp3")), 1);

  const book = extractBook(pack, "chapter");
  assert.equal(book.chapters.length, 2, "the part that plays nothing was dropped from the story");

  const story = await buildStoryFiles(pack, await silence(), () => {}, {});
  assert.equal(story.nodes.stages.s1.audio, null, "a stage was pointed at a sound that was never written");
  assert.ok(!story.files.some((file) => file.name.endsWith("audios/s1.mp3")), "an empty MP3 was written for a part with no sound");
  assert.ok(story.files.some((file) => file.name.endsWith("audios/s0.mp3")));
});

/** The Lunii archive above, with a choice hanging off its first part and a part on each branch. */
function branchingStudio() {
  const story = structuredClone(STUDIO);
  story.stageNodes.push(
    { uuid: "u4", type: "stage", name: "s2", image: null, audio: "F0.mp3", okTransition: null, homeTransition: { actionNode: "m", optionIndex: 0 } },
    { uuid: "u5", type: "stage", name: "s3", image: null, audio: "G0.mp3", okTransition: null, homeTransition: { actionNode: "m", optionIndex: 0 } },
  );
  story.stageNodes.find((node) => node.uuid === "u1").okTransition = { actionNode: "choice", optionIndex: 0 };
  story.actionNodes.push({ id: "choice", name: "choice", options: ["u4", "u5"] });

  const entries = [{ name: "story.json", data: utf8(JSON.stringify(story)) }, { name: "thumbnail.png", data: utf8("x") }];
  for (const node of story.stageNodes) {
    for (const asset of [node.image, node.audio]) {
      if (asset) entries.push({ name: `assets/${asset}`, data: utf8("x") });
    }
  }
  return entries;
}

test("a Lunii archive with a choice says which parts it offers", () => {
  const book = extractBook(branchingStudio(), "chapter");
  assert.deepEqual(book.chapters.map((part) => part.next), [[2, 3], [], [], []]);
});

test("a branching story ships no card picture", async () => {
  const silent = await silence();
  const said = [];
  const letter = (number, total) => {
    said.push([number, total]);
    return `Partie ${number}/${total}`;
  };

  const branching = await buildStoryFiles(branchingStudio(), silent, () => {}, { cardLabel: letter });
  assert.equal(branching.nodes.stages.m0, undefined);
  assert.ok(
    !branching.files.some((file) => /\/m\d+\.png$/.test(file.name)),
    "a card picture was written for a story that shows none",
  );
  assert.deepEqual(said, [], "a story that shows no card asked the caller to word one");

  const ordered = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent, () => {}, { cardLabel: letter });
  const cards = ordered.files.filter((file) => /\/m\d+\.png$/.test(file.name));
  assert.ok(cards.length, "a story with a chapter menu lost its cards");
  assert.deepEqual(
    said,
    cards.map((_, n) => [n + 1, cards.length]),
    "each card drawn was lettered once with the words the caller gives",
  );
});

test("a Lunii archive with no text gives the same parts at every level", () => {
  const entries = studioEntries();
  for (const level of ["chapter", "paragraph", "sentence"]) {
    assert.deepEqual(extractBook(entries, level).chapters.map((part) => part.segments.length), [1, 1]);
  }
});

test("a story carries the picture its own cards were drawn over", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryZip(await pack("gon-ruby-mp3.zip"), silent);
  const own = findStoryCover(await readZip(story.zip));

  assert.equal(own.name, `${story.dirName}/cover.png`);
  assert.equal(findStoryCover(studioEntries()).name, "thumbnail.png");
});

/** The story the page wrote, each card carrying a picture the pack brought with it. */
function carriedPictures(story) {
  const files = new Map(story.files.map((file) => [file.name, file]));
  const nodes = structuredClone(story.nodes);
  for (let k = 0; k < 6; k += 1) {
    const name = `${story.dirName}/images/gon${k}.png`;
    nodes.stages[`m${k}`].image = `gon${k}.png`;
    files.set(name, { name, data: utf8(String(k)) });
  }
  const graph = `${story.dirName}/nodes.json`;
  files.set(graph, { name: graph, data: utf8(JSON.stringify(nodes)) });
  return [...files.values()];
}

/** The Lunii archive above, with one stage renamed and its picture named beside it. */
function studioPicture(uuid, name, image) {
  const story = structuredClone(STUDIO);
  const changed = story.stageNodes.find((node) => node.uuid === uuid);
  changed.name = name;
  changed.image = image;

  const entries = [{ name: "story.json", data: utf8(JSON.stringify(story)) }, { name: "thumbnail.png", data: utf8("x") }];
  for (const node of story.stageNodes) {
    for (const asset of [node.image, node.audio]) {
      if (asset) entries.push({ name: `assets/${asset}`, data: utf8("x") });
    }
  }
  return entries;
}

const pictureOf = (part) => part.image?.name.split("/").pop() ?? null;

test("a part keeps the picture its own card carries", async () => {
  const book = extractBook(carriedPictures(await gonStory()), "chapter");

  assert.deepEqual(book.chapters.map(pictureOf), ["gon0.png", "gon1.png", "gon2.png", "gon3.png", "gon4.png", "gon5.png"]);
});

test("a part of a story this page wrote carries no picture of its own", async () => {
  const book = extractBook((await gonStory()).files, "chapter");

  assert.deepEqual(book.chapters.map(pictureOf), [null, null, null, null, null, null]);
});

/** The story the page wrote, with one part showing the ground the page drew for it. */
function groundPicture(story) {
  const files = new Map(story.files.map((file) => [file.name, file]));
  const nodes = structuredClone(story.nodes);
  nodes.stages.s0.image = "s0.png";
  const ground = `${story.dirName}/images/s0.png`;
  files.set(ground, { name: ground, data: utf8("x") });
  const graph = `${story.dirName}/nodes.json`;
  files.set(graph, { name: graph, data: utf8(JSON.stringify(nodes)) });
  return [...files.values()];
}

test("a part keeps the ground the page drew under its card", async () => {
  const book = extractBook(groundPicture(await gonStory()), "chapter");

  assert.equal(pictureOf(book.chapters[0]), "s0.png");
});

test("the picture on a story's own cover is not given to every part", () => {
  assert.deepEqual(extractBook(studioEntries(), "chapter").chapters.map(pictureOf), [null, null]);
});

test("a Lunii part keeps the picture its archive carries", () => {
  const book = extractBook(studioPicture("u1", "一", "C1.png"), "chapter");

  assert.deepEqual(book.chapters.map(pictureOf), ["C1.png", null]);
});

test("a picture an archive drew for one of its stages is not that part's own", () => {
  assert.deepEqual(extractBook(studioPicture("u1", "s0", "C1.png"), "chapter").chapters.map(pictureOf), [null, null]);
});

test("a part takes the picture of the card it is reached from", () => {
  const book = extractBook(studioPicture("u0", "La carte", "B1.png"), "chapter");

  assert.deepEqual(book.chapters.map(pictureOf), ["B1.png", null]);
});

/** The pictures each card was drawn over, in the order the story's parts play them. */
async function groundsOf(entries, options = {}) {
  const seen = [];
  const decode = globalThis.createImageBitmap;
  globalThis.createImageBitmap = (source) => {
    seen.push(source);
    return decode(source);
  };
  try {
    await buildStoryFiles(entries, await silence(), () => {}, { cut: "chapter", ...options });
  } finally {
    globalThis.createImageBitmap = decode;
  }
  return Promise.all(seen.map((blob) => blob.arrayBuffer().then((bytes) => new TextDecoder().decode(bytes))));
}

test("each card is drawn over the picture its own part carries", async () => {
  assert.deepEqual(await groundsOf(carriedPictures(await gonStory()), { carried: true }), ["0", "1", "2", "3", "4", "5"]);
});

test("a card with no picture of its own is drawn as it was before", async () => {
  assert.deepEqual(await groundsOf((await gonStory()).files, { carried: true }), []);
  assert.deepEqual(await groundsOf(carriedPictures(await gonStory())), []);
});

test("dropping a part leaves every other card on its own picture", async () => {
  assert.deepEqual(await groundsOf(carriedPictures(await gonStory()), { carried: true, drop: [2] }), ["0", "2", "3", "4", "5"]);
});

/** The size every picture was drawn at on a card, with every picture read as `size`. */
async function cardsAt(size, entries, options = {}) {
  const decode = globalThis.createImageBitmap;
  globalThis.createImageBitmap = () => Promise.resolve({ ...size, close: () => {} });
  DRAWS.length = 0;
  try {
    await buildStoryFiles(entries, await silence(), () => {}, { cut: "chapter", ...options });
  } finally {
    globalThis.createImageBitmap = decode;
  }
  const scene = screen(options.player ?? "telmi")[0];
  // The card's own screen, not the width the picture landed at: a kept picture is
  // narrower than the card it was drawn on.
  return DRAWS.filter((draw) => draw.width === scene[0]).map((draw) => draw.args.slice(3));
}

test("a ground drawn for another player's screen fills this one instead of losing its edges", async () => {
  const carried = carriedPictures(await gonStory());

  assert.deepEqual(
    await cardsAt({ width: 640, height: 480 }, carried, { carried: true, player: "flam" }),
    Array.from({ length: 12 }, () => [320, 212]),
    "a Telmi ground onto a Flam screen is stretched, not cut",
  );
  assert.deepEqual(
    await cardsAt({ width: 640, height: 480 }, carried, { carried: true, player: "lunii" }),
    Array.from({ length: 12 }, () => [320, 240]),
    "two screens of the same shape need nothing special",
  );
  assert.deepEqual(
    await cardsAt({ width: 600, height: 400 }, carried, { carried: true, player: "flam" }),
    Array.from({ length: 12 }, () => [320, 212]),
    "a picture of no screen at all fills the Flam screen too: a cut would take part of the story away",
  );
});

test("the cover a pack ships fills the screen, one named in the user's place keeps the frame", async () => {
  const picture = { width: 600, height: 400, close: () => {} };
  const story = (await gonStory()).files;

  assert.deepEqual(
    await cardsAt({ width: 600, height: 400 }, story, { cover: picture, coverOwn: true, player: "flam" }),
    Array.from({ length: 7 }, () => [320, 212]),
    "the print cover the pack ships among its files is one of the pack's own pictures",
  );

  const framed = await cardsAt({ width: 600, height: 400 }, story, { cover: picture, player: "flam" });
  assert.equal(framed.length, 7, "six cards and the title image");
  for (const [width, height] of framed) {
    assert.equal(width, 320);
    assert.ok(height > 212, "a cover named in the user's place is cut to the frame, not distorted");
  }
});

test("a part's own picture smaller than the screen is kept on black, not grown", async () => {
  const carried = carriedPictures(await gonStory());
  const small = { width: 104, height: 136 };

  const kept = await cardsAt(small, carried, { carried: true, player: "flam" });
  assert.equal(kept.length, 12, "six cards and the six pictures they were read from");
  for (const [width, height] of kept) {
    assert.deepEqual([width, height], [104, 136], "the Flam screen shows it at the size the story made it");
  }

  FILLS.length = 0;
  FILL_INK.length = 0;
  await cardsAt(small, carried, { carried: true, player: "flam" });
  assert.equal(FILL_INK.filter((ink) => ink === "#000").length, 12, "the room around each one is black");
  assert.equal(FILL_INK.filter((ink) => ink === "#4e5c7a").length, 0, "and none of them takes the card's band");

  assert.deepEqual(
    await cardsAt({ width: 400, height: 500 }, carried, { carried: true, player: "flam" }),
    Array.from({ length: 12 }, () => [320, 212]),
    "a picture bigger than the screen is still grown to fill it",
  );
});

/** The story the page wrote, each card playing the opening of the part behind it. */
const spokenStory = async () =>
  buildStoryZip(await pack("gon-ruby-mp3.zip"), await silence(), () => {}, { cardAudioSource: "snippet" });

const soundOf = (part) => part.cardAudio?.name.split("/").pop() ?? null;
const cardSoundOf = (story, k) => story.nodes.stages[`m${k}`].audio;

test("a part keeps the sound its own card already plays", async () => {
  const book = extractBook((await spokenStory()).files, "chapter");

  assert.deepEqual(book.chapters.map(soundOf), ["c0.mp3", "c1.mp3", "c2.mp3", "c3.mp3", "c4.mp3", "c5.mp3"]);
});

test("a card that plays nothing leaves its part without a sound", async () => {
  const book = extractBook((await gonStory()).files, "chapter");

  assert.deepEqual(book.chapters.map(soundOf), [null, null, null, null, null, null]);
});

test("a Lunii part keeps the sound its archive carries on its card", () => {
  const book = extractBook(studioEntries(), "chapter");

  assert.deepEqual(book.chapters.map(soundOf), ["B0.mp3", "D0.mp3"]);
});

/** The Lunii archive above, its cover opening straight onto its first part. */
function studioCoverOpening() {
  const story = structuredClone(STUDIO);
  story.stageNodes = story.stageNodes.filter((node) => node.uuid !== "u0");
  story.stageNodes[0].okTransition = { actionNode: "s0", optionIndex: 0 };
  story.actionNodes[0].options = ["u2"];

  const entries = [{ name: "story.json", data: utf8(JSON.stringify(story)) }, { name: "thumbnail.png", data: utf8("x") }];
  for (const node of story.stageNodes) {
    for (const asset of [node.image, node.audio]) {
      if (asset) entries.push({ name: `assets/${asset}`, data: utf8("x") });
    }
  }
  return entries;
}

test("the sound on a story's own cover is not taken as a card sound", () => {
  const book = extractBook(studioCoverOpening(), "chapter");

  assert.deepEqual(book.chapters.map(soundOf), [null, "D0.mp3"]);
});

test("a card the story already speaks keeps its own audio", async () => {
  const own = await spokenStory();
  const again = await buildStoryFiles(own.files, await silence(), () => {}, { cardAudioSource: "voice" });

  assert.deepEqual(again.book.chapters.map((_, k) => cardSoundOf(again, k)), [
    "c0.mp3",
    "c1.mp3",
    "c2.mp3",
    "c3.mp3",
    "c4.mp3",
    "c5.mp3",
  ]);
  const brought = own.files.find((file) => file.name === `${own.dirName}/audios/c0.mp3`);
  const written = again.files.find((file) => file.name === `${again.dirName}/audios/c0.mp3`);
  assert.deepEqual([...written.data], [...brought.data]);
});

test("a silent card silences the sound the story brought", async () => {
  const again = await buildStoryFiles((await spokenStory()).files, await silence(), () => {}, { cardAudioSource: "off" });

  assert.deepEqual(again.book.chapters.map((_, k) => cardSoundOf(again, k)), [null, null, null, null, null, null]);
});

test("a card the story runs straight through keeps no sound", async () => {
  const own = await spokenStory();
  const run = await buildStoryFiles(own.files, await silence(), () => {}, {
    cardAudioSource: "snippet",
    autoplay: true,
    pauseAfter: "never",
  });

  assert.deepEqual(run.book.chapters.map((_, k) => cardSoundOf(run, k)), [null, null, null, null, null, null]);
});

test("dropping a part leaves every other card its own sound", async () => {
  const own = await spokenStory();
  const kept = await buildStoryFiles(own.files, await silence(), () => {}, { cardAudioSource: "voice", drop: [2] });

  assert.deepEqual(kept.book.chapters.map((_, k) => cardSoundOf(kept, k)), ["c0.mp3", "c1.mp3", "c2.mp3", "c3.mp3", "c4.mp3"]);
  const second = kept.files.find((file) => file.name === `${kept.dirName}/audios/c1.mp3`);
  const brought = own.files.find((file) => file.name === `${own.dirName}/audios/c2.mp3`);
  assert.deepEqual([...second.data], [...brought.data]);
});

test("the written zip reads back identically", async () => {
  const silent = new Uint8Array(await readFile(join(ROOT, "web/silence.mp3")));
  const story = await buildStoryFiles(await pack("gon-ruby-mp3.zip"), silent);
  const dir = await mkdtemp(join(tmpdir(), "daisy2telmi-"));
  const written = await writeZip(story.files);
  const back = await readZip(written);

  assert.equal(back.length, story.files.length);
  back.forEach((entry, index) => {
    assert.equal(entry.name, story.files[index].name);
    assert.equal(entry.data.length, story.files[index].data.length);
  });
  assert.ok(dir);
});

test("a label that only numbers the part is not a title", () => {
  for (const [label, code] of [
    ["Chapitre 1", "fr"],
    ["CHAPITRE IV", "fr"],
    ["Chapitre 1er", "fr"],
    ["Part 2", "en"],
    ["第 1 章", "zh"],
    ["الفصل 2", "ar"],
    ["Kapitel 3", "de"],
    ["1", "en"],
  ]) {
    assert.equal(partTitle(label, chapterWords(code)), "", `${code}: ${label}`);
  }
});

test("a label with a name beside the number is the part's title", () => {
  for (const [label, code] of [
    ["Chapitre 1 : Le lapin", "fr"],
    ["La fee des bois", "fr"],
    ["Kapitel 3 - Der Wald", "de"],
    ["Chapter 2: The invisible dog", "en"],
  ]) {
    assert.equal(partTitle(label, chapterWords(code)), label, `${code}: ${label}`);
  }
});

export { PACK };
