// The story graph a Flam pack keeps as a Lua table, read by the page.
// Each case mirrors the one in tests/test_lua_table.py.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { LuaError, parse } = await import("../../web/lua.js");

const fixture = (name) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url));

test("the table a return leads", async () => {
  assert.deepEqual(parse('return { title = "Asuna", total = 3 }'), { title: "Asuna", total: 3 });
});

test("a run of values comes back as a list", async () => {
  assert.deepEqual(parse("return { 1, 2, 3 }"), [1, 2, 3]);
});

test("named fields and a run do not mix", async () => {
  assert.deepEqual(parse("return { 1, two = 2 }"), { 1: 1, two: 2 });
});

test("a field named by a string holds that string", async () => {
  assert.deepEqual(parse('return { ["start action"] = 1, [2] = "b" }'), { "start action": 1, 2: "b" });
});

test("the shapes the story table is built from", async () => {
  const text = `
return {
  meta = { title = "Asuna", subtitle = "" },
  totalChapters = 2,
  start = { action = "m", index = 0 },
  title = nil,
  stages = {
    m0 = { audio = "s0.mp3", ok = { action = "s0", index = 0 }, ctrl = { ok = true, autoplay = false } }
  },
  actions = { m = { { stage = "m0" }, { stage = "m1", cond = { { chapter = 1 } } } } }
}
`;
  assert.deepEqual(parse(text), {
    meta: { title: "Asuna", subtitle: "" },
    totalChapters: 2,
    start: { action: "m", index: 0 },
    title: null,
    stages: {
      m0: { audio: "s0.mp3", ok: { action: "s0", index: 0 }, ctrl: { ok: true, autoplay: false } },
    },
    actions: { m: [{ stage: "m0" }, { stage: "m1", cond: [{ chapter: 1 }] }] },
  });
});

test("an empty table", async () => {
  assert.deepEqual(parse("return { ctrl = {} }"), { ctrl: {} });
});

test("the numbers the writer emits", async () => {
  assert.deepEqual(parse("return { -1, 1.5, -2.25, 1e3, 0.0 }"), [-1, 1.5, -2.25, 1000, 0]);
});

test("the escapes the writer emits", async () => {
  assert.deepEqual(parse('return { "a\\"b", "c\\\\d", "e\\nf", "g\\rg", "\\233" }'), [
    'a"b',
    "c\\d",
    "e\nf",
    "g\rg",
    "é",
  ]);
});

test("the header and the separators are not part of the table", async () => {
  const text = `-- written by daisy2telmi, do not edit by hand
return {
  a = 1,;
  b = 2,
}
`;
  assert.deepEqual(parse(text), { a: 1, b: 2 });
});

test("a table that is never closed is refused", async () => {
  assert.throws(() => parse("return { a = 1"), (e) => e instanceof LuaError && /never closed/.test(e.message));
});

test("a bare name is not a value", async () => {
  assert.throws(() => parse("return { a = chapter }"), (e) => e instanceof LuaError && /not a value/.test(e.message));
});

test("a field key that is never closed is refused", async () => {
  assert.throws(() => parse('return { ["a" = 1 }'), (e) => e instanceof LuaError && /expected \]/.test(e.message));
});

test("a second table after the first is refused", async () => {
  assert.throws(
    () => parse("return { a = 1 } { b = 2 }"),
    (e) => e instanceof LuaError && /more than one/.test(e.message),
  );
});

test("a character the reader has no rule for is refused", async () => {
  assert.throws(() => parse("return { a = 1 @ 2 }"), (e) => e instanceof LuaError && /unexpected/.test(e.message));
});

test("the graph the Python writer wrote comes back as the graph it was written from", async () => {
  assert.deepEqual(parse(fixture("graph.lua").toString("utf8")), JSON.parse(fixture("graph.json").toString("utf8")));
});
