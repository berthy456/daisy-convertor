// DAISY zip in, Telmi story zip out, entirely in the browser.

import {
  CARD_NUMBER_PLACE,
  CARD_TITLE_PLACE,
  captionPng,
  cardPlaces,
  cardPng,
  coverBitmap,
  coverPng,
  groundFit,
  pictureFit,
  screen,
  storyGrowth,
  storyScreen,
} from "./cover.js";
import { extractBook, normalizePath } from "./daisy.js";
import { concatSegments, mp3Duration } from "./mp3.js";
import { placeholderPng } from "./png.js";
import { bookText, lrc, srt, timings } from "./playlist.js";
import { findStoryDir, renumberTargets } from "./story.js";
import { writeZip } from "./zip.js";
import { buildMetadata, buildNotes, buildNodes, iconName, storyDirName, storyUuid } from "./telmi.js";

const json = (value) => new TextEncoder().encode(`${JSON.stringify(value, null, 2)}\n`);
const utf8 = (value) => new TextEncoder().encode(value);

// A part cut below chapter level has no title that says which part it is, so its
// card plays the sound it opens with instead of a spoken number.
export const CARD_SNIPPET_SECONDS = 3.5;

// The formats whose screen is big enough to read a sentence on. A Lunii's is not,
// and a Merlin card has no screen at all.
export const CAPTION_FORMATS = ["telmi", "flam", "flam-pk"];

// The launcher that keeps a chapter book, counting every stage it reads aloud: its
// cards have to carry the role that says they only announce the part behind them.
export const FLAM_FORMATS = ["flam", "flam-pk"];

export const PAUSE_LEVELS = ["sentence", "paragraph", "chapter", "never"];

/**
 * Which part's card waits for OK before its audio plays.
 *
 * A book cut to chapters stops at every part whatever was asked for. Below that, a
 * pause the cut cannot find — a paragraph pause in a book cut to sentences — falls
 * back to the chapter ends, which the cut keeps as each part's `chapter`.
 */
export function pausePoints(chapters, cut, pause) {
  if (pause === "never") return chapters.map(() => false);
  if (cut === "chapter" || pause === "sentence" || pause === cut) return chapters.map(() => true);
  return chapters.map((chapter, k) => k === 0 || chapter.chapter !== chapters[k - 1].chapter);
}

/**
 * The part's own name, or nothing when its label only numbers it.
 *
 * A DAISY outline labels its parts "Chapter 1", "Chapitre II", "第 1 章": the chapter
 * word and a number, which is what a card says by itself. A label with a word beside
 * them - "Chapitre 1 : Le lapin" - names the part, and is worth reading out.
 */
export function partTitle(title, words) {
  const known = new Set(words);
  let tokens = fold(title)
    .split(/[^\p{L}\p{N}_]+/u)
    .filter(Boolean);
  const numbered = tokens.some((token) => known.has(token));
  tokens = tokens.filter((token) => !known.has(token));
  if (!tokens.length) return "";
  const numbering = numbered ? /^\d\w*$|^[ivxlcdm]{1,7}$/iu : /^\d+$/u;
  return tokens.some((token) => !numbering.test(token)) ? title : "";
}

/** Lowercase and without accents: a label's spelling is not what matters here. */
function fold(text) {
  return text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .split(/\s+/u)
    .filter(Boolean)
    .join(" ")
    .replace(/(?<=\w)(?=\d)/gu, " ");
}

/** The first seconds of a part, cut at MP3 frame boundaries. */
export function firstSeconds(segments, bytesOf, seconds) {
  let budget = seconds;
  const kept = [];
  for (const segment of segments) {
    if (budget <= 0) break;
    const begin = segment.begin ?? 0;
    const end = Math.min(segment.end ?? begin + budget, begin + budget);
    kept.push(bytesOf({ ...segment, begin, end }));
    budget -= end - begin;
  }
  return concatSegments(kept);
}

/**
 * entries: [{name, data}] of a DAISY pack.
 * silentMp3: bytes used for title.mp3 when the pack has no spoken front matter.
 * onProgress(label, done, total): optional progress callback.
 * options.cut: "chapter", "paragraph" or "sentence" — where to cut the book.
 * options.cover: an ImageBitmap to crop into every scene image.
 * options.crop: "top", "center" or "bottom" — the band of the cover to keep.
 * options.focus: [x, y] in 0..1, where the frame sits over the cover; it replaces
 *   the band once the user has moved it. options.zoom: 1..MAX_ZOOM.
 * options.aspect: MIN_ASPECT..MAX_ASPECT — how much wider or narrower the cover is
 *   drawn than the frame's own shape.
 * options.style: "colour", or "bw" for a plain Lunii's sixteen greys.
 * options.negative: with "bw", swap light and dark, as an old film's negative reads.
 * options.contrast: how far the cover's lights and shadows are pulled apart.
 * options.luminosity: how high or low the whole cover is drawn.
 * options.player: "telmi", "lunii", "lunii-pk", "merlin" or "flam" — whose screen
 *   sizes every picture is drawn at.
 * options.cardLabel(number, total, worded): the words drawn on a card.
 * options.cardTitle: letter each chapter's own title as a line of its own, when the card
 *   has room for it.
 * options.cardNumberAt / options.cardTitleAt: which of the nine places on the card each
 *   of those two lines is lettered at.
 * options.cardAudio(number, count): bytes for the card to say, or null to leave it silent.
 * options.cardAudioSource: "voice" (a recorded clip), "snippet" (the part's own opening)
 *   or "off" (a silent card). A part cut below chapter level always plays its opening.
 *   A story pack whose own cards already speak keeps that sound, whatever this is set to
 *   except "off".
 * options.cardSeconds: how many seconds of the part a card that plays its opening plays it for.
 * options.autoplay: run on to the next part when a card's audio ends, instead of waiting
 *   for OK. Without it the story waits at its chapters, whatever pauseAfter asks for.
 * options.pauseAfter: "sentence", "paragraph", "chapter" or "never" — where an
 *   autoplaying story waits for OK.
 * options.captions: give each part a picture of its own words, shown while its
 *   audio plays instead of the card's.
 * options.drop: 1-based part numbers to leave out of the story.
 * options.carried: the cover in force is the story pack's own, so each part keeps the
 *   picture its own card carries and its card is drawn over that, at this machine's
 *   size. A cover the user picked outranks every one of them.
 * options.coverOwn: the cover in force is one the pack carries itself - a story's own,
 *   or the print cover it ships among its files - and not one named in the user's
 *   place. A picture the pack carries fills the screen it is drawn onto.
 */
export async function buildStoryFiles(entries, silentMp3, onProgress = () => {}, options = {}) {
  const cut = options.cut ?? "chapter";
  const book = extractBook(entries, cut);
  if (!book.chapters.length) throw new Error("no chapter with audio or text found in this pack");
  // A text-only DAISY pack or an EPUB has words and no sound. This page cuts audio
  // out of a pack; it cannot make any, so it says so rather than build a silent story.
  // A part with neither words nor sound is not one of those: it is a stage of a story
  // that carries a picture or a choice, and it is kept with no audio of its own.
  const silent = book.chapters.filter((chapter) => !chapter.segments.length && chapter.body);
  if (silent.length) {
    throw new Error(
      `${silent.length} part(s) of this pack have no audio, starting with "${silent[0].title}". ` +
        "This page only cuts the audio a pack already carries; the desktop app speaks their text instead.",
    );
  }
  const drop = new Set(options.drop ?? []);
  if (drop.size) {
    const kept = book.chapters.map((_, k) => k).filter((k) => !drop.has(k + 1));
    book.chapters = renumberTargets(book.chapters, kept);
  }

  const uuid = await storyUuid(book);
  // A story folder already named after its story keeps that name, so re-converting one
  // lands where the player already lists it. The pack's own folder is the fallback: the
  // archive this tool writes carries a format tag that is not part of the book's name.
  // An archive with its files at the root has no folder, so its name is all there is.
  const own = book.storyDir ?? (options.pack ?? "").replace(/\.[^.]*$/, "");
  const dirName = own.endsWith(uuid) ? own : storyDirName(book.title, uuid, 0, "", own);
  const byline = book.author || book.narrator || "";
  const byName = new Map(entries.map((entry) => [normalizePath(entry.name), entry]));
  const bytesOfSrc = (src) => byName.get(src).data;
  const bytesOf = (segment) => ({ ...segment, data: bytesOfSrc(segment.src) });
  const files = [];
  const total = book.chapters.length + 3;
  const partCount = book.chapters.length;
  const cover = options.cover ?? null;
  // A story pack carries a picture for each of its own parts, so each card is drawn
  // over its own part's picture, cropped the same way at this machine's size. The
  // cover still outranks it, and a part with no picture of its own takes the cover's.
  const grounds = options.carried ? book.chapters.map((chapter) => chapter.image ?? null) : [];
  // A story that draws each chapter on a card of its own letters that card over the mark the
  // card carries — its coloured key — while the part plays over the scene the story chose.
  const cardGrounds = options.carried ? book.chapters.map((chapter) => chapter.cardImage ?? null) : [];
  const coverOwn = Boolean(options.coverOwn);
  const decoded = new Map();
  const bitmap = async (entry) => {
    if (!entry) return null;
    if (!decoded.has(entry.name)) decoded.set(entry.name, await coverBitmap(entry));
    return decoded.get(entry.name);
  };
  const ground = async (index) => bitmap(grounds[index]);
  const view = {
    crop: options.crop ?? "center",
    zoom: options.zoom ?? 1,
    focus: options.focus ?? null,
    aspect: options.aspect ?? 1,
  };
  /** `view`, with the fill the picture's own origin asks for. */
  const framed = (picture, size, own) => {
    if (!picture) return view;
    const fit = pictureFit(picture, size, own);
    return fit === (view.fit ?? "crop") ? view : { ...view, fit };
  };
  const style = options.style ?? "colour";
  // The negative belongs to the greys of a Lunii behind its plastic window; a
  // colour card has nothing to invert.
  const negative = Boolean(options.negative) && style === "bw";
  const contrast = options.contrast ?? 1;
  const luminosity = options.luminosity ?? 1;
  const [scene, coverSize] = screen(options.player ?? "telmi");
  // The screen the story drew its own pictures for: one smaller than ours is drawn here at
  // the size the story drew it, not at the size its file happens to be.
  const ownScreen = options.carried ? storyScreen(findStoryDir(entries)?.layout) : null;
  /** `view`, with the fill one part's own picture asks for on this machine's screen. */
  const groundView = (picture) => {
    const fit = groundFit(picture, scene);
    if (fit !== "keep") return fit === (view.fit ?? "crop") ? view : { ...view, fit };
    return { ...view, fit, scale: storyGrowth([picture.width, picture.height], ownScreen, scene) };
  };
  const cardLabel = options.cardLabel ?? ((number, count) => `Chapter ${number}/${count}`);
  const say = options.t ?? ((key) => key);
  const spoken = options.cardAudio ?? (async () => null);
  const source = options.cardAudioSource ?? "voice";
  const seconds = options.cardSeconds ?? CARD_SNIPPET_SECONDS;
  // A part's own words are only worth drawing when each part is one sentence, on a
  // screen big enough to read one on.
  const captioned = Boolean(options.captions) && cut === "sentence" && CAPTION_FORMATS.includes(options.player ?? "telmi");
  // Capitals only letter words that are being drawn at all.
  const capitals = captioned && Boolean(options.captionsUpper);
  // A part cut below chapter level has no name of its own: the outline names the
  // chapter, and the part is a piece of it.
  const titled = Boolean(options.cardTitle) && cut === "chapter";
  const [numberAt, titleAt] = cardPlaces(
    options.cardNumberAt ?? CARD_NUMBER_PLACE,
    options.cardTitleAt ?? CARD_TITLE_PLACE,
  );
  const titleBig = Boolean(options.cardTitleBig);
  const words = options.chapterWords ?? [];
  const titles = book.chapters.map((chapter) => partTitle(chapter.title, words));
  const autoplay = Boolean(options.autoplay);
  // A part only the Back button reaches is not one of the chapters the story counts:
  // it gets no number on a card, and no place in the chapter menu. A story that numbers
  // its own chapters lists those and none of the screens it runs through inside them; a
  // story that numbers none counts every part, which is what a book does.
  const named = book.chapters.some((chapter) => chapter.listed);
  const listed = named ? book.chapters.map((chapter) => Boolean(chapter.listed)) : book.chapters.map(() => true);
  const shown = book.chapters.map((_, k) => k).filter((k) => !book.chapters[k].hidden && listed[k]);
  if (shown.every((k) => Number.isInteger(book.chapters[k].listedAt))) {
    shown.sort((a, b) => book.chapters[a].listedAt - book.chapters[b].listedAt || a - b);
  }
  const cardAt = new Map(shown.map((k, at) => [k, at]));
  const pauses = pausePoints(book.chapters, cut, autoplay ? options.pauseAfter ?? "chapter" : "chapter").map(
    (stop, k) => stop && cardAt.has(k),
  );
  // A part several parts lead to is a choice, and a story of choices has no chapter order to
  // announce: its published form is the scenes themselves, each leading onto the next.
  const choices = book.chapters.filter((chapter) => chapter.next && chapter.next.length > 1).length;
  const menu = choices === 0 || named;
  // A story that drew a key for each of its chapters is one the listener picks a chapter out
  // of, so its cards are lettered as that list of chapter names: the counter carries its
  // number alone, and each card letters the two names the story's own numbering puts either
  // side of its chapter.
  const wheel = cardGrounds.some((picture, k) => picture && cardAt.has(k));
  const lettered = book.chapters.map((_, k) => (titled || wheel ? titles[k] : ""));
  const byNumber = new Map(shown.map((k) => [cardAt.get(k), lettered[k]]));
  /** The size a chapter's own key is kept at on this machine's screen. */
  const keySize = (picture) => {
    const growth = storyGrowth([picture.width, picture.height], ownScreen, scene);
    return [Math.round(picture.width * growth), Math.round(picture.height * growth)];
  };
  const cards = [];
  const scenes = [];
  const sceneAudio = [];
  let done = 0;

  const step = (label) => {
    done += 1;
    onProgress(label, done, total);
  };

  for (const [k, chapter] of book.chapters.entries()) {
    // A part that brought neither sound nor words gets no MP3: its stage plays nothing
    // and shows its own picture, which is what the story it came out of does with it.
    const audio = chapter.segments.length ? concatSegments(chapter.segments.map(bytesOf)) : null;
    sceneAudio[k] = audio === null ? null : `s${k}.mp3`;
    if (audio) files.push({ name: `${dirName}/audios/s${k}.mp3`, data: audio });
    const ownGround = await ground(k);
    const groundPicture = ownGround ?? cover;
    // A part's own picture is one the pack carries, so it fills this machine's screen -
    // or, smaller than it and of no screen at all, keeps its own size on black. A part
    // that fell back to the cover is filled the way the cover was chosen.
    const framedGround = ownGround ? groundView(ownGround) : framed(cover, scene, coverOwn);
    // The card a chapter was announced on keeps that chapter's own mark, and falls back to
    // the picture the part plays over when the story drew the card over no picture of its own.
    const cardGround = await bitmap(cardGrounds[k]);
    const cardPicture = cardGround ?? groundPicture;
    const framedCard = cardGround ? groundView(cardGround) : framedGround;
    // A story whose parts lead onto each other has no card stage at all, so it gets
    // no card picture: only the parts that brought a picture of their own are drawn.
    if (menu && listed[k]) {
      const number = cardAt.get(k);
      const name = lettered[k];
      files.push({
        name: `${dirName}/images/m${k}.png`,
        data: await cardPng(
          // A grey card is the Lunii's, and carries its number alone.
          number === undefined
            ? ""
            : style === "bw"
              ? String(number + 1)
              : cardLabel(number + 1, shown.length, cut === "chapter" && !wheel),
          chapter.text,
          cardPicture,
          framedCard,
          ...scene,
          style,
          negative,
          name,
          contrast,
          numberAt,
          titleAt,
          luminosity,
          titleBig,
          wheel && name
            ? { previous: byNumber.get(number - 1) ?? "", following: byNumber.get(number + 1) ?? "", key: keySize(cardPicture) }
            : null,
        ),
      });
    }

    // A part whose words cannot be drawn at all keeps the card it was read from.
    const caption = captioned ? await captionPng(chapter.text, ...scene, style, negative, capitals) : null;
    if (caption) {
      files.push({ name: `${dirName}/images/s${k}.png`, data: caption });
      scenes[k] = `s${k}.png`;
    } else if (ownGround) {
      // A part that brought a picture of its own gets it a second time, unlettered:
      // that is the picture its own stage shows while its audio plays.
      files.push({
        name: `${dirName}/images/s${k}.png`,
        data: await cardPng(
          "",
          "",
          groundPicture,
          framedGround,
          ...scene,
          style,
          negative,
          "",
          contrast,
          numberAt,
          titleAt,
          luminosity,
        ),
      });
      scenes[k] = `s${k}.png`;
    } else {
      // A story read as its parts alone has no card to borrow a picture from: such a
      // part is left with none, as the published branching packs leave theirs, and the
      // player keeps showing the picture of the part before it.
      scenes[k] = menu && cardAt.has(k) ? `m${k}.png` : null;
    }

    let card = null;
    // A branching story has no card to speak on: its parts lead straight onto each other.
    const speaks = menu && pauses[k] && source !== "off";
    // A part cut below chapter level has no name of its own to speak, so its card
    // plays its opening whatever the card audio was set to. A card the story runs
    // straight through has nothing to say at all.
    const plays = speaks && (source === "snippet" || cut !== "chapter");
    // The card this pack was read from already speaks this part: that sound is the
    // pack's own, so it is copied as it stands, and only the cards it left silent
    // get one made here.
    const carried = speaks ? (chapter.cardAudio ?? null) : null;
    if (carried) {
      files.push({ name: `${dirName}/audios/c${k}.mp3`, data: carried.data });
      card = `c${k}.mp3`;
    } else if (plays) {
      const snippet = firstSeconds(chapter.segments, bytesOf, seconds);
      // A part shorter than the snippet needs no second copy: its card plays the part.
      card = snippet.length === 0 ? null : snippet.length === audio.length ? `s${k}.mp3` : `c${k}.mp3`;
      if (card === `c${k}.mp3`) files.push({ name: `${dirName}/audios/c${k}.mp3`, data: snippet });
    } else if (speaks) {
      const voice = await spoken(cardAt.get(k) + 1, shown.length);
      if (voice !== null) {
        files.push({ name: `${dirName}/audios/c${k}.mp3`, data: voice });
        card = `c${k}.mp3`;
      }
    }
    cards[k] = card;

    // No story teller reads these. They are the pack's own words, kept beside the
    // audio they were read over, so the conversion does not throw the text away.
    const lines = audio === null ? [] : timings(chapter, mp3Duration(audio), bytesOfSrc);
    if (lines.length) {
      files.push({ name: `${dirName}/text/s${k}.lrc`, data: utf8(lrc(lines, book.title, byline)) });
      files.push({ name: `${dirName}/text/s${k}.srt`, data: utf8(srt(lines)) });
    }

    step(`${k + 1}/${partCount}: ${chapter.title}`);
  }

  // A card the story stops on carries its card audio. A card left with nothing to say is
  // not a stop: off card audio and a kept chapter sound both leave one behind at every
  // part, and each would be a silent screen to press through.
  pauses.forEach((stop, k) => {
    pauses[k] = stop && cards[k] !== null;
  });

  const body = bookText(book);
  if (body) files.push({ name: `${dirName}/text/book.txt`, data: utf8(body) });

  files.push({
    name: `${dirName}/title.mp3`,
    data: book.frontMatter.length ? concatSegments(book.frontMatter.map(bytesOf)) : silentMp3,
  });
  step(say("prog_title_audio"));

  const titlePng = cover
    ? await coverPng(cover, ...scene, framed(cover, scene, coverOwn), style, negative, contrast, luminosity)
    : await placeholderPng(...scene, style, negative);
  files.push({ name: `${dirName}/title.png`, data: titlePng });
  // The same cover, unlettered, where a chapter stage can reach it: while a chapter
  // plays, the player shows this rather than the card it was read from.
  files.push({ name: `${dirName}/images/play.png`, data: titlePng });
  files.push({
    name: `${dirName}/cover.png`,
    data: cover
      ? await coverPng(cover, ...coverSize, framed(cover, coverSize, coverOwn), style, negative, contrast, luminosity)
      : await placeholderPng(...coverSize, style, negative),
  });
  step(say("prog_title_images"));

  const metadata = buildMetadata(book, uuid);
  const inventory = book.inventory ?? [];
  const nodes = buildNodes(
    book.chapters.map((_, k) => `s${k}`),
    cards,
    scenes,
    pauses.map((stop) => !stop),
    inventory,
    book.chapters.map((chapter) => chapter.items ?? []),
    book.chapters.map((chapter) => Boolean(chapter.inventoryReset)),
    book.chapters.map((chapter) => chapter.next ?? null),
    book.chapters.map((chapter) => chapter.autoplay !== false),
    book.chapters.map((chapter) => Boolean(chapter.hidden)),
    book.chapters.map((chapter) => chapter.back ?? null),
    sceneAudio,
    FLAM_FORMATS.includes(options.player ?? "telmi") ? "title" : null,
    menu,
    listed,
    book.chapters.map((chapter) => chapter.nextGates ?? []),
    // The chapter list under HOME is the Telmi player's own shape: the Flam launcher keeps its
    // own chapter book, and the Lunii's archive has no way to say "open this list at the entry
    // the story has reached".
    named && (options.player ?? "telmi") === "telmi",
    book.chapters.map((chapter) => chapter.listedAt ?? null),
  );
  const notes = buildNotes(book, menu, listed);
  files.push({ name: `${dirName}/metadata.json`, data: json(metadata) });
  files.push({ name: `${dirName}/nodes.json`, data: json(nodes) });
  files.push({ name: `${dirName}/notes.json`, data: json(notes) });
  step(say("prog_metadata"));

  if (inventory.length) {
    inventory.forEach((item, k) => {
      if (item.image) files.push({ name: `${dirName}/images/${iconName(item, k)}`, data: item.image.data });
    });
    step(say("prog_inventory"));
  }

  return { dirName, uuid, book, files, metadata, nodes, notes, titles };
}

export async function buildStoryZip(entries, silentMp3, onProgress, options) {
  const story = await buildStoryFiles(entries, silentMp3, onProgress, options);
  return { ...story, zip: await writeZip(story.files) };
}
