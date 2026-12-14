// A story the Flam's own store sold, read back by the page out of the scripts it ships.
// Each case mirrors the one in tests/test_flam_store.py, against the same small story.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { DRAWS, installCanvasStub } from "./canvas-stub.mjs";

installCanvasStub();

const ROOT = new URL("../..", import.meta.url);

const { encode } = await import("../../web/lif.js");
const { extractBook } = await import("../../web/daisy.js");
const { findStoryCover, findStoryDir } = await import("../../web/story.js");
const { RUNTIME_SCRIPTS, readGraph } = await import("../../web/flam_store.js");
const { buildStoryFiles } = await import("../../web/convert.js");
const { screen } = await import("../../web/cover.js");
const { flamRuntime, rewriteFlamStory } = await import("../../web/flam.js");
const { readZip } = await import("../../web/zip.js");

// The page fetches the story runtime from its own folder; the test answers with the files on disk.
globalThis.fetch = async (url) => {
  try {
    const data = readFileSync(new URL(`web/flam_runtime/${String(url).replace("./flam_runtime/", "")}`, ROOT));
    const buffer = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
    return { ok: true, status: 200, arrayBuffer: async () => buffer, text: async () => Buffer.from(buffer).toString("utf8") };
  } catch {
    return { ok: false, status: 404 };
  }
};

const SILENCE = new Uint8Array(readFileSync(new URL("web/silence.mp3", ROOT)));
const bytes = (text) => new TextEncoder().encode(text);
const text = (entries, name) => new TextDecoder("utf-8").decode(entries.find((entry) => entry.name === name).data);
const withScript = (name, change) =>
  PACK.map((entry) => (entry.name === name ? { ...entry, data: bytes(change(text(PACK, name))) } : entry));

const TITLE = "Le loup et le renard";
const SUBTITLE = "Un conte de la foret";
const ITEM_TITLE = "La clef du moulin";
const SOUVENIR_TITLE = "La meule";
const CHAPTERS = [
  "Autour de la maison",
  "Ou vont le loup et le renard ?",
  "Le pont",
  "Le moulin",
  "Nouvel objet !",
  "Souvenir !",
  "Fin",
];

const MAIN_LUA = `
function IntroCard()
    Global.load_module("title-card", "").display({
        title = "Le loup et le renard",
        subtitle = "Un conte de la foret",
        audio = "title_card.mp3",
        img = "title_card.lif",
        cb = Start
    })
end

function LoadStartFunction()
    Global.loadBranch("Mini-Story")
    Global.current_branch["A01"]()
end

function DisplayInventory(backTarget)
    Global.load_module("collection", "").create({
        title = "La besace du loup",
        items = Global.sortCollectionTable(state.inventory),
        back_cb = Start
    })
end

function setup()
    Global = require("global")
    Global.setDefaultAudioPlayerCover("player_cover.lif", "script/empty.lif", "player_fg.lif")
    Global.progression.create({ totalChapters = 3, backBehavior = Start })
    InitVariables()
    IntroCard()
end

function Start()
    local items = {}
    table.insert(items, {
        label = "Demarrer l'histoire",
        cb = LoadStartFunction,
        img = "start.lif",
        audio = "start.mp3"
    })
    table.insert(items, { label = "La besace du loup", cb = DisplayInventory, img = "besace.lif" })
    Global.load_module("list-choice", "1_0_0").create({ choices = items })
end

function RestartStory()
    LoadStartFunction()
end

function EndStory()
    Start()
end

function InitVariables()
    Global.loadResource("Mini-Inventory").InitVariables()
end
`;

const BRANCH_LUA = `
local Mini_Story = {}

function Mini_Story.A01()
    Global.progression.setProgression({
        currentFunction = "A01",
        ischapter = true,
        chapterData = {
            label = "Autour de la maison",
            order = 1,
            audio = "titre_A01.mp3",
            img = "titre_chapitre.lif",
            cb = "A01"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Autour de la maison",
        audio_path = "A01.mp3",
        callback = Mini_Story.A01_list
    })
end

function Mini_Story.A01_list()
    Global.progression.setProgression({ currentFunction = "A01_list" })
    Global.load_module("list-choice", "1_0_0").create({
        title = "Ou vont le loup et le renard ?",
        title_audio = "A01_list.mp3",
        choices = {
            { label = "Le pont", audio = "A01_list_ch1.mp3", img = "A01_list_ch1.lif", cb = Mini_Story.A02 },
            { label = "Le moulin", audio = "A01_list_ch2.mp3", img = "A01_list_ch2.lif", cb = Mini_Story.A03 }
        }
    })
end

function Mini_Story.A02()
    Global.progression.setProgression({
        currentFunction = "A02",
        ischapter = true,
        chapterData = {
            label = "Le pont",
            order = 2,
            audio = "titre_A02.mp3",
            img = "titre_chapitre.lif",
            cb = "A02"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Le pont",
        audio_path = "A02.mp3",
        callback = Mini_Story.A02_hnotif
    })
end

function Mini_Story.A02_hnotif()
    state.inventory.clef.saved.hidden = false
    Global.load_module("horizontal-notification", "").create({
        upText = "Nouvel objet !",
        title = "La clef du moulin",
        buttonText = "Continuer",
        audio = "ajout_clef.mp3",
        image = "A02_hnotif.lif",
        anim = 1,
        cb = Mini_Story.A03
    })
end

function Mini_Story.A03()
    Global.progression.setProgression({
        currentFunction = "A03",
        ischapter = true,
        chapterData = {
            label = "Le moulin",
            order = 3,
            audio = "titre_A03.mp3",
            img = "titre_chapitre.lif",
            cb = "A03"
        }
    })
    Global.load_module("audio-player", "1_0_0").create({
        song_name = "Le moulin",
        audio_path = "A03.mp3",
        callback = Mini_Story.Condition_A03
    })
end

function Mini_Story.Condition_A03()
    if (state.compendium.meule.notification.A02_played and state.compendium.meule.saved.locked) then
        Mini_Story.Condition_A03_bis()
    else
        Mini_Story.Fin()
    end
end

function Mini_Story.Condition_A03_bis()
    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    else
        Mini_Story.Fin()
    end
end

function Mini_Story.A03_hnotif()
    state.compendium.meule.saved.locked = false
    Global.load_module("horizontal-notification", "").create({
        upText = state.compendium.meule.notification.notif_title,
        title = state.compendium.meule.notification.notif_text,
        buttonText = "Continuer",
        audio = state.compendium.meule.notification.notif_audio,
        image = state.compendium.meule.notification.notif_image,
        anim = 1,
        cb = Mini_Story.Fin
    })
end

function Mini_Story.Fin()
    Global.load_module("modal-info", "0_9_0").create({
        title = "Fin",
        message = "Le loup et le renard rentrent chez eux.",
        audio = "fin.mp3",
        image_path = "fin.lif",
        primary_button_text = "Recommencer",
        primary_button_cb = RestartStory,
        secondary_button_text = "Retour au menu",
        secondary_button_cb = EndStory
    })
end
`;

const INVENTORY_LUA = `
local Mini_Inventory = {}

function Mini_Inventory.InitVariables()
    if (state.inventory == nil) then
        state.inventory = {}

        state.inventory.clef = {
            title = "La clef du moulin",
            description = "Une clef trouvee sous le pont.",
            order = 2,
            audio = "titre_inv_clef.mp3",
            img = "titre_inv_clef.lif",
            saved = {
                hidden = true
            }
        }
    end

    if (state.compendium == nil) then
        state.compendium = {}

        state.compendium.meule = {
            title = "La meule",
            order = 1,
            img = "titre_inv_meule.lif",
            saved = {
                locked = true
            },
            notification = {
                notif_title = "Souvenir !",
                notif_text = "La meule du moulin",
                notif_audio = "ajout_meule.mp3",
                notif_image = "A03_hnotif.lif",
                A02_played = false
            }
        }
    end
end
`;

// Each picture the scripts name, at the size and the flat colour the desktop fixture gives it.
const PICTURES = [
  ["title_card.lif", 116, 120, [38, 66, 92]],
  ["thumbnail.lif", 104, 136, [38, 66, 92]],
  ["titre_chapitre.lif", 60, 65, [214, 176, 66]],
  ["player_cover.lif", 110, 142, [66, 96, 122]],
  ["start.lif", 104, 136, [96, 122, 88]],
  ["besace.lif", 104, 136, [122, 96, 66]],
  ["A01_list_ch1.lif", 104, 136, [72, 108, 142]],
  ["A01_list_ch2.lif", 104, 136, [142, 108, 72]],
  ["A02_hnotif.lif", 110, 142, [188, 154, 62]],
  ["A03_hnotif.lif", 110, 142, [96, 142, 118]],
  ["fin.lif", 110, 142, [148, 74, 74]],
  ["titre_inv_clef.lif", 128, 128, [206, 178, 92]],
  ["titre_inv_meule.lif", 128, 128, [120, 152, 128]],
];

const flat = (width, height, [red, green, blue]) => {
  const pixels = new Uint8Array(width * height * 4);
  for (let at = 0; at < pixels.length; at += 4) {
    pixels[at] = red;
    pixels[at + 1] = green;
    pixels[at + 2] = blue;
    pixels[at + 3] = 255;
  }
  return encode(width, height, pixels);
};

const SOUNDS = [
  "title_card.mp3",
  "start.mp3",
  "titre_A01.mp3",
  "A01.mp3",
  "A01_list.mp3",
  "A01_list_ch1.mp3",
  "A01_list_ch2.mp3",
  "titre_A02.mp3",
  "A02.mp3",
  "ajout_clef.mp3",
  "titre_A03.mp3",
  "A03.mp3",
  "ajout_meule.mp3",
  "fin.mp3",
  "titre_inv_clef.mp3",
];

const PACK = [
  { name: "info.plain", data: bytes(`${TITLE}\n${TITLE}\n123345\n${TITLE}`) },
  { name: "version", data: bytes("1") },
  { name: "main.lua", data: bytes(MAIN_LUA) },
  { name: "script/Mini-Story.lua", data: bytes(BRANCH_LUA) },
  { name: "script/Mini-Inventory.lua", data: bytes(INVENTORY_LUA) },
  ...PICTURES.map(([name, width, height, colour]) => ({ name: `img/${name}`, data: flat(width, height, colour) })),
  // A real MP3, so the Flam build can count its frames.
  ...SOUNDS.map((name) => ({ name: `sounds/${name}`, data: SILENCE })),
];

const graph = () => readGraph(PACK, "");
const stages = () => graph().stages;
const entered = (name) => graph().actions[name].map((entry) => entry.stage);

// The story with `Condition_A03_bis` written as a chain of three tests.
const chain = () =>
  withScript(
    "script/Mini-Story.lua",
    (lua) =>
      lua.replace(
        `    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    else
        Mini_Story.Fin()
    end`,
        `    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    elseif (state.compendium.meule.saved.locked) then
        Mini_Story.A02()
    else
        Mini_Story.Fin()
    end`,
      ),
  );

// The screens, and where they lead.

test("the folder is read as a story the store sold", () => {
  assert.deepEqual(findStoryDir(PACK), { root: "", layout: "flam-store" });
});

test("the story opens on the chapter the store numbered first", () => {
  const story = graph();

  assert.deepEqual(story.start, { action: "A01_c", index: 0 });
  assert.equal(story.stages.A01_c.text, "Autour de la maison");
  assert.equal(story.stages.A01_c.audio, "titre_A01.mp3");
  assert.equal(story.stages.A01_c.image, "titre_chapitre.lif");
});

test("the chapter title the store showed becomes the card that introduces it", () => {
  const story = stages();

  assert.deepEqual(story.A01_c.ok, { action: "A01", index: 0 });
  assert.deepEqual(story.A01_list_0.ok, { action: "A02_c", index: 0 }, "the option leads to the chapter's title card, not past it");
  assert.deepEqual(story.A02_hnotif.ok, { action: "A03_c", index: 0 });
});

test("a wheel of options becomes a question and one card per option", () => {
  const story = stages();

  assert.deepEqual(story.A01_list.ok, { action: "A01_list_ch", index: 0 });
  assert.deepEqual(entered("A01_list_ch"), ["A01_list_0", "A01_list_1"]);
  assert.equal(story.A01_list_0.text, "Le pont");
  assert.equal(story.A01_list_0.audio, "A01_list_ch1.mp3");
  assert.equal(story.A01_list_0.image, "A01_list_ch1.lif");
  assert.equal(story.A01_list_0.ctrl.home, false, "an option is not a place to come back to");
});

test("the picture an image-choice screen names for itself is read", () => {
  const changed = withScript(
    "script/Mini-Story.lua",
    (lua) =>
      lua.replace(
        'Global.load_module("list-choice", "1_0_0").create({\n        title = "Ou vont le loup et le renard ?",',
        'Global.load_module("image-choice", "1_0_0").create({\n        title_image = "A01_panorama.lif",',
      ),
  );

  const story = readGraph(changed, "").stages;

  assert.equal(story.A01_list.image, "A01_panorama.lif");
  assert.ok(!story.A01_list.text, "the screen names no title, only its picture");
});

test("the screen announcing a new item wins it on its own part", () => {
  const story = graph();

  assert.deepEqual(story.stages.A02_hnotif.home, { action: "A01", index: 0 },
    "the announcement is a part the player stands on, not a card the story runs on from");
  assert.deepEqual(story.stages.A02_hnotif.items, [{ type: 2, item: 0, number: 1 }]);
  assert.deepEqual(story.stages.A03_hnotif.items, [{ type: 2, item: 1, number: 1 }],
    "the souvenir the story unlocks is granted the same way as the item");
  assert.ok(!story.stages.A03.items, "and it is not granted a second time on the next part");
  assert.ok(!story.stages.Fin.items);
  assert.deepEqual(story.inventory, [
    { name: ITEM_TITLE, init: 0, max: 1, image: "titre_inv_clef.lif" },
    { name: SOUVENIR_TITLE, init: 0, max: 1, image: "titre_inv_meule.lif" },
  ], "the malle leads the one collection our player has, whatever number each list gave its own entry");
});

test("a screen reading its wording off a souvenir keeps that wording", () => {
  const story = graph().stages;

  assert.equal(story.A03_hnotif.text, "Souvenir !");
  assert.equal(story.A03_hnotif.audio, "ajout_meule.mp3");
  assert.equal(story.A03_hnotif.image, "A03_hnotif.lif");
});

test("a test calling a test is written as one action", () => {
  const story = graph();

  assert.deepEqual(entered("Condition_A03"), ["A03_hnotif", "Fin"]);
  assert.equal(story.stages.Condition_A03_bis, undefined);
  assert.deepEqual(story.stages.A03.ok, { action: "Condition_A03", index: 0 });
});

test("an arm of a test waits for the item that test looks at", () => {
  assert.deepEqual(graph().actions.Condition_A03_bis, [
    { stage: "A03_hnotif", conditions: [{ comparator: 2, item: 0, number: 0 }] },
    { stage: "Fin", conditions: [{ comparator: 4, item: 0, number: 1 }] },
  ]);
});

test("a test inside a test keeps the test around it", () => {
  assert.deepEqual(graph().actions.Condition_A03, [
    {
      stage: "A03_hnotif",
      conditions: [{ comparator: 2, item: 1, number: 0 }, { comparator: 2, item: 0, number: 0 }],
    },
    { stage: "Fin" },
  ], "the screen every arm of the two tests reaches is not gated at all");
});

test("the arm after a chain of tests is the way through when none of them hold", () => {
  const story = readGraph(chain(), "").actions;

  assert.deepEqual(story.Condition_A03_bis, [
    { stage: "A03_hnotif", conditions: [{ comparator: 2, item: 0, number: 0 }] },
    { stage: "A02_c", conditions: [{ comparator: 2, item: 1, number: 0 }] },
    { stage: "Fin" },
  ]);
});

test("the part a choice leads to waits for OK", () => {
  const story = graph();

  assert.ok(story.stages.A01.ctrl.autoplay, "the story walks its own opening on");
  assert.ok(story.stages.A01_list.ctrl.autoplay, "the question runs on to the wheel it shows");
  assert.equal(story.stages.A02.ctrl.autoplay, false, "the chapter the first option leads to stops on its first part");
  assert.equal(story.stages.A03.ctrl.autoplay, false, "and so does the chapter the second option leads to");
  assert.equal(story.stages.Fin.ctrl.autoplay, false, "a part one arm of a test leads to waits too");
});

test("the closing modal sends the player back to the first chapter", () => {
  const story = graph();

  assert.deepEqual(story.stages.Fin.ok, { action: "RestartStory", index: 0 });
  assert.deepEqual(entered("RestartStory"), ["A01_c"]);
  assert.deepEqual(story.stages.Fin.home, { action: "A01", index: 0 });
});

test("the player's own menu is not part of the story", () => {
  const story = graph();

  for (const name of ["Start", "DisplayInventory", "EndStory", "IntroCard", "setup"]) {
    assert.equal(story.stages[name], undefined);
  }
  assert.deepEqual(story.title, { audio: "title_card.mp3", image: "thumbnail.lif" });
  assert.deepEqual(story.meta, { title: TITLE, subtitle: SUBTITLE });
});

test("scripts that open on no chapter are refused", () => {
  const empty = [
    { name: "info.plain", data: bytes("Rien\n") },
    { name: "version", data: bytes("1") },
    { name: "main.lua", data: bytes("function setup() Global.init() end\n") },
  ];

  assert.throws(() => readGraph(empty, ""), /holds no chapter these scripts open on/);
});

test("a script the card's keys never opened is refused by name", () => {
  const ciphered = withScript("main.lua", () => "x").map((entry) =>
    entry.name === "main.lua" ? { ...entry, data: new Uint8Array([0xd0, 0xff, 0xfe, 0x80]) } : entry,
  );

  assert.throws(() => readGraph(ciphered, ""), /could not read main\.lua/);
});

// The story the graph describes.

test("the store's own folder is read as a story", () => {
  const book = extractBook(PACK);

  assert.equal(book.title, TITLE);
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.title),
    CHAPTERS,
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.image?.name ?? null),
    [
      "img/player_cover.lif",
      "img/player_cover.lif",
      "img/player_cover.lif",
      "img/player_cover.lif",
      "img/A02_hnotif.lif",
      "img/A03_hnotif.lif",
      "img/fin.lif",
    ],
    "a part shows the picture its own screen names, and the story's scene behind the rest",
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.cardImage?.name ?? null),
    ["img/titre_chapitre.lif", null, "img/titre_chapitre.lif", "img/titre_chapitre.lif", null, null, null],
    "the chapter's card keeps the mark its own chapter book draws it with",
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.cardAudio?.name ?? null),
    ["sounds/titre_A01.mp3", null, "sounds/titre_A02.mp3", "sounds/titre_A03.mp3", null, null, null],
  );
  assert.deepEqual(book.chapters[1].next, [2, 3]);
  assert.deepEqual(book.chapters.map((chapter) => chapter.autoplay), [true, true, false, false, false, false, false]);
  assert.deepEqual(
    book.chapters.slice(4, 6).map((chapter) => chapter.items[0].item),
    [0, 1],
    "each announcement wins the item it announces, on its own part",
  );
  assert.deepEqual(book.inventory.map((item) => item.name), [ITEM_TITLE, SOUVENIR_TITLE]);
  assert.deepEqual(
    book.frontMatter.map((segment) => segment.src),
    ["sounds/title_card.mp3"],
    "the store's own spoken title",
  );
  assert.equal(findStoryCover(PACK).name, "img/thumbnail.lif", "the picture its own story list shows");
});

test("a part one arm of a test leads to keeps that test", () => {
  const book = extractBook(chain());

  const at = new Map(book.chapters.map((chapter, number) => [chapter.title, number]));
  const part = book.chapters[at.get("Le moulin")];
  assert.deepEqual(
    part.next,
    [at.get("Le pont"), at.get("Souvenir !"), at.get("Fin")],
  );
  assert.deepEqual(part.nextGates[0], [{ comparator: 2, item: 1, number: 0 }], "the chapter one arm leads to");
  assert.deepEqual(
    part.nextGates[1],
    [{ comparator: 2, item: 1, number: 0 }, { comparator: 2, item: 0, number: 0 }],
    "the announcement the inner test's first arm leads to keeps both tests",
  );
  assert.deepEqual(part.nextGates[2], [], "and the screen every arm leads to is taken either way");
});

test("the picture a choice option carries is left on the list it was drawn on", () => {
  const book = extractBook(PACK);

  assert.deepEqual(book.chapters[1].next, [2, 3]);
  assert.deepEqual(
    book.chapters.slice(2, 4).map((chapter) => chapter.image.name),
    ["img/player_cover.lif", "img/player_cover.lif"],
  );
  assert.deepEqual(
    book.chapters.slice(2, 4).map((chapter) => chapter.cardImage.name),
    ["img/titre_chapitre.lif", "img/titre_chapitre.lif"],
  );
  assert.deepEqual(
    book.chapters.slice(2, 4).map((chapter) => chapter.cardAudio.name),
    ["sounds/titre_A02.mp3", "sounds/titre_A03.mp3"],
    "the chapter is still announced by its own title",
  );
});

test("a chapter card is lettered over its chapter's own mark, its part plays over the story's scene", async () => {
  const seen = [];
  const decode = globalThis.createImageBitmap;
  globalThis.createImageBitmap = (source) => {
    seen.push(source);
    return decode(source);
  };
  try {
    await buildStoryFiles(PACK, SILENCE, () => {}, { cut: "chapter", carried: true, player: "telmi" });
  } finally {
    globalThis.createImageBitmap = decode;
  }
  const sizes = await Promise.all(
    seen.map(async (source) => {
      const bytes = Buffer.from(await source.arrayBuffer());
      return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
    }),
  );
  assert.deepEqual(
    sizes.slice(0, 2),
    [[110, 142], [60, 65]],
    "the first part is drawn over the story's scene, its card over the key its chapter book draws it with",
  );
});

/** The size every picture was drawn at on a Telmi card, each picture read at its own size. */
async function drawnOnTelmi() {
  const decode = globalThis.createImageBitmap;
  globalThis.createImageBitmap = async (source) => {
    const bytes = Buffer.from(await source.arrayBuffer());
    return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20), close: () => {} };
  };
  DRAWS.length = 0;
  try {
    await buildStoryFiles(PACK, SILENCE, () => {}, { cut: "chapter", carried: true, player: "telmi" });
  } finally {
    globalThis.createImageBitmap = decode;
  }
  const scene = screen("telmi")[0];
  return DRAWS.filter((draw) => draw.width === scene[0]).map((draw) => draw.args.slice(3));
}

test("the store drew its pictures for its own screen, and they are as big here as they were there", async () => {
  const drawn = await drawnOnTelmi();

  assert.ok(drawn.length, "the story's parts and their cards are all drawn");
  assert.ok(
    drawn.some(([width, height]) => width === 220 && height === 284),
    "the scene a chapter plays over is drawn twice as big, as big as the Flam screen made it",
  );
  assert.ok(
    drawn.some(([width, height]) => width === 120 && height === 130),
    "the key its chapter card is lettered over too",
  );
  assert.deepEqual(
    drawn.filter(([width, height]) => PICTURES.some(([, w, h]) => width === w && height === h)),
    [],
    "no picture is left at the size its file happens to be",
  );
});

test("the story carries the numbers its own book gives its chapters", () => {
  const book = extractBook(PACK);

  assert.deepEqual(
    book.chapters.map((chapter) => chapter.listedAt ?? null),
    [1, null, 2, 3, null, null, null],
    "its chapter book walks these numbers, so they are the order its chapters are listed in",
  );
});

test("the cover a story names in its own scripts is read whatever it is called", () => {
  const renamed = withScript("main.lua", (lua) => lua.replace('img = "title_card.lif"', 'img = "le-loup.lif"'))
    .filter((entry) => entry.name !== "img/thumbnail.lif")
    .map((entry) => (entry.name === "img/title_card.lif" ? { ...entry, name: "img/le-loup.lif" } : entry));

  assert.equal(findStoryCover(renamed).name, "img/le-loup.lif");
});

test("the story list's own picture outranks the title screen's", () => {
  const story = graph();

  assert.equal(story.title.image, "thumbnail.lif");
  assert.ok(PACK.some((entry) => entry.name === "img/title_card.lif"), "the title screen's picture stays in the pack");
});

test("the scene the story sets behind every part it plays is read", () => {
  const story = graph();

  assert.equal(story.player, "player_cover.lif");
  assert.notEqual(story.player, story.title.image, "the scene behind a chapter is not the cover its list shows");
});

test("a story that names no scene behind its parts gets the player's own", () => {
  const bare = withScript(
    "main.lua",
    (lua) => lua.replace('    Global.setDefaultAudioPlayerCover("player_cover.lif", "script/empty.lif", "player_fg.lif")\n', ""),
  );

  assert.equal(readGraph(bare, "").player, "player_cover.lif");
});

test("a story that names the store's blank picture shows nothing behind its parts", () => {
  const blank = withScript(
    "main.lua",
    (lua) => lua.replace('Global.setDefaultAudioPlayerCover("player_cover.lif"', 'Global.setDefaultAudioPlayerCover("empty.lif"'),
  );

  assert.equal(readGraph(blank, "").player, null);
});

// The player modules the card ships beside the story.

test("the modules left out of the story's own scripts are the ones the card ships", () => {
  const manifest = readFileSync(new URL("../../web/flam_runtime/runtime/manifest.txt", import.meta.url), "utf8");
  const wanted = manifest
    .split("\n")
    .map((line) => line.trim().replace(/^!/, ""))
    .filter((line) => line.startsWith("script/"))
    .map((line) => line.slice("script/".length));
  const shipped = readdirSync(new URL("../../web/flam_runtime/runtime/script/", import.meta.url)).filter((name) =>
    name.endsWith(".lua"),
  );

  assert.deepEqual([...RUNTIME_SCRIPTS].sort(), [...wanted].sort());
  assert.deepEqual([...RUNTIME_SCRIPTS].sort(), shipped.sort());
});

test("a player module sitting in the story's own folder is not read as the story", () => {
  const withModule = [
    ...PACK,
    { name: "script/audio-player_1_0_0.lua", data: bytes('function play() Global.beep() end\n') },
    // The store spells three of its modules with capitals, and its chapter list and its
    // chapter menu are functions of those modules.
    { name: "script/chapterView.lua", data: bytes("function chapterView.addEntry(entry) Global.beep() end\n") },
    { name: "script/progressionManager.lua", data: bytes("function progressionManager.displayChapters() Global.beep() end\n") },
  ];

  assert.equal(readGraph(withModule, "").start.action, "A01_c");
  assert.equal(stagesOf(withModule).play, undefined);
  assert.equal(stagesOf(withModule).addEntry, undefined);
  assert.equal(stagesOf(withModule).displayChapters, undefined);
});

const stagesOf = (entries) => readGraph(entries, "").stages;

// The page's own export of it.

test("a story the store sold is written out as a standard pack, and reads back as one", async () => {
  const pack = await rewriteFlamStory(
    { folder: "Mini-Story", title: TITLE, entries: PACK },
    { runtime: await flamRuntime(), silentMp3: SILENCE },
  );
  const entries = await readZip(pack.bytes);
  const names = entries.map((entry) => entry.name);
  const holds = (name) => names.includes(name);

  assert.ok(pack.name.endsWith(".plain.pk"), pack.name);
  assert.deepEqual(findStoryDir(entries), { root: "", layout: "plain" }, "the pack the Flam card holds has no folder of its own");
  assert.ok(holds("script/nodes.lua") && holds("main.lua"), "the story is read through the graph this tool writes");
  assert.equal(names.some((name) => name.endsWith(".lsf")), false, "the store's own scripts do not travel");
  assert.deepEqual(CHAPTERS.map((_, n) => holds(`sounds/s${n}.mp3`)), CHAPTERS.map(() => true), "each chapter plays its own sound");
  assert.deepEqual(
    CHAPTERS.map((_, n) => holds(`img/s${n}.lif`)),
    CHAPTERS.map(() => true),
    "each part carries the picture it plays over, the story's own scene behind those that named none",
  );
  assert.equal(holds("img/m1.lif"), false, "the screen the story ran through gets no card of its own");
  assert.deepEqual(
    names.filter((name) => name.startsWith("img/m")).sort(),
    ["img/m0.lif", "img/m2.lif", "img/m3.lif"],
    "a card is drawn for each chapter the store announced, and none for the screens it ran through",
  );
  assert.deepEqual(
    names.filter((name) => name.startsWith("sounds/c") && name.endsWith(".mp3")).sort(),
    ["sounds/c0.mp3", "sounds/c2.mp3", "sounds/c3.mp3"],
    "the card speaks the chapter the store announced",
  );
  assert.ok(holds("sounds/title.mp3") && holds("img/title.lif"), "the title card the store drew travels with it");

  const book = extractBook(entries, "chapter");
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.title),
    CHAPTERS,
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.listed),
    [true, false, true, true, false, false, false],
    "the chapters the store announced are the ones its own list holds",
  );
  assert.deepEqual(
    book.chapters.map((chapter) => chapter.cardAudio?.name ?? null),
    ["sounds/c0.mp3", null, "sounds/c2.mp3", "sounds/c3.mp3", null, null, null],
    "the chapters the store announced keep their card, the screens it ran through inside them do not",
  );
  assert.deepEqual(book.inventory.map((item) => item.name), [ITEM_TITLE, SOUVENIR_TITLE]);
  assert.deepEqual(book.chapters[4].items, [{ type: 2, item: 0, number: 1, assignItem: null, playingTime: false }]);
});

// The store story branches, yet its own chapter list holds the chapters it announced, so
// its rewrite words a card for each of them and for none of the other screens. The cards
// themselves, and the words drawn on them, are covered in converter.test.mjs on a story
// that runs in order.
test("the rewrite of a branching store story words only the chapters the store announced", async () => {
  const said = [];
  await rewriteFlamStory(
    { folder: "Mini-Story", title: TITLE, entries: PACK },
    {
      runtime: await flamRuntime(),
      silentMp3: SILENCE,
      cardLabel: (number, total) => {
        said.push([number, total]);
        return `Partie ${number}/${total}`;
      },
    },
  );
  assert.deepEqual(said, [[1, 3], [2, 3], [3, 3]], "the cards are numbered among the chapters the store announced");
});
