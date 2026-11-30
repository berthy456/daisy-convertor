// Write a book back out as a DAISY 3 pack.
//
// The package document lists every file the pack is made of, the outline gives the
// player its chapters, the DTBook holds the book's words, and every part gets one
// `.smil` pairing the audio with the words it was read over. web/daisy.js reads it back.
//
// The audio is the pack's own MP3. This page has no voice, so a part the pack never
// recorded cannot be written here.

import { XML_HEAD, block, clock, leaf, meta, packParts, prefix } from "./daisy2.js";
import { writeZip } from "./zip.js";

const OPF = "http://www.daisy.org/z3986/2005/opf/";
const NCX = "http://www.daisy.org/z3986/2005/ncx/";
const DTBOOK = "http://www.daisy.org/z3986/2005/dtbook/";
const DUBLIN_CORE = "http://purl.org/dc/elements/1.1/";
const FORMAT3 = "ANSI/NISO Z39.86-2005";
const DTBOOK_VERSION = "2005-3";
const UID = "dtb:uid";

const document = (text) => `${XML_HEAD}\n${text}\n`;

/** The uid a DAISY 3 package must name: the pack's own, or this tool's mark on it. */
export const identifier = (book, stem) => book.identifier || `daisy-convertor-${stem}`;

/** One part's SMIL, in the shape a DAISY 3 producer writes it. */
export function smil3(part, textName, generator) {
  const head = [
    meta("dtb:generator", generator),
    meta("dtb:timeInThisSmil", clock(part.duration, true)),
    meta("dtb:totalElapsedTime", clock(part.elapsed, true)),
  ];
  const clips = part.marks.length
    ? part.marks.map(([words, begin, end], index, all) =>
        block(
          "par",
          [["id", `${part.stem}p${index + 1}`]],
          [
            leaf("text", [["src", `${textName}#${part.stem}p${index + 1}`]], null),
            leaf("audio", [
              ["src", part.audio],
              ["clipBegin", clock(begin, true)],
              // The last paragraph holds to the end of the audio: the file is a little
              // longer than the clips it was joined from, and a reader should not sit
              // through that tail with nothing highlighted.
              ["clipEnd", clock(index === all.length - 1 ? part.duration : Math.min(end, part.duration), true)],
            ], null),
          ],
          3,
        ),
      )
    : [
        block(
          "par",
          [["id", `${part.stem}p1`]],
          [leaf("audio", [["src", part.audio], ["clipBegin", clock(0, true)], ["clipEnd", clock(part.duration, true)]], null)],
          3,
        ),
      ];
  const root = block(
    "smil",
    [["xmlns", "http://www.w3.org/2001/SMIL20/"]],
    [block("head", [], head, 1), block("body", [], [block("seq", [["id", part.stem], ["dur", clock(part.duration, true)]], clips, 2)], 1)],
    0,
  );
  return document(root);
}

/** The DTBook: the book's words, each paragraph anchored for the SMIL that reads it. */
export function dtbook(book, parts, generator) {
  const head = [
    meta("dtb:generator", generator),
    ...(book.title ? [meta("dc:Title", book.title)] : []),
    ...(book.author ? [meta("dc:Creator", book.author)] : []),
    ...(book.publisher ? [meta("dc:Publisher", book.publisher)] : []),
    ...(book.language ? [meta("dc:Language", book.language)] : []),
  ];
  const levels = parts.map((part) =>
    block(
      "level1",
      [],
      [
        leaf("h1", [], part.title),
        ...part.paragraphs.map((words, index) =>
          // `smilref` is how a DAISY 3 reader jumps from a paragraph to the audio that
          // was read over it.
          leaf("p", [["id", `${part.stem}p${index + 1}`], ["smilref", `${part.smil}#${part.stem}p${index + 1}`]], words),
        ),
      ],
      3,
    ),
  );
  const root = block(
    "dtbook",
    [["version", DTBOOK_VERSION], ["xmlns", DTBOOK], ...(book.language ? [["xml:lang", book.language]] : [])],
    [
      block("head", [], head, 1),
      block(
        "book",
        [],
        [
          block(
            "frontmatter",
            [],
            [leaf("doctitle", [], book.title), ...(book.author ? [leaf("docauthor", [], book.author)] : [])],
            2,
          ),
          block("bodymatter", [], levels, 2),
        ],
        1,
      ),
    ],
    0,
  );
  return document(root);
}

/**
 * The outline: the book's title and author, then one navPoint per chapter.
 *
 * The front matter is not a navPoint — a 3.x pack says it once, here in the header, as
 * the clips that open the book.
 */
export function ncx(book, front, parts, generator) {
  const head = [
    meta("dtb:generator", generator),
    meta("dtb:depth", "1"),
    meta("dtb:totalTime", clock([front, ...parts].filter(Boolean).reduce((sum, part) => sum + part.duration, 0), true)),
    meta("dtb:totalPageCount", "0"),
    meta("dtb:maxPageNumber", "0"),
  ];
  const title = block(
    "docTitle",
    [],
    [
      leaf("text", [], book.title),
      ...(front
        ? [
            // The whole of the front matter: this tool speaks the title and the author in
            // one piece, so it has no point to split them at.
            leaf("audio", [["src", front.audio], ["clipBegin", clock(0, true)], ["clipEnd", clock(front.duration, true)]], null),
          ]
        : []),
    ],
    1,
  );
  const points = parts.map((part, order) =>
    block(
      "navPoint",
      [["class", "h1"], ["id", part.stem], ["playOrder", String(order + 1)]],
      [block("navLabel", [], [leaf("text", [], part.title)], 3), leaf("content", [["src", `${part.smil}#${part.stem}`]], null)],
      2,
    ),
  );
  const root = block(
    "ncx",
    [["version", "2005-1"], ["xmlns", NCX], ...(book.language ? [["xml:lang", book.language]] : [])],
    [
      block("head", [], head, 1),
      title,
      ...(book.author ? [block("docAuthor", [], [leaf("text", [], book.author)], 1)] : []),
      block("navMap", [], points, 1),
    ],
    0,
  );
  return document(root);
}

/** The package document: the book's metadata, and every file the pack is made of. */
export function opf(book, front, parts, textName, outlineName, stem, generator) {
  const metadata = [
    block(
      "dc-metadata",
      [],
      [
        ...(book.title ? [leaf("dc:Title", [], book.title)] : []),
        ...(book.author ? [leaf("dc:Creator", [], book.author)] : []),
        ...(book.publisher ? [leaf("dc:Publisher", [], book.publisher)] : []),
        ...(book.language ? [leaf("dc:Language", [], book.language)] : []),
        ...(book.source ? [leaf("dc:Source", [], book.source)] : []),
        leaf("dc:Identifier", [["id", UID]], identifier(book, stem)),
        leaf("dc:Format", [], FORMAT3),
      ],
      2,
    ),
    ...(book.narrator ? [meta("dtb:narrator", book.narrator)] : []),
    meta("dtb:generator", generator),
    meta("dtb:depth", "1"),
    meta("dtb:totalPageCount", "0"),
    meta("dtb:maxPageNumber", "0"),
  ];
  const items = [
    leaf("item", [["href", outlineName], ["id", "ncx"], ["media-type", "application/x-dtbncx+xml"]], null),
    leaf("item", [["href", textName], ["id", "text"], ["media-type", "application/x-dtbook+xml"], ["dtb:id", "true"]], null),
  ];
  for (const part of [front, ...parts]) {
    if (!part) continue;
    const duration = clock(part.duration, true);
    items.push(
      leaf(
        "item",
        [["href", part.smil], ["id", `smil-${part.stem}`], ["media-type", "application/smil+xml"], ["dtb:duration", duration]],
        null,
      ),
      leaf(
        "item",
        [["href", part.audio], ["id", `audio-${part.stem}`], ["media-type", "audio/mpeg"], ["dtb:duration", duration]],
        null,
      ),
    );
  }
  const root = block(
    "package",
    [
      ["version", "2005-1"],
      ["xmlns", OPF],
      ["xmlns:dc", DUBLIN_CORE],
      ["xmlns:dtb", OPF],
      ["unique-identifier", UID],
    ],
    [
      block("metadata", [], metadata, 1),
      block("manifest", [], items, 1),
      block("spine", [], [leaf("itemref", [["idref", "text"]], null)], 1),
    ],
    0,
  );
  return document(root);
}

/**
 * entries: [{name, data}] of a DAISY pack.
 * onProgress(label, done, total): optional progress callback.
 * options.cut: where to cut the book. options.drop: 1-based part numbers to leave out.
 * options.version: the converter's version, written into dtb:generator.
 */
export async function buildDaisy3Files(entries, onProgress = () => {}, options = {}) {
  const { dirName, book, front, parts, files, generator, stem, step } = await packParts(entries, onProgress, {
    ...options,
    documents: 4,
  });
  const textName = `${stem}.xml`;
  const outlineName = `${stem}.ncx`;

  for (const part of [front, ...parts]) {
    if (!part) continue;
    files.push({ name: `${dirName}/${part.smil}`, data: new TextEncoder().encode(smil3(part, textName, generator)) });
  }
  for (const [name, text] of [
    [textName, dtbook(book, parts, generator)],
    [outlineName, ncx(book, front, parts, generator)],
    [`${stem}.opf`, opf(book, front, parts, textName, outlineName, stem, generator)],
  ]) {
    files.push({ name: `${dirName}/${name}`, data: new TextEncoder().encode(text) });
    step(`${book.chapters.length}/${book.chapters.length}: ${name}`);
  }

  return { dirName, book, files };
}

export async function buildDaisy3Zip(entries, onProgress, options) {
  const pack = await buildDaisy3Files(entries, onProgress, options);
  return { ...pack, zip: await writeZip(pack.files) };
}
