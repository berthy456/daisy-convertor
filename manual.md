# daisy-convertor manual

How to use the tool: the command line, every flag, the files each format writes, the tests, and how to build the binaries. For the app and the web page as a listener meets them, see [README.md](README.md).

Inputs: **DAISY 2.02, DAISY 3, text-only DAISY, EPUB**, and a **Telmi, Lunii or Flam story pack** read back in — a `.zip`, an `.epub`, a Flam `.plain.pk` or an extracted folder.
Outputs: **Telmi** story folder, **Lunii** STUdio zip, **Commercial PK** (`.plain.pk`), **Flam** pictures, **Merlin** card (beta), **MP3 playlist** folder, **DAISY 2.02** pack, **DAISY 3** pack.

`berthy456/daisy2telmi` is this tool under its old name, left at v3.0.1.

## Source install

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

Python 3.11+. ffmpeg must be on `PATH` (`winget install Gyan.FFmpeg`, `brew install ffmpeg`, `apt install ffmpeg`); the built binaries bundle their own copy, so only a source install needs it. Tkinter for the GUI: `pip install -e .[gui]` adds drag-and-drop; on macOS, Homebrew's Python needs `brew install python-tk@3.15`.

## Command line

```bash
daisy-convertor <pack> [output-folder]
```

No arguments opens the GUI, and `-v` alone opens it with its log frame carrying every line the converter writes, ffmpeg's own command lines included. The output folder is a parent: inside it the story gets Telmi's `<category>_<age>_<title>_<uuid>` name, unless the path already has that name. The title is normalized the way Telmi-Sync normalizes it, so a title outside the Latin alphabet leaves nothing: the folder the pack lives in is used then — the archive's own name when its files are spread over the archive instead of one folder — and `story` when that leaves nothing either.

| Exit | Meaning |
| :--- | :--- |
| 0 | written |
| 1 | pack unreadable, or ffmpeg failed |
| 2 | bad arguments, not a DAISY pack, output folder not empty |

### Flags

| Flag | Values | Default |
| :--- | :--- | :--- |
| `-v`, `--verbose` | | logs every ffmpeg call |
| `-f`, `--force` | | writes into a non-empty output folder |
| `--format` | `telmi` `lunii` `lunii-pk` `flam` `flam-pk` `merlin` `mp3` `daisy2` `daisy3` | `telmi` |
| `--merlin-merge` | a `playlist.bin` copied off a Merlin card | |
| `--install-flam MOUNT` | the folder a mounted Flam is seen as | with `--format flam-pk` only: writes the story into the device's `str/`, adds its uuid to `etc/library/list` and drops `usr/0/library.cache` so the menu rebuilds. With any other format it exits 2 |
| `--flam-mounts` | | lists each folder this machine has a disk mounted under and says whether a Flam's `.mdf` sits at its root, then stops. Exits 0 when a Flam was found, 1 when it was not |
| `--backup-flam MOUNT DEST` | the folder a mounted Flam is seen as, and the folder the packs are written to | reads every story under the card's `str/` back through the keys its `.mdf` carries and writes each one to DEST as a `.plain.pk`, without the `key` file the card writes; a story the card's own store sold is rewritten from its own scripts, and one the Lunii tools wrote onto the card is read through its own four tables and saved as the pack they wrote it from. Exits 0 when at least one story was written, 1 when none was |
| `--install-lunii MOUNT` | the folder a mounted Lunii is seen as | with `--format lunii-pk` only: writes the story into the card's `.content/<8 hex>`, ciphered as the device ciphers it, and adds its uuid to `.pi`. With any other format it exits 2. `--install-flam` and `--install-lunii` together exit 2 |
| `--lunii-mounts` | | lists each folder this machine has a disk mounted under and says whether a Lunii's `.md` and story list sit at its root, then stops. Exits 0 when a Lunii was found, 1 when it was not |
| `--backup-lunii MOUNT DEST` | the folder a mounted Lunii is seen as, and the folder the packs are written to | reads every story the card's `.pi` lists back from its `.content/<8 hex>` folder and writes each one to DEST as a `.plain.pk`, without the `bt` the card carries. Exits 0 when at least one story was written, 1 when none was |
| `--install-merlin MOUNT` | the folder a mounted Merlin card is seen as | with `--format merlin` only: the story's `.mp3` and `.jpg` go at the card's root and its records join the card's own `playlist.bin`, under the card's own root. With any other format it exits 2. Two `--install-…` flags together exit 2 |
| `--merlin-mounts` | | lists each folder this machine has a disk mounted under and says whether a Merlin card's `playlist.bin` sits at its root, then stops. Exits 0 when a Merlin card was found, 1 when it was not |
| `--jobs FILE` | a `jobs.json` the window's **Jobs** list wrote | instead of a pack, runs the jobs in FILE one after the other, each with the settings it was kept with; a job that fails is said so and the batch goes on. Exits 2 when the file cannot be read, 1 when at least one job failed |
| `--version` | | |

Before converting:

| Flag | Values | Notes |
| :--- | :--- | :--- |
| `--list` | | prints one line per part (number, length, title, clip count) and stops; needs no output folder |
| `--cut` | `chapter` `paragraph` `sentence` | where the book is cut; `chapter` follows the pack's own outline |
| `--captions` / `--no-captions` | | draws each part's own words as its picture, shown while its audio plays. Needs `--cut sentence` and a Telmi or a Flam screen |
| `--preview FOLDER` | | writes one playable MP3 per part into FOLDER and stops |
| `--drop CHAPTERS` | `2`, `2,4-6` | leaves those parts out, by the numbers `--list` prints; what is left is renumbered. A number outside the book, or dropping every part, exits 2 |

Cover:

| Flag | Values | Notes |
| :--- | :--- | :--- |
| `--cover IMAGE` | | draws the cards over this picture instead of the placeholder |
| `--find-cover` | | asks Open Library, Google Books, Apple Books and the Open Library search, in that order, for the print book named in `dc:source` (`dc:identifier` is the DAISY edition's own number, which no cover service knows); the ISBN asks come first and the title and author searches follow |
| `--cover-crop` | `top` `center` `bottom` | `center` |
| `--cover-zoom FACTOR` | 0–4 | 0 shows the whole picture and fills the frame's empty room with the card's own second colour, 1 fills the frame, more than 1 enlarges it past the frame so it can move sideways |
| `--cover-focus X Y` | two fractions | where the frame sits in the room the enlarged picture leaves around it: `0.5 0.5` is the middle, `0` the left or top edge, `1` the right or bottom one. What the window's drag leaves, in place of `--cover-crop`; values outside 0–1 are brought back |
| `--cover-aspect FACTOR` | 0.5–2 | widens or narrows the picture against the frame: 1 is the shape the fit chose, less leaves the frame's band at the sides, more pushes the picture past them. The **Display** card's Ratio row steps it by 0.05 at a time |
| `--ai-cover` | | redraws the cover with the shadow-and-light models before the cards are drawn: the cropped picture is what they are given, and what they answer with is what the cards are drawn over. Needs the cover tools, installed from the window's **Options** page, and `--format lunii`; with any other format it exits 2 |
| `--cover-scenes` / `--no-cover-scenes` | | redraws every picture a story pack carries for its parts, not only its cover. Does nothing for a book converted from scratch: its cards all reuse the cover, which was just redrawn. The **Advanced** page's tick writes the same choice into the settings, which a run with no flag reads |
| `--cover-original` / `--no-cover-original` | | keeps the pictures a story pack carries as that pack carries them: no search for another picture, and nothing drawn over them. The crop, the zoom, the shape and the two greys still apply, to every picture of the pack. Only a story this tool wrote carries pictures of its own; one that carries no cover of its own says so and draws the cover on a plain background. The **Display** card's tick writes the same choice into the settings, which a run with no flag reads |
| `--cover-audio-original` / `--no-cover-audio-original` | | keeps the sounds a story pack carries as it carries them: `title.mp3` is the pack's own cover file copied, never re-spoken nor replaced by silence, and no chapter card is spoken — a card the pack brought a recording with keeps it, a card it left unspeaking plays nothing. The **Audio** card's tick writes the same choice into the settings, which a run with no flag reads |
| `--cover-param NAME=VALUE` | `blur` `paint_blend` `keep_ratio` `clothes_at` `white_value` `gray_value` `dark_value` `dark_below` `outline` `supersample` `contrast_boost` `shine_at`, and `paint=yes/no` | one fine-tuning value of the cover models, as the window's **Advanced** page sets it; repeat the flag for each one. Each name takes the range its own slider has. A name the models do not know, or a value outside its range, exits 2 |
| `--install-cover` | | instead of a pack, builds the cover tools in the app's own folder — the pinned packages and the two models — and says which interpreter now holds them. The base is the run's `--tts-python`, or the Python the settings hold, which is the base of every environment the app builds |

Chapter card speech:

| Flag | Values | Notes |
| :--- | :--- | :--- |
| `--announce` | `off` `number` `number_of` `title` `number_title` `title_number` `chapter` `chapter_of` `prompt` `snippet` | what the card says; `title` is the default, which is the setting the app keeps. A pattern needing a name falls back to `chapter_of`, then to `chapter` when there is no total to say. `snippet` plays the part's own opening instead of any words |
| `--card-seconds` | 0.5–30 | 3.0. How many seconds of the part a card plays: with `--announce snippet`, and with any `--cut` below chapter |
| `--card-total` / `--no-card-total` | | whether the drawn card counts the parts: `4/12` or `4` |
| `--card-word` / `--no-card-word` | | writes the word for the part beside its number on each chapter card, as in `CHAPTER 4`; `--no-card-word` letters the number alone |
| `--card-title` / `--no-card-title` | | draws the part's own name on a second line of each chapter card, as in `THE WOLF`; `--no-card-title` letters the number alone |
| `--card-title-big` / `--no-card-title-big` | | letters the part's name at twice the size of the card's opening words; `--no-card-title-big` letters it at that size. A name too long for the band is still shrunk to fit it. The **Display** card's tick, beside the **Display text** choices, writes the same choice into the settings, which a run with no flag reads |
| `--card-osd` / `--no-card-osd` | | draws the on-screen lettering on the chapter cards at all; `--no-card-osd` leaves the cover plain, number included |
| `--card-number-at` | `top_left` `top_centre` `top_right` `centre_left` `centre` `centre_right` `bottom_left` `bottom_centre` `bottom_right` | where the card's number line is drawn: three bands down the card (top, centre, bottom) times three across it (left, centre, right); `top_right` |
| `--card-title-at` | the same nine places | where the card's title line is drawn; `top_left`. A pair putting both lines at one place moves the title to the next free place |
| `--card-negative` / `--no-card-negative` | | draws the black-and-white Lunii cards light-for-dark. Only those cards have a negative |
| `--card-contrast FACTOR` | 0.5–2 | 1 leaves the cover's lights and shadows as they are, more separates them, less brings them together. The **Display** card's slider writes the same value into the settings, which a run with no flag reads |
| `--card-luminosity FACTOR` | 0.5–1.5 | 1 leaves the cover's lights where they are, more lifts the whole picture up, less brings it down. The **Display** card's slider writes the same value into the settings, which a run with no flag reads |
| `--language` | `ar de en es fr it nl pt tr zh` | the phrase and the voice; wording in `src/daisy2telmi/i18n.py` |
| `--autoplay` | | a part advances by itself instead of waiting for OK. A card's audio plays as soon as the card is drawn either way |
| `--pause-after` | `sentence` `paragraph` `chapter` `never` | where an autoplaying story waits for OK; `never` is full autoplay. A story that does not autoplay waits at its chapters whatever is given here |
| `--tts` | `auto` `piper` `espeak` `say` `sapi` `coqui` `chatterbox` `command` `off` | `auto`: Piper when it is installed and has a voice for the language, then espeak-ng, then macOS `say`, then Windows speech. Asking for an engine whose package is missing logs a warning and uses `auto` |
| `--tts-voice` | | a Piper voice file (`fr_FR-siwis-medium`), a Coqui model (`tts_models/fr/css10/vits`), or an espeak-ng / `say` voice |
| `--tts-clip` | | a few seconds of someone speaking, which Coqui or Chatterbox reads with |
| `--tts-speed` | `slow` `normal` `fast` | `normal`. Piper, espeak-ng, `say` and Windows speech take it; the neural models do not |
| `--tts-expression` | `natural` `expressive` | `natural`. Chatterbox only: `natural` keeps the tuning its README says works well (`exaggeration=0.5`, `cfg_weight=0.5`), `expressive` uses the pair it suggests for expressive speech (`exaggeration=0.7`, `cfg_weight=0.3`) |
| `--tts-python` | | the interpreter that has `piper-tts`, `coqui-tts` or `chatterbox-tts` |
| `--tts-device` | `auto` `cpu` `mps` `cuda` | `auto` takes the fastest device for Coqui and Chatterbox, and the CPU for Piper; a forced device the machine lacks stops the run |
| `--tts-command` | | a template with `{text}` `{out}` `{lang}` `{locale}` `{voice}` |
| `--read-tts` | the `--tts` names | the engine the book's own text is spoken with. Empty takes `--tts`, and so takes `--tts-voice`: a voice belongs to an engine |
| `--read-voice` | | the voice the book's own text is spoken with, on a pack that carries no audio. Empty takes `--tts-voice` when `--read-tts` names the cards' engine |
| `--read-clip` | | the reference clip the book's text is read with. Empty takes `--tts-clip` |
| `--read-device` | `auto` `cpu` `mps` `cuda` | what a neural engine runs on when it reads the book's text. Empty takes `--tts-device` |
| `--read-speed` | `slow` `normal` `fast` | how fast the book's text is read. Empty takes `--tts-speed` |
| `--read-expression` | `natural` `expressive` | how expressive Chatterbox is when it reads the book's text. Empty takes `--tts-expression` |

Cards get a spoken number only when the cut is by chapter. At paragraph or sentence level a card plays the opening seconds of its own part instead, which is the only way to tell hundreds of cards apart; `--announce snippet` does the same at chapter level. `--card-seconds` sets how long that opening is. A part shorter than it is not stored twice: its card plays the part itself.

## Formats

| `--format` | Archive written | |
| :--- | :--- | :--- |
| `telmi` | `<story>-telmi.zip` | for Telmi Sync's **Import → zip** |
| `lunii` | `<story>-lunii.zip` | Lunii STUdio; cards drawn in the screen's sixteen greys |
| `lunii-pk` | `<Title>.lunii.<8 hex>.plain.pk` | the layout a Lunii story card keeps itself; Lunii.QT or open-story-teller writes it onto a card, and `--install-lunii` writes it onto a mounted one; the device never opens the archive |
| `flam` | `<story>-flam.zip` | the Telmi archive, at the Flam's own screen sizes (320×212 scene, 104×136 thumbnail) |
| `flam-pk` | `<Title>.flam.<8 hex>.plain.pk` | the layout a Flam story folder keeps itself: Lua, LIF pictures and a seek table beside each sound. `--install-flam` writes it into the device's `str/`; the device never opens the archive |
| `merlin` | `<story>-merlin.zip` | beta |
| `mp3` | `<Book title>-mp3.zip` | one folder of MP3s and playlists, for a player that is not a story-teller |
| `daisy2` | `<Book title>-daisy2.zip` | a DAISY 2.02 pack, for a DAISY player |
| `daisy3` | `<Book title>-daisy3.zip` | a DAISY 3 pack (ANSI/NISO Z39.86-2005), for a DAISY player |

Each archive carries the format it holds in its name. The two `.pk` archives keep the `.plain.pk` tail their format is named for, so their tag sits before it.

For the story formats the Telmi story folder is always written as well; the archive is made from it. The `mp3`, `daisy2` and `daisy3` packs have no story folder: what the tool writes is the archive.

A story that lists its own items keeps them where a player can show them: the Telmi folder and the Flam pack. A Lunii card has no inventory, so `lunii` and `lunii-pk` write no items, no operations on them and none of their pictures, and say how many were left out.

### The audio each player accepts

| Format | What the player takes | What this tool writes |
| :--- | :--- | :--- |
| `telmi` | MP3, 44100 Hz, mono or stereo, 64–192 kbps, taken as it is only where a pack already in Telmi format is imported: `ConvertFolderTelmi.js` copies each file. The player itself resamples whatever it is given — `mpg123_format(handle, 44100, 2, …)` | 44100 Hz mono CBR 128 kbps, except a part whose clips are whole MP3s at one rate, which is joined frame by frame |
| `lunii`, `lunii-pk` | MP3 at 44100 Hz or higher, mono | the source bytes when the source is already MP3 at 44100 Hz or higher and mono; otherwise 44100 Hz mono CBR 128 kbps |
| `flam`, `flam-pk` | any MP3. The launcher reaches each second through the `.mp3map` beside the sound, whose byte offsets and durations are counted in samples at 88200 Hz whatever rate the sound was written at | the source bytes, with a `.mp3map` built from the file's own frame headers |
| `merlin` | 44.1 kHz stereo 128 kb/s, no ID3 tag | always re-encoded to 44100 Hz, stereo, CBR 128 kbps |
| `mp3` | any MP3 a plain player reads | the same rule as the story folder: joined whole where the clips allow it, otherwise 44100 Hz mono CBR 128 kbps |
| `daisy2`, `daisy3` | the pack's own rate | joined whole where the clips allow it — the 22050 Hz mono 56 kbps reference pack stays that; a trimmed or spoken clip is written at 44100 Hz mono CBR 128 kbps |

Two sounds are always written new, whatever the format: a chapter that carries no audio and is spoken, and any clip trimmed out of a longer one, which is what `--card-seconds` cuts.

`--cover-audio-original` says the pack's own sounds are this story's sounds. It copies the pack's own cover sound into `title.mp3` instead of re-speaking it; from there it follows the same rule as every other sound of the pack: unchanged for a Telmi, a Flam or a DAISY pack, unchanged for a Lunii when it is already MP3 at 44100 Hz or higher and mono, re-encoded for a Merlin. It also speaks no chapter card: a card the pack brought a recording with keeps that recording, and a card the pack left unspeaking keeps its picture and its lettering and plays nothing — whatever the **Chapter card** combobox is set to, which the window greys out with the tick on. A run with the tick needs no voice of its own, so the red line beside the voice box stands down.

### Telmi story folder

```
stories/_00_Wesh la fee_292b74ca-d8be-53f9-a5d5-5224a36bbd02/
  metadata.json
  nodes.json
  notes.json
  title.mp3      the pack's spoken title, played on the story's title screen
  title.png      640x480: the cover, or a placeholder
  cover.png      512x512 copy of the same, referenced by metadata.json
  audios/
    s0.mp3 ... sN.mp3      one per part
  images/
    m0.png ... mN.png      640x480: the cover with the card text over it, or the number on a placeholder
    s0.png ... sN.png      only with --captions: the part's own words, on the card's ground and with no cover
  text/
    book.txt               the book as plain text, part by part
    s0.lrc ... sN.lrc      each part's synced text, one `[mm:ss.xx]` line each
    s0.srt ... sN.srt      the same lines as subtitles
```

The zip nests the folder one level, because `findDirectory` in Telmi-Sync's `ConvertZip.js` counts `metadata.json`, `nodes.json`, `title.mp3` and `title.png` in a single zip directory and requires exactly four. Telmi-Sync renames the folder on import, so the name is for readability before import.

`nodes.json` uses the same shape as Telmi-Sync's own audio-list importer:

```
startAction → m[0]
m<k>   menu card: image m<k>.png, ok → s<k>
s<k>   chapter:   audio s<k>.mp3, autoplay on, ok → m[k+1], home → m[k]
```

A card the story stops on carries its card audio and waits for OK (`autoplay: false`); a card it runs straight through has no audio and `autoplay: true`. Which cards those are comes from `--cut` and `--pause-after`: a book cut to chapters stops at every one of them, and a finer cut stops at the end of each chapter unless it was asked to pause at its own parts.

The two lists are the same one: a card left with no audio — `--announce off`, or a chapter sound the pack already carried — is run through rather than stopped on, because a stop with nothing to say is a silent screen between two parts. A card several branches begin on is the exception: it waits whatever it carries, so that the wheel can be scrolled onto it.

A story pack read back in carries the sound its own cards already play: that sound is copied into the new pack as `c<k>.mp3`, and only the cards it left silent get one spoken or cut here. `--announce off` silences a carried card with the rest, and a card the story runs through keeps no sound either way (`story_reader._card_audio`, `telmi_builder.build_story`; `cardAudio` and `options.cardAudioSource` in the page).

A story pack read back in keeps its graph as well as its card sounds: each part's OK press is written where the pack led it — the part after it, one further along, a choice the player scrolls through, or nothing at the end. The stages that carry no audio and no words of their own are kept with it: a picture, an inventory change or a wheel to scroll through is a part of the story, and dropping one would drop the branches that lead to it and the picture it shows. Such a stage names no `audio` and gets no MP3 (`story_reader.read_story`, `build_nodes`'s `chapter_audio`). The three outputs that write one track per part — the MP3 playlist and the two DAISY packs — skip those parts, having nothing to put on their track.

With `--captions` a chapter stage carries `image: s<k>.png` too; without it the chapter has no picture and keeps showing the card it was read from.

The last chapter's `ok` is `null`, which is how the published sample packs end a story.

A Telmi story has no night-mode flag: the player's night mode takes the story already open in front of it. What decides whether a chapter joins that playlist is the graph's own `control.autoplay` and `control.ok`, set so a chapter runs on by itself. A Lunii archive carries one word, `nightModeAvailable`, and a converted audiobook always sets it, because it never asks for anything but the next chapter.

### The book's text, kept in the story folder

A DAISY pack carries its text synced to its audio. A story graph has nowhere to show that text, so the conversion keeps it in a `text/` folder beside the audio it was read over: `book.txt` holds the whole book part by part, and every part that had synced text gets a `.lrc` and a `.srt` named after its `s<k>.mp3`, timed the same way the mp3 playlist pack times them. No story teller reads any of it — it is the archive of what the pack said, kept so a later format can use it.

The folder is written for every story format. It rides inside the Telmi and Flam zip, and it sits in the story folder for Lunii, Commercial PK and Merlin; the STUdio zip, the `.pk` archive and the Merlin card archive hold only the files their player reads, so those three keep the text in the folder next to them. The web page writes the same `text/` folder into the same zips.

### The sentence pictures

`--captions` draws each part's own words as its picture and puts it on that part's stage, so the screen reads the sentence while its audio plays. The card keeps the cover; only the playing part goes plain.

The whole sentence is drawn, at the largest lettering the screen still holds: the size is found by trying the largest and stepping down until every line fits. The air between two lines grows with the lettering but never below 4 pixels, so a tall sentence at small lettering does not read as one solid block. A sentence too tall even at the smallest lettering keeps the lines the screen has room for. Each picture is a PNG of 0.6–3.7 KB on Flam and 1.6–10.3 KB on Telmi: a 569-sentence book's whole `images/` folder, cards included, is 4.4 MB on Flam and 6.6 MB on Telmi.

Only a Telmi or a Flam screen is big enough to read a sentence on — a Lunii's is not, and a Merlin card has none — and the cut must be at sentences, because one picture per part is only worth drawing when each part is one sentence. Asking for captions on another format or another cut stops the run rather than writing a story that shows nothing.

The desktop letters the words with the three typefaces bundled in `src/daisy2telmi/assets` under the SIL Open Font Licence: Arimo for the Latin, Greek and Cyrillic letters, Noto Sans Arabic for Arabic, and Noto Sans SC for Chinese and Japanese. Each line is lettered with the first of the three that has a glyph for every character of it, so a line mixing Han characters with Latin ones is written whole by the one that carries both. They have lower case as well as upper, and the accents the Latin-script languages write with. A script none of the three carries — Hangul, Hebrew, Thai — gets no caption pictures; the web page letters those with the browser's own font.

The page needs the same three files at a URL of its own. `tools/make_web_fonts.py` writes them into `web/fonts/` from `src/daisy2telmi/assets/`; that folder is not tracked a second time, and the `web` job runs the script before it tests the page and before it publishes it.

### Lunii `.plain.pk`

The graph is flattened into fixed-size records instead of a `story.json`; the media is renamed to the eight hex characters the card reads. Stored, not deflated.

| File | |
| :--- | :--- |
| `nm` | no bytes; its presence is what offers night mode |
| `ni` | a 0x200 header (format version, story version, header size, node size, and the node, `ri` and `si` counts), then one 0x2C record per stage: its picture and sound as `ri`/`si` indices, an OK and a home press each as `(base, count, pick)` into `li`, then the wheel, ok, home, pause and autoplay flags as 16-bit words. `-1` is the device's own "nowhere to go" |
| `li.plain` | the stage indices a choice leads to, four bytes each. One action node owns one unbroken run of them, which is what a transition's `base` and `count` point at |
| `ri.plain`, `si.plain` | one 12-character name per picture and per sound: `000\` then eight hex characters |
| `rf/000/<8 hex>.bmp` | the card: 320×240, four bits a pixel, BI_RLE4, sixteen colours, lines stored top line first, `biClrUsed` left at zero and `biClrImportant` at 16 |
| `sf/000/<8 hex>.mp3` | MP3, at least 44100 Hz, mono. Anything else is re-encoded on the way in |
| `uuid.bin` | the story's 16 uuid bytes |
| `_metadata.json`, `_thumbnail.png` | the title and picture Lunii.QT lists the story under. Neither reaches a card |

The `bt` authorisation file a card really carries needs that card's own key, so no `.plain.pk` holds one. Lunii.QT writes it as it copies a pack onto a card; `--install-lunii` reads the key off the card's `.md` and writes it there too.

`--backup-lunii MOUNT DEST` runs `--install-lunii` backwards for every uuid the card's `.pi` lists: each file under its `.content/<8 hex>` folder has its first 512 bytes deciphered with the key every Lunii shares, `ni` and `nm` are taken as the card holds them, and `uuid.bin` is written back from the `.pi` record. `bt` is left out — it is cut from the ciphered `ri` with the key this card's `.md` carries, so it says only that this card may read this story. What is left is the story before any card ciphered it, which `--install-lunii` writes onto any other Lunii. A card holds no title: `li` is stage indices only, so each pack is named `story.lunii.<8 hex>.plain.pk` after the folder the card names the story by. Chrome, Edge and the other browsers built on Chromium do the writing from the page too: **Send to the Lunii** asks for the card's folder and `web/card.js` cipheres and writes it, `.md` key and `bt` included.

### Flam `.plain.pk`

The same story in the layout the Flam's launcher reads off its own card. Stored, not deflated: the media is MP3 and LIF already.

| File | |
| :--- | :--- |
| `script/nodes.lua` | the graph as one Lua table the launcher `return`s: each stage with its picture, its sound, its OK and home transitions, its controls, its inventory operations, and the `actions` runs a transition indexes into. Every card carries `role = "title"`, the launcher's own marker for an announced title: it is read and shown, and left out of the chapter count, so the gauge and the chapter menu hold the story's parts rather than twice as many entries. The pack begins on the part its start names, in an action holding that part alone, and keeps the full chapter menu for the back button |
| `img/*.lif` | the pictures at the Flam's own sizes: 320×212 for a scene, 104×136 for the library thumbnail, 89×120 for the title card, 128×128 for an inventory icon, and an 8×8 `img/empty.lif` where a stage draws nothing. LIF is the launcher's own format: `liff`, the width and the height as four-byte words, a channel byte, then opcodes — a packed RGB with its alpha, a cached colour slot, a run of the last pixel up to 62 wide, a one-byte nudge off the last colour, a green delta, a packed RGB alone — and a tail of seven zero bytes closed by `0x01` |
| `sounds/*.mp3` | MP3, each with a `.mp3map` seek table beside it: a head saying how long the sound is and where its audio starts, then one record per second — the byte to read, and how far into the sound it sits. Both numbers count samples at 88200 Hz, whatever rate the sound was written at |
| `main.lua`, `script/story.lua`, `script/*.lua`, `img/script/*.lif` | the story runtime the pack runs on, copied from scarlaty/flam-player (GPL-3.0-only) into `src/daisy2telmi/flam_runtime/`; its `runtime/manifest.txt` names the files the pack must carry |
| `info.plain` | four lines: the title, the subtitle — the title again when the story has none — the id the launcher lists the story under, and the title |
| `version` | `1` |
| `uuid.bin` | md5 of the story uuid, which is what the pack's name ends with and what the device names the story folder from. A story read back off a card names its folder by those 16 bytes already, and `metadata.json` carries them as `card_uuid`: they are written as they are, so converting such a pack again lands on the story it came from instead of beside it |

`--install-flam` writes the pack into the device's `str/<uuid>`: the folder is named after `uuid.bin` written back as a dashed uuid, `info` and every script are ciphered AES-128-CBC with the key and the IV the device's `.mdf` carries, a 32-byte `key` says the story was written for that serial, and the pictures and the sounds are copied as they are. The uuid joins `etc/library/list` and `usr/0/library.cache` is dropped so the menu rebuilds — on every install, including one that replaces a story the card already lists, whose line in the list stays as it is while its title and its cover have just changed. The cover the menu shows is the story's `img/thumbnail.lif`. Chrome, Edge and the other browsers built on Chromium do the same from the page: **Send to the Flam** in the archive list asks for the card's folder and `web/card.js` writes it — the same `.mdf` keys, the same 32-byte `key`, the same list. Other browsers get the `.plain.pk` download and the page says why.

`--backup-flam MOUNT DEST` runs the same mapping backwards for every folder under the card's `str/`: `info` and the `.lsf` scripts are read through that card's `.mdf` keys, every other file is copied as the card holds it, and `uuid.bin` is written back from the folder's name. The `key` file is left out — it is the card's serial written out, and it is the only part of a story folder that says which machine it was written on. The pack that comes out is therefore readable by this converter with no card in sight, and `--install-flam` writes it onto any other Flam with that one's own `key` and its own keys.

A folder holding `script/nodes.lua` was written by this tool, and a backup hands it over as the card holds it. A folder without it was sold by the Flam's own store: its story is described by the Lua under `script/` — one function per screen, each handing the screen to a module of the store's player — and `flam_store.py` reads those scripts into the graph our launcher writes, so the backup is a pack of this tool's own, built by the same conversion as any other story. The store's pictures, its sounds, its spoken title card and its spoken chapter titles are kept as they are; the store's own scripts are not copied. A backup of a store story runs the conversion, so it needs ffmpeg. A part the story reaches by a move the player picks — one option of a choice list, or one arm of a `Condition_*` test — waits for OK; a part the story walks on to by itself plays on.

| what the store's scripts hold | what the pack holds |
| :--- | :--- |
| `chapterData` on a chapter | a card of its own before the part, carrying the chapter's title, its picture and its recording; every move into the chapter lands on it |
| `audio-player` | a part that plays its sound to the end and moves on by itself |
| `list-choice`, `list-choice-circular`, `image-choice`, `list-quiz` | a part asking the question, and one card per option |
| `horizontal-notification`, `notification` | a card introducing the part it runs on to; the item it hands over is granted on that part |
| `modal-info` | a part whose OK is its primary button, whose back key is the menu |
| `title-card`, `title-screen`, `collection`, `detail` | the pack's title card and its inventory, read from `main.lua` and the story's `InitVariables` |
| a `Condition_*` calling another `Condition_*` | one action holding both branches it can reach; the inner test is written into it |
| `Start`, `EndStory`, `LateralBackStory`, `DisplayInventory`, `DisplayCompendium` | nothing: the launcher has those screens itself |

Two things the store's scripts say have no equivalent in this graph, so a rewritten story loses them: the per-chapter `notification.<function>_played` flags a test reads, which means a branch gated on them is taken every time the story walks it; and `state.registeredChoices[...].chN = false`, which makes an option show once. The store's two lists — the `inventory` it calls *Malle fantastique* and the `compendium` it calls *Mes souvenirs* — come across as the one collection this launcher has, the malle first and the souvenirs after it, each unlocked by the part that hands it over; a souvenir keeps the picture of its own entry, and not the padlock the store draws over an unwon one. A part the store drew no picture of its own — a `list-choice` question — shows its card.

A folder holding `ni` beside `li` was written onto the card by the Lunii's own tools, and a backup reads it through the four tables those tools write instead of the Flam's: `ni`'s 44-byte stage records start 512 bytes in, where its own header says and not where the header ends; `li` is the run of stage indices an action's options land on, padded on a card out to a whole cipher block; `ri` and `si` name the pictures under `rf/000/` and the sounds under `sf/000/`. Those three are deciphered AES-128-CBC with the card's `.mdf` key and IV as the Lunii layout reads them — each 4-byte word's bytes reversed — whole and with nothing stripped at the end, because the zero words that pad `li` are stage indices the card wrote. Each picture and sound is deciphered only over its first 512 bytes; the rest of the file is already plain. `ni` and `info` are plain, and the title the list shows is read from that plain `info`. The pack that comes out is named `<Title>.lunii.<8 HEX>.plain.pk` and stored whole: it is the pack the Lunii tools wrote the folder from, with none of the card's key material in it. It is not a pack a Lunii is sent to — a Lunii card holds no `info`, and `--install-lunii` ciphers every entry a pack carries except `ni` and `nm`.

### Merlin (beta)

No screen, no story graph: the micro-SD card holds one flat folder of `.mp3` and `.jpg` files named with a uuid, and a `playlist.bin` listing them as 152-byte records — the tree, the titles and the order are all in that file. `--format merlin` writes one record for the story and one per part, each MP3 at 44.1 kHz stereo 128 kb/s with no ID3 tag, each picture a 128×128 JPEG. The device never reads a record's title aloud, so each part's audio starts with its chapter card spoken. The window keeps the cover frame, the Display card and the card text for it, because its pictures are still cut to 128×128; **Test the story** is greyed for it, and the page hides its **Test the story** — the drawn machine walks a story graph, and this export has none.

`--merlin-merge PLAYLIST.bin` writes a file holding the card's own records plus this story under its root; without it the file lists only this story, and the card's own content stops showing until its original file is put back. `IMPORT.txt` in the archive says which files to copy and which ones (`sleep.cfg`, `wifi.cfg`, the `default` folder) never to delete.

`--install-merlin` does that copy itself: the media is written at the card's root, then `playlist.bin` is replaced by the card's own records with this story's renumbered above them and hung under the card's own root. Nothing the card already holds is rewritten — a media file it already carries, or a `sleep.cfg` a pack tries to name, makes the run exit 1 before anything is written — and `playlist.bin` is replaced under a `.new`/`.bak` pair, so a run that stops halfway leaves the card's own menu readable. `IMPORT.txt` is not copied onto the card.

Chrome, Edge and the other browsers built on Chromium do the same from the page: **Send to the Merlin** in the archive list asks for the card's folder and `web/card.js` writes the media and replaces `playlist.bin` from the tab, from the `-merlin.zip` export rather than a `.pk`. The API has no rename, so there is no `.new`: the old menu is copied to `playlist.bin.bak`, the new one written in place, read back and compared, and the spare dropped. A run that raises removes the spare; one the browser itself stops leaves it, and the next install refuses until it is removed. Other browsers get the zip download and the page says why. A Merlin card is a send target only: the page lists the stories a Lunii or a Flam card holds, never those of a Merlin one.

The format is undocumented and nothing here has been read back off a real Merlin. Telmi, Lunii and Flam are the stable outputs.

### mp3 playlist pack

No cards and no story graph: the archive holds one folder named after the book, which a player opens directly.

```
L'aigui creuse/
  001 - Chap 1 - L'aigui creuse.mp3        one per part; the number leads so a sorted player keeps the order
  001 - Chap 1 - L'aigui creuse-intro.mp3  the part's number and name spoken, sorted in front of it
  001 - Chap 1 - L'aigui creuse.lrc        the part's synced text, one `[mm:ss.xx]` line each
  001 - Chap 1 - L'aigui creuse.srt        the same lines as subtitles
  L'aigui creuse.m3u8  .m3u  .pls  .xspf   the same files in the same order, in four playlist formats
  L'aigui creuse.txt                       what the pack declared, then one line per part
  L'aigui creuse - text.txt                the book as plain text
  source/                                  the pack's own XML and SMIL, when it is a text-only DAISY
```

Every player reads an M3U; `.m3u8` is the same file in UTF-8, which is what a title with accents needs, and `.pls` and `.xspf` are for players that want the lengths and titles as fields instead of comments.

`--announce` chooses what the interludes say; `off` writes none. A plain player has no card to play an opening on, so every spoken pattern writes the number and the name, `snippet` included, and `--card-seconds` is left unused. The `.lrc` and the `.srt` are written only where the pack synced its text to the audio, and a player picks them up beside the MP3 of the same name: VLC and mpv read the `.srt`, lyric screens the `.lrc`. A pack that synced only its headings gets one line per part.

Each line's start comes from the clips its text was read over: a part's spans are laid end to end in order, then scaled to the length of the MP3 that was actually written, because a SMIL rounds the `npt` values it declares. A span with no declared range is timed by probing its own audio file.

The web page writes the same folder, with the same four playlists and the same lyric files; its interludes are the page's recorded announcements. It writes no `source/` copy: the page refuses a pack that has no audio to write.

### DAISY 2.02 pack

No cards and no story graph: the archive holds one folder named after the book, which is the pack a DAISY player opens.

```
ごんぎつね/
  ncc.html          the book's metadata, its outline, and the text every SMIL points at
  book0000.mp3      the front matter's audio, when the pack has any
  book0000.smil
  book001.mp3       one MP3 and one SMIL per chapter
  book001.smil
  …
```

`ncc.html` is one XHTML document: the book's `dc:` fields and the `ncc:` counts (`ncc:totalTime`, `ncc:tocItems`, `ncc:depth`, `ncc:files`), then the title as `<h1 class="title">` and one `<h2>` per chapter, each pointing at its SMIL. The chapter's synced text becomes one `<p id="…">` per mark, and the SMIL pairs each of them with the piece of that chapter's MP3 it was read over: `<par><audio clip-begin clip-end/><text src="ncc.html#…"/>`. Each mark stands at its own clip on the chapter's audio, so the clips the pack left unmarked — its pauses — do not pull the marks after them early. The last paragraph's clip runs to the end of the chapter's audio, so the tail a joined MP3 carries is not left with nothing highlighted. A chapter whose marks do not add up to the audio written for it is logged and written as one piece of audio with no text sync, rather than a sync that stops short.

The part files are named after the title's letters — `gonrub0001.mp3` for *Gon Ruby no Kitsune*, `book001.mp3` when the title has no Latin letters at all — so a player that sorts by name keeps the order.

The audio is the pack's own MP3 where its clips join whole: the reference pack stays 22050 Hz mono 56 kbps through a `--format daisy2` run. Where a clip has to be trimmed, or a chapter has no audio and is spoken, it is written at this tool's own spec, 44.1 kHz mono 128 kbps.

There is no `package.opf`: the DAISY 2.02 pack in this repository has none, and this tool reads a pack without one. The pack this tool writes reads back through `open_pack` and `extract` as the same book — the same titles, the same chapter text, the same marks at the same times — and re-exporting it joins its MP3s without re-encoding them.

### DAISY 3 pack

`--format daisy3` writes the same book in the layout ANSI/NISO Z39.86-2005 describes: the text is a document of its own, and the audio is tied to it.

```
ごんぎつね/
  book.opf          the package: the book's fields, and every file the pack is made of
  book.ncx          the outline a player walks: one entry per chapter
  book.xml          the DTBook: the book's words
  book0000.mp3      the front matter's audio, when the pack has any
  book0000.smil
  book001.mp3       one MP3 and one SMIL per chapter
  book001.smil
  …
```

`book.opf` is the package document. Its `dc-metadata` block carries `Title`, `Creator`, `Publisher`, `Language`, `Source` when the pack has one, `Identifier` and `Format` (`ANSI/NISO Z39.86-2005`); `dtb:narrator` names the voice the pack credits, `dtb:generator` this tool's version. `Identifier` is the pack's own when it has one, `daisy-convertor-<stem>` otherwise, and the package's `unique-identifier` points at it. The manifest lists the outline, the DTBook, and every SMIL and MP3 with its `dtb:duration`; the spine is the DTBook alone.

`book.ncx` is the outline: `docTitle` holds the title and, as `<audio>` clips, the whole of the front matter — a 3.x pack says the front matter once, in the header, rather than as an entry — then `docAuthor`, then one `<navPoint class="h1">` per chapter pointing at `<chapter>.smil#<stem>`. `dtb:totalTime` is the sum of the parts.

`book.xml` is the DTBook, `version="2005-3"`: `<frontmatter>` with `<doctitle>` and `<docauthor>`, then one `<level1>` per chapter — `<h1>`, then one `<p id smilref>` per mark, each anchored to the paragraph of audio that read it.

Each chapter's SMIL is SMIL 2.0: a `<seq dur id>` of `<par>`, each pairing `<text src="book.xml#…">` with the `<audio clipBegin clipEnd>` that was read over it. As in the 2.02 pack, the last clip runs to the end of the chapter's audio, and a chapter whose marks do not add up to that audio is written as one clip with no text.

The part files are named, and the audio is written, exactly as for `daisy2`. The pack reads back through `open_pack` and `extract` as the same book — the same titles, the same chapter text, the same marks at the same times, the same narrator.

### Contract, taken from the reference implementations

`DantSu/Telmi-Sync` (`ConvertFolder.js`, `Stories.js`, `Strings.js`, `FFmpegCommand.js`) and `DantSu/Telmi-story-teller` (`stories_reader.h`):

- A story folder must contain **all six** of `audios/`, `images/`, `metadata.json`, `nodes.json`, `title.mp3`, `title.png`. `readStoryMetadata` deletes a folder missing any of them, and `storyFormatDetector` reports "Invalid story format".
- `metadata.json` needs `title`, `uuid`, `image`, `version`; `age`, `category` and `description` are optional.
- Audio is accepted unconverted only as MP3, 44100 Hz, mono or stereo, 64–192 kbps. Telmi-Sync re-encodes otherwise, but **only on the conversion import paths**: `ConvertFolderTelmi.js`, which handles a pack already in Telmi format, is a plain `copyFileSync` of every file. A Telmi-format pack must arrive with audio already inside the range.
- The player is not that strict: `mp3_reader.h` calls `mpg123_format(handle, 44100, 2, …)`, so mpg123 resamples any source rate. A 22050 Hz mono MP3 plays; it stays at source quality.
- A stage's `image` and `audio` may be `null`. `image` is loaded from `images/`, `audio` from `audios/`.
- An action is a **list** of `{stage}` options; a transition's `index` selects one. With no `index`, the player picks at random.
- A `null`-audio stage with `autoplay: true` advances immediately — Telmi-Sync's own idiom for a skipped stage.

## Cover

ffmpeg crops the cover to `640x480` for `title.png` and every card, and to `512x512` for `cover.png`. The card text is drawn by the converter, not by ffmpeg: Homebrew's ffmpeg has no `drawtext`, so `src/daisy2telmi/images.py` draws the cards and the sentence pictures with the bundled typefaces, and ffmpeg only composites the result. A card's own word and its chapter title are lettered in the story's script — a Chinese card reads `章 4/23`, an Arabic one `الفصل 4/23` — and a word no typeface carries leaves the card its number alone, which the spoken card says as a word.

The GUI looks a cover up by itself as soon as a pack is picked or dropped, and never replaces one already typed. The web page does the same once it has read the pack. Both say **Searching the web for a cover…** with a **Stop** beside it while the lookup runs. The lookup is a thread that cannot be recalled, so stopping it raises the number the answer carries (`gui._cover_job`, `coverJob` in the page) and the answer is dropped when it lands; each lookup writes its picture under its own number, so two lookups run in a row cannot overwrite each other.

Both take a cover from a file or from a link the user pastes, and both search the title and author the user types as they search a pack's own metadata (`covers.Words`, `findCover({ title, author })`). A metadata value that is a producer's filler (`Unknown`) or a folder name running words together (`MaupassantUneVie`) is not searched for: `covers.term` answers the empty string for it. That is why a pack can find nothing while the same book is found as soon as its title is typed.

A pack that ships the print book's cover among its own files needs no lookup at all: `covers.in_pack` (`covers.inPack` in the page) answers the biggest of its `.jpg` `.jpeg` `.png` `.webp` `.gif` `.bmp` `.tif` `.tiff` files whose name says `cover`, `jacket`, `front` or `thumb`, and nothing under 200 bytes counts as a picture at all (`covers.PLACEHOLDER_BYTES`) — a service answers a cover it does not have with a 1x1 GIF, and a pack can carry a spacer of the same order. The rest of the folder is the images a player reads, so the window copies them where the **Browse** button opens, and only a picture named after what it is becomes the cover. A story pack is not one of those: its pictures are its cards, and each part keeps the picture its own card carries, so each card is drawn over its own part's picture, cropped the same way at this machine's size, instead of over the cover (`story_reader._stage_picture` and `_card_pictures`, `telmi_builder.build_story(pictures=)`; `stagePicture` and `cardPictures` with `options.carried` in the page). A cover the user picked outranks every one of them.

The four asks are Open Library's ISBN cover, Google Books' ISBN volume, Apple Books' artwork and the Open Library title search. All four answer without a key and send `Access-Control-Allow-Origin: *`, which is what lets the web page ask them from the user's own browser: no server of ours stands in the middle, and the daily quota a lookup spends is the asking machine's own. Google Books answers 429 once that machine's quota is spent, and the next source is asked. isbndb.com carries French titles the others miss, but its API needs a paid key; DuckDuckGo answers 403 to anything but a browser, so its image search and Google's stay links the user opens. The app hands those links to the desktop's own opener (`xdg-open`, `open`) and only then to `webbrowser`, and writes the link in the log either way.

Both draw one frame at the chosen player's ratio over the cover, moved by dragging it or by the arrow keys, and sized by the wheel or by the **Zoom** − and + buttons; the percentage between the two buttons is what they reached, not a box to type into. The page sizes it with one slider. The frame's place travels with the conversion: `images.crop_view` carries it as a focus point, and the desktop keeps it until the cover, the player or the zoom changes. Both letter the preview as the card will be lettered, so the number line and the title under it are seen on the picture; the desktop draws them even before a cover exists, because the frame is the player's screen whether or not something has been fitted into it yet.

A **Contrast** slider beside the preview moves the cover's shades away from the middle grey before the card's greys are set: the desktop runs it as ffmpeg's `eq=contrast` in the same chain that crops the cover, the web page as the same arithmetic on the canvas. Both sliders run from 0.5 to 1.5; the desktop drawing takes anything it is given between 0.5 and 2.0, which is what `--card-contrast` can ask for.

A **Luminosity** slider beside it lifts the whole cover up or brings it down, before the same greys are set: the desktop writes `eq=brightness=<factor − 1>` into the same chain — ffmpeg adds `brightness × 255` to every grey, so 1.5 lifts 64 to 191 — and the web page adds `(factor − 1) × 255` to every channel, which lands within one grey of the desktop's picture. Both sliders run from 0.5 to 1.5, and the desktop drawing clamps `--card-luminosity` to that range.

**Auto Lunii cover** redraws the cover before any card is drawn, and stands beside the crop tools only while the output is the black-and-white Lunii export: what the models answer is three tones on black, which is that card's own look, and a colour export has nothing for them to redraw. The web page has no counterpart — a browser carries no onnxruntime and no local generation tooling.

The models run in a Python of their own, the way the speech engines do: `src/daisy2telmi/ombres_run.py` is started with an interpreter that has the packages, and the app's own binary carries neither torch nor onnxruntime. `src/daisy2telmi/ombres.py` builds the job — the cropped picture, the target canvas, the tuned values — writes it as JSON, and reads the picture back. Two models are used: `isnet-general-use` cuts the cover's main object out of its background, and `face_paint_512_v2_0` repaints a face found in it; the rest is the converter's own drawing, which flattens the result onto black with a light tone, a mid tone and a shadow. The environment lives under the data folder (`~/.local/share/daisy2telmi/ombres`), the models beside it (`ombres-models`), and each drawn cover under `covers`, where the window reads it back for its preview.

The install is pinned to one tested snapshot so an upstream release cannot move a cover that was already made: six packages at exact versions (`pillow 11.3.0`, `numpy 2.2.6`, `opencv-python-headless 4.12.0.88`, `onnxruntime 1.26.0`, `requests 2.32.5`, `rembg[cpu] 2.0.66`) and both models by revision, byte size and sha256, checked after each download — a model that does not match is refused rather than used. `rembg` asks for a Python below 3.14, so the install looks for one between 3.10 and 3.13 and says so when the machine has none. **Options** holds the install button, greyed out when the tools are already there, the same way the three speech engines are.

The picture the models are given is the one the frame already cut: the window writes the crop at the Lunii's own size and hands that file over, so zooming and cropping always happen first. The **Advanced** popup holds one slider per tuned value, each bounded by that value's own range, and answers on the step it moves by — a `ttk.Scale` stops anywhere along its line, so the number beside it is the value the pipeline is given. **Apply Changes** saves them and redraws the preview from the values as they stand. A story pack that carries its own picture per part gets a tick there, **Redraw every picture the pack carries**: `ombres.restyle` re-runs the same values over each part's picture inside the conversion. A book converted from scratch has none — every card reuses the cover that was just redrawn — so the tick is not shown and `restyle` says so in the log instead of drawing the cover twice.

**Previous cover** and **Next cover** stand beside **Auto Lunii cover** once one has been drawn. The models answer the same picture the same way every time — no seed, no second sample — so a different cover comes from asking the pipeline a different way: `ombres.VARIANTS` holds five sets of values, each standing on the saved ones and moving only `paint_blend`, `keep_ratio`, `contrast_boost`, `shine_at`, `blur` and `gray_value`, each inside its own slider's range. Each answer is kept under its own name under `covers` (`cover-ombres.png`, `cover-ombres2.png` …), so **Next** draws a try once and **Previous** steps back over covers already seen without asking the models again; the line under the buttons reads which try is showing. Every try is drawn from the picture the first try was drawn from, never from a cover these models already drew, and picking another cover in the **Image** box starts a new chain.

## Speech

`auto`, espeak-ng, macOS `say` and Windows speech need nothing installed. The three better voices are packages in a Python rather than programs on the machine, and the binaries carry no torch and no onnxruntime: daisy-convertor runs `src/daisy2telmi/piper_speak.py`, `coqui_speak.py` or `chatterbox_speak.py` with an interpreter that has the package — `pip install piper-tts`, `coqui-tts` or `chatterbox-tts` — and `--tts-python` picks the interpreter when the `python3` on `PATH` is not the one that has it. The app offers that install instead of asking you to type it: on Save, a machine without the package gets one dialog, OK runs the install in the interpreter named on the **Options** page and streams pip's output into the log, Cancel uses the machine's own voice. The engine is picked at the head of the **Chapters cards** column inside the **Audio** card, which asks for the same install as soon as an engine whose package is missing is chosen, and the **Options** page has one install button per engine, greyed out when that engine is already there; the voice, the reference clip and the speed for the cards and for the book's own text are set in the two columns, each beside its own engine. Each engine gets its own environment under the data folder (`~/.local/share/daisy2telmi/<engine>`), because Coqui and Chatterbox want different torch versions, and the cover models get one of their own (`<data folder>/ombres`). An interpreter belonging to one of those environments is never used to build or fill another: the **Options** page keeps the interpreter each install built for display and for lookup, and an install step handed one of them logs it and falls back to the machine's own Python. A Python named by hand is used exactly where it was put.

Piper is the light default. `python3 -m piper.download_voices <voice> --data-dir <data folder>/voices` is what the app runs to get one, and the **Voice to install** box on the **Chapters cards** card lists every voice `rhasspy/piper-voices` has for the language that is not downloaded yet — Turkish has one, and `pt_PT-tugão` is left out because Piper's downloader builds its URL without escaping the name and `urllib` refuses the ã; a Piper voice is a few tens of megabytes. Installing Piper downloads one voice per language — the first on each language's list, the language in use first, so `fr` gets `fr_FR-upmc-medium` — because the package alone carries no weights and `auto` looks for a voice on disk before it looks for the package. A voice that does not arrive is logged and left to the **Voice to install** box; the install still finishes. The voice box lists every Piper voice on the machine, whatever language it was downloaded for, so a voice installed for another language can be picked. Coqui downloads its model into `~/.TTS` the first time it is used.

Cloning takes only the recording: `--tts-clip` is a few seconds of someone speaking, and neither Coqui's `xtts_v2` nor Chatterbox is given the words that recording says. `tts_models/multilingual/multi-dataset/xtts_v2` is the Coqui model that clones, and asking for it without a clip stops the run.

One process speaks the whole batch, because loading the model costs more than saying a chapter number. Coqui and Chatterbox run on the CPU unless `--tts-device` names one, Piper asks onnxruntime for CUDA only when `cuda` is named, and a forced device the interpreter lacks stops the run. Chatterbox is retired upstream: as of August 2026 the repository is an unmaintained MIT archive.

Where `python3 -m venv` cannot bootstrap pip — Debian ships `venv` without `ensurepip` unless `python3-venv` is installed — the app fetches `get-pip.py`; where that cannot be fetched either, it rebuilds the environment with `--system-site-packages` so it can run the machine's own pip, which still installs inside the environment.

On Linux, Coqui and Chatterbox get `torch` and `torchaudio` first, from `https://download.pytorch.org/whl/cpu`: the PyPI wheel of torch brings the CUDA libraries and triton with it, over a gigabyte for a machine that speaks on the CPU, and the engine's own pin is satisfied by the `+cpu` build. pip runs with `--retries 10 --timeout 120` for the same reason. An engine is called installed only when its runtime is in the same interpreter: `torch` for Coqui and Chatterbox, `onnxruntime` for Piper.

The built binaries carry espeak-ng, its shared libraries and its language data, so speech works with nothing installed. Windows builds use the Windows engine.

## GUI

`daisy-convertor` with no arguments opens a Tkinter window: pick or drop a pack, add an optional cover, watch the same log the CLI writes. The output folder is picked on the **Options** page. The conversion runs on a worker thread; each run starts on an empty log and ends with a report repeating its errors. Everything the run wrote is kept in a window of its own, opened by the **Journal** button at the top right of the main window.

**Story language**, beside **Open a pack**, is the language the cards are lettered and spoken in. On **Auto** it is read off the pack: its own text first — the title, each part's title and body, up to 4000 characters, counted against a handful of function words per language, Chinese and Arabic read off their letters instead and a page carrying any Japanese kana left ungessed. A language that wins by fewer than two of those words is not guessed at all, and a part whose text is its own heading is counted once, so a pack whose only text is its outline (`A propos`, `4 ème de couv`) says nothing about its language. Next comes the language the pack declares (`dc:language`), then the machine's own. Picking a language in the box outranks all three, and the card preview, the words drawn on the card and the voice offered for it follow the box.

The journal's first line is the command line that runs the same conversion: the two paths, and only the flags for what the window changed — `--cover` for a picture the user picked, `--find-cover` for one the app looked up (the looked-up picture lives in a temporary folder of its own, so the command asks for the search instead of the file), `--cover-crop`, `--cover-zoom` and `--cover-focus` for the frame, and the card and voice flags for the rest. It is drawn in the muted colour of fine print, and is meant to be typed into a terminal.

How the last run ended is written in two lines at the bottom right of the main window, under the buttons and their wheel, in red when something stopped it. An overwrite is answered there in its own two lines — a file of the same name already exists in the folder, tick the check box if you want to overwrite — in the interface language; the log keeps the folder it clashed with and both ways out of it.

The window draws its own bar along the top: the mark, its name and version, and what the window is for. The whole bar — its card, the mark, the name and the version — is one link to the release page they came from, `https://github.com/berthy456/daisy-convertor/releases/latest`, opened in the machine's own browser; only the bar's own buttons are not, and the cursor over it is the hand everywhere but over them. The desktop's opener is asked first — `xdg-open`, then `gio open`, on Linux, `open` on macOS — and waited for: an opener that starts and then finds no browser configured for it is written in the journal with what it said and with the address, so the link can be typed somewhere else. The same opener takes the cover search buttons. Where the bar stands in for a system bar, the press that starts a link is the press that moves the window, so only a press that never moved counts as a click. It draws no buttons of its own, because the window keeps the system bar and its buttons. Only macOS gets a frameless window: Tk can hide the title bar there and leave the window managed, so the bar draws the hide, enlarge and close controls and moves the window when dragged. Elsewhere Tk's only way to remove the bar is `overrideredirect`, which unmanages the window — no taskbar entry, no resize edges, no minimise, and no window manager left to place, size or repaint it — so Linux and Windows keep the bar they are given. Nothing in the window asks about it: `frameless` in the settings file decides it, and `system_bar_kept` answers true everywhere but macOS.

The settings stand in three collapsible cards — **Audio**, **Display** and **Chapters** — each shut when the window opens, its title line marked **+** and pressing it toggling the card. A card's fields live in its body; the fields it keeps open or shut live in its title band. **Audio** holds a frame of its own, **Advanced**, which opens on two columns side by side — **Chapters cards** beside **Ebook reading** — and **Display** holds two cards, **Cover** and **Display text**. Opening a card measures the window against the screen and makes it as tall as the open cards need, never past the bottom of the screen: no other card is folded away to make room, and what does not fit scrolls instead — the mouse wheel anywhere on the cards, or the bar that appears at their right edge — so every setting is reachable on a small screen. The three cards stand on one scrollable body, and the buttons and the wheel beside them are not part of it: they stay at the bottom of the window however far the cards have been opened. Opening one card never shuts another. The window is still moved by dragging any empty part of it — the space around the fields, the line under the buttons, a card's own padding.

The **Audio** card's title band holds **Chapter card audio**: the combobox listing every phrase a card can say, on **Say the title** — the chapter's own title, in the story's language — with **Test the card** beside it. Beside the combobox stands the line **Play the first** [box] **seconds of the part**, taking decimals, which asks how long a card plays the opening it plays; the whole line is put away for every phrase that plays no extract and for **MP3 playlist**, whose interlude is always spoken. Everything else about the audio is one frame of the card's own, **Advanced**, rather than a window of its own: its own fold button opens two columns, **Chapters cards** beside **Ebook reading**, each as wide as the other. **Chapters cards** starts at the **TTS Engine** combobox asking which engine reads the cards and the **Voice** it reads with, then the reading speed, the expressiveness, the device, the recording a cloning engine reads with, the **Voice to install** combobox with its **Install voice** button, and the **Sample text** a **Try it** button reads aloud. **Ebook reading** starts at its own **TTS Engine**, and holds the same rows below it — the voice, the speed, the expressiveness, the device, the recording and its own **Sample text** — each left on **Same as the cards** until it is changed. The card's title band says in red, with the card shut, when the story's language has no voice on the machine and `auto` or `piper` would have to fall back to the machine's own voice: **No Français voice installed**. An engine chosen by name is used as it was chosen, and a card that says nothing needs no voice, so neither case is reported. Pressing Save asks the same thing before the run starts: OK converts with the machine's own voice, Cancel stops and names **Audio > Advanced**, where a voice is installed. A batch is asked once, before its first job. A row the chosen engine cannot answer for is greyed out rather than removed, and each column follows the engine box at its own head as it changes; the interpreter an engine runs on is written on the **Options** page instead. These columns have no Close button: a box is the answer as it is picked, and the story is written with it. The voice list and the engine's own state are asked on a background thread, so the window keeps moving while a slow machine starts the interpreters it asks with.

The **Display** card's title band holds everything about the picture itself: the preview draws the frame at the chosen player's ratio with a sample card title on it, with the **Zoom** − and + buttons and the **Contrast** and **Luminosity** sliders beside it, the **Author** and **Title** boxes and **Manual search** under them, the **B&W inversion (negative)** box under those — shown only while the plain **Lunii** format is chosen, since a colour screen has nothing to invert, and put away rather than greyed elsewhere — and the crop advice centred under the picture. Its body holds the **Cover** card — the image, a path or a pasted link, with **Choose image...**, **DuckDuckGo** and **Google** on the line under it — and the **Display text** card, which picks what the card is lettered with and where: its combobox holds the number line as a card writes it (**Chapter 1**, **Chapter 1/20**, **1** or **1/20**), and the one under **Next line** holds the chapter's own title or nothing. Beside each of them, under **Position**, a combobox puts that line at one of the nine places a card can be lettered at — three bands down the card (top, centre, bottom) times three across it (left, centre, right). The second box never offers the place the first holds, and is greyed while the card letters no title. The preview carries both lines at their places. The whole card is put away while **MP3 playlist** is the format: that pack carries no picture, no lettered card and no story graph to test.

The **Chapters** card's title band holds **Cut the book at**, which offers only the levels the pack's own outline adds parts to; a level saved from another book falls back to the coarser neighbour. Beside it stand **Autoplay**, letting the story run on when a part's audio ends, and **Pause after each:**, picking where it waits for OK: a sentence, a paragraph, a chapter or never. Without autoplay that combobox is greyed: such a story waits at its chapters, however finely it was cut. Choosing a cut below the chapters ticks autoplay for the book. Its body holds the line saying how many parts each level gives and how long each part runs, the table of the parts themselves, and under it the advice saying what unchecking a part does. The line under the three cards asks in the order the work is done: **Output format**, **Test the story**, **Options**, the overwrite tick, **Save the zip**, and the wheel at its right end, drawn only while the app is working: while a conversion runs, and while a pack is read for its title, its parts and its own cover.

**Options** holds the rest: the interface language, the interpreter an engine is installed into — the **Custom Python path for TTS** box, left empty for the automatic install, with **Get Python** when the machine has none — one install button per engine the app can build, each turned to "*installed*" with the version that Python holds and greyed out when one already has it — the version an install wrote is kept in the settings file as `tts_versions` — and the folders the app works in: the one the first file list opens in — every later one opens in the folder the last list ended in, whether or not something was chosen there — the one stories are written to — those two are the window's working folders: each is the answer as soon as it is typed in or picked out of the list of folders that box held before (most recent first, up to 8, kept as `folder_history`, and each box keeps its own), and the window works on it while this page is still open — **Telmi-Sync folder**, which points the output at Telmi-Sync's own stories folder (`~/.telmi/stories`), and **Flam folder** and **Lunii folder**, the folders a mounted card is seen as on a machine whose own mount folders the app cannot search (`/media/<user>/FLAM` and `/media/<user>/LUNII` on Debian, kept as `flam_mount` and `lunii_mount`). Each is used only when nothing was found by itself, and only when that folder holds its card's own files — a `.mdf`, or a `.md` beside a `.pi`: a folder without them is refused as **No Flam mounted** or **No Lunii mounted** rather than written into. **Story names** says how many story names the machine holds and when they were last read, with **Update the story lists** fetching both again. Closing either window writes `~/.config/daisy2telmi/config.json` (`%APPDATA%\daisy2telmi\config.json` on Windows), which the CLI reads too, so a flag only overrides what is already saved; a settings window's own close button is its **Close** button, and writes the page the same way. That page is taller than a laptop screen, so its window opens no taller than the screen: what does not fit is reached with the bar at its edge or a notch of the mouse wheel, and **Close** is never off-screen. The interface language starts on the one the machine reports: `LC_ALL`, `LC_MESSAGES`, `LANGUAGE` and `LANG` first, then Windows' preferred language, then macOS `AppleLanguages`, then `~/.config/user-dirs.locale` and `/etc/default/locale` for a Linux desktop that starts the app without passing its locale on. Leaving that language in the box is not a choice, so the machine is asked again at the next launch; picking another one is, and it is kept. A saved choice is written with the machine language it was made against (`language_machine`); a file that carries no such record — one written by 1.8.6 or older, where the flag came from a comparison with whatever the run had in its box — is asked from the machine once more.

The **Display text** card ends with **Display the text on screen**: each part gets a picture of its own words, shown while its audio plays. The box is live only for Telmi and Flam, and ticking it moves the cut to sentences.

**Open Story teller** stands under **Open a pack**, on its left edge, carrying the app's own mark rather than one of the file marks. It is drawn whatever the output format is, and greyed while the format is one whose card this window cannot read — a Telmi, a Merlin, an MP3 playlist or a DAISY pack. It opens a window of its own listing every story the mounted card holds — a tick, its name, where it came from, its uuid and its size on the card — with the space the card still has free under it. A Flam names each story by the title its ciphered `info` carries. A story the card's own store sold keeps no title these keys can read, and a Lunii card holds no title for any story, so those lines are named from the two lists the stores answer with: the Lunii store's own catalogue, and the list the Lunii.QT project keeps for stories no store sells. A uuid neither list knows is written **Unknown story**, with its uuid on the line beside it.

The **From** column says which tool wrote the story onto the card, read off the files its folder holds: **This tool** for a Flam folder carrying `script/nodes.lsf` or a Lunii folder carrying the Lunii layout's own files, **Flam store** for a Flam folder holding the store's runtime under `script/` and ciphered on the `bt` the story keeps beside it, **Lunii store** and **Lunii.QT list** for a story in the Lunii layout whose uuid one list or the other carries, and **Unknown** where nothing says. A Flam card holds stories in the Lunii layout too — the Lunii tools write onto it — and its list names them the same way.

Four controls stand under the list:

- **All** ticks every story on the list, and unticks them all when they are already ticked.
- **Save selected** writes each ticked story out. One story is asked for as a file, with the name this tool would give its pack already typed in the box; several are written to a folder picked on the spot. Each is a `.plain.pk`, without the card's own `key` or `bt`. A story the Flam's own store sold is rewritten as a pack of this tool's own, as the **Flam `.plain.pk`** section describes.
- **Backup the Flam** / **Backup the Lunii** asks first — *Back up all N story(ies) on the Flam at once?* — then does the same for every story on the card.
- **Send a story** picks a pack from the disk and writes it onto the card. A pack that does not hold the files this card's stories must have is refused before anything is written, with the line *`<pack>` is not a story for the Flam: convert it first*. Such a pack is a story to convert, so the window then offers it to the **Jobs list**, kept for that same card: the job holds the window's own settings, because what a refused story says about how it should be converted is a guess. A story pack dropped anywhere on the window is sent the same way, and the line *Drop a story pack here to send it onto the card* stands under the buttons.

The window reads the card on its own thread, with the wheel beside its buttons turning while it walks the story folders and names them; the buttons are greyed for the length of that read, and the window answers with its list when it is done. Each save and each send turns the same wheel while it runs and writes a line in the journal for each pack: *Saving Le loup et le renard (3 of 5)*, *Saved Le_loup_et_le_renard.flam.3F2A1B4C.plain.pk*, *Sending <pack> onto the card*, *Sent <name> onto the card*, and at the end *Wrote N story pack(s) to <path>*.

The card is read again each time the window opens and after each save or send, so a story written by another tool shows up without a restart. Reading a card and writing packs out of it run on a thread of their own; the buttons are greyed while the work runs. A card pulled out while the window is open is answered with **No Flam mounted** and an empty list. One window is kept per machine, so switching the format back brings the same window back rather than opening a second one.

The two story lists are fetched on the first start, off the window's thread, and kept as `story_names.json` under the data folder (`~/.local/share/daisy2telmi/story_names.json`), so a card is named offline afterwards; a copy more than three days old is asked for again the next time a card is read. The page keeps the same copy in the browser that reads the card, and asks the two stores itself, so each visitor's own machine makes the request. The store's catalogue is served to a guest: one call asks for a token, the second sends it. Each title is kept in every language the store sells it in, and the list shows the one the interface language reads — `fr_FR` for French, `en_US` then `en_GB` for English — falling back on the store's own title when it has none for that language. **Update the story lists** asks both again and merges the answer into the file; a store that cannot be reached leaves the names it gave before, and a run where neither answered writes nothing, so the next start asks again. The log says what was read: *Read 605 name(s) from the Lunii store and 688 from the community list.*

**Add to jobs** stands beside **Save the zip** and keeps the whole run the window is set up for — the pack, the folder it writes to, the format, the cut level, the cover and its framing, the parts left out, and every card and voice setting — as one line of a list the window can run later. **Jobs list** opens that list in a window of its own: one line per kept job (a tick, the pack, the folder, the format, the cut level), and under it **Select all**, **Delete**, **Edit job**, **Start jobs**, **Save the list** and **Import a list**. The ticked lines are what **Delete** and **Start jobs** act on; **Start jobs** runs them one after the other, each with the settings it was kept with, and a job that fails is said so without stopping the rest. **Save the list** writes it to `jobs.json` in a folder picked on the spot and **Import a list** reads one back, so a list can be kept, handed to another machine, or run from a terminal with `--jobs`. **Edit job** takes the selected line out of the list and sets the window up again as it was when that job was kept, so it can be changed and added back: the run added back goes into the place the edited job held rather than onto the end of the list. A job opened for editing and never added back is gone with the settings it held — the list is a batch to run, not a place a story's settings are kept.

A pack is opened by **Open a pack** or by dropping it on the window. A second pack takes the place of the one the window holds, and with it the cover picked for it, the parts left out of it and the framing chosen for its picture — so a second pack is asked for first (*All changes on the opened pack `<name>` will be lost. Are you sure?*), and choosing the opened pack again is not a second pack. Closing the window drops the same things, and the jobs kept since the list was last saved, so it says what is lost before it closes and answering no keeps the window open. A window holding nothing, or a jobs list a file already holds, is not asked for.

Drag-and-drop needs the optional `tkinterdnd2`; without it the browse buttons work and the window says so. `build_binary.py` passes `--collect-all tkinterdnd2` when it is installed.

## Web page

`web/` is a static converter that runs entirely in the browser, deployed to GitHub Pages from the `web` job. Its name, and the version beside it, link to the release they came from. It shares no code with the Python package, so `tests/web/converter.test.mjs` pins it to the same naming, uuid and outline behaviour, and `tests/test_web_converter.py` runs the browser modules under Node and validates their output with the same validator as the CLI.

Once a pack has been read, the page lists the parts with their lengths, each with a box: untick one to leave it out. The numbers belong to the chosen cut level, so changing level redraws the list; past 400 parts the page only says how many there are. **The chapter cards** is two lines of comboboxes, each answering for one field. **Add text:** holds **Chapter name**, **Chapter**, **Chapter number** and **Total number**, each on **Show** or **Hide**; **Pronounce:** holds **Chapter** and **Total number** on **Say** or **Silent**, and **Card audio** on **Spoken words**, **First seconds of each chapter** or **Silent card**. Under them **Cut the first** N **seconds** takes decimals, and is greyed out with its label whenever the card audio is not the part's own opening. A card that draws no number has no total to draw, so its **Total number** box is greyed with it. For **MP3 playlist**, **DAISY 2.02** and **DAISY 3** the **Add text:** line is put away, because none of them carries a card. The choices are kept in `localStorage` and travel to the drawn card text and to the card audio.

**Display the text on screen** sits under the crop controls, and is greyed out unless the format is Telmi, Flam or Flam (.pk) and the cut is at sentences — the page offers a box that could draw nothing but the card's own picture. The page letters the words with the browser's own font, which falls back to a font for each script, so a pack written in a script the desktop's three typefaces do not carry still gets its captions there.

**MP3 playlist**, **DAISY 2.02** and **DAISY 3** are written on their own: the cover frame, the crop controls and **Test the story** are hidden, because a plain player is handed no pictures at all and there is no story graph to play back.

`web/daisy2.js` writes the DAISY 2.02 pack: `ncc.html` with the book's metadata, its outline and its text, one `.smil` and one `.mp3` per part, under the same part names and the same metadata as `daisy_writer.py`. `web/daisy3.js` writes the DAISY 3 pack from the same parts: `<stem>.opf`, `<stem>.ncx`, `<stem>.xml` and the same per-part `.smil` and `.mp3`. `tests/web/daisy2.test.mjs` and `tests/web/daisy3.test.mjs` read each pack back with `web/daisy.js`. The audio is the pack's own MP3, so a part the pack never recorded cannot be written here: the page says so, and the desktop app speaks their text instead.

`web/flam.js` writes the Flam's `.plain.pk`: `web/lua.js` writes the graph as the Lua table, `web/lif.js` encodes the pictures, `web/mp3map.js` writes each sound's seek table, and the story runtime is fetched from `web/flam_runtime/` once per page and reused for every pack built after it. `tools/make_web_flam_runtime.py` copies that folder from `src/daisy2telmi/flam_runtime`, and `tests/web/flam.test.mjs` compares the two copies file by file, rebuilds the fixture pack and compares every entry byte for byte — except the pictures the page draws on its own canvas, which are compared by name and by the box each is drawn into. The page says in the log how many characters the launcher's fonts do not carry, and which ones it replaced.

`web/voices/<language>/01.mp3` … `50.mp3` are the pre-recorded announcements ("Chapter 4"), `n-01.mp3` … `n-50.mp3` the numbers alone, `of-pre.mp3` the word a language puts before its number, and `of-01.mp3` … `of-50.mp3` the total as one phrase — " of 20", "，共 20 章" — cut out of the language's own `{n} of {total}` pattern, so a language that names the part after the total says it as it speaks, and one that names its part after the number does not say that word twice. `tools/make_web_voices.py` generates them all, from Piper (`--engine piper --python <interpreter with piper-tts>`, which is what the committed set was recorded with), from Coqui, from Chatterbox (`--engine chatterbox --python <interpreter with chatterbox-tts>`) or from espeak-ng, which is the default and needs no download, and levels every clip to the loudness the app levels its cards to. Piper downloads one voice per language into the app's own voice folder first. Chatterbox is the one engine that cannot say a bare number — 0.1.7 loses its place on a one-word phrase and answers "of" with 23 seconds of noise — so with `--engine chatterbox` the bare numbers and `of-pre.mp3` are espeak-ng; Piper, Coqui and espeak-ng say them in their own voice. Each take by a model engine is measured against the time espeak-ng takes on the same words: anything three times longer is recorded again, the shorter take winning, and a phrase that rambles through every take is recorded by espeak-ng instead. The tool prints how many clips it re-took, how many ended up espeak-ng, and the longest clip per language. A browser tab can play speech but cannot capture it into a file, so the clips are committed rather than synthesised during conversion; past chapter 50 the cards stay silent.

The page concatenates MP3 frame data instead of re-encoding. That is safe because the player resamples, but it means no clip trimming and no bitrate normalisation.

`web/emulator.html` plays a pack back before it is printed: drop in the Telmi zip, the STUdio zip, the Lunii `.plain.pk` or the Flam `.plain.pk`, and the page draws the machine, its screen, its speaker's grill and its five keys — the two chapter keys, OK, Play/pause and Back — a key lit only where the pack switched it on, Play/pause wherever the stage has a clip. `web/emulator.js` reads the four archives into one model — a stage, its media, and where OK, home and the chapter keys lead — and walks it the way the firmware does, including the card's run-length bitmaps and the Flam's LIF pictures; `web/emulator-app.js` is the player on top of it. The keyboard follows the machine: arrows for the chapter keys, Enter or Space for OK, Backspace or `h` for Back, `p` for Play/pause. A Telmi story has no wheel, so there the chapter keys answer from the book's own order: `chapters` is its cards in the order they are told and `clips` each card's audio, and a key is dark where that list has no chapter on its side. A chapter with no picture of its own keeps the card it is read from for four seconds, then the screen goes dark until a key; a story built with the sentence pictures shows its words instead.

`src/daisy2telmi/emulator.py` is the same reader for the app. `find_story` returns the newest story in the output folder — a folder holding `nodes.json` or `story.json`, or a zip holding either — `read_story` reads either graph into the same model (a stage, its media, and where OK, home and the chapter keys lead), letting an archive out into a temporary folder so a clip has a path to play from, and `walk` answers where a button leads. A Telmi story's `chapters` and `clips` hold its cards and each card's clip in the order the book tells them, and `chapter_step` answers which chapter is next. `read_story` names the story's `machine` from the size its own `title.png` was drawn at, against `images.SCREENS`: 640x480 for a Telmi, 320x240 for a Lunii, 320x212 for a Flam, and a folder whose picture cannot be measured is read as a Telmi one. `gui.Emulator` draws the machine on one canvas — the shell, the screen, the speaker's grill and the five keys — at whole-pixel zoom, on a screen of the story's own shape blown up to 640 wide (a Telmi as it is, a Lunii or a Flam doubled), so the card a story opens on fills the screen it is shown on; it lights a key only where the stage switched it on, and holds a chapter's card for four seconds before the screen goes dark. Pause steers the clip through `ffplay -ss`: `chapters.open_preview(path, resume)` starts a clip part-way in, which it asks of ffplay even on macOS, where `afplay` would start over. The `.pk` records are read on the web page only: Tk cannot decode the card's BMP.

## Tests

```bash
pip install -e .[dev]
pytest
node --test tests/web/*.test.mjs
```

1726 Python tests, 431 of them in `tests/test_gui.py`, 469 for the browser modules. The integration tests skip themselves if `gon-ruby-mp3.zip` or `ffprobe` is absent. `tests/test_published_pack.py` checks a real published Telmi story against the same validator; it skips unless `TELMI_SAMPLE` points at one. `tests/test_lunii_pk.py` re-encodes the pictures of a real `.plain.pk`; it skips unless `LUNII_SAMPLE` points at one. `tests/test_gui.py` skips where there is no Tk or no display.

## Build a binary

`build_binary.py` produces a `--onefile` executable on macOS and Linux and a `--onedir --windowed` folder on Windows, which `windows.iss` packages as a setup exe. PyInstaller cannot cross-compile, so build on the target OS:

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
python build_binary.py
```

Produces `dist\daisy-convertor-<version>-setup.exe`, that folder packaged by Inno Setup (`dist/daisy-convertor` on macOS and Linux, where the packaging steps name the file the user downloads). Inno Setup has to be installed for it: without it the script builds the folder and says it was not packaged. `lxml.etree` and `lxml._elementpath` are passed as hidden imports; PyInstaller's own lxml hook does the rest.

Windows is `--onedir --windowed --noupx`: a one-file exe unpacks its whole payload, ffmpeg being most of it, into a temporary folder on every start, and a console build opens a terminal the GUI does not use. A windowed build has no terminal even when it is started from one, so `launcher.py` asks the parent's back (`AttachConsole`, then `CONOUT$`) and `-v` writes into it; with no terminal to attach — a double-click — the log goes to the window's log frame instead of a devnull. `--noupx` is passed there because PyInstaller packs with UPX whenever it finds one on the machine, and a packed binary is what Smart App Control and antivirus engines read as a threat — an unsigned build has nothing else to vouch for it. `ffmpeg` and `ffplay` are excluded from UPX on the platforms where it still runs.

The setup unpacks that folder once, into `%LOCALAPPDATA%\daisy2telmi\app`, with no admin rights, a Start Menu entry and an optional desktop shortcut. It offers Python 3.11.9 — the version the project builds with — installed for the current user only, in the folder `tts._installs()` searches, because a package engine is only buildable in a Python the user has; the offer is skipped when one is already installed there. The engines live in `data_dir()`, beside the app folder rather than inside it, so an uninstall leaves the voices and the environments alone.

`assets/icon.svg` is the one drawing; `tools/make_icons.py` redraws `assets/icon.icns` and the `icon.ico` and the icon PNGs in `src/daisy2telmi/assets` from it, and those are committed because no build runner has an SVG rasteriser. `build_binary.py` passes the `.icns` on macOS and the `.ico` on Windows, and unpacks the whole folder next to `gui.py`, which is where the window looks for it; `tools/make_appimage.py` uses `icon.png` for the desktop file. Tk cannot scale a photo image, so the header's 64-pixel mark and the status bar's 16-pixel one are separate files. The window gives itself `icon.png` with `iconphoto`, except on Windows, where it hands the bar the `.ico` with `iconbitmap`: Windows draws that corner of the bar itself, and drew nothing for the 128-pixel photo.

`build_binary.py` locates ffmpeg on the build machine and embeds it with `--add-binary`. On Linux it copies ffmpeg's whole library closure first: PyInstaller follows ffmpeg's own dependencies but leaves `libdrm` and `libwayland` for the distribution, and a machine without them cannot crop a cover. If ffmpeg is missing the script stops rather than shipping something that needs a separate install. `DAISY2TELMI_FFMPEG` overrides the search, and the Windows job points it at a **static** ffmpeg downloaded from `FFmpeg-Builds/FFmpeg-Builds` — the release the API calls latest, its win64 GPL archive: the shared build a package manager installs needs a dozen DLLs beside its exe, and a bundled ffmpeg that cannot load one exits with a Windows loader code (`0xc0000135`) and writes nothing at all. At runtime the converter looks for the bundled copy (`sys._MEIPASS`, then the executable's own folder) before falling back to PATH. Every file in `src/daisy2telmi/assets` — the icons and the three typefaces with their licences — is passed with `--add-data` into `daisy2telmi/assets`: PyInstaller leaves a font it was not told about behind. The typefaces are 496 KB (Arimo), 845 KB (Noto Sans Arabic) and 8.3 MB (Noto Sans SC), and with Pillow they are the bulk of the download.

The Linux and macOS builds also bundle espeak-ng, the libraries it links and its language data: `build_binary.py` copies them to `dist/speech/` and rewrites the macOS load commands to `@loader_path`; at runtime `tts.py` points `ESPEAK_DATA_PATH` at the copied data and, on Linux, `LD_LIBRARY_PATH` at the copied libraries. Without a data folder the script says so and ships without speech — on Debian and Ubuntu that data is a separate package, `espeak-ng-data`, which `espeak-ng` only recommends.

### CI

`.github/workflows/build.yml` builds on push to `main`, each on its own runner, and attaches the artifacts to a GitHub Release on a `v*` tag:

| Artifact | Built on | Notes |
| :--- | :--- | :--- |
| `daisy-convertor-<version>-setup.exe` | `windows-latest` | the folder packaged by `windows.iss` with Inno Setup, which the job installs; a static ffmpeg downloaded by the job and bundled, speech uses the Windows engine. The installed app converts `gon-ruby-mp3.zip`, so a bundled ffmpeg that cannot run fails the build |
| `daisy-convertor_<version>_<arch>.deb` | `ubuntu-latest` | installs to `/usr/local/bin/daisy-convertor`, declares `ffmpeg` as a dependency rather than duplicating it. Written by `tools/make_deb.py` using only the standard library, so it can be produced and checked on any OS without `dpkg` or `fakeroot`. The job removes the `espeak-ng` package before its smoke test so the run has to use the bundled copy |
| `daisy-convertor-<version>-x86_64.AppImage` | `ubuntu-latest` | the same binary, packaged by `tools/make_appimage.py`; `appimagetool` is unpacked with `--appimage-extract` because runners have no FUSE |
| `daisy-convertor-<version>-macos-<arch>.dmg` | `macos-latest` (arm64) and `macos-15-intel` (x86_64) | **unsigned and un-notarised**: Gatekeeper blocks the first run, so open it with right-click → Open or `xattr -d com.apple.quarantine daisy-convertor` |

The release notes are the tag's own message, so the tag has to be annotated: `git tag -a -F notes.md v1.2`. A lightweight tag gives the release the commit's message instead.

## What the test pack contains

`gon-ruby-mp3.zip` — ATDO, *ごんぎつね* (Gon, the Fox), 2009, 86 files. It is **not** a textbook DAISY 2.02 pack, and the parser follows the pack rather than the spec.

| Observation | Consequence |
| :--- | :--- |
| There is **no `package.opf`**. Metadata lives in `ncc.html` as `<meta name="dc:*">`. | `ncc.html` alone is enough to accept a pack. `package.opf` is read only if present. |
| `ncc.html` has 26 outline items: 1 `h1 class="title"`, 6 `h1`, 19 `h2`, plus 6 `span class="page-normal"`. `ncc:depth` is 2. | `h1` opens a chapter, `h2`+ fold into it, `h1 class="title"` is front matter, `page-normal` spans are skipped. |
| 26 SMIL files and 26 MP3s, strictly one MP3 per SMIL. | A chapter's audio is a *set* of whole MP3 files, not one. |
| SMIL and MP3 names do **not** match: `hotl000c.smil` → `hotl0012.mp3`. | Never infer audio from filenames; always follow the `<audio src>` references. |
| Each SMIL tiles its MP3 with `<audio clip-begin clip-end>` ranges running 0 → declared duration. | Clip ranges are honoured, and adjacent clips of the same file are merged into one range. |
| A chapter's own SMIL covers only its heading audio (chapter 一 = 29.8 s). The body is in its `h2` children, each with its own MP3. | A chapter is its own SMIL **plus every descendant SMIL**, concatenated. Ignoring this would drop 95% of the book. |
| All 26 MP3s are 22050 Hz, mono, 56 kbps. | Re-encode is mandatory to reach Telmi's 44100 Hz / 64–192 kbps CBR. |
| `er_book_info.xml` lists a duration per SMIL; total 1376.645 s, matching `ncc:totalTime 00:22:56`. | Used as the independent check that no audio was dropped. |

| Scene | Chapter | SMILs merged | Source MP3s |
| :--- | :--- | ---: | ---: |
| s0 | 一 | 9 | hotl0035, hotl000B, hotl0007, hotl0008, hotl0009, hotl000a, hotl0037, hotl0038, hotl0010 |
| s1 | 二 | 5 | hotl0012, hotl0013, hotl0039, hotl0017, hotl0018 |
| s2 | 三 | 4 | hotl001a, hotl006B, hotl001e, hotl006C |
| s3 | 四 | 3 | hotl006D, hotl006E, hotl006F |
| s4 | 五 | 2 | hotl002a, hotl0070 |
| s5 | 六 | 2 | hotl0071, hotl0072 |
| title.mp3 | front matter | 1 | hotl0002 |

All 26 source MP3s are consumed; none are dropped.

## Assumptions

1. The shallowest heading level in the outline is the chapter level. In this pack that is `h1`; a pack that starts at `h2` splits on `h2`.
2. `class="title"` on a heading means front matter, not a chapter. Its audio becomes `title.mp3`.
3. `span class="page-normal"` / `page-front` / `page-special` are page anchors, not outline items.
4. SMIL document order is playback order.
5. `clip-begin` / `clip-end` are authoritative over the file's real length.
6. The final chapter's `ok` is `null`. The published sample pack does this; Telmi-Sync's own audio-list importer instead wraps around to the first chapter. Null is chosen so the story ends.
7. Stage keys are `m0..mN` (cards) and `s0..sN` (chapters), matching Telmi-Sync's audio-list importer.
8. `uuid` is `uuid5` seeded from `dc:identifier`, so re-converting the same pack gives the same story id. Telmi-Sync generates its own ids as `<prefix>-<hex timestamp>`; any slug-safe value under 36 characters is accepted.
9. Whole MP3 clips at one rate are joined frame by frame, with no re-encode. Anything trimmed, and anything that is not MP3 or is a mix of codecs, is written at 44100 Hz, mono, CBR 128 kbps. Each pack then applies its own rule on top — see *The audio each player accepts*.
10. `age` is 0 and `category` is empty: DAISY 2.02 carries no audience-age field, and both feed the folder name.
11. Every top-level outline entry with audio becomes a chapter, including entries such as *Table des matières* or *Fin du livre*. Nothing is dropped on a title guess.

## What was verified

Against `gon-ruby-mp3.zip`:

- 6 chapters, one per `h1` outline entry.
- Each chapter's rendered duration matches the sum of its SMIL durations from `er_book_info.xml` to under 1 ms. Chapters + `title.mp3` = 1376.645 s, exactly `ncc:totalTime`.
- All 7 output MP3s are 44100 Hz, mono, 128 kbps — inside Telmi's accepted range.
- The generated folder passes `validate_story_dir`, which encodes Telmi-Sync's import checks.

Against a second, structurally different pack (a French audiobook with 23 top-level entries, not shipped in this repo): 23 chapters, folder `_00_Wesh la fee_292b74ca-…`, also passing `validate_story_dir`.

Against three other books (third-party packs, not shipped in this repo):

- `Are_you_ready_z3986.zip`, a DAISY 3 (Z39.86-2005) pack: `*.opf` + `*.ncx` + per-chapter SMIL, no `ncc.html`, capitalised `dc:` metadata. 9 chapters totalling 3027 s, 33 parts at paragraph level, 569 at sentence level; the folder passes `validate_story_dir`. Its SMIL trims with camelCase `clipBegin`/`clipEnd`; reading only 2.02's `clip-begin` leaves every clip untrimmed, so a part that plays part of a file gets the whole file.
- `WIPO-Treaty-D202Fileset`, a text-only DAISY 2.02 pack: 22 parts, no audio anywhere. espeak-ng spoke 1280 s of scenes plus a spoken title; the folder passes `validate_story_dir`.
- `valentin-hauy.epub`: 9 chapters, 28 paragraphs, 751 sentences. Spoken: 6716 s over 9 scenes plus a spoken title, passing `validate_story_dir`.

Against a real published Telmi story (`_00_La reine des pirates_fffffd-19d14f92f57`, not shipped in this repo):

- `validate_story_dir` reports no problems for it, so the validator matches a pack the player accepts.
- `story_dir_name` reproduces its folder name exactly.
- `story_dir_name` was diffed against Telmi-Sync's real `generateDirNameStory` running in Node over six inputs, including accented, non-Latin, over-long and punctuation-heavy titles: byte-identical.

Against a real published Lunii pack (`Les Aventures Intergalacbriques.72275E37.plain.pk`, not shipped in this repo):

- `validate_plain_pk` reports no problems for it, so the checks it encodes match a pack the device takes.
- Our `ni` is byte-identical to the one Lunii.QT's own writer builds from the STUdio archive of the same story, except the byte after the counts: published packs leave it at zero, Lunii.QT writes one, and nothing reads it back.
- Each of its 15 bitmaps re-encodes through our RLE4 writer to the same palette levels, pixel for pixel.
- The `.plain.pk` written for `gon-ruby-mp3.zip` passes the same checks, and the browser converter's `ni`, `li.plain`, `ri.plain` and `si.plain` for that pack are byte-identical to the CLI's.

The browser converter (`web/`), run under Node against both packs:

- Same folder names as the CLI: `_00_ _fe3ea2d2-…` and `_00_Wesh la fee_292b74ca-…`.
- `storyUuid` reproduces the CLI's uuid5 exactly, so both produce the same story id for the same pack.
- Its output passes `validate_story_dir` and `validate_story_zip`, the same checks the CLI output is held to.
- Concatenated audio decodes as MP3 at the source rate; the 6 chapters total 1372.4 s against the CLI's 1369.4 s. The 3 s difference is encoder padding left at the end of each source file, which the CLI trims.
- Conversion time: 0.5 s for the 22-minute Japanese pack, 2.7 s for the 2 h 18 French one.
- Driven in headless Chrome against `gon-ruby-mp3.zip`: the zip picker and the folder picker each produce a downloadable zip that passes `validate_story_zip` and `validate_story_dir`, with no page errors. The download link is hidden until a story exists, and feeding a converted story back to the page reports that it is already a Telmi story.
- Under Node it reads the same three inputs the app does: a DAISY 3 pack's `*.opf`/`*.ncx` and its camelCase clip points, a text-only pack's parts and their words, an EPUB's outline anchors. It trims clips at MP3 frame boundaries, as the CLI does.
- `tests/web/card.test.mjs` writes a Flam pack and a Lunii pack onto a card held in memory, asking the same questions `tests/test_flam_device.py` and `tests/test_lunii_device.py` ask, and the bytes land the same: the `.mdf` keys, the 32-byte `key`, the ciphered heads, the `bt` cut from the ciphered `ri`, the uuid joining `etc/library/list` and `.pi`, and the dropped `usr/0/library.cache`. `tests/web/aes.test.mjs` and `tests/web/tea.test.mjs` hold `web/aes.js` and `web/tea.js` to the same vectors the Python ciphers are held to.

Builds:

- A `--onefile` PyInstaller build runs the whole conversion end to end with lxml bundled, and again with `PATH=/usr/bin:/bin` using the ffmpeg embedded in the bundle. That stripped-`PATH` run also spoke 6 French chapter cards through the bundled espeak-ng, whose load commands point at `@loader_path` and whose data comes from the copied `espeak-ng-data`.
- GitHub Actions builds and smoke-tests the Windows `.exe` on a Windows runner — the job runs the setup silently and converts the pack with the app it installed — the `.deb` on Ubuntu and the `.dmg` on macOS.
- The Ubuntu job also converts `gon-ruby-mp3.zip` at sentence level with `--captions` and checks a sentence picture came out, which is how a build that dropped the bundled font gets caught.

## Known limitations

- **DAISY 3 has been read from one book.** `*.opf` + `*.ncx` + per-chapter SMIL is parsed, and verified on a single published 3.x pack; other 3.x dialects are unproven. The 3.x pack this tool writes has been read back by its own reader, never by a DAISY player.
- **A pack with no recorded audio is only spoken on the desktop.** The web page makes no speech of its own, so it refuses such a pack rather than build a silent story.
- **TTS speaks the cards and any part that has no audio of its own.** The engine the binaries carry is espeak-ng, which is robotic; Piper, Coqui and Chatterbox are packages the app can install for you but does not ship, and `--tts command` is the way to put any other model behind it.
- **The bundled ffmpeg is the build machine's binary**, unmodified and unsigned.
- **No cover art comes from the pack.** DAISY 2.02 audio packs carry no usable cover. A lookup needs the network, and a pack with no ISBN and no searchable title has nothing to ask with.
- **The drawn card label is uppercase.** `src/daisy2telmi/images.py` letters it with Arimo for the eight Latin-script languages plus accented letters, with Noto Sans Arabic for Arabic and with Noto Sans SC for Chinese and Japanese; a word in a script none of the three carries leaves the card its bare number.
- **A sentence picture needs letters one of the three typefaces has.** They add lower case and accents, and cover Greek and Cyrillic too; a sentence in a script none of them carries — Hangul or Hebrew, for instance — gets no picture, only its audio. A sentence left with nothing but punctuation by that filter gets no picture either.
- **A Merlin title longer than 66 bytes is shortened.** A DAISY or epub heading runs past the card's title field — an article name or a full subtitle does it on its own — and the words past it are dropped with an ellipsis, as the card's own screen would show them.
- **A non-Latin title names the folder after the pack.** `stringNormalizeFileName` keeps only `a-zA-Z0-9-.`, so *ごんぎつね* normalizes to nothing; the converter then names the folder after the folder the pack lives in, or after the archive when its files are spread over the archive instead of one folder, and `story` when that normalizes to nothing too. Telmi-Sync's own naming would leave `_00_ _<uuid>`; `metadata.json` keeps the real title either way.
- **Chapter granularity is fixed.** A pack with a single flat heading level becomes one chapter; there is no option to split on `h2`.
- **A picture a converter drew is read back at the size it was drawn at.** A Flam or Lunii pack keeps each part's picture in `img/` as `sK.lif`, already cut to that machine's screen, with the lettered card `mK.lif` beside it; the reader hands the part its `sK.lif` and counts `mK.lif` as a card, so a story moved off a Flam keeps its illustrations. A ground drawn at 320x212 is enlarged to a 640x480 Telmi screen. A part that shows the card it was read from — it had no picture of its own — comes back with none.
- **No resume or bookmarking.** Telmi has no position concept in this format, so a listener restarts at chapter 1.
- **The web page does not re-encode.** It joins MP3 frame data, so audio keeps the source sample rate and bitrate, and each source file's encoder padding survives (about 0.1 s per file). The player resamples, so it plays. Use the CLI when the audio has to meet the 44100 Hz / 64–192 kbps range exactly.
- **The web page needs a recent browser.** It relies on `DecompressionStream`/`CompressionStream` (Chrome 80+, Firefox 113+, Safari 16.4+) and `crypto.subtle`, which requires a secure context — `https://` or `localhost`.
- **Writing onto a card from the page needs a browser built on Chromium: Chrome, Edge, Chromium, Brave, Vivaldi, Opera.** They are the browsers with the File System Access API, so **Send to the Lunii**, **Send to the Flam** and **Send to the Merlin** stand in the archive list everywhere but only there do they reach the card; elsewhere the page says so and hands over the `.plain.pk` — the `-merlin.zip` for a Merlin — instead. Two things the window does that the API cannot: it reports no disk usage, so a Lunii story too big for the card is refused by the card rather than by the page; and it has no rename, so the story folder is built in place under its final name instead of under `.partiel-…` and moved in at the end, and a Merlin's `playlist.bin` is replaced in place behind a `playlist.bin.bak` copy of the menu it held instead of under `.new` — a run that raises removes what it staged, and one the browser itself stops leaves it: until the next run of the same uuid for a Lunii or a Flam folder, and until `playlist.bin.bak` is removed for a Merlin.

## Next

DAISY import in Telmi-Sync.

## Licence

GPL-3.0-or-later, see `LICENSE`. Copyright 2026 berthy456 and qwen-flash-next.
