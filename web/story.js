// A story this tool already wrote, read back in: Telmi's layout, or the STUdio archive a
// Lunii takes. Port of src/daisy2telmi/story_reader.py.

import { dirName, isIgnored, normalizePath } from "./daisy.js";

const TELMI_MARKERS = ["metadata.json", "nodes.json", "title.mp3", "title.png"];
const STUDIO_MARKER = "story.json";
const MAX_SEARCH_DEPTH = 32;
const CREDIT_LABELS = new Set(["author", "narrator", "publisher", "language"]);

const LISTED_PART = /^- (.+) \(\d+\/\d+\)$/gm;
const STAGE_NAME = /^[ms]\d+$/;
const SRT_MARK = /(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})/;
const LRC_MARK = /^\[(\d+):(\d{2})[,.](\d{1,3})\](.*)$/;

const kept = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);

const join = (dir, part) => (dir ? `${dir}/${part}` : part);

/** Every file of the pack, by `folder` + lowercase name, and the names each folder holds. */
function storyFiles(entries) {
  const files = new Map();
  const dirs = new Map();
  for (const entry of entries) {
    if (isIgnored(entry.name)) continue;
    const name = normalizePath(entry.name);
    const dir = dirName(name);
    const base = name.split("/").pop().toLowerCase();
    const key = `${dir}\u0000${base}`;
    if (!files.has(key)) files.set(key, entry);
    if (!dirs.has(dir)) dirs.set(dir, new Set());
    dirs.get(dir).add(base);
  }
  return { files, dirs };
}

/** The folder holding a story's markers, and which layout it uses. */
export function findStoryDir(entries) {
  const { dirs } = storyFiles(entries);
  const order = [...dirs.keys()].sort((a, b) => a.split("/").length - b.split("/").length);
  for (const dir of order.slice(0, MAX_SEARCH_DEPTH)) {
    const names = dirs.get(dir);
    if (names.has(STUDIO_MARKER)) return { root: dir, layout: "studio" };
    if (TELMI_MARKERS.every((name) => names.has(name))) return { root: dir, layout: "telmi" };
  }
  return null;
}

/** The picture the story's own cards were drawn over. */
export function findStoryCover(entries) {
  const story = findStoryDir(entries);
  if (!story) return null;
  const { files } = storyFiles(entries);
  const child = (dir, name) => files.get(`${dir}\u0000${name.toLowerCase()}`) ?? null;
  if (story.layout === "studio") return child(story.root, "thumbnail.png");
  const metadata = jsonOf(child(story.root, "metadata.json"), "metadata.json");
  const named = typeof metadata.image === "string" ? metadata.image : null;
  for (const name of [named, "cover.png", "title.png"]) {
    const found = name ? child(story.root, name) : null;
    if (found) return found;
  }
  return null;
}

function jsonOf(entry, name) {
  if (!entry) return {};
  let data;
  try {
    data = JSON.parse(new TextDecoder("utf-8").decode(entry.data));
  } catch (error) {
    throw new Error(`could not read ${name}: ${error.message ?? error}`);
  }
  return data && typeof data === "object" && !Array.isArray(data) ? data : {};
}

/** The credits line `buildMetadata` writes above the part list. */
function credits(description) {
  if (typeof description !== "string") return {};
  const found = {};
  for (const piece of description.split("\n")[0].split(" - ")) {
    const at = piece.indexOf(":");
    if (at < 0) continue;
    const label = piece.slice(0, at).trim().toLowerCase();
    const value = piece.slice(at + 1).trim();
    if (CREDIT_LABELS.has(label) && value) found[label] = value;
  }
  return found;
}

/** A clock as written, whose fraction is worth as many digits as it has. */
function clock(parts) {
  const [hours, minutes, seconds, fraction] = parts;
  return Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds) + Number(fraction) / 10 ** fraction.length;
}

/**
 * The part's subtitle file, or its lyric file, back onto its audio's timeline.
 *
 * Subtitles carry the end of every line; a lyric file carries only the start of the
 * next one, so its last line is left open and plays to the end of the part.
 */
function timedLines(text) {
  const decoder = new TextDecoder("utf-8");
  const words = typeof text === "string" ? text : decoder.decode(text);
  const lines = [];
  for (const block of words.split("\n\n")) {
    const mark = SRT_MARK.exec(block);
    if (!mark) continue;
    const body = block.slice(mark.index + mark[0].length).split(/\s+/u).filter(Boolean).join(" ");
    if (body) lines.push({ start: clock(mark.slice(1, 5)), end: clock(mark.slice(5, 9)), text: body });
  }
  if (lines.length) return lines;

  const stamps = [];
  for (const raw of words.split("\n")) {
    const mark = LRC_MARK.exec(raw.trim());
    if (!mark) continue;
    const body = mark[4].trim();
    if (body) stamps.push({ start: clock(["0", mark[1], mark[2], mark[3]]), text: body });
  }
  return stamps.map((stamp, index) => ({ ...stamp, end: stamps[index + 1]?.start ?? null }));
}

/** Every stage the graph reaches from `move`, in the order the player plays them. */
function follow(land, move) {
  const order = [];
  const seen = new Set();
  for (;;) {
    const stage = land(move);
    if (!stage || seen.has(stage[0])) return order;
    seen.add(stage[0]);
    order.push(stage);
    move = stage[1].ok || stage[1].okTransition;
  }
}

function telmiOrder(nodes) {
  const stages = nodes.stages && typeof nodes.stages === "object" ? nodes.stages : {};
  const actions = nodes.actions && typeof nodes.actions === "object" ? nodes.actions : {};

  const land = (move) => {
    if (!move || typeof move !== "object") return null;
    const options = actions[move.action] || [];
    let key;
    try {
      key = options[Number.parseInt(move.index ?? 0, 10)].stage;
    } catch {
      return null;
    }
    const stage = stages[key];
    return stage && typeof stage === "object" ? [key, stage] : null;
  };

  return follow(land, nodes.startAction);
}

function studioOrder(story) {
  const nodes = (story.stageNodes || []).filter((node) => node && typeof node === "object");
  const options = new Map(
    (story.actionNodes || [])
      .filter((action) => action && typeof action === "object")
      .map((action) => [action.id, action.options || []]),
  );

  const land = (move) => {
    if (!move || typeof move !== "object") return null;
    const targets = options.get(move.actionNode) || [];
    let uuid;
    try {
      uuid = targets[Number.parseInt(move.optionIndex ?? 0, 10)];
    } catch {
      return null;
    }
    const node = nodes.find((candidate) => candidate.uuid === uuid);
    return node ? [uuid, node] : null;
  };

  const cover = nodes.find((node) => node.type === "cover");
  if (!cover) return [];
  return [[cover.uuid, cover], ...follow(land, cover.okTransition)];
}

/**
 * The stages that are a part's own audio, not the card that introduces it.
 *
 * Back from a part goes to the card it came from; Back from a card goes nowhere,
 * because the player is already on the menu. A story whose stages say nothing about
 * Back has no cards to tell apart, so every stage with audio is taken as a part.
 */
function storyStages(order) {
  const parts = order.filter(([, stage]) => stage.home || stage.homeTransition);
  return parts.length ? parts : order.filter(([, stage]) => stage.audio);
}

const amount = (value) => (typeof value === "number" ? value : 0);

function operation(value) {
  return {
    type: Number.isInteger(value.type) ? value.type : 0,
    item: Number.isInteger(value.item) ? value.item : 0,
    number: typeof value.number === "number" ? value.number : null,
    assignItem: typeof value.assignItem === "number" ? value.assignItem : null,
    playingTime: Boolean(value.playingTime),
  };
}

/**
 * The inventory operations each part stage performs, with those written on the stages
 * that lead into it.
 *
 * A stage that is not a part is a card or a choice the rebuilt story has no stage of
 * its own for, so the operations it performs move onto the part that follows: the
 * story still changes its inventory once, when that part plays.
 */
function stageOps(order, resetKey) {
  const names = new Set(storyStages(order).map(([key]) => key));
  const found = new Map();
  let carried = [];
  let reset = false;
  for (const [key, stage] of order) {
    const own = (Array.isArray(stage.items) ? stage.items : [])
      .filter((value) => value && typeof value === "object")
      .map(operation);
    const ownReset = Boolean(stage[resetKey]);
    if (names.has(key)) {
      found.set(key, { items: [...carried, ...own], reset: reset || ownReset });
      carried = [];
      reset = false;
    } else {
      carried = [...carried, ...own];
      reset = reset || ownReset;
    }
  }
  return found;
}

/** The story's own inventory list, each entry's icon resolved to the file that carries it. */
function inventoryOf(reader, raw, folder, numbers) {
  if (!Array.isArray(raw)) return [];
  const [initial, maximum] = numbers;
  return raw
    .filter((entry) => entry && typeof entry === "object")
    .map((entry) => ({
      name: kept(entry.name) ?? "",
      initialNumber: amount(entry[initial]),
      maxNumber: amount(entry[maximum]),
      display: Number.isInteger(entry.display) ? entry.display : 0,
      image: reader.asset(folder, entry.image),
    }));
}

/** Reading one story folder: its JSON, the assets its graph names, the text beside them. */
function storyReader(entries, root) {
  const { files } = storyFiles(entries);
  const child = (dir, name) => files.get(`${dir}\u0000${name.toLowerCase()}`) ?? null;
  return {
    root,
    child,
    json: (name) => jsonOf(child(root, name), name),
    asset: (folder, name) => {
      const wanted = kept(name);
      return wanted ? child(join(root, folder), wanted) ?? child(root, wanted) : null;
    },
    text: (name) => {
      const stem = kept(name)?.replace(/\.[^.]*$/u, "");
      if (!stem) return [];
      for (const suffix of [".srt", ".lrc"]) {
        const entry = child(join(root, "text"), `${stem}${suffix}`);
        if (entry) return timedLines(entry.data);
      }
      return [];
    },
    title: (note) => (note && typeof note === "object" ? kept(note.title) : null),
  };
}

function telmiStory(reader) {
  const metadata = reader.json("metadata.json");
  const nodes = reader.json("nodes.json");
  const notes = reader.json("notes.json");
  const own = credits(metadata.description);
  const order = telmiOrder(nodes);
  const operations = stageOps(order, "inventoryReset");
  const parts = storyStages(order).map(([key, stage]) => {
    const changed = operations.get(key) ?? { items: [], reset: false };
    return {
      title: reader.title(notes[key]) ?? "",
      audio: reader.asset("audios", stage.audio),
      lines: reader.text(stage.audio),
      items: changed.items,
      inventoryReset: changed.reset,
    };
  });
  return {
    title: kept(metadata.title) ?? "",
    identifier: kept(metadata.uuid),
    ...own,
    coverAudio: reader.child(reader.root, "title.mp3"),
    parts,
    inventory: inventoryOf(reader, nodes.inventory, "images", ["initialNumber", "maxNumber"]),
  };
}

function studioStory(reader) {
  const story = reader.json("story.json");
  const own = credits(story.description);
  const order = studioOrder(story);
  const stages = storyStages(order);
  const listed = [...(story.description ?? "").matchAll(LISTED_PART)].map((part) => part[1]);
  const cover = order.find(([, stage]) => stage.type === "cover")?.[1];
  const parts = stages.map(([, stage], index) => {
    const name = kept(stage.name) ?? "";
    // The part list under the credits is the only text a Lunii archive carries;
    // its own stage names are the graph's, not the part's title.
    const title = listed.length === stages.length ? listed[index] : STAGE_NAME.test(name) ? "" : name;
    return { title, audio: reader.asset("assets", stage.audio), lines: [], items: [], inventoryReset: false };
  });
  return {
    title: kept(story.title) ?? "",
    identifier: null,
    ...own,
    coverAudio: reader.asset("assets", cover?.audio),
    parts,
    inventory: [],
  };
}

/**
 * The story's parts, as the part list a DAISY pack would give.
 *
 * A story is already cut: its parts are its stages. `sentence` cuts each one again,
 * at the timings of the text the story carries beside its audio; `paragraph` finds
 * nothing finer than the parts themselves.
 */
export function readStory(entries, level = "chapter") {
  const story = findStoryDir(entries);
  if (!story) throw new Error("no story (metadata.json and nodes.json, or story.json) found in this pack");
  const reader = storyReader(entries, story.root);
  const read = story.layout === "telmi" ? telmiStory(reader) : studioStory(reader);
  const chapters = [];
  read.parts.forEach((part, index) => {
    const spans = part.audio ? part.lines.map((line) => ({ text: line.text, src: part.audio.name, begin: line.start, end: line.end })) : [];
    const segments = !part.audio
      ? []
      : level === "sentence" && part.lines.length > 1
        ? part.lines.map((line) => ({ src: part.audio.name, begin: line.start, end: line.end }))
        : [{ src: part.audio.name }];
    if (!segments.length && !part.lines.length) return;
    chapters.push({
      title: part.title || `Part ${index + 1}`,
      text: part.lines[0]?.text ?? "",
      body: part.lines.map((line) => line.text).join(" "),
      spans,
      segments,
      items: part.items,
      inventoryReset: part.inventoryReset,
    });
  });
  return {
    title: read.title || story.root.split("/").pop() || "Untitled",
    author: read.author ?? null,
    language: read.language ?? null,
    publisher: read.publisher ?? null,
    narrator: read.narrator ?? null,
    identifier: read.identifier,
    source: null,
    totalTime: null,
    // The folder the story lives in: the name its player already shows.
    storyDir: story.root.split("/").pop() || null,
    chapters,
    inventory: read.inventory,
    frontMatter: read.coverAudio ? [{ src: read.coverAudio.name }] : [],
  };
}
