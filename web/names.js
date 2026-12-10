// The names a card's stories have in the stores that sold them.
// Port of src/daisy2telmi/story_names.py.
//
// A card names its stories by uuid. A Flam keeps a title in the ciphered `info` of a story
// this tool wrote, and nothing readable for the ones its own store put there; a Lunii keeps
// no title for any story. The two lists the stores answer with are kept in this browser, so
// a card is named offline afterwards, and asked for again every three days.
//
// Both stores answer a browser as openly as they answer the Lunii app: each sends
// `access-control-allow-origin: *`, and the packs call preflights the two extra headers
// before it takes them. Nothing leaves this tab but the request for a list.

const TOKEN_URL = "https://server-auth-prod.lunii.com/guest/create";
const OFFICIAL_URL = "https://server-data-prod.lunii.com/v2/packs";
const COMMUNITY_URL = "https://raw.githubusercontent.com/o-daneel/Lunii.QT/master/res/unofficial.json";
const CACHE_KEY = "daisy2telmi.story_names";
export const SOURCES = ["official", "community"];
// The store adds stories and the community list is edited in the open, so a copy older than
// this is asked for again the next time a card is read. Each visitor's own browser asks the
// two stores itself, so this is one request per visitor, not one per page.
const AGE = 3 * 24 * 3600 * 1000;

// The stores name their titles by their own locale codes. Each of this page's languages
// gets the ones it can read, in the order it should take them.
const LOCALES = {
  en: ["en_US", "en_GB"],
  fr: ["fr_FR", "fr_CA"],
  de: ["de_DE"],
  es: ["es_ES", "es_MX"],
  it: ["it_IT"],
  nl: ["nl_NL", "nl_BE"],
  pt: ["pt_BR", "pt_PT"],
};

const ask = (...args) => globalThis.fetch(...args);

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // A blocked or full localStorage only costs the names it held.
  }
}

async function json(url, headers, fetchText) {
  const response = await fetchText(url, { headers: { Accept: "application/json", ...headers } });
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return JSON.parse(await response.text());
}

/** The store's own catalogue: one entry per pack, each with a title per language it is sold in. */
async function official(fetchText) {
  const token = (await json(TOKEN_URL, {}, fetchText)).response.token.server;
  const body = await json(OFFICIAL_URL, { "X-AUTH-TOKEN": token, "Application-Sender": "luniistore_desktop" }, fetchText);
  const found = {};
  for (const entry of Object.values(body.response ?? {})) {
    const uuid = String(entry.uuid ?? "").toLowerCase();
    const locales = {};
    for (const [code, info] of Object.entries(entry.localized_infos ?? {})) {
      const title = String(info?.title ?? "").trim();
      if (title) locales[code] = title;
    }
    const title = String(entry.title ?? "").trim() || Object.values(locales)[0] || "";
    if (uuid && title) found[uuid] = { title, locales };
  }
  return found;
}

/** The list the Lunii.QT project keeps for stories no store sells. */
async function community(fetchText) {
  const found = {};
  for (const entry of Object.values(await json(COMMUNITY_URL, {}, fetchText))) {
    const uuid = String(entry.uuid ?? "").toLowerCase();
    const title = String(entry.title ?? "").trim();
    if (uuid && title) found[uuid] = { title };
  }
  return found;
}

const FETCHERS = { official, community };

function saved() {
  try {
    const raw = JSON.parse(read(CACHE_KEY));
    return raw && typeof raw === "object" ? raw : {};
  } catch {
    return {};
  }
}

/** uuid -> its entry, whatever the lists gave for it. */
export function load() {
  const out = {};
  for (const [uuid, entry] of Object.entries(saved().names ?? {})) {
    if (entry && typeof entry === "object" && entry.title) out[uuid.toLowerCase()] = entry;
  }
  return out;
}

/** How many names this browser holds, and when the lists were last read. */
export function count() {
  return [Object.keys(load()).length, String(saved().written ?? "")];
}

/**
 * Both lists, merged into what is already held.
 *
 * A store that cannot be reached leaves the entries it gave before, so a card is no less
 * named after a run with no network; a run that answered nothing leaves nothing written, so
 * the next start asks again rather than keeping an empty list.
 */
export async function refresh(fetchText = ask) {
  const names = load();
  const counts = {};
  for (const source of SOURCES) {
    try {
      const found = await FETCHERS[source](fetchText);
      counts[source] = Object.keys(found).length;
      for (const [uuid, entry] of Object.entries(found)) {
        const held = names[uuid];
        const merged = { ...held, ...entry };
        // A story the store sells stays the store's own even where the community list is
        // the one whose title is shown.
        merged.source = source === "official" ? "official" : held?.source || source;
        names[uuid] = merged;
      }
    } catch {
      counts[source] = 0;
    }
  }
  if (SOURCES.some((source) => counts[source] > 0)) {
    write(CACHE_KEY, JSON.stringify({ written: new Date().toISOString(), names }));
  }
  return counts;
}

/** Whether this browser's copy is older than AGE, or does not say when it was read. */
function stale() {
  const written = Date.parse(String(saved().written ?? ""));
  return Number.isNaN(written) || Date.now() - written > AGE;
}

/** Read both lists when this browser holds nothing, or holds a copy older than AGE. */
export async function ensure(fetchText = ask) {
  return read(CACHE_KEY) === null || stale() ? refresh(fetchText) : null;
}

/** uuid -> which list names it: "official", "community", or nothing when neither has it. */
export function sources() {
  const out = {};
  for (const [uuid, entry] of Object.entries(load())) out[uuid] = String(entry.source ?? "");
  return out;
}

/** uuid -> title, in the language asked for wherever a store has one for it. */
export function names(language) {
  const wanted = LOCALES[language ?? ""] ?? [];
  const out = {};
  for (const [uuid, entry] of Object.entries(load())) {
    const locales = entry.locales ?? {};
    let title = "";
    for (const code of wanted) {
      if (locales[code]) {
        title = locales[code];
        break;
      }
    }
    out[uuid] = title || String(entry.title);
  }
  return out;
}
