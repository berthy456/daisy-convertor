// The Flam's own pack, written by the page.
//
// `fixtures/flam/` holds a converted Telmi story and what the desktop build wrote out
// of it; `tools/make_web_flam_fixture.py` writes both. The pictures the page draws on
// its own canvas are compared by name only — Node has no real canvas — and every other
// entry byte for byte.

import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { installCanvasStub } from "./canvas-stub.mjs";

installCanvasStub();

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const FIXTURE = new URL("./fixtures/flam/", import.meta.url);

const { buildFlamPk, flamRuntime, md5, packName, replacedText } = await import("../../web/flam.js");
const { readZip } = await import("../../web/zip.js");
const { decode } = await import("../../web/lif.js");
const { formatOf, readStory, walk } = await import("../../web/emulator.js");
const { parse } = await import("../../web/lua.js");

const utf8 = (text) => new TextEncoder().encode(text);
const fixture = (name) => readFileSync(new URL(name, FIXTURE));
const pack = JSON.parse(fixture("pack.json").toString("utf8"));

// The pictures the page draws on its own canvas, which Node cannot draw.
const drawn = (name) => name.startsWith("img/") && name !== "img/empty.lif" && !name.startsWith("img/script/");

// The page fetches the story runtime from its own folder; the test answers with the
// files on disk, so the loader itself is the one the page runs.
globalThis.fetch = async (url) => {
  const path = String(url).replace("./flam_runtime/", "");
  try {
    const data = readFileSync(`${ROOT}web/flam_runtime/${path}`);
    const buffer = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
    return {
      ok: true,
      status: 200,
      arrayBuffer: async () => buffer,
      text: async () => Buffer.from(buffer).toString("utf8"),
    };
  } catch {
    return { ok: false, status: 404 };
  }
};

const storyFiles = () => {
  const root = fileURLToPath(FIXTURE) + "story";
  return readdirSync(root, { recursive: true, encoding: "utf8" })
    .filter((name) => statSync(`${root}/${name}`).isFile())
    .sort()
    .map((name) => ({ name: `story/${name}`, data: new Uint8Array(readFileSync(`${root}/${name}`)) }));
};

const story = () => ({
  dirName: "story",
  metadata: JSON.parse(fixture("story/metadata.json").toString("utf8")),
  nodes: JSON.parse(fixture("story/nodes.json").toString("utf8")),
  notes: JSON.parse(fixture("story/notes.json").toString("utf8")),
  files: storyFiles(),
});

const built = await buildFlamPk(story(), { runtime: await flamRuntime() });
const written = new Map((await readZip(built.bytes)).map((entry) => [entry.name, entry.data]));

test("the page writes the pack the desktop build writes", () => {
  assert.deepEqual([...written.keys()], pack.entries, "the entries differ, or are not in the launcher's order");
  assert.deepEqual(pack.drawn, [...written.keys()].filter((name) => drawn(name)), "the pictures differ");
});

test("every entry the page does not draw is the one the desktop build wrote", () => {
  for (const [name, base64] of Object.entries(pack.bytes)) {
    const want = Buffer.from(base64, "base64");
    const got = written.get(name);
    assert.ok(got, `the page wrote no ${name}`);
    assert.equal(Buffer.compare(Buffer.from(got), want), 0, `${name} differs`);
  }
});

test("the pack is named after its title and its id", () => {
  assert.equal(built.name, pack.name);
});

test("the story graph is one Lua table the launcher returns", () => {
  const text = Buffer.from(written.get("script/nodes.lua")).toString("utf8");
  assert.ok(text.startsWith("-- written by daisy2telmi, do not edit by hand\nreturn {\n"));
  assert.ok(text.includes('title = "Wesh la fée"'), "the title did not reach the graph");
  assert.ok(text.includes('name = "pièce dorée"'), "the inventory item did not reach the graph");
  assert.ok(text.includes("totalChapters = 3"), "the longest run was not counted");
});

test("the pack begins on the chapter it starts on, and keeps its menu", () => {
  const graph = parse(Buffer.from(written.get("script/nodes.lua")).toString("utf8"));
  assert.deepEqual(graph.actions[graph.start.action], [{ stage: "m0" }]);
  assert.deepEqual(graph.actions.m, [{ stage: "m0" }, { stage: "m1" }, { stage: "m2" }]);
});

test("the cards announcing the parts are marked their titles", () => {
  const graph = parse(Buffer.from(written.get("script/nodes.lua")).toString("utf8"));
  assert.deepEqual(
    ["m0", "m1", "m2"].map((name) => graph.stages[name].role),
    ["title", "title", "title"],
  );
  assert.ok(
    ["s0", "s1", "s2"].every((name) => graph.stages[name].role === undefined),
    "a part was marked a title beside its card",
  );
});

test("a node id is never written as a part's name", async () => {
  // The launcher prints the words the pack put on the stage, so a pack carrying `s1`
  // there showed its chapter menu as `s1`, `s420`, `s176`. A title an author wrote stays.
  const runtime = await flamRuntime();
  const named = async (titles) => {
    const notes = { ...story().notes };
    for (const [name, title] of Object.entries(titles)) notes[name] = { title, notes: "" };
    const built = await buildFlamPk({ ...story(), notes }, { runtime });
    const entry = (await readZip(built.bytes)).find((one) => one.name === "script/nodes.lua");
    const graph = parse(Buffer.from(entry.data).toString("utf8"));
    return ["s0", "s1", "s2"].map((name) => graph.stages[name].text ?? null);
  };

  assert.deepEqual(await named({ s0: "s1", s1: "s2", s2: "s3" }), [null, null, null], "the next node's id reached the card");
  assert.deepEqual(await named({ s0: "a170", s1: "a170", s2: "a170" }), [null, null, null], "an action id reached the card");
  assert.deepEqual(
    await named({ s0: "Le capuchon 0", s1: "Le capuchon 1", s2: "Le capuchon 2" }),
    ["Le capuchon 0", "Le capuchon 1", "Le capuchon 2"],
    "an author's title was dropped",
  );
});

test("the silent sound and its seek table are the launcher's own", () => {
  assert.equal(written.get("sounds/silent.mp3").length, 10_008);
  assert.equal(written.get("sounds/silent.mp3map").length, 12);
});

test("the empty picture is the eight pixels the launcher draws nothing on", () => {
  const empty = Buffer.from(written.get("img/empty.lif"));
  assert.equal(empty.subarray(0, 4).toString("latin1"), "liff");
  assert.deepEqual([...empty.subarray(4, 12)], [0, 0, 0, 8, 0, 0, 0, 8], "not an 8 by 8 picture");
  assert.deepEqual([...empty.subarray(-8)], [...new Array(7).fill(0), 1], "no end marker");
});

test("the pictures the page draws fit the boxes the launcher gives them", async () => {
  const box = (name) => {
    const picture = decode(written.get(name));
    return [picture.width, picture.height];
  };
  assert.deepEqual(box("img/m0.lif"), [320, 212], "a scene is not the launcher's own screen");
  assert.deepEqual(box("img/m1.lif"), [320, 212], "a scene is not the launcher's own screen");
  assert.deepEqual(box("img/m2.lif"), [320, 212], "a scene is not the launcher's own screen");
  assert.deepEqual(box("img/thumbnail.lif"), [104, 136], "not the library's own thumbnail box");
  assert.deepEqual(box("img/title.lif"), [89, 59], "ran past the 89 x 120 title slot");
  assert.deepEqual(box("img/i0_inv.lif"), [128, 85], "ran past the 128 x 128 inventory box");
});

test("the page ships the story runtime the desktop build ships", () => {
  const tree = (root) =>
    readdirSync(root, { recursive: true, encoding: "utf8" })
      .filter((name) => statSync(`${root}/${name}`).isFile())
      .sort();
  const web = `${ROOT}web/flam_runtime`;
  const app = `${ROOT}src/daisy2telmi/flam_runtime`;
  assert.deepEqual(tree(web), tree(app), "the two copies hold different files");
  for (const name of tree(web)) {
    assert.deepEqual(readFileSync(`${web}/${name}`), readFileSync(`${app}/${name}`), `${name} differs`);
  }
});

test("the pack carries the whole story runtime the launcher needs", () => {
  // The engine's two files sit outside the manifest, under the names its `require` uses.
  const source = (name) => {
    const head = { "main.lua": "engine/main.lua", "script/story.lua": "engine/story.lua" }[name];
    return head ?? `runtime/${name}`;
  };
  const held = [...written.keys()].filter((name) => pack.runtime.includes(name)).sort();
  assert.deepEqual(pack.runtime, held, "the pack lost a runtime file");
  for (const name of pack.runtime) {
    assert.deepEqual(
      Buffer.from(written.get(name)),
      readFileSync(`${ROOT}web/flam_runtime/${source(name)}`),
      `${name} is not the runtime the page ships`,
    );
  }
});

test("the pack the page wrote reads back in the player", async () => {
  const entries = await readZip(built.bytes);
  assert.equal(formatOf(entries), "flam");
  const story = await readStory(entries);
  assert.equal(story.title, "Wesh la fée");
  assert.equal(story.machine, "flam");
  assert.equal(story.start, "m0");
  assert.deepEqual(story.chapters, ["m0", "m1", "m2"]);
  assert.equal(walk(story, "m0", "ok"), "s0");
  assert.equal(walk(story, "s0", "home"), "m0");
  // A chapter's own clip has no OK button: only its end forces the next stage.
  assert.equal(walk(story, "s0", "ok"), null);
  assert.equal(walk(story, "s2", "next"), "m0");
  // The wheel walks the run of chapters, and stops at its ends.
  assert.equal(walk(story, "m2", "up"), "m1");
  assert.equal(walk(story, "m2", "down"), null);
});

test("the id is the story uuid, hashed the way the launcher keys a story", () => {
  const digest = md5(utf8(story().metadata.uuid));
  const hex = (bytes) => [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  assert.equal(Buffer.from(written.get("uuid.bin")).toString("hex"), hex(digest));
});

test("a story read off a card keeps the id the card named it by", async () => {
  const cardUuid = "9a36cccd-1111-2222-3333-444444444444";
  const source = story();
  source.metadata.card_uuid = cardUuid;
  const again = await buildFlamPk(source, { runtime: await flamRuntime() });
  const entries = new Map((await readZip(again.bytes)).map((entry) => [entry.name, entry.data]));
  assert.equal(Buffer.from(entries.get("uuid.bin")).toString("hex"), cardUuid.replace(/-/g, ""));
});

test("md5 as every implementation writes it", () => {
  const hex = (bytes) => [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  const vectors = [
    ["", "d41d8cd98f00b204e9800998ecf8427e"],
    ["a", "0cc175b9c0f1b6a831c399e269772661"],
    ["abc", "900150983cd24fb0d6963f7d28e17f72"],
    ["message digest", "f96b697d7cb7938d525a2f31aaf161d0"],
    ["The quick brown fox jumps over the lazy dog", "9e107d9d372bb6826bd81d3542a419d6"],
    ["0123456789".repeat(8), "0faef1f4cb01d560d59016a2d5e91da6"],
    ["flam", "2d1c78a165d1f3a5444caf4afe8e2d72"],
  ];
  for (const [text, want] of vectors) assert.equal(hex(md5(utf8(text))), want, text);
});

test("the pack name keeps the launcher's tail and cleans the title", () => {
  const digest = md5(utf8("flam"));
  assert.equal(packName("Wesh la fée", digest), "Wesh_la_f_e.flam.2D1C78A1.plain.pk");
  assert.equal(packName("日本語", digest), "story.flam.2D1C78A1.plain.pk");
  assert.equal(packName("", digest), "story.flam.2D1C78A1.plain.pk");
});

test("the replaced characters are named by their code point", () => {
  const replaced = new Map([
    ["→", "-"],
    ["𝓪", ""],
    ["€", "E"],
  ]);
  assert.equal(replacedText(replaced), "U+20AC -> 'E', U+2192 -> '-', U+1D4EA -> (dropped)");
});
