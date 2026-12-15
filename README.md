# daisy-convertor

Turn an audiobook into a story for a **Telmi**, a **Lunii**, a **Flam** or a **Merlin** story-teller, or into a folder of MP3s for an ordinary player.

Give it a book — a DAISY audiobook, an EPUB, or a folder holding either — and it gives back a zip the machine understands: one part per chapter, the book's own audio, and a picture for each part.

Nothing is uploaded anywhere. The web page converts the book inside your browser; the app converts it on your machine.

## Get it

| Your machine | File to download |
| :--- | :--- |
| Windows | `daisy-convertor-<version>-setup.exe` — run it once: the app goes into your own folder with a Start Menu entry, and it offers Python, which only a speech engine needs |
| Linux | `daisy-convertor-<version>-x86_64.AppImage`, or the `.deb` |
| Mac, Apple silicon | `daisy-convertor-<version>-macos-arm64.dmg` |
| Mac, Intel | `daisy-convertor-<version>-macos-x86_64.dmg` |

from the [releases page](https://github.com/berthy456/daisy-convertor/releases/latest). Everything the converter needs is inside the file: no ffmpeg, no Python to install. The three better voices are the one thing that does want a Python — the Windows setup offers it, and **Options** installs the engine.

The Mac archive is not signed by Apple, so the first run needs right-click → **Open** instead of a double-click.

**Or use nothing at all:** the same converter runs in a browser tab at <https://berthy456.github.io/daisy-convertor/>. It asks the same questions in the same order as the app, hands you the same zip, and — in Chrome, Edge or any browser built on Chromium (Chromium, Brave, Vivaldi, Opera) — writes the story onto a mounted Lunii or Flam.

## Start here

The steps below name the app's buttons; the web page has the same ones under the same words.

The settings stand in three cards — **Audio**, **Display** and **Chapters** — each shut when the window opens, marked with a **+**. Press the line that names a card to open it, press it again to fold it away. **Audio** holds a frame of its own, **Advanced**, which opens on two columns side by side — **Chapters cards** beside **Ebook reading**; **Display** holds two cards, **Cover** and **Display text**. Opening a card makes the window as tall as the open cards need, never past the edge of the screen; opened past what the window can show, the cards scroll — the mouse wheel anywhere on them, or the bar that appears at their right edge — and the buttons at the bottom never move out of reach. The window is still moved by dragging any empty part of it.

### 1. Open the book

Press **Open a pack** and pick the book from the file list, or drop it on the window: a `.zip`, an `.epub`, a Flam `.plain.pk` or an unzipped folder — a DAISY audiobook pack, or a Telmi, Lunii or Flam story this converter wrote, which opens again and is cut differently. **Options** holds the folder the first file list opens in: once one has been used, the next opens where that one ended. The web page has **Open a pack** and **Choose a folder**, and takes a book dropped onto the page.

**Story language**, beside the **Open a pack** button, reads the book's language from the pack (**Auto**) or forces one, which decides the words the cards say and show.

The story is written next to the book, so you find it where the book already is.

### 2. Say which machine the story is for

**Output format**, on the line under the cards: Telmi, Lunii, Flam, Merlin (beta), MP3 playlist or DAISY. A second box appears beside it where the machine reads more than one archive: Lunii (B/W), Commercial PK or **Send to the Lunii**; Flam (.zip), Flam (.pk) or **Send to the Flam**; Merlin (beta) or **Send to the Merlin**; DAISY 2.02 or DAISY 3. Choose this before the cover: it decides the shape of every screen the pictures have to fit, and the pictures are drawn to match. The MP3 playlist and the two DAISY packs draw no pictures at all: they are the book itself, for a player that is not a story-teller.

**Send to the Flam**, **Send to the Lunii** and **Send to the Merlin** are the three choices that write onto the device instead of into a file: the Save button takes their name, and the window says **No Flam mounted**, **No Lunii mounted** or **No Merlin mounted** when the card is not plugged in. On a machine that mounts its disks somewhere the window cannot search, **Options → Flam folder**, **Options → Lunii folder** and **Options → Merlin folder** hold the folder each is mounted under, and are used only when that folder carries the card's own files: the Flam's `.mdf`, the Lunii's `.md` beside its story list `.pi`, the Merlin's `playlist.bin` at its root. Those archives are files, and a file beside a plugged-in card is not a story on it — neither device opens one.

**Open Story teller** stands under **Open a pack**, with the app's own mark, and is greyed for a format whose card this window cannot read. It opens the stories the mounted card holds — each with a tick, its name, where it came from, its uuid and its size — with the space left free on the card under them, and four buttons: **Save selected** writes the ticked ones out as `.plain.pk` files, **Backup the Flam** / **Backup the Lunii** asks once and then writes all of them, **Send a story** writes a pack from the disk onto the card, saying *convert it first* when the pack was written for the other machine, and **Delete selected** asks once and then takes the ticked ones off the card. The web page has the same section, under the same name, and its four buttons work from the tab.

Only the plain Lunii's screen has no colour, so only next to it does a **B&W inversion (negative)** tick appear, under the **Author** and **Title** fields beside the preview: it turns the picture inside out, as an old film's negative reads.

### 3. Give it a cover

Audiobook packs rarely carry one, so you can: **Choose image...** picks a picture from your machine, the **Cover** card's image field takes a web address you paste, and **Manual search** — beside the **Author** and **Title** fields under the preview — looks for the print book the audiobook was read from. The search asks Open Library, Google Books and Apple Books in turn — by the pack's ISBN first, then by the title and author — says **Searching the web for a cover…** while it works, and has **Stop** beside it. **DuckDuckGo** and **Google** are buttons in the **Cover** card: they open in your browser, which is the only place those two answer. The app searches by itself as soon as you pick the book, and leaves a cover you typed alone.

Without a cover the cards still work: they get a plain background and the chapter number.

### 4. Frame the cover

The **Display** card opens on a picture, under **Image crop to fit**: that box is exactly what the machine will show, at that machine's shape. A tall book cover does not fit a wide screen, and which part survives is easier to see than to describe.

Drag the picture to move it, or nudge it with the arrow keys. The mouse wheel, the two **Zoom** buttons or a typed percentage scale it: at **0%** the whole cover shows and the card's own colour fills the room a differently-shaped screen leaves, at **100%** the cover fills the screen, and past that it grows and the frame cuts it, which also opens room to move sideways. Beside the picture stand the **Contrast** and **Luminosity** sliders, the **Author** and **Title** fields and **Manual search**; the **Cover** and **Display text** cards under it hold the rest.

With the plain Lunii's screen chosen, **Auto Lunii cover** stands beside the zoom buttons. It cuts the cover's main object out of its background and redraws it as the Lunii's own picture: three tones on black, with the object lit and its shadow behind it. The picture it works on is the one you just framed, so zoom and crop first. **Advanced** beside it opens the tuning — how much the object is blurred, how hard its outline is drawn, how bright the light and the shadow are, how much of the picture the object keeps — each on its own slider, with **Apply Changes** redrawing the preview as you move them. The first use asks to install the cover tools, the way the voices do; they are downloaded once, kept in your own folder, and fixed at the versions this converter was tested with, so an update elsewhere cannot change a cover you already made. Only the plain Lunii offers it: the other screens keep their colours.

### 5. Choose how the book is cut

**Cut the book at**, on the **Chapters** card's title line, follows the book's own outline: **Chapters**, **Paragraphs** or **Sentences**. The last two make many short parts, which is how a long chapter becomes something a child listens to in one sitting. The book's own marks decide how many parts each gives, and the app only offers the levels that book can actually give; open the card and it lists how many parts each level would make, and how long each part runs.

**Display the text on screen**, in the **Display text** card, is the tick that shows each part's own words while its audio plays — the whole sentence, at the largest lettering that screen holds, with no cover behind it. Only a Telmi or a Flam screen is big enough to read a sentence on.

### 6. Listen, and drop what is not the story

**Chapters**, under the **Cut the book at** box, opens the list. Select a line and press **Listen**, or double-click it, to hear a chapter before deciding. One part plays at a time, and the button becomes **Stop** while it plays, so a part you have heard enough of is over when you say so. Untick the ones that are not part of the story — the legal notice, the table of contents, the "end of book" announcement — and what is left is renumbered, so the cards still count from 1.

### 7. Decide what the cards say

The **Audio** card's title line holds **Chapter card audio**: what each chapter card plays when it appears — a silent card, the number, the number and the total, the part's own name, "Chapter 4", the number and a question inviting the listener to continue, or the first seconds of the part it introduces. **Test the card** beside it plays that choice once, and beside that the line **Play the first** [box] **seconds of the part** says how long that opening runs — it is only there for that choice. Open the card for the **Speech** system and its **Configure the speech...** window, and the autoplay and **Pause after each:** settings. A story pack that already speaks on its own cards keeps that sound: only the cards it left silent get one made here, and a silent card silences them too.

The **Display text** card holds what the card *writes*: its first line — `Chapter 1`, `Chapter 1/20`, `1` or `1/20`, in the book's own language — and the line under it, nothing or the part's own name. **Options** holds the interface language (English, French, Chinese, Arabic, Turkish, German, Italian, Spanish, Portuguese, Dutch). The web page asks the same under **The chapter cards**: show how many parts there are, say the word chapter, say how many parts there are, and what each card plays.

The app can read the cards in a real voice. On the first conversion it offers to install that voice; say no and the machine's own voice reads them, or the cards stay silent. The web page uses recorded announcements instead, which are already in the page.

### 8. Save the zip

**Save the zip** stands at the right end of the line under the cards, which asks in the order the work is done: **Output format**, **Test the story**, **Options**, the **Overwrite an existing story folder** tick, then **Save the zip**. The wheel beside it turns while the app is working: on a conversion, and while a pack is read for its title, its parts and its own cover. How the last run ended is written in two lines at the bottom right of the window, in red when something stopped it; an overwrite says only that a file of the same name is already there and to tick the box to replace it. **Journal** opens everything the run wrote, in a window of its own: its first line is the command line that would run the same conversion, for a terminal; each run starts on an empty one and ends with a report that repeats its errors in red. When it finishes, the zip is next to the book.

### 9. Play it first

**Test the story** converts to a folder of its own and plays the pack on a drawn machine: the screen, the speaker's grill, and five keys — the two chapter keys, OK, Play/pause and Back. Play/pause holds the clip that is playing, and the same key picks it up where it stopped. The chapter keys step from one chapter to the next: on a card to the neighbouring card, on a chapter's clip to the neighbouring clip, and the key with no chapter on that side stays dark. A chapter keeps the card it is read for four seconds, then the screen goes dark. A Lunii story is opened from its archive, so its cards show the greys that screen keeps. On the web page, **Test the story** asks where the story should go before it builds one, writes it there, and plays it over the page; a browser that cannot be asked puts the zip in the download folder instead. The same emulator runs in a browser tab at <https://berthy456.github.io/daisy-convertor/emulator.html>, where it also reads a `.pk` card.

### 10. Put it on the machine

| Machine | What to do with the zip |
| :--- | :--- |
| Telmi | Telmi Sync → **Import → zip** |
| Lunii (B/W) | the zip in Lunii STUdio; its cards are drawn in the sixteen greys that screen keeps |
| Commercial PK | the `.pk` in Lunii.QT or open-story-teller, which writes it onto a story card. The same story in the layout the card keeps, and each picture brings its own sixteen colours |
| Lunii card | **Send to the Lunii** in the window, or `--install-lunii /media/<user>/LUNII` on the command line, writes it onto the mounted card: the story folder lands in `.content/<8 hex>`, its uuid joins `.pi`, and each file is ciphered the way the device ciphers it — the first 512 bytes with the key every Lunii shares, `ni` left plain, and `bt` cut from the ciphered `ri` with the key that card's own `.md` carries. A v3 card is refused: its stories use AES keys only the Lunii app's key file holds, and so is a story bigger than the card has room for. The web page's archive list has **Send to the Lunii** too, and Chrome, Edge or any browser built on Chromium writes the card from the tab. Back the other way, `--backup-lunii /media/<user>/LUNII <folder>` reads every story on a mounted Lunii off it as a `.plain.pk`, without the card's `bt`, so it converts onward or goes onto another Lunii |
| Flam | the same Telmi import; the Flam's own screen sizes are already used |
| Flam (.pk) | the archive itself is not read by the device: **Send to the Flam** in the window, or `--install-flam /Volumes/FLAM` on the command line, writes it onto the mounted Flam — the story folder lands in `str/`, its uuid joins `etc/library/list`, and the firmware's `usr/0/library.cache` is dropped so the menu rebuilds. The web page's archive list has **Send to the Flam** too: Chrome, Edge or any browser built on Chromium is asked for the card's folder and writes it from the tab, and another browser is told why it cannot and gets the `.plain.pk`. Back the other way, `--backup-flam /Volumes/FLAM <folder>` reads every story on a mounted Flam off it as a `.plain.pk`, without the card's `key`, so it converts onward with no card in sight or goes onto another Flam. `--dump-flam /Volumes/FLAM <folder>` writes each story as a `.store.zip` instead: deciphered, and left as the card holds it, so a story the Flam store sold keeps its own `main.lua` and its `script/*.lua`, which `--backup-flam` rewrites into a pack of ours. A story the Lunii tools wrote onto the card is read back through its own four tables and saved as the `.plain.pk` they wrote it from |
| Merlin | **Send to the Merlin** in the window, or `--install-merlin /Volumes/MERLIN` on the command line, writes it onto the mounted card: the `.mp3` and `.jpg` go at the card's root and the story's records join the card's own `playlist.bin` under its root. The web page's archive list has **Send to the Merlin** too: Chrome, Edge or any browser built on Chromium is asked for the card's folder and writes it from the tab, from the `-merlin.zip` export rather than a `.pk`, and another browser is told why it cannot. A Merlin card is only ever sent to — its stories are records of its own menu, which the page does not read back. Or the unzipped folder onto the micro-SD card by hand — `IMPORT.txt` inside says which files to copy and which never to delete |
| MP3 playlist | the unzipped folder onto any player's disk; it opens the folder and reads its playlist |
| DAISY 2.02 | the unzipped folder onto a DAISY player; it reads the pack's outline |
| DAISY 3 | the unzipped folder onto a DAISY 3 player; it reads the pack's package document and its outline |
| Yoto | command line only, for now: `--format yoto` writes the export a Yoto card's servers keep the story in — `data/card-data.json` beside one mp3 per chapter — and `--send-yoto CLIENT_ID` puts it on Yoto through its own API, with a code typed into the browser once. The Yoto app then lists the story, and its **Link to a card** writes it onto a MYO card: a Yoto card carries a link, never the story. `--yoto-card CARD_ID` updates a card that is already there. An export this tool wrote, and one taken off a card, both open here like any other pack |

**The chapters show their text.** Where the DAISY pack synced its text to the audio, each chapter's MP3 gets a `.lrc` and a `.srt` beside it: VLC and mpv read the subtitles, a lyric screen reads the lyrics.

## Small things that come up

**The Mac says the app cannot be opened.** It is not signed by Apple. Right-click it and choose **Open** once; after that it opens normally.

**The AppImage does not start.** Make it executable first: right-click → Properties, or `chmod +x daisy-convertor-*.AppImage` in a terminal.

**No cover was found.** Not every audiobook names the print book it came from: some carry the folder's own name as their title, or no author at all. Type the title and the author and press **Search in the app**, pick a picture yourself, or paste a link to one.

**The cards say nothing.** Either the cards were set to silent, or the voice was not installed. **Options** says which voice is being used.

**Nothing happens when a chapter is clicked.** The chapters window plays through the machine's own audio player; if the machine has none, the line still shows the chapter's length.

**"a file of the same name already exists".** A story with that name was made before, and the window says so in red at its bottom right. Tick **Overwrite an existing story folder** to replace it.

## For developers

[manual.md](manual.md) holds the command line, every option, the story formats and how they are written, the browser converter's limits, the tests, and how to build the binaries yourself.

## Licence

GPL-3.0-or-later, see `LICENSE`. Copyright 2026 berthy456 and qwen-flash-next.
