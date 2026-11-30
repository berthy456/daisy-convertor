// Write a book back out as a DAISY 2.02 pack.
//
// `ncc.html` carries the book's text and its table of contents; every part gets one
// `.smil` pairing the audio with the words it was read over, and one `.mp3`. It is the
// layout a DAISY 2.02 producer writes, and web/daisy.js reads it back.
//
// The audio is the pack's own MP3. This page has no voice, so a part the pack never
// recorded cannot be written here.

import { extractBook, normalizePath } from "./daisy.js";
import { digits, safeName } from "./playlist.js";
import { concatSegments, mp3Duration } from "./mp3.js";
import { writeZip } from "./zip.js";

const FORMAT = "Daisy 2.02";

// A chapter's length is measured twice: once off the file this page wrote, once by
// adding up the trim points the pack gave its synced text. Joining whole MP3s keeps
// each file's own padding, so the chapter comes out a little longer than the clips it
// was made of — about 0.12 s per clip on this repo's reference pack. Further apart
// than that, the marks no longer say where the words are, and the chapter is written
// as one piece of audio.
const CLIP_SLACK = 0.25;

// How far off a clip's own trim points a mark may sit and still be read as part of it:
// the reader merges back-to-back clips at this tolerance, so the same slack covers here.
const TRIM_EPSILON = 0.005;

const escapeText = (value) => String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const escapeAttr = (value) =>
  escapeText(value)
    .replace(/"/g, "&quot;")
    .replace(/\t/g, "&#9;")
    .replace(/\n/g, "&#10;")
    .replace(/\r/g, "&#13;");

export const attrs = (pairs) => pairs.map(([name, value]) => ` ${name}="${escapeAttr(value)}"`).join("");
export const meta = (name, content) => `<meta${attrs([["name", name], ["content", content]])} />`;

/** The short name a DAISY pack prefixes its part files with: `gonrub0001.mp3`. */
export const prefix = (title) => ((title.match(/[0-9A-Za-z]/g) ?? []).slice(0, 6).join("") || "book").toLowerCase();

/** `00:22:56`, or `00:00:07.197` with `millis`: the shape the timing metadata takes. */
export function clock(seconds, millis = false) {
  let rest = Math.round(seconds * 1000);
  const hours = Math.floor(rest / 3_600_000);
  rest -= hours * 3_600_000;
  const minutes = Math.floor(rest / 60_000);
  rest -= minutes * 60_000;
  const secs = Math.floor(rest / 1000);
  const thousandths = rest - secs * 1000;
  const tail = millis ? `.${String(thousandths).padStart(3, "0")}` : "";
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}${tail}`;
}

/** A SMIL clip's place on its own audio: `npt=83.500s`. */
export const npt = (seconds) => `npt=${Math.max(0, seconds).toFixed(3)}s`;

/** A SMIL `<seq>`'s length: `83.500s`. */
export const dur = (seconds) => `${Math.max(0, seconds).toFixed(3)}s`;

/** Seconds one synced clip plays: the pack's trim points, or the whole file. */
function clipLength(span, bytesOfSrc) {
  if (span.begin != null && span.end != null) return span.end - span.begin;
  const total = mp3Duration(bytesOfSrc(span.src));
  if (total === null) return null;
  if (span.begin != null) return total - span.begin;
  if (span.end != null) return span.end;
  return total;
}

/** Each clip of the chapter's audio, and the second it starts at. */
function timeline(chapter, bytesOfSrc) {
  const clips = [];
  let elapsed = 0;
  for (const segment of chapter.segments ?? []) {
    const length = clipLength(segment, bytesOfSrc);
    if (length === null || length <= 0) return [];
    clips.push([segment, elapsed]);
    elapsed += length;
  }
  return clips;
}

/** Where one mark sits on the chapter's audio, when one of its clips carries it. */
function placed(span, clips) {
  if (span.begin == null || span.end == null) return null;
  for (const [segment, offset] of clips) {
    if (segment.src !== span.src || segment.begin == null || segment.end == null) continue;
    if (segment.begin - TRIM_EPSILON <= span.begin && span.end <= segment.end + TRIM_EPSILON) {
      return [offset + span.begin - segment.begin, offset + span.end - segment.begin];
    }
  }
  return null;
}

/**
 * The pack's marks as (words, seconds from the chapter's start, seconds long).
 *
 * Empty when a mark has no words or no length to place it at: these trim points are
 * the only clock this writer has, and a chapter it cannot time gets no sync.
 *
 * A mark is put where the pack put it on the chapter's audio, so the clips the pack
 * left unmarked — its pauses — do not drag the marks after them early. A mark no clip
 * of the chapter carries is laid after the last mark instead.
 */
export function synced(chapter, bytesOfSrc) {
  const clips = timeline(chapter, bytesOfSrc);
  const marks = [];
  for (const span of chapter.spans) {
    const words = span.text.trim();
    const length = clipLength(span, bytesOfSrc);
    if (!words || length === null || length <= 0) return [];
    const previous = marks[marks.length - 1];
    let at = placed(span, clips);
    if (at && previous && at[0] < previous[2]) at = null;
    if (!at) {
      const begin = previous ? previous[2] : 0;
      at = [begin, begin + length];
    }
    if (previous && previous[0] === words) {
      // A pack that wrote one mark for a whole level repeats its heading on every
      // clip of that level: the words cover all of them.
      marks[marks.length - 1] = [words, previous[1], Math.max(previous[2], at[1])];
      continue;
    }
    marks.push([words, at[0], at[1]]);
  }
  return marks;
}

/** The chapter's words when they cannot be timed: one line per paragraph. */
export const paragraphs = (chapter) => (chapter.body ?? "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

/** One element holding elements of its own, indented the way a DAISY producer writes them. */
export function block(tag, pairs, children, level) {
  const pad = " ".repeat(2 * (level + 1));
  return `<${tag}${attrs(pairs)}>\n${children.map((child) => `${pad}${child}`).join("\n")}\n${" ".repeat(2 * level)}</${tag}>`;
}

/** One element holding only words. */
export const leaf = (tag, pairs, text) =>
  text === null ? `<${tag}${attrs(pairs)} />` : `<${tag}${attrs(pairs)}>${escapeText(text)}</${tag}>`;

export const XML_HEAD = '<?xml version="1.0" encoding="UTF-8"?>';

/**
 * The NCC: the book's metadata, its outline, and the text every SMIL points at.
 * `files` is how many files the pack holds once this one is written.
 */
export function ncc(book, front, parts, files, generator) {
  const head = [
    meta("dc:format", FORMAT),
    meta("dc:title", book.title),
    ...(book.author ? [meta("dc:creator", book.author)] : []),
    ...(book.publisher ? [meta("dc:publisher", book.publisher)] : []),
    ...(book.language ? [meta("dc:language", book.language)] : []),
    ...(book.identifier ? [meta("dc:identifier", book.identifier)] : []),
    ...(book.source ? [meta("dc:source", book.source)] : []),
    ...(book.narrator ? [meta("ncc:narrator", book.narrator)] : []),
    meta("ncc:generator", generator),
    meta("ncc:charset", "utf-8"),
    meta("ncc:totalTime", clock([front, ...parts].filter(Boolean).reduce((sum, part) => sum + part.duration, 0))),
    meta("ncc:tocItems", String(parts.length)),
    meta("ncc:depth", front ? "2" : "1"),
    meta("ncc:files", String(files)),
    meta("ncc:setInfo", "1 of 1"),
    meta("ncc:footnotes", "0"),
    meta("ncc:sidebars", "0"),
    meta("ncc:pageNormal", "0"),
  ];

  const body = [
    front
      ? block("h1", [["class", "title"], ["id", front.heading]], [leaf("a", [["href", `${front.smil}#${front.stem}`]], book.title)], 2)
      : leaf("h1", [["class", "title"]], book.title),
  ];
  for (const part of parts) {
    body.push(block("h2", [["id", part.heading]], [leaf("a", [["href", `${part.smil}#${part.stem}`]], part.title)], 2));
    part.paragraphs.forEach((words, index) => body.push(leaf("p", [["id", `${part.stem}p${index + 1}`]], words)));
  }

  const root = block(
    "html",
    [["xmlns", "http://www.w3.org/1999/xhtml"], ...(book.language ? [["xml:lang", book.language]] : [])],
    [block("head", [], [leaf("title", [], book.title), ...head], 1), block("body", [], body, 1)],
    0,
  );
  return `${XML_HEAD}\n${root}\n`;
}

/** One part's SMIL: its audio cut into the pieces the NCC's paragraphs were read over. */
export function smil(part, generator) {
  const head = [
    meta("dc:format", FORMAT),
    meta("ncc:generator", generator),
    meta("ncc:timeInThisSmil", clock(part.duration, true)),
    meta("ncc:totalElapsedTime", clock(part.elapsed, true)),
  ];
  const clips = part.marks.length
    ? part.marks.map(([words, begin, end], index, all) =>
        block(
          "par",
          [["id", `${part.stem}p${index + 1}`]],
          [
            leaf("audio", [
              ["src", part.audio],
              ["clip-begin", npt(begin)],
              // The last paragraph holds to the end of the audio: the file is a little
              // longer than the clips it was joined from, and a reader should not sit
              // through that tail with nothing highlighted.
              ["clip-end", npt(index === all.length - 1 ? part.duration : Math.min(end, part.duration))],
            ], null),
            leaf("text", [["src", `ncc.html#${part.stem}p${index + 1}`]], null),
          ],
          3,
        ),
      )
    : [
        block(
          "par",
          [["id", `${part.stem}p1`]],
          [leaf("audio", [["src", part.audio], ["clip-begin", npt(0)], ["clip-end", npt(part.duration)]], null)],
          3,
        ),
      ];
  const root = block(
    "smil",
    [],
    [block("head", [], head, 1), block("body", [], [block("seq", [["id", part.stem], ["dur", dur(part.duration)]], clips, 2)], 1)],
    0,
  );
  return `${XML_HEAD}\n${root}\n`;
}

/**
 * The pack's audio on disk, and a description of every part the pack is made of.
 *
 * `files` holds the MP3s; `front`, `parts` and `step` let a writer add the documents
 * of its own layout. See web/daisy3.js for the other one.
 *
 * entries: [{name, data}] of a DAISY pack.
 * onProgress(label, done, total): optional progress callback.
 * options.cut: where to cut the book. options.drop: 1-based part numbers to leave out.
 * options.version: the converter's version, written into ncc:generator.
 * options.documents: how many documents the writer adds after the audio, which sets the
 *   progress total.
 *
 * The part files are named `<prefix>0000` for the front matter and `<prefix>` plus the
 * part number for every chapter, which is what a DAISY player sorts by.
 */
export async function packParts(entries, onProgress = () => {}, options = {}) {
  const cut = options.cut ?? "chapter";
  const book = extractBook(entries, cut);
  if (!book.chapters.length) throw new Error("no chapter with audio or text found in this pack");
  const silent = book.chapters.filter((chapter) => !chapter.segments.length);
  if (silent.length) {
    throw new Error(
      `${silent.length} part(s) of this pack have no audio, starting with "${silent[0].title}". ` +
        "This page only cuts the audio a pack already carries; the desktop app speaks their text instead.",
    );
  }
  const drop = new Set(options.drop ?? []);
  if (drop.size) book.chapters = book.chapters.filter((_, k) => !drop.has(k + 1));

  const folder = safeName(book.title);
  const byName = new Map(entries.map((entry) => [normalizePath(entry.name), entry]));
  const bytesOfSrc = (src) => byName.get(src).data;
  const bytesOf = (segment) => ({ ...segment, data: bytesOfSrc(segment.src) });
  const generator = options.version ? `daisy-convertor ${options.version}` : "daisy-convertor";
  const stem = prefix(book.title);
  const width = digits(book.chapters.length);
  const files = [];
  const total = book.chapters.length + (options.documents ?? 2);
  let done = 0;
  const step = (label) => {
    done += 1;
    onProgress(label, done, total);
  };

  let front = null;
  let elapsed = 0;
  if (book.frontMatter.length) {
    const name = `${stem}0000`;
    const audio = concatSegments(book.frontMatter.map(bytesOf));
    const duration = mp3Duration(audio) ?? 0;
    front = {
      stem: name,
      title: book.title,
      heading: `${stem}h0`,
      audio: `${name}.mp3`,
      smil: `${name}.smil`,
      duration,
      elapsed,
      paragraphs: [],
      marks: [],
    };
    files.push({ name: `${folder}/${name}.mp3`, data: audio });
    step(`0/${book.chapters.length}: ${book.title}`);
    elapsed += duration;
  }

  const parts = [];
  for (const [k, chapter] of book.chapters.entries()) {
    const name = `${stem}${String(k + 1).padStart(width, "0")}`;
    const audio = concatSegments(chapter.segments.map(bytesOf));
    const duration = mp3Duration(audio) ?? 0;
    let marks = synced(chapter, bytesOfSrc);
    if (!marks.length || Math.abs(marks[marks.length - 1][2] - duration) > CLIP_SLACK * Math.max(1, chapter.segments.length)) {
      marks = [];
    }
    parts.push({
      stem: name,
      title: chapter.title,
      heading: `${stem}h${k + 1}`,
      audio: `${name}.mp3`,
      smil: `${name}.smil`,
      duration,
      elapsed,
      paragraphs: marks.length ? marks.map(([words]) => words) : paragraphs(chapter),
      marks,
    });
    files.push({ name: `${folder}/${name}.mp3`, data: audio });
    step(`${k + 1}/${book.chapters.length}: ${chapter.title}`);
    elapsed += duration;
  }

  return { dirName: folder, book, front, parts, files, generator, stem, step };
}

export async function buildDaisyFiles(entries, onProgress = () => {}, options = {}) {
  const { dirName, book, front, parts, files, generator, step } = await packParts(entries, onProgress, options);

  for (const part of [front, ...parts]) {
    if (!part) continue;
    files.push({ name: `${dirName}/${part.smil}`, data: new TextEncoder().encode(smil(part, generator)) });
  }
  files.push({
    name: `${dirName}/ncc.html`,
    data: new TextEncoder().encode(ncc(book, front, parts, files.length + 1, generator)),
  });
  step(`${book.chapters.length}/${book.chapters.length}: ncc.html`);

  return { dirName, book, files };
}

export async function buildDaisyZip(entries, onProgress, options) {
  const pack = await buildDaisyFiles(entries, onProgress, options);
  return { ...pack, zip: await writeZip(pack.files) };
}
