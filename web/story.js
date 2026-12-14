// A story this tool already wrote, read back in: Telmi's layout, the STUdio archive a
// Lunii takes, the `.plain.pk` a Flam keeps on itself, or a story the Flam store sold, read
// out of the scripts it ships. Port of src/daisy2telmi/story_reader.py.

import { dirName, isIgnored, normalizePath } from "./daisy.js";
import { looserGate, readGraph } from "./flam_store.js";
import { parse as parseLua } from "./lua.js";

const TELMI_MARKERS = ["metadata.json", "nodes.json", "title.mp3", "title.png"];
const STUDIO_MARKER = "story.json";
const PLAIN_MARKERS = ["info.plain", "version"];
const PLAIN_GRAPH = "nodes.lua";
const PLAIN_MAIN = "main.lua";
const MAX_SEARCH_DEPTH = 32;
const CREDIT_LABELS = new Set(["author", "narrator", "publisher", "language"]);

const LISTED_PART = /^- (.+) \(\d+\/\d+\)$/gm;
const STAGE_NAME = /^[ms]\d+$/;
const MENU_ACTION = "m";
const PLAY_IMAGE = "play.png";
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
    if (PLAIN_MARKERS.every((name) => names.has(name))) {
      if (dirs.get(join(dir, "script"))?.has(PLAIN_GRAPH) ?? false) return { root: dir, layout: "plain" };
      // A story the store sold runs on its own `main.lua` instead of the graph this tool writes.
      if (names.has(PLAIN_MAIN)) return { root: dir, layout: "flam-store" };
    }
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
  if (story.layout === "plain") {
    // The pack holds the cover only as the two cards it was drawn into; the story's
    // own card is the bigger of them.
    for (const name of ["thumbnail.lif", "title.lif"]) {
      const found = child(join(story.root, "img"), name);
      if (found) return found;
    }
    return null;
  }
  if (story.layout === "flam-store") {
    // The store keeps the picture its own story list draws for the story beside the one its
    // title screen shows, and the list picture is the cover. The title screen's is next, under
    // whatever name the story's scripts give it.
    const own = ownTitle(entries, story.root);
    for (const name of ["thumbnail.lif", own, "title_card.lif", "title.lif"]) {
      if (!name) continue;
      const found = child(join(story.root, "img"), name) ?? child(story.root, name);
      if (found) return found;
    }
    return null;
  }
  const metadata = jsonOf(child(story.root, "metadata.json"), "metadata.json");
  const named = typeof metadata.image === "string" ? metadata.image : null;
  for (const name of [named, "cover.png", "title.png"]) {
    const found = name ? child(story.root, name) : null;
    if (found) return found;
  }
  return null;
}

/** The picture a story the store sold names for its own title screen. */
function ownTitle(entries, root) {
  try {
    return kept(readGraph(entries, root).title.image);
  } catch {
    return null;
  }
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

/** Every stage the graph reaches from `move`, in the order the player reaches them. */
function follow(land, move, known = []) {
  const order = [];
  const seen = new Set(known);
  const queue = [move];
  while (queue.length) {
    for (const [key, stage] of land(queue.shift())) {
      if (seen.has(key)) continue;
      seen.add(key);
      order.push([key, stage]);
      queue.push(stage.ok || stage.okTransition);
    }
  }
  return order;
}

const actionName = (move) => (move && typeof move === "object" ? move.action ?? move.actionNode : null);

/** Which option of the action a move lands on. The player starts there, and the
 *  wheel it cannot name is what a choice is made of. */
function optionIndex(move) {
  if (!move || typeof move !== "object") return 0;
  for (const field of ["index", "optionIndex"]) {
    const value = move[field];
    if (Number.isInteger(value) && value >= 0) return value;
  }
  return 0;
}

/** The same graph shape, whether it came from `nodes.json` or from a Flam's `nodes.lua`. */
function graphLand(nodes) {
  const stages = nodes.stages && typeof nodes.stages === "object" ? nodes.stages : {};
  const actions = nodes.actions && typeof nodes.actions === "object" ? nodes.actions : {};

  return (move) => {
    if (!move || typeof move !== "object") return [];
    const found = [];
    for (const [position, option] of (actions[move.action] || []).entries()) {
      const key = option && typeof option === "object" ? option.stage : null;
      const stage = typeof key === "string" ? stages[key] : null;
      if (stage && typeof stage === "object") {
        const held = Array.isArray(option.conditions) ? option.conditions : [];
        found.push([key, stage, position, held]);
      }
    }
    return found;
  };
}

function studioLand(story) {
  const nodes = (story.stageNodes || []).filter((node) => node && typeof node === "object");
  const options = new Map(
    (story.actionNodes || [])
      .filter((action) => action && typeof action === "object")
      .map((action) => [action.id, action.options || []]),
  );

  return (move) => {
    if (!move || typeof move !== "object") return [];
    const found = [];
    for (const [position, uuid] of (options.get(move.actionNode) || []).entries()) {
      const node = nodes.find((candidate) => candidate.uuid === uuid);
      if (node) found.push([uuid, node, position, []]);
    }
    return found;
  };
}

/**
 * The actions a player chooses between.
 *
 * A move lands on one option of an action. An action whose every option is the one
 * some stage's own move lands on is the chain the story walks along by itself; an
 * option nobody lands on is only reached by scrolling the wheel onto it.
 *
 * `opening`, the move the story starts on, names its chapter menu: the player
 * already scrolls that list from the title screen, so a part running back to it is
 * not a choice the story makes.
 */
function choiceActions(moves, land, opening) {
  const landed = new Map();
  const width = new Map();
  for (const move of moves) {
    const found = land(move);
    if (!found.length) continue;
    const name = actionName(move);
    width.set(name, Math.max(width.get(name) ?? 0, found.length));
    if (!landed.has(name)) landed.set(name, new Set());
    landed.get(name).add(optionIndex(move));
  }
  const menu = actionName(opening);
  const choices = new Set();
  for (const [name, count] of width) {
    if (count > 1 && landed.get(name).size < count && name !== menu) choices.add(name);
  }
  return choices;
}

/**
 * Where each part's OK press leads, as the numbers of the parts it can land on.
 *
 * null means the part that follows it, which is what a story without a choice does;
 * an empty list means the story ends there. A card is not a part, so a move that
 * lands on one is followed on to the part it introduces.
 *
 * The second answer holds each part's targets' gates, in the same order as its numbers:
 * the conditions the story wrote on the entry that reaches that part, which its own
 * player reads to take one arm of a test instead of showing a wheel.
 */
function partTargets(order, land, choices, actions = null) {
  const parts = storyStages(order, actions);
  const at = new Map(parts.map(([key], number) => [key, number]));

  const reached = (move, walked, gate, origin) => {
    const options = land(move);
    // A choice list and a test both stand on every entry they hold: the player picks one of
    // the first, and of the second takes the first whose test passes. Only a move the story
    // walks on its own names one entry.
    const landed =
      choices.has(actionName(move)) || options.some(([, , , held]) => held.length)
        ? options
        : optionIndex(move) < options.length
          ? [options[optionIndex(move)]]
          : options.slice(0, 1);
    const found = new Map();
    for (const [key, stage, , conditions] of landed) {
      // A card carries no test of its own, so the part behind it keeps the gate that
      // reached the card. Two arms reaching one part are one entry, gated by what the two
      // tests add up to — so a part both arms lead to is not gated at all.
      const held = conditions.length ? conditions : gate;
      if (at.has(key)) {
        const number = at.get(key);
        if (number !== origin) {
          found.set(number, found.has(number) ? looserGate(found.get(number), held) : held);
        }
      } else if (!walked.has(key)) {
        // `walked` follows one way through the screens, not the whole walk: two arms
        // reaching one card are two ways, and each has its own test to carry.
        for (const [index, inner] of reached(
          stage.ok || stage.okTransition,
          new Set([...walked, key]),
          held,
          origin,
        )) {
          found.set(index, found.has(index) ? looserGate(found.get(index), inner) : inner);
        }
      }
    }
    return [...found].sort((a, b) => a[0] - b[0]);
  };

  const targets = new Map();
  const gates = new Map();
  for (const [number, [key, stage]] of parts.entries()) {
    const move = stage.ok || stage.okTransition;
    if (!move || typeof move !== "object") {
      targets.set(key, []);
      continue;
    }
    const reachedOn = reached(move, new Set(), [], number);
    const numbers = reachedOn.map(([index]) => index);
    if (numbers.length === 1 && numbers[0] === number + 1) {
      targets.set(key, null);
      continue;
    }
    targets.set(key, numbers);
    gates.set(key, reachedOn.map(([, held]) => held));
  }
  return [targets, gates];
}

/** Every move the story's stages make, and the one it starts on. */
function walkedMoves(order, start) {
  return [start, ...order.map(([, stage]) => stage.ok || stage.okTransition)];
}

/**
 * `chapters` without those positions, with each part's `next` moved to the numbers
 * its targets now have, and each target's gate kept beside it.
 *
 * A part whose targets were all dropped leads on to the part that follows it, so
 * dropping one does not end the story there.
 */
export function renumberTargets(chapters, kept) {
  const at = new Map(kept.map((position, number) => [position, number]));
  const out = [];
  for (const [position, chapter] of chapters.entries()) {
    const number = at.get(position);
    if (number === undefined) continue;
    const targets = chapter.next;
    const written = chapter.nextGates ?? [];
    let lead;
    let gates;
    if (targets === null || targets === undefined) {
      lead = null;
      gates = [];
    } else if (!targets.length) {
      lead = [];
      gates = [];
    } else {
      const moved = new Map();
      targets.forEach((target, index) => {
        if (!at.has(target)) return;
        const landed = at.get(target);
        const gate = written[index] ?? [];
        moved.set(landed, moved.has(landed) ? looserGate(moved.get(landed), gate) : gate);
      });
      const numbers = [...moved.keys()].sort((a, b) => a - b);
      lead = !numbers.length || (numbers.length === 1 && numbers[0] === number + 1) ? null : numbers;
      gates = lead === null ? [] : numbers.map((landed) => moved.get(landed));
    }
    const back = chapter.back === null || chapter.back === undefined ? null : (at.get(chapter.back) ?? null);
    out.push({ ...chapter, next: lead, nextGates: gates, back });
  }
  return out;
}

/**
 * The stages that are a part's own audio, not the card that introduces it.
 *
 * A card is a stage the story's own chapter menu holds, and a stage whose Back button
 * goes nowhere — the player is already on the menu. Back from a part goes to the card it
 * came from, and a story that rewinds through its own menu names that same card on Back,
 * so the menu is what settles it. A story whose stages say nothing about Back has no
 * cards to tell apart, so every stage with audio is taken as a part.
 */
function storyStages(order, actions = null) {
  const cards = menuStages(actions);
  const parts = order.filter(
    ([key, stage]) => !cards.has(key) && (stage.home || stage.homeTransition),
  );
  return parts.length ? parts : order.filter(([, stage]) => stage.audio);
}

/** The cards the graph's own chapter menu holds. */
function menuStages(actions) {
  const entries = actions && typeof actions === "object" ? actions[MENU_ACTION] : null;
  return new Set(
    (entries || [])
      .map((entry) => (entry && typeof entry === "object" ? entry.stage : null))
      .filter((stage) => typeof stage === "string"),
  );
}

/**
 * The parts the story's own player counts as its chapters.
 *
 * A story that numbers its chapters says so on the card it announces each one on: the graph
 * keeps that mark, or holds those cards in its own chapter menu. The screens a chapter runs
 * through after that card carry no mark of their own, and the story's own list holds none of
 * them. A graph that marks nothing says nothing about its own list, and every part is counted.
 */
function namedParts(order, parts, land, actions) {
  const named = new Set(order.filter(([, stage]) => stage.role === "chapter").map(([key]) => key));
  for (const card of menuStages(actions)) named.add(card);
  const found = new Set();
  for (const [key, stage] of order) {
    if (!named.has(key)) continue;
    for (const [landed] of land(stage.ok || stage.okTransition)) {
      if (parts.has(landed)) found.add(landed);
    }
  }
  return found;
}

/**
 * The stages a part's Back button leads to that nothing else ever reaches.
 *
 * A chapter menu and a game's back menu are made of stages the story walks to on its
 * own, so rebuilding the part list rebuilds them too. A hint or an info screen sits
 * off that path: only the Back button reaches it, and a story rebuilt from the part
 * list alone would drop it. A stage carrying neither a sound nor a picture is routing
 * rather than a part — the silent scene the interactive packs set between the Back
 * button and their chapter list — and is left out.
 */
function backStages(order, land) {
  const walked = new Set(order.map(([key]) => key));
  const found = new Map();
  for (const [key, stage] of order) {
    const move = stage.home || stage.homeTransition;
    if (!move || typeof move !== "object") continue;
    const extra = land(move).filter(([name, node]) => name !== key && !walked.has(name) && (node.audio || node.image));
    if (extra.length) {
      found.set(key, extra);
      for (const [name] of extra) walked.add(name);
    }
  }
  return found;
}

/**
 * Each Back-only stage appended as a hidden part, with the chapter it hangs off saying so.
 */
function backParts(reader, parts, stages, backs, notes, audioFolder, imageFolder, drawn) {
  const at = new Map(stages.map(([key], number) => [key, number]));
  for (const [key, reached] of backs) {
    const number = at.get(key);
    if (number === undefined) continue;
    for (const [name, stage] of reached) {
      const note = notes ? notes[name] : null;
      parts.push({
        title: (note && typeof note === "object" ? kept(note.title) : kept(stage.text)) ?? "",
        audio: reader.asset(audioFolder, stage.audio),
        lines: reader.text(stage.audio),
        items: [],
        inventoryReset: false,
        next: [],
        image: stagePicture(reader, imageFolder, name, stage, drawn),
        cardAudio: null,
        autoplay: false,
        hidden: true,
      });
      parts[number] = { ...parts[number], back: parts.length - 1 };
    }
  }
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
function stageOps(order, resetKey, actions = null) {
  const names = new Set(storyStages(order, actions).map(([key]) => key));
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

/** Whether this graph's pictures are cards a converter drew, not illustrations. */
function drawnCards(nodes) {
  const actions = nodes.actions && typeof nodes.actions === "object" ? nodes.actions : null;
  return Boolean(actions && MENU_ACTION in actions);
}

const stemOf = (path) => path.split("/").pop().replace(/\.[^.]*$/u, "");

/**
 * Whether the story runs on when this stage's audio ends.
 *
 * A stage that says nothing about its own controls runs on: that is what every
 * published player does when the graph leaves the choice to it. Telmi's graph names
 * its controls `control`, the Flam launcher's names them `ctrl`.
 */
function stageAutoplay(stage) {
  for (const name of ["control", "ctrl"]) {
    const control = stage[name];
    if (control && typeof control === "object" && !Array.isArray(control)) return Boolean(control.autoplay ?? true);
  }
  return true;
}

/**
 * The picture a stage carries of its own, or null when it shows a card instead.
 *
 * A part with a picture of its own shows it unlettered — `s0.png` for the stage `s0`,
 * the ground the card `m0.png` was lettered over — and that file is the only copy of
 * the picture a pack this tool wrote keeps, so it reads back as the part's own. A part
 * with no picture of its own shows the card it was read from, lettering and all:
 * handing that to the part would letter it a second time. The STUdio archive renames
 * every asset and keeps the stage's own name beside it, which is what names a ground
 * this tool wrote. `drawn` says whether this graph is one of them.
 */
function stagePicture(reader, folder, key, stage, drawn) {
  const given = kept(stage.image);
  if (!given) return null;
  const name = kept(stage.name);
  const written = STAGE_NAME.test(key) && key.startsWith("s") ? [`m${key.slice(1)}`] : [key];
  if (
    (drawn && STAGE_NAME.test(key) && written.includes(stemOf(given))) ||
    given.toLowerCase() === PLAY_IMAGE ||
    (name !== null && STAGE_NAME.test(name))
  ) {
    return null;
  }
  return reader.asset(folder, given);
}

/**
 * Each part's picture, taken from the card the player reaches it from.
 *
 * A story pack draws one picture per card, and the part behind that card keeps
 * showing it, so the card is where the pack keeps the part's illustration. Only the
 * card a part is landed on from counts: the story's own cover sits further up the
 * graph, and every part would take that one picture.
 */
function cardPictures(reader, folder, order, land, drawn, opening = null, actions = null) {
  const parts = new Set(storyStages(order, actions).map(([key]) => key));
  const found = new Map();
  for (const [key, stage] of order) {
    if (parts.has(key) || key === opening) continue;
    const picture = stagePicture(reader, folder, key, stage, drawn);
    if (picture === null) continue;
    for (const target of landedParts(stage.ok || stage.okTransition, land, parts, new Set([key]))) {
      if (!found.has(target)) found.set(target, picture);
    }
  }
  return found;
}

/**
 * Each part's card picture: the one the card that announces it is drawn over.
 *
 * A story whose player numbers its chapters marks each one on its own card, and that card
 * carries a picture of its own — the Flam's key with its coloured cord. It is not the picture
 * the chapter shows while it plays: the store's player draws one scene behind every part alike,
 * whatever card introduced it. So it is read off the card, and kept apart from the part's own
 * picture. Only a graph that names its chapter cards says anything here; the cards of a story
 * pack are its parts' pictures already.
 */
function cardGrounds(reader, folder, order, land, drawn, actions = null) {
  const parts = new Set(storyStages(order, actions).map(([key]) => key));
  const found = new Map();
  for (const [key, stage] of order) {
    if (parts.has(key) || stage.role !== "chapter") continue;
    const picture = stagePicture(reader, folder, key, stage, drawn);
    if (picture === null) continue;
    for (const [target] of land(stage.ok || stage.okTransition)) {
      if (parts.has(target) && !found.has(target)) found.set(target, picture);
    }
  }
  return found;
}

/**
 * The parts a card leads on to, walking past the cards and options in between.
 *
 * A choice option carries the picture of the part it was offered for, and that part
 * sits behind the title card the option leads to. Stopping at the card would miss the
 * option's picture, which is the one that differs between its parts.
 */
function landedParts(move, land, parts, walked) {
  const reached = [];
  for (const [key, stage] of land(move)) {
    if (walked.has(key)) continue;
    walked.add(key);
    if (parts.has(key)) reached.push(key);
    else reached.push(...landedParts(stage.ok || stage.okTransition, land, parts, walked));
  }
  return reached;
}

/**
 * Each part's card sound, taken from the card the player reaches it from.
 *
 * A story pack speaks its own announcement on the card before each part. That sound
 * is the pack's, and it is what the story was heard with: saying it again would put
 * another voice over the same words, and count the parts as they stand now rather
 * than as the story counted them. Only the card a part is landed on from counts, and
 * the stage the story opens on is left out — its sound is the title the player
 * already plays before any part.
 */
function cardAudio(reader, folder, order, land, opening = null, actions = null) {
  const parts = new Set(storyStages(order, actions).map(([key]) => key));
  const found = new Map();
  for (const [key, stage] of order) {
    if (parts.has(key) || key === opening) continue;
    const sound = reader.asset(folder, stage.audio);
    if (sound === null) continue;
    for (const [target] of land(stage.ok || stage.okTransition)) {
      if (parts.has(target) && !found.has(target)) found.set(target, sound);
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
    entries,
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
    lua: (path) => {
      const entry = child(join(root, dirName(path)), path.split("/").pop());
      if (!entry) throw new Error(`could not read ${path}: it is not in this pack`);
      let graph;
      try {
        graph = parseLua(new TextDecoder("utf-8").decode(entry.data));
      } catch (error) {
        throw new Error(`could not read ${path}: ${error.message ?? error}`);
      }
      if (!graph || typeof graph !== "object" || Array.isArray(graph)) {
        throw new Error(`${path} holds no story table`);
      }
      return graph;
    },
    // `uuid.bin` as the dashed uuid the launcher names the story folder by.
    uuid: () => {
      const entry = child(root, "uuid.bin");
      if (!entry || entry.data.length !== 16) return null;
      const hex = [...entry.data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
      return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
    },
  };
}

function telmiStory(reader) {
  const metadata = reader.json("metadata.json");
  const nodes = reader.json("nodes.json");
  const notes = reader.json("notes.json");
  const own = credits(metadata.description);
  const land = graphLand(nodes);
  const order = follow(land, nodes.startAction);
  const [targets, gates] = partTargets(
    order,
    land,
    choiceActions(walkedMoves(order, nodes.startAction), land, nodes.startAction),
    nodes.actions,
  );
  const operations = stageOps(order, "inventoryReset", nodes.actions);
  const drawn = drawnCards(nodes);
  const cards = cardPictures(reader, "images", order, land, drawn, null, nodes.actions);
  const sounds = cardAudio(reader, "audios", order, land, null, nodes.actions);
  const stages = storyStages(order, nodes.actions);
  const named = namedParts(order, new Set(stages.map(([key]) => key)), land, nodes.actions);
  const parts = stages.map(([key, stage]) => {
    const changed = operations.get(key) ?? { items: [], reset: false };
    return {
      title: reader.title(notes[key]) ?? "",
      audio: reader.asset("audios", stage.audio),
      lines: reader.text(stage.audio),
      items: changed.items,
      inventoryReset: changed.reset,
      next: targets.get(key) ?? null,
      gates: gates.get(key) ?? [],
      image: stagePicture(reader, "images", key, stage, drawn) ?? cards.get(key) ?? null,
      cardAudio: sounds.get(key) ?? null,
      autoplay: stageAutoplay(stage),
      listed: named.has(key),
    };
  });
  backParts(reader, parts, stages, backStages(order, land), notes, "audios", "images", drawn);
  return {
    title: kept(metadata.title) ?? "",
    identifier: kept(metadata.uuid),
    cardUuid: kept(metadata.card_uuid),
    ...own,
    coverAudio: reader.child(reader.root, "title.mp3"),
    parts,
    inventory: inventoryOf(reader, nodes.inventory, "images", ["initialNumber", "maxNumber"]),
  };
}

function studioStory(reader) {
  const story = reader.json("story.json");
  const own = credits(story.description);
  const land = studioLand(story);
  const cover = (story.stageNodes || []).find((node) => node && typeof node === "object" && node.type === "cover");
  const opening = cover?.okTransition;
  const order = cover ? [[cover.uuid, cover], ...follow(land, opening, [cover.uuid])] : [];
  const [targets, gates] = partTargets(order, land, choiceActions(walkedMoves(order, opening), land, opening));
  const stages = storyStages(order);
  const listed = [...(story.description ?? "").matchAll(LISTED_PART)].map((part) => part[1]);
  const cards = cardPictures(reader, "assets", order, land, true, cover?.uuid ?? null);
  const sounds = cardAudio(reader, "assets", order, land, cover?.uuid ?? null);
  const parts = stages.map(([key, stage], index) => {
    const name = kept(stage.name) ?? "";
    // The part list under the credits is the only text a Lunii archive carries;
    // its own stage names are the graph's, not the part's title.
    const title = listed.length === stages.length ? listed[index] : STAGE_NAME.test(name) ? "" : name;
    return {
      title,
      audio: reader.asset("assets", stage.audio),
      lines: [],
      items: [],
      inventoryReset: false,
      next: targets.get(key) ?? null,
      gates: gates.get(key) ?? [],
      image: stagePicture(reader, "assets", key, stage, true) ?? cards.get(key) ?? null,
      cardAudio: sounds.get(key) ?? null,
      autoplay: stageAutoplay(stage),
    };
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

function graphStory(reader, graph) {
  const meta = graph.meta && typeof graph.meta === "object" ? graph.meta : {};
  const card = graph.title && typeof graph.title === "object" ? graph.title : {};
  const land = graphLand(graph);
  const order = follow(land, graph.start);
  const [targets, gates] = partTargets(
    order,
    land,
    choiceActions(walkedMoves(order, graph.start), land, graph.start),
    graph.actions,
  );
  const operations = stageOps(order, "reset", graph.actions);
  const drawn = drawnCards(graph);
  const cards = cardPictures(reader, "img", order, land, drawn, null, graph.actions);
  const grounds = cardGrounds(reader, "img", order, land, drawn, graph.actions);
  // The scene the story's own player draws behind a part that names no picture of its own:
  // it is what every chapter is seen against, whatever card introduced it.
  const scene = reader.asset("img", graph.player);
  const sounds = cardAudio(reader, "sounds", order, land, null, graph.actions);
  const stages = storyStages(order, graph.actions);
  const named = namedParts(order, new Set(stages.map(([key]) => key)), land, graph.actions);
  const parts = stages.map(([key, stage]) => {
    const changed = operations.get(key) ?? { items: [], reset: false };
    return {
      title: kept(stage.text) ?? "",
      audio: reader.asset("sounds", stage.audio),
      lines: reader.text(stage.audio),
      items: changed.items,
      inventoryReset: changed.reset,
      next: targets.get(key) ?? null,
      gates: gates.get(key) ?? [],
      image: stagePicture(reader, "img", key, stage, drawn) ?? scene ?? cards.get(key) ?? null,
      cardImage: grounds.get(key) ?? null,
      cardAudio: sounds.get(key) ?? null,
      autoplay: stageAutoplay(stage),
      listed: named.has(key),
      listedAt: Number.isInteger(stage.order) ? stage.order : null,
    };
  });
  backParts(reader, parts, stages, backStages(order, land), null, "sounds", "img", drawn);
  // The pack carries no credits of its own: only the id its launcher lists it under.
  const packUuid = reader.uuid();
  return {
    title: kept(meta.title) ?? "",
    identifier: packUuid,
    cardUuid: packUuid,
    coverAudio: reader.asset("sounds", card.audio),
    parts,
    inventory: inventoryOf(reader, graph.inventory, "img", ["init", "max"]),
  };
}

function plainStory(reader) {
  return graphStory(reader, reader.lua("script/nodes.lua"));
}

/** A story the Flam store sold: its own scripts hold the graph, `flam_store` reads them back. */
function flamStoreStory(reader) {
  return graphStory(reader, readGraph(reader.entries, reader.root));
}

/**
 * The story's parts, as the part list a DAISY pack would give.
 *
 * A story is already cut: its parts are its stages, every one of them, including the
 * stages that carry no audio and no words — a picture, an inventory change or a wheel
 * to scroll through is a part of the story too. Dropping one would drop the choices
 * that lead to it, and the picture it shows. `sentence` cuts each one again, at the
 * timings of the text the story carries beside its audio; `paragraph` finds nothing
 * finer than the parts themselves.
 */
export function readStory(entries, level = "chapter") {
  const story = findStoryDir(entries);
  if (!story) {
    throw new Error(
      "no story (metadata.json and nodes.json, story.json, or info.plain with script/nodes.lua or main.lua) found in this pack",
    );
  }
  const reader = storyReader(entries, story.root);
  const read =
    story.layout === "telmi"
      ? telmiStory(reader)
      : story.layout === "studio"
        ? studioStory(reader)
        : story.layout === "flam-store"
          ? flamStoreStory(reader)
          : plainStory(reader);
  const chapters = [];
  read.parts.forEach((part, index) => {
    const spans = part.audio ? part.lines.map((line) => ({ text: line.text, src: part.audio.name, begin: line.start, end: line.end })) : [];
    const segments = !part.audio
      ? []
      : level === "sentence" && part.lines.length > 1
        ? part.lines.map((line) => ({ src: part.audio.name, begin: line.start, end: line.end }))
        : [{ src: part.audio.name }];
    chapters.push({
      title: part.title || `Part ${index + 1}`,
      text: part.lines[0]?.text ?? "",
      body: part.lines.map((line) => line.text).join(" "),
      spans,
      segments,
      items: part.items,
      inventoryReset: part.inventoryReset,
      next: part.next ?? null,
      nextGates: part.gates ?? [],
      image: part.image ?? null,
      cardImage: part.cardImage ?? null,
      cardAudio: part.cardAudio ?? null,
      autoplay: part.autoplay !== false,
      hidden: Boolean(part.hidden),
      back: part.back ?? null,
      listed: Boolean(part.listed),
      listedAt: Number.isInteger(part.listedAt) ? part.listedAt : null,
    });
  });
  return {
    title: read.title || story.root.split("/").pop() || "Untitled",
    author: read.author ?? null,
    language: read.language ?? null,
    publisher: read.publisher ?? null,
    narrator: read.narrator ?? null,
    identifier: read.identifier,
    cardUuid: read.cardUuid ?? null,
    source: null,
    totalTime: null,
    // The folder the story lives in: the name its player already shows.
    storyDir: story.root.split("/").pop() || null,
    chapters: renumberTargets(chapters, chapters.map((_, k) => k)),
    inventory: read.inventory,
    frontMatter: read.coverAudio ? [{ src: read.coverAudio.name }] : [],
  };
}
