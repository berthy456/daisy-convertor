// Writing a story onto the card itself: the ciphering the device does, done here.
// Port of src/daisy2telmi/flam_device.py, src/daisy2telmi/lunii_device.py and
// src/daisy2telmi/merlin_device.py.
//
// A browser reaches a folder only through the File System Access API, which Chrome and
// Edge have and no other browser does — that is why the page says which browsers can
// write onto a card. The API has no rename, so a story folder is built in place instead
// of being staged under another name and moved in at the end, an existing story of the
// same uuid is removed before the new one is written, and a Merlin's `playlist.bin` is
// replaced in place behind a `playlist.bin.bak` copy of the menu it held.

import { cbcDecrypt, cbcEncrypt, pad, unpad } from "./aes.js";
import { packName as flamPackName } from "./flam.js";
import { KIND_FOLDER, KIND_ROOT, MAX_NAME, MerlinError, readPlaylist, writePlaylist } from "./merlin.js";
import { packName as luniiPackName } from "./lunii.js";
import { cipherHead, decipherHead, decrypt as teaDecrypt, encrypt as teaEncrypt, TeaError } from "./tea.js";
import { readZip, writeZip } from "./zip.js";

export class CardError extends Error {}

const MDF_FILE = ".mdf";
const MDF_VERSION_START = 0x02;
const MDF_SERIAL_OFFSET = 0x32;
const MDF_SERIAL_FIELD_LEN = 24;
const MDF_KEY_OFFSET = 0x4e;
const MDF_IV_OFFSET = 0x5e;
const MDF_MIN_LEN = MDF_IV_OFFSET + 16;
const SERIAL_LEN = 7;
const KEY_FILE = "key";
const KEY_FILE_GAP = 10;
const KEY_FILE_TAIL = 8;
const FLAM_STORIES_DIR = "str";
const FLAM_LIBRARY_DIR = "etc/library";
const FLAM_LIBRARY_CACHE = "usr/0/library.cache";
const FLAM_INDEX_FILE = "list";
const MAX_INDEX_BYTES = 1024 * 1024;
const MAX_COMPONENT = 255;
const FORBIDDEN = '<>:"|?*\\';
const RESERVED = new Set(["CON", "PRN", "AUX", "NUL"]);
const FLAM_IGNORED = new Set(["uuid.bin", "_metadata.json", "_thumbnail.png", "bt"]);
const FLAM_REQUIRED = ["uuid.bin", "info.plain", "main.lua", "version"];
const FLAM_INFO_FILE = "info";
const FLAM_SAVE_FILE = "bt";
// What each tool leaves in a story folder on the card, used only to tell the three apart.
const FLAM_GRAPH_CARD_FILE = "script/nodes.lsf";
const FLAM_GRAPH_PACK_FILE = "script/nodes.lua";
const FLAM_MAIN_CARD_FILE = "main.lsf";
const LUNII_LAYOUT_FILES = new Set(["li", "ni", "nm", "ri", "si"]);
// A story folder the Lunii tools wrote: its stage records sit beside the ciphered stage index.
const LUNII_RECORDS = "ni";
const LUNII_INDEX = "li";
const LUNII_TABLES = new Set(["li", "ri", "si"]);
const LUNII_ASSET_DIRS = new Map([
  ["rf", ".bmp"],
  ["sf", ".mp3"],
]);
// The card ciphers a Lunii picture or sound only over its first 512 bytes, and writes the rest plain.
const LUNII_HEAD = 0x200;
const LUNII_WORD = 4;
const AES_BLOCK = 16;
export const STORY_ORIGINS = ["converter", "flam", "lunii", "unofficial"];

const MD_FILE = ".md";
const MD_V1_SIZE = 512;
const MD_KEY_OFFSET = 0x100;
const MD_KEY_LEN = 0x100;
const MD_SNU_OFFSET = 0x0a;
const MD_SNU_LEN = 8;
const MD_VID_OFFSET = 0x12;
const MD_PID_OFFSET = 0x14;
const MD_FW_OFFSET = 0x06;
const USB_IDS = new Map([
  ["0c45/6820", 1],
  ["0c45/6840", 1],
  ["0483/a341", 2],
]);
const GENERIC_KEY = Uint8Array.from(
  "0a7abd91a94054a76c9dd4bbe3c0dce0".match(/../g).map((pair) => parseInt(pair, 16)),
);
const BT_SOURCE = 0x40;
const LUNII_STORIES_DIR = ".content";
const LUNII_INDEX_FILE = ".pi";
const LUNII_PLAIN_TABLES = ["li", "ri", "si"];
const LUNII_PLAIN_FILES = ["ni", "nm"];
const LUNII_MEDIA_DIRS = new Map([
  ["rf/000", ".bmp"],
  ["sf/000", ".mp3"],
]);
const UUID_BYTES = 16;
const NAME_LEN = 8;
const LUNII_IGNORED = new Set(["uuid.bin", "_metadata.json", "_thumbnail.png", "bt"]);
const LUNII_REQUIRED = ["uuid.bin", "li.plain", "ni", "ri.plain", "si.plain"];

const MERLIN_PLAYLIST = "playlist.bin";
const MERLIN_IMPORT_FILE = "IMPORT.txt";
const MERLIN_LEFTOVERS = [`${MERLIN_PLAYLIST}.new`, `${MERLIN_PLAYLIST}.bak`];
// The card's own files: the device made them, and an install never writes one.
const MERLIN_KEEP = new Set(["sleep.cfg", "wifi.cfg", "default"]);

const hex = (bytes) => [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const bytesFromHex = (text) => Uint8Array.from(text.match(/../g).map((pair) => parseInt(pair, 16)));
const le = (raw, offset, size) => {
  let value = 0;
  for (let at = size - 1; at >= 0; at--) value = value * 256 + raw[offset + at];
  return value;
};

/** This browser can be asked for a card's folder, so it can write onto one. */
export function canWriteCard() {
  return typeof globalThis.window?.showDirectoryPicker === "function";
}

/**
 * Ask which card to write onto.
 * null: the user backed out, or refused the card. undefined: this browser cannot ask at all.
 */
export async function pickCard() {
  if (!canWriteCard()) return undefined;
  let root;
  try {
    root = await globalThis.window.showDirectoryPicker({ mode: "readwrite" });
  } catch (error) {
    return error?.name === "AbortError" ? null : undefined;
  }
  const wanted = { mode: "readwrite" };
  if ((await root.queryPermission?.(wanted)) === "granted") return root;
  return (await root.requestPermission?.(wanted)) === "granted" ? root : null;
}

async function existingFolder(root, name) {
  try {
    return await root.getDirectoryHandle(name, { create: false });
  } catch {
    return null;
  }
}

async function fileBytes(handle) {
  return new Uint8Array(await (await handle.getFile()).arrayBuffer());
}

async function existingFile(root, name) {
  try {
    return await fileBytes(await root.getFileHandle(name, { create: false }));
  } catch {
    return null;
  }
}

/** `one` and `other`, card names, in the order a pack's entries are written in. */
function comparePaths(one, other) {
  const a = one.split("/");
  const b = other.split("/");
  for (let at = 0; at < Math.max(a.length, b.length); at++) {
    const x = a[at] ?? "";
    const y = b[at] ?? "";
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

/** Every file under `folder`, each named as the card holds it, folder by folder. */
async function cardFiles(folder, prefix = "") {
  const found = [];
  for await (const [name, handle] of folder.entries()) {
    if (handle.kind === "directory") found.push(...(await cardFiles(handle, `${prefix}${name}/`)));
    else found.push({ name: `${prefix}${name}`, handle });
  }
  return found.sort((one, other) => comparePaths(one.name, other.name));
}

/** Every byte the card holds under `folder`, the card's own files included. */
async function cardSize(files) {
  let total = 0;
  for (const entry of files) total += (await entry.handle.getFile()).size;
  return total;
}

/** Write `data` at `path`, a name with `/` between its folders, making the folders it needs. */
async function writeAt(root, path, data) {
  const parts = path.split("/");
  let folder = root;
  for (const part of parts.slice(0, -1)) folder = await folder.getDirectoryHandle(part, { create: true });
  const file = await folder.getFileHandle(parts[parts.length - 1], { create: true });
  const writable = await file.createWritable();
  await writable.write(new Blob([data]));
  await writable.close();
}

/** The folder `path` names, or null when the card has no such folder. */
async function existingPath(root, path) {
  let folder = root;
  for (const part of path.split("/")) {
    folder = await existingFolder(folder, part);
    if (folder === null) return null;
  }
  return folder;
}

/** The folder `path` names, making the folders it needs. */
async function folderAt(root, path) {
  let folder = root;
  for (const part of path.split("/")) folder = await folder.getDirectoryHandle(part, { create: true });
  return folder;
}

async function removeEntry(root, name) {
  try {
    await root.removeEntry(name, { recursive: true });
  } catch {
    // Nothing of that name was on the card, which is the usual case.
  }
}

async function removePath(root, path) {
  const parts = path.split("/");
  const folder = await existingPath(root, parts.slice(0, -1).join("/"));
  if (folder === null) return;
  await removeEntry(folder, parts[parts.length - 1]);
}

/** A name a card can hold, folder by folder, the way the device's own rules allow one. */
function reserved(part) {
  const stem = part.split(".")[0].toUpperCase();
  if (RESERVED.has(stem)) return true;
  return ["COM", "LPT"].includes(stem.slice(0, 3)) && stem.length === 4 && "0123456789".includes(stem[3]);
}

function control(char) {
  const code = char.codePointAt(0);
  return code <= 0x1f || (code >= 0x7f && code <= 0x9f);
}

function flamComponent(part) {
  if (!part || part === "." || part === "..") return false;
  if (part.length > MAX_COMPONENT) return false;
  if (part.endsWith(".") || part.endsWith(" ")) return false;
  if (reserved(part)) return false;
  return [...part].every((char) => !control(char) && !FORBIDDEN.includes(char));
}

const flamSafe = (name) => name.split("/").every(flamComponent);

function luniiSafe(name) {
  if (!name || name.startsWith("/") || name.includes(":") || name.split("/")[0].startsWith(".")) return false;
  return name.split("/").every((part) => part !== "" && part !== "." && part !== "..");
}

/** 16 bytes as `8-4-4-4-12`, which is also the name a Flam gives its story folder. */
function uuidText(raw) {
  if (raw.length !== UUID_BYTES) throw new CardError(`uuid.bin is ${raw.length} bytes, not ${UUID_BYTES}`);
  const text = hex(raw);
  return [text.slice(0, 8), text.slice(8, 12), text.slice(12, 16), text.slice(16, 20), text.slice(20, 32)].join("-");
}

function isUuid(text) {
  if (text.length !== 36) return false;
  return [...text].every((char, position) =>
    position === 8 || position === 13 || position === 18 || position === 23
      ? char === "-"
      : "0123456789abcdefABCDEF".includes(char),
  );
}

/** `<8 hex>`: the last eight characters of the uuid, as a Lunii names its story folders. */
function luniiFolder(raw) {
  if (raw.length !== UUID_BYTES) throw new CardError(`uuid.bin is ${raw.length} bytes, not ${UUID_BYTES}`);
  return hex(raw).slice(24).toUpperCase();
}

// The Flam.

/** The firmware version `.mdf` carries, with or without its `main:` prefix. */
function firmwareMain(mdf) {
  let text = new TextDecoder().decode(mdf.subarray(MDF_VERSION_START, MDF_SERIAL_OFFSET));
  const at = text.indexOf("main:");
  text = (at >= 0 ? text.slice(at + 5) : text).replace(/^\s+/g, "");
  let end = 0;
  while (end < text.length && (text[end] === "." || "0123456789".includes(text[end]))) end++;
  let version = text.slice(0, end);
  const following = text.slice(end, end + 1);
  if (version.endsWith(".") && (!following || /\s/.test(following) || "-\x00".includes(following))) {
    version = version.slice(0, -1);
  }
  if (!version || !"0123456789".includes(version[0])) throw new CardError("the firmware version in .mdf cannot be read");
  return version;
}

function firmwareFamily(version) {
  const parts = version.split(".");
  if (!parts.every((part) => part && [...part].every((char) => "0123456789".includes(char)))) {
    throw new CardError(`firmware ${version} cannot be read`);
  }
  if (parts[0] !== "2") throw new CardError(`firmware ${version}: only a 2.x Flam keeps its story keys in .mdf`);
  return parts[0];
}

/** The serial field of `.mdf`: 14 hex characters then 10 zero bytes. */
function mdfSerial(field) {
  if (field.length !== MDF_SERIAL_FIELD_LEN) throw new CardError("the serial field of .mdf has the wrong length");
  const digits = field.subarray(0, 2 * SERIAL_LEN);
  if ([...field.subarray(2 * SERIAL_LEN)].some((byte) => byte !== 0)) {
    throw new CardError("the serial field of .mdf holds more than 14 characters");
  }
  if (digits.some((byte) => byte > 0x7f)) throw new CardError("the serial field of .mdf is not ASCII");
  const text = new TextDecoder().decode(digits);
  if (![...text].every((char) => "0123456789abcdefABCDEF".includes(char))) {
    throw new CardError(`the serial field of .mdf reads ${text}, not 14 hex characters`);
  }
  return bytesFromHex(text);
}

/** The same bytes with each 4-byte word written back to front: how the Lunii layout writes a key. */
function wordOrder(block) {
  const out = new Uint8Array(block.length);
  for (let start = 0; start + LUNII_WORD <= block.length; start += LUNII_WORD) {
    for (let step = 0; step < LUNII_WORD; step += 1) out[start + step] = block[start + LUNII_WORD - 1 - step];
  }
  return out;
}

/** Two byte runs, one after the other. */
function joinBytes(one, other) {
  const out = new Uint8Array(one.length + other.length);
  out.set(one);
  out.set(other, one.length);
  return out;
}

/** The keys one Flam writes its stories with, read from its `.mdf`. */
function flamDevice(mdf) {
  if (mdf.length < MDF_MIN_LEN) throw new CardError(`.mdf is ${mdf.length} bytes, ${MDF_MIN_LEN} needed`);
  if (mdf[0] !== 0x01 || mdf[1] !== 0x00) throw new CardError(".mdf does not start with 01 00: it is not a Flam's");
  const firmware = firmwareMain(mdf);
  firmwareFamily(firmware);
  const serial = mdfSerial(mdf.subarray(MDF_SERIAL_OFFSET, MDF_SERIAL_OFFSET + MDF_SERIAL_FIELD_LEN));
  const key = mdf.subarray(MDF_KEY_OFFSET, MDF_KEY_OFFSET + 16);
  const iv = mdf.subarray(MDF_IV_OFFSET, MDF_IV_OFFSET + 16);
  const luniiKey = wordOrder(key);
  const luniiIv = wordOrder(iv);
  const text = hex(serial);
  return {
    firmware,
    serial: text,
    keyFile: new TextEncoder().encode(text + "\x00".repeat(KEY_FILE_GAP) + text.slice(0, KEY_FILE_TAIL)),
    encrypt: (plain) => cbcEncrypt(pad(plain), key, iv),
    decrypt: (cipher) => unpad(cbcDecrypt(cipher, key, iv)),
    // The same keys as the Lunii layout reads them. A story table is deciphered whole, with
    // nothing stripped at the end: the zero words that pad `li` to a whole number of blocks
    // are stage indices the card wrote. A picture or sound is deciphered only over the head
    // the card ciphered, and the rest of the file is already plain.
    lunii: {
      decryptTable: (raw) => cbcDecrypt(raw, luniiKey, luniiIv),
      decryptHead: (raw) => joinBytes(cbcDecrypt(raw.subarray(0, LUNII_HEAD), luniiKey, luniiIv), raw.subarray(LUNII_HEAD)),
    },
  };
}

/** The name on the card and whether the entry is ciphered (null: the launcher's own file). */
function flamPlan(name) {
  if (FLAM_IGNORED.has(name.toLowerCase())) return null;
  if (!flamSafe(name)) throw new CardError(`entry name refused: ${name}`);
  const plain = name.toLowerCase().endsWith(".plain");
  const stem = plain ? name.slice(0, -6) : name;
  let target;
  let encrypted;
  if (stem.toLowerCase().endsWith(".lua")) {
    target = `${stem.slice(0, -4)}.lsf`;
    encrypted = true;
  } else if (plain) {
    target = stem;
    encrypted = true;
  } else {
    target = name;
    encrypted = false;
  }
  if (!flamSafe(target) || target.toLowerCase() === KEY_FILE) throw new CardError(`entry name refused: ${name}`);
  return { target, encrypted };
}

function flamEntries(entries) {
  const names = entries.map((entry) => entry.name);
  for (const required of FLAM_REQUIRED) {
    if (!names.includes(required)) throw new CardError(`${required} is missing from the pack`);
  }
  const planned = [];
  const seen = new Map();
  for (const entry of entries) {
    const step = flamPlan(entry.name);
    if (step === null) continue;
    const folded = step.target.toUpperCase();
    if (seen.has(folded)) throw new CardError(`${entry.name} and ${seen.get(folded)} both land on ${step.target}`);
    seen.set(folded, entry.name);
    planned.push({ ...entry, ...step });
  }
  return planned;
}

/** The uuids of `etc/library/list`, in order, lowercase, duplicates dropped. */
async function readFlamIndex(root) {
  const library = await existingPath(root, FLAM_LIBRARY_DIR);
  if (library === null) return [];
  const raw = await existingFile(library, FLAM_INDEX_FILE);
  if (raw === null) return [];
  if (raw.length > MAX_INDEX_BYTES) throw new CardError(`list is over ${MAX_INDEX_BYTES} bytes`);
  if (raw.some((byte) => byte === 0)) throw new CardError("list holds a zero byte");
  let text = new TextDecoder().decode(raw);
  if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
  text = text.replaceAll("\r\n", "\n").replaceAll("\r", "\n");
  const entries = [];
  const seen = new Set();
  let problems = 0;
  for (let line of text.split("\n")) {
    line = line.trim();
    if (!line) continue;
    if (!isUuid(line)) {
      problems++;
      continue;
    }
    const uuid = line.toLowerCase();
    if (seen.has(uuid)) continue;
    seen.add(uuid);
    entries.push(uuid);
  }
  if (text.trim() && !entries.length) throw new CardError("list holds no uuid the device can read");
  return entries;
}

/** Put `uuid` at the end of the story list and drop the firmware's cache. */
async function addFlamStory(root, uuid) {
  if (!isUuid(uuid)) throw new CardError(`${uuid} is not a uuid the device can read`);
  const wanted = uuid.toLowerCase();
  const entries = await readFlamIndex(root);
  if (entries.includes(wanted)) return false;
  entries.push(wanted);
  const library = await folderAt(root, FLAM_LIBRARY_DIR);
  await writeAt(library, FLAM_INDEX_FILE, new TextEncoder().encode(entries.map((one) => `${one}\n`).join("")));
  await removePath(root, FLAM_LIBRARY_CACHE);
  return true;
}

/**
 * Write `pack`, the `.plain.pk` this page just built, onto the Flam whose folder was picked.
 *
 * The story folder lands in `str/<uuid>`, its uuid joins `etc/library/list`, and the
 * firmware's `usr/0/library.cache` is dropped so the menu rebuilds - even when the
 * uuid was already listed, because the story's title and cover just changed.
 */
export async function installFlam(pack, root) {
  const mdf = await existingFile(root, MDF_FILE);
  if (mdf === null) throw new CardError(`${root.name} has no ${MDF_FILE}: it is not a mounted Flam`);
  const device = flamDevice(mdf);
  const stories = await existingFolder(root, FLAM_STORIES_DIR);
  if (stories === null) throw new CardError(`${root.name} has no ${FLAM_STORIES_DIR} folder: it is not a mounted Flam`);
  const pack_entries = await readZip(pack.bytes);
  const entries = flamEntries(pack_entries);
  const uuid = uuidText(pack_entries.find((entry) => entry.name === "uuid.bin").data);
  await removeEntry(stories, uuid);
  const story = await stories.getDirectoryHandle(uuid, { create: true });
  try {
    for (const entry of entries) {
      const data = entry.encrypted ? device.encrypt(entry.data) : entry.data;
      await writeAt(story, entry.target, data);
    }
    await writeAt(story, KEY_FILE, device.keyFile);
  } catch (error) {
    await removeEntry(stories, uuid);
    throw error;
  }
  await addFlamStory(root, uuid);
  await removePath(root, FLAM_LIBRARY_CACHE);
  return uuid;
}

// The Lunii.

/** The device the card was written for, and the key its stories are ciphered with. */
function luniiDevice(md) {
  const version = le(md, 0x00, 2);
  if ((version === 6 || version === 7) && (md.length === 112 || md.length === 128)) {
    throw new CardError(
      `.md is a v3 Lunii's .md (version ${version}): a v3 card cipheres its stories with AES keys only the key file the Lunii app kept for this device holds`,
    );
  }
  if (!(version >= 1 && version <= 5) || md.length !== MD_V1_SIZE) {
    throw new CardError(
      `.md is .md version ${version} at ${md.length} bytes: not the 512-byte .md of a v1 or v2 card`,
    );
  }
  const vid = le(md, MD_VID_OFFSET, 2).toString(16).padStart(4, "0");
  const pid = le(md, MD_PID_OFFSET, 2).toString(16).padStart(4, "0");
  const ids = `${vid}/${pid}`;
  if (!USB_IDS.has(ids)) {
    throw new CardError(`.md names USB 0x${vid}/0x${pid}: not a Lunii this page writes for`);
  }
  const snu = hex(md.subarray(MD_SNU_OFFSET, MD_SNU_OFFSET + MD_SNU_LEN)).toUpperCase();
  const firmware = `${le(md, MD_FW_OFFSET, 2)}.${le(md, MD_FW_OFFSET + 2, 2)}`;
  const plain = teaDecrypt(md.subarray(MD_KEY_OFFSET, MD_KEY_OFFSET + MD_KEY_LEN), GENERIC_KEY);
  return { version: USB_IDS.get(ids), firmware, snu, deviceKey: Uint8Array.from([...plain.subarray(8, 16), ...plain.subarray(0, 8)]) };
}

/**
 * The name the card holds `entry` under.
 *
 * A `.plain.pk` carries the card's names before they were ciphered: `li.plain` is the
 * card's `li`, and `rf/000/<8 hex>.bmp` is its `rf/000/<8 hex>`. The card's own names are
 * lowercase but for the eight characters of a media uuid, which are upper.
 */
function cardName(entry) {
  let name = entry.toLowerCase().endsWith(".plain") ? entry.slice(0, -6) : entry;
  name = name.replaceAll("\\", "/").toLowerCase();
  for (const suffix of [".mp3", ".bmp"]) {
    if (name.endsWith(suffix)) {
      name = name.slice(0, -suffix.length);
      break;
    }
  }
  const at = name.lastIndexOf("/");
  const folder = at < 0 ? "" : name.slice(0, at);
  const base = name.slice(at + 1);
  const named = base.length >= NAME_LEN ? base.toUpperCase() : base;
  const dir = folder.length >= NAME_LEN && !folder.includes("/") ? folder.toUpperCase() : folder;
  return dir ? `${dir}/${named}` : named;
}

/**
 * The key the card holds `entry` ciphered with: none for `ni` and `nm`.
 *
 * `bt` is never asked for here: the pack's own `bt` is dropped and the card's is written
 * from the ciphered `ri` head with the device key, which is what the firmware reads back.
 */
function storyKey(entry) {
  if (entry.endsWith("ni") || entry.endsWith("nm")) return null;
  return GENERIC_KEY;
}

function luniiEntries(entries) {
  const names = entries.map((entry) => entry.name);
  for (const required of LUNII_REQUIRED) {
    if (!names.includes(required)) throw new CardError(`${required} is missing from the pack`);
  }
  const planned = [];
  const seen = new Map();
  for (const entry of entries) {
    if (LUNII_IGNORED.has(entry.name)) continue;
    const target = cardName(entry.name);
    if (!luniiSafe(target)) throw new CardError(`entry name refused: ${entry.name}`);
    const folded = target.toUpperCase();
    if (seen.has(folded)) throw new CardError(`${entry.name} and ${seen.get(folded)} both land on ${target}`);
    seen.set(folded, entry.name);
    planned.push({ ...entry, target });
  }
  return planned;
}

/** The uuid records of `.pi`, in order. Hidden stories are the card's own and are left alone. */
async function readLuniiIndex(root) {
  const raw = await existingFile(root, LUNII_INDEX_FILE);
  if (raw === null) return [];
  if (raw.length % UUID_BYTES) {
    throw new CardError(`.pi is ${raw.length} bytes: not whole ${UUID_BYTES}-byte uuid records`);
  }
  return Array.from({ length: raw.length / UUID_BYTES }, (_, at) => raw.subarray(at * UUID_BYTES, (at + 1) * UUID_BYTES));
}

/** Put the uuid at the end of the story list. Without this the story folder sits on the card and never shows in the menu. */
async function addLuniiStory(root, uuid) {
  const entries = await readLuniiIndex(root);
  if (entries.some((entry) => hex(entry) === hex(uuid))) return false;
  entries.push(uuid);
  await writeAt(root, LUNII_INDEX_FILE, new Uint8Array(entries.reduce((all, one) => all.concat([...one]), [])));
  return true;
}

/**
 * Write `pack`, the `.plain.pk` this page just built, onto the Lunii whose folder was picked.
 *
 * The story folder lands in `.content/<8 hex>`, its uuid joins `.pi`, and each file is
 * ciphered as the device ciphers it: the first 512 bytes with the key every Lunii shares,
 * `ni` and `nm` left plain, and `bt` cut from the ciphered `ri` with the key this card's
 * own `.md` carries.
 *
 * Every byte is ciphered before the card is written to. A browser cannot move a folder into
 * place the way `flam_device.install` stages one, so the folder the card holds is gone as
 * soon as the new one is opened: a pack this page cannot cipher has to be found out while
 * the story it replaces is still on the card.
 */
export async function installLunii(pack, root) {
  const md = await existingFile(root, MD_FILE);
  const stories = await existingFolder(root, LUNII_STORIES_DIR);
  const listed = await existingFile(root, LUNII_INDEX_FILE);
  if (md === null || (stories === null && listed === null)) {
    throw new CardError(`${root.name} has no ${MD_FILE} beside a story list: it is not a mounted Lunii`);
  }
  const device = luniiDevice(md);
  const pack_entries = await readZip(pack.bytes);
  const entries = luniiEntries(pack_entries);
  const uuid = pack_entries.find((entry) => entry.name === "uuid.bin").data;
  const folder = luniiFolder(uuid);
  const content = await root.getDirectoryHandle(LUNII_STORIES_DIR, { create: true });
  const planned = [];
  for (const entry of entries) {
    const key = storyKey(entry.name);
    let data = entry.data;
    if (key !== null) {
      try {
        data = cipherHead(data, key);
      } catch (error) {
        if (!(error instanceof TeaError)) throw error;
        throw new CardError(`${entry.name} cannot be ciphered: ${error.message}`);
      }
    }
    planned.push({ target: entry.target, data });
    if (entry.name === "ri.plain") {
      planned.push({ target: "bt", data: teaEncrypt(data.subarray(0, BT_SOURCE), device.deviceKey) });
    }
  }
  await removeEntry(content, folder);
  const story = await content.getDirectoryHandle(folder, { create: true });
  try {
    for (const entry of planned) await writeAt(story, entry.target, entry.data);
  } catch (error) {
    await removeEntry(content, folder);
    throw error;
  }
  await addLuniiStory(root, uuid);
  return folder;
}

// A Merlin card: the flat root, and the one file that is its whole menu.

/**
 * The card's own menu, or null when this folder is not a mounted Merlin.
 *
 * `playlist.bin` is the whole menu: every story the card holds is a record of it, so a
 * card that has one has a root record in it. A file the page cannot read, or one whose
 * bytes are not whole records, is not a card.
 */
async function merlinMenu(root) {
  const raw = await existingFile(root, MERLIN_PLAYLIST);
  if (raw === null) return null;
  let items;
  try {
    items = readPlaylist(raw);
  } catch (error) {
    if (!(error instanceof MerlinError)) throw error;
    return null;
  }
  const cardRoot = items.find((item) => item.kind === KIND_ROOT);
  return cardRoot === undefined ? null : { items, root: cardRoot };
}

/**
 * The files of the pack that belong on the card: everything but the playlist and the note.
 *
 * A Merlin card has no folders, so a pack entry named for one is not a card file at all.
 */
function merlinMedia(entries) {
  const names = [];
  for (const entry of entries) {
    const name = entry.name;
    if (name === MERLIN_PLAYLIST || name === MERLIN_IMPORT_FILE) continue;
    if (name.includes("/") || name === "" || name === "." || name === "..") {
      throw new CardError(`${name} is not a file of the card's root: a Merlin card has none`);
    }
    if (MERLIN_KEEP.has(name.toLowerCase())) {
      throw new CardError(`${name} is a file the device made: an install never writes it`);
    }
    const at = name.lastIndexOf(".");
    const stem = at < 0 ? "" : name.slice(0, at);
    if (stem.length > MAX_NAME) {
      throw new CardError(`the file name ${JSON.stringify(stem)} is over ${MAX_NAME} characters`);
    }
    names.push(name);
  }
  return names;
}

const recordKey = (item) => JSON.stringify([item.id, item.parent, item.kind, item.name, item.title]);

/** Whether this playlist was written over the card's own, with `--merlin-merge`. */
function alreadyOnTheCard(card, ours) {
  const mine = new Set(ours.map(recordKey));
  return card.items.every((item) => mine.has(recordKey(item)));
}

/** Our records, renumbered above the card's and hung under the card's own root. */
function joinCard(card, ours) {
  const oursRoot = ours.find((item) => item.kind === KIND_ROOT) ?? null;
  const added = ours.filter((item) => item !== oursRoot);
  const top = Math.max(0, ...card.items.map((item) => item.id));
  const ids = new Map(added.map((item, at) => [item.id, top + 1 + at]));
  if (oursRoot !== null) ids.set(oursRoot.id, card.root.id);
  const under = card.items.filter((item) => item.parent === card.root.id).length;
  const merged = card.items.map((item) => ({ ...item }));
  let joined = 0;
  for (const item of added) {
    const parent = ids.get(item.parent) ?? card.root.id;
    let order;
    if (parent === card.root.id) {
      order = under + joined;
      joined += 1;
    } else {
      order = item.order;
    }
    merged.push({ ...item, id: ids.get(item.id), parent, order });
  }
  merged.find((item) => item.id === card.root.id).children += joined;
  return merged;
}

/**
 * Replace the card's `playlist.bin`, keeping a readable one on the card at every step.
 *
 * A browser cannot write the new file under a spare name and move it in, so the card's own
 * bytes are put down as `.bak` first and the new menu is written into `playlist.bin` itself;
 * what comes back off the card is compared with what was written, and a card that answers
 * something else gets its own menu back out of the `.bak`.
 */
async function writeMerlinPlaylist(root, items) {
  const body = writePlaylist(items);
  const backup = `${MERLIN_PLAYLIST}.bak`;
  await writeAt(root, backup, (await existingFile(root, MERLIN_PLAYLIST)) ?? new Uint8Array(0));
  try {
    await writeAt(root, MERLIN_PLAYLIST, body);
  } catch (error) {
    // A card that refuses the new menu still holds the old one: only the spare goes.
    await removeEntry(root, backup);
    throw error;
  }
  if (hex((await existingFile(root, MERLIN_PLAYLIST)) ?? new Uint8Array(0)) !== hex(body)) {
    await writeAt(root, MERLIN_PLAYLIST, (await existingFile(root, backup)) ?? new Uint8Array(0));
    await removeEntry(root, backup);
    throw new CardError(`${MERLIN_PLAYLIST} was not replaced as expected: the card's own menu is back`);
  }
  await removeEntry(root, backup);
}

/**
 * Write a Merlin export onto the card mounted at `root`, and name the story it added.
 *
 * The media goes first: every file of the export is named after a uuid the export made, so
 * it can only add to the card, and a file the card already carries is refused rather than
 * replaced. `playlist.bin` is the one file replaced, and a replace that fails takes the
 * media back off the card.
 *
 * Two things the desktop does here are out of a browser's reach. It asks the disk how much
 * room is left before writing; a picked folder has no such answer, so a card that is full
 * fails on the write instead. And it writes the new playlist under a spare name and renames
 * it in, which no browser lets a page do — see `writeMerlinPlaylist`.
 */
export async function installMerlin(pack, root) {
  const card = await merlinMenu(root);
  if (card === null) {
    throw new CardError(
      `${root.name} has no ${MERLIN_PLAYLIST} the device can read at its root: it is not a mounted Merlin`,
    );
  }
  const entries = await readZip(pack.bytes);
  const held = new Map(entries.map((entry) => [entry.name, entry.data]));
  const oursRaw = held.get(MERLIN_PLAYLIST);
  if (oursRaw === undefined) throw new CardError(`${MERLIN_PLAYLIST} is missing from the pack`);
  let ours;
  try {
    ours = readPlaylist(oursRaw);
  } catch (error) {
    if (!(error instanceof MerlinError)) throw error;
    throw new CardError(`${pack.name}: ${error.message}`);
  }
  const names = merlinMedia(entries);
  for (const name of names) {
    if ((await existingFile(root, name)) !== null) {
      throw new CardError(`${name} is already on the card: an install never overwrites what it holds`);
    }
  }
  for (const leftover of MERLIN_LEFTOVERS) {
    if ((await existingFile(root, leftover)) !== null) {
      throw new CardError(`${leftover} is left from an interrupted write: remove it first`);
    }
  }
  const written = [];
  try {
    for (const name of names) {
      await writeAt(root, name, held.get(name));
      written.push(name);
    }
    const items = alreadyOnTheCard(card, ours) ? ours.map((item) => ({ ...item })) : joinCard(card, ours);
    await writeMerlinPlaylist(root, items);
  } catch (error) {
    for (const name of written) await removeEntry(root, name);
    throw error;
  }
  const oursRoot = ours.find((item) => item.kind === KIND_ROOT) ?? null;
  const story = ours.find((item) => item.kind === KIND_FOLDER && item.parent === oursRoot?.id);
  return story?.title || story?.name || MERLIN_PLAYLIST;
}

// Reading a card back.

/**
 * Which machine the picked folder is a card of, or null when it is not a card at all.
 *
 * A browser is asked for a folder, not for a card, so the page has to tell the three apart
 * from what is in it: only a Flam keeps a `.mdf`, only a Lunii keeps a `.md`, and a Merlin
 * keeps nothing but the `playlist.bin` that is its whole menu.
 */
export async function cardMachine(root) {
  if ((await existingFile(root, MDF_FILE)) !== null) return "flam";
  if ((await existingFile(root, MD_FILE)) !== null) return "lunii";
  if ((await merlinMenu(root)) !== null) return "merlin";
  return null;
}

/** The 16 bytes a `8-4-4-4-12` story id stands for. */
function uuidBytes(text) {
  if (!isUuid(text)) throw new CardError(`${text} is not a story id`);
  return bytesFromHex(text.replace(/-/g, ""));
}

/**
 * The folder under `dir` the device reads `wanted` by.
 *
 * `target` is the name looked for, `fold` is what the card's own names are put through
 * first: a Flam matches its uuid case by case, a Lunii matches the eight characters of
 * its folder in upper case.
 */
async function storyFolderAt(dir, wanted, target, fold) {
  for await (const [name, handle] of dir.entries()) {
    if (handle.kind === "directory" && fold(name) === target) return handle;
  }
  throw new CardError(`the card holds no story ${wanted} under ${dir.name}`);
}

/**
 * The pack entry a file of the story folder came from: `null` for the card's own files.
 *
 * The inverse of `flamPlan` for the names `installFlam` writes: a `.lsf` was a `.lua`,
 * `info` was `info.plain`, and everything else came over as it was. `key` is the card's
 * serial and `bt` its save slot, so neither belongs in what is read back off it.
 */
function flamUnplan(name) {
  const lowered = name.toLowerCase();
  if (lowered === KEY_FILE || lowered === FLAM_SAVE_FILE) return null;
  if (lowered.endsWith(".lsf")) return { name: `${name.slice(0, -4)}.lua`, encrypted: true };
  if (lowered === FLAM_INFO_FILE) return { name: `${FLAM_INFO_FILE}.plain`, encrypted: true };
  return { name, encrypted: false };
}

/**
 * A story folder the Lunii tools wrote onto the card: its stage records sit beside the
 * ciphered stage index.
 *
 * Both files matter on their own: a story this tool installed carries a `script/` folder of
 * its own, and a story the store sold runs on `main.lsf` - neither is read through the tables.
 */
function isLuniiLayout(files) {
  const held = new Set(files.map((entry) => entry.name.toLowerCase()));
  return held.has(LUNII_RECORDS) && held.has(LUNII_INDEX);
}

/**
 * The pack entry one file of a Lunii-layout folder came from, and how it is deciphered.
 *
 * `plain` is copied as it is, `table` is deciphered whole, `head` only its first 512 bytes.
 * The tables and `info` take the `.plain` name a pack holds them under, and the assets the
 * suffix a pack's media carries: the card writes neither. `key` and `bt` are the card's own.
 */
function unplanLunii(name) {
  const parts = name.split("/");
  const last = parts[parts.length - 1].toLowerCase();
  if (last === KEY_FILE || last === FLAM_SAVE_FILE) return null;
  if (LUNII_TABLES.has(last)) return { name: `${name}.plain`, how: "table" };
  if (LUNII_ASSET_DIRS.has(parts[0])) return { name: `${name}${LUNII_ASSET_DIRS.get(parts[0])}`, how: "head" };
  if (last === FLAM_INFO_FILE) return { name: `${FLAM_INFO_FILE}.plain`, how: "plain" };
  return { name, how: "plain" };
}

/** The story's own title: the first line of the `info` the card holds ciphered. */
function flamTitle(info) {
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(info);
  } catch {
    return "";
  }
  if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
  return (text.split(/\r\n|\r|\n/)[0] ?? "").trim();
}

/** The stories installed under `str`: their folder names, in folder order. */
async function flamFolders(stories) {
  const found = [];
  for await (const [name, handle] of stories.entries()) {
    if (handle.kind === "directory" && isUuid(name)) found.push(name);
  }
  return found.sort((one, other) => comparePaths(one.toLowerCase(), other.toLowerCase()));
}

/** Whether decrypted bytes are the text of an `info` or a script, not another key's noise. */
function readsAsText(data) {
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(data);
  } catch {
    return false;
  }
  if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
  // The desktop asks whether every character is printable or a space: a control that is
  // neither is what a wrong key's noise decodes to.
  return text.trim() !== "" && !/[\p{Cc}\p{Cf}]/u.test(text.replace(/\s/g, ""));
}

/** A story folder's own `bt`: half key, half IV. */
function folderCipher(raw, name) {
  if (raw.length !== 2 * AES_BLOCK) {
    throw new CardError(`${name} holds a ${raw.length}-byte ${FLAM_SAVE_FILE}, not ${2 * AES_BLOCK}`);
  }
  const key = raw.subarray(0, AES_BLOCK);
  const iv = raw.subarray(AES_BLOCK);
  return {
    encrypt: (plain) => cbcEncrypt(pad(plain), key, iv),
    decrypt: (cipher) => unpad(cbcDecrypt(cipher, key, iv)),
  };
}

/**
 * The card's own keys and every `bt` its story folders hold, each named once.
 *
 * A card can hold several stories the store sold that were written with one key while only
 * one of their folders keeps that `bt`, so a folder is opened by a sibling's key too.
 */
async function cardKeys(stories, device) {
  const folders = [];
  for await (const [name, handle] of stories.entries()) {
    if (handle.kind === "directory") folders.push([name, handle]);
  }
  const found = [device];
  const seen = new Set();
  for (const [name, handle] of folders.sort((one, other) => comparePaths(one[0], other[0]))) {
    const raw = await existingFile(handle, FLAM_SAVE_FILE);
    if (raw === null) continue;
    const mark = hex(raw);
    if (seen.has(mark)) continue;
    seen.add(mark);
    try {
      found.push(folderCipher(raw, name));
    } catch {
      continue;
    }
  }
  return found;
}

/**
 * The keys one story folder's ciphered files were written with.
 *
 * A story this tool wrote carries no `bt` and is ciphered with the card's own `.mdf` keys.
 * A story the card's store sold carries a 32-byte `bt`, and the card's keys open nothing in
 * it: the key is the first half, the IV the second. Which of them was used is answered by
 * the folder itself - the key that turns its `info` into text is the one it was written
 * with - so every key the card keeps is tried, the folder's own first. A folder no key on
 * the card opens has no key to give back.
 */
async function storyCipher(name, files, device, keys = null) {
  const candidates = [...(keys ?? [device])];
  const save = files.find((entry) => entry.name.toLowerCase() === FLAM_SAVE_FILE);
  if (save !== undefined) candidates.unshift(folderCipher(await fileBytes(save.handle), name));
  const info = files.find((entry) => entry.name.toLowerCase() === FLAM_INFO_FILE);
  if (info === undefined) return candidates[0];
  const raw = await fileBytes(info.handle);
  for (const cipher of candidates) {
    let body;
    try {
      body = cipher.decrypt(raw);
    } catch {
      continue;
    }
    if (readsAsText(body)) return cipher;
  }
  throw new CardError(`${name} was written with a key this card does not keep: its scripts cannot be read back`);
}

/**
 * The story's `info` plain.
 *
 * A story the Lunii tools wrote leaves its `info` plain on the card - the card's own keys
 * turn it into noise - so it is read as it is.
 */
async function storyInfo(name, files, device, keys) {
  const info = files.find((entry) => entry.name.toLowerCase() === FLAM_INFO_FILE);
  if (info === undefined) return null;
  const raw = await fileBytes(info.handle);
  if (isLuniiLayout(files)) return raw;
  return (await storyCipher(name, files, device, keys)).decrypt(raw);
}

/**
 * Which tool wrote this story folder, from the files it left behind.
 *
 * `listed` is which story list names the folder's uuid, when one does: a story in the Lunii
 * layout is the store's own unless only the community list carries it.
 */
function flamOrigin(files, listed) {
  const held = new Set(files.map((entry) => entry.name.toLowerCase()));
  if (held.has(FLAM_GRAPH_CARD_FILE)) return "converter";
  for (const marker of LUNII_LAYOUT_FILES) {
    if (held.has(marker)) return listed === "community" ? "unofficial" : "lunii";
  }
  if (held.has(FLAM_MAIN_CARD_FILE)) return "flam";
  return "";
}

/**
 * Every story under `str`, each with the title its ciphered `info` carries.
 *
 * Only `info` is opened: the scripts, the pictures and the sounds stay where they are. A
 * folder whose `info` this card's keys cannot open - a story the card's own store sold,
 * which keeps no title a foreign key can read - is named from `names`, the story lists the
 * page fetched; a story neither the card nor those lists names keeps its uuid. A story the
 * Lunii tools wrote leaves its `info` plain, and is read as it is.
 *
 * `sources`, from the same lists, says which of them knows each uuid, which is how a story
 * in the Lunii layout is told from one the community lists.
 */
export async function flamStories(root, names = {}, sources = {}) {
  const mdf = await existingFile(root, MDF_FILE);
  if (mdf === null) throw new CardError(`${root.name} has no ${MDF_FILE}: it is not a mounted Flam`);
  const device = flamDevice(mdf);
  const stories = await existingFolder(root, FLAM_STORIES_DIR);
  if (stories === null) throw new CardError(`${root.name} has no ${FLAM_STORIES_DIR} folder: it is not a mounted Flam`);
  const keys = await cardKeys(stories, device);
  const entries = [];
  for (const uuid of await flamFolders(stories)) {
    const folder = await stories.getDirectoryHandle(uuid);
    const files = await cardFiles(folder);
    let title = "";
    try {
      const info = await storyInfo(uuid, files, device, keys);
      if (info !== null) title = flamTitle(info);
    } catch {
      title = "";
    }
    entries.push({
      uuid,
      title: title || names[uuid.toLowerCase()] || "",
      bytes: await cardSize(files),
      origin: flamOrigin(files, sources[uuid.toLowerCase()] ?? ""),
    });
  }
  return entries;
}

/**
 * The story under `str/<uuid>`, as the pack it was written from: its name, its title, its
 * entries, and which layout they are written in.
 *
 * A story the Lunii tools put on the card is read through the same `.mdf` keys in their Lunii
 * order, and comes back as the `.plain.pk` they wrote it from; every other story is read
 * through the keys the story itself was written with.
 */
async function unpackFlam(root, uuid) {
  if (!isUuid(uuid)) throw new CardError(`${uuid} is not a story folder name`);
  const mdf = await existingFile(root, MDF_FILE);
  if (mdf === null) throw new CardError(`${root.name} has no ${MDF_FILE}: it is not a mounted Flam`);
  const device = flamDevice(mdf);
  const stories = await existingFolder(root, FLAM_STORIES_DIR);
  if (stories === null) throw new CardError(`${root.name} has no ${FLAM_STORIES_DIR} folder: it is not a mounted Flam`);
  const folder = await storyFolderAt(stories, uuid, uuid.toLowerCase(), (one) => one.toLowerCase());
  const files = await cardFiles(folder);
  const lunii = isLuniiLayout(files);
  const cipher = lunii ? null : await storyCipher(folder.name, files, device, await cardKeys(stories, device));
  const entries = [];
  for (const item of files) {
    const raw = await fileBytes(item.handle);
    if (lunii) {
      const planned = unplanLunii(item.name);
      if (planned === null) continue;
      try {
        const data = planned.how === "table" ? device.lunii.decryptTable(raw) : planned.how === "head" ? device.lunii.decryptHead(raw) : raw;
        entries.push({ name: planned.name, data });
      } catch (error) {
        throw new CardError(`${item.name} is not a Lunii story file: ${error.message}`);
      }
      continue;
    }
    const planned = flamUnplan(item.name);
    if (planned === null) continue;
    if (!planned.encrypted) {
      entries.push({ name: planned.name, data: raw });
      continue;
    }
    try {
      entries.push({ name: planned.name, data: cipher.decrypt(raw) });
    } catch (error) {
      throw new CardError(`${item.name} is not a file this tool wrote: ${error.message}`);
    }
  }
  if (!lunii && !entries.some((entry) => entry.name === "main.lua")) {
    throw new CardError(`${folder.name} holds no ${FLAM_MAIN_CARD_FILE}: it is not a story`);
  }
  // The card never holds `uuid.bin`: the story folder is named after it.
  entries.push({ name: "uuid.bin", data: uuidBytes(uuid) });
  // The pack is sorted by its own names, not by the card's: `info` was `info.plain`.
  entries.sort((one, other) => comparePaths(one.name, other.name));
  const info = entries.find((entry) => entry.name === "info.plain");
  return {
    folder: folder.name,
    lunii,
    title: flamTitle(info === undefined ? new Uint8Array(0) : info.data),
    entries,
  };
}

/**
 * The story under `str/<uuid>`, saved as a pack any Flam can take back.
 *
 * The card has to be there to read it - the `info` and the scripts are opened with the
 * keys its `.mdf` carries - but nothing after that does. The pack holds those files
 * deciphered, each other file as the card holds it, and no `key`: that file is the card's
 * serial, the one thing tying a story folder to the machine it was written on.
 *
 * A story this tool installed is copied file for file. A story the Lunii tools wrote is
 * copied the same way, but named and kept as the `.plain.pk` they wrote it from: the Flam
 * reads those tables through its own launcher, so nothing has to be rebuilt. A story the
 * store sold is handed to `rewrite` first: its scripts call the player modules the store's
 * own card ships beside them, which no other Flam has, so its screens have to be read back
 * into this tool's graph before the story can travel. `rewrite` is given the unpacked story
 * and answers with the pack built from it; only its bytes are kept, since the pack is named
 * after the story folder it came out of, not after the story id the rebuild gave it.
 */
export async function saveFlamStory(root, uuid, rewrite = null) {
  const story = await unpackFlam(root, uuid);
  if (story.lunii) {
    return { name: luniiPackName(story.title, uuid), bytes: await writeZip(story.entries, { stored: true }) };
  }
  const name = flamPackName(story.title, uuidBytes(uuid));
  if (story.entries.some((entry) => entry.name === FLAM_GRAPH_PACK_FILE)) {
    return { name, bytes: await writeZip(story.entries) };
  }
  if (rewrite === null) {
    throw new CardError(
      `${story.folder} was written by the store: its scripts need the player that card ships beside them, so it cannot be saved as it stands`,
    );
  }
  return { name, bytes: (await rewrite(story)).bytes };
}

/**
 * Take the story under `str/<uuid>` off the card: its folder, its line on the list, and the
 * firmware's menu cache.
 *
 * The menu reads `etc/library/list` and its cache, not the folders under `str`: a folder
 * removed with its uuid left on the list leaves the menu offering a story the card cannot
 * play. The list is written first, so a folder that will not go leaves an unreadable story
 * sitting on the card rather than a broken menu on it.
 */
export async function deleteFlamStory(root, uuid) {
  if (!isUuid(uuid)) throw new CardError(`${uuid} is not a story folder name`);
  const mdf = await existingFile(root, MDF_FILE);
  if (mdf === null) throw new CardError(`${root.name} has no ${MDF_FILE}: it is not a mounted Flam`);
  const stories = await existingFolder(root, FLAM_STORIES_DIR);
  if (stories === null) throw new CardError(`${root.name} has no ${FLAM_STORIES_DIR} folder: it is not a mounted Flam`);
  const folder = await storyFolderAt(stories, uuid, uuid.toLowerCase(), (one) => one.toLowerCase());
  const kept = (await readFlamIndex(root)).filter((entry) => entry !== uuid.toLowerCase());
  const library = await folderAt(root, FLAM_LIBRARY_DIR);
  await writeAt(library, FLAM_INDEX_FILE, new TextEncoder().encode(kept.map((one) => `${one}\n`).join("")));
  await removeEntry(stories, folder.name);
  await removePath(root, FLAM_LIBRARY_CACHE);
  return folder.name;
}

/**
 * The pack entry a file of a Lunii story folder came from, and the key it is ciphered with.
 *
 * The inverse of `cardName` for the names `installLunii` writes: `li` was `li.plain`,
 * `rf/000/<8 hex>` was `rf/000/<8 hex>.bmp`, and `ni` and `nm` stayed plain. `bt` is the
 * card's own - cut from the ciphered `ri` with the key this device alone has - so it
 * belongs in neither what is written onto the card nor what is read back off it.
 */
function luniiUnplan(name) {
  const lowered = name.toLowerCase();
  if (lowered === "bt") return null;
  if (LUNII_PLAIN_TABLES.includes(lowered)) return { name: `${name}.plain`, key: GENERIC_KEY };
  if (LUNII_PLAIN_FILES.includes(lowered)) return { name: lowered, key: null };
  const at = name.lastIndexOf("/");
  const folder = at < 0 ? "" : name.slice(0, at);
  const base = name.slice(at + 1);
  const media = LUNII_MEDIA_DIRS.get(folder.toLowerCase());
  if (media !== undefined && base.length === NAME_LEN) return { name: `${folder}/${base}${media}`, key: GENERIC_KEY };
  return { name, key: GENERIC_KEY };
}

/**
 * Every story the card's own list names: its uuid, its folder, its size on disk.
 *
 * A uuid on the list with no folder under `.content` is left out: the menu would show a
 * story the card cannot play. The card holds no title for any of them, so each is named
 * from `names`, the story lists the page fetched, when one has that uuid.
 *
 * Every story here uses the layout the Lunii app writes, so its origin is which list knows
 * the uuid: the store's own, or the community list's.
 */
export async function luniiStories(root, names = {}, sources = {}) {
  const content = await existingFolder(root, LUNII_STORIES_DIR);
  if (content === null && (await existingFile(root, LUNII_INDEX_FILE)) === null) {
    throw new CardError(`${root.name} holds no ${LUNII_STORIES_DIR} folder and no ${LUNII_INDEX_FILE}: it is not a mounted Lunii`);
  }
  if (content === null) return [];
  const entries = [];
  for (const raw of await readLuniiIndex(root)) {
    const uuid = uuidText(raw);
    const wanted = luniiFolder(uuidBytes(uuid));
    let folder;
    try {
      folder = await storyFolderAt(content, uuid, wanted, (one) => one.toUpperCase());
    } catch {
      continue;
    }
    const files = await cardFiles(folder);
    const listed = sources[uuid.toLowerCase()] ?? "";
    entries.push({
      uuid,
      folder: folder.name,
      title: names[uuid.toLowerCase()] || "",
      bytes: await cardSize(files),
      origin: listed === "community" ? "unofficial" : "lunii",
    });
  }
  return entries;
}

/**
 * The story the card lists under `uuid`, saved as a `.plain.pk`.
 *
 * Each file is deciphered with the key every Lunii shares, except `ni` and `nm`, which the
 * card keeps plain. `bt` is left out: it is cut with this device's own key, so it says only
 * that this device may read this story. What is left is the story before any device
 * ciphered it, which is what `installLunii` writes onto any other Lunii.
 *
 * `title` is the name the card's story list gave this uuid. A Lunii card holds no title of
 * its own, so the pack is named by that list or by nothing.
 */
export async function saveLuniiStory(root, uuid, title = "") {
  const content = await existingFolder(root, LUNII_STORIES_DIR);
  if (content === null) throw new CardError(`${root.name} has no ${LUNII_STORIES_DIR} folder: it is not a mounted Lunii`);
  const folder = await storyFolderAt(content, uuid, luniiFolder(uuidBytes(uuid)), (one) => one.toUpperCase());
  const entries = [];
  for (const item of await cardFiles(folder)) {
    const planned = luniiUnplan(item.name);
    if (planned === null) continue;
    let data = await fileBytes(item.handle);
    if (planned.key !== null) {
      try {
        data = decipherHead(data, planned.key);
      } catch (error) {
        if (!(error instanceof TeaError)) throw error;
        throw new CardError(`${item.name} cannot be deciphered: ${error.message}`);
      }
    }
    entries.push({ name: planned.name, data });
  }
  entries.push({ name: "uuid.bin", data: uuidBytes(uuid) });
  return { name: luniiPackName(title, uuid), bytes: await writeZip(entries, { stored: true }) };
}

/**
 * Take the story `uuid` off the card: its folder under `.content` and its record on `.pi`.
 *
 * `.pi` is the menu: a folder removed with its record left on the list leaves the menu
 * offering a story the card cannot play. The list is written first, so a folder that will
 * not go leaves an unreadable story on the card rather than a broken menu on it.
 * `.pi.hidden`, the card's own, is left where it is.
 */
export async function deleteLuniiStory(root, uuid) {
  const content = await existingFolder(root, LUNII_STORIES_DIR);
  if (content === null) throw new CardError(`${root.name} has no ${LUNII_STORIES_DIR} folder: it is not a mounted Lunii`);
  const raw = uuidBytes(uuid);
  const folder = await storyFolderAt(content, uuid, luniiFolder(raw), (one) => one.toUpperCase());
  const kept = (await readLuniiIndex(root)).filter((entry) => hex(entry) !== hex(raw));
  await writeAt(root, LUNII_INDEX_FILE, new Uint8Array(kept.reduce((all, one) => all.concat([...one]), [])));
  await removeEntry(content, folder.name);
  return folder.name;
}
