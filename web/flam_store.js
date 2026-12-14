// The story a Flam's own store sold, read back out of the scripts it ships.
// Port of src/daisy2telmi/flam_store.py.

import { dirName, isIgnored, normalizePath } from "./daisy.js";

const TOKEN =
  /\s+|--\[[\s\S]*?\]|--[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|-?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?)|[A-Za-z_][A-Za-z0-9_.]*|[[\]{}().,;:=<>!~+\-*/%#&|^]/y;
const NAME = /^[A-Za-z_][A-Za-z0-9_.]*$/;
const OPEN = new Set(["if", "do", "function", "repeat"]);
const CLOSE = new Set(["end", "until"]);
const ESCAPES = { a: "\x07", b: "\x08", f: "\x0C", n: "\n", r: "\r", t: "\t", v: "\x0B" };
const GRANT = /^state\.(inventory|compendium)\.([A-Za-z0-9_]+)\.saved\.(hidden|locked)$/;
const HOLDING = /^state\.(inventory|compendium)\.([A-Za-z0-9_]+)$/;
// The `setup()` call that names the picture the player draws behind the parts it plays.
const PLAYER_CALL = /setDefaultAudioPlayerCover\(\s*(["'])(?:[^"'\\]|\\.)*?\1/;
// The two ways a test asks for a flag to be absent.
const NEGATING = [
  ["==", "false"],
  ["~=", "true"],
];
const BUILTINS = ["Global.", "table.", "string.", "math.", "state.", "context_menu."];
const BARE_BUILTINS = new Set([
  "require", "print", "ipairs", "pairs", "error", "assert", "tostring", "tonumber", "select",
]);
// A keyword followed by `(` is the story testing something, not calling one of its own screens.
const KEYWORDS = new Set(
  "if then else elseif end for in while do repeat until function local return break and or not nil true false".split(" "),
);

// The player modules the card ships beside the story: they are not the story's own scripts.
export const RUNTIME_SCRIPTS = new Set(
  `audio-player_1_0_0.lua button-theme-default.lua button-theme-interactive.lua button-theme.lua button.lua
   carousel_1_0_0.lua chapterView.lua collection.lua composer.lua detail.lua dialog-interactive.lua dialog.lua
   dialog_1_0_0.lua dice-roll.lua full-screen-image.lua global.lua h-container.lua horizontal-notification.lua
   image-Button.lua image-choice_1_0_0.lua image-panoramic.lua image-stress.lua list-choice-circular.lua
   list-choice_1_0_0.lua list-quiz.lua minimal.lua modal-info_0_9_0.lua notification.lua progressionManager.lua
   thread.lua title-card.lua title-screen.lua v-container.lua v-scroll.lua`
    .split(/\s+/)
    .filter(Boolean),
);

// What each screen of the store's player is in the graph our launcher writes.
const PART = "part";
const CARD = "card";
const CHOICE = "choice";
const FORK = "fork";
const OWN = "own";
const SCREENS = {
  "audio-player": PART,
  "modal-info": PART,
  "horizontal-notification": CARD,
  notification: CARD,
  "list-choice": CHOICE,
  "list-choice-circular": CHOICE,
  "image-choice": CHOICE,
  "list-quiz": CHOICE,
  "title-card": OWN,
  "title-screen": OWN,
  collection: OWN,
  detail: OWN,
};
// The main.lua functions that are the player's own menu, not a screen of the story.
const MENU = new Set(["Start", "EndStory", "LateralBackStory", "DisplayInventory", "DisplayCompendium"]);
// The story's own cover, kept beside its pictures.
const THUMBNAIL = "thumbnail.lif";
// The picture the player draws behind a part when the story never names one of its own.
const PLAYER_COVER = "player_cover.lif";
// The store's own "no picture": a story that names it shows nothing behind its parts.
const EMPTY_PICTURE = "empty.lif";

export class FlamStoreError extends Error {}

/** A value the script writes as a name rather than as text: a function to call, or a field of
 *  `state` the screen reads its wording from. */
class Name {
  constructor(path) {
    this.path = path;
  }
}

const isName = (value) => value instanceof Name;
const isDict = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const quoted = (token) => Boolean(token) && "\"'".includes(token[0]);
const bare = (name) => name.split(".").pop();
const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);
const named = (value) => (isName(value) ? value.path : null);
const order = (table) => (Number.isInteger(table.order) ? table.order : 0);

function tokens(text) {
  const out = [];
  let at = 0;
  while (at < text.length) {
    TOKEN.lastIndex = at;
    const found = TOKEN.exec(text);
    if (found === null) throw new FlamStoreError(`unexpected ${text[at]}`);
    at = found.index + found[0].length;
    const piece = found[0];
    if (piece.trim() && !piece.startsWith("--")) out.push(piece);
  }
  return out;
}

function unquote(token) {
  const body = token.slice(1, -1);
  const out = [];
  let at = 0;
  while (at < body.length) {
    const char = body[at];
    if (char !== "\\") {
      out.push(char);
      at += 1;
      continue;
    }
    at += 1;
    if (at >= body.length) break;
    const mark = body[at];
    at += 1;
    if (Object.hasOwn(ESCAPES, mark) || mark === '"' || mark === "'" || mark === "\\") {
      out.push(ESCAPES[mark] ?? mark);
    } else if (mark === "\n") {
      out.push("\n");
    } else if (mark === "z") {
      while (at < body.length && body[at].trim() === "") at += 1;
    } else if (mark === "x" && at + 2 <= body.length) {
      out.push(String.fromCharCode(parseInt(body.slice(at, at + 2), 16)));
      at += 2;
    } else if (mark >= "0" && mark <= "9") {
      let digits = mark;
      while (at < body.length && digits.length < 3 && body[at] >= "0" && body[at] <= "9") {
        digits += body[at];
        at += 1;
      }
      out.push(String.fromCharCode(Number(digits)));
    } else {
      out.push(mark);
    }
  }
  return out.join("");
}

function number(token) {
  return /^0[xX]/.test(token) ? parseInt(token, 16) : Number(token);
}

/** The index just past the bracket closing the one at `at`. */
function balanced(tokens, at) {
  const opening = tokens[at];
  const closing = { "(": ")", "[": "]", "{": "}" }[opening] ?? opening;
  let depth = 0;
  while (at < tokens.length) {
    if (tokens[at] === opening) depth += 1;
    else if (tokens[at] === closing) {
      depth -= 1;
      if (!depth) return at + 1;
    }
    at += 1;
  }
  throw new FlamStoreError(`the ${opening} opened at ${at} is never closed`);
}

/** One value of a table: text, a number, a flag, another table, or a name the script reads. */
function value(tokens, at) {
  if (at >= tokens.length) return [null, at];
  const piece = tokens[at];
  if (quoted(piece)) return [unquote(piece), at + 1];
  if (piece === "{") return fields(tokens, at);
  if (piece === "(") {
    const [found, next] = value(tokens, at + 1);
    return [found, closing(tokens, next, ")")];
  }
  if (piece === "function") return [null, end(tokens, at)];
  if (piece === "true" || piece === "false" || piece === "nil") {
    return [piece === "true" ? true : piece === "false" ? false : null, at + 1];
  }
  if (/^-?[0-9]/.test(piece)) return [number(piece), at + 1];
  if (NAME.test(piece)) return reached(tokens, at);
  return [null, at + 1];
}

/**
 * One name, with the calls and the fields the script reaches through it.
 *
 * The name itself is what the value stands for: `state.compendium.inv_portes.notification
 * .notif_title` is that field's text, and `Hotel_Fantastique_A.A09` is that function. A call
 * is no value at all, so `Global.sortCollectionTable(state.inventory)` comes back as nothing.
 */
function reached(tokens, at) {
  const piece = tokens[at];
  at += 1;
  let called = false;
  while (at < tokens.length) {
    if (tokens[at] === "(") {
      at = balanced(tokens, at);
      called = true;
      continue;
    }
    if (tokens[at] === "[") {
      at = balanced(tokens, at);
      continue;
    }
    if (tokens[at] === "." && at + 1 < tokens.length && NAME.test(tokens[at + 1])) {
      at += 2;
      continue;
    }
    break;
  }
  return [called ? null : new Name(piece), at];
}

function closing(tokens, at, token) {
  return at < tokens.length && tokens[at] === token ? at + 1 : at;
}

/** The index just past the `end` closing the `function` at `at`. */
function end(tokens, at) {
  let depth = 0;
  while (at < tokens.length) {
    if (OPEN.has(tokens[at])) depth += 1;
    else if (CLOSE.has(tokens[at])) {
      depth -= 1;
      if (!depth) return at + 1;
    }
    at += 1;
  }
  return at;
}

/** One table: named fields keyed as spelled, the rest kept in the order they are written. */
function fields(tokens, at) {
  at += 1;
  const held = new Map();
  let position = 0;
  while (at < tokens.length && tokens[at] !== "}") {
    const piece = tokens[at];
    if (piece === "," || piece === ";") {
      at += 1;
      continue;
    }
    let key;
    if (piece === "[") {
      [key, at] = value(tokens, at + 1);
      at = closing(tokens, at, "]");
      at = closing(tokens, at, "=");
    } else if (NAME.test(piece) && at + 1 < tokens.length && tokens[at + 1] === "=") {
      key = piece;
      at += 2;
    } else {
      position += 1;
      key = position;
    }
    const [item, next] = joined(tokens, at);
    held.set(key, item);
    at = next;
  }
  if (position && held.size === position) {
    const run = [];
    for (let step = 1; step <= position; step += 1) {
      if (!held.has(step)) return [object(held), at + 1];
      run.push(held.get(step));
    }
    return [run, at + 1];
  }
  return [object(held), at + 1];
}

function object(held) {
  const out = {};
  for (const [key, item] of held) out[key] = item;
  return out;
}

/** One value, and the ones `..` joins onto it: the scripts write a sentence in pieces. */
function joined(tokens, at) {
  const first = value(tokens, at);
  const parts = [first[0]];
  let next = first[1];
  while (next < tokens.length && tokens[next] === "." && next + 1 < tokens.length && tokens[next + 1] === ".") {
    next += 2;
    const piece = value(tokens, next);
    parts.push(piece[0]);
    next = piece[1];
  }
  if (parts.length === 1) return [parts[0], next];
  if (parts.every((part) => typeof part === "string")) return [parts.join(""), next];
  const names = parts.filter(isName);
  return [names.length === 1 ? names[0] : null, next];
}

/** Every `function <name> ... end`, with the tokens of its body. */
function functions(tokens) {
  const out = [];
  let at = 0;
  while (at < tokens.length) {
    if (tokens[at] !== "function") {
      at += 1;
      continue;
    }
    const name = at + 1 < tokens.length ? tokens[at + 1] : "";
    at += 2;
    let depth = 1;
    const body = [];
    while (at < tokens.length && depth) {
      const piece = tokens[at];
      if (OPEN.has(piece)) depth += 1;
      else if (CLOSE.has(piece)) {
        depth -= 1;
        if (!depth) {
          at += 1;
          break;
        }
      }
      body.push(piece);
      at += 1;
    }
    if (NAME.test(name)) out.push([name, body]);
  }
  return out;
}

/** The one table a call like `setProgression({...})` is handed. */
function argument(tokens, at) {
  at += 1;
  if (at >= tokens.length || tokens[at] !== "(") return null;
  return value(tokens, at + 1)[0];
}

/** `Global.load_module("<module>", "<version>").create({...})`, and the table it is handed. */
function create(tokens, at) {
  at += 1;
  if (at >= tokens.length || tokens[at] !== "(") return null;
  at += 1;
  const module = quoted(tokens[at]) ? unquote(tokens[at]) : "";
  at = balanced(tokens, at - 1);
  const shown = tokens.slice(at, at + 2);
  if (shown.length !== 2 || shown[0] !== "." || (shown[1] !== "create" && shown[1] !== "display")) return null;
  at += 2;
  if (at < tokens.length && tokens[at] === "(") at += 1;
  const [args, next] = value(tokens, at);
  return [module, args, next];
}

/**
 * The item flags one `if` tests, and the index just past the `then` closing its condition.
 *
 * Only the flags our graph has room for come across: `saved.locked` and `saved.hidden` are the
 * two ways the store marks an item not yet won, and the per-chapter `*_played` marks its player
 * keeps beside them are left out. A condition joined by `or` tests several things at once, so
 * none of it is carried.
 */
function tests(body, at) {
  const found = [];
  let joined = false;
  let depth = 0;
  let negated = false;
  while (at < body.length) {
    const piece = body[at];
    if (piece === "then" && !depth) return [joined ? [] : found, at + 1];
    if (OPEN.has(piece)) depth += 1;
    else if (CLOSE.has(piece)) depth -= 1;
    else if (piece === "or") joined = true;
    else if (piece === "not") negated = true;
    else if (NAME.test(piece) && piece.startsWith("state.")) {
      const held = GRANT.exec(piece);
      if (held) {
        const compared = NEGATING.some(([sign, word]) => body[at + 1] === sign && body[at + 2] === word);
        found.push([held[2], negated || compared]);
      }
      negated = false;
    }
    at += 1;
  }
  return [[], at];
}

/**
 * The flags one call of the story's scripts sits behind, read the way that arm tests them.
 *
 * The `else` arm of a test runs when the test fails. Negating a whole conjunction is not
 * negating each of its flags, so an `else` arm sitting behind more than one is left ungated —
 * and so is the last arm of an `if`/`elseif` chain, whose `else` runs whenever none of the
 * chain's tests held, not only when the last one fails. Leaving it ungated keeps the chain's
 * fallback reachable, which matters: a player given entries that all fail starts the story over.
 */
function arm(arms) {
  if (!arms.length) return [];
  const [flags, negated, branches] = arms[arms.length - 1];
  if (negated && (flags.length !== 1 || branches > 1)) return [];
  return flags.map(([item, flag]) => [item, flag !== negated]);
}

/**
 * The test two ways of reaching one part add up to.
 *
 * A test only one of the two carries is not a condition on that part at all: the other way
 * reaches it whatever the item's count is. Two tests that split one item — one waiting for it to
 * be missing, the other for it to be there — cover every count between them, so the part is
 * reachable either way. Both cases are left ungated rather than written unreachable: a player
 * handed entries that all fail starts the story over.
 */
export function looserGate(first, second) {
  if (!first.length || !second.length) return [];
  const left = new Map(first.map((row) => [row.item, [row.comparator, row.number]]));
  const right = new Map(second.map((row) => [row.item, [row.comparator, row.number]]));
  for (const [item, held] of left) {
    if (!right.has(item)) continue;
    const other = right.get(item);
    if (held[0] !== other[0] || held[1] !== other[1]) return [];
  }
  return first;
}

/** What one function of the story's scripts shows, and where its buttons go. */
function screen(name, script, body, scripts) {
  const found = { name, script, module: "", args: {}, chapter: null, grants: [], calls: [], guards: [], branch: "", jump: "" };
  const arms = [];
  let at = 0;
  while (at < body.length) {
    const piece = body[at];
    if (piece === "if") {
      const [flags, next] = tests(body, at + 1);
      arms.push([flags, false, 1]);
      at = next;
      continue;
    } else if (piece === "elseif") {
      const [flags, next] = tests(body, at + 1);
      arms.splice(arms.length - 1, 1, [flags, false, arms.length ? arms[arms.length - 1][2] + 1 : 1]);
      at = next;
      continue;
    } else if (piece === "else") {
      if (arms.length) {
        const [flags, , branches] = arms[arms.length - 1];
        arms[arms.length - 1] = [flags, true, branches];
      }
    } else if (CLOSE.has(piece)) {
      if (arms.length) arms.pop();
    } else if (OPEN.has(piece)) {
      arms.push([[], false, 1]);
    } else if (piece.endsWith(".load_module") || piece === "load_module") {
      const made = create(body, at);
      if (made !== null) {
        const [module, args, next] = made;
        found.module = module;
        if (isDict(args)) found.args = args;
        at = next;
        continue;
      }
    } else if (piece.endsWith(".setProgression")) {
      const table = argument(body, at);
      if (isDict(table) && isDict(table.chapterData)) found.chapter = table.chapterData;
    } else if (piece.endsWith(".loadBranch")) {
      const given = argument(body, at);
      if (typeof given === "string") found.branch = given;
    } else if (piece === "Global.current_branch" && at + 1 < body.length && body[at + 1] === "[") {
      const given = at + 2 < body.length ? body[at + 2] : "";
      if (quoted(given)) found.jump = unquote(given);
    } else if (NAME.test(piece) && piece.startsWith("state.")) {
      const held = HOLDING.exec(piece);
      const following = at + 1 < body.length ? body[at + 1] : "";
      if (held && following === "=" && body[at + 2] === "{") {
        const [table, next] = fields(body, at + 2);
        if (isDict(table)) {
          const where = held[1] === "inventory" ? scripts.inventory : scripts.compendium;
          where.set(held[2], table);
        }
        at = next;
        continue;
      }
      const grant = GRANT.exec(piece);
      if (grant && following === "=" && body[at + 2] === "false") found.grants.push(grant[2]);
    } else if (
      NAME.test(piece) &&
      body[at + 1] === "(" &&
      body[at - 1] !== "." &&
      !BUILTINS.some((prefix) => piece.startsWith(prefix)) &&
      !BARE_BUILTINS.has(piece) &&
      !KEYWORDS.has(piece) &&
      bare(piece) !== bare(name)
    ) {
      found.calls.push(piece);
      found.guards.push(arm(arms));
    }
    at += 1;
  }
  if (found.module === "title-card") scripts.title = found.args;
  return found;
}

/** The scripts in the story's own `script/` folder, which are not the player's modules. */
export function storyScripts(entries, root = "") {
  const folder = root ? `${root}/script` : "script";
  const main = root ? `${root}/main.lua` : "main.lua";
  const branch = [];
  for (const entry of entries) {
    if (isIgnored(entry.name)) continue;
    const name = normalizePath(entry.name);
    const base = name.split("/").pop();
    if (!base.toLowerCase().endsWith(".lua")) continue;
    if (dirName(name) !== folder) continue;
    // Spelled as the store spells them: `chapterView.lua`, `image-Button.lua` and
    // `progressionManager.lua` carry capitals, so comparing one side lowercased let them into the story.
    if (RUNTIME_SCRIPTS.has(base)) continue;
    branch.push({ name, base, entry });
  }
  branch.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  const found = [];
  const opening = entries.find((item) => normalizePath(item.name) === main);
  if (opening) found.push({ stem: "main", source: decode(opening, base(main)) });
  for (const item of branch) found.push({ stem: item.base.replace(/\.lua$/iu, ""), source: decode(item.entry, item.base) });
  return found;
}

function decode(entry, name) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(entry.data);
  } catch (error) {
    throw new FlamStoreError(`could not read ${name}: ${error.message ?? error}`);
  }
}

const base = (path) => path.split("/").pop();

/** Every script the story ships: its own, apart from the player modules it calls. */
function read(scripts, files) {
  for (const { stem, source } of files) {
    if (scripts.player === null) scripts.player = playerCover(source);
    for (const [name, body] of functions(tokens(source))) {
      scripts.screens.set(name, screen(name, stem, body, scripts));
    }
  }
  return scripts;
}

/**
 * The picture the story's `setup()` puts behind every part it plays.
 *
 * The store's `audio-player` draws `Global.apDefaultCover` unless the screen it is showing names
 * a picture of its own, and a story sets that default once, in its `setup()`. It is the scene the
 * player shows *through* a chapter, which is not the picture the card's list shows the story
 * under, nor the small key its chapter book draws for a chapter. A story that names none gets the
 * player's own default; one that names the store's blank picture shows nothing.
 */
function playerCover(source) {
  const found = PLAYER_CALL.exec(source);
  const name = found ? unquote(found[0].slice(found[0].indexOf("(") + 1).trim()) : PLAYER_COVER;
  return name.toLowerCase() === EMPTY_PICTURE ? "" : name;
}

/** Which part of the graph one screen of the store's player becomes. */
function kind(screen) {
  if (screen.module) {
    if (Object.hasOwn(SCREENS, screen.module)) return SCREENS[screen.module];
    return typeof screen.args.audio_path === "string" ? PART : CARD;
  }
  if (screen.calls.length || screen.jump) return FORK;
  return OWN;
}

/**
 * The function the story opens on: the chapter the store numbered first.
 *
 * A story whose screens carry no chapter numbering at all opens on the first one of them
 * that plays a part of its own.
 */
function entry(scripts) {
  const chapters = [];
  for (const [name, screen] of scripts.screens) {
    if (isDict(screen.chapter) && Number.isInteger(screen.chapter.order)) chapters.push([screen.chapter.order, name]);
  }
  if (chapters.length) {
    return chapters.reduce((a, b) => (b[0] < a[0] || (b[0] === a[0] && b[1] < a[1]) ? b : a))[1];
  }
  for (const screen of scripts.screens.values()) {
    if (isDict(screen.chapter)) return screen.name;
  }
  for (const screen of scripts.screens.values()) {
    if (kind(screen) === PART) return screen.name;
  }
  return null;
}

/** The story's screens, written as the graph our launcher reads. */
class Graph {
  constructor(scripts) {
    this.screens = scripts.screens;
    this.jumps = new Map();
    for (const screen of scripts.screens.values()) {
      if (screen.jump) this.jumps.set(screen.name, this.branchTarget(screen));
    }
    this.tables = new Map([
      ["inventory", scripts.inventory],
      ["compendium", scripts.compendium],
    ]);
    // The store keeps its malle and its souvenirs in two lists; our player has one collection.
    this.rows = new Map();
    for (const table of [scripts.inventory, scripts.compendium]) {
      for (const [key, row] of [...table].sort(
        (a, b) => order(a[1]) - order(b[1]) || (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0),
      )) {
        if (!this.rows.has(key)) this.rows.set(key, row);
      }
    }
    this.items = [...this.rows.keys()];
    this.at = new Map(this.items.map((key, number) => [key, number]));
    this.stages = {};
    this.actions = {};
    this.landed = new Map();
    this.keys = new Map();
    this.grants = new Map();
    this.start = {};
  }

  /** The function `Global.current_branch["<name>"]()` calls, in the branch it just loaded. */
  branchTarget(screen) {
    if (!screen.jump) return null;
    const table = screen.branch.replace(/-/g, "_");
    for (const name of this.screens.keys()) {
      if (name === `${table}.${screen.jump}`) return name;
    }
    for (const name of this.screens.keys()) {
      if (bare(name) === screen.jump && name !== screen.name) return name;
    }
    return null;
  }

  /** Our stage name for one of the story's functions: its own name, kept short. */
  key(name) {
    const known = this.keys.get(name);
    if (known !== undefined) return known;
    const short = bare(name);
    const taken = new Set(this.keys.values());
    const key = !taken.has(short) ? short : `${this.screens.get(name).script}.${short}`;
    this.keys.set(name, key);
    return key;
  }

  /** The story function a button names, following the jumps `main.lua` makes on its way. */
  resolve(name, seen = new Set()) {
    if (!name || MENU.has(name) || seen.has(name)) return null;
    const jumped = this.jumps.get(name);
    if (jumped !== undefined && jumped !== null) return this.resolve(jumped, new Set([...seen, name]));
    return this.screens.has(name) ? name : null;
  }

  move(name, branch = false) {
    const landed = this.ensure(name, branch);
    return landed ? { action: landed, index: 0 } : null;
  }

  /**
   * The wording a screen reads out of the story's own collections.
   *
   * A souvenir announcement writes none of its own: its heading, its line, its sound and its
   * picture are the `notification` fields the inventory script fills for that souvenir.
   */
  word(value) {
    if (typeof value === "string") return text(value);
    if (!isName(value)) return null;
    const parts = value.path.split(".");
    let found = parts[0] === "state" && parts.length > 2 ? this.tables.get(parts[1]) : undefined;
    for (const step of parts.slice(2)) {
      if (found instanceof Map) found = found.get(step);
      else if (isDict(found)) found = found[step];
      else return null;
    }
    return text(found);
  }

  /**
   * The key a move lands on to show this function, writing the screens it needs first.
   *
   * `branch` marks a move the player picks: one entry of a choice list, or one arm of a
   * `Condition_*` fork. The part a picked move runs on to waits for OK, the way a Telmi story
   * stops on the scene its own choice leads to; a move the story walks on its own runs on.
   */
  ensure(name, branch = false) {
    const resolved = this.resolve(name);
    if (resolved === null) return null;
    if (this.landed.has(resolved)) {
      if (branch) this.wait(resolved);
      return this.landed.get(resolved);
    }
    const screen = this.screens.get(resolved);
    const what = kind(screen);
    if (what === OWN) {
      this.landed.set(resolved, null);
      return null;
    }
    const key = this.key(resolved);
    const card = screen.chapter && what !== FORK ? `${key}_c` : null;
    this.landed.set(resolved, card ?? key);
    if (what === FORK) {
      this.actions[key] = this.targets(screen).map(([target, gate]) => ({
        stage: target,
        ...(gate.length ? { conditions: gate } : {}),
      }));
      return this.landed.get(resolved);
    }
    const stage = { ctrl: { ok: true, home: true, autoplay: what !== CARD && !branch } };
    let title = this.word(screen.args.song_name) ?? this.word(screen.args.title);
    if (what === CARD) title = this.word(screen.args.upText) ?? title;
    if (title) stage.text = title;
    const sound =
      this.word(screen.args.audio_path) ??
      this.word(screen.args.audio) ??
      this.word(screen.args.title_audio);
    if (sound) stage.audio = sound;
    const picture =
      this.word(screen.args.image) ??
      this.word(screen.args.image_path) ??
      this.word(screen.args.title_image);
    if (picture) stage.image = picture;
    if (what === CHOICE) {
      const options = this.options(key, screen);
      if (options.length) {
        this.actions[`${key}_ch`] = options.map((option) => ({ stage: option }));
        stage.ok = { action: `${key}_ch`, index: 0 };
      } else {
        stage.ok = this.move(this.callback(screen));
      }
    } else {
      stage.ok = this.move(this.callback(screen));
    }
    // A notification the player sees something on is a beat of the story, and keeps a Back of
    // its own like every other part. One that shows nothing is only a step on the way to the
    // next screen, and the rebuilt story has no stage of its own for it.
    if (what !== CARD || title || sound || picture) stage.home = this.start;
    // The place the store's own chapter book holds this chapter: its view walks the numbers
    // 1..n and takes the chapter carrying each, not the order its story reaches them in.
    if (Number.isInteger(screen.chapter?.order)) stage.order = screen.chapter.order;
    this.stages[key] = stage;
    this.actions[key] = [{ stage: key }];
    if (card) {
      const chapter = screen.chapter ?? {};
      this.stages[card] = {
        text: text(chapter.label) ?? stage.text ?? "",
        audio: text(chapter.audio),
        image: text(chapter.img),
        ok: { action: key, index: 0 },
        home: null,
        ctrl: { ok: true, home: true, autoplay: true },
        role: "chapter",
      };
      this.actions[card] = [{ stage: card }];
    }
    this.grant(resolved, key, what);
    return this.landed.get(resolved);
  }

  /** Stop the part a picked move runs on to, whichever move wrote it first. */
  wait(name) {
    const stage = this.stages[this.key(name)];
    if (stage) stage.ctrl.autoplay = false;
  }

  /** The function the screen's own button calls, under whichever name that module uses. */
  callback(screen) {
    for (const field of ["callback", "cb", "primary_button_cb"]) {
      const called = named(screen.args[field]);
      if (called) return called;
    }
    return null;
  }

  /**
   * The screens a `Condition_*` function can call, each with the test that reaches it.
   *
   * A test calling another test is written as one action: our graph has no name a second
   * test could be reached by, so the screens the inner one can call stand in the outer's
   * place, each keeping the test it really sits behind.
   */
  targets(screen) {
    return this.lands(screen, new Set(), []);
  }

  lands(screen, seen, outer) {
    const found = [];
    screen.calls.forEach((call, number) => {
      const guard = screen.guards[number] ?? [];
      for (const [landed, gate] of this.callLands(call, new Set([...seen, screen.name]), [...outer, ...guard])) {
        this.reach(found, landed, gate);
      }
    });
    const jumped = this.ensure(this.jumps.get(screen.name), true);
    if (jumped) this.reach(found, jumped, this.conditions(outer));
    return found;
  }

  /**
   * One more screen the story can call, keeping the looser of the two ways to reach it.
   *
   * Two arms calling the same screen are two entries of the same action, which is how the
   * store's player reads them too: it takes the first whose test passes.
   */
  reach(found, landed, gate) {
    for (const entry of found) {
      if (entry[0] !== landed) continue;
      entry[1] = looserGate(entry[1], gate);
      return;
    }
    found.push([landed, gate]);
  }

  callLands(name, seen, guard) {
    const resolved = this.resolve(name, seen);
    if (resolved === null) return [];
    if (!seen.has(resolved) && kind(this.screens.get(resolved)) === FORK) {
      return this.lands(this.screens.get(resolved), new Set([...seen, resolved]), guard);
    }
    const landed = this.ensure(resolved, true);
    return landed ? [[landed, this.conditions(guard)]] : [];
  }

  /**
   * The graph's own test for one arm of a fork, on the item the store's test looks at.
   *
   * `saved.locked` and `saved.hidden` are the store's two ways of saying the item has not
   * been won yet, so the arm that runs while the test holds waits for a count of none; the
   * arm behind `not` waits for the item to be there. A flag naming an item the story's own
   * inventory script never declared is left out, and an arm waiting for one item both to be
   * and not to be there is left ungated rather than written unreachable.
   */
  conditions(guard) {
    const rows = new Map();
    for (const [item, held] of guard) {
      const at = this.at.get(item);
      if (at === undefined) continue;
      const row = held ? { comparator: 4, item: at, number: 1 } : { comparator: 2, item: at, number: 0 };
      const known = rows.get(at);
      if (known !== undefined && (known.comparator !== row.comparator || known.number !== row.number)) return [];
      rows.set(at, row);
    }
    return [...rows.values()];
  }

  /** One stage per entry of a choice list, each introducing the part it leads to. */
  options(key, screen) {
    const raw = screen.args.choices;
    const found = [];
    if (!Array.isArray(raw)) return found;
    raw.forEach((item, position) => {
      if (!isDict(item)) return;
      const option = `${key}_${position}`;
      const stage = { ctrl: { ok: true, home: false, autoplay: false } };
      const label = this.word(item.label);
      if (label) stage.text = label;
      const sound = this.word(item.audio);
      if (sound) stage.audio = sound;
      const picture = this.word(item.img);
      if (picture) stage.image = picture;
      stage.ok = this.move(named(item.cb), true);
      this.stages[option] = stage;
      this.actions[option] = [{ stage: option }];
      found.push(option);
    });
    return found;
  }

  /** The items a screen hands over, written onto the part that plays after them. */
  grant(name, key, what) {
    const screen = this.screens.get(name);
    if (!screen.grants.length) return;
    const operations = screen.grants
      .filter((item) => this.items.includes(item))
      .map((item) => ({ type: 2, item: this.items.indexOf(item), number: 1 }));
    if (!operations.length) return;
    const holder = what !== CARD ? key : this.partOf(key);
    if (holder === null) return;
    const held = this.grants.get(holder) ?? [];
    this.grants.set(holder, [...held, ...operations]);
  }

  /** The part a card runs on to: the first stage behind it that the player can go back from. */
  partOf(key) {
    const seen = new Set([key]);
    for (;;) {
      const stage = this.stages[key] ?? {};
      if (stage.home) return key;
      const move = stage.ok;
      if (!isDict(move)) return null;
      const entries = this.actions[move.action] ?? [];
      const landed = entries.find((item) => isDict(item) && !seen.has(item.stage))?.stage;
      if (landed === undefined || landed === null) return null;
      seen.add(landed);
      key = landed;
    }
  }

  build(entry) {
    const start = this.key(entry);
    this.start = { action: start, index: 0 };
    const landed = this.ensure(entry);
    for (const name of this.screens.keys()) this.ensure(name);
    for (const [key, operations] of this.grants) {
      if (this.stages[key] !== undefined) this.stages[key].items = operations;
    }
    return landed;
  }
}

/** The story's own name, from the first line of the `info` the card holds. */
function infoTitle(entries, root) {
  const found = entries.find((item) => normalizePath(item.name) === (root ? `${root}/info.plain` : "info.plain"));
  if (!found) return "";
  let lines;
  try {
    lines = decode(found, "info.plain").split("\n");
  } catch (error) {
    return "";
  }
  return lines.length ? lines[0].trim() : "";
}

/**
 * The picture the card's own list shows this story under.
 *
 * The store keeps two opening pictures: the one its title screen shows, and the one its story
 * list draws for the story, under `img/`. The list picture is the one a rebuilt pack is
 * recognised by, so it outranks the title screen's.
 */
function cover(entries, root, title) {
  const wanted = root ? `${root}/img/${THUMBNAIL}` : `img/${THUMBNAIL}`;
  if (entries.some((item) => normalizePath(item.name) === wanted)) return THUMBNAIL;
  return text(title.img);
}

/**
 * The story graph the store's own scripts describe, in the shape our launcher reads.
 *
 * `entries` and `root` are the story as it sits on the card or in a backup of it: `main.lua`,
 * the branch scripts under `script/`, its pictures under `img/` and its sounds under `sounds/`.
 */
export function readGraph(entries, root = "") {
  const scripts = { screens: new Map(), inventory: new Map(), compendium: new Map(), title: {}, player: null };
  read(scripts, storyScripts(entries, root));
  const opening = entry(scripts);
  const folder = root.split("/").filter(Boolean).pop() ?? "";
  if (opening === null) throw new FlamStoreError(`${folder} holds no chapter these scripts open on`);
  const graph = new Graph(scripts);
  const start = graph.build(opening);
  if (start === null) throw new FlamStoreError(`${folder} holds no screen the story can begin on`);
  const title = scripts.title;
  return {
    meta: { title: text(title.title) ?? infoTitle(entries, root), subtitle: text(title.subtitle) ?? "" },
    title: { audio: text(title.audio), image: cover(entries, root, title) },
    player: text(scripts.player),
    start: { action: start, index: 0 },
    stages: graph.stages,
    actions: graph.actions,
    inventory: [...graph.rows].map(([key, row]) => ({
      name: text(row.title) ?? key,
      init: 0,
      max: 1,
      image: text(row.img),
    })),
  };
}
