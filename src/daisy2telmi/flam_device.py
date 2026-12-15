"""Installing a converted story on the Flam.

The device never opens a `.plain.pk`. A story lives in `str/<uuid>`, the folder
named after its `uuid.bin` written as a dashed uuid, and it shows in the story
list only when that uuid is a line of `etc/library/list` and the firmware's
`usr/0/library.cache` is gone so the firmware rebuilds it.

Inside the folder, `info` and every script are AES-128-CBC encrypted. A story
this tool wrote uses the key and the IV the device carries in its `.mdf`, and a
32-byte `key` derived from the device serial tells the device the story was
written for it. A story the device's own store sold is ciphered with the
32-byte `bt` its folder carries: the key is its first half, the IV its second.
The pictures and the sounds are copied as they are.

A story put on the card in the Lunii layout is ciphered differently: the card's
key and IV with each 4-byte word written back to front, the four story tables
ciphered whole, and only the first 512 bytes of each picture and each sound.
`ni`, `info` and the thumbnail are left plain.
"""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import aes, mounts, story_names, story_origin
from .mounts import mount_roots

log = logging.getLogger(__name__)

MDF_FILE = ".mdf"
MDF_HEADER = b"\x01\x00"
MDF_VERSION_START = 0x02
MDF_SERIAL_OFFSET = 0x32
MDF_SERIAL_FIELD_LEN = 24
MDF_KEY_OFFSET = 0x4E
MDF_IV_OFFSET = 0x5E
MDF_MIN_LEN = MDF_IV_OFFSET + 16
SERIAL_LEN = 7
KEY_FILE = "key"
SAVE_FILE = "bt"
INFO_FILE = "info"
STORY_MARKERS = ("key", "version", "info", "main.lsf")
KEY_FILE_GAP = 10
KEY_FILE_TAIL = 8
STORIES_DIR = "str"
LIBRARY_DIR = "etc/library"
LIBRARY_CACHE = "usr/0/library.cache"
INDEX_FILE = "list"
MAX_INDEX_BYTES = 1024 * 1024
MAX_COMPONENT = 255
FORBIDDEN = '<>:"|?*\\'
RESERVED = {"CON", "PRN", "AUX", "NUL"}
EXCLUDED = ("uuid.bin", "_metadata.json", "_thumbnail.png", "bt")
REQUIRED = ("uuid.bin", "info.plain", "main.lua", "version")
UUID_LEN = 36
# What each tool leaves in a story folder, used only to tell the three apart.
GRAPH_FILE = "script/nodes.lsf"
MAIN_FILE = "main.lsf"
# The graph once `unpack` has it plain: a story folder without it was written by the store.
OWN_GRAPH = "script/nodes.lua"
LUNII_LAYOUT_FILES = frozenset({"li", "ni", "nm", "ri", "si"})
# The same story read back off the card: `ni` and `nm` stay plain, `li`, `ri` and `si` are
# ciphered whole, and each picture and sound carries its first block ciphered only.
LUNII_RECORDS = "ni"
LUNII_INDEX = "li"
LUNII_TABLES = frozenset({"li", "ri", "si"})
LUNII_ASSET_DIRS = {"rf": ".bmp", "sf": ".mp3"}
LUNII_HEAD = 0x200
LUNII_WORD = 4


class FlamDeviceError(RuntimeError):
    """The device, its `.mdf` or the pack cannot be installed."""


@dataclass(frozen=True)
class Story:
    """A story on the card: its folder name, the title its `info` carries, its size on disk,
    and which tool put it there (`origin`, see `story_origin`)."""

    uuid: str
    title: str
    bytes: int
    origin: str = story_origin.UNKNOWN

    @property
    def name(self) -> str:
        """What the story is called: its own title, or the folder it sits in."""
        return self.title or self.uuid


def story_folder(raw: bytes) -> str:
    """`uuid.bin` as the folder name the device reads: lowercase `8-4-4-4-12`."""
    if len(raw) != 16:
        raise FlamDeviceError(f"uuid.bin is {len(raw)} bytes, not 16")
    text = raw.hex()
    return "-".join((text[0:8], text[8:12], text[12:16], text[16:20], text[20:32]))


def is_uuid(text: str) -> bool:
    """A uuid in the `8-4-4-4-12` form, whatever its case."""
    if len(text) != UUID_LEN:
        return False
    for position, char in enumerate(text):
        if position in (8, 13, 18, 23):
            if char != "-":
                return False
        elif char not in "0123456789abcdefABCDEF":
            return False
    return True


def _firmware_main(mdf: bytes) -> str:
    """The firmware version `.mdf` carries, with or without its `main:` prefix."""
    text = mdf[MDF_VERSION_START:MDF_SERIAL_OFFSET].decode("utf-8", "replace")
    at = text.find("main:")
    rest = text[at + len("main:") :] if at >= 0 else text
    rest = rest.lstrip()
    end = 0
    while end < len(rest) and (rest[end] == "." or rest[end] in "0123456789"):
        end += 1
    version = rest[:end]
    following = rest[end : end + 1]
    if version.endswith(".") and (not following or following.isspace() or following in "-\x00"):
        version = version[:-1]
    if not version or version[0] not in "0123456789":
        raise FlamDeviceError("the firmware version in .mdf cannot be read")
    return version


def _firmware_family(version: str) -> str:
    """`2` for a 2.x Flam; anything else is refused before a key is written."""
    parts = version.split(".")
    if not all(part and all(c in "0123456789" for c in part) for part in parts):
        raise FlamDeviceError(f"firmware {version} cannot be read")
    if parts[0] != "2":
        raise FlamDeviceError(
            f"firmware {version}: only a 2.x Flam keeps its story keys in .mdf"
        )
    return parts[0]


def _serial(field: bytes) -> bytes:
    """The serial field of `.mdf`: 14 hex characters then 10 zero bytes."""
    if len(field) != MDF_SERIAL_FIELD_LEN:
        raise FlamDeviceError("the serial field of .mdf has the wrong length")
    digits, padding = field[: 2 * SERIAL_LEN], field[2 * SERIAL_LEN :]
    if any(byte for byte in padding):
        raise FlamDeviceError("the serial field of .mdf holds more than 14 characters")
    try:
        text = digits.decode("ascii")
    except UnicodeDecodeError as exc:
        raise FlamDeviceError("the serial field of .mdf is not ASCII") from exc
    if any(c not in "0123456789abcdefABCDEF" for c in text):
        raise FlamDeviceError(f"the serial field of .mdf reads {text!r}, not 14 hex characters")
    return bytes.fromhex(text)


def _word_order(block: bytes) -> bytes:
    """The same 16 bytes with each 4-byte word written back to front."""
    return b"".join(
        block[start : start + LUNII_WORD][::-1] for start in range(0, len(block), LUNII_WORD)
    )


@dataclass(frozen=True)
class Cipher:
    """The AES-128-CBC key and IV one story folder's ciphered files were written with."""

    key: bytes
    iv: bytes

    def decrypt(self, data: bytes) -> bytes:
        return aes.unpad(aes.cbc_decrypt(data, self.key, self.iv))

    def decrypt_table(self, data: bytes) -> bytes:
        """One Lunii story table, ciphered whole.

        Nothing is stripped at the end: the zero words that pad `li` to a whole number of
        blocks are stage indices the card wrote, and `unpad` would cut them off the index.
        """
        return aes.cbc_decrypt(data, self.key, self.iv)

    def decrypt_head(self, data: bytes) -> bytes:
        """One Lunii picture or sound: the card ciphers its first 512 bytes and writes the
        rest of the file plain."""
        return self.decrypt_table(data[:LUNII_HEAD]) + data[LUNII_HEAD:]


class Device:
    """The keys one Flam writes its stories with."""

    def __init__(self, firmware: str, serial: bytes, key: bytes, iv: bytes) -> None:
        self.firmware = firmware
        self.serial = serial
        self._key = key
        self._iv = iv

    @property
    def serial_text(self) -> str:
        return self.serial.hex()

    @property
    def key_file(self) -> bytes:
        """The story's 32-byte `key`: the serial, 10 zero bytes, the serial's first 8 characters."""
        text = self.serial.hex()
        return (text + "\x00" * KEY_FILE_GAP + text[:KEY_FILE_TAIL]).encode("ascii")

    @property
    def cipher(self) -> Cipher:
        """The card's own keys: what this tool writes a story with."""
        return Cipher(self._key, self._iv)

    @property
    def lunii_cipher(self) -> Cipher:
        """The card's keys as the Lunii layout reads them: each 4-byte word of the key and of
        the IV written back to front."""
        return Cipher(_word_order(self._key), _word_order(self._iv))

    def encrypt(self, plain: bytes) -> bytes:
        return aes.cbc_encrypt(aes.pad(plain), self._key, self._iv)

    def decrypt(self, data: bytes) -> bytes:
        return self.cipher.decrypt(data)

    def __repr__(self) -> str:
        return f"Device(firmware={self.firmware}, serial={self.serial.hex()})"


def read_mdf(path: Path) -> Device:
    """The device keys, read from the `.mdf` at the root of a mounted Flam."""
    try:
        mdf = Path(path).read_bytes()
    except OSError as exc:
        raise FlamDeviceError(f"{path} cannot be read: {exc}") from exc
    if len(mdf) < MDF_MIN_LEN:
        raise FlamDeviceError(f"{MDF_FILE} is {len(mdf)} bytes, {MDF_MIN_LEN} needed")
    if mdf[:2] != MDF_HEADER:
        raise FlamDeviceError(f"{MDF_FILE} does not start with {MDF_HEADER!r}: it is not a Flam's")
    firmware = _firmware_main(mdf)
    _firmware_family(firmware)
    return Device(
        firmware,
        _serial(mdf[MDF_SERIAL_OFFSET : MDF_SERIAL_OFFSET + MDF_SERIAL_FIELD_LEN]),
        mdf[MDF_KEY_OFFSET : MDF_KEY_OFFSET + 16],
        mdf[MDF_IV_OFFSET : MDF_IV_OFFSET + 16],
    )


def is_flam(root: Path) -> bool:
    """A folder is a mounted Flam when the device's `.mdf` sits at its root.

    A folder the machine will not let this user look into is not a card, and says so by
    refusing rather than by being empty. Debian mounts the EFI partition at `/boot/efi`,
    readable by its owner alone: the refusal ended the walk over the mount table before
    it reached the Flam that was really mounted, and the window said nothing at all.
    """
    try:
        return (root / MDF_FILE).is_file()
    except OSError:
        return False


def is_story_folder(folder: Path) -> bool:
    """A folder is a story installed on a Flam: its launcher script and its key sit together.

    The scripts inside are the card's own, so nothing here reads them — the markers are
    the two files the card writes unencrypted.
    """
    try:
        names = {entry.name.lower() for entry in Path(folder).iterdir() if entry.is_file()}
    except OSError:
        return False
    return all(marker in names for marker in STORY_MARKERS)


def is_lunii_layout(folder: Path) -> bool:
    """A story folder the Lunii tools wrote onto the card: its stage records sit beside the
    ciphered stage index, and the Flam launcher's `main.lsf` is nowhere in it.

    The two together matter: a story this tool installed carries a `script/` folder of its own,
    and a story the store sold runs on `main.lsf` — neither is read through the Lunii tables.
    """
    try:
        return (folder / LUNII_RECORDS).is_file() and (folder / LUNII_INDEX).is_file()
    except OSError:
        return False


def find_mounts() -> list[Path]:
    """The devices mounted right now: the mount roots that carry a `.mdf`."""
    return [root for root in mount_roots() if is_flam(root)]


def auto_mount() -> list[Path]:
    """Mount a Flam the machine left unmounted, and return the Flams it found.

    A drive mounted here that turns out not to be a Flam is put back unmounted:
    the machine asked for it only to read its root.
    """
    found: list[Path] = []
    for device, point in mounts.auto_mount():
        if is_flam(point):
            found.append(point)
        else:
            mounts.auto_unmount(device)
    return found


def named_mount(raw: str | Path | None) -> Path | None:
    """A folder someone named as the Flam's, when a `.mdf` really sits at its root."""
    if not raw:
        return None
    root = Path(raw).expanduser()
    return root if is_flam(root) else None


def mount_report() -> list[tuple[Path, bool]]:
    """Each folder a disk is mounted under, and whether a Flam's `.mdf` sits at its root."""
    return [(root, is_flam(root)) for root in mount_roots() if root.is_dir()]


def _reserved(part: str) -> bool:
    stem = part.split(".")[0].upper()
    if stem in RESERVED:
        return True
    return stem[:3] in ("COM", "LPT") and len(stem) == 4 and stem[3] in "0123456789"


def _component(part: str) -> bool:
    if not part or part in (".", ".."):
        return False
    if len(part.encode("utf-16-le")) // 2 > MAX_COMPONENT:
        return False
    if part.endswith(".") or part.endswith(" "):
        return False
    if _reserved(part):
        return False
    return all(unicodedata.category(c) != "Cc" and c not in FORBIDDEN for c in part)


def _safe(name: str) -> bool:
    return all(_component(part) for part in name.split("/"))


def _plan(name: str) -> tuple[str, bool] | None:
    """The name on the device and whether the entry is encrypted (`None`: ignored)."""
    if name.lower() in {entry.lower() for entry in EXCLUDED}:
        return None
    if not _safe(name):
        raise FlamDeviceError(f"entry name refused: {name!r}")
    stem, plain = (name[:-6], True) if name.lower().endswith(".plain") else (name, False)
    if stem.lower().endswith(".lua"):
        target, encrypted = f"{stem[:-4]}.lsf", True
    elif plain:
        target, encrypted = stem, True
    else:
        target, encrypted = name, False
    if not _safe(target) or target.lower() == KEY_FILE:
        raise FlamDeviceError(f"entry name refused: {name!r}")
    return target, encrypted


def _plan_all(archive: zipfile.ZipFile) -> list[tuple[str, str, bool]]:
    names = [info.filename for info in archive.infolist() if not info.is_dir()]
    for required in REQUIRED:
        if required not in names:
            raise FlamDeviceError(f"{required} is missing from the pack")
    planned: list[tuple[str, str, bool]] = []
    seen: dict[str, str] = {}
    for name in names:
        entry = _plan(name)
        if entry is None:
            continue
        target, encrypted = entry
        folded = target.upper()
        if folded in seen:
            raise FlamDeviceError(f"{name} and {seen[folded]} both land on {target}")
        seen[folded] = name
        planned.append((name, target, encrypted))
    return planned


def is_pack(path: Path) -> bool:
    """Whether an archive holds the files a story for this device must have.

    The names are what `install` refuses a pack without, so a pack that fails here is
    one the device would refuse too — usually a story written for the other machine.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = {info.filename for info in archive.infolist() if not info.is_dir()}
    except (OSError, zipfile.BadZipFile):
        return False
    return all(name in names for name in REQUIRED)


def install(pack_path: Path, device: Device, root: Path) -> Path:
    """Write `pack_path` into `str/<uuid>` on the Flam mounted at `root`.

    The folder is built whole under a `.partiel-` name and moved in at the end,
    so the device never holds half a story. Its uuid then joins
    `etc/library/list`, without which the story stays out of the story menu, and
    the firmware's cache is dropped whatever the list did - a story the device
    already lists keeps its line, yet its title and its cover just changed.
    """
    pack_path = Path(pack_path)
    root = Path(root)
    if not is_flam(root):
        raise FlamDeviceError(f"{root} has no {MDF_FILE}: it is not a mounted Flam")
    stories = root / STORIES_DIR
    if not stories.is_dir():
        raise FlamDeviceError(f"{root} has no {STORIES_DIR} folder: it is not a mounted Flam")
    try:
        archive = zipfile.ZipFile(pack_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise FlamDeviceError(f"{pack_path.name} cannot be read: {exc}") from exc
    with archive:
        planned = _plan_all(archive)
        uuid = story_folder(archive.read("uuid.bin"))
        staging = stories / f".partiel-{uuid}-{secrets.token_hex(4)}"
        staging.mkdir(parents=True)
        try:
            for name, target, encrypted in planned:
                data = archive.read(name)
                if encrypted:
                    data = device.encrypt(data)
                out = staging / target
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
            (staging / KEY_FILE).write_bytes(device.key_file)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        final = stories / uuid
        if final.is_dir():
            retired = stories / f".remplace-{uuid}-{secrets.token_hex(4)}"
            final.rename(retired)
            staging.rename(final)
            shutil.rmtree(retired, ignore_errors=True)
        else:
            staging.rename(final)
    add_story(root, uuid)
    drop_cache(root)
    log.info("installed %s in %s", pack_path.name, uuid)
    return final


def story_folders(root: Path) -> list[str]:
    """The stories installed under `str`: their folder names, in folder order."""
    try:
        entries = sorted(
            (entry for entry in (Path(root) / STORIES_DIR).iterdir() if entry.is_dir()),
            key=lambda entry: entry.name.lower(),
        )
    except OSError:
        return []
    return [entry.name for entry in entries if is_uuid(entry.name)]


def card_of(folder: Path) -> Path | None:
    """The card a story folder was written on: the folder holding its `.mdf`.

    A story sits under the card's `str`, two levels below its root.
    """
    folder = Path(folder)
    for card in (folder.parent, folder.parent.parent):
        if card / STORIES_DIR == folder.parent and is_flam(card):
            return card
    return None


def _story_dir(card: Path, uuid: str) -> Path:
    wanted = uuid.lower()
    try:
        entries = list((card / STORIES_DIR).iterdir())
    except OSError as exc:
        raise FlamDeviceError(f"{card} has no {STORIES_DIR} folder: it is not a mounted Flam") from exc
    for entry in entries:
        if entry.is_dir() and entry.name.lower() == wanted:
            return entry
    raise FlamDeviceError(f"{card} holds no story {uuid} under {STORIES_DIR}")


def _folder_cipher(raw: bytes, folder: Path) -> Cipher:
    if len(raw) != 2 * aes.BLOCK:
        raise FlamDeviceError(f"{folder} holds a {len(raw)}-byte {SAVE_FILE}, not {2 * aes.BLOCK}")
    return Cipher(raw[: aes.BLOCK], raw[aes.BLOCK :])


def card_keys(stories_dir: Path, device: Device) -> list[Cipher]:
    """The card's own keys and every `bt` its story folders hold, each named once.

    A card can hold several stories the store sold that were written with one key while
    only one of their folders keeps that `bt`, so a folder is opened by a sibling's key
    too: on the user's card, five stories open on the key one folder named for the Louvre
    holds.
    """
    found = [device.cipher]
    try:
        entries = list(stories_dir.iterdir())
    except OSError:
        entries = []
    for entry in sorted(entries):
        saved = entry / SAVE_FILE
        if not entry.is_dir() or entry == stories_dir or not saved.is_file():
            continue
        try:
            found.append(_folder_cipher(saved.read_bytes(), entry))
        except FlamDeviceError:
            continue
    unique: list[Cipher] = []
    seen: set[bytes] = set()
    for cipher in found:
        mark = cipher.key + cipher.iv
        if mark not in seen:
            seen.add(mark)
            unique.append(cipher)
    return unique


def _reads_as_text(data: bytes) -> bool:
    """Whether decrypted bytes are the text of an `info` or a script, not another key's noise."""
    try:
        body = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return bool(body.strip()) and all(ch.isprintable() or ch.isspace() for ch in body)


def story_cipher(folder: Path, device: Device, keys: list[Cipher] | None = None) -> Cipher:
    """The keys one story folder's ciphered files were written with.

    A story this tool wrote carries no `bt` and is ciphered with the card's own `.mdf`
    keys. A story the device's store sold carries a 32-byte `bt`, and the card's keys
    open nothing in it: the key is the first half of `bt`, the IV the second. Which of
    them was used is answered by the folder itself - the key that turns its `info` into
    text is the one it was written with. A folder no key on the card opens, a story bought
    on another machine's account whose `bt` did not come with it, has no key to give back.
    """
    candidates = [device.cipher] if keys is None else list(keys)
    own = folder / SAVE_FILE
    if own.is_file():
        candidates = [_folder_cipher(own.read_bytes(), folder), *candidates]
    info = folder / INFO_FILE
    if not info.is_file():
        return candidates[0]
    raw = info.read_bytes()
    for cipher in candidates:
        try:
            body = cipher.decrypt(raw)
        except ValueError:
            continue
        if _reads_as_text(body):
            return cipher
    raise FlamDeviceError(
        f"{folder.name} was written with a key this card does not keep: its scripts cannot be read back"
    )


def _unplan(name: str) -> tuple[str, bool] | None:
    """The pack entry a file of the story folder came from: (name, encrypted), `None` to skip.

    The inverse of `_plan` for the names this tool writes: a `.lsf` was a `.lua`, `info`
    was `info.plain`, and everything else came over as it was. A pack written by hand can
    mark any name `.plain` to have it encrypted; the card cannot tell that back apart, and
    `info` is the only name written that way here. `key` and `bt` are the card's own, and
    `_plan` refuses to write either, so neither belongs in what is read back off it.
    """
    lowered = name.lower()
    if lowered == KEY_FILE or lowered == SAVE_FILE:
        return None
    if lowered.endswith(".lsf"):
        return f"{name[:-4]}.lua", True
    if lowered == INFO_FILE:
        return f"{INFO_FILE}.plain", True
    return name, False


def _unplan_lunii(name: str) -> tuple[str, str] | None:
    """The pack entry one file of a Lunii-layout folder came from: (name, how it is ciphered).

    `plain` is copied as it is, `table` is deciphered whole, `head` only its first 512 bytes.
    The tables and `info` take the `.plain` name a pack holds them under, and the assets the
    suffix a pack's media carries: the card writes neither. `key` and `bt` are the card's own.
    """
    parts = name.split("/")
    if parts[-1].lower() in (KEY_FILE, SAVE_FILE):
        return None
    if parts[-1].lower() in LUNII_TABLES:
        return f"{name}.plain", "table"
    if parts[0] in LUNII_ASSET_DIRS:
        return f"{name}{LUNII_ASSET_DIRS[parts[0]]}", "head"
    if parts[-1].lower() == INFO_FILE:
        return f"{INFO_FILE}.plain", "plain"
    return name, "plain"


def _unpack_lunii(folder: Path, device: Device, dest: Path) -> None:
    cipher = device.lunii_cipher
    for source in sorted(folder.rglob("*")):
        if not source.is_file():
            continue
        entry = _unplan_lunii(source.relative_to(folder).as_posix())
        if entry is None:
            continue
        name, how = entry
        raw = source.read_bytes()
        try:
            data = raw if how == "plain" else (
                cipher.decrypt_table(raw) if how == "table" else cipher.decrypt_head(raw)
            )
        except ValueError as exc:
            raise FlamDeviceError(f"{source} is not a Lunii story file: {exc}") from exc
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def unpack(card: Path, uuid: str, dest: Path) -> Path:
    """The story installed under `str/<uuid>`, written back as the pack folder it came from.

    `info` and the scripts are read through the keys the story itself was written with -
    the card's `.mdf` keys, or the `bt` a story the device's store sold carries - so the
    card has to be there: a story folder copied out on its own cannot be opened. A story
    the Lunii tools put on the card is read through the same `.mdf` keys in their Lunii
    order, and comes back as the `.plain.pk` it was before the card ciphered it. The card
    never holds `uuid.bin` — the story folder is named after it — so it is written back
    from the folder's name.
    """
    card = Path(card)
    if not is_uuid(uuid):
        raise FlamDeviceError(f"{uuid!r} is not a story folder name")
    folder = _story_dir(card, uuid)
    device = read_mdf(card / MDF_FILE)
    dest = Path(dest)
    if is_lunii_layout(folder):
        _unpack_lunii(folder, device, dest)
    else:
        keys = story_cipher(folder, device, card_keys(card / STORIES_DIR, device))
        for source in sorted(folder.rglob("*")):
            if not source.is_file():
                continue
            entry = _unplan(source.relative_to(folder).as_posix())
            if entry is None:
                continue
            name, encrypted = entry
            raw = source.read_bytes()
            try:
                data = keys.decrypt(raw) if encrypted else raw
            except ValueError as exc:
                raise FlamDeviceError(f"{source} is not a file this tool wrote: {exc}") from exc
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if not (dest / "main.lua").is_file():
            raise FlamDeviceError(
                f"{folder} holds no main.lsf: it is not a story this tool can read back"
            )
    (dest / "uuid.bin").write_bytes(bytes.fromhex(uuid.replace("-", "")))
    log.info("read the story %s off %s into %s", uuid, card, dest)
    return dest


def _title(info: bytes) -> str:
    """The story's own title: the first line of the `info.plain` the card holds ciphered."""
    try:
        lines = info.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return ""
    return lines[0].strip() if lines else ""


def _digest(uuid: str) -> bytes:
    """The story's own four bytes, read out of the folder name it is saved under."""
    return bytes.fromhex(uuid.replace("-", ""))[:4]


def save_name(story: Story) -> str:
    """The pack name the story is written under when nothing was typed for it: its own
    title, or the name a story list gave it when the card could not say one."""
    from .flam_pk import pack_name

    return pack_name(story.title, _digest(story.uuid))


def _copy_pack(story: Path, out: Path, compress: int = zipfile.ZIP_DEFLATED) -> None:
    """Every file of the unpacked story, as the card holds it, into one `.pk`.

    `compress` is how the archive stores them: a Lunii `.plain.pk` is stored whole, the way
    the Lunii tools write one.
    """
    with zipfile.ZipFile(out, "w", compress) as archive:
        for entry in sorted(story.rglob("*")):
            if entry.is_file():
                archive.write(entry, entry.relative_to(story).as_posix())


def _rewrite_pack(story: Path, out: Path) -> None:
    """A story the store sold, rebuilt as the pack this tool writes.

    The store's own scripts describe the story screen by screen; `flam_store` reads them
    back into the graph `script/nodes.lua` holds, and the conversion runs over that story
    like over any other, keeping the pictures and the sounds the store shipped with it.

    The store spoke its own chapter titles and its own title card, so the conversion is
    told to keep the sounds the story carries and to make none of its own: nothing here
    has to be said that the store did not already say.
    """
    from .cli import convert
    from .telmi_builder import Announce

    with tempfile.TemporaryDirectory(prefix="flam-rewrite-") as work:
        if convert(
            story,
            Path(work),
            fmt="flam-pk",
            announce=Announce(mode="chapter"),
            cover_audio_original=True,
        ) != 0:
            raise FlamDeviceError(f"{story.parent.name}: the story could not be rewritten")
        built = next((path for path in sorted(Path(work).glob("*.pk"))), None)
        if built is None:
            raise FlamDeviceError(f"{story.parent.name}: the rewrite wrote no pack")
        shutil.move(str(built), out)


def backup(card: Path, uuid: str, dest: Path, name: str = "") -> Path:
    """The story installed under `str/<uuid>`, written out as a pack any Flam can take back.

    The card has to be there to take the backup — `unpack` reads the story's keys out of
    the card's `.mdf`, or out of the `bt` a story the device's store sold carries — but
    nothing after that does. The pack holds neither `key` nor `bt`: `key` is the card's
    serial written out, the one thing that ties a story folder to the machine it was
    written on, and `bt` is the selling account's own key. `install` writes the target
    card's own `key` and re-opens the story with its own keys, so the same pack goes onto
    any Flam.

    A story this tool installed is copied file for file. A story the store sold is
    rewritten first: the launcher runs it from its own Lua, which no other Flam can be
    asked to carry, so its screens are read back into this tool's graph and its pictures
    and sounds rebuilt from it.

    `name` is the name to save it under, when the caller has one; without it the title
    the card's own `info` carries is used. Either way the name ends the way the launcher
    of that story's own layout reads one: a story in the Lunii layout is saved back as the
    `.plain.pk` the Lunii tools wrote it from.
    """
    from uuid import UUID

    from .flam_pk import pack_name
    from .lunii_pk import pack_name as lunii_pack_name

    card = Path(card)
    dest = Path(dest)
    with tempfile.TemporaryDirectory(prefix="flam-backup-") as tmp:
        story = unpack(card, uuid, Path(tmp) / "story")
        title = name.strip() or _title((story / f"{INFO_FILE}.plain").read_bytes())
        lunii = (story / LUNII_RECORDS).is_file()
        file = lunii_pack_name(title, UUID(uuid)) if lunii else pack_name(title, _digest(uuid))
        out = dest if dest.suffix.lower() == ".pk" else dest / file
        out.parent.mkdir(parents=True, exist_ok=True)
        if lunii:
            _copy_pack(story, out, zipfile.ZIP_STORED)
        elif (story / OWN_GRAPH).is_file():
            _copy_pack(story, out)
        else:
            _rewrite_pack(story, out)
    log.info("backed up the story %s off %s to %s", uuid, card, out)
    return out


def dump(card: Path, uuid: str, dest: Path, name: str = "") -> Path:
    """The story installed under `str/<uuid>`, deciphered into one zip, nothing rewritten.

    `backup` answers "a pack another Flam can take", which for a story the store sold means
    rebuilding its screens into this tool's graph — and the store's own scripts, the only
    record of how that story is really built, are gone by then. This answers "the story as
    the card holds it": the store's `main.lua` and its `script/*.lua`, its `info.plain`, its
    pictures and its sounds, each one as `unpack` read it. `key` and `bt` are the card's own
    and `unpack` never writes them, so the zip ties nothing to the machine it came from.
    """
    from .flam_pk import PACK_SUFFIX, pack_name

    card = Path(card)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="flam-dump-") as tmp:
        story = unpack(card, uuid, Path(tmp) / "story")
        title = name.strip() or _title((story / f"{INFO_FILE}.plain").read_bytes())
        out = dest / f"{pack_name(title, _digest(uuid))[: -len(PACK_SUFFIX)]}.store.zip"
        _copy_pack(story, out)
    log.info("dumped the story %s off %s to %s", uuid, card, out)
    return out


def _story_info(folder: Path, device: Device, keys: list[Cipher]) -> bytes:
    """The story's `info` plain.

    A story the Lunii tools wrote leaves its `info` plain on the card — the card's own keys
    turn it into noise — so it is read as it is.
    """
    if is_lunii_layout(folder):
        return (folder / INFO_FILE).read_bytes()
    return story_cipher(folder, device, keys).decrypt((folder / INFO_FILE).read_bytes())


def stories(card: Path, language: str | None = None) -> list[Story]:
    """Every story under `str`, each with the title its ciphered `info` carries.

    Only `info` is opened: the scripts, the pictures and the sounds stay where they are.
    A folder whose `info` no key here can open - a story bought on another machine's
    account, whose `bt` did not come with it - is named from the story lists this app
    fetched instead.
    """
    card = Path(card)
    device = read_mdf(card / MDF_FILE)
    keys = card_keys(card / STORIES_DIR, device)
    known = story_names.names(language)
    entries: list[Story] = []
    for uuid in story_folders(card):
        folder = _story_dir(card, uuid)
        try:
            title = _title(_story_info(folder, device, keys))
        except (OSError, ValueError, FlamDeviceError):
            title = ""
        size, files = _scan(folder)
        entries.append(
            Story(
                uuid,
                title or known.get(uuid.lower(), ""),
                size,
                _origin(files, story_names.source(uuid)),
            )
        )
    return entries


def _scan(folder: Path) -> tuple[int, set[str]]:
    """Every byte the story folder holds on the card, and the paths it holds them under,
    lowercase, as the folder's own relative paths."""
    total = 0
    files: set[str] = set()
    for entry in folder.rglob("*"):
        try:
            if entry.is_file():
                total += entry.stat().st_size
                files.add(entry.relative_to(folder).as_posix().lower())
        except OSError:
            continue
    return total, files


def _origin(files: set[str], listed: str) -> str:
    """Which tool wrote this folder, from the files it left behind.

    `listed` is which story list names the folder's uuid, when one does: a story in the
    Lunii layout is the store's own unless only the community list carries it.
    """
    if GRAPH_FILE in files:
        return story_origin.CONVERTER
    if files & LUNII_LAYOUT_FILES:
        return story_origin.UNOFFICIAL if listed == "community" else story_origin.LUNII
    if MAIN_FILE in files:
        return story_origin.FLAM
    return story_origin.UNKNOWN


def free_space(root: Path) -> int:
    """Bytes the card mounted at `root` still has room for."""
    return shutil.disk_usage(root).free


def read_index(root: Path) -> list[str]:
    """The uuids of `etc/library/list`, in order, lowercase, duplicates dropped."""
    path = Path(root) / LIBRARY_DIR / INDEX_FILE
    if not path.is_file():
        return []
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise FlamDeviceError(f"{path} cannot be read: {exc}") from exc
    if len(raw) > MAX_INDEX_BYTES:
        raise FlamDeviceError(f"{INDEX_FILE} is over {MAX_INDEX_BYTES} bytes")
    if b"\x00" in raw:
        raise FlamDeviceError(f"{INDEX_FILE} holds a zero byte")
    text = raw.decode("utf-8", "replace")
    if text.startswith("﻿"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    entries: list[str] = []
    seen: set[str] = set()
    problems = 0
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if not is_uuid(line):
            problems += 1
            continue
        uuid = line.lower()
        if uuid in seen:
            continue
        seen.add(uuid)
        entries.append(uuid)
    if text.strip() and not entries:
        raise FlamDeviceError(f"{INDEX_FILE} holds no uuid the device can read")
    if problems:
        log.warning("%s: %d line(s) were not a uuid and were dropped", INDEX_FILE, problems)
    return entries


def _write_verified(path: Path, body: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    if path.read_bytes() != body:
        raise FlamDeviceError(f"{path.name} was not written back as it was written")


def drop_cache(root: Path) -> None:
    """Remove the firmware's story-menu cache, which the firmware then rebuilds.

    The cache is what the story menu reads. A story folder that was just rewritten
    can carry another title and another cover, so the cache is stale even when
    `etc/library/list` came out unchanged - which is every install over a story the
    device already lists.
    """
    (Path(root) / LIBRARY_CACHE).unlink(missing_ok=True)


def _write_index(root: Path, entries: list[str]) -> bool:
    """Replace `etc/library/list`, keeping a usable index on the device at every step."""
    root = Path(root)
    directory = root / LIBRARY_DIR
    list_path = directory / INDEX_FILE
    new = directory / f"{INDEX_FILE}.new"
    backup = directory / f"{INDEX_FILE}.bak"
    for leftover in (new, backup):
        if leftover.exists():
            raise FlamDeviceError(
                f"{leftover.name} is left from an interrupted write: remove it first"
            )
    old = list_path.read_bytes() if list_path.is_file() else None
    body = "".join(f"{uuid}\n" for uuid in entries).encode("ascii")
    if old == body:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    _write_verified(new, body)
    _write_verified(backup, old or b"")
    os.replace(new, list_path)
    if list_path.read_bytes() != body:
        shutil.copyfile(backup, list_path)
        backup.unlink(missing_ok=True)
        raise FlamDeviceError(f"{INDEX_FILE} was not replaced as expected: the old list is back")
    drop_cache(root)
    backup.unlink(missing_ok=True)
    return True


def add_story(root: Path, uuid: str) -> bool:
    """Put `uuid` at the end of the story list and drop the firmware's cache.

    `True` when the list changed. The cache is what makes the device reread the
    list: without this the story stays out of the menu.
    """
    if not is_uuid(uuid):
        raise FlamDeviceError(f"{uuid} is not a uuid the device can read")
    uuid = uuid.lower()
    entries = read_index(root)
    if uuid in entries:
        return False
    entries.append(uuid)
    return _write_index(root, entries)


def delete(card: Path, uuid: str) -> None:
    """Take the story `uuid` off the card: its folder under `str`, its line on the list,
    and the firmware's menu cache.

    The menu reads `etc/library/list` and its cache, not the folders under `str`: a folder
    removed with its uuid left on the list leaves the menu offering a story the card cannot
    play. The list is written first, so a folder that will not go leaves an unreadable story
    sitting on the card rather than a broken menu on it.
    """
    card = Path(card)
    if not is_uuid(uuid):
        raise FlamDeviceError(f"{uuid} is not a uuid the device can read")
    folder = _story_dir(card, uuid)
    _write_index(card, [entry for entry in read_index(card) if entry != uuid.lower()])
    shutil.rmtree(folder)
    drop_cache(card)
    log.info("deleted the story %s off %s", uuid, card)
