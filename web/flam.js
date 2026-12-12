// The pack the Flam launcher loads off its own card: a `.plain.pk`.
// Port of src/daisy2telmi/flam_pk.py.
//
// The story this page built is Telmi's. Here it takes the layout the launcher reads:
// `script/nodes.lua` holds the graph as one Lua table, `img/*.lif` its pictures,
// `sounds/*.mp3` its audio with a `.mp3map` seek table beside each one, `main.lua`
// and `script/*.lua` the story runtime the pack runs on, and `info.plain`,
// `version` and `uuid.bin` what the launcher lists the story under.

import { cardOnCanvas, coverBitmap, fitOnCanvas } from "./cover.js";
import { buildStoryZip } from "./convert.js";
import { encode as encodeLif } from "./lif.js";
import { dump } from "./lua.js";
import { build as seekTable } from "./mp3map.js";
import { findStoryCover } from "./story.js";
import { writeZip } from "./zip.js";

const SCENE = [320, 212];
const THUMBNAIL = [104, 136];
const TITLE_SLOT = [89, 120];
const INVENTORY = [128, 128];
const EMPTY_SIDE = 8;

const UNTITLED = "Histoire";
// A Telmi plays every option of an action full-screen, one at a time; the Flam's
// carousel shrinks them to vignettes, so a choice keeps the Telmi's own picture.
const SELECTOR = "image";
const INFO_ID = "000000";
const VERSION = new TextEncoder().encode("1");
const TITLE_SOUND = "title.mp3";
const COVER_IMAGE = "cover.png";
const TITLE_IMAGE = "title.png";

const SILENT_FRAME = [0xff, 0xfb, 0x90, 0x00];
const SILENT_FRAME_LEN = 417;
const SILENT_FRAMES = 24;

const NODES_LUA_HEADER = "-- written by daisy2telmi, do not edit by hand\nreturn ";
const LABEL_MAX = 40;
const FONT_MAX = 0xff;

// The launcher's fonts cover printable ASCII and Latin-1 only.
const FONT_MAP = new Map(
  Object.entries({
    "‘": "'",
    "’": "'",
    "‚": "'",
    "‛": "'",
    "′": "'",
    "‹": "<",
    "›": ">",
    "“": '"',
    "”": '"',
    "„": '"',
    "‟": '"',
    "″": '"',
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "–": "-",
    "—": "-",
    "―": "-",
    "−": "-",
    "•": "-",
    "…": "...",
    "œ": "oe",
    "Œ": "OE",
    "€": "EUR",
    "™": "TM",
  }),
);

// The launcher keeps these for its own files.
const RESERVED = ["img/title.lif", "img/thumbnail.lif", "img/empty.lif", "sounds/title.mp3", "sounds/silent.mp3"];
const WINDOWS_DEVICE = /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/i;
const ENTRY_HEADS = ["info.plain", "version", "main.lua", "script/nodes.lua"];

export class FlamError extends Error {}

/** `8-4-4-4-12` as the 16 bytes a card names its story folder by. */
function uuidBytes(text) {
  const hex = text.replace(/-/g, "");
  if (!/^[0-9a-f]{32}$/i.test(hex)) throw new FlamError(`metadata.json card_uuid is not a story id: ${text}`);
  const out = new Uint8Array(16);
  for (let index = 0; index < 16; index += 1) out[index] = Number.parseInt(hex.slice(index * 2, index * 2 + 2), 16);
  return out;
}

/** The launcher keys a story by an MD5 of its uuid, which is the one hash a browser
 *  cannot ask its own crypto for. */
const MD5_K = [
  0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
  0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
  0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
  0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
  0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
  0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
  0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
  0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
];
const MD5_SHIFT = [
  7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
  4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
];

const rotate = (value, step) => ((value << step) | (value >>> (32 - step))) >>> 0;

export function md5(bytes) {
  const blocks = Math.floor((bytes.length + 8) / 64) + 1;
  const padded = new Uint8Array(blocks * 64);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, (bytes.length * 8) >>> 0, true);
  view.setUint32(padded.length - 4, Math.floor((bytes.length * 8) / 2 ** 32), true);

  let [a, b, c, d] = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476];
  const words = new Array(16);
  for (let block = 0; block < padded.length; block += 64) {
    for (let index = 0; index < 16; index += 1) words[index] = view.getUint32(block + index * 4, true);
    let [x, y, z, w] = [a, b, c, d];
    for (let step = 0; step < 64; step += 1) {
      let total;
      let word;
      if (step < 16) {
        total = (y & z) | (~y & w);
        word = step;
      } else if (step < 32) {
        total = (w & y) | (~w & z);
        word = (5 * step + 1) % 16;
      } else if (step < 48) {
        total = y ^ z ^ w;
        word = (3 * step + 5) % 16;
      } else {
        total = z ^ (y | ~w);
        word = (7 * step) % 16;
      }
      total = (total + x + MD5_K[step] + words[word]) >>> 0;
      x = w;
      w = z;
      z = y;
      y = (y + rotate(total, MD5_SHIFT[step])) >>> 0;
    }
    a = (a + x) >>> 0;
    b = (b + y) >>> 0;
    c = (c + z) >>> 0;
    d = (d + w) >>> 0;
  }

  const out = new Uint8Array(16);
  const written = new DataView(out.buffer);
  for (const [index, part] of [a, b, c, d].entries()) written.setUint32(index * 4, part, true);
  return out;
}

const hex = (bytes) => [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");

function checkName(name, what) {
  if (!name || name.includes("\0")) throw new FlamError(`${what} names a picture or a sound without a name`);
  if (name.startsWith("/") || name.includes("\\") || name.includes(":") || name.split("/").some((part) => part === "" || part === "..")) {
    throw new FlamError(`${what} names ${name}, which is not a file the pack can hold`);
  }
  return name;
}

/** A name compared without case and without Unicode form. */
const fold = (name) => name.normalize("NFC").toLowerCase();

/** Every file the story holds, keyed by its path inside the story and by its folded one. */
function indexFiles(files, dirName) {
  const exact = new Map();
  const folded = new Map();
  const prefix = `${dirName}/`;
  for (const entry of files) {
    if (!entry.name.startsWith(prefix)) continue;
    const name = entry.name.slice(prefix.length);
    if (!exact.has(name)) exact.set(name, entry.data);
    const key = fold(name);
    if (!folded.has(key)) folded.set(key, entry.data);
  }
  return { exact, folded };
}

function asset(index, name, folder = "") {
  const key = folder ? `${folder}/${name}` : name;
  return index.exact.get(key) ?? index.folded.get(fold(key)) ?? null;
}

/** The name without its extension; leading dots are not an extension. */
function base(name) {
  const tail = name.slice(name.lastIndexOf("/") + 1);
  const dot = tail.lastIndexOf(".");
  const stem = tail.slice(0, dot);
  return dot && stem.replace(/^\.+|\.+$/g, "") ? stem : tail;
}

/** The name a card can hold anywhere: ASCII letters, digits, `_` and `-`. */
const slug = (name) => name.replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") || "asset";

class Names {
  constructor() {
    this.used = new Set(RESERVED.map((name) => name.toLowerCase()));
    this.next = new Map();
  }

  take(folder, stem, suffix) {
    const name = slug(stem);
    const taken = (candidate) => WINDOWS_DEVICE.test(candidate) || this.used.has(`${folder}${candidate}${suffix}`.toLowerCase());
    let candidate = name;
    if (taken(candidate)) {
      const key = `${folder}\0${name.toLowerCase()}\0${suffix}`;
      let number = this.next.get(key) ?? 2;
      for (;;) {
        candidate = `${name}_${number}`;
        number += 1;
        if (!taken(candidate)) break;
      }
      this.next.set(key, number);
    }
    this.used.add(`${folder}${candidate}${suffix}`.toLowerCase());
    return candidate + suffix;
  }
}

const strValue = (value) => (typeof value === "boolean" ? (value ? "True" : "False") : value === null || value === undefined ? "None" : String(value));

function intValue(value, what) {
  if (typeof value !== "number" || !Number.isInteger(value)) throw new FlamError(`${what} is not a whole number`);
  return value;
}

function numberValue(value, what) {
  if (typeof value !== "number") throw new FlamError(`${what} is not a number`);
  return value;
}

const flat = (text) => text.split(/\s+/).filter(Boolean).join(" ");

const inFont = (char) => (char.codePointAt(0) >= 0x20 && char.codePointAt(0) <= 0x7e) || (char.codePointAt(0) >= 0xa0 && char.codePointAt(0) <= FONT_MAX);

/** The words the launcher's fonts can actually draw, and what each lost character became. */
function fontSafe(text, replaced) {
  const out = [];
  for (const char of text.normalize("NFC")) {
    if (inFont(char) || /\s/.test(char)) {
      out.push(char);
      continue;
    }
    let replacement = FONT_MAP.get(char);
    if (replacement === undefined) {
      replacement = [...char.normalize("NFKD")].filter((part) => !/^\p{M}$/u.test(part)).join("");
      if (!replacement || ![...replacement].every(inFont)) replacement = /[\p{L}\p{N}]/u.test(char) ? "?" : "";
    }
    out.push(replacement);
    replaced.set(char, replacement);
  }
  return out.join("");
}

const textOf = (value, replaced) => flat(fontSafe(value, replaced));

// A name the graph gives one of its own nodes. Both ends of a conversion need it: the
// reader renumbers a part named this way, the writer keeps it off the card.
const NODE_ID = /^[msa]\d+$/;

/** The words the launcher shows for this stage: its title, its text, its notes. */
function choiceLabel(note, name, replaced) {
  if (note === null || typeof note !== "object") return "";
  for (const key of ["title", "text", "notes"]) {
    const value = note[key];
    if (typeof value !== "string" || !value.trim()) continue;
    let label = flat(value);
    if (label === flat(name) || NODE_ID.test(label)) continue;
    label = textOf(label, replaced);
    if (!label) continue;
    return label.length > LABEL_MAX ? `${label.slice(0, LABEL_MAX - 3).replace(/\s+$/g, "")}...` : label;
  }
  return "";
}

function transition(value, what) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return null;
  const action = value.action;
  if (typeof action !== "string") throw new FlamError(`${what} has no action to move to`);
  if ("indexItem" in value) return { action, indexItem: intValue(value.indexItem, `${what}.indexItem`) };
  return { action, index: intValue(value.index ?? 0, `${what}.index`) };
}

function condition(value, what) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new FlamError(`${what} has a condition that is not one`);
  const out = { cmp: intValue(value.comparator ?? 2, `${what}.comparator`), item: intValue(value.item ?? 0, `${what}.item`) };
  if ("compareItem" in value) out.itemB = intValue(value.compareItem, `${what}.compareItem`);
  else out.num = numberValue(value.number ?? 0, `${what}.number`);
  return out;
}

/** One `nodes.json` inventory operation, as the story engine reads it. */
function item(value, what) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new FlamError(`${what} is not an inventory operation`);
  const out = { type: intValue(value.type ?? 0, `${what}.type`), item: intValue(value.item ?? 0, `${what}.item`) };
  if (value.playingTime) out.playingTime = true;
  else if ("assignItem" in value) out.assignItem = intValue(value.assignItem, `${what}.assignItem`);
  else out.number = numberValue(value.number ?? 0, `${what}.number`);
  return out;
}

/** Which stages the launcher counts as a chapter: reached, spoken, not the title. */
function chapters(stages, actions) {
  const playable = new Map(Object.keys(stages).map((name) => [name, false]));
  for (const entries of Object.values(actions)) {
    const direct = entries.length <= 1 || entries.some((entry) => "cond" in entry);
    for (const entry of entries) {
      const stage = stages[entry.stage];
      if (stage !== undefined && (direct || stage.ctrl.autoplay)) playable.set(entry.stage, true);
    }
  }
  return Object.keys(stages).map((name) => Boolean(playable.get(name) && stages[name].audio && stages[name].role !== "title"));
}

/** The action the launcher begins on, holding only the stage Telmi starts on.
 *
 *  The launcher shows an action holding several stages as a wheel it waits on, where
 *  Telmi's own player enters the option the start names. A story that begins on its
 *  chapter menu would otherwise open on a wheel of every chapter and read its first
 *  announcement twice. */
function opening(actions, start) {
  const index = intValue(start.index ?? 0, "startAction.index");
  const entries = actions[start.action] ?? [];
  if (entries.length < 2 || index < 0 || index >= entries.length) return { action: start.action, index };
  let name = start.action;
  while (actions[name] !== undefined) name = `${name}_`;
  actions[name] = [entries[index]];
  return { action: name, index: 0 };
}

/** The most chapters one run of the story can reach, conditions ignored.
 *
 *  Each stage links to the action of its OK press, and of its home press when the
 *  stage answers to home; each action links back to its stages. An action is a node
 *  that is not a chapter, so a run counts the chapters along it. */
function totalChapters(stages, actions, start) {
  const order = Object.keys(stages);
  const stageAt = new Map(order.map((name, at) => [name, at]));
  const actionNames = Object.keys(actions);
  const actionAt = new Map(actionNames.map((name, at) => [name, order.length + at]));
  const weight = chapters(stages, actions);

  const successors = [];
  for (const stage of Object.values(stages)) {
    const moves = stage.ok ? [stage.ok] : [];
    if (stage.ctrl.home && stage.home) moves.push(stage.home);
    successors.push(moves.map((move) => actionAt.get(move.action)).filter((at) => at !== undefined));
  }
  for (const entries of Object.values(actions)) {
    successors.push(entries.map((entry) => stageAt.get(entry.stage)).filter((at) => at !== undefined));
  }

  const roots = (actions[start] ?? []).map((entry) => stageAt.get(entry.stage)).filter((at) => at !== undefined);
  const unvisited = -1;
  const seen = new Array(successors.length).fill(unvisited);
  const low = new Array(successors.length).fill(0);
  const part = new Array(successors.length).fill(unvisited);
  const openPart = new Array(successors.length).fill(false);
  const stack = [];
  const best = [];
  let counter = 0;

  for (const root of roots) {
    if (seen[root] !== unvisited) continue;
    seen[root] = low[root] = counter;
    counter += 1;
    stack.push(root);
    openPart[root] = true;
    const walking = [[root, 0]];
    while (walking.length) {
      const top = walking[walking.length - 1];
      const node = top[0];
      const link = top[1];
      if (link < successors[node].length) {
        top[1] = link + 1;
        const step = successors[node][link];
        if (seen[step] === unvisited) {
          seen[step] = low[step] = counter;
          counter += 1;
          stack.push(step);
          openPart[step] = true;
          walking.push([step, 0]);
        } else if (openPart[step]) {
          low[node] = Math.min(low[node], seen[step]);
        }
        continue;
      }
      walking.pop();
      if (walking.length) {
        const parent = walking[walking.length - 1][0];
        low[parent] = Math.min(low[parent], low[node]);
      }
      if (low[node] !== seen[node]) continue;
      // A part is closed once every part it reaches has been closed, so the longest
      // run past it is already known.
      const number = best.length;
      const members = [];
      for (;;) {
        const member = stack.pop();
        openPart[member] = false;
        part[member] = number;
        members.push(member);
        if (member === node) break;
      }
      const own = members.filter((member) => member < order.length && weight[member]).length;
      const ahead = members
        .flatMap((member) => successors[member])
        .filter((step) => part[step] !== number)
        .reduce((longest, step) => Math.max(longest, best[part[step]]), 0);
      best.push(own + ahead);
    }
  }
  return roots.reduce((longest, root) => Math.max(longest, best[part[root]]), 0);
}

/** `sounds/silent.mp3`: one silent frame repeated, and its seek table.
 *
 *  The launcher plays this for a stage, or a menu entry, that has no sound. */
function silent() {
  const frame = new Uint8Array(SILENT_FRAME_LEN);
  frame.set(SILENT_FRAME);
  const sound = new Uint8Array(frame.length * SILENT_FRAMES);
  for (let copy = 0; copy < SILENT_FRAMES; copy += 1) sound.set(frame, copy * frame.length);
  return { map: seekTable(sound).map, sound };
}

/** The picture the launcher lists the story under: the one metadata names, else the story's own. */
function coverOf(index, metadata) {
  const named = metadata.image;
  const names = (typeof named === "string" && named ? [named] : []).concat([TITLE_IMAGE, COVER_IMAGE]);
  for (const name of names) {
    checkName(name, "metadata.json image");
    const found = asset(index, name);
    if (found !== null && found.length) return found;
  }
  return null;
}

/** The entry order the launcher's own packs use. */
function canonical(files) {
  const left = new Map(files);
  const entries = [];
  for (const head of ENTRY_HEADS) {
    if (left.has(head)) {
      entries.push({ name: head, data: left.get(head) });
      left.delete(head);
    }
  }
  const tail = left.get("uuid.bin");
  left.delete("uuid.bin");
  for (const name of [...left.keys()].sort()) entries.push({ name, data: left.get(name) });
  if (tail !== undefined) entries.push({ name: "uuid.bin", data: tail });
  return entries;
}

/** `<Title>.flam.<8 hex>.plain.pk`, the launcher's pack name with the format it holds
 *  written in it. The launcher only reads a name ending `.plain.pk`, so the tag goes
 *  before that tail. */
export function packName(title, digest) {
  const clean = title.replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
  return `${clean || "story"}.flam.${hex(digest.subarray(0, 4)).toUpperCase()}.plain.pk`;
}

/** The characters that had to be replaced, named by their code point. */
export function replacedText(replaced) {
  const items = [...replaced]
    .sort((a, b) => a[0].codePointAt(0) - b[0].codePointAt(0))
    .map(
      ([char, rep]) =>
        `U+${char.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")} -> ${rep ? `'${rep}'` : "(dropped)"}`,
    );
  return items.slice(0, 12).join(", ") + (items.length > 12 ? " ..." : "");
}

/**
 * The story this page built, as the `.plain.pk` the Flam launcher imports.
 *
 * `runtime` is the story runtime the pack runs on, under the names the pack keeps it
 * under: see `flamRuntime` for the browser, and `tools/make_web_flam_runtime.py` for
 * the copy it reads.
 */
export async function buildFlamPk(story, { runtime }) {
  const { metadata, nodes } = story;
  const notes = story.notes ?? {};
  const replaced = new Map();

  const title = metadata.title ? textOf(strValue(metadata.title), replaced) : UNTITLED;
  const category = metadata.category;
  const subtitle =
    typeof category === "string" || typeof category === "number" || typeof category === "boolean" ? textOf(strValue(category), replaced) : "";

  const rawUuid = metadata.uuid;
  const rawCard = metadata.card_uuid;
  // A story read off a card is named by these bytes already: hashing them a second time
  // would install it beside the story it came from.
  const digest =
    typeof rawCard === "string" && rawCard.trim()
      ? uuidBytes(rawCard.trim())
      : typeof rawUuid === "string" && rawUuid.trim()
      ? md5(new TextEncoder().encode(rawUuid))
      : md5(new TextEncoder().encode(`telmi2flam:nodes.json:${new TextDecoder().decode(indexFiles(story.files, story.dirName).exact.get("nodes.json"))}`));

  const start = nodes.startAction;
  if (start === null || typeof start !== "object" || typeof start.action !== "string") {
    throw new FlamError(`${story.dirName} has no startAction the launcher can begin on`);
  }

  const index = indexFiles(story.files, story.dirName);
  const names = new Names();
  const stages = {};
  const actions = {};
  const pictures = new Map();
  const icons = new Map();
  const sounds = new Map();
  const usedBy = new Map();

  for (const [name, node] of Object.entries(nodes.stages ?? {})) {
    if (node === null || typeof node !== "object" || Array.isArray(node)) throw new FlamError(`stage ${name} is not a stage`);
    const stage = {};
    for (const [field, folder, packFolder, table, suffix] of [
      ["image", "images", "img/", pictures, ".lif"],
      ["audio", "audios", "sounds/", sounds, ".mp3"],
    ]) {
      const given = node[field];
      if (given === undefined || given === null || given === "") continue;
      if (typeof given !== "string") throw new FlamError(`stage ${name} names its ${field} as ${JSON.stringify(given)}`);
      checkName(given, `stage ${name} ${field}`);
      const key = `${field}\0${given}`;
      if (!usedBy.has(key)) {
        const source = asset(index, given, folder);
        if (source === null) throw new FlamError(`stage ${name} asks for ${given}, which ${story.dirName} does not have`);
        usedBy.set(key, names.take(packFolder, base(given), suffix));
        table.set(usedBy.get(key), source);
      }
      stage[field] = usedBy.get(key);
    }
    stage.ok = transition(node.ok, `stage ${name} ok`);
    stage.home = transition(node.home, `stage ${name} home`);
    const control = node.control ?? {};
    stage.ctrl = {
      ok: "ok" in control ? Boolean(control.ok) : true,
      home: Boolean(control.home),
      autoplay: Boolean(control.autoplay),
    };
    const operations = node.items;
    if (operations !== undefined) {
      if (!Array.isArray(operations)) throw new FlamError(`stage ${name} lists its inventory operations as ${JSON.stringify(operations)}`);
      if (operations.length) stage.items = operations.map((value, position) => item(value, `stage ${name} items[${position}]`));
    }
    if (node.inventoryReset) stage.reset = true;
    const label = choiceLabel(notes[name], name, replaced);
    if (label) stage.text = label;
    if (node.role === "chapter" || node.role === "title") stage.role = node.role;
    stages[name] = Object.fromEntries(Object.entries(stage).filter(([, value]) => value !== null));
  }

  for (const [name, entries] of Object.entries(nodes.actions ?? {})) {
    if (!Array.isArray(entries)) throw new FlamError(`action ${name} is not a list of stages`);
    actions[name] = entries.map((entry) => {
      if (entry === null || typeof entry !== "object" || typeof entry.stage !== "string") {
        throw new FlamError(`action ${name} has an entry with no stage to reach`);
      }
      const held = { stage: entry.stage };
      if (Array.isArray(entry.conditions) && entry.conditions.length) held.cond = entry.conditions.map((value) => condition(value, `action ${name}`));
      return held;
    });
  }

  const inventory = [];
  if (nodes.inventory !== undefined && nodes.inventory !== null) {
    if (!Array.isArray(nodes.inventory)) throw new FlamError("nodes.json inventory is not a list of objects");
    nodes.inventory.forEach((entry, position) => {
      const what = `inventory[${position}]`;
      if (entry === null || typeof entry !== "object" || Array.isArray(entry)) throw new FlamError(`${what} is not an inventory object`);
      const name = entry.name;
      const held = {
        name: typeof name === "string" || typeof name === "number" || typeof name === "boolean" ? textOf(strValue(name), replaced) : "",
        init: numberValue(entry.initialNumber ?? 0, `${what}.initialNumber`),
        max: numberValue(entry.maxNumber ?? 0, `${what}.maxNumber`),
        display: intValue(entry.display ?? 0, `${what}.display`),
      };
      const given = entry.image;
      if (given) {
        if (typeof given !== "string") throw new FlamError(`${what}.image names a picture as ${JSON.stringify(given)}`);
        checkName(given, `${what}.image`);
        const key = `inventory\0${given}`;
        if (!usedBy.has(key)) {
          const source = asset(index, given, "images");
          if (source === null) throw new FlamError(`${what}.image asks for ${given}, which ${story.dirName} does not have`);
          usedBy.set(key, names.take("img/", `${base(given)}_inv`, ".lif"));
          icons.set(usedBy.get(key), source);
        }
        held.image = usedBy.get(key);
      } else {
        held.image = null;
      }
      inventory.push(held);
    });
  }

  const files = new Map(Object.entries(runtime));
  files.set("img/empty.lif", encodeLif(EMPTY_SIDE, EMPTY_SIDE, new Uint8Array(EMPTY_SIDE * EMPTY_SIDE * 4)));
  const quiet = silent();
  files.set("sounds/silent.mp3map", quiet.map);
  files.set("sounds/silent.mp3", quiet.sound);

  const titleCard = {};
  const cover = coverOf(index, metadata);
  if (cover !== null) {
    const card = await cardOnCanvas(cover, TITLE_SLOT);
    titleCard.image = "title.lif";
    files.set("img/title.lif", encodeLif(card.width, card.height, card.pixels));
    const thumb = await fitOnCanvas(cover, THUMBNAIL[0], THUMBNAIL[1]);
    files.set("img/thumbnail.lif", encodeLif(thumb.width, thumb.height, thumb.pixels));
  }
  const titleSound = asset(index, TITLE_SOUND);
  if (titleSound !== null) titleCard.audio = TITLE_SOUND;

  for (const [pack, source] of pictures) {
    const scene = await fitOnCanvas(source, SCENE[0], SCENE[1]);
    files.set(`img/${pack}`, encodeLif(scene.width, scene.height, scene.pixels));
  }
  for (const [pack, source] of icons) {
    const card = await cardOnCanvas(source, INVENTORY, { widen: "centre" });
    files.set(`img/${pack}`, encodeLif(card.width, card.height, card.pixels));
  }
  for (const [pack, source] of sounds) {
    files.set(`sounds/${pack}map`, seekTable(source).map);
    files.set(`sounds/${pack}`, source);
  }
  if (titleSound !== null) {
    files.set("sounds/title.mp3map", seekTable(titleSound).map);
    files.set("sounds/title.mp3", titleSound);
  }

  const begin = opening(actions, start);
  const graph = {
    meta: { title, subtitle },
    totalChapters: Math.max(totalChapters(stages, actions, begin.action), 1),
    start: begin,
    title: Object.keys(titleCard).length ? titleCard : null,
    inventory: inventory.length ? inventory : null,
    stages,
    actions,
    selector: SELECTOR,
  };
  files.set("script/nodes.lua", new TextEncoder().encode(NODES_LUA_HEADER + dump(graph) + "\n"));
  files.set("info.plain", new TextEncoder().encode(`${title}\n${subtitle || title}\n${INFO_ID}\n${title}`));
  files.set("version", VERSION);
  files.set("uuid.bin", digest);

  return { name: packName(title, digest), bytes: await writeZip(canonical(files)), replaced };
}

/**
 * A story the store sold, rebuilt as the pack this tool writes.
 *
 * The store's own scripts describe the story screen by screen; `flam_store` reads them back
 * into the graph `script/nodes.lua` holds, and the story is built again from that graph,
 * keeping the pictures and the sounds the store shipped with it. The store spoke its own
 * chapter titles and its own title card, so nothing here is said that the store did not
 * already say: no card audio is made, and a card the store left silent stays silent.
 *
 * `story` is the story as the card holds it, read back by `card.saveFlamStory`. Each card is
 * lettered with `cardLabel`, which the caller words in the language it speaks.
 */
export async function rewriteFlamStory(story, { runtime, silentMp3, cardLabel, onProgress = () => {} }) {
  const cover = findStoryCover(story.entries);
  const built = await buildStoryZip(story.entries, silentMp3, onProgress, {
    pack: story.folder,
    player: "flam-pk",
    style: "colour",
    cover: cover === null ? null : await coverBitmap(cover),
    // The story carries a picture of its own for each of its parts, so each card is drawn
    // over that picture, and the picture its title screen names is the cover.
    carried: true,
    coverOwn: true,
    cardLabel,
    cardAudio: async () => null,
  });
  return buildFlamPk(built, { runtime });
}

const RUNTIME_HEADS = [
  ["main.lua", "engine/main.lua"],
  ["script/story.lua", "engine/story.lua"],
];

/** The story runtime, fetched from the copy this page ships.
 *
 *  `runtime/manifest.txt` is the list the launcher's own build reads, so the page asks
 *  for exactly the files the pack is meant to hold. */
export async function flamRuntime(url = "./flam_runtime") {
  const manifest = await (await fetch(`${url}/runtime/manifest.txt`)).text();
  const wanted = manifest
    .split("\n")
    .map((line) => line.trim().replace(/^!/, ""))
    .filter((line) => line && !line.startsWith("#"));
  const entries = [...RUNTIME_HEADS, ...wanted.map((name) => [name, `runtime/${name}`])];
  const held = await Promise.all(
    entries.map(async ([entry, path]) => {
      const response = await fetch(`${url}/${path}`);
      if (!response.ok) throw new FlamError(`the story runtime file ${path} could not be read (${response.status})`);
      return [entry, new Uint8Array(await response.arrayBuffer())];
    }),
  );
  return Object.fromEntries(held);
}
