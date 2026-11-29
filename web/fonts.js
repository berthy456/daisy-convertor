// The typefaces the cards are lettered with, and which of them can write a line.
//
// The page draws with the same three files the app ships, and asks them the same
// question: the first typeface that has a glyph for every character of a line is the
// one that line is lettered with. The answer comes from the file's own `cmap`, so a
// card the page draws says the same words in the same letters as the card the app draws.
//
// A typeface is fetched only when a line needs it: a book written in Latin never
// downloads the Chinese one.

const TYPEFACES = {
  latin: { family: "Arimo", file: "fonts/Arimo.ttf" },
  arabic: { family: "Noto Sans Arabic", file: "fonts/NotoSansArabic.ttf" },
  chinese: { family: "Noto Sans SC", file: "fonts/NotoSansSC-Regular.otf" },
};

// Asked in this order, as the app asks them. Digits and punctuation are in all three,
// so a bare number keeps the typeface it always had.
export const SCRIPTS = ["latin", "arabic", "chinese"];

const glyphs = new Map();
const loading = new Map();

async function bytesOf(file) {
  const url = new URL(file, import.meta.url);
  if (url.protocol === "file:") {
    const { readFile } = await import("node:fs/promises");
    return new Uint8Array(await readFile(url));
  }
  return new Uint8Array(await (await fetch(url)).arrayBuffer());
}

function directory(data) {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const tables = new Map();
  for (let i = 0; i < view.getUint16(4); i += 1) {
    const at = 12 + i * 16;
    tables.set(String.fromCharCode(...data.subarray(at, at + 4)), [view.getUint32(at + 8), view.getUint32(at + 12)]);
  }
  return [view, tables];
}

// The subtables in the order they answer for a character: the 16-bit one first, which
// every one of the three has, then the 8-bit one, which a font without a 16-bit table
// still writes its letters into.
const SUBTABLES = [
  [3, 10],
  [0, 4],
  [3, 1],
  [0, 3],
  [0, 6],
  [0, 1],
];

function format4(view, at) {
  const segments = view.getUint16(at + 6) / 2;
  const ends = at + 14;
  const starts = ends + segments * 2 + 2;
  const deltas = starts + segments * 2;
  const offsets = deltas + segments * 2;
  return (code) => {
    let low = 0;
    let high = segments - 1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (view.getUint16(ends + middle * 2) < code) low = middle + 1;
      else high = middle - 1;
    }
    if (low === segments || view.getUint16(starts + low * 2) > code) return 0;
    const delta = view.getUint16(deltas + low * 2);
    const shift = view.getUint16(offsets + low * 2);
    if (shift === 0) return (code + delta) & 0xffff;
    const glyph = view.getUint16(offsets + low * 2 + shift + (code - view.getUint16(starts + low * 2)) * 2);
    return glyph === 0 ? 0 : (glyph + delta) & 0xffff;
  };
}

function format12(view, at) {
  const groups = view.getUint32(at + 12);
  const first = at + 16;
  return (code) => {
    let low = 0;
    let high = groups - 1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      const group = first + middle * 12;
      const start = view.getUint32(group);
      const end = view.getUint32(group + 4);
      if (code < start) high = middle - 1;
      else if (code > end) low = middle + 1;
      else return view.getUint32(group + 8) + (code - start);
    }
    return 0;
  };
}

/** `data`: one typeface's bytes. Answers whether it has a glyph for one code point. */
function cmapOf(data) {
  const [view, tables] = directory(data);
  const found = tables.get("cmap");
  if (!found) throw new Error("this typeface names no characters");
  const [cmap] = found;
  const records = [];
  for (let i = 0; i < view.getUint16(cmap + 2); i += 1) {
    const at = cmap + 4 + i * 8;
    records.push([view.getUint16(at), view.getUint16(at + 2), cmap + view.getUint32(at + 4)]);
  }
  for (const [platform, encoding] of SUBTABLES) {
    const record = records.find(([p, e]) => p === platform && e === encoding);
    if (!record) continue;
    const format = view.getUint16(record[2]);
    if (format === 4) return format4(view, record[2]);
    if (format === 12) return format12(view, record[2]);
  }
  throw new Error("this typeface names its characters in a way the page cannot read");
}

async function load(script) {
  const bytes = await bytesOf(TYPEFACES[script].file);
  const glyphOf = cmapOf(bytes);
  if (typeof FontFace !== "undefined") {
    const face = new FontFace(TYPEFACES[script].family, bytes);
    await face.load();
    document.fonts.add(face);
  }
  return glyphOf;
}

function typeface(script) {
  const known = glyphs.get(script);
  if (known) return Promise.resolve(known);
  const started = loading.get(script);
  if (started) return started;
  const pending = load(script).then((glyphOf) => {
    glyphs.set(script, glyphOf);
    loading.delete(script);
    return glyphOf;
  });
  pending.catch(() => loading.delete(script));
  loading.set(script, pending);
  return pending;
}

/** The typeface a line is lettered with: the first of the three that can write all of it.
 *
 * A line none of them writes is left to the first, which drops the characters it has
 * no glyph for.
 */
export async function scriptOf(text) {
  const characters = [...(text ?? "").split(/\s+/u).join(" ")];
  for (const script of SCRIPTS) {
    const glyphOf = await typeface(script);
    if (characters.every((character) => glyphOf(character.codePointAt(0)))) return script;
  }
  return SCRIPTS[0];
}

/** `scriptOf` for a line whose typefaces were already fetched, as every drawing function
 * below fetches them before it measures anything. */
export function scriptHere(text) {
  const characters = [...(text ?? "").split(/\s+/u).join(" ")];
  let first = null;
  for (const script of SCRIPTS) {
    const glyphOf = glyphs.get(script);
    if (!glyphOf) continue;
    first ??= script;
    if (characters.every((character) => glyphOf(character.codePointAt(0)))) return script;
  }
  return first ?? SCRIPTS[0];
}

/** The CSS family of one typeface, for the canvas's `font`. */
export function family(script) {
  return TYPEFACES[script].family;
}

/** `text` with every character the typeface has no glyph for turned into a space. */
export function letterable(script, text) {
  const glyphOf = glyphs.get(script);
  if (!glyphOf) return text;
  return [...text].map((character) => (glyphOf(character.codePointAt(0)) ? character : " ")).join("");
}

/** The words of `text` one typeface can letter, or nothing when it has no letters for any of them. */
export function lettered(script, text) {
  const kept = letterable(script, text).split(/\s+/u).join(" ");
  return /\p{Alpha}/u.test(kept) ? kept : "";
}

/** Fetching the typefaces a list of lines will be lettered with, before any of them is measured. */
export async function prepare(texts) {
  for (const line of texts) await scriptOf(line);
}
