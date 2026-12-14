// Telmi story construction: folder naming, uuid, nodes.json, metadata.json, notes.json.
// Port of src/daisy2telmi/telmi_builder.py; the naming rules come from Telmi-Sync's
// Helpers/Strings.js and Helpers/Stories.js.

const UUID_NAMESPACE = "f0e2af62-201e-5155-80a5-f38f2108b694"; // uuid5(NAMESPACE_URL, daisy2telmi wiki url)
const UUID_TEXT = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;

function stripDiacritics(value) {
  return [...value.normalize("NFD")]
    .filter((c) => {
      const code = c.codePointAt(0);
      return !(code >= 0x300 && code <= 0x36f);
    })
    .join("")
    .replace(/[̀-ͯ]/g, "");
}

export function normalizeFileName(value) {
  return stripDiacritics(value).replace(/[^a-zA-Z0-9\-.]+/g, " ");
}

export function slugify(value) {
  return stripDiacritics(value).toLowerCase().replace(/[^a-z0-9]+/g, "-");
}

export function storyDirName(title, storyId, age = 0, category = "", fallback = "") {
  const ageText = (age < 10 ? "0" : "") + age;
  // A title outside the Latin alphabet normalizes to nothing, which would leave a
  // blank where the player shows the name; the pack's own folder is next. What a
  // title leaves of punctuation is not part of a name either.
  const cut = (value) => value.replace(/^[-. ]+|[-. ]+$/g, "");
  const name = cut(normalizeFileName(title)) || cut(normalizeFileName(fallback)) || "story";
  return [
    normalizeFileName(category).slice(0, 32),
    ageText,
    name.slice(0, 32),
    slugify(storyId).slice(0, 36),
  ].join("_");
}

export function hexToBytes(hex) {
  const clean = hex.replace(/-/g, "");
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = Number.parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
}

function bytesToUuid(bytes) {
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** RFC 4122 uuid5, so the CLI and the page agree on every id in the story. */
export async function uuid5(namespace, value) {
  const input = new Uint8Array([...hexToBytes(namespace), ...new TextEncoder().encode(value)]);
  const out = new Uint8Array(await crypto.subtle.digest("SHA-1", input)).subarray(0, 16);
  out[6] = (out[6] & 0x0f) | 0x50;
  out[8] = (out[8] & 0x3f) | 0x80;
  return bytesToUuid(out);
}

export async function storyUuid(book) {
  // A pack that already names its story with a uuid keeps it, so a story read back in
  // lands in the folder the player already knows, instead of beside it.
  const named = typeof book.identifier === "string" ? book.identifier.trim() : "";
  if (UUID_TEXT.test(named)) return named.toLowerCase();
  const seed = book.identifier || `${book.title}|${book.author ?? ""}|${book.chapters.length}`;
  return uuid5(UUID_NAMESPACE, seed);
}

/** The name an inventory icon is written under, keeping the format the story wrote it in. */
export function iconName(item, index) {
  const suffix = typeof item.image?.name === "string" ? item.image.name.match(/\.[^.]*$/u)?.[0] : null;
  return `i${index}${suffix ?? ".png"}`;
}

function operation(op) {
  const entry = { type: op.type, item: op.item };
  if (op.playingTime) entry.playingTime = true;
  else if (typeof op.assignItem === "number") entry.assignItem = op.assignItem;
  else entry.number = typeof op.number === "number" ? op.number : 0;
  return entry;
}

function inventoryEntry(item, index) {
  const entry = {
    name: item.name,
    initialNumber: item.initialNumber,
    maxNumber: item.maxNumber,
    display: item.display,
  };
  if (item.image) entry.image = iconName(item, index);
  return entry;
}

/**
 * An action holding one stage, which the player is taken to rather than shown.
 *
 * A one-option action is entered directly by every published player; the chapter menu
 * is not, because it holds the whole story and is scrolled.
 */
function direct(stage, actions) {
  actions[stage] = [{ stage }];
  return { action: stage, index: 0 };
}

/**
 * Where chapter k's OK press leads, as the move the player takes.
 *
 * A move to one chapter names that chapter alone, so the player is carried to it.
 * Only a move with several targets becomes an action of its own: the player lands
 * on the first and scrolls the wheel to reach the others.
 *
 * `gates` is each target's test, in the order of `targets`. An entry that waits for an
 * item is the story's own test: its player takes the first entry whose test passes and
 * never shows the wheel, which is how a store story's `Condition_*` fork reads on the
 * device. A move to one chapter has nowhere to write a test — its entry belongs to that
 * chapter's own action, which every way in shares — so it is carried ungated.
 *
 * `entries` is what a move names, chapter by chapter: the card of a chapter the story's
 * own menu holds, the chapter's own stage for one it does not.
 */
function nextMove(k, targets, gates, count, actions, entries) {
  if (targets === null || targets === undefined) {
    return k + 1 < count ? direct(`${entries[k + 1]}${k + 1}`, actions) : null;
  }
  if (!targets.length) return null;
  if (targets.length === 1) return direct(`${entries[targets[0]]}${targets[0]}`, actions);
  actions[`c${k}`] = targets.map((target, index) => {
    const gate = gates[index] ?? [];
    return { stage: `${entries[target]}${target}`, ...(gate.length ? { conditions: gate } : {}) };
  });
  return { action: `c${k}`, index: 0 };
}

/**
 * `cardAudio[k]` is the file each menu card says, or null for a silent card.
 * `chapterImages[k]` is the picture a chapter shows while its audio plays, or null
 * to keep showing the card it was read from.
 * `cardAutoplay` is one answer for every card, or one per card: where it is true the
 * story runs on when the card's audio ends, instead of waiting for OK.
 *
 * A story that had an inventory of its own keeps it: `inventory` is its list,
 * `chapterItems` the operations each chapter's stage performs on it, and
 * `chapterResets` the chapters that empty it first.
 *
 * `chapterNext` is where each chapter's OK press leads: nothing for the chapter
 * that follows it, an empty list for the end of the story, one chapter number to
 * jump to, or several, which becomes a choice the player scrolls through.
 *
 * `chapterGates` is each target's test, held beside the targets of `chapterNext`: the
 * conditions the story wrote on the way to that chapter. Written onto the entry, they are
 * the story's own test — its player takes the first entry whose test passes, so a fork
 * takes one arm instead of showing a wheel the player has to guess at.
 *
 * `chapterAutoplay` is one answer for every chapter, or one per chapter, for a story
 * whose parts differ: a chapter that runs on by itself is reached from the one before
 * it, and a chapter that waits stays on its own picture until the player presses OK.
 * A waiting chapter has to take OK, or nothing carries on.
 *
 * `chapterHidden` marks the parts no card announces and no chapter menu lists — the
 * hint or the info screen a chapter keeps behind its Back button. `chapterBack` is,
 * for the chapter that keeps one, the number of that hidden part: HOME leads to it
 * directly, its OK press leads back to the chapter, and its own HOME leads to the
 * chapter menu.
 *
 * `chapterAudio` is the sound each chapter stage plays, or nothing for the stage no
 * audio was written for: a part that carries only its picture, an inventory change or
 * a choice to scroll through is a stage of the story too, and plays its card alone.
 *
 * `cardRole` marks every card with a role the player reads. The Flam export marks them
 * "title": its launcher plays and shows such a stage as the announced title of the part
 * behind it, and leaves it out of its chapter book, so the gauge and the chapter menu
 * hold the story's parts rather than twice as many entries.
 *
 * `menu` is false for a story whose parts lead onto each other through choices. The packs
 * published in that shape hold only their scenes: no `m` action, no `m<k>` card, `ok` naming
 * `s<k>`. Telmi-Sync's own sample names every `home` after the stage it stands on, which
 * this tool's launcher reads as no home at all: Back stays the player's own way out.
 *
 * `menuParts` narrows that menu to the parts the story's own player lists. A story the Flam
 * store sold numbers its chapters on the card it announces each one on, and its own list
 * holds those and none of the screens a chapter runs through after them; a move to a part
 * the list holds names that part directly, so the player is not pressed through a card the
 * story never showed.
 *
 * `menuBack` puts that list under HOME instead of the part HOME was pressed on. The
 * interactive packs the store sells leave HOME to the player's own way out: every scene names
 * one `backAction`, which leads to a silent scene whose OK press opens `backChildAction` — a
 * wheel of the chapters, each waiting for a hidden counter every chapter sets to its own place
 * in the list, so the wheel holds the chapters the player has already come to and none of the
 * ones after them. HOME lands on the chapter the counter names, and the wheel is scrolled from
 * there. A book cut off a DAISY or a text keeps its chapter card under HOME.
 *
 * `chapterOrder` is the number the story's own book gives each chapter, where it numbers them.
 * The Flam's chapter view walks those numbers 1..n and takes the chapter carrying each, so a
 * numbered story gets its menu in that order and not in the order its graph happens to be
 * walked in.
 */
export function buildNodes(
  chapterNames,
  cardAudio = [],
  chapterImages = [],
  cardAutoplay = false,
  inventory = [],
  chapterItems = null,
  chapterResets = null,
  chapterNext = null,
  chapterAutoplay = true,
  chapterHidden = null,
  chapterBack = null,
  chapterAudio = null,
  cardRole = null,
  menu = true,
  menuParts = null,
  chapterGates = null,
  menuBack = false,
  chapterOrder = null,
) {
  if (!chapterNames.length) throw new Error("no chapters to build a story from");

  const runs = Array.isArray(cardAutoplay) ? cardAutoplay : chapterNames.map(() => cardAutoplay);
  const plays = Array.isArray(chapterAutoplay) ? chapterAutoplay : chapterNames.map(() => chapterAutoplay);
  const changes = chapterItems ?? chapterNames.map(() => []);
  const resets = chapterResets ?? chapterNames.map(() => false);
  const hidden = chapterHidden ?? chapterNames.map(() => false);
  const back = chapterBack ?? chapterNames.map(() => null);
  const sounds = chapterAudio ?? chapterNames.map((name) => `${name}.mp3`);
  const gates = chapterGates ?? chapterNames.map(() => []);
  const visible = chapterNames.map((_, k) => k).filter((k) => !hidden[k]);
  const listed = menuParts ?? chapterNames.map(() => true);
  const held = visible.filter((k) => menu && listed[k]);
  if (chapterOrder && held.every((k) => Number.isInteger(chapterOrder[k]))) {
    // The story's own book lists its chapters by the number each one carries, which is not the
    // order its story reaches them in.
    held.sort((a, b) => chapterOrder[a] - chapterOrder[b] || a - b);
  }
  menu = held.length > 0;
  const menuAt = new Map(held.map((k, at) => [k, at]));
  // The counter the chapter list under HOME reads: a hidden amount each chapter sets to its own
  // place in that list, so a chapter's entry passes once the story has come to it. The published
  // interactive packs keep the same counter, hidden the same way, under the same name.
  const progress = menuBack && held.length > 1 ? inventory.length : -1;
  const following = new Map(visible.map((k, at) => [k, at + 1 < visible.length ? visible[at + 1] : null]));
  const entries = chapterNames.map((_, k) => (menuAt.has(k) ? "m" : "s"));
  const stages = {};
  const actions = menu ? { m: held.map((k) => ({ stage: `m${k}` })) } : {};
  const rewind = progress >= 0 ? { action: "backAction", index: 0 } : null;
  // Back to chapter k: onto its card where the menu holds one, onto its stage where it does not.
  const backTo = (k) =>
    k === null || k === undefined
      ? null
      : menuAt.has(k)
        ? { action: "m", index: menuAt.get(k) }
        : { action: `s${k}`, index: 0 };
  const leads = (chapterNext ?? chapterNames.map(() => null)).map((targets, k) => {
    if (targets !== null && targets !== undefined) return targets;
    const next = following.get(k);
    if (next === k + 1) return null;
    return next === null || next === undefined ? [] : [next];
  });
  // The hidden part a chapter's Back button leads to, and the chapter it hangs off.
  const owner = new Map();
  back.forEach((target, k) => {
    if (target !== null && target !== undefined && !owner.has(target)) owner.set(target, k);
  });
  const branches = new Set(
    leads.flatMap((targets) => (targets && targets.length > 1 ? targets : [])),
  );

  chapterNames.forEach((_, k) => {
    if (hidden[k]) {
      const lead = owner.get(k);
      const stage = {
        image: chapterImages[k] ?? null,
        audio: sounds[k],
        ok: lead === undefined ? null : { action: `s${lead}`, index: 0 },
        home: backTo(lead),
        control: { ok: true, home: true, autoplay: false },
      };
      if (changes[k]?.length) stage.items = changes[k].map(operation);
      if (resets[k]) stage.inventoryReset = true;
      stages[`s${k}`] = stage;
      actions[`s${k}`] = [{ stage: `s${k}` }];
      return;
    }
    if (menuAt.has(k)) {
      const card = {
        image: `m${k}.png`,
        audio: cardAudio[k] ?? null,
        ok: { action: `s${k}`, index: 0 },
        home: rewind,
        control: { ok: true, home: true, autoplay: Boolean(runs[k]) && !branches.has(k) },
      };
      if (cardRole) card.role = cardRole;
      stages[`m${k}`] = card;
    }
    const target = back[k];
    // A part the wheel is scrolled onto waits for OK: a player that reaches an
    // autoplaying option takes it without ever showing the wheel. In a story read as a
    // book the wheel holds the cards instead, and those already wait above.
    const wheel = entries[k] === "s" && branches.has(k);
    const stage = {
      image: chapterImages[k] ?? null,
      audio: sounds[k],
      ok: nextMove(k, leads[k], gates[k], chapterNames.length, actions, entries),
      home: target !== null && target !== undefined ? { action: `s${target}`, index: 0 } : rewind ?? backTo(k),
      control: { ok: !plays[k] || wheel, home: true, autoplay: plays[k] && !wheel },
    };
    const ops = (changes[k] ?? []).map(operation);
    if (progress >= 0 && menuAt.has(k)) ops.push({ type: 2, item: progress, number: menuAt.get(k) });
    if (ops.length) stage.items = ops;
    if (resets[k]) stage.inventoryReset = true;
    stages[`s${k}`] = stage;
    actions[`s${k}`] = [{ stage: `s${k}` }];
  });

  // HOME's way back, as the interactive packs write it: the one action every scene names, a
  // silent scene that runs on to the chapter list, and that list gated by the counter each
  // chapter set to its own place in it. The first chapter is left ungated: an action whose every
  // entry fails restarts the story, so the list has to hold something whatever the counter says.
  if (progress >= 0) {
    stages.backStage = {
      image: null,
      audio: null,
      ok: { action: "backChildAction", indexItem: progress },
      home: rewind,
      control: { ok: true, home: false, autoplay: true },
    };
    actions.backAction = [{ stage: "backStage" }];
    actions.backChildAction = held.map((k, at) =>
      at === 0
        ? { stage: `m${k}` }
        : { stage: `m${k}`, conditions: [{ comparator: 4, item: progress, number: at }] },
    );
  }

  // The story opens on its first part: on its card where the menu holds one, and on the part
  // itself where the story's own list starts later, so the parts before it are not left with
  // nothing leading to them.
  const opening = menu && menuAt.has(visible[0]);
  const nodes = {
    startAction: opening
      ? { action: "m", index: menuAt.get(visible[0]) }
      : { action: `s${visible[0]}`, index: 0 },
    stages,
    actions,
  };
  if (inventory.length || progress >= 0) {
    nodes.inventory = inventory.map(inventoryEntry);
    if (progress >= 0) {
      nodes.inventory.push({ name: "progression", initialNumber: 0, maxNumber: 9999, display: 2 });
    }
  }
  return nodes;
}

// A book cut to the sentence level has hundreds of parts; Telmi-Sync shows this
// list, so it stops short rather than filling the story's description.
const LISTED_PARTS = 30;

export function buildMetadata(book, uuid) {
  const shown = book.chapters.slice(0, LISTED_PARTS);
  const details = shown.map((chapter, index) => `- ${chapter.title} (${index + 1}/${book.chapters.length})`);
  if (book.chapters.length > shown.length) details.push(`... ${book.chapters.length - shown.length} more`);
  const credits = [
    ["Author", book.author],
    ["Narrator", book.narrator],
    ["Publisher", book.publisher],
    ["Language", book.language],
  ]
    .filter(([, value]) => value)
    .map(([label, value]) => `${label}: ${value}`);

  return {
    title: book.title,
    uuid,
    ...(book.cardUuid ? { card_uuid: book.cardUuid.toLowerCase() } : {}),
    image: "cover.png",
    category: "",
    version: 0,
    age: 0,
    description: credits.length ? `${credits.join(" - ")}\n${details.join("\n")}` : details.join("\n"),
  };
}

/**
 * Only the parts a card is drawn for get a card slot: a story that lists some of its parts
 * and runs the rest straight through has no card to name.
 */
export function buildNotes(book, menu = true, listed = null) {
  const notes = {};
  book.chapters.forEach((chapter, k) => {
    if (menu && (listed === null || listed[k])) notes[`m${k}`] = { title: `m${k}`, notes: chapter.title };
    notes[`s${k}`] = { title: chapter.title, notes: "" };
  });
  return notes;
}
