// The shape of the page itself: which fields it asks for, and in which order.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));

const html = await readFile(`${ROOT}web/index.html`, "utf8");
const js = await readFile(`${ROOT}web/app.js`, "utf8");
const { UI } = await import("../../web/i18n.js");

/** Where something first appears in the page, as a position in its text. */
function at(needle) {
  const at = html.indexOf(needle);
  assert.ok(at >= 0, `the page has no ${needle}`);
  return at;
}

test("no field of the page is asked for twice", () => {
  const ids = [...html.matchAll(/\bid="([a-z0-9-]+)"/g)].map((match) => match[1]);
  const repeated = ids.filter((id, index) => ids.indexOf(id) !== index);
  assert.deepEqual(repeated, [], `${repeated.join(", ")} appears more than once`);
});

test("the card choices are the language, then the words, then the sound", () => {
  const order = [
    "card-language",
    'data-i18n="cards_text_line"',
    "card-text-title",
    "card-text-chapter",
    "card-text-number",
    "card-text-total",
    'data-i18n="cards_say_line"',
    "card-say-word",
    "card-say-count",
    "card-audio",
    "card-seconds",
  ];
  const places = order.map(at);
  assert.deepEqual(
    places,
    [...places].sort((a, b) => a - b),
    "the card fields are out of order",
  );
});

test("the card's words are asked for under the card they are drawn on, its sound under those", () => {
  assert.ok(at('id="crop-box"') < at('id="cards-words"'), "the words are not asked for under the card preview");
  assert.ok(at('id="cards-words"') < at('id="cards-sound"'), "the sound is not asked for below the words");
  assert.ok(at('id="cards-sound"') < at('class="cut"'), "the card fields are not put before the cut");
});

test("each of the two card boxes is named in every language the page speaks", () => {
  for (const [lang, words] of Object.entries(UI)) {
    for (const key of ["cards_words_title", "cards_sound_title"]) {
      assert.ok(words[key], `${lang} has no ${key}`);
      assert.ok(html.includes(`data-i18n="${key}"`), `the page never shows the ${lang} ${key}`);
    }
  }
});

test("the fields a pack with no pictures has nothing to answer for are put away", () => {
  const rows = [
    ["cover-section", "coverSection"],
    ["cards-words", "cardsWordsCard"],
    ["cards-sound", "cardsSoundCard"],
  ];
  assert.ok(js.includes('const NO_CARDS = ["mp3", "daisy2", "daisy3"];'), "the packs of audio alone are not named");
  for (const [id, name] of rows) {
    assert.ok(html.includes(`id="${id}"`), `the page has no #${id} to put away`);
    assert.ok(
      js.includes(`${name}.hidden = NO_CARDS.includes(format)`),
      `#${id} is not hidden for the packs that carry no pictures`,
    );
  }
});

test("the drawn player is put away for the export that carries no story graph", () => {
  assert.ok(html.includes('id="test"'), "the page has no Test button to put away");
  assert.ok(
    js.includes('const NO_GRAPH = [...NO_CARDS, "merlin"];'),
    "the export with no story graph is not named beside the packs of audio alone",
  );
  assert.ok(
    js.includes("testButton.hidden = NO_GRAPH.includes(format)"),
    "#test stays for a Merlin export, whose story the drawn machine cannot walk",
  );
  assert.ok(
    js.includes("coverSection.hidden = NO_CARDS.includes(format)"),
    "a Merlin export cuts pictures, so its cover stays framed",
  );
});

test("the fields that letter a card are greyed for the player that draws the number alone", () => {
  assert.ok(
    js.includes('const cardsLetter = () => format !== "lunii";'),
    "the page does not ask which player letters its cards at all",
  );
  assert.ok(
    js.includes("for (const row of [cardsTextRow, cardsPlaceRow]) row.classList.toggle(\"off\", greyed)"),
    "the two lines that letter a card are not greyed with their boxes",
  );
  assert.ok(
    js.includes("cardTextBoxes.total.disabled = !cards.number || !cardsLetter()"),
    "a card that draws no words has no total to draw",
  );
  assert.ok(
    js.includes("cardTitleAtSelect.disabled = !named;"),
    "a card that letters no title has no title to place",
  );
  assert.ok(
    js.includes("cardTitleBigBox.disabled = !named;"),
    "nor a title to make bigger",
  );
  assert.ok(html.includes('id="card-title-big"'), "the page has no tick for the name's size");
});

test("the extract length is put away for the pack that plays no extract", () => {
  assert.ok(html.includes('id="card-seconds-line"'), "the page has no line of its own to put away");
  assert.ok(
    js.includes('cardSecondsLine.hidden = cards.audio !== "snippet" || NO_CARDS.includes(format)'),
    "a card that says a title or a number, and a pack of audio alone, have no opening to be asked the length of",
  );
});

test("the page asks for the extract length in the window's own words", async () => {
  const words = await readFile(`${ROOT}web/i18n.js`, "utf8");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  for (const key of ["card_extract_first", "card_extract_of"]) {
    const page = [...words.matchAll(new RegExp(`^\\s*${key}: "(.*)",$`, "gm"))].map((match) => match[1]);
    const window = [...desktop.matchAll(new RegExp(`"${key}": "(.*)",`, "g"))].map((match) => match[1]);
    assert.equal(page.length, 10, `the page names ${key} in every language`);
    assert.deepEqual(page, window, `the page asks for ${key} another way than the window does`);
  }
});

test("the page opens the extract length where the window opens it", async () => {
  const { CARD_SNIPPET_SECONDS } = await import("../../web/convert.js");
  const box = html.match(/id="card-seconds"[^>]*\bvalue="([^"]+)"/);
  assert.ok(box, "the box has no length written in it");
  assert.equal(Number(box[1]), CARD_SNIPPET_SECONDS, "the box does not start at the default length");
  assert.equal(box[1], CARD_SNIPPET_SECONDS.toFixed(2), "the box writes the length with two decimals");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/settings.py`, "utf8");
  const saved = desktop.match(/"card_seconds": ([0-9.]+)/);
  assert.ok(saved, "the window has no default length");
  assert.equal(Number(saved[1]), CARD_SNIPPET_SECONDS, "the window and the page start at different lengths");
});

test("the page reads a pack's language by the window's own rule", async () => {
  const page = await readFile(`${ROOT}web/i18n.js`, "utf8");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  assert.ok(
    page.includes("best[0] >= 3 && best[0] - runnerUp[0] >= 2"),
    "the page calls a pack a language only when one language wins its words clearly",
  );
  assert.ok(
    desktop.includes("best[0] >= 3 and best[0] - runner_up[0] >= 2"),
    "so does the window",
  );
});

test("the cover link is fetched from its own box", () => {
  assert.equal(html.includes('id="cover-use"'), false, "the box has no separate button any more");
  assert.ok(at('id="cover-url"') < at('id="cover-clear"'), "the box comes before the clear button");
});

test("the manual search stands before the two fields it searches with", () => {
  assert.ok(at('id="cover-search-app"') < at('id="cover-author"'));
  assert.ok(at('id="cover-search-app"') < at('id="cover-title"'));
});

test("the card audio has a button to hear one card beside it", () => {
  const audio = at('id="card-audio"');
  const button = at('id="card-audio-test"');
  const seconds = at('id="card-seconds"');
  assert.ok(audio < button && button < seconds, "the card test is not beside the card audio box");
  assert.ok(
    !html.slice(button, seconds).includes("</div>"),
    "how long a card plays its opening is asked on the same line as the card audio",
  );
  assert.ok(
    js.includes('cardTestButton.disabled = cards.audio === "off" || !source'),
    "a silent card, and a pack that was never opened, have no card to hear",
  );
});

test("the page names the machine the story is for as the window names it", async () => {
  const words = await readFile(`${ROOT}web/i18n.js`, "utf8");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  const page = [...words.matchAll(/^\s*format_label: "(.*)",$/gm)].map((match) => match[1]);
  const window = [...desktop.matchAll(/"format_label": "(.*)",/g)].map((match) => match[1]);
  assert.equal(page.length, 10, "the page names the format picker in every language");
  assert.deepEqual(page, window, "the page names the format picker another way than the window does");
});

test("the page asks for the player first, and for its archive only when it has two", async () => {
  const players = [...html.matchAll(/name="machine" value="([a-z0-9]+)"/g)].map((match) => match[1]);
  assert.equal(html.includes('name="format"'), false, "an archive is no longer asked for as if it were a player");
  const cli = await readFile(`${ROOT}src/daisy2telmi/cli.py`, "utf8");
  const listed = cli.match(/^MACHINES = \(([^)]*)\)/m)[1];
  const window = [...listed.matchAll(/"[a-z0-9]+"/g)].map((one) => one[0].replaceAll('"', ""));
  assert.deepEqual(players, window, "the page asks for other players than the window does");
  assert.ok(at('id="archive-picker"') > at('name="machine"'), "the archive box stands after the players");
  assert.ok(
    html.includes('id="archive-picker" hidden'),
    "the box is put away until a player that writes two archives is picked",
  );
});

test("the header's name is the release page its version came from", async () => {
  const link = html.match(/<a class="home" href="([^"]+)"\s*>([\s\S]*?)<\/a\s*>/);
  assert.ok(link, "the header's name is not a link");
  assert.equal(link[1], "https://github.com/berthy456/daisy-convertor/releases/latest");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  const name = [...desktop.matchAll(/"app_title": "(.*)",/g)].map((match) => match[1]);
  assert.equal(name.length, 10, "the window names the app in every language");
  assert.ok(link[2].includes(name[0]), "the name is what is linked");
  assert.ok(link[2].includes('class="mark"'), "so is the mark beside it");
  assert.ok(at('<span class="version">') > link.index + link[0].length, "the version stands beside the link, not inside it");

  const css = await readFile(`${ROOT}web/style.css`, "utf8");
  assert.ok(css.includes("header h1 a {"), "the link is not styled as part of the header");
  assert.ok(css.includes("color: inherit"), "it is not dyed the usual link colour");
  assert.ok(css.includes("header h1 a:hover"), "nothing says it can be followed");
});

test("every name the page takes from its own modules is asked for by name", async () => {
  const imports = new Map();
  for (const match of js.matchAll(/import\s+\{([^}]*)\}\s+from\s+"(\.\/[a-z0-9.]+\.js)"/g)) {
    const names = match[1].split(",").map((one) => one.trim().split(/\s+as\s+/)[0]).filter(Boolean);
    imports.set(match[2], new Set(names));
  }
  const asked = new Set([...imports.values()].flatMap((names) => [...names]));
  const itsOwn = new Set(
    [...js.matchAll(/^(?:async )?function ([\w$]+)|^(?:const|let|var) ([\w$]+) =/gm)].flatMap((m) => m.slice(1).filter(Boolean)),
  );
  for (const [file, taken] of imports) {
    const source = await readFile(`${ROOT}web/${file.slice(2)}`, "utf8");
    const exports = [...source.matchAll(/^export (?:async )?(?:function|const|let|class) ([\w$]+)/gm)].map((m) => m[1]);
    for (const name of exports) {
      if (taken.has(name) || asked.has(name) || itsOwn.has(name)) continue;
      assert.equal(
        js.match(new RegExp(`(?<![.\\w$])${name}\\s*\\(`, "u")),
        null,
        `${name} is called by the page but never imported from ${file}`,
      );
    }
  }
});

test("the opening text names the packs the page reads, and not the epub it reads badly", () => {
  const opening = `${UI.en.tagline} ${UI.en.drop_title} ${UI.en.drop_hint}`.toLowerCase();
  assert.ok(!opening.includes("epub"), "an epub is accepted, but the page is not good at reading one");
  assert.ok(opening.includes("daisy"), "a DAISY audiobook pack is what the page is for");
  assert.ok(opening.includes("telmi"), "a story pack this converter wrote is read back in");
});

test("the card players are offered the sending, and the page says which browsers can do it", () => {
  assert.ok(
    js.includes('const SEND_NAME = { lunii: "send-lunii", flam: "send-flam", merlin: "send-merlin" };'),
    "no name sends onto a card",
  );
  assert.ok(
    js.includes('const SEND_ARCHIVE = { "send-lunii": "lunii-pk", "send-flam": "flam-pk", "send-merlin": "merlin" };'),
    "a sending builds the card's own archive, not one of its own",
  );
  for (const key of [
    "fmt_send_flam",
    "fmt_send_lunii",
    "fmt_send_merlin",
    "card_note",
    "log_card_no_browser",
    "log_card_cancelled",
    "log_card_written",
  ]) {
    for (const language of Object.keys(UI)) assert.ok(UI[language][key], `${language} has no ${key}`);
  }
  assert.ok(at('id="card-note"') > at('id="archive-picker"'), "the warning stands under the player line");
  assert.ok(html.includes('id="card-note" class="muted" data-i18n="card_note" hidden'), "it is put away until it is true");
  assert.ok(js.includes("cardNote.hidden = !sendTo || canWriteCard();"), "it shows only for a card asked for in a browser that cannot open one");
  assert.ok(js.includes('saveButton.dataset.i18n = sendTo ? `fmt_send_${sendTo}` : "save";'), "the button takes the sending's name");
  assert.ok(js.includes("const card = sendTo ? await pickCard() : null;"), "the card is asked for on the click, before anything is built");
  assert.ok(
    js.includes("installFlam(pack, card)") && js.includes("installLunii(pack, card)") && js.includes("installMerlin(pack, card)"),
    "the page writes the card itself",
  );
  assert.ok(js.includes("const target = sendTo ? undefined : await saveTarget();"), "testing a story meant for a card asks for no file");
});

test("the stories a card holds are read, saved back and sent onto it from one panel", () => {
  const order = [
    "stories-read",
    "stories-all-row",
    "stories-save",
    "stories-pack",
    "stories-note",
    "stories-drop",
    "stories-head",
    "stories-list",
    "names-update",
    "names-count",
  ];
  const places = order.map(at);
  assert.deepEqual(places, [...places].sort((a, b) => a - b), "the story panel's fields are out of order");
  for (const [id, name] of [
    ["stories-read", "storiesRead"],
    ["stories-all", "storiesAll"],
    ["stories-save", "storiesSave"],
    ["stories-pack", "storiesPack"],
    ["stories-drop", "storiesDrop"],
    ["stories-head", "storiesHead"],
    ["stories-list", "storiesList"],
    ["names-update", "namesUpdate"],
    ["names-count", "namesCount"],
  ]) {
    assert.ok(js.includes(`const ${name} = document.getElementById("${id}")`), `#${id} is not held by the page`);
  }
  assert.ok(js.includes("startStories();"), "the story panel is never started");
  assert.ok(
    js.includes("flamStories(card.root, named, listed)") && js.includes("luniiStories(card.root, named, listed)"),
    "the card's stories are never read",
  );
  assert.ok(
    js.includes("saveFlamStory(card.root, story.uuid, async (unpacked)") &&
      js.includes("rewriteFlamStory(unpacked, { runtime: await runtimeFiles(), silentMp3, cardLabel: label })") &&
        js.includes('text(cardLanguage(), "card_label"') &&
      js.includes("saveLuniiStory(card.root, story.uuid, story.title)"),
    "no story is saved back off the card",
  );
  assert.ok(html.includes('data-i18n="stories_all"'), "the tick naming the whole list has no word for it");
  assert.ok(
    js.includes('storiesAll.addEventListener("change", tickAllStories)'),
    "the tick naming the whole list answers nothing",
  );
  assert.ok(js.includes("box.checked = storiesAll.checked"), "the tick leaves the list's own ticks alone");
  assert.ok(
    js.includes("installFlam(pack, card.root)") &&
      js.includes("installLunii(pack, card.root)") &&
      js.includes("installMerlin(pack, card.root)"),
    "no pack is sent onto the card",
  );
  assert.ok(at('id="stories-list"') < at('id="names-update"'), "the story lists are not put under the card's own list");
});

test("a Merlin card is sent to, and never read back", async () => {
  const words = await readFile(`${ROOT}web/i18n.js`, "utf8");
  assert.ok(
    js.includes('storiesPack.accept = card !== null && card.machine === "merlin" ? ".zip" : ".pk"'),
    "the picker asks a Merlin card for an archive it cannot read",
  );
  assert.ok(js.includes('lowered.endsWith("-merlin.zip")'), "a Merlin export is not named for the machine it is for");
  assert.ok(js.includes('card.machine === "merlin" ? ".zip" : ".pk"'), "a Merlin card is not asked for a .pk");
  assert.ok(
    js.includes('t(card.machine === "merlin" ? "stories_no_readback" : "stories_empty"'),
    "the panel says nothing about the Merlin card it cannot read",
  );
  assert.equal(
    [...words.matchAll(/stories_no_readback:\s*"([^"]*)"/g)].length,
    10,
    "the page does not say in every language that a Merlin card is not read back",
  );
});

test("the card work says what it is doing and writes a line for every pack it copies", async () => {
  const words = await readFile(`${ROOT}web/i18n.js`, "utf8");
  const desktop = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  for (const key of [
    "stories_saving",
    "stories_saving_one",
    "stories_saved_one",
    "stories_sending",
    "stories_sent_many",
    "stories_drop",
    "stories_delete",
    "stories_delete_ask",
    "stories_deleting",
    "stories_deleting_one",
    "stories_deleted",
  ]) {
    const page = [...words.matchAll(new RegExp(`^\\s*${key}: "(.*)",$`, "gm"))].map((match) => match[1]);
    const window = [...desktop.matchAll(new RegExp(`"${key}": "(.*)",`, "g"))].map((match) => match[1]);
    assert.equal(page.length, 10, `the page names ${key} in every language`);
    assert.deepEqual(page, window, `the page words ${key} another way than the window does`);
  }
  assert.ok(
    js.includes('storiesNote.textContent = t("stories_sending"') && js.includes('t("stories_saving"'),
    "the line under the list never says what the card is doing",
  );
  assert.ok(
    js.includes('log(t("stories_saved_one", { pack: pack.name }))'),
    "a pack copied off the card is never written in the journal",
  );
  assert.ok(
    js.includes("storiesRead.disabled = storiesSave.disabled = storiesPack.disabled = storiesDelete.disabled = busy"),
    "the card's buttons are left usable while the card is at work",
  );
  assert.ok(
    js.includes('t("stories_saved", { n: written') && js.includes('t("stories_sent_many"'),
    "the line under the list forgets the report the card work ended with",
  );
  assert.ok(
    js.includes("failed.push(`${name}: ${error.message ?? error}`)") && js.includes("cardHeld = failed.length ? failed[0]"),
    "one story the card cannot open stops the whole save",
  );
  assert.ok(
    js.includes('storiesNote.textContent = t("stories_rewriting"') &&
      [...words.matchAll(/^\s*stories_rewriting: "(.*)",$/gm)].length === 10,
    "a story the store wrote is rebuilt in silence",
  );
});

test("the story panel takes a story off the card, and asks before it does", () => {
  assert.ok(html.includes('id="stories-delete" type="button" data-i18n="stories_delete"'), "the panel has no delete button");
  assert.ok(js.includes('storiesDelete.addEventListener("click", deleteCardStories)'), "the delete button answers to nothing");
  const deleting = js.slice(js.indexOf("async function deleteCardStories("), js.indexOf("async function sendCardPacks("));
  assert.ok(deleting.includes('globalThis.window.confirm(t("stories_delete_ask"'), "a story is taken off the card without asking");
  assert.ok(deleting.includes("await loadCardStories()"), "the list is not read off the card again after a delete");
  assert.ok(deleting.includes('t("stories_deleted", { n: gone, machine })'), "the delete ends without saying how many went");
  assert.ok(
    js.includes("storiesSave.hidden = storiesDelete.hidden = storiesAllRow.hidden"),
    "the delete button stands before a card has been read",
  );
});

test("a pack dropped on the story panel is sent onto the card", () => {
  assert.ok(html.includes('id="stories-drop" class="drop stories-drop"'), "the panel has no band to drop a pack on");
  assert.ok(html.includes('data-i18n="stories_drop"'), "the band says nothing about what it takes");
  assert.ok(js.includes('storiesDrop.addEventListener("dragover"'), "the band never answers a drag");
  assert.ok(js.includes('storiesDrop.classList.add("over")'), "the band does not show that a pack can be dropped on it");
  assert.ok(js.includes('storiesDrop.addEventListener("drop"'), "a dropped pack is never taken");
  assert.ok(js.includes("[...event.dataTransfer.files]"), "the dropped files are not taken from the drag");
  assert.equal(
    js.match(/if \(files\.length\) sendCardPacks\(files\);/g).length,
    2,
    "the band and the picker do not send a pack the same way",
  );
  assert.ok(js.includes("storiesDrop.hidden = card === null"), "the band stands before any card has been read");
});

test("the column naming where each story came from is in every language the page speaks", () => {
  const keys = [
    "stories_origin",
    "origin_converter",
    "origin_flam",
    "origin_lunii",
    "origin_unofficial",
    "origin_unknown",
  ];
  for (const [language, words] of Object.entries(UI)) {
    for (const key of keys) {
      assert.ok(words[key], `${language} has no ${key}`);
    }
  }
  assert.ok(html.includes('data-i18n="stories_origin"'), "the story list heads no column for it");
  assert.ok(js.includes("origin_${story.origin}"), "the page never names where a story came from");
});

test("the capitals tick stands under the tick that asks for the words, and reaches the build", () => {
  assert.ok(
    at('id="captions-row"') < at('id="captions-upper-row"'),
    "the capitals tick stands above the tick it is a second setting of",
  );
  assert.ok(at('id="captions-upper-row"') < at('id="captions-note"'), "the capitals tick stands below the words it letters");
  assert.ok(html.includes('data-i18n="captions_upper"'), "the tick is never named");
  assert.ok(js.includes('const STORED_CAPTIONS_UPPER = "daisy2telmi.captions_upper"'), "the tick is not kept between visits");
  assert.ok(js.includes("captionsUpperBox.checked = captionsUpper"), "a saved tick is left unticked on the screen");
  assert.ok(
    js.includes("captionsUpperBox.disabled = captionsBox.disabled || !captions"),
    "the tick stays live while no words are being drawn",
  );
  assert.ok(js.includes("captionsUpperRow.hidden = captionsRow.hidden"), "the tick stands on a player that cannot show a sentence");
  assert.ok(js.includes("const captionsUpperOn = () => captionsOn() && captionsUpper"), "the capitals reach the build on their own");
  assert.ok(js.includes("captionsUpper: captionsUpperOn(),"), "the build is never told about the capitals");
  assert.equal(js.match(/captionsUpperOn\(\),/g).length, 2, "a rebuilt pack is not asked for again with the tick");
});

test("the capitals tick is named as the window names it, in every language", async () => {
  const window = await readFile(`${ROOT}src/daisy2telmi/i18n.py`, "utf8");
  const page = Object.values(UI).map((words) => words.captions_upper);
  const asked = [...window.matchAll(/"captions_upper": "(.*)",/g)].map((match) => match[1]);
  assert.equal(page.length, 10, "the page names the tick in every language it speaks");
  assert.deepEqual(page, asked, "the page words the capitals another way than the window does");
});

/** The page's code, with its comments and the words inside its strings taken out. */
function pageCode() {
  let code = "";
  for (let i = 0; i < js.length; ) {
    const pair = js.slice(i, i + 2);
    if (pair === "//") {
      while (i < js.length && js[i] !== "\n") i++;
      continue;
    }
    if (pair === "/*") {
      i = js.indexOf("*/", i) + 2;
      continue;
    }
    const quote = pair[0];
    if (quote === '"' || quote === "'" || quote === "`") {
      i++;
      while (i < js.length) {
        if (js[i] === "\\") {
          i += 2;
          continue;
        }
        if (js[i] === quote) {
          i++;
          break;
        }
        // A template holds code: what its ${ } wraps stays in the scan.
        if (quote === "`" && js.slice(i, i + 2) === "${") {
          let depth = 1;
          i += 2;
          while (i < js.length && depth) {
            if (js[i] === "{") depth++;
            else if (js[i] === "}") depth--;
            if (depth) code += js[i++];
          }
          i++;
          continue;
        }
        i++;
      }
      code += " ";
      continue;
    }
    code += js[i++];
  }
  return code;
}

const GIVEN_BY_THE_BROWSER = new Set(
  `Number String Boolean JSON Math Object Array Set Map WeakMap WeakSet Promise Error TypeError RangeError
   URL URLSearchParams fetch setTimeout clearTimeout queueMicrotask requestAnimationFrame document window
   globalThis localStorage sessionStorage structuredClone encodeURIComponent decodeURIComponent parseInt
   parseFloat navigator performance Date RegExp Blob File FileReader FileSystemFileHandle Image Audio
   AudioContext AbortController crypto atob btoa Intl Symbol Proxy Reflect DOMParser matchMedia CustomEvent
   Event DataView TextEncoder TextDecoder console alert confirm FontFace OffscreenCanvas createImageBitmap
   Response ShowDirectoryPicker Uint8Array ArrayBuffer if for while switch catch return function new typeof
   await of in do else
   async yield this class extends instanceof delete void break continue case try finally throw null true
   false get set static`.split(/\s+/),
);

test("the page calls nothing that stands behind no name of its own", () => {
  const code = pageCode();
  const declared = new Set();
  const list = (names) => {
    for (const one of names.split(",")) {
      const head = one.split("=")[0].replace(/^\.\.\./, "").replace(/[{}\[\]]/g, " ").split(/\s+as\s+/).pop();
      for (const piece of head.split(":")) {
        const name = piece.trim();
        if (/^[A-Za-z_$][\w$]*$/.test(name)) declared.add(name);
      }
    }
  };
  for (const match of code.matchAll(/\bfunction\s+([\w$]+)\s*\(([^)]*)/g)) {
    declared.add(match[1]);
    list(match[2]);
  }
  for (const match of code.matchAll(/\bimport\s*\{([^}]*)\}/g)) list(match[1]);
  for (const match of code.matchAll(/\b(?:const|let|var)\s+([\w$]+)\s*=/g)) declared.add(match[1]);
  for (const match of code.matchAll(/\b(?:const|let|var)\s*[\{[]([^\}\]]*)[\}\]]\s*=/g)) list(match[1]);
  for (const match of code.matchAll(/\(([^()]*)\)\s*=>/g)) list(match[1]);
  for (const match of code.matchAll(/\bcatch\s*\(([^)]*)\)/g)) list(match[1]);
  for (const match of code.matchAll(/\bfor\s+(?:const|let|var)\s+([\w$]+)/g)) declared.add(match[1]);
  const called = [...code.matchAll(/(^|[^.\w$])([A-Za-z_$][\w$]*)\s*\(/g)].map((match) => match[2]);
  const missing = [...new Set(called.filter((name) => !declared.has(name) && !GIVEN_BY_THE_BROWSER.has(name)))];
  assert.deepEqual(missing, [], `the page calls ${missing.join(", ")} with nothing behind the name`);
});

test("the story panel's words are in every language the page speaks", () => {
  const keys = [
    "stories_title",
    "stories_hint",
    "stories_read",
    "stories_save",
    "stories_drop",
    "stories_send",
    "stories_name",
    "stories_uuid",
    "stories_size",
    "story_names_hint",
    "story_names_update",
  ];
  for (const [language, words] of Object.entries(UI)) {
    for (const key of keys) {
      assert.ok(words[key], `${language} has no ${key}`);
      assert.ok(html.includes(`data-i18n="${key}"`), `the page never shows the ${language} ${key}`);
    }
  }
});
