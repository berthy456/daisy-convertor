import {
  canWriteCard,
  cardMachine,
  deleteFlamStory,
  deleteLuniiStory,
  flamStories,
  installFlam,
  installLunii,
  installMerlin,
  luniiStories,
  pickCard,
  saveFlamStory,
  saveLuniiStory,
  STORY_ORIGINS,
} from "./card.js";
import { CUT_LEVELS, cutChoices, extractBook, languageSample, normalizePath } from "./daisy.js";
import { buildDaisyZip } from "./daisy2.js";
import { buildDaisy3Zip } from "./daisy3.js";
import {
  CARD_NUMBER_PLACE,
  CARD_PLACES,
  CARD_TITLE_PLACE,
  CROP_FOCUS,
  ASPECT_STEP,
  MAX_ASPECT,
  MAX_ZOOM,
  CONTRAST_LIMITS,
  LUMINOSITY_LIMITS,
  MIN_ASPECT,
  MIN_ZOOM,
  clampAspect,
  coverBitmap,
  cropRect,
  drawPreview,
  loadCoverFile,
  loadCoverUrl,
  pictureFit,
  rle4Bitmap,
  screen,
  searchUrls,
  squareJpeg,
} from "./cover.js";
import { findCover, inPack } from "./covers.js";
import { CAPTION_FORMATS, CARD_SNIPPET_SECONDS, PAUSE_LEVELS, buildStoryZip, firstSeconds, partTitle } from "./convert.js";
import { buildFlamPk, flamRuntime, replacedText, rewriteFlamStory } from "./flam.js";
import { prepare } from "./fonts.js";
import { LANGUAGES, NAMES, apply, chapterWords, pickLanguage, storyLanguage, text } from "./i18n.js";
import { buildPlainPk, buildStudioZip, packName } from "./lunii.js";
import { buildMerlinFiles } from "./merlin.js";
import { count, ensure, names, refresh, sources } from "./names.js";
import { buildPlaylistZip } from "./playlist.js";
import { findStoryCover } from "./story.js";
import { cardAudio } from "./voices.js";
import { readZip, writeZip } from "./zip.js";

const drop = document.getElementById("drop");
const picker = document.getElementById("picker");
const folderPicker = document.getElementById("folder-picker");
const saveButton = document.getElementById("save");
const testButton = document.getElementById("test");
const downloadLink = document.getElementById("download");
const summary = document.getElementById("summary");
const bar = document.getElementById("bar");
const logView = document.getElementById("log");
const langSelect = document.getElementById("lang");
const coverPicker = document.getElementById("cover-picker");
const coverUrl = document.getElementById("cover-url");
const coverClear = document.getElementById("cover-clear");
const coverAuthor = document.getElementById("cover-author");
const coverTitle = document.getElementById("cover-title");
const searchDdg = document.getElementById("cover-search-ddg");
const searchGoogle = document.getElementById("cover-search-google");
const searchApp = document.getElementById("cover-search-app");
const coverSpinner = document.getElementById("cover-spinner");
const coverSearching = document.getElementById("cover-searching");
const coverStop = document.getElementById("cover-stop");
const cutInputs = [...document.querySelectorAll('input[name="cut"]')];
const cropCanvas = document.getElementById("crop-canvas");
const cropZoom = document.getElementById("crop-zoom");
const cropAspect = document.getElementById("crop-aspect");
const cropContrast = document.getElementById("crop-contrast");
const cropLuminosity = document.getElementById("crop-luminosity");
// One box per field, on the line that asks for it: the four a card can carry, and
// the two a card can say around its number.
const cardTextBoxes = {
  title: document.getElementById("card-text-title"),
  chapter: document.getElementById("card-text-chapter"),
  number: document.getElementById("card-text-number"),
  total: document.getElementById("card-text-total"),
};
const cardSayBoxes = {
  word: document.getElementById("card-say-word"),
  count: document.getElementById("card-say-count"),
};
const cardsTextRow = document.getElementById("cards-text-row");
const cardsPlaceRow = document.getElementById("cards-place-row");
const cardsWordsCard = document.getElementById("cards-words");
const cardsSoundCard = document.getElementById("cards-sound");
const cardNumberAtSelect = document.getElementById("card-number-at");
const cardTitleAtSelect = document.getElementById("card-title-at");
const cardTitleBigBox = document.getElementById("card-title-big");
const cardLanguageSelect = document.getElementById("card-language");
const cardAudioSelect = document.getElementById("card-audio");
const cardSecondsInput = document.getElementById("card-seconds");
const cardSecondsLine = document.getElementById("card-seconds-line");
const cardTestButton = document.getElementById("card-audio-test");
const autoplayBox = document.getElementById("autoplay");
const pauseLabel = document.getElementById("pause-label");
const pauseSelect = document.getElementById("pause-after");
const machineInputs = [...document.querySelectorAll('input[name="machine"]')];
const archiveSelect = document.getElementById("archive-picker");
const cardNote = document.getElementById("card-note");
const coverSection = document.getElementById("cover-section");
const negativeRow = document.getElementById("card-negative-row");
const negativeBox = document.getElementById("card-negative");
const captionsRow = document.getElementById("captions-row");
const captionsBox = document.getElementById("captions");
const captionsUpperRow = document.getElementById("captions-upper-row");
const captionsUpperBox = document.getElementById("captions-upper");
const partsBox = document.getElementById("parts");
const partsList = document.getElementById("parts-list");
const partsNote = document.getElementById("parts-note");
const partsAll = document.getElementById("parts-all");
const packLabel = document.getElementById("pack-name");
const captionsNote = document.getElementById("captions-note");
const negativeNote = document.getElementById("negative-note");
const testPlayer = document.getElementById("test-player");
const testFrame = document.getElementById("test-frame");
const storiesRead = document.getElementById("stories-read");
const storiesAllRow = document.getElementById("stories-all-row");
const storiesAll = document.getElementById("stories-all");
const storiesSave = document.getElementById("stories-save");
const storiesPack = document.getElementById("stories-pack");
const storiesDelete = document.getElementById("stories-delete");
const storiesNote = document.getElementById("stories-note");
const storiesDrop = document.getElementById("stories-drop");
const storiesHead = document.getElementById("stories-head");
const storiesList = document.getElementById("stories-list");
const namesUpdate = document.getElementById("names-update");
const namesCount = document.getElementById("names-count");
// The version the page prints beside its name, written into the DAISY pack it makes.
const VERSION = document.querySelector(".version").textContent.trim();

const silentMp3 = new Uint8Array(await (await fetch("./silence.mp3")).arrayBuffer());
const STORED_LANGUAGE = "daisy2telmi.language";
const STORED_CUT = "daisy2telmi.cut";
const STORED_AUTOPLAY = "daisy2telmi.autoplay";
const STORED_PAUSE = "daisy2telmi.pause";
const STORED_FORMAT = "daisy2telmi.format";
const STORED_CARDS = "daisy2telmi.cards";
const STORED_CARD_LANGUAGE = "daisy2telmi.cardLanguage";
const STORED_NEGATIVE = "daisy2telmi.negative";
const STORED_CAPTIONS = "daisy2telmi.captions";
const STORED_CAPTIONS_UPPER = "daisy2telmi.captions_upper";
const STORED_CONTRAST = "daisy2telmi.contrast";
const STORED_LUMINOSITY = "daisy2telmi.luminosity";
// What a card plays: one of the recorded clips, the part's own opening, or nothing.
const CARD_SOURCES = ["voice", "snippet", "off"];
const CARD_SECONDS_LIMITS = [0.5, 30];
// The summary lists the parts it starts; a book cut to the sentence level has hundreds.
const LISTED_PARTS = 30;
// A sentence-level book can run to thousands of parts: past this the page says
// how many there are instead of drawing a thousand checkboxes.
const LISTED_BOXES = 400;

// The crop box is drawn this wide, whatever the player's ratio. It is wider than
// any screen it previews, so a cover's own lettering can be read while it is placed.
const CROP_WIDTH = 720;

let source = null;
let cover = null;
// Whether the cover on the page came from a lookup or from the user: only the
// second one is a setting worth carrying to the next pack. The book's name the
// pack gave the two search boxes follows the same rule.
let coverAuto = false;
// Whether the cover on the page is the story pack's own. Only then does each part
// keep the picture its own card carries, instead of every card taking the cover's.
let coverCarried = false;
// Whether the cover on the page is a picture the pack carries itself - a story's own,
// or the print cover it ships among its files. A picture the pack carries fills the
// screen it is drawn onto; one named in the user's place keeps the frame's crop.
let coverOwn = false;
let autoTitle = "";
let autoAuthor = "";
let lang = "en";
let cut = "chapter";
// Whether the story runs on when a card's audio ends, and where it waits for OK
// when it does not. Without autoplay the pause is the story's chapters, whatever
// was picked for it.
let autoplay = false;
let pauseAfter = "chapter";
let format = "telmi";
// The two outputs a player is handed as audio alone: no cover to frame, no card to
// letter, no story graph to test. The desktop app names the same pair.
const NO_CARDS = ["mp3", "daisy2", "daisy3"];
// The drawn machine in `emulator.js` walks a story graph. A Merlin export has none — its
// story is a flat folder of audio whose menu lives in `playlist.bin` — so it is left out
// of the player along with the three above, which have no graph either.
const NO_GRAPH = [...NO_CARDS, "merlin"];
// Each player and the archives this page can write for it. The page asks for the
// player first and the archive second, the way the desktop window does; a player
// that writes one archive is never asked for one.
const MACHINE_FORMATS = {
  telmi: ["telmi"],
  lunii: ["lunii", "lunii-pk"],
  flam: ["flam", "flam-pk"],
  merlin: ["merlin"],
  mp3: ["mp3"],
  daisy: ["daisy2", "daisy3"],
};
const MACHINE_OF = {};
for (const [machine, archives] of Object.entries(MACHINE_FORMATS)) {
  for (const archive of archives) MACHINE_OF[archive] = machine;
}
// A card machine is offered a third name that is no archive at all: the run that writes
// the story onto the card instead of into a file the user then has to copy. It builds the
// card's own archive, and only Chrome and Edge can be asked for the card's folder.
const SEND_NAME = { lunii: "send-lunii", flam: "send-flam", merlin: "send-merlin" };
const SEND_ARCHIVE = { "send-lunii": "lunii-pk", "send-flam": "flam-pk", "send-merlin": "merlin" };
let sendTo = null;
// Where the frame sits over the cover and how far it is enlarged. `focus` stays
// null until the user drags the frame somewhere of their own; until then the frame
// sits on the middle of the cover.
let focus = null;
let zoom = 1;
// How much wider or narrower the cover is drawn than the frame's own shape.
let aspect = 1;
// How far the cover's lights and shadows are pulled apart, and how high the whole
// cover sits, before it is drawn.
let contrast = 1;
let luminosity = 1;
// What the card between two parts shows and says. `title`, `chapter`, `number` and
// `total` are the words drawn on the picture; `word` and `count` are the ones spoken
// around the part's number; `audio` is what the card plays — a recorded phrase, the
// part's own opening, or nothing; `numberAt` and `titleAt` are where the two lettered
// lines are drawn.
let cards = {
  title: false,
  chapter: true,
  number: true,
  total: true,
  word: true,
  count: false,
  audio: "voice",
  seconds: CARD_SNIPPET_SECONDS,
  numberAt: CARD_NUMBER_PLACE,
  titleAt: CARD_TITLE_PLACE,
  titleBig: false,
};
// The language the cards are written and spoken in: null leaves it to the book,
// whose own language is read off the pack as soon as it is opened (`bookLang`).
let cardLang = null;
let bookLang = null;
// Whether the black-and-white Lunii cards are drawn as a negative of the cover.
let negative = false;
// Whether each part gets a picture of its own words, shown while its audio plays.
let captions = false;
// Whether those words are lettered in capitals.
let captionsUpper = false;
// The cut levels the pack being read can be cut at, empty until it has been read.
let cutLevels = [];
// What the pack's own reading gave the crop preview: how many parts the chosen level
// has, and the name the first one carries. null until the pack has been read.
let previewCard = null;
// Part numbers left out of the story, in the numbering of the chosen cut level.
let dropped = new Set();
// Counts the lookups in flight, so an answer about a pack that has been replaced
// is thrown away instead of landing in the cover box.
let coverJob = 0;
// The lookup the page started on its own, so a conversion can wait for it: a cover
// that lands after the story was built would make that story out of date.
let coverLookup = Promise.resolve();
// The link the box was left holding, once it has been asked for: the same link is
// not fetched twice for one pack, whatever asked for it.
let coverLink = "";
// The pack a test just played, kept so Save can hand it over without building the
// story a second time.
let tested = null;
// The zip the last download link pointed at. A browser keeps an object URL's bytes
// until it is revoked, and a big book's zip is tens of megabytes.
let downloadUrl = null;
// The story the player overlay is showing, or null when it is shut.
let playing = null;
// The card a card test is playing, so the next test can silence it.
let cardClip = null;
// How many covers came and went: a bitmap cannot be compared to its earlier self,
// so the settings key counts the changes instead.
let coverStamp = 0;

const t = (key, values) => text(lang, key, values);

function log(line) {
  logView.textContent += `${line}\n`;
  logView.scrollTop = logView.scrollHeight;
}

function saved(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function remember(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // A blocked or full localStorage only costs the saved choice.
  }
}

function startLanguage() {
  for (const code of LANGUAGES) {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = NAMES[code];
    langSelect.append(option);
  }
  lang = apply(pickLanguage(saved(STORED_LANGUAGE), navigator.language));
  langSelect.value = lang;
  langSelect.addEventListener("change", () => {
    lang = apply(langSelect.value);
    remember(STORED_LANGUAGE, lang);
    // The panel's own lines are built from the dictionaries, so they are drawn again.
    drawCardStories();
    drawNames();
  });
}

function startCut() {
  const stored = saved(STORED_CUT);
  cut = cutInputs.some((input) => input.value === stored) ? stored : "chapter";
  for (const input of cutInputs) {
    input.checked = input.value === cut;
    input.addEventListener("change", () => {
      cut = input.value;
      remember(STORED_CUT, cut);
      // A book cut below its chapters is cut that finely to be read through: its
      // parts run on their own, and the story stops at the end of a chapter.
      if (cut !== "chapter") choosePause(true);
      showCaptions();
      showParts();
    });
  }
}

function startPause() {
  autoplay = saved(STORED_AUTOPLAY) === "1";
  const stored = saved(STORED_PAUSE);
  pauseAfter = PAUSE_LEVELS.includes(stored) ? stored : "chapter";
  autoplayBox.checked = autoplay;
  pauseSelect.value = pauseAfter;
  autoplayBox.addEventListener("change", () => choosePause(autoplayBox.checked));
  pauseSelect.addEventListener("change", () => {
    pauseAfter = pauseSelect.value;
    remember(STORED_PAUSE, pauseAfter);
  });
  showPause();
}

function choosePause(on) {
  autoplay = on;
  autoplayBox.checked = on;
  remember(STORED_AUTOPLAY, on ? "1" : "0");
  showPause();
}

/** The pause is a choice about autoplay: without it the story waits at its chapters. */
function showPause() {
  pauseSelect.disabled = !autoplay;
  pauseLabel.classList.toggle("off", !autoplay);
}

// The two answers every card field is asked for: on the picture it is drawn or
// left out, in the phrase it is said or held back.
const CARD_DRAWN = [
  ["cards_show", true],
  ["cards_hide", false],
];
const CARD_SPOKEN = [
  ["cards_say", true],
  ["cards_silent", false],
];

function startCards() {
  const stored = JSON.parse(saved(STORED_CARDS) ?? "null");
  for (const [name, box] of Object.entries(cardTextBoxes)) {
    if (stored && typeof stored[name] === "boolean") cards[name] = stored[name];
    startCardChoice(box, CARD_DRAWN, cards[name], (on) => {
      cards[name] = on;
      if (name === "number") showCardTotal();
      if (name === "title") showCardPlaces();
      remember(STORED_CARDS, JSON.stringify(cards));
      drawCrop();
    });
  }
  for (const [name, box] of Object.entries(cardSayBoxes)) {
    if (stored && typeof stored[name] === "boolean") cards[name] = stored[name];
    startCardChoice(box, CARD_SPOKEN, cards[name], (on) => {
      cards[name] = on;
      remember(STORED_CARDS, JSON.stringify(cards));
    });
  }
  showCardTotal();
  startCardPlaces(stored);
  if (stored && CARD_SOURCES.includes(stored.audio)) cards.audio = stored.audio;
  cardAudioSelect.value = cards.audio;
  cardAudioSelect.addEventListener("change", () => {
    cards.audio = cardAudioSelect.value;
    showCardSeconds();
    remember(STORED_CARDS, JSON.stringify(cards));
  });
  showCardSeconds();
  cards.seconds = cardSeconds(stored?.seconds);
  cardSecondsInput.value = cards.seconds.toFixed(2);
  cardSecondsInput.addEventListener("change", () => {
    cards.seconds = cardSeconds(cardSecondsInput.value);
    cardSecondsInput.value = cards.seconds.toFixed(2);
    remember(STORED_CARDS, JSON.stringify(cards));
  });
  cardTestButton.addEventListener("click", testCard);
}

/** One field's box: the two answers it offers, and the one it was left on. */
function startCardChoice(box, answers, value, choose) {
  for (const [key, on] of answers) {
    const option = document.createElement("option");
    option.value = String(on);
    option.dataset.i18n = key;
    option.textContent = t(key);
    box.append(option);
  }
  box.value = String(Boolean(value));
  box.addEventListener("change", () => choose(box.value === "true"));
}

/** Whether the chosen output letters its cards at all. */
const cardsLetter = () => format !== "lunii";

/** The total is the number's tail: a card that draws no number has no total to draw. */
function showCardTotal() {
  cardTextBoxes.total.disabled = !cards.number || !cardsLetter();
}

/** One box of the nine places, minus the one another line already holds. */
function placeChoices(apartFrom) {
  return CARD_PLACES.filter((one) => one !== apartFrom);
}

/** The two boxes that put the card's lettered lines on the picture. */
function startCardPlaces(stored) {
  cards.numberAt = CARD_PLACES.includes(stored?.numberAt) ? stored.numberAt : CARD_NUMBER_PLACE;
  cards.titleAt = CARD_PLACES.includes(stored?.titleAt) ? stored.titleAt : CARD_TITLE_PLACE;
  if (cards.titleAt === cards.numberAt) cards.titleAt = placeChoices(cards.numberAt)[0];
  cards.titleBig = stored?.titleBig === true;
  cardTitleBigBox.checked = cards.titleBig;
  cardNumberAtSelect.addEventListener("change", () => chooseCardPlace("numberAt"));
  cardTitleAtSelect.addEventListener("change", () => chooseCardPlace("titleAt"));
  cardTitleBigBox.addEventListener("change", () => {
    cards.titleBig = cardTitleBigBox.checked;
    remember(STORED_CARDS, JSON.stringify(cards));
    drawCrop();
  });
  showCardPlaces();
}

function fillPlaces(box, choices, chosen) {
  box.replaceChildren(
    ...choices.map((one) => {
      const option = document.createElement("option");
      option.value = one;
      option.dataset.i18n = `card_at_${one}`;
      option.textContent = t(`card_at_${one}`);
      return option;
    }),
  );
  box.value = chosen;
}

/** A card letters its number where it is told, and its title where the number leaves room. */
function showCardPlaces() {
  fillPlaces(cardNumberAtSelect, CARD_PLACES, cards.numberAt);
  fillPlaces(cardTitleAtSelect, placeChoices(cards.numberAt), cards.titleAt);
  // A card lettering no title has no title to place, nor to make bigger.
  const named = cards.title && cardsLetter();
  cardTitleAtSelect.disabled = !named;
  cardTitleBigBox.disabled = !named;
}

function chooseCardPlace(key) {
  const box = key === "numberAt" ? cardNumberAtSelect : cardTitleAtSelect;
  const other = key === "numberAt" ? "titleAt" : "numberAt";
  const place = box.value;
  // The two lines trade places rather than draw over each other.
  if (place === cards[other]) cards[other] = cards[key];
  cards[key] = place;
  remember(STORED_CARDS, JSON.stringify(cards));
  showCardPlaces();
  drawCrop();
}

/** The extract length belongs to the one card audio that plays the part's own opening. */
function showCardSeconds() {
  // Every other card says a title or a number and plays nothing of its own, and a pack
  // written as audio alone has no card at all: neither has a length to be asked for.
  cardSecondsLine.hidden = cards.audio !== "snippet" || NO_CARDS.includes(format);
  // A silent card has nothing to hear, and a card of no pack has nothing to build.
  cardTestButton.disabled = cards.audio === "off" || !source;
}

/** The card audio length as typed: a blank or unreadable box keeps the default. */
function cardSeconds(value) {
  const typed = Number(value);
  if (!Number.isFinite(typed)) return CARD_SNIPPET_SECONDS;
  const [low, high] = CARD_SECONDS_LIMITS;
  return Math.min(Math.max(typed, low), high);
}

/**
 * Hear one card of the opened pack, made the way the story will make it.
 *
 * The part is picked at random: a book's first part is usually front matter, and
 * a test that always played it would never be heard.
 */
async function testCard() {
  if (!source) return;
  try {
    const entries = await packEntries();
    const { chapters } = extractBook(entries, cut);
    const kept = chapters
      .map((chapter, index) => ({ chapter, number: index + 1 }))
      .filter(({ number }) => !dropped.has(number));
    if (!kept.length) throw new Error("this pack has no chapter left to listen to");
    const { chapter, number } = kept[Math.floor(Math.random() * kept.length)];
    const byName = new Map(entries.map((entry) => [normalizePath(entry.name), entry]));
    const bytes =
      cards.audio === "snippet"
        ? firstSeconds(
            chapter.segments,
            (segment) => ({ ...segment, data: byName.get(segment.src).data }),
            cards.seconds,
          )
        : await cardAudio(cardLanguage(), number, {
            word: cards.word,
            count: cards.count ? chapters.length : null,
          });
    if (!bytes || !bytes.length) {
      log(t("log_card_silent", { n: number }));
      return;
    }
    cardClip?.pause();
    cardClip = new Audio(URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" })));
    await cardClip.play();
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
  }
}

/**
 * The language the cards are written and spoken in. Left on Auto it follows the
 * book: a French book on an English page gets French cards, which is the only way
 * the two can agree. Pinned, it stays whatever was picked, whatever the pack says.
 */
function startCardLanguage() {
  const auto = document.createElement("option");
  auto.value = "";
  cardLanguageSelect.append(auto);
  for (const code of LANGUAGES) {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = NAMES[code];
    cardLanguageSelect.append(option);
  }
  cardLang = LANGUAGES.includes(saved(STORED_CARD_LANGUAGE)) ? saved(STORED_CARD_LANGUAGE) : null;
  cardLanguageSelect.value = cardLang ?? "";
  showCardLanguage();
  cardLanguageSelect.addEventListener("change", () => {
    cardLang = cardLanguageSelect.value || null;
    if (cardLang === null) cardLanguageSelect.value = "";
    remember(STORED_CARD_LANGUAGE, cardLang ?? "");
    showCardLanguage();
    drawCrop();
  });
}

// The Auto line names the language the last pack was read as, so the page says
// what it is about to do rather than leaving it to be guessed.
function showCardLanguage() {
  const auto = cardLanguageSelect.firstElementChild;
  auto.textContent = bookLang ? `${t("speech_auto")} — ${NAMES[bookLang]}` : t("speech_auto");
}

/** The language a card's words and its clip are asked for. */
const cardLanguage = () => cardLang ?? bookLang ?? lang;

function showCaptions() {
  // Only a Telmi or a Flam screen holds a sentence; the choice stays put while
  // another player is chosen.
  captionsRow.hidden = !CAPTION_FORMATS.includes(format);
  captionsNote.hidden = captionsRow.hidden;
  // A box that could draw nothing but the card's own picture is not worth offering.
  captionsBox.disabled = cut !== "sentence" || !cutLevels.includes("sentence");
  // The capitals letter a sentence picture: with no sentence picture there is nothing
  // here to letter in capitals.
  captionsUpperRow.hidden = captionsRow.hidden;
  captionsUpperBox.disabled = captionsBox.disabled || !captions;
}

/** A part's own words need a screen big enough to read a sentence on, and one sentence per part. */
const captionsOn = () => captions && cut === "sentence" && CAPTION_FORMATS.includes(format);

/** The capitals only belong on a sentence picture that is being drawn at all. */
const captionsUpperOn = () => captionsOn() && captionsUpper;

function startCaptions() {
  captions = saved(STORED_CAPTIONS) === "1";
  captionsUpper = saved(STORED_CAPTIONS_UPPER) === "1";
  captionsBox.checked = captions;
  captionsUpperBox.checked = captionsUpper;
  captionsBox.addEventListener("change", () => {
    captions = captionsBox.checked;
    remember(STORED_CAPTIONS, captions ? "1" : "0");
    showCaptions();
  });
  captionsUpperBox.addEventListener("change", () => {
    captionsUpper = captionsUpperBox.checked;
    remember(STORED_CAPTIONS_UPPER, captionsUpper ? "1" : "0");
  });
  showCaptions();
}

/** The fields that letter a card, put out of reach for the player that draws the
 *  part's number alone. */
function showCardText() {
  const greyed = !cardsLetter();
  for (const box of Object.values(cardTextBoxes)) box.disabled = greyed;
  for (const box of [cardNumberAtSelect, cardTitleAtSelect, cardTitleBigBox]) box.disabled = greyed;
  for (const row of [cardsTextRow, cardsPlaceRow]) row.classList.toggle("off", greyed);
  showCardTotal();
  showCardPlaces();
}

function showFormat() {
  // Only the plain Lunii screen has no colour, so only its cards can be read the
  // other way round; the choice stays put while another player is chosen.
  negativeRow.hidden = format !== "lunii";
  negativeNote.hidden = negativeRow.hidden;
  // A player handed audio alone gets no pictures at all, so there is no cover to
  // frame and no story for the drawn machine to play.
  coverSection.hidden = NO_CARDS.includes(format);
  // A pack of audio alone carries no card, so neither the fields that letter one
  // nor the ones that voice it have anything to answer for.
  cardsWordsCard.hidden = NO_CARDS.includes(format);
  cardsSoundCard.hidden = NO_CARDS.includes(format);
  testButton.hidden = NO_GRAPH.includes(format);
  showArchives();
  showSend();
  showCardText();
  showCardSeconds();
  showCaptions();
}

function startFormat() {
  const stored = saved(STORED_FORMAT);
  format = MACHINE_OF[stored] ? stored : "telmi";
  for (const input of machineInputs) {
    input.checked = input.value === MACHINE_OF[format];
    input.addEventListener("change", () => {
      sendTo = null;
      format = MACHINE_FORMATS[input.value][0];
      remember(STORED_FORMAT, format);
      showFormat();
      drawCrop();
    });
  }
  archiveSelect.addEventListener("change", () => {
    const chosen = archiveNames(MACHINE_OF[format])[Number(archiveSelect.value)];
    format = SEND_ARCHIVE[chosen] ?? chosen;
    sendTo = SEND_ARCHIVE[chosen] ? MACHINE_OF[format] : null;
    remember(STORED_FORMAT, format);
    showFormat();
    drawCrop();
  });
  showFormat();
}

// The names the archive box holds for one player: the archives it reads, and for a card
// the one name that sends the story onto the card instead of writing a file.
const archiveNames = (machine) => [
  ...MACHINE_FORMATS[machine],
  ...(SEND_NAME[machine] ? [SEND_NAME[machine]] : []),
];

// The archive a player is handed, named after the file it writes. Only the players
// that write two are asked, so the box is put away for the others.
function showArchives() {
  const names = archiveNames(MACHINE_OF[format]);
  if (names.length < 2) {
    archiveSelect.hidden = true;
    return;
  }
  archiveSelect.replaceChildren();
  names.forEach((name, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.dataset.i18n = `fmt_${name.replaceAll("-", "_")}`;
    option.textContent = t(option.dataset.i18n);
    archiveSelect.append(option);
  });
  archiveSelect.value = String(names.indexOf(sendTo ? SEND_NAME[sendTo] : format));
  archiveSelect.hidden = false;
}

/**
 * What the button that starts the run is called, and the warning a browser that cannot
 * open a folder owes the user before they press it.
 *
 * The button takes the sending's name only when sending was asked for, the way the
 * window's does; the line beside the archive box stays out of the way until a card is
 * asked for in a browser that has no way to reach one.
 */
function showSend() {
  saveButton.dataset.i18n = sendTo ? `fmt_send_${sendTo}` : "save";
  saveButton.textContent = t(saveButton.dataset.i18n);
  cardNote.hidden = !sendTo || canWriteCard();
}

function startNegative() {
  negative = saved(STORED_NEGATIVE) === "1";
  negativeBox.checked = negative;
  negativeBox.addEventListener("change", () => {
    negative = negativeBox.checked;
    remember(STORED_NEGATIVE, negative ? "1" : "0");
    drawCrop();
  });
}

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

/** The frame's place over the cover: the middle, until the user drags it off it. */
function currentFocus() {
  return focus ?? CROP_FOCUS.center;
}

/**
 * The frame's view, with the fill the cover's own origin asks for: the frame is the
 * target screen, so it fills the way the card it becomes will be filled.
 */
function cropView() {
  const view = { zoom, focus, aspect };
  if (cover) view.fit = pictureFit(cover, screen(format)[0], coverOwn);
  return view;
}

/**
 * The crop box drawn at the chosen player's ratio: what is inside this frame is
 * what the story will carry, so the choice is made on the picture rather than
 * described to it.
 *
 * The frame is drawn with no cover too: the shape a cover has to be fitted into is
 * worth seeing before one exists.
 */
/** The words a card carries: its number, its total, and the word for the part when
    the book was cut by chapter. */
function cardLabel(number, total, worded) {
  if (!cards.number) return "";
  const key = cards.total
    ? worded && cards.chapter
      ? "card_label"
      : "card_number"
    : worded && cards.chapter
      ? "card_label_one"
      : "card_number_one";
  return text(cardLanguage(), key, { n: number, total });
}

/**
 * The words the book's first card will carry, drawn on the crop frame.
 *
 * Only a chapter-level cut has chapter names and a chapter count to letter a card
 * with, and only the pack's own reading says what they are: until the pack has been
 * read, the card carries its number alone.
 */
function previewLabel() {
  if (format === "lunii") return "1";
  return cardLabel(1, previewCard?.count ?? 1, cut === "chapter");
}

/** The chapter name the preview card letters as its second line, when it letters one. */
function previewTitle() {
  if (format === "lunii" || !cards.title || cut !== "chapter" || !previewCard) return "";
  return partTitle(previewCard.title, chapterWords(cardLanguage()));
}

async function drawCrop() {
  if (NO_CARDS.includes(format)) return;
  const label = previewLabel();
  const title = previewTitle();
  // The frame letters the card's own words, so their typeface has to be there before
  // any of them is measured.
  await prepare([label, title]);
  const [scene] = screen(format);
  const width = CROP_WIDTH;
  const height = Math.round((width * scene[1]) / scene[0]);
  if (cropCanvas.width !== width || cropCanvas.height !== height) {
    cropCanvas.width = width;
    cropCanvas.height = height;
  }
  drawPreview(
    cropCanvas.getContext("2d"),
    cover,
    width,
    height,
    cropView(),
    format === "lunii" ? "bw" : "colour",
    negative,
    contrast,
    label,
    title,
    cards.numberAt,
    cards.titleAt,
    luminosity,
    cards.titleBig,
  );
}

/** A drag moves the cover, so the frame's place moves the other way. The canvas
 * is scaled down by CSS on a narrow screen, hence the divide. */
function moveFocus(from, dx, dy) {
  const width = cropCanvas.width;
  const height = cropCanvas.height;
  const scale = cropCanvas.clientWidth / width || 1;
  const [, , drawnWidth, drawnHeight] = cropRect(cover, width, height, { ...cropView(), focus: from });
  const out = [...from];
  if (drawnWidth > width) out[0] = clamp(out[0] - dx / scale / (drawnWidth - width), 0, 1);
  if (drawnHeight > height) out[1] = clamp(out[1] - dy / scale / (drawnHeight - height), 0, 1);
  return out;
}

function setZoom(value) {
  zoom = clamp(value, MIN_ZOOM, MAX_ZOOM);
  cropZoom.value = String(zoom);
  drawCrop();
}

/** How wide the cover is drawn against the frame: 1 is the frame's own shape. */
function setAspect(value) {
  aspect = clampAspect(value);
  cropAspect.value = String(aspect);
  drawCrop();
}

/** A notch or a key scales the zoom, and zero scales to zero: from the whole cover
 * the only way out is a step in, and there is nothing below it to step down to. */
function stepZoom(factor) {
  if (zoom) setZoom(zoom * factor);
  else if (factor > 1) setZoom(0.25);
}

function setFocus(next) {
  focus = next;
  drawCrop();
}

function moveFrame(dx, dy) {
  setFocus(moveFocus(currentFocus(), dx, dy));
}

function startCrop() {
  drawCrop();
  cropZoom.min = String(MIN_ZOOM);
  cropZoom.max = String(MAX_ZOOM);
  cropZoom.addEventListener("input", () => setZoom(Number(cropZoom.value)));

  cropAspect.min = String(MIN_ASPECT);
  cropAspect.max = String(MAX_ASPECT);
  cropAspect.step = String(ASPECT_STEP);
  cropAspect.addEventListener("input", () => setAspect(Number(cropAspect.value)));

  contrast = Number(saved(STORED_CONTRAST)) || 1;
  contrast = clamp(contrast, CONTRAST_LIMITS[0], CONTRAST_LIMITS[1]);
  cropContrast.value = String(contrast);
  cropContrast.addEventListener("input", () => {
    contrast = clamp(Number(cropContrast.value), CONTRAST_LIMITS[0], CONTRAST_LIMITS[1]);
    remember(STORED_CONTRAST, String(contrast));
    drawCrop();
  });

  luminosity = Number(saved(STORED_LUMINOSITY)) || 1;
  luminosity = clamp(luminosity, LUMINOSITY_LIMITS[0], LUMINOSITY_LIMITS[1]);
  cropLuminosity.value = String(luminosity);
  cropLuminosity.addEventListener("input", () => {
    luminosity = clamp(Number(cropLuminosity.value), LUMINOSITY_LIMITS[0], LUMINOSITY_LIMITS[1]);
    remember(STORED_LUMINOSITY, String(luminosity));
    drawCrop();
  });

  let drag = null;
  cropCanvas.addEventListener("pointerdown", (event) => {
    if (!cover) return;
    cropCanvas.setPointerCapture(event.pointerId);
    drag = { x: event.clientX, y: event.clientY, focus: currentFocus() };
  });
  // A drag reports how far the pointer travelled from where it went down, so it
  // is measured against the frame as it was then, not as each move left it.
  cropCanvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    setFocus(moveFocus(drag.focus, event.clientX - drag.x, event.clientY - drag.y));
  });
  cropCanvas.addEventListener("pointerup", () => (drag = null));
  cropCanvas.addEventListener("pointercancel", () => (drag = null));
  cropCanvas.addEventListener(
    "wheel",
    (event) => {
      if (!cover) return;
      event.preventDefault();
      stepZoom(1 - event.deltaY / 400);
    },
    { passive: false },
  );
  // The keyboard reaches the same frame: the arrows move it, + and - enlarge it.
  cropCanvas.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[event.key];
    if (step) {
      event.preventDefault();
      moveFrame(step[0] * CROP_WIDTH / 10, step[1] * CROP_WIDTH / 10);
    } else if (event.key === "+" || event.key === "=") stepZoom(1.2);
    else if (event.key === "-") stepZoom(1 / 1.2);
  });
}

/**
 * The cover in force. `carried` says it is the story pack's own, `own` that it is a
 * picture the pack carries at all - a story's own, or the print cover it ships - which
 * a carried one always is.
 */
function setCover(bitmap, lookedUp = false, carried = false, own = carried) {
  if (cover) cover.close();
  cover = bitmap;
  coverAuto = lookedUp;
  coverCarried = carried;
  coverOwn = own;
  coverStamp += 1;
  coverClear.hidden = false;
  log(t("log_cover_set", { w: bitmap.width, h: bitmap.height }));
  drawCrop();
}

function clearCover() {
  if (cover) cover.close();
  cover = null;
  coverAuto = false;
  coverCarried = false;
  coverOwn = false;
  coverStamp += 1;
  coverClear.hidden = true;
  coverUrl.value = "";
  coverLink = "";
  // The place the frame was dragged to belongs to the cover that went away.
  focus = null;
  zoom = 1;
  cropZoom.value = "1";
  aspect = 1;
  cropAspect.value = "1";
  drawCrop();
}

/**
 * The cover to draw with, as soon as the pack is read: the one it carries itself,
 * or the one a catalogue has for the book it names. A cover the user picked is
 * never replaced by a suggestion, and a newer pack cancels an answer still on its way.
 */
async function suggestCover() {
  const job = ++coverJob;
  if (cover) return;
  let book = null;
  let found = { bitmap: null };
  let carried = null;
  let own = null;
  try {
    const entries = await packEntries();
    // A story carries the picture its own cards were drawn over, and a DAISY pack
    // can ship the print book's cover as one of its own files: neither needs asking.
    carried = findStoryCover(entries);
    own = carried ?? inPack(entries);
    if (!own) showSearching();
    book = extractBook(entries, cut);
    found = own ? { bitmap: await coverBitmap(own) } : await findCover(book, location.href);
  } catch {
    found = { bitmap: null };
  }
  // Called off, or a newer pack took over: this answer is an old one.
  if (job !== coverJob) return;
  // A cover picked while the lookup ran wins over the suggestion, but either way
  // this lookup is over and the waiting goes away.
  showSearchDone();
  // The words the lookup asked with land in the two boxes, whether or not it found
  // anything: they are the words to correct when it did not.
  if (book) fillCoverWords(book);
  if (cover) return;
  // The service names are its own, so they are not translated, only appended. A
  // story's own cover needs no saying: it is the picture its cards were drawn over.
  if (own) {
    if (!carried) log(t("cover_pack"));
  } else {
    log(found.bitmap ? `${t("cover_found")} (${found.source})` : t("cover_none"));
  }
  if (found.bitmap) setCover(found.bitmap, true, Boolean(carried), Boolean(own));
}

/**
 * The picture a link typed in the box holds. The box is left as it was typed, and
 * the link is remembered, so the same one is not fetched twice for one pack.
 */
async function useCoverLink() {
  const link = coverUrl.value.trim();
  if (!/^https?:\/\//.test(link) || link === coverLink) return;
  coverLink = link;
  const bitmap = await loadCoverUrl(link, location.href);
  if (bitmap) setCover(bitmap);
  else log(t("log_cover_url"));
}

function showSearching() {
  coverSpinner.hidden = false;
  coverSearching.hidden = false;
  coverStop.hidden = false;
}

function showSearchDone() {
  coverSpinner.hidden = true;
  coverSearching.hidden = true;
  coverStop.hidden = true;
}

/**
 * Call the lookup off. It is already running and cannot be recalled, so it is
 * stopped by number: the answer it posts carries the number the ask started with,
 * and raising the current number makes that answer an old one.
 */
function stopCoverSearch() {
  coverJob += 1;
  showSearchDone();
  log(t("cover_stopped"));
}

/**
 * The two words typed in the boxes, asked of the same services the pack's own
 * metadata is asked of. A title the pack got wrong - a folder name, a producer's
 * truncation - is corrected here rather than left to a browser search.
 */
async function searchCoverWords() {
  const title = coverTitle.value.trim();
  if (!title) return;
  const job = ++coverJob;
  showSearching();
  let found = { bitmap: null };
  try {
    found = await findCover({ title, author: coverAuthor.value.trim() }, location.href);
  } catch {
    found = { bitmap: null };
  }
  if (job !== coverJob) return;
  showSearchDone();
  log(found.bitmap ? `${t("cover_found")} (${found.source})` : t("cover_none"));
  if (found.bitmap) setCover(found.bitmap, true);
}

function partSeconds(chapter) {
  return chapter.segments.reduce((sum, part) => sum + Math.max(0, (part.end ?? 0) - (part.begin ?? 0)), 0);
}

function formatSeconds(seconds) {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/**
 * The chapters a sentence-cut book is made of: its parts in the order they play,
 * grouped by the chapter each was read under. Dropping one leaves out every
 * sentence it owns, which is what a listener trims a book with.
 */
function chapterRows(parts) {
  const rows = [];
  parts.forEach((part, index) => {
    const last = rows[rows.length - 1];
    if (last && last.chapter === part.chapter) {
      last.numbers.push(index + 1);
      last.seconds += partSeconds(part);
      return;
    }
    rows.push({
      chapter: part.chapter,
      numbers: [index + 1],
      title: part.chapterTitle || `Part ${rows.length + 1}`,
      seconds: partSeconds(part),
    });
  });
  return rows;
}

/**
 * The parts the pack was cut into, each with a box to leave it out. The numbers
 * belong to the chosen level, so changing level redraws the list and forgets the
 * parts left out of the old one. At the sentence level the boxes are the chapters:
 * a book cut to sentences runs to thousands of parts, and no one trims it one
 * sentence at a time.
 */
async function showParts() {
  if (!source) return;
  dropped.clear();
  partsAll.hidden = true;
  partsList.textContent = "";
  try {
    const { chapters } = extractBook(await packEntries(), cut);
    previewCard = { count: chapters.length, title: chapters[0]?.title ?? "" };
    drawCrop();
    const rows =
      cut === "sentence"
        ? chapterRows(chapters)
        : chapters.map((chapter, index) => ({ numbers: [index + 1], title: chapter.title, seconds: partSeconds(chapter) }));
    if (rows.length > LISTED_BOXES) {
      partsNote.textContent = t("parts_too_many", { n: chapters.length });
      partsBox.hidden = false;
      return;
    }
    partsNote.textContent = "";
    rows.forEach((row, index) => {
      const line = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = true;
      box.addEventListener("change", () => {
        for (const number of row.numbers) {
          if (box.checked) dropped.delete(number);
          else dropped.add(number);
        }
        partsAll.hidden = dropped.size === 0;
      });
      const title = document.createElement("span");
      title.textContent = `${index + 1}. ${row.title}`;
      const length = document.createElement("span");
      length.className = "muted";
      length.textContent = formatSeconds(row.seconds);
      line.append(box, title, length);
      partsList.append(line);
    });
    partsBox.hidden = false;
  } catch {
    previewCard = null;
    partsBox.hidden = true;
  }
}

function keepAllParts() {
  for (const box of partsList.querySelectorAll("input")) box.checked = true;
  dropped.clear();
  partsAll.hidden = true;
}

/** The two search links carry the author and the title typed in the boxes; with
    nothing typed, they carry the name the pack was uploaded under. */
function showCoverSearch(fallback = "") {
  const words = [coverAuthor.value.trim(), coverTitle.value.trim()].filter(Boolean).join(" ") || fallback;
  const links = searchUrls(words);
  searchDdg.href = links.ddg;
  searchGoogle.href = links.google;
  searchDdg.hidden = !words;
  searchGoogle.hidden = !words;
  // The app's own search needs a title: the catalogues it asks answer by words.
  searchApp.hidden = !coverTitle.value.trim();
}

function showSummary(story) {
  const parts = story.book.chapters;
  const listed = parts.slice(0, LISTED_PARTS).map((part, index) => `${index + 1}. ${part.title}`).join("\n");
  const more = parts.length > LISTED_PARTS ? `\n${t("summary_more", { n: parts.length - LISTED_PARTS })}` : "";
  summary.textContent = `${story.dirName}\n${t("log_chapters", { n: parts.length })}\n${listed}${more}`;
  summary.hidden = false;
  fillCoverWords(story.book);
}

/** The words a book is known by, left in the two boxes so a search can be asked
    again with them corrected. Only the boxes no one typed in are filled. */
function fillCoverWords(book) {
  if (!coverTitle.value.trim()) {
    coverTitle.value = book.title || "";
    autoTitle = coverTitle.value;
  }
  if (!coverAuthor.value.trim() && book.author) {
    coverAuthor.value = book.author;
    autoAuthor = coverAuthor.value;
  }
  showCoverSearch();
}

function clearResult() {
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  downloadUrl = null;
  downloadLink.hidden = true;
  downloadLink.removeAttribute("href");
}

/** Everything a build reads from the page. Two builds with the same key write the
    same story, so the second one is not worth waiting for. */
function settingsKey() {
  return JSON.stringify([
    coverStamp,
    cut,
    format,
    zoom,
    focus,
    aspect,
    negative,
    contrast,
    luminosity,
    captionsOn(),
    captionsUpperOn(),
    lang,
    cards.title,
    cards.chapter,
    cards.number,
    cards.total,
    cards.word,
    cards.count,
    cards.audio,
    cards.seconds,
    cards.numberAt,
    cards.titleAt,
    cards.titleBig,
    [...dropped].sort((a, b) => a - b),
  ]);
}

// Every Flam pack runs on the same story runtime, so the page fetches it once and
// reuses it for each pack it builds.
let runtime = null;
async function runtimeFiles() {
  if (!runtime) runtime = await flamRuntime();
  return runtime;
}

/** The story and the archive the chosen player takes. */
async function buildPack() {
  bar.hidden = false;
  bar.value = 0;

  const entries = await packEntries();
  log(t("log_files", { n: entries.length }));
  const progress = (label, done, total) => {
    bar.value = done / total;
    log(label);
  };
  const spoken = async (number, count) => {
    if (cards.audio === "off") return null;
    const voice = await cardAudio(cardLanguage(), number, {
      word: cards.word,
      count: cards.count ? count : null,
    });
    if (voice === null) log(t("log_card_silent", { n: number }));
    return voice;
  };
  // A pack of audio alone has no cards and no story graph, so it is written on its own.
  const story =
    format === "mp3"
      ? await buildPlaylistZip(entries, progress, {
          cut,
          drop: [...dropped],
          t: (key) => t(key),
          cardAudio: spoken,
        })
      : format === "daisy2"
        ? await buildDaisyZip(entries, progress, { cut, drop: [...dropped], version: VERSION })
        : format === "daisy3"
          ? await buildDaisy3Zip(entries, progress, { cut, drop: [...dropped], version: VERSION })
          : await buildStoryZip(entries, silentMp3, progress, {
              pack: source.name,
              cover,
              carried: coverCarried,
              coverOwn,
              zoom,
              focus,
              aspect,
              cut,
              drop: [...dropped],
              player: format,
              // The plain Lunii screen has no colour: its cards go to its own sixteen
              // greys. A commercial `.pk` keeps each picture's own sixteen colours.
              style: format === "lunii" ? "bw" : "colour",
              negative,
              contrast,
              luminosity,
              captions: captionsOn(),
              captionsUpper: captionsUpperOn(),
              cardTitle: cards.title,
              cardTitleBig: cards.titleBig,
              cardNumberAt: cards.numberAt,
              cardTitleAt: cards.titleAt,
              t: (key) => t(key),
              cardLabel,
              cardAudio: spoken,
              cardAudioSource: cards.audio,
              cardSeconds: cards.seconds,
              autoplay,
              pauseAfter,
              chapterWords: chapterWords(cardLanguage()),
            });

  // One archive, for the player chosen: a Lunii takes the STUdio form of the same
  // story, or the layout its card keeps itself; the Flam takes the Telmi archive the
  // launcher imports, or the `.plain.pk` its own card holds; and a Merlin card holds
  // no story graph at all — only the files and the playlist that names them.
  let name = `${story.dirName}-${format}.zip`;
  let bytes = story.zip;
  if (format === "lunii") {
    name = `${story.dirName}-lunii.zip`;
    bytes = await buildStudioZip(story);
  } else if (format === "lunii-pk") {
    name = packName(story.metadata.title, story.metadata.uuid);
    bytes = await buildPlainPk(story, { picture: rle4Bitmap });
  } else if (format === "flam-pk") {
    const pack = await buildFlamPk(story, { runtime: await runtimeFiles() });
    name = pack.name;
    bytes = pack.bytes;
    if (pack.replaced.size) {
      log(t("log_flam_fonts", { n: pack.replaced.size, chars: replacedText(pack.replaced) }));
    }
  } else if (format === "merlin") {
    name = `${story.dirName}-merlin.zip`;
    bytes = await writeZip(await buildMerlinFiles(story, { picture: squareJpeg, titles: story.titles }));
    log(t("log_merlin_beta"));
  }

  showSummary(story);
  return { name, bytes };
}

function offer(name, bytes) {
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  downloadUrl = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
  downloadLink.href = downloadUrl;
  downloadLink.download = name;
  downloadLink.hidden = false;
  bar.value = 1;
  log(t("log_ready", { name }));
  // The button asked for the file, so it arrives without a second click. The
  // link stays on screen in case the browser wants one.
  downloadLink.click();
}

/** Write the built pack onto the card, the way the window's own installer does. */
function installOnCard(card, pack) {
  if (sendTo === "flam") return installFlam(pack, card);
  if (sendTo === "merlin") return installMerlin(pack, card);
  return installLunii(pack, card);
}

/**
 * One action: build the story for the chosen player and hand it over — as a file, or
 * onto the card when a card was asked for.
 *
 * The card's folder is asked for on the click itself, before anything is built: a
 * browser lets a page open one only while it is still handling that click, and a story
 * takes seconds to build.
 */
async function saveStory() {
  if (!source) return;
  saveButton.disabled = true;
  clearResult();
  const card = sendTo ? await pickCard() : null;
  try {
    // A link still held by the box is fetched before anything is built: a story
    // built without the cover the user just pasted would be out of date at once.
    await useCoverLink();
    await coverLookup;
    const pack = tested && tested.key === settingsKey() ? tested : await buildPack();
    if (pack === tested) log(t("test_reuse"));
    if (!sendTo) {
      offer(pack.name, pack.bytes);
    } else if (card) {
      const folder = await installOnCard(card, pack);
      bar.value = 1;
      log(t("log_card_written", { name: pack.name, folder }));
    } else if (card === undefined) {
      log(t("log_card_no_browser"));
      offer(pack.name, pack.bytes);
    } else {
      bar.hidden = true;
      log(t("log_card_cancelled"));
    }
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
    bar.hidden = true;
  } finally {
    saveButton.disabled = false;
  }
}

/**
 * Ask where the story should go, build it, write it there, and only then open the
 * player over the page. The save dialog is asked for on the click itself: a browser
 * lets a page open one only while it is still handling that click, and a story takes
 * seconds to build.
 */
async function testStory() {
  if (!source) return;
  testButton.disabled = true;
  clearResult();
  // A story meant for a card is not a file to be saved somewhere: the player is what
  // the user wants here, so no box is asked for.
  const target = sendTo ? undefined : await saveTarget();
  if (target === null) {
    testButton.disabled = false;
    return;
  }
  try {
    await useCoverLink();
    await coverLookup;
    const key = settingsKey();
    const pack = tested && tested.key === key ? tested : await buildPack();
    tested = { key, ...pack };
    if (target) {
      await writeFile(target, pack);
      bar.value = 1;
      log(t("log_ready", { name: target.name }));
    } else {
      offer(pack.name, pack.bytes);
    }
    openPlayer(pack);
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
    bar.hidden = true;
  } finally {
    testButton.disabled = false;
  }
}

/**
 * Where the story should be written, as a file handle the page can write to.
 * null: the user backed out of the dialog. undefined: this browser cannot ask, so
 * the story goes to its own download folder instead.
 */
async function saveTarget() {
  if (typeof window.showSaveFilePicker !== "function") return undefined;
  const base = source.name.replace(/\.[^.]+$/, "") || "story";
  try {
    return await window.showSaveFilePicker({
      suggestedName:
        format === "lunii-pk" || format === "flam-pk" ? `${base}.pk` : `${base}-${format}.zip`,
    });
  } catch (error) {
    if (error.name === "AbortError") return null;
    return undefined;
  }
}

async function writeFile(handle, pack) {
  const file = await handle.createWritable();
  await file.write(new Blob([pack.bytes], { type: "application/zip" }));
  await file.close();
}

// The stories a card holds.

// The card this panel was asked to read, and which machine it is a card of.
let card = null;
let cardStories = [];
let cardTicked = [];
let cardBoxes = [];
// The line an answer left under the list. A redraw brings the card's own count back, so
// a refusal has to be held here or it vanishes the moment the list is drawn again.
let cardHeld = "";

/** A disk size the way a file list writes one: 940 KB, 12.4 MB. */
function sizeText(bytes) {
  let value = Number(bytes);
  for (const unit of ["B", "KB", "MB", "GB"]) {
    if (value < 1024) return `${value.toFixed(unit === "MB" || unit === "GB" ? 1 : 0)} ${unit}`;
    value /= 1024;
  }
  return `${value.toFixed(1)} TB`;
}

/** The machine a pack's own name says it was written for, or null when its name says nothing. */
function packMachine(name) {
  const lowered = name.toLowerCase();
  if (lowered.includes(".flam.")) return "flam";
  if (lowered.includes(".lunii.")) return "lunii";
  if (lowered.endsWith("-merlin.zip")) return "merlin";
  return null;
}

function reportNames(read) {
  if (read.official === 0 && read.community === 0) log(t("story_names_failed"));
  else log(t("story_names_found", { official: read.official, community: read.community }));
}

function drawNames() {
  const [total, written] = count();
  namesCount.textContent = total
    ? t("story_names_count", { names: total, written: written.slice(0, 10) })
    : t("story_names_none");
}

/** Ask which card to read. null: the user backed out, or this browser cannot ask at all. */
async function readCard() {
  const root = await pickCard();
  if (root === undefined) {
    log(t("log_card_no_browser"));
    return null;
  }
  if (root === null) return null;
  const machine = await cardMachine(root);
  if (machine === null) {
    cardHeld = t("stories_not_card");
    return null;
  }
  return { root, machine };
}

/** The card's own stories, named by the card where it can and by the story lists where it cannot. */
async function loadCardStories() {
  await ensure();
  drawNames();
  const named = names(lang);
  const listed = sources();
  // A Merlin card holds its stories as records of its own menu, which nothing here reads
  // back — the window offers the same card as a send target only.
  cardStories =
    card.machine === "flam"
      ? await flamStories(card.root, named, listed)
      : card.machine === "merlin"
        ? []
        : await luniiStories(card.root, named, listed);
  cardTicked = cardStories.map(() => true);
  drawCardStories();
}

async function readCardStories() {
  cardHeld = "";
  cardWork(true);
  try {
    const picked = await readCard();
    if (picked === null) {
      cardStories = [];
      cardTicked = [];
      return;
    }
    card = picked;
    await loadCardStories();
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
  } finally {
    cardWork(false);
    drawCardStories();
  }
}

function drawCardStories() {
  storiesList.textContent = "";
  cardBoxes = [];
  storiesList.hidden = storiesHead.hidden = cardStories.length === 0;
  storiesSave.hidden = storiesDelete.hidden = storiesAllRow.hidden = card === null || cardStories.length === 0;
  storiesPack.disabled = card === null;
  // A Merlin card reads the export the page wrote, not a `.pk`.
  storiesPack.accept = card !== null && card.machine === "merlin" ? ".zip" : ".pk";
  storiesDrop.hidden = card === null;
  storiesAll.checked = cardStories.length > 0 && cardTicked.every(Boolean);
  if (card === null) {
    storiesNote.textContent = cardHeld;
    return;
  }
  const machine = t(`machine_${card.machine}`);
  if (cardStories.length === 0) {
    storiesNote.textContent =
      cardHeld || t(card.machine === "merlin" ? "stories_no_readback" : "stories_empty", { machine });
    return;
  }
  storiesNote.textContent = cardHeld || t("stories_count", { n: cardStories.length, machine });
  cardStories.forEach((story, index) => {
    const line = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = cardTicked[index];
    box.addEventListener("change", () => {
      cardTicked[index] = box.checked;
      storiesAll.checked = cardTicked.every(Boolean);
    });
    const title = document.createElement("span");
    title.textContent = story.title || t("stories_unknown");
    const origin = document.createElement("span");
    origin.textContent = t(STORY_ORIGINS.includes(story.origin) ? `origin_${story.origin}` : "origin_unknown");
    const uuid = document.createElement("span");
    uuid.textContent = story.uuid;
    const size = document.createElement("span");
    size.textContent = sizeText(story.bytes);
    line.append(box, title, origin, uuid, size);
    storiesList.append(line);
    cardBoxes.push(box);
  });
}

/** The tick above the list is the state of every line at once. */
function tickAllStories() {
  cardTicked = cardStories.map(() => storiesAll.checked);
  for (const box of cardBoxes) box.checked = storiesAll.checked;
}

/** The card's buttons, held while the card is at work and given back when it is done. */
function cardWork(busy) {
  storiesRead.disabled = storiesSave.disabled = storiesPack.disabled = storiesDelete.disabled = busy;
}

/** The ticked stories, each written out as a pack, into a folder the user picks. */
async function saveCardStories() {
  if (card === null) return;
  const chosen = cardStories.filter((story, index) => cardTicked[index]);
  if (chosen.length === 0) {
    log(t("stories_none"));
    return;
  }
  if (!canWriteCard()) {
    log(t("log_card_no_browser"));
    return;
  }
  let folder;
  try {
    folder = await globalThis.window.showDirectoryPicker({ mode: "readwrite" });
  } catch {
    return;
  }
  cardWork(true);
  const failed = [];
  let written = 0;
  try {
    for (const [index, story] of chosen.entries()) {
      const name = story.title || t("stories_unknown");
      storiesNote.textContent =
        chosen.length === 1
          ? t("stories_saving_one", { story: name })
          : t("stories_saving", { story: name, n: index + 1, total: chosen.length });
      // One story the card's keys cannot open is refused on its own: the rest are still saved.
      try {
        const pack =
          card.machine === "flam"
            ? await saveFlamStory(card.root, story.uuid, async (unpacked) => {
                // A story the store sold is written in the store's own scripts, which only
                // that card's player can run, so it is read back into our graph first.
                storiesNote.textContent = t("stories_rewriting", { story: name });
                // The rebuilt cards are lettered as the desktop letters them: the word for the
                // part, its number and its total, in the language the page speaks.
                const label = (number, total) => text(cardLanguage(), "card_label", { n: number, total });
                return rewriteFlamStory(unpacked, { runtime: await runtimeFiles(), silentMp3, cardLabel: label });
              })
            : await saveLuniiStory(card.root, story.uuid, story.title);
        await writeFile(await folder.getFileHandle(pack.name, { create: true }), pack);
        log(t("stories_saved_one", { pack: pack.name }));
        written += 1;
      } catch (error) {
        failed.push(`${name}: ${error.message ?? error}`);
        log(failed.at(-1));
      }
    }
    cardHeld = failed.length ? failed[0] : t("stories_saved", { n: written, name: folder.name });
    log(cardHeld);
  } finally {
    cardWork(false);
    drawCardStories();
  }
}

/**
 * The ticked stories, taken off the card.
 *
 * Asked first, the way the window asks: this is the one action here the page cannot undo
 * afterwards - only a pack saved off the card earlier can put a story back on it. One story
 * the card will not give up is refused on its own, and the list is read off the card again
 * at the end, so what is left on it is what the page shows.
 */
async function deleteCardStories() {
  if (card === null) return;
  const chosen = cardStories.filter((story, index) => cardTicked[index]);
  if (chosen.length === 0) {
    log(t("stories_none"));
    return;
  }
  const machine = t(`machine_${card.machine}`);
  if (!globalThis.window.confirm(t("stories_delete_ask", { n: chosen.length, machine }))) return;
  cardWork(true);
  const failed = [];
  let gone = 0;
  try {
    for (const [index, story] of chosen.entries()) {
      const name = story.title || t("stories_unknown");
      storiesNote.textContent =
        chosen.length === 1
          ? t("stories_deleting_one", { story: name })
          : t("stories_deleting", { story: name, n: index + 1, total: chosen.length });
      // One story the card will not give up is refused on its own: the rest still go.
      try {
        await (card.machine === "flam" ? deleteFlamStory(card.root, story.uuid) : deleteLuniiStory(card.root, story.uuid));
        gone += 1;
      } catch (error) {
        failed.push(`${name}: ${error.message ?? error}`);
        log(failed.at(-1));
      }
    }
    const answer = t("stories_deleted", { n: gone, machine });
    log(answer);
    cardHeld = failed.length ? failed[0] : answer;
    await loadCardStories();
  } catch (error) {
    cardHeld = t("log_error", { message: error.message ?? error });
    log(cardHeld);
  } finally {
    cardWork(false);
    drawCardStories();
  }
}

/**
 * Packs from the disk, written onto the card one after the other.
 *
 * A pack the card cannot take - one named for another machine, or not an archive that card
 * reads - is refused on its own, the way the window refuses it, and the rest are still sent.
 * A Merlin card holds no story graph, so what goes onto it is the export the page wrote,
 * not a `.pk`.
 */
async function sendCardPacks(files) {
  if (card === null) {
    log(t("stories_no_card"));
    return;
  }
  cardHeld = "";
  const machine = t(`machine_${card.machine}`);
  const wanted = card.machine === "merlin" ? ".zip" : ".pk";
  const accepted = [];
  for (const file of files) {
    const named = packMachine(file.name);
    if (!file.name.toLowerCase().endsWith(wanted) || (named !== null && named !== card.machine)) {
      cardHeld = t("stories_wrong_format", { pack: file.name, machine });
      log(cardHeld);
      continue;
    }
    accepted.push(file);
  }
  if (accepted.length === 0) {
    drawCardStories();
    return;
  }
  cardWork(true);
  try {
    const folders = [];
    for (const file of accepted) {
      storiesNote.textContent = t("stories_sending", { pack: file.name });
      const pack = { name: file.name, bytes: new Uint8Array(await file.arrayBuffer()) };
      const folder =
        card.machine === "flam"
          ? await installFlam(pack, card.root)
          : card.machine === "merlin"
            ? await installMerlin(pack, card.root)
            : await installLunii(pack, card.root);
      folders.push(folder);
      log(t("stories_sent", { name: folder }));
    }
    cardHeld =
      folders.length === 1
        ? t("stories_sent", { name: folders[0] })
        : t("stories_sent_many", { n: folders.length });
    await loadCardStories();
  } catch (error) {
    cardHeld = t("log_error", { message: error.message ?? error });
    log(cardHeld);
  } finally {
    cardWork(false);
    drawCardStories();
  }
}

async function updateStoryNames() {
  namesUpdate.disabled = true;
  namesCount.textContent = t("story_names_updating");
  try {
    reportNames(await refresh());
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
  } finally {
    namesUpdate.disabled = false;
    drawNames();
  }
}

function startStories() {
  storiesRead.addEventListener("click", readCardStories);
  storiesAll.addEventListener("change", tickAllStories);
  storiesSave.addEventListener("click", saveCardStories);
  storiesDelete.addEventListener("click", deleteCardStories);
  storiesPack.addEventListener("change", () => {
    const files = [...storiesPack.files];
    storiesPack.value = "";
    if (files.length) sendCardPacks(files);
  });
  storiesDrop.addEventListener("dragover", (event) => {
    event.preventDefault();
    storiesDrop.classList.add("over");
  });
  storiesDrop.addEventListener("dragleave", () => storiesDrop.classList.remove("over"));
  storiesDrop.addEventListener("drop", (event) => {
    event.preventDefault();
    storiesDrop.classList.remove("over");
    const files = [...event.dataTransfer.files];
    if (files.length) sendCardPacks(files);
  });
  namesUpdate.addEventListener("click", updateStoryNames);
  drawNames();
  // Both lists are read the first time the page is opened, so a card is named afterwards
  // without the network; only the button above asks for them again.
  ensure().then((read) => {
    // A page opened with no network says nothing: the button reports when it is used.
    if (read === null || (read.official === 0 && read.community === 0)) return;
    reportNames(read);
    drawNames();
  });
}

/** The player, opened over the converter with the story it plays already built. */
function openPlayer(pack) {
  playing = pack;
  testFrame.src = "./emulator.html?test=1";
  testPlayer.showModal();
}

function send() {
  testFrame.contentWindow.postMessage(
    { type: "daisy2telmi-story", name: playing.name, bytes: playing.bytes },
    location.origin,
  );
}

// The player asks for the story it was opened to play, so nothing is uploaded and
// nothing is read back from the file it was just written. It asks as soon as it is
// loaded, which is usually before the story has been built.
window.addEventListener("message", (event) => {
  if (event.origin !== location.origin || !playing || event.source !== testFrame.contentWindow) return;
  if (event.data?.type === "daisy2telmi-ask") send();
  else if (event.data?.type === "daisy2telmi-close") testPlayer.close();
});

testPlayer.addEventListener("close", () => {
  playing = null;
  // A frame left loaded keeps playing the story it was handed.
  testFrame.src = "about:blank";
});

/** The pack read once: the cut levels need its outline, and the conversion needs the same files. */
function packEntries() {
  source.entries ??= source.loader();
  return source.entries;
}

/**
 * Open the cut levels this pack can cut at, once its outline has been read.
 * The counts come from the pack's own table of contents and its synced marks,
 * never from its audio, so a level the pack has nothing to cut at stays shut.
 */
async function openCutLevels() {
  for (const input of cutInputs) input.disabled = true;
  try {
    const entries = await packEntries();
    const books = CUT_LEVELS.map((level) => extractBook(entries, level));
    const choices = cutChoices(books.map((book) => book.chapters.length));
    if (!choices.includes(cut)) {
      cut = choices[Math.min(CUT_LEVELS.indexOf(cut), choices.length - 1)];
      remember(STORED_CUT, cut);
    }
    cutLevels = choices;
    showBookLanguage(books[CUT_LEVELS.indexOf(cut)] ?? books[0]);
    for (const input of cutInputs) {
      input.disabled = !choices.includes(input.value);
      input.checked = input.value === cut;
    }
    showCaptions();
    log(t("log_cut_levels", { levels: choices.map((level) => t(`cut_${level}`)).join(", ") }));
    await showParts();
  } catch (error) {
    log(t("log_error", { message: error.message ?? error }));
  }
}

/**
 * The language the book's cards will be written and spoken in, read off the pack as
 * soon as it is opened: its own metadata first, then the text it carries, then the
 * page's language — which is all that is left when a pack is audio alone. A language
 * the user pinned on the cards row stands over all three.
 */
function showBookLanguage(book) {
  const found = storyLanguage(book.language, languageSample(book), lang);
  bookLang = found.code;
  if (cardLang) {
    log(t("log_card_language", { language: NAMES[cardLang], source: t("source_pinned") }));
  } else {
    const source =
      found.source === "declared"
        ? t("source_declared", { declared: book.language.trim() })
        : t(`source_${found.source}`);
    log(t("log_card_language", { language: NAMES[found.code], source }));
  }
  showCardLanguage();
}

function setSource(name, loader) {
  // The cover and the book's name a lookup gave belong to the pack they were
  // looked up for; everything else the page holds is the user's own setting and stays.
  if (coverAuto) clearCover();
  if (coverTitle.value === autoTitle) coverTitle.value = "";
  if (coverAuthor.value === autoAuthor) coverAuthor.value = "";
  autoTitle = autoAuthor = "";
  coverLink = "";
  source = { name, loader, entries: null };
  // A pack that is not the one a test played cannot be the story that test showed.
  tested = null;
  // The last book's language says nothing about this one; the row goes back to
  // naming the page's own until this pack has been read.
  bookLang = null;
  showCardLanguage();
  saveButton.disabled = false;
  testButton.disabled = false;
  showCardSeconds();
  clearResult();
  // A dropped part is a number in one book's part list, and the Save button is
  // live again before the new pack's list has been read: clear them here, not in
  // the redraw that follows.
  dropped.clear();
  previewCard = null;
  partsBox.hidden = true;
  logView.textContent = "";
  packLabel.textContent = t("pack_loaded", { name });
  packLabel.hidden = false;
  showCoverSearch(name.replace(/\.[^.]+$/, ""));
  log(t("log_loaded", { name }));
  openCutLevels();
  coverLookup = suggestCover();
}

async function entriesFromZip(file) {
  return readZip(new Uint8Array(await file.arrayBuffer()));
}

async function entriesFromFolder(fileList) {
  const entries = [];
  for (const file of fileList) {
    entries.push({
      name: file.webkitRelativePath || file.name,
      data: new Uint8Array(await file.arrayBuffer()),
    });
  }
  return entries;
}

drop.addEventListener("dragover", (event) => {
  event.preventDefault();
  drop.classList.add("over");
});
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", async (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  const file = event.dataTransfer.files[0];
  if (!file) return;
  if (!/\.(zip|epub|pk)$/.test(file.name.toLowerCase())) {
    log(t("log_drop_zip"));
    return;
  }
  setSource(file.name, () => entriesFromZip(file));
});

picker.addEventListener("change", () => {
  const file = picker.files[0];
  if (file) setSource(file.name, () => entriesFromZip(file));
});

folderPicker.addEventListener("change", () => {
  if (folderPicker.files.length) setSource(`${folderPicker.files.length} files`, () => entriesFromFolder(folderPicker.files));
});

coverPicker.addEventListener("change", async () => {
  const file = coverPicker.files[0];
  if (!file) return;
  const bitmap = await loadCoverFile(file);
  if (bitmap) setCover(bitmap);
  else log(t("log_cover_bad"));
  coverPicker.value = "";
});

// The link is asked for as the box is left — Enter, or the next field — the way
// the desktop window reads its Image box.
coverUrl.addEventListener("change", useCoverLink);

coverClear.addEventListener("click", clearCover);
coverAuthor.addEventListener("input", () => showCoverSearch());
coverTitle.addEventListener("input", () => showCoverSearch());
coverStop.addEventListener("click", stopCoverSearch);
searchApp.addEventListener("click", searchCoverWords);
partsAll.addEventListener("click", keepAllParts);
saveButton.addEventListener("click", saveStory);
testButton.addEventListener("click", testStory);

startLanguage();
startFormat();
startNegative();
startCaptions();
startCut();
startPause();
startCards();
startCardLanguage();
startCrop();
startStories();
