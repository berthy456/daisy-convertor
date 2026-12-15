# Work to resume

State as of 2026-12-15. Version 1.8.8, tagged and pushed on the user's word. `v1.8.7` was tagged from `121ac2d` on 2026-12-12 and never published — 67 commits landed after it — so the release is 1.8.8.

## Where things stand

| | |
| :--- | :--- |
| Version | `1.8.8` in `src/daisy2telmi/__init__.py:3`, `pyproject.toml:3` and `web/index.html:21` — `tests/test_version.py` keeps the three in step |
| Tags | `v.0` … `v1.7`, `v1.8.1`, `v1.8.2`, `v1.8.3`, `v1.8.4`, `v1.8.5`, `v1.8.6`, `v1.8.7`, `v1.8.8` on the remote. `v1.8` was deleted, tag and release |
| Releases | one per tag above, 5 assets each (`v1.6` has 6). `v1.8.6` published 2026-12-09T09:42:34Z from `0504e68`: the dmg pair, the setup exe, the AppImage and the deb. `v1.8.8` published 2026-12-15T07:02:22Z from `e5a641b` (the tag was moved twice: `520fa64` → `74d487c` → `e5a641b`, notes rewritten each time): the dmg pair, the setup exe, the AppImage and the deb. `v1.8.7` (from `121ac2d`) is tagged and has **no assets**: `release` was skipped on every run of it |
| Python tests | 1360 pass + 3 skip without the GUI file on this Mac (377 s); the GUI file in `gate` on Xvfb `:99`: 440 pass + 2 skip (225 s) |
| Browser tests | 509: 508 pass, 1 skip |
| CI | `v1.8.7` (runs 48913879015 `main` and 48913881252 `v1.8.7`, both on `121ac2d`) and the first `v1.8.8` (49438059295 `main` and 49438111243 `v1.8.8`, both on `c6c567f`) all ended the same way: `test`, `windows-exe`, `linux-deb`, `appimage` and `macos-dmg (macos-latest, arm64)` succeeded, `macos-dmg (macos-15-intel, x86_64)` was cancelled inside **Install** at its 45-minute limit, and `release` was skipped — so `v1.8.7` and the first `v1.8.8` published nothing. The Intel leg's log names the cause: `brew list --formula ffmpeg` answers `No such keg: /usr/local/Cellar/ffmpeg` (ffmpeg is on neither macOS image), and brew answers `You are using macOS on Intel x86_64. We do not provide support for this platform. … Homebrew no longer builds bottles for this configuration. ==> 18 homebrew/core formulae that would build from source`. It then compiles ffmpeg's chain: pkgconf 1 min 11 s, openssl@4 10 min, readline 1 min 3 s, sqlite 1 min 10 s, xz 1 min 56 s, cmake — `./bootstrap` 11 min then `make`, still running at the cut. The same step poured `.sonoma` bottles in 43 s on run 48670671331 (2026-12-10, image 20260824.0482.1); the image is 20261207.0896.2 now. `5966434` stopped brew from upgrading what is installed; `74d487c` gives the Intel leg 240 minutes instead of 45, and `v1.8.8` was moved onto it (`520fa64` → `9f2f905`, tag and release notes rewritten) so its run 49453921618 is the one that has to publish the five assets. Homebrew's own advice for this platform is MacPorts; conda-forge still ships osx-64 `ffmpeg` 9.1.0 binaries and `espeak-ng` is not on conda-forge under that name — untried, because a conda ffmpeg would have to be proven inside a frozen binary on a real Intel Mac. `build_binary.py` makes the split clear: a missing ffmpeg stops the build (`main()` returns 1), a missing espeak-ng only warns `speech will not be bundled` — so the Intel leg's brew sweep is really about ffmpeg. The second `v1.8.8` run 49453921618 answered a different way: `test`, `linux-deb`, `appimage` and `macos-dmg (macos-latest, arm64)` succeeded and `windows-exe` failed its step **Check the window on Windows Tk** (03:27:16Z → 03:28:15Z) with `4 passed, 435 deselected, 2 errors` — `RuntimeError: Unable to load tkdnd library.` on `test_the_bar_mark_is_the_app_icon` and a bare `_tkinter.TclError` on the `pick-book-18.png` `PhotoImage` of `test_the_advanced_frame_folds_inside_the_audio_card` — while the `main` run 49453744802 on the same commit passed those same four tests. `1f256b1` answers it. Both Intel legs then finished, still inside **Install**: 49453744802 ran 03:23:59Z → 04:39:20Z (75 min) and 49453921618 03:28:59Z → 04:34:27Z (65 min), and their logs name the real cause. ffmpeg 9.1 built — openssl@4 5 min, cmake 4.5.1 17 min, python@3.15 9 min, x265 4.3 10 min, ffmpeg 6 min, bottles poured for meson, nasm and x264, dav1d 1.5.4 → 1.5.5 and svt-av1 4.3.0 installed — and then `brew install` exited 1 on `The brew link step did not complete successfully` / `Could not symlink bin/idle3.15` / `Target /usr/local/bin/idle3.15 already exists`: python@3.15 is one of ffmpeg's own dependencies and the image already links that name. `set -e` ended the step before `espeak-ng` was asked for. `f5a7b93` tolerates brew's exit code and checks `command -v ffmpeg`; `d64dea7` makes `espeak-ng` a `::warning::` instead, since `build_binary.py` only warns without it. Run 49461778565 on `1f256b1` then failed the `test` job on the new fallback test — `_tkinter.TclError: no display name and no $DISPLAY environment variable`, `1 failed, 1362 passed, 442 skipped` — because it asked Tk for a window on a headless runner; `7a2d4a1` skips there after asserting the fallback still cleared `DND_FILES`/`TkinterDnD`, proven both ways in the gate container (`1 passed` on `DISPLAY=:99`, `1 skipped` with `DISPLAY` unset). On `e5a641b` both runs are green end to end — 49471058123 (`main`, 05:26:54Z → 06:49:17Z, `web` republished the page) and 49471295160 (`v1.8.8`, 05:28:44Z → 07:02:25Z, `release` success) — so `v1.8.8` carries its five assets. The Intel leg's **Install** took 85 minutes there (05:34:56Z → 06:59:53Z) against 65 on the previous pair — cmake 23 min, x265 16 min, ffmpeg 9 min — the `Could not symlink bin/idle3.15` error happened again at 06:21:26Z and was tolerated, and the build then bundled `ffmpeg` from `/usr/local/bin/ffmpeg` and `espeak-ng` with its data and 2 libraries, so the Intel dmg carries the speech fallback. That leg's whole job ran 87 minutes against its 240-minute budget |
| GitHub issues | none open in `daisy-convertor`. The task numbers below are ours, not issue numbers |

## 1. The Windows cover step fails: one bug, one line (task #405)

Fixed in `f164722`, the one line this section proposes. `windows-exe` step 15 "Smoke test the Lunii cover models" passes in run 47507982535, and `release` published 1.8.4. The same leak in `_bootstrap_pip` is shut in the same commit, with a test each.

### What the build job says

`windows-exe` step 15 "Smoke test the Lunii cover models" ran 12:30:43Z → 12:32:21Z (1 min 38 s), so the 20-minute job limit is not the problem. Everything before it passed, including the install the step asks of the installed exe:

```
INFO: making a Lunii cover environment in C:\Users\runneradmin\AppData\Local\daisy2telmi\ombres
INFO: Successfully installed ... numpy-2.2.6 onnxruntime-1.26.0 opencv-python-headless-4.12.0.88 pillow-11.3.0 rembg-2.0.66 ...
INFO: downloading isnet-general-use.onnx
INFO: downloading face_paint_512_v2_0.onnx
INFO: cover: -I C:\Users\runneradmin\AppData\Local\daisy2telmi\app\_internal\ombres_run.py C:\Users\RUNNER~1\AppData\Local\Temp\ombres-smqh4d3w.json
INFO: cover: redrawing 1/1: cropped.png
ERROR: PermissionError: [WinError 32] The process cannot access the file because it is being used by another process: 'C:\\Users\\RUNNER~1\\AppData\\Local\\Temp\\ombres-smqh4d3w.json'
ERROR: a file of the same name already exists: C:\smoke\cover\_00_gon-ruby-mp3_... holds an unfinished story. Overwrite it to write the story again
```

The install half of #405 is therefore proven on Windows: the frozen exe finds the Python the setup left in the user's folder, builds the venv, pins the six packages and downloads both models. The helper script is found and bundled. The cover is drawn. Only the cleanup dies.

### Why it fails

`ombres.make_covers` writes its job file with `tempfile.mkstemp` (`src/daisy2telmi/ombres.py:313`) and throws the descriptor away into `_`:

```python
_, name = tempfile.mkstemp(prefix="ombres-", suffix=".json")
```

`mkstemp` leaves that descriptor open for the life of the process. The `finally` at `ombres.py:319` then calls `job_path.unlink()`, and Windows refuses to remove a file its own process still holds open — `WinError 32`. Linux and macOS allow unlinking an open file, which is why the same code runs on macOS and on the Debian box and has never said anything here.

The second ERROR line is not a second bug: `_unfinished()` (`cli.py:626`) is the CLI's usual way of naming what a failed run left in the output folder.

### The fix

```python
fd, name = tempfile.mkstemp(prefix="ombres-", suffix=".json")
os.close(fd)
```

Nothing else in the cover path needs to change. `os` is already imported in `ombres.py`.

### What it means for the published binaries

`ombres.make_cover` is the one entry point for every cover: the GUI's **Auto Lunii cover** button, its **Advanced** popup's **Apply Changes**, the scenes button, and `--ai-cover`. All of them go through `make_covers`, so **every AI cover in the published Windows binaries fails the same way** — the models draw the cover, then the run ends in an error report. 1.8.1, 1.8.2 and 1.8.3 all carry it.

### Then 1.8.4

Done. The two-line fix is `f164722`, `windows-exe` is green in run 47507982535, `1.8.4` was bumped in the three places and `v1.8.4` tagged and published. No `beta/beta14` copy was made: `beta/` holds builds that are not a release (see `beta/README.md`), and 1.8.4 and 1.8.5 are releases the user downloads from the release page.

### Still open inside #405

- The **Advanced** popup has never been opened on real Windows Tk. `ttk.Scale` has no `resolution` option — it used to raise `TclError: unknown option "-resolution"` — and `CoverAdvanced._snapped()` snaps onto the step instead. The Windows probe now runs `-k "bar_mark or app_icon or advanced or slider"`: six tests, 1.0 s in `gate`, of which the bar one is the only skip there. The next run says what Windows answers.
- On the Debian box: `--install-cover` exits 0 in 1.9 s and names `~/.local/share/daisy2telmi/ombres/bin/python`; `--format lunii --ai-cover` and `--cover-scenes` both ran there. An unexplained `covers/cropped.png` (296 930 B, 12:38) sits in the covers folder — not investigated.

## 2. The inventory: what it is, where it travels, what proves it

### The model

The inventory is the Telmi story's list of items the player collects, and the operations each stage performs on them. It is not a DAISY thing: only a story pack read back in has one.

| Name | Where |
| :--- | :--- |
| `Item(name, initial_number, max_number, display, image)` | `extractor.py:48` |
| `Operation` — one stage's change to one item | `extractor.py:65` |
| `Chapter.items` and `Chapter.inventory_reset` | `extractor.py:99-102` |
| `Book.inventory` | `extractor.py:126` |

### The path through the code

- Read in: `story_reader.py:372 _inventory` reads a Telmi `nodes.json` (`initialNumber` / `maxNumber`, icons under `images/`) at `:501`, and a Lunii or Flam story graph (`init` / `max`, icons under `img/`) at `:597`; the per-stage operations and `inventoryReset` come from `_stage_ops` at `:346-472`.
- Written out for Telmi: `telmi_builder.py:847` hands `book.inventory` to `build_nodes`, which writes `nodes["inventory"]` (`:466`), each stage's `items` and `inventoryReset` (`:457`), and copies each icon as `i0.png`, `i1.png` … through `_write_inventory_images` (`:356`). The count and how many carry a picture are logged at `:858-862`.
- Written out for the Flam: `flam_pk.py:710-741` reads the list into the pack's `nodes.json`, `:341` validates each operation, `:682-687` writes the stage operations and the reset, and `:414` draws each icon inside the launcher's 128×128 `img/*.lif` box, never enlarged.
- Web mirror: `web/story.js:520` (Telmi) and `:591` (Lunii/Flam graph) read it, `:645` carries it into the book; `web/convert.js:300-321` writes it and logs a `prog_inventory` step; `web/telmi.js:163` writes `nodes.inventory`; `web/flam.js:536-564` reads the Flam list.

### The tests that cover it

| Test | What it pins |
| :--- | :--- |
| `tests/test_story_reader.py:302` | a read-back story keeps its items, their numbers, its icon file and the stage's reset |
| `tests/test_story_reader.py:322` | a story with no inventory carries none, and no part carries operations |
| `tests/test_telmi_builder.py:246` | a story with no inventory says nothing about one — no `inventory` key, no `items`, no `inventoryReset` |
| `tests/test_telmi_builder.py:252` | the list, its icons and its operations are written out |
| `tests/test_telmi_builder.py:269` | a whole conversion keeps the list and renames the icons `i0.png`, `i1.png` |
| `tests/test_flam_pk.py:404` | the inventory crosses into the `.plain.pk` with its `.lif` icon |
| `tests/test_flam_pk.py:423` | an `inventory` that is not a list is refused |
| `tests/test_flam_pk.py:431` | an inventory operation that is not one is refused |
| `tests/test_flam_pk.py:569` | the inventory reads back out of the Flam pack, icon and reset included |
| `tests/test_flam_pk.py:631` | the install onto a card writes the graph whole and the item's picture unciphered, and the story joins the card's list |
| `tests/test_integration.py:799` | a story pack that carries an inventory, run through `main(... --format flam-pk)`, writes a `.plain.pk` that reads back with the item, its icon, its operation and its reset |
| `tests/test_lunii.py:79` | the Lunii export carries no inventory, and says how many items and stages it dropped |
| `tests/test_lua_table.py:108` | an inventory survives the Lua table the Flam launcher returns |
| `tests/web/converter.test.mjs:521` | web: no inventory, nothing said about one |
| `tests/web/converter.test.mjs:533` | web: the inventory reads back with its parts |
| `tests/web/converter.test.mjs:562` | web: the inventory and its icons are written back |
| `tests/web/plain.test.mjs:100` | web: the Flam pack's inventory comes back with `img/item.lif` |
| `tests/web/flam.test.mjs:91` | web: the item reached the story graph |
| `tests/web/flam.test.mjs:117` | web: the inventory icon fits the 128×128 box (drawn 128×85) |

### What is not covered

- **No GUI test names the inventory**: `grep inventory tests/test_gui.py` is empty. It cannot: the window hands the pack path to `cli.convert` and nothing else, and every GUI test that runs a "conversion" replaces `gui.convert` (25 of them) or `app._convert` — the GUI suite runs in `gate`, which has no ffmpeg. What the window proves is only that its flags reach the converter.
- **No CLI test file exists at all** (`tests/test_cli.py` is absent). The command line is exercised through `tests/test_integration.py`, which now covers the inventory end to end: a story pack carrying one, `main(... --format flam-pk)`, and the written `.plain.pk` read back.
- **Only the Flam install is proven to carry it**: `tests/test_flam_pk.py:631` writes a real `.plain.pk` onto a fake card and checks the ciphered graph and the item's unciphered picture both arrive, with the story listed. The Lunii card has no inventory to carry, and the Merlin export is a playlist of sound with no story graph at all.
- **The other writers carry no inventory** — `lunii_pk.py`, `playlist.py`, `merlin.py` and `daisy_writer.py` hold zero hits. Those machines have no inventory concept, so this is a decision to keep, not a gap to fill. `src/daisy2telmi/lunii.py:92` now says out loud how many items and stages the Lunii export dropped, instead of letting them vanish between the two formats.

## 3. Running the suites

```
cd ~/daisy
.venv/bin/python -m pytest tests -q -p no:cacheprovider --ignore=tests/test_gui.py
.venv/bin/python tools/make_web_fonts.py     # once after a fresh clone: writes web/fonts/
node --test tests/web/*.test.mjs

docker start gate
docker exec gate bash -lc "rm -f /tmp/.X99-lock /tmp/.X11-unix/X99"
docker exec -d gate bash -lc "Xvfb :99 -screen 0 1440x1000x24 >/dev/null 2>&1"
docker exec -w /repo -e PYTHONPATH=/repo/src:/repo/tests -e DISPLAY=:99 gate python3 -m pytest tests -q -p no:cacheprovider
```

- The CLI is `.venv/bin/python -m daisy2telmi.cli <input> <output> --format telmi`; `.venv/bin/daisy-convertor` is not created by the local install, and the output folder is a positional, not a flag.
- The `gate` container's Xvfb is often a defunct process; a stale `/tmp/.X99-lock` then makes its `pgrep Xvfb` guard skip starting a server and every GUI test skips. Clear both files first.
- `gate`'s PID 1 is `sleep 7200`: the container stops two hours after it starts, and `docker exec` on a stopped container answers "is not running" — that is a container to restart, not a test failure.
- The 11 Python skips in `gate` are never skipped code. 8 are a sample or a tool that is not on the machine: 3 in `tests/test_published_pack.py:21`, `:26`, `:34` (`_00_La reine des pirates_fffffd-19d14f92f57`, gitignored and deleted from disk), 2 in `tests/test_lunii_pk.py:177`, `:182` (a published Lunii pack that is not here), 3 in `tests/test_web_converter.py:44`, `:80`, `:122` (`gate` has no node). 3 are the GUI file's own conditions: `tests/test_gui.py:110` (only Windows draws the bar the mark goes in), `:381` (no window manager answers a window being put away — Xvfb is not one), `:1626` (`tkinterdnd2` is not installed). The 3 Python skips on this Mac are the 3 published-sample ones, and only those: `node` and the published Lunii pack are here, and `tests/test_gui.py` is left out of that run. The 1 browser skip is in the same family.
- Timings worth knowing: the whole Python suite in `gate` 440 s, the same suite without `tests/test_gui.py` 286 s on this Mac, browser ≈ 16 s. `tests/test_ombres.py` alone is 16 tests in ≈ 1 s, so it is cheap to run on its own while iterating.

## 4. How the work is done

### The loop for every task

1. Read the code that owns the behaviour before changing it — the writer, the reader and the web mirror, because a format change is three places.
2. Write the test first when the task is a corrective: the test states the behaviour that used to break, in the file that owns that format (`test_flam_pk.py` for the Flam pack, `test_story_reader.py` for a read-back, `test_gui.py` for the window, `tests/web/*.test.mjs` for the page).
3. Run the affected suite first, then all three suites, then the GUI suite in `gate` when any `gui.py` line moved.
4. Prove it on the machine the bug was reported on — the Debian box over SSH, or a CI build job for Windows. A green local suite is not proof for a frozen binary.
5. Commit with `Co-Authored-By: qwen-flash-next` (no email), push only once the fix is proven.
6. Copy a build the user is asked to test into `beta/betaN`, numbered up, never overwritten.

### What each suite is for

| Suite | Proves |
| :--- | :--- |
| `tests/test_*` (non-GUI) | the formats: readers, writers, the card installs, the CLI's words and exit codes, the settings file, i18n, the version |
| `tests/test_gui.py` (in `gate`) | the window: cards, comboboxes, sliders, the report lines, the buttons' text, resize behaviour. It drives real Tk on Xvfb, so a `TclError` shows up here and nowhere else |
| `tests/web/*.test.mjs` | the browser build of the same formats, run under `node --test` against the same fixtures |
| `tests/test_integration.py` | a whole pack through to a written archive, read back with `tests/nodes_validator.py` and `tests/lunii_validator.py` |

`tests/nodes_validator.py` checks a generated story against the rules Telmi-Sync and the story teller enforce, read off their sources rather than guessed. `tests/lunii_validator.py` is a port of `StudioStory` from Lunii.QT's `pkg/api/stories.py`: it rebuilds the `ni`/`ri`/`si`/`li` index a Lunii's tools build and checks the archive against it. Both are used by the tests and never shipped.

`tests/conftest.py` points `XDG_CONFIG_HOME` and `APPDATA` at a temp folder for the whole session, so no test ever reads or writes the real `~/.daisy2telmi`.

### Static checks that stand in for a machine you do not have

- `tests/test_ombres.py:190` walks every `*_run.py` and `*_speak.py` with `symtable` and fails when a function reads a global nothing binds. Those scripts are run by another interpreter and never imported here, so a plain import test cannot see it — this is how the `canvas` bug in `ombres_run.py` was caught.
- `tests/test_build_binary.py:60` asserts that every script the app runs in another Python is bundled (`_runnable_scripts()` globs `*_speak.py` and `*_run.py`), because PyInstaller cannot see a path built at run time.
- `tools/check_exe_icon.py` reads each built Windows exe's icon back out of its PE resources and fails when a size the shell reads is missing; `tests/test_exe_icon.py` proves the reader on a synthetic PE32; the `windows-exe` job runs it as its tenth step.
- `tools/check_glibc.py` and `tests/test_check_glibc.py` keep the AppImage's declared glibc under what old hosts carry.
- `tests/test_i18n.py` and `tests/test_ombres.py:179` gate the words: every key the GUI asks for must exist in all ten languages, so a new option cannot ship in English only.

### The scripts in `tools/`

| Script | What it is for |
| :--- | :--- |
| `make_icons.py` | redraws every icon file from the SVGs in `assets/` — the one place an icon is authored |
| `make_appimage.py` | assembles the AppImage from the built folder (`--appimagetool PATH` when the tool is not on `PATH`) |
| `make_deb.py` | builds the `.deb` with the standard library only, so the package can be produced and verified on any OS |
| `make_web_voices.py` | regenerates `web/voices/`: the card phrases in every language. A browser tab can play speech but cannot capture it to a file, so the page ships clips instead of synthesising |
| `make_web_flam_runtime.py` | copies the Flam story runtime into `web/flam_runtime/`, which the page fetches when it writes a `.plain.pk` |
| `make_web_fonts.py` | copies the three typefaces into `web/fonts/`, which the page lettering its cards fetches; the only one of the generated `web/` folders that is not tracked |
| `make_web_flam_fixture.py` | writes the story folder and the Flam pack the web tests compare against — the browser suite and the Python suite are held to the same bytes. It has to be re-run after any `flam_pk.py` change: it was last run at `ad885eb`, so `79279e3` went untested against the page and the browser suite kept passing while the page wrote no opening action |
| `check_exe_icon.py` | reads a built Windows exe's icon out of its PE resources and fails when a size the shell reads is missing |
| `check_glibc.py` | fails when a bundled library needs a newer glibc than the release floor |
| `theming_demo.py` | the Tk theming study window (`--facts` prints what this Tk offers and stops) |

`tools/` scripts are run by the build jobs and by the tests that cover them (`tests/test_make_appimage.py`, `test_make_deb.py`, `test_make_web_voices.py`, `test_check_glibc.py`, `test_exe_icon.py`); they are not shipped in the binaries.

### Gates a change must pass

- **Version**: three places, `tests/test_version.py` fails otherwise.
- **Parity**: every change that can apply to the other platforms goes to `web/` too. Documented exceptions, because a browser cannot do the thing: the jobs list, TTS and AI voice (including the TTS Engine and Voice comboboxes), the AI cover pipeline, the CLI-only mount fields, the GUI's drawn title band, the GUI **Browse** button opening on a pack's own pictures, the GUI **Story teller** window, and the web page already hiding the negative row. The three sendings are ported in `web/card.js`, where the API cannot mirror the free-space check, the `.partiel-` staging or the write-then-rename of `playlist.bin`: it reports no disk usage and has no rename. A Merlin card is a send target only, as it is in the window (`gui.py:80 CARD_STORIES`), because its stories are records of its own menu and nothing here reads that menu back.
- **Format gates**: `--ai-cover`, the cover buttons and the negative tick belong to the `lunii` export alone (`tests/test_ombres.py:122` asserts the other four are refused).
- **Docs**: `manual.md` and the READMEs state facts, not narrative; no explanatory comment in a config; a test report stays short.

### Reading CI

- The repo path for the API is `berthy456/daisy-convertor`, taken from `git config --get remote.origin.url` — never guessed.
- Runs for one commit: `GET /repos/<repo>/actions/runs?head_sha=<sha>`.
- Step outcomes: `GET /repos/<repo>/actions/runs/<run>/jobs`, then `job["steps"]` — numbered, each with a `conclusion`. Step names are not in the log.
- Logs: `GET /repos/<repo>/actions/jobs/<job>/logs` answers 302, so `curl -sL`. Log groups are labelled `##[group]Run <first line of the run block>`, not by step name, so a distinctive string from the step body is what to search for.
- A job that fails on a step is fixed by reading that step's log, not by re-running it blind. A `timeout-minutes` is raised only after a job actually fails on it.

### Talking to GitHub

- `gh` is not authenticated. Reads use an unauthenticated `curl`, or the token when the API rate limit needs it.
- The token lives in the macOS keychain (inet credential, service `github.com`, account `x-access-token`) and is fetched as `TOKEN=$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill | sed -n 's/^password=//p')`. Its value is never printed; only the HTTP code is. Its scopes are `repo, workflow, write:packages`.
- Shell state does not persist between commands, so the token is fetched in the same command that uses it.
- Releases and tags are written through the API or `git tag` + `git push`, and the `release` job (tags only) attaches the assets.

### The Debian box

- SSH uses the key installed once with `ssh-copy-id`; the host, user and password never appear in a report, a document or a piece of code. A card path is written `/media/<user>/LUNII`.
- Source lives in `~/daisy-src` (a clone, kept fast-forward with `git pull --ff-only`); a local edit that turns out to be the same fix as the committed one is stashed with a message, not discarded.
- There is no venv there: the CLI runs as `PYTHONPATH=$HOME/daisy-src/src python3 -m daisy2telmi.cli …` with `PATH=$HOME/ffmpeg-build/bin:$PATH`, ffmpeg 179 998 416 B downloaded fresh from BtbN. Python there is 3.13.5; this Mac's `python3` is 3.15.2, which is above the cover tools' ceiling (`ombres.MAX_PYTHON = (3, 14)`).
- Binaries and models are downloaded fresh from their official source, never copied off the box.

### Scratch files and untrusted packs

- Anything downloaded or unpacked goes in its own new empty directory; the scripts I write stay in a different directory and take paths as arguments. Python that reads such data runs with `python3 -I`. Scratch lives in `/tmp` (`/tmp/watchcover/`, `/tmp/jobs.json`, `/tmp/winlog.txt`), never in the repo.
- `gon-ruby-mp3.zip` at the root is a test fixture, not scratch — see §8.

### Test idioms used here

- A fake external run that reads the job it was handed and leaves the files it was told to leave (`tests/test_ombres.py:64 _fake_run`), so the job's own contents are asserted, not just the call.
- `caplog` for the CLI's error words and its exit code (`main([...]) == 2`), because the CLI's contract is its words.
- A small `argparse.Namespace` builder when a function only reads a few flags (`tests/test_ombres.py:154 _args`).
- `monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)` in an autouse fixture, so nothing touches the machine's real data folder.
- Test names are English sentences about the behaviour ("a second run over a drawn cover replaces it"), never the function under test.

## 5. The Flam plays a converted story wrong (task #17)

Reported off the user's own card on the 8-room guided test story and on the converted Calico pack.

Parked 2026-12-12 on the user's word. Everything below is already committed; what is missing is a card run, not a code change.

### Written and unit-tested, not yet re-run on the card

| Commit | |
| :--- | :--- |
| `7b463c1` | each part keeps the picture its own card carries, instead of the cover for all of them |
| `dbf90d7` | an autoplayed part carries its autoplay into the pack |
| `e88753f` | a move naming one part goes straight to that part, instead of becoming the chapter menu with that part preselected |
| `c09e52e` | the pack begins on the part its start names, and the gauge counts every part the pack reads aloud |
| `64862e9` | `story_reader` keeps the parts that carry neither audio nor words, and the branches that lead to them; such a part gets no MP3 and its stage names no `audio`, and the MP3 playlist and the two DAISY writers skip it |
| #37 | the cards carry `role = "title"`, so the gauge and the chapter menu hold the story's parts and not twice as many entries |

`totalChapters` named 3 chapters for a story that visits 6 spoken stages and reached 100 % halfway. `c09e52e` made it name every stage the pack reads aloud, which is what the runtime adds to the visited chapters; `#37` takes the announcement cards back out of that count, because they are the parts' titles, not parts of their own.

### What the card still says, from the user's review

- No beep at the end of any chapter. Nothing was dropped on the way: `grep -rn beep src/daisy2telmi/flam_runtime/` is empty, and the only sound the shipped runtime asks for outside a stage's own audio is `audio-stress.mp3`, which belongs to the `image-stress` widget this converter never writes. A chapter's end is silent unless the story's own audio says something.
- The first play of a part replays itself; the second play jumps to the next one. Explained by the pack's own graph, below.
- A part that should lead to the next one stops on a wheel holding every chapter. Explained by the pack's own graph, below.
- The orange part's own words say "you took the first path" when the wheel's second choice was taken.
- One card reads `partie 1` where the story is on part 7 — a picture, not a graph.

### What the pack's own numbers say

Before `64862e9`, reading the Calico pack back in dropped 119 of its 395 parts — every one that carries a picture, an inventory change or a wheel to scroll through and says nothing — and 63 choices reached the Book as 38. The rebuilt pack:

| | |
| :--- | :--- |
| read back | 395 parts, 119 of them silent, 63 offering a choice, 291 item changes over 34 inventory items, 240 carrying a picture |
| the pack's files | 276 scene MP3s beside `silent.mp3` and `title.mp3`, 697 `img/*.lif` |
| dangling references | none: no part points at a sound or a picture the pack does not hold |
| the emulator | `emulator.read_story` walks all 789 stages of the pack's graph with no missing file |

`/tmp/calico-count/tools/after.py` (scratch, not in the repo) prints those numbers.

Closed by `#36`: a Flam or Lunii pack read back in now reports each part's own picture — the unlettered ground `img/sK.lif` that the card `img/mK.lif` was lettered over. Calico reads back **240 of its 395 parts with a picture**, exactly the 240 its source pack carries; the epreuve reads back 9 of its 10. A part that shows the card it was read from still reports none, which is right: handing it `mK.lif` would letter it a second time. `/Users/admin/daisy-samples/flam-checks/epreuve-cards_before_fix.png` is the epreuve reconverted before the fix — ten cards cut from the cover, all alike; `epreuve-cards_after_fix.png` is the same run after it — the nine rooms' own colours, each under its own lettering.

What the fix costs is written in the manual's Known limitations: a ground a Flam drew at 320x212 is enlarged to a 640x480 Telmi screen when the story goes on from there.

Closed by `#37`, read off `script/nodes.lua` with `lua_table.parse` (`/tmp/calico-count/tools/graph.py`, scratch): the epreuve wrote `totalChapters = 18` for its 9 rooms — all 9 of its cards speak, and `story.lua` calls `saveProgress` for any stage with audio — and the gon pack wrote 12 for its 6 parts. With `role = "title"` on the cards they write 9 and 6.

The chapter menu is the other half of that count. `saveProgress` labels each saved chapter with the raw stage id and `chapterView.lua` draws `entry.label`, so the menu listed 18 rows named `m0`, `s0`, `m1`, `s1`… for 9 rooms. The readable words the pack carries — its `text`, "Partie 1 rouge" — are what a choice wheel shows, not what a chapter row shows. Marking the cards titles halves the rows and leaves one per part; naming each row with the part's own title is not done.

### The pack that went on the card, read back out

The same story converted twice, uuid `9A36CCCD`:

| | `Le_tr_sor_de_Calico_Jack.flam.9A36CCCD.plain.pk`, 83 707 145 B, 6 déc 13:33 — the pack on the card | `Calico_Jack_after_64862e9.flam.9A36CCCD.plain.pk`, 92 825 052 B, 8 déc 03:41 |
| :--- | :--- | :--- |
| stages | 552: 276 parts, 276 cards | 789: 395 parts (276 with audio, 119 silent), 394 cards |
| the action the pack starts on | `m`, holding all 276 cards | `m_`, holding `m0` alone |
| OK presses | 548, of which 234 land on `m` and 272 on an action holding several stages | 786, of which 0 land on `m` and 63 on an action holding several stages |
| HOME presses | 276, all of them on `m` | 395, 394 on `m` (394 cards) and 1 elsewhere |
| pictures | 487 in `img/` beside the 25 runtime icons in `img/script/`; 103 of 276 parts play over `play.lif`, the plain cover drawn for a part that brings no picture, the first part among them | 672 in `img/`, the same 25 in `img/script/`; no part plays over a runtime icon |
| sounds | 278 MP3s, no `cK.mp3` card announcement | 278 MP3s, the same |
| `totalChapters` | 276 | 276 |

`/tmp/flamtest/tools/sim.lua` (scratch) runs the shipped runtime — `flam_runtime/engine/main.lua`, `story.lua` and the modules in `flam_runtime/runtime/script/` — against an unpacked pack under a Lua stub for the firmware, and prints the screen each node shows. `/tmp/flam9/tools/auto.lua` (scratch) drives it as the tester does: play each sound to its end, press OK where the screen waits, take the first option at a wheel; `/tmp/flam9/tools/gen_durations.py` (scratch) writes the sound lengths from the pack's own MP3s. `/tmp/calico-count/tools/moves.py` and `folder_pictures.py` (scratch) read `script/nodes.lua` and `img/`.

Both walks run to the driver's 1500-step limit — 1491 screens each, neither stalls. The card's pack shows a wheel on 745 of them and every one holds 276 entries; the current pack shows a wheel on 371 and every one holds 2 or 4, the story's own branch choices.

The card's pack loops: `s0` plays over `play.lif`, then the 276-card wheel, then `s0` again, then the wheel again. Its `s0` names `ok → m index 1` and `home → m index 0`: an OK press opens the menu with the next card already selected, a HOME press opens it with the first card already selected, and OK on that selection plays part 1 again. Those are the review's two graph symptoms, in the pack's own numbers. The pack on the card was written at 13:33 on 6 December; `e88753f` and `c09e52e` are 17:13 and 17:16 the same day.

`totalChapters` is 276 in both and `#37` does not move it here: no Calico card carries audio, and `_chapters` counts only stages with audio, so the count already named the story's parts. The count moves only where the cards speak: the epreuve's 18 → 9 and the gon pack's 12 → 6.

A conversion run today from the same source at HEAD (`/tmp/calico-new/Le_tr_sor_de_Calico_Jack.flam.9A36CCCD.plain.pk`, 1293 entries, `--announce off`) writes the same 789 stages, the same `start` and the same `totalChapters`; its `script/nodes.lua` is 8 668 B larger than the 8 December one, which is `role = "title"` on 394 cards. The simulator walks it the same way as the 8 December pack: 1491 screens, no stall, wheels of 2 and 4 entries only.

### The test story

`/tmp/flamtest/tools/make_story2.py` and `build.py` (scratch, not in the repo) write nine rooms in French, one per node kind — autoplay, wheel, real question, direct jump, inventory, a part with a picture and **no sound at all**, a part with no picture of its own — with a spoken instruction at each step, so a failure names the node kind that failed. Room seven is the part kind `64862e9` restored: `s6` in the pack carries `image = "s6.lif"`, no `audio` key at all, `ctrl.autoplay = false`, and one inventory change, which is what `story.lua` calls a scene image seule: the picture is shown and the story waits for OK. Its card `m6` is there too, lettered `CHAPITRE 7/9`. The room's own pictures are plain colours with no text, so everything a card carries is the converter's and nothing is masked by the story's own lettering.

`/Users/admin/daisy-samples/flam-checks/` holds it: `L_epreuve_du_Flam.flam.B59AB36C.plain.pk` (3 912 445 B), `epreuve9.zip` (the source pack, for the window), and `epreuve9-cards.png`, the pack's own `img/*.lif` decoded back into one sheet — `m0`, `m3`, `m4`, `m6`, `m7` and `s6`. The two choice cards `m3` and `m4` are the orange and yellow rooms, so the wheel after the blue question has something of each option's own to show.

### What a Flam cuts out of a story's own pictures

The Calico source pack draws every part's picture at **640x480**. The Flam screen is **320x212** (`images.SCREENS`, `images.py:40`), a Lunii's is 320x240 and a Telmi's is 640x480. Filling 320x212 from 640x480 scales to 320x240 and cuts 28 rows — **11,7 % of the height**, from the top and the bottom at the default `center`. `/tmp/calico-count/tools/compare.py` (scratch) puts the source picture beside the `img/sK.lif` the pack shows for the same part; the dial of `s28` and `s31` is visibly larger and its outer ring is cut.

The same `crop` frames the cover and every part's own picture (`write_cover` crops each `grounds[k]` the same way, `images.py:1023`), and `--cover-crop` is only top / center / bottom. Showing a whole picture instead of cutting it is `zoom 0` — the frame's spare room filled with the card's band colour — which the window's cover page can set and `--cover-zoom 0` passes. Nothing separates "how the cover is framed" from "how a part's own picture is framed", so a game whose picture is the clue loses part of the clue on a Flam and keeps it on a Lunii. Left as it is until the card says which the user wants; the numbers are here so the choice is made on the pack, not on a feeling.

`/Users/admin/daisy-samples/flam-checks/Calico_Jack_after_64862e9.flam.9A36CCCD.plain.pk` (92 825 052 B) is the rebuilt Calico pack, beside the 6 December one that went onto the card (83 707 145 B): 9,1 MB larger, because the 119 parts it used to drop now carry their picture. `/tmp/calico-count/tools/images.py` (scratch) counts it against the source pack: 416 source stages, 247 of them naming a picture, none naming a file that is not there; 789 pack stages, 395 scenes and 394 cards; no scene and no card without an `image`, no `image` naming a file the pack does not hold, no scene on `empty.lif`; 240 scenes show their own picture file and 155 show their card, which is the 247 source pictures minus the ones that sit on stages a part is not. Of the 119 parts with no sound, 67 carry a picture.

The CLI converts onto the card — an input pack, an output folder and `--install-flam` are all three required (`cli.py:540`): `PYTHONPATH=$HOME/daisy-src/src python3 -m daisy2telmi.cli <pack> <out> --format flam-pk --install-flam /media/<user>/FLAM`. The window does the same with **Send to the Flam**, and its **Story teller** window's **Send a story** takes a pack already built.

On 2026-12-09 the card was mounted at `/media/<user>/FLAM` and the Calico story was rebuilt at `0c326ad` from its **original Telmi pack** (`~/daisy/Telmi Interactive_07_…zip`, 191 802 144 B) on the box: `~/calico-head/full/Le_tr_sor_de_Calico_Jack.flam.9A36CCCD.plain.pk` (87 748 586 B, 1288 entries, 395 scenes, 240 of them drawn over the story's own picture, 34 inventory items and their 34 pictures kept, `--announce off`). `flam_device.install` wrote it into the card's own folder `9a36cccd-…`, which went from 83 590 557 B to 87 613 451 B; the card lists 62 stories, and the story is read back under the title its ciphered `info` carries (`Le trésor de Calico Jack`), which is what the **Story teller** window shows. A Lunii card holds no title at all, so its list shows the folder name (`lunii_device.Story.name`).

### The story menu keeps the cover of the story it replaced (task #61)

Parked 2026-12-12 on the user's word, with this note: the browser's cover is the story's **real** cover, not one of the small thumbnail pictures the pack carries, and the picture picked wrongly was the last one — the "re-read from the beginning" screen — which is probably a node-handling problem rather than a cover problem. Not worth time while the story plays well, which the next card checks will say.

The card's story browser showed the Calico story under the pack's last picture — the dark arrow that ends the story — rather than its cover. The pack itself is right: `img/thumbnail.lif` (104x136, the size the official stories use) and `img/title.lif` both decode to the cover `cover.png`, and `metadata.json` names it. What was stale was the card's own `usr/0/library.cache`, the binary the firmware rebuilds and the story menu reads. `install` replaced `str/9a36cccd-…`, but `add_story` returns early for a uuid the card already lists, and only the index rewrite ever dropped the cache — so a reinstalled story kept its cached title and cover. `flam_device.drop_cache` is now called by `install` whatever the list did, and `_write_index` calls the same helper; `web/card.js` does the same after `addFlamStory`. The reference implementation quoted in `docs/flam-device-format.md` deletes the cache after every transfer, "même si l'index n'a pas changé". Not yet re-checked on the card.

### A silent card is not a stop (task #62)

The 9 December story was built `--announce off`, so none of its 394 cards had anything to play — and every one of them waited for OK anyway, on top of the 189 stops the source pack's own stages already ask for. `build_story` now drops a stop whose card carries no audio, once the cards have been made: `--announce off` and a kept chapter sound both leave every card silent, and a stop with nothing to say is a screen to press through between two parts. The card is still drawn, and a part that brought no picture of its own still shows it. A card several branches begin on keeps waiting whatever it carries (`build_nodes`'s `chosen`), so the wheel can still be scrolled onto it; the "the story stops after N card(s)" line is counted from the graph for that reason. Measured on `gon-ruby-mp3.zip` at chapter level: 6 cards, 0 waiting with `--announce off`, 6 waiting with `--announce snippet`.

`/Users/admin/daisy-samples/flam-checks/Calico_Jack_after_bf5699b.flam.9A36CCCD.plain.pk` (91 785 205 B, 1288 entries) is the 9 December story rebuilt at `bf5699b` with the same options. Its graph stops after 295 of its 394 cards, where it stopped after all 394. The 295 are the cards a branch begins on — 63 choices over 295 distinct options — and they have to wait: `flam_runtime/engine/story.lua:650` skips the choice carousel whole when the option it lands on autoplays, so an autoplaying branch card would drop the other branches. 285 of them are reached only through a carousel, where the engine follows the option's own `ok` and never enters the card, so they are not a press; 10 are reached by a straight move as well, over 66 of the story's 395 moves. What is left is the 189 part stops the source pack's own stages ask for.

### A story read back off a card gets a new id when it is converted again (task #56)

Fixed. `flam_pk.py` writes `uuid.bin` as the md5 of `metadata.json`'s `uuid`. The card's folder name *is* that digest, and `flam_device.unpack` writes it back as `uuid.bin`, so a read-back pack's metadata holds a digest rather than the uuid it came from, and converting it hashes it a second time: the 7 December read-back (`9a36cccd-…`) came out as `765c7c7f…`, which `install` would have written as a second story beside the first. Converting from the original Telmi pack (`f171a39f-…` → md5 `9a36cccd-…`) lands on the card's own folder, which is what the 9 December install did.

The digest now travels. `story_reader` reads `uuid.bin` into `Book.card_uuid` (`_pack_uuid`, and `metadata.json`'s own `card_uuid` for a pack already converted once), `build_metadata` writes it back into `metadata.json`, and `write_pack` uses those 16 bytes as `uuid.bin` instead of hashing them — logging "the pack keeps the id the card named it by". A `card_uuid` that is not an id raises `FlamError`. `web/story.js`, `web/telmi.js` and `web/flam.js` do the same. The Lunii needed nothing: its `uuid.bin` is the uuid's own bytes, so its round trip already landed on the card's folder.

## 6. Test the story: what a launch costs (task #24)

Measured on this Mac over the 276-part Calico pack, chapter level, the story's own cover kept, the machine's own voice, autoplay off (`/tmp/emul-test/tools/timed.py`, log `/tmp/emul-test/calico4.log`):

| phase | seconds |
| :--- | :--- |
| read the pack | 1.3 |
| 276 chapter sounds, joined from the pack's own MP3s | 15.0 |
| 276 spoken chapter cards | 22.8 |
| `title.mp3` | 0.1 |
| 276 cards drawn, 173 of them over the story's own picture | 34.0 |
| inventory, notes, archive | 6.8 |
| whole run | 80.1 |

- `67dcf5a` draws each card with Pillow over a ground decoded once, instead of one ffmpeg `overlay` per card: 17.8 ms per card against 118.7 ms, and ffmpeg's overlay works in YUV, shifting every pixel of the card it was given by up to 11. The drawing phase was 46.7 s before it and the whole run 100.1 s.
- `3c7e97f` makes a second **Test the story** open the player straight away when nothing has changed since the last one, which is what **Save** already did (`gui.py:3893`).
- What is left is the first launch. The player needs only the graph and the media of the stages it reaches, and the graph is computable before any media is rendered; `telmi_builder.build_story` renders all of it before it returns. A lazy build means the player opening on a folder the converter is still filling — a change to the most load-bearing function in the project, worth a decision before 1.8.6 rather than a quiet refactor.
- The emulator does show the selected format's own pictures: the run builds with `player=fmt`, so a Flam run's folder carries Flam-sized cards and a Lunii run's newest artefact is the STUdio zip the player reads. For the `-pk` formats it opens that intermediate folder rather than the pack's own internal layout.

## 7. Remaining features

### Read and write the Yoto formats (#393 → tasks #64, #65, #66)

Asked again 2026-12-09, with a sample in hand: "you will begin looking at yoto stories and yoto player support… looking at https://yoto.dev/api/ there should be a possibily to even convert interactive stories on a yoto format. i just put a yoto story pack in the ~/yoto folder as a sample ( but it is not to share as there is copyrights on it.)"

- `~/yoto/` holds one bought Yoto story pack, on this Mac only. It is **not** to be committed, pushed, copied into the repo or shared: it is copyrighted material the user owns. Only my own derived notes and code go in the repository, and any test that reads it must skip when it is not there.
- The user will bring a separate image workflow (AI-generated "nice arrays" of pictures) later; nothing about the cover pipeline depends on it yet.
- Tonies is dropped from this entry: the user named Yoto only.

#### The card holds no audio

A Yoto card is an NXP **MIFARE Ultralight / Ultralight EV1** tag carrying one NDEF URI record, `https://yoto.io/<cardId>?<token>` — about 45 bytes of a 48-byte tag. `<cardId>` is the 5-character content id (`2yUhw` in the sample); `<token>` is server-minted, scoped to that cardId, independent of the tag's hardware UID and not derivable offline (`Jonaaaa/YotoCards`, `docs/card-format.md`: 0 of ~784 guessed URLs ever resolved). The player reads the URL, resolves it against the cloud and streams the playlist; a MYO card is the same URL pointing at the owner's own playlist. Hence: **reading a Yoto card means getting its `cardId` and asking the API for its content; writing one means creating content and linking a card to it. No file is ever written onto a Yoto card.** Cloning a card is copying that URL onto a blank tag, and a clone only plays once the player has cached the playlist.

#### The API

`https://yoto.dev/api` documents `https://api.yotoplay.com`. Auth is OAuth2 authorization-code + PKCE against a **Public** client made at `dashboard.yoto.dev`, with the redirect registered exactly and the scopes ticked on the app before the first sign-in (`user:content:view`, `user:content:manage`, `offline_access`), or the device-code flow (`/api/authentication/post-oauth-device-code`). The endpoints: `POST /content` (create or update; a `cardId` in the body updates, none creates and returns one), `GET /content/{cardId}`, `GET /content/mine` (the user's MYO cards, **without** their chapters), `DELETE /content`, `GET /media/getAnUploadUrl`, `POST /media/uploadCoverImage`, `GET|POST /icons/*`, and `/devices/*` (`getDevices`, `getDeviceStatus`, `sendDeviceCommand`, `updateDeviceConfig`, `updateShortcutsBeta`).

The upload flow, proven end to end by `davidcjw/custom-yoto-cards` (`yoto-upload.js`, zero dependencies): `GET /media/transcode/audio/uploadUrl` → `PUT` the audio to the returned URL → poll `GET /media/upload/{id}/transcoded?loudnorm=false` until it answers a `transcodedSha256` → `POST /media/displayIcons/user/me/upload?autoConvert=true` → one `POST /content`. Two gotchas it records: the icon body is the **raw PNG** with `Content-Type: image/png` (multipart answers 400 "A binary image file is required"), and scopes not pre-ticked answer `access_denied: scopes not pre-approved`.

#### The content JSON

`{cardId, title, slug, sortkey, userId, createdAt, updatedAt, clubAvailability, scanToAdd, metadata, content}`. `metadata` carries `author, category, description, minAge, maxAge, note, languages[], cover.imageL, media{duration, fileSize, hasStreams}, status{name, updatedAt}`. `content` carries `version, activity ("yoto_Player"), config{resumeTimeout, autoadvance}, cover.imageL, playbackType, editSettings{autoOverlayLabels, transcodeAudioUploads, transcodePreset}, chapters[]`. A chapter is `{key (10 chars), title, overlayLabel, duration, fileSize, hasStreams, ambient, display.icon16x16, tracks[]}`; a track is `{key, title, type ("audio"), format ("aac"), channels, duration, fileSize, trackUrl, display.icon16x16, ambient}`. `yoto:#<id>` is a media reference: `trackUrl` holds the media's sha256 and `icon16x16` the icon's media id. Resolved, an audio reference becomes a CloudFront-signed `https://secure-media.yotoplay.com/yoto/<sha256>?Expires=…&Key-Pair-Id=…&Signature=…`, while a cover comes from `https://card-content.yotoplay.com/yoto/pub/<id>` and an icon from `https://card-content.yotoplay.com/yoto/<id>`.

#### Interactive content

Yoto already ships it, and its own tools write it: `yotoplay/twee2yoto` and the CLI `yotoplay/twine-to-yoto` (Homebrew `yotoplay/tap`, Scoop bucket) turn Twine passages into this — `content.playbackType = "interactive"`, `editSettings{autoOverlayLabels:"chapters", editKeys:false, interactiveContent:true}`, `config{resumeTimeout, disableTrackNav:true, disableChapterNav:true, autoadvance:"none"}`, and each track carries `events{onLhb, onRhb, onEnd}`, each event `{cmd:"goto", params:{chapterKey, trackKey}}` or `{cmd:"stop"}`. A chapter therefore answers three moves — the left button, the right button, and its own end — which is the shape a branching story has to be folded into. `config.disableTrackNav` and `disableChapterNav` are what take the ordinary chapter navigation away from the player.

#### The sample export

`~/yoto/Let's Move - An Animal Dance - Yoto.zip`, 19 files, 7 chapters, 2176 s: `data/metadata.json` (`{"version":"1.32.0"}`), `data/card-data.json` (the card as the API answers it, `yoto:#` references intact), `data/resolved-card-data.json` (the same with the signed URLs filled in), `data/simplified-card-data.json` (`{title, cover, chapters:[{key, title, trackUrl, icon}]}`), `cover/cover.png` 638×1011, `icons/<key>-<chapter title>-icon.png` 16×16, `audio/<key>-<chapter title>.mp3`. **The seven `.mp3` are not MP3**: each begins `…ftypisom` — AAC in an MP4 container, named `.mp3` by whatever wrote the export. A reader has to look at the bytes, not the extension.

#### Reading one back (#64)

`src/daisy2telmi/yoto.py` reads that export. `detector` calls a folder holding `data/card-data.json` (or `resolved-card-data.json`, or `simplified-card-data.json`) beside an `audio/` folder a story with layout `"yoto"`, so `open_pack()` takes the folder or its `.zip` like any other pack and `extract()` reads it. `cover/cover.png` becomes the pack's cover. The 16×16 chapter icons are left out: they are the player's own display art rather than scenes, and the card carries no text beside its audio, so a Yoto story cannot be cut finer than its chapters.

Each chapter becomes one part, its audio the `audio/<key>-…` file named after its own key — a chapter listing several tracks gets one clip per track, and the stripped-down export, which lists no tracks at all, is matched on the chapter key. `metadata.languages[0]` is the story language, `metadata.author` its author, `slug` its identifier, `cardId` its `card_uuid`, `source` `"yoto"`. An interactive card's `events` fold onto the part's `next`: the goto targets in `onLhb`, `onRhb`, `onEnd` order are the choice, `autoplay` is off while the card waits for a button, `onEnd: stop` is the end of the story, and a card that only ever leads on to the next chapter keeps `next` empty.

Proven on the sample: `--list` gives 7 parts — 3:44, 5:11, 3:30, 4:41, 4:29, 1:50, 12:47, the card's own 2176 s — in English read off its metadata, with its own cover; a full `--format mp3` run writes 19 files. The seven AAC-in-MP4 clips are re-encoded rather than joined: `audio._copyable` asks ffmpeg what each file holds, and only a real MP3 is copied frame by frame.

#### Writing one out (#65)

`--format yoto` writes the export back out: `data/card-data.json` beside `audio/<key>-<title>.mp3`, the cover in `cover/`, zipped as `<name>-yoto.zip`. `yoto` is in `NO_CARDS`, so the folder is named after the book, and `detector` opens what was written — `tests/test_yoto_export.py`: 16 tests, one of them the command line over the repo's own test pack.

- A chapter key is `card_key(number, title)`: ten letters and digits, hashed from the number and the title. A story written twice lands on the same keys, so a chapter's buttons keep pointing where they pointed.
- A part only the Back button reaches, and a part with neither a sound nor words, get no chapter; what is left is renumbered twice through `renumber_targets`, so every `next` still names the right part.
- A part carrying only words is spoken with the run's own TTS.
- `next` folds onto the card's three moves: a single jump goes on `onEnd`, a two-way choice on `onLhb` and `onRhb` with `onEnd: stop`, a third answer on `onEnd`. More than three are said in the log and dropped. `playbackType` is `interactive` only when a chapter offers a choice or jumps to a chapter that is not the next one, and then `disableTrackNav` and `disableChapterNav` are set: the player's own skipping would walk past the choice.
- In the written export `trackUrl` is the local file's own sha256 and `format` is `mp3`. `--send-yoto` replaces both with what Yoto answers.

`--send-yoto [CLIENT_ID]` sends it, through `src/daisy2telmi/yoto_api.py`: the device flow against `login.yotoplay.com` (`POST /oauth/device/code`, then `POST /oauth/token` with the device grant, honouring `interval`, `authorization_pending` and `slow_down`); the token kept in `settings.data_dir()/yoto.json` at `0600`, refreshed 60 s before it runs out; `GET /media/transcode/audio/uploadUrl?sha256=&filename=`, where a null `uploadUrl` means the sound is already on Yoto and is not put up again; `PUT` the MP3 to the signed URL; poll `GET /media/upload/{id}/transcoded?loudnorm=false`; `POST /media/coverImage/user/me/upload?autoconvert=true&coverType=stories` with the raw PNG; one `POST /content` carrying `title`, `content`, `metadata` and a `cardId` only when one was given. `sha256`, `uploadId` and every `yoto:#…` reference are the raw digest as 43 characters of url-safe base64 without padding. `--yoto-card CARD_ID` updates a card that is already there. Each track is matched to its own sound, so an export taken off a card — where one chapter lists several — sends every one of them. `tests/test_yoto_api.py`: 14 tests, every Yoto call answered by a stand-in.

Proven on the user's own interactive Telmi pack (`~/daisy-samples/Telmi Interactive_07_Le tresor de Calico Jack_ffffff-192f7bb6d02.zip`): `--format yoto` writes 276 chapters at 2359 s as an `interactive` card, and reading that export back gives the same graph — 94 parts lead on, 141 jump to one chapter, 21 offer three choices, 17 offer two, 3 end the story, and the parts waiting on a button do not autoplay. Nine of its chapters offer four or six choices: each is named in the log and cut to three, which is all a Yoto player can answer.

Blocked on the user for the live proof: a **Public** client at dashboard.yoto.dev with `user:content:view`, `user:content:manage` and `offline_access` ticked on it, and its client id.

Parked 2026-12-12 on the user's word (#65 and #66). The export and the API client are written and unit-tested; nothing further until a client id exists.

#### Open before any code

- Which tool wrote that export: its `version 1.32.0` matches none of the backup tools read so far (`trywait/YotoTools` is 2.1.0 and downloads `.mp4`). The layout is what the user will hand us, so it is the layout to read.
- Whether a bought card's content is reachable through `GET /content/{cardId}` without the owner's token. `calamonkey/yoto-downloader-py` reads it off a share link instead — `https://share.yoto.co/s/…` carries the same `card.content.chapters` in its `__NEXT_DATA__` — and notes that "V2 cards have a different authentication method to access the files".
- The Yoto Player and Yoto HD screen sizes, for a picture this tool draws (the card's own chapter art is 16×16 pixel art, and its cover 638×1011).
- Whether a MYO card plays content created through the API without the Yoto app linking it to the card by hand. `davidcjw/custom-yoto-cards` says it does not: the new playlist appears in the app's library, and its `Link to a card` > `Use your phone` writes the `https://yoto.io/<cardId>` URI onto the MYO tag — once per blank tag, after a one-time NDEF format. Unproven for this tool until a client id exists.
- Whether the window and the web page should offer the Yoto export at all. Neither has a Yoto entry today (`MACHINES`/`MACHINE_FORMATS` drive the window's machine list, and `yoto` is not in it), and the web page cannot run the sign-in or hold the token.

### Sign the Windows setup and app exe (#317)

Blocked on the user: it needs a code-signing certificate to buy. UPX is already off (`--noupx`, task #318). Once a certificate exists: sign `dist\daisy-convertor.exe` and the setup output in the `windows-exe` job (`osslsigncode` or `signtool`), keep the key out of the repository, and assert the signature back out of the built file the way `tools/check_exe_icon.py` asserts the icon.

### One environment for the speech engines and the cover tools (#9)

Asked on 2026-12-05: why a venv of a venv rather than one venv, and whether installing Coqui or Chatterbox reuses the Piper environment or makes a new one.

- Each speech engine makes its own environment: `settings.speech_env(engine)` is `data_dir()/<engine>` (`settings.py:225`), the cover tools get `settings.cover_env()`, `data_dir()/"ombres"` (`settings.py:239`). Installing Coqui or Chatterbox after Piper builds a second and a third one; nothing is reused.
- They cannot be merged into one. `tts.RUNTIMES` (`tts.py:60`) pins Piper to `onnxruntime`, Coqui to `torch` + `six`, Chatterbox to `torch`; `tts.COQUI_TORCH` (`tts.py:75`) is `("torch<2.9", "torchaudio<2.9")` because Coqui refuses torch ≥2.9 without torchcodec, which wants FFmpeg shared libraries the app never ships, while Chatterbox installs the current `torch` (`tts.py:763`). Either install undoes the other's pin. Piper and the cover tools, which both need `onnxruntime`, are the only pair that could share one environment.
- The wart is which interpreter builds an environment, not how many there are. `gui.py:3976-3979` writes the speech environment the window just built into `options["python"]` when the app made that Python itself; `gui.py:3517` and `gui.py:4915` then hand `options["python"]` to `ombres.install`, which builds the cover environment with it (`ombres.py:237`). The cover environment's `pyvenv.cfg` `home` then points inside `~/.local/share/daisy2telmi/<engine>`.
- `ombres.MAX_PYTHON = (3, 14)` (`ombres.py:53`): rembg will not install on 3.14 or newer, which is why the search for a base interpreter is bounded (`tts._bounded`).
- Decision wanted: keep one environment per engine and stop reusing `options["python"]` as the cover install's base, or share one environment between the two `onnxruntime` users only.

### The window's cover ticks have no web counterpart

`grep -rn "osd\|coverOriginal" web/` is empty. The page letters its cards for every output but the Lunii (`web/app.js:378 cardsLetter = () => format !== "lunii"`) and offers only the two places the lettering stands (`cards.numberAt`, `cards.titleAt`): no **Show the OSD text** tick, and neither **keep the cover** nor **keep the cover's sound**. The parity rule says a feature goes to the page too; the standing instruction for this work is to inspect the Python side only. Needs the user's call before any `web/` change.

### The TTS engine and the voice, inside Audio > Chapter (#25)

Asked 2026-12-06, written locally, not pushed.

- The Audio card's body no longer holds an engine row of its own. `Speech` builds `engine_box` and `voice_box` as rows 1 and 2 of its **Chapters cards** column (`gui.py:5277-5283`, laid at `5303-5305`), with the voice warning beside the voice box; the reading column already started at its own engine, so both columns now start at an engine. `App` keeps only what a card says out loud in sight with the card shut: **Say the title**, **Test the card** and the first-seconds line.
- `App._show_engines` and `App._choose_engine` moved into `Speech` (`_choose_engine` at `gui.py:5381`), beside `_choose_read_engine`; `App.engine_names` went with them, and `_relabel` no longer refills the engine box — `_rebuild_speech` builds the whole page in the new language. The widgets are now destroyed and rebuilt with the page, which is what `_rebuild_speech` already did to everything else in it.
- A dead duplicate `_show_voice_warning` went with it: two definitions in a row, the first shadowed by the second and containing a call to itself.
- Proven in `gate`, with screenshots of the card open, of **Advanced** folded, and of the red **No Français voice installed** line beside the voice box. No `web/` counterpart: the TTS Engine and Voice comboboxes are a documented parity exception (`§4`).
- Open: the engine is now out of sight until **Advanced** is opened. If it has to stay readable with the Audio card shut, it goes back to the card's title band. Answered 2026-12-07: the engine stays folded, the red voice line came back out (#27).

### The red voice line, back on the open Audio card (#27)

Asked 2026-12-07: "The red No Francais voice installed should stay on the non collapsible part of the Audio card."

- The label is built on the card's head (`gui.py:1341`), under **Say the title**, and written by `App._show_voice_warning` (`gui.py:4050`). `Speech` no longer owns it: `_show_live` and `_fill_voices` call `app._show_voice_warning()`, so the line is read with the Audio card shut.
- The rule changed with the place. `App._plain_voice` (`gui.py:4039`) is the single answer: the line appears only when the run would fall back off Piper — the engine is `auto` or `piper` **and** no Piper voice for the book's language is on the machine. An engine chosen by name is used as chosen and has no fallback to report; announce mode `off` says nothing and needs no voice. The old rule warned for any engine whose voice box was empty.
- `App.story_language` (`gui.py:4035`) is now that one answer for the spoken language; `Speech.language` delegates to it. `_choose_announce` refreshes the line, since a mode change is what switches the need off.
- `tests/test_gui.py`: `test_the_engine_folds_away_with_the_chapter_card_column` asserts `app.voice_warning.master is app.audio_card.head`; the two "same row as the voice box" assertions are gone, the voice box being inside the fold.
- Proven in `gate`: the line on the shut card with no French voice, and the same card clean with `fr_FR-upmc-medium` on disk.

### Asked before a run that would lose its voice (#28)

Asked 2026-12-07: "add a confirm popup on the start of the conversion: if a voice or an engine is not installed, ask the user if we continue or stop and tell how to install an engine or a voice: go to Audio>Advanced".

- `App._voice_choice` (`gui.py:4063`) is called at the start of a run — `App._start` (`gui.py:3871`) and once for a batch in `App._start_batch` (`gui.py:3957`). It asks only when `_plain_voice()` is true. OK runs the story; Cancel stops it and logs `voice_stopped`, which names **Audio > Advanced**.
- Two keys in ten locales: `voice_needed` (the dialog) and `voice_stopped` (the log line), beside `voice_missing` in `i18n.py:284` and its nine twins.
- The emulator path (`App._test_story`) does not ask: a preview is not a delivery.
- The engine dialog `_speech` is unchanged — OK installs the package, Cancel continues with the machine's voice. On a machine with neither the engine nor a voice the two questions come one after the other.
- `tests/test_gui.py:1769` `test_a_run_that_would_lose_its_voice_is_asked_first` pins the four answers: asked and stopped with no French voice, silent with `fr_FR-upmc-medium`, silent for an engine chosen by name, silent for a card that says nothing.

### The inventory onto the card (#26)

Written 2026-12-06, locally, not pushed.

- `tests/test_flam_pk.py:631` installs a real `.plain.pk` onto a fake card. The story is read back out of the pack first, so the item and the picture its icon names come from the reader rather than from the test. The card then holds `script/nodes.lsf` byte for byte equal to the pack's graph ciphered with the device's own keys, `img/m0_inv.lif` unciphered beside it, and the story's uuid in `etc/library/list`. Dropping either file from `flam_device._plan` fails the test.
- The Lunii export said nothing about what it drops. `lunii.build_story_json` reads `stages` and `actions` only, so a story converted for a Lunii lost its inventory and its icons between the two formats without a word. `src/daisy2telmi/lunii.py:92` now warns with the count, and `tests/test_lunii.py:79` pins both halves: nothing lands in `story.json` or among the assets, and the words are said.
- A Flam card cannot be read back by this converter at all: `aes.py` is an encryptor and never a decryptor, so `story_reader` reads a pack or an unpacked story folder, never a card's ciphered `str/<uuid>`. That is why the test compares the card against the pack instead of reading the card.
- Open: the web page writes the same two Lunii archives (`web/lunii.js`) and still says nothing about the items it drops. A matching notice there is words in ten languages, so it waits for the user's call, like the cover ticks.

### One copy of the Chinese font (#8)

`Arimo.ttf`, `NotoSansArabic.ttf`, `NotoSansSC-Regular.otf` (8 331 336 B) and their three `*-OFL.txt` sat byte-identical in both `web/fonts/` and `src/daisy2telmi/assets/`: 9,5 MB tracked twice.

`src/daisy2telmi/assets/` is the one copy — `images.py:456` reads it and `build_binary.py` bundles it. `tools/make_web_fonts.py` writes `web/fonts/`, which `web/fonts.js` fetches, and `.gitignore` keeps it out of the repo. The `web` job runs the script before `node --test` and before `actions/upload-pages-artifact`, so the deployed page carries the three files and a job that cannot write them publishes nothing. `tests/test_make_web_fonts.py` holds the two sides to the same three names.

A fresh clone has no `web/fonts/` until the script runs: the browser tests fail with `ENOENT ... web/fonts/Arimo.ttf`. That is the gate doing its job — the same step is what puts the files into the Pages artifact.

## 8. Decide what happens to `gon-ruby-mp3.zip` (#407)

`gon-ruby-mp3.zip` is the only story-shaped archive left at the root, and it is load-bearing: `tests/test_integration.py`, `test_jobs.py`, `test_playlist.py`, `test_daisy_writer.py`, `test_web_converter.py`, the six `tests/web/*.test.mjs` suites, four CI smoke steps and `manual.md` all name it. The `.mjs` tests read it with no fallback, so deleting it fails the browser suite unless each gains a skip. Keeping it leaves a 2009 audiobook in a public repository.

Options: keep it as it is; replace it with a generated pack built by a fixture in the tests; or delete it and give each test that reads it a skip. Needs the user's choice.

## 9. Upstream PRs (last priority)

Open in other repositories, none open in `daisy-convertor`:

- Telmi-Sync: read a DAISY pack and build the story (#83, in progress); import a Flam `.plain.pk` pack (#357).
- open-story-teller: open a Telmi story (#212); read a DAISY pack (#213).

## 10. Loose ends

- `beta/` holds `beta10`, `beta11` and `beta/README.md`, all tracked, 8 files each: the macOS arm64 and x86_64 dmgs, the AppImage and the Windows setup split into `.part1`/`.part2` under the 100 MB per-file limit, plus `join.sh` and `join.bat`. `beta1`…`beta12` are gone from the repo and from disk; the blobs stay in git history.
- `beta/beta13/` holds `daisy-convertor-0.0.0-dev-09590ca-macos-arm64.dmg` (63 MB), untracked. `09590ca` is on `legacy/main`, not on this repo's `main`, so it is a build of an older commit than `beta11`. It is not committed and not deleted; `rm -rf beta/beta13` drops it.
- `beta/beta14/` holds the five builds of `0c326ad` — AppImage 134 MB, deb 134 MB, setup exe 149 MB, the dmg pair — untracked. `beta/beta15/` holds `daisy-convertor-0.0.0-dev-e44b374-x86_64.AppImage` (122 029 248 bytes, sha256 `7821b240…`), built on this Mac in the `adbuild` container (Ubuntu 22.04, Python 3.11, PyInstaller 6.22.3, `appimagetool` with the container's own `runtime-x86_64`), newest glibc symbol `GLIBC_2.35`. Neither is committed; both AppImages are over GitHub's 100 MB per-file limit, so committing them means splitting them into parts.
- Local tags `v1.0.0-beta1`, `v2.0.0`, `v2.5.0`, `v3.0.0` and `v3.0.1` exist on this Mac only, on `legacy/main` commits, from the versioning that was dropped for 1.x. The published repo has none of them.
- `daisy-convertor.spec` and `daisy2telmi.spec` are written by the build and gitignored; they are not tracked. `build/` and `dist/` are build output.
- Tracked files hold no host, user, password, token or private key: a `git grep` over the Debian box's address and credentials, the token's account name and an OpenSSH private-key header returns nothing.
- `stories/`, `_00_La reine des pirates_fffffd-19d14f92f57/` and `Rachel-Corenblit-Wesh-la-fee.zip` were deleted from disk; they were gitignored and never tracked. `manual.md` names the packs it was verified against that are not in the repo.

## The 1.8.6 review: what a pack keeps, and what the preview draws (tasks #67, #68, #69)

- **#67** — `gui._own_built` asked *every* chapter to carry a sound. A Telmi interactive story has stages that only offer a choice and carry none: `Telmi Interactive_07_Le tresor de Calico Jack_ffffff-192f7bb6d02.zip` reads 395 chapters, 283 pictures and 298 mp3, and answered False, so both keep-original ticks opened off. It now asks whether *any* chapter carries one.
- **#68** — one rule, `images.picture_fit(source, target, own)`: a picture the pack carries fills the screen it is drawn onto; a picture named in the user's place keeps the frame's crop, and among those only one that is a player's own scene is reshaped (`screen_fit`). `write_cover(..., own_pictures=)` carries it to the cover and the title image; each part's own picture was already drawn that way. `cli` answers it with `own_front = carried or shipped is not None` — a story pack's own cover, or the print cover the pack ships among its files. `gui._cover_is_kept(cover)` asks `_cover_request` the same question the converter is asked, so the frame draws the fill the card will get, and the drawn cover is cached against it.
  - Why the 1.8.6 review missed it: #38 and #59 put the rule in `images.screen_fit`, which was used only inside `write_cover`'s `framed`. The preview goes through `images.cover_fit`, which has its own `fit` argument and was never given one. The two paths were never joined.
  - The resolution was already the destination's own: `title.png` and the cards at the player's scene size, `cover.png` at its cover size (104×136 Flam, 320×240 Lunii, 640×480 Telmi), and the preview frame is the target screen's width.
- **#69** — written in `4d0447c`: `settings.machine_language()` reads the record the desktop itself wrote — `~/.config/user-dirs.locale`, `~/.config/plasma-localerc`, the AccountsService account record — ahead of `/etc/default/locale` and `/etc/locale.conf`, which the installer leaves where it put them. **Options** prints `Machine: <language> (<source>)` under the language box.
  - The box answers French everywhere: `~/.config/user-dirs.locale` is `fr_FR`, `/etc/default/locale` and `/etc/locale.conf` are `LANG=fr_FR.UTF-8`, and the session's own `LANG` is `fr_FR.UTF-8`. Its `~/.config/daisy2telmi/config.json` held `language: en`, `language_chosen: true`, `written_by: 1.8.6`.
  - The pin survived `4d0447c`: `gui.py:6089` keeps a `language_chosen` already in the file, and the re-ask rule read the file's own `written_by`, which every later save rewrote to the current version. A flag inherited from a pre-1.8.5 file was therefore honoured forever.
  - The rule now reads provenance instead of a version: `settings.save` writes the machine language the saved language was picked against (`language_machine`, only when the machine actually answered), and `settings.load` re-asks when `language_chosen` carries no such record. `LANGUAGE_CHOSEN_SINCE` and `_written_before` are gone.
  - Proven on the box's own file: read through the fixed loader with the box's own `LANG` it gives `fr` and clears the flag; the same file read through `a3501a2`'s loader gives `en`.
- The page had the same rule to gain, beside #52's tick: `web/cover.js` carries `screenFit` and `view.fit`, but nothing there said which picture is the pack's own. `fab3ab9` puts it in.
  - `cover.pictureFit(picture, target, own)` is `images.picture_fit`. `convert.buildStoryFiles` asks it per picture: a part's own ground fills, a part that fell back to the cover is filled the way the cover was chosen, and the cover fills when it is one the pack ships among its files.
  - The page answers the two questions `cli` answers. `coverCarried` is `carried` (each part keeps the picture its own card carries); the new `coverOwn` is `own_front` (the cover in force is one the pack carries itself). `setCover` takes both, and `suggestCover` answers them from `carried ?? inPack(entries)`, the same pair `cli.py:1034-1045` reads.
  - `cropView()` gives the crop frame the fill `gui._cover_is_kept` gives its own, and `moveFocus` measures a drag against it, so a cover that fills the frame leaves no room to drag in.
  - Tests: `crop.test.mjs` draws a 600×300 pack picture onto a 320×212 Flam screen and gets 320×212 with no band left; `converter.test.mjs` builds a story over the same picture as the pack's own cover (7 pictures, all 320×212) and as one named in the user's place (all 320×213). The existing "a ground drawn for another player's screen" test changed: a 600×400 ground kept from a pack is now stretched to 320×212, where it was cut to 213.
- `images.ground_frame`'s other half followed in `9cee715`: a picture that is none of the players' screen sizes and smaller than the screen keeps its own size on black.
  - `cover.groundFit(picture, scene)` is `ground_frame`'s test. `convert.groundView` asks it for a part's own ground only, never for the cover — the way `ground_frame` is called only for `own[index]`, while the cover cut goes through `framed`.
  - `cropRect` knows a third fit. `keep` takes neither scale (`_scale_chain`'s `factors = ["1","1"]`), leaves zoom asking for nothing, keeps `aspect` multiplying the horizontal scale only, and holds the frame in the middle of the room whatever place was asked for (`_crop`'s `focus = (0.5, 0.5)`).
  - `drawCover` paints that room `#000` instead of the card's band: `_crop`'s `ink=(0,0,0)`. The room belongs to the screen the story drew on, not to the card drawn over it.
  - A 104×136 Flam ground onto a Telmi card is kept too, at 104×136 on black, where the page grew it six times over. `ground_frame` asks the same question of every scene, and a 640×480 Telmi screen is bigger than a 104×136 picture.
  - Tests: `crop.test.mjs` draws one at 104×136 in the middle of a 320×212 screen with `#000` around it; `converter.test.mjs` builds a Flam story over 104×136 grounds (12 pictures, all 104×136, all on black, none on the band) and over a 400×500 one (all 320×212). `canvas-stub.mjs` now records the colour each filled rectangle was painted in, beside the rectangle itself.
- Open question, found while joining the two paths: `_cover_request` leaves a cover picked with the browse button unnamed, whatever pack it was picked for. On a story pack that is what keeps each part's own picture; on a pack that carries no picture of its own it names nothing at all, and the cards are drawn without a picture. Naming it only for those packs is one line, and it changes what the browse button does.

## Done since the last notes

| Commit | |
| :--- | :--- |
| `cbe0678` | `ombres_run.py` reads the `canvas` its job hands it (the cover was being cut at the wrong size), plus the `symtable` test over every script the app runs in another Python |
| `bc7089a` | a `windows-exe` step that installs the cover tools and draws a cover in the built app |
| `d7ceed7` | names the interpreter that step installs into (it failed: the setup step installs its own Python, so the build interpreter is not dependable in later steps) |
| `0234f76` | `--install-cover` on the CLI, so the installed exe installs the cover tools through the app's own Python search; the Windows step now asks the installed exe, and checks the drawn cover at 320×240 with the cover venv's own interpreter |
| `3684ef3` | the 1.8.4 state, written down |
| `0e910f0` | a pack whose parts carry nothing but their own headings is read once, not twice, when its language is guessed |
| `d868d32` | a folder this user cannot read is not a mounted card — **Send to the Flam** wrote nothing and logged nothing |
| `0e0cc4b` | the language pinned on **Story language** outranks the pack's own reading, and the Display preview follows it |
| `74a5eba` | the machine's own language is asked again unless one was ever picked; `LANGUAGE_CHOSEN_SINCE = (1, 8, 5)` in `settings.py:254` re-asks a file written by an older version |
| `db049cd` | the extract length is asked inside the sentence **Play the first** [box] **seconds of the part**, and the whole line is put away for every card that plays no opening; the web page puts it away the same way |
| `04d9f2c` | 1.8.5 |
| #394 | **Send to the Merlin**: `merlin_device.py` writes the export onto a mounted card — the media at its root, our records renumbered above the card's own and hung under its root, `playlist.bin` replaced under a `.new`/`.bak` pair, `sleep.cfg`, `wifi.cfg` and `default` never touched. `--install-merlin`, `--merlin-mounts`, the window's mount folder, and the words in all ten languages |
| `7b463c1` | each part of a converted story keeps the picture its own card carries |
| `dbf90d7` | an autoplayed part carries its autoplay into the Flam pack |
| `e88753f` | a move naming one part goes straight to that part, instead of becoming the chapter menu with that part preselected |
| `c09e52e` | the Flam pack begins on the part its start names, and its gauge counts every part the pack reads aloud |
| `ec6a29e` | **Send to the Flam** / **Send to the Lunii** mount the card the moment sending is asked for, as the command line already did |
| `c5110fc` | keeping the cover switches the OSD lettering off, in the window and on the command line; a pack that already carries a card and a sound for every part opens with both keep-original ticks on, and `_pack_pictures` stops counting the story's own cover twice |
| `67dcf5a` | each card is drawn by Pillow over a cover decoded once, instead of one ffmpeg `overlay` per card: 46.7 s → 34.0 s for the Calico pack's 276 cards, and the cards keep the colours they were given |
| `9fee4c4` | a job kept in the jobs list carries the card the window was sending to, and the batch now passes the cover, cover-sound and scene choices it already wrote to the file; a job whose card is not in the machine is said so and the batch goes on |
| `3c7e97f` | **Test the story** plays the pack it already built when nothing changed since the last test, the way **Save** already did |
| `a19dc80` | **TTS Engine** and **Voice** moved into the Audio card's **Chapters cards** column, with the missing-voice line beside them; the engine choice and its handlers moved from the window to the audio page, and a shadowed duplicate `_show_voice_warning` went with them |
| `c53cb39` | the Lunii export says how many items and stages it dropped instead of dropping them quietly, and a real `.plain.pk` installed onto a fake Flam card is proven to carry the story's graph and its item's picture, with the story listed |
| `38933d8` | the red missing-voice line moved out of the **Advanced** fold onto the open Audio card, and only shows when the run would really fall back off Piper; a run that would fall back now asks first and points at **Audio > Advanced** |
| `abe64f9` | a chapter's HOME replayed that chapter for ever — the card node chains back into it — so the Start menu, the chapter list and the inventory were unreachable; `homeOf` now follows the card's chain |
| `2a3186d` | the Flam graph names its controls `ctrl`, not `control`: every Flam part read back as autoplay |
| `52fc640` | opening a mounted Flam card, or one of its `str/` folders, reads the story back through that card's `.mdf` keys into the same `StoryPack` the conversion wrote |
| `67ad087` | a part with no picture of its own, and words the font cannot write, took the unlettered cover and read on the card as the story's first screen; the card is now the fallback |
| `868feec` | a screen hidden behind a chapter — HOME instead of OK — survived a conversion: the reader appends each Back-only stage as a hidden part, the builder gives it no card and no place in the chapter menu |
| `569c351` | the same hint on the web page, and its chapter menu counts only the visible chapters |
| `5204026` | a story laid out in Telmi Sync Studio keeps the picture its own stage names; the reader dropped `s3.png` as if a converter had drawn it |
| `8615420` | the web export's graph, chapter pictures and Lunii wheel match the desktop's; the two `.plain.pk` are now byte for byte the same |
| `8d1c31c` | `backup` reads a Flam story back decrypted and drops the `key` file, so the pack carries no serial: it converts onward with no card in sight and `install` re-keys it for whatever card takes it back. `--backup-flam MOUNT DEST` runs it over the card |
| `2c86e80` | the same backwards for a Lunii: each head deciphered with the shared key, `bt` left out, the pack named after the folder the card lists it under. `--backup-lunii MOUNT DEST`, plus `stories()`, `free_space()` and `is_pack()` for both cards |
| `74235a7` | a **Stories list** button beside the two format boxes, drawn only while Flam or Lunii is the format: a tick per story with its name, uuid and size, the space left on the card under them, **Save packs**, **Backup the Flam** / **Backup the Lunii** asking once, and **Send a story** taking a pack off the disk and refusing one that does not hold that card's required files |
| `194077c` | `web/card.js` writes the card itself — the same `.mdf` keys, key file, ciphered heads, `bt` cut and story list as `flam_device.install` and `lunii_device.install`; the archive list gains **Send to the Flam** and **Send to the Lunii**, and a browser that cannot be asked for a folder says so and downloads the pack instead. `tests/web/card.test.mjs`, `aes.test.mjs` and `tea.test.mjs` hold it to the same vectors as the Python card tests |
| `5e11a4c` | the README and the manual stop saying a browser cannot write onto a card; the two limits that remain (no disk usage, no rename) are written down, the parity exceptions lose the two sends and gain **Send to the Merlin**, and the Lunii `bt` line is corrected to the card's own `.md` key |
| `64862e9` | a story pack read back in keeps the parts that say nothing — a picture, an inventory change, a wheel — and the choices that lead to them; such a part gets no MP3 and its stage names no `audio`, and the MP3 playlist and the two DAISY packs skip it, having nothing to put on a track |
| #36 | a pack this tool wrote keeps each part's own picture when it is converted again: `story_reader._stage_picture` no longer drops a scene stage's `sK` picture as a converter's card, so Calico reads back 240 pictures of 395 parts (its source pack's own 240) and a Flam story reconverted to Telmi draws its cards over the story's own pictures instead of over the cover; `web/story.js` mirrors it |
| `8a56821` | one copy of the three typefaces: `web/fonts/` is written by `tools/make_web_fonts.py` from `src/daisy2telmi/assets/` and is no longer tracked, the `test` and `web` jobs run the script, and `tests/test_make_web_fonts.py` holds the two sides to the same three names — 9,5 MB untracked |
| #57 | `story_names.py` fetches the two lists the stores answer with — the Lunii catalogue, through `server-auth-prod.lunii.com/guest/create` and `server-data-prod.lunii.com/v2/packs`, and the community list `o-daneel/Lunii.QT` keeps at `res/unofficial.json` — once at the window's first start, merged into `story_names.json` under the data folder. `flam_device.stories` and `lunii_device.stories` name each story from it, in the interface language where the store sells one for it; a uuid neither list knows is **Unknown story**. **Options** gains a **Story names** section: how many names the machine holds, when they were last read, and **Update the story lists** |
| #37 | a Flam pack's chapter book holds its parts, not twice as many entries: `build_nodes(card_role=...)` marks every card `role = "title"`, `build_story` passes it for a Flam player, and the launcher — which already left a title out of `totalChapters` and out of the gauge — stops counting the card beside the part it announces. The gon pack's `totalChapters` goes 12 → 6, the epreuve's 18 → 9. `web/telmi.js` and `web/convert.js` mirror it, and re-running `tools/make_web_flam_fixture.py` found the page missing `79279e3`'s opening action: `opening()` in `web/flam.js` mirrors `_opening`, so the page's pack no longer opens on a wheel of every chapter |

| #58 | `web/names.js` is the browser's copy of `story_names.py`: the same two lists, the same guest token, the same merge order, held in `localStorage` under `daisy2telmi.story_names`, read once when the page opens and asked again only by **Update the story lists**. `names(language)` picks the store's locale for the page's language where it sells one. Read live from the page: 605 names from the Lunii store, 688 from the community list |
| #48 #49 | a **Stories on a card** section on the page: **Read the card** asks the browser for the card's folder, `cardMachine()` tells a Flam from a Lunii by the `.mdf` or the `.md` at its root, the list ticks each story with its name (from the card, or from the two lists), its uuid and its size, **Save the ticked stories** writes them out as packs into a folder the browser is asked for, and **Send a pack onto the card** installs a `.pk` picked off the disk onto it, refusing one named for the other machine |
| #64 | `yoto.py` reads the export a Yoto card's servers gave back. `detector` calls a folder holding `data/card-data.json` — or its `resolved-` or `simplified-` copy — beside an `audio/` folder a story with layout `"yoto"`, so `open_pack()` and the window take that folder or its `.zip` like any other pack. Each chapter becomes one part, its audio the file named after its key: one clip per track, and the stripped export, which lists no tracks, matched on the chapter key. The card's `languages`, `author`, `slug` and `cardId` go on the book, its `cover/cover.png` is the pack's cover, and its 16×16 chapter icons are left out — they are the player's display art, not scenes. An interactive card's `onLhb` / `onRhb` / `onEnd` become the part's choice, its `stop` the end of the story, and a part that waits for a button stops autoplaying. `tests/test_yoto.py`: 10 tests, two of them over the user's own card |
| #65 | `--format yoto` writes the export back out — `data/card-data.json` beside `audio/<key>-<title>.mp3`, the cover in `cover/`, zipped as `<name>-yoto.zip` — with deterministic ten-character chapter keys, the hidden and empty parts dropped through two `renumber_targets` passes, a words-only part spoken by the run's TTS, and `next` folded onto the card's three moves (`onLhb`, `onRhb`, `onEnd`), `playbackType: interactive` and the player's own chapter and track skipping switched off only when a chapter really offers a choice. `--send-yoto [CLIENT_ID]` then puts it on Yoto through `yoto_api.py`: the device flow, the token kept at `0600` under the data folder and refreshed from then on, one upload per chapter's sound, its transcode waited for, the cover put up as the raw PNG, and one `POST /content`; `--yoto-card CARD_ID` updates a card that is already there. `tests/test_yoto_export.py`: 16 tests, `tests/test_yoto_api.py`: 14, every Yoto call answered by a stand-in |
| #52 | **Show the text in UPPERCASE**, a tick under **Show the text** in the Display card: `captions_upper` in the settings and the job file, `--captions-uppercase` / `--no-captions-uppercase` on the CLI. `images._uppered` changes the case *before* the sentence is measured — capitals are wider, so the size a screen holds is found by measuring what is actually drawn: the gon caption goes 59 px over 5 lines to 49 px over 7. Arabic and Chinese have no case and answer themselves. The tick is live only while a sentence picture is being drawn; the journal writes `--captions-uppercase` only on a line that writes `--captions`; the ten locales carry the label. `tests/test_images.py`, `tests/test_telmi_builder.py`, `tests/test_jobs.py`, `tests/test_gui.py`, `tests/test_integration.py`. `befc6fb` puts the same tick on the page: under the words tick, live only while a sentence picture is asked for, kept under `daisy2telmi.captions_upper`, and carried into the build cache key and the build options. `uppered(text, upper)` in `web/cover.js` changes the case before `captionFit` measures, and `convert.js` passes it only when a caption is being drawn at all. `tests/web/crop.test.mjs`, `tests/web/converter.test.mjs` and `tests/web/page.test.mjs` hold it |
| #67 | a story pack's silent stages no longer stop it being kept as it is: `gui._own_built` asks whether *any* part carries a sound rather than whether every one does, so Calico Jack opens with both keep-original ticks on. `tests/test_gui.py`: two tests over a book whose parts speak, or keep silent |
| #68 | `images.picture_fit(source, target, own)` is the one answer both sides use now: the picture a pack carries fills the screen it is moved onto, a picture named in the user's place keeps the frame's crop. `write_cover(..., own_pictures=)` and `cli`'s `own_front` carry it into the pack, `gui._cover_is_kept` into the preview, which caches the drawn cover against it. `tests/test_images.py` reads `title.png` back — kept, a 300×900 picture's top and bottom bands are still on a 320×212 screen; named, only the middle band is — and `tests/test_gui.py` reads the Flam preview |
| `109b9a9` | a story the Flam's own store sold is read back off the card. `Cipher` holds one story's key and IV; `story_cipher` picks them per folder — the 32-byte `bt` the folder carries (key its first half, IV its second) or the card's `.mdf` keys when it carries none — and `unpack`, `backup` and `stories` read through it. The graph check asks for `main.lua`, which every Flam story holds, instead of `script/nodes.lua`, which only this tool writes. A `bt` that is not two blocks is refused by name. `tests/test_flam_device.py`: 101 |
| `0d8d9f3` | `PACK_SUFFIX` in both pack writers: a name typed out with `.plain.pk` already on it is given one tail, not two, and keeps the story's own digest. `save_name` names a story by its own title — or the name a story list gave it — with the four bytes of its uuid; `backup` takes a `name`, and `--backup-flam` / `--backup-lunii` pass the title the card's list carries |
| `5d95c71` | the **Stories list** window: a tick under the list checks or unchecks every line at once and keeps step with them; **Save packs** is **Save selected**; saving one story is asked as a file whose name starts typed with what the card suggested, under the folder it is written into, and an empty name is refused where it was typed; every answer — what was written, the first story that failed, and a fault no one named — now lands on the line under the list, and `_guard` reports a fault the card modules never named instead of ending the job with greyed buttons and no word said. `tests/test_gui.py`: 406 |
| `82f77a8` | the **Stories list** window shows the card working: **Save selected**, **Backup** and **Send a story** spin the wheel at the end of the button row until the job answers; the line under the list names the story being saved (`Saving X (3 of 8)`, or `Saving X` for one) or the pack being sent; the journal gets one line per pack written and one per pack sent. The worker thread only names what it is on — `("saving", name, index, total)`, `("pack", file)`, `("sending", file)`, `("sent", folder)` — and the window puts the words on, because a Tk variable read off the main thread raises `main thread is not in main loop`. `tests/test_gui.py`: 416 |
| `a77c714` | the window takes a pack dropped on it: `drop_target_register(DND_FILES)` and `dnd_bind("<<Drop>>")` on the Toplevel — tkdnd puts both onto `tkinter.BaseWidget`, so a plain Toplevel answers — with a line under the list saying so in the ten locales. Several packs go onto the card one after the other; one the card cannot take is refused with `stories_wrong_format` and offered to the jobs list only when it is the only thing dropped. Without tkinterdnd2 the window is drawn as before. `tests/test_gui.py`: 423, 2 skipped |
| `b8f1d96` | #75 on the page: one tick above the list checks or unchecks every story at once and keeps step with them; the save button is named for the selection; saving one story is asked as a file already typed with the name the card suggested, and an empty name is refused where it was typed |
| `0920f9e` | #78 on the page: the card's three buttons are held while it works, the line under the list names each story as it is copied (`Saving X (3 of 9)`), the journal gets one line per pack written and one per pack sent — naming the folder the card wrote the story under — and the report a job ended with is held against the next redraw. A band under the buttons takes a pack dropped on it, several go on one after the other, and one the card cannot take is refused on its own; `sendCardPack` became `sendCardPacks`. Six keys carry the window's own words in the ten locales |
| #74 | to read: the 51 Lunii-layout folders a Flam card holds — see the card census below |
| `9303f0e` | #83: a story the store sold is opened by any `bt` its card holds — each folder's own key first, then the card's `.mdf` keys — and a story no key opens is refused by name before anything is written, instead of crashing the rewrite |
| `0625f2c` | #84: a scene the store shipped as a `.lif` is decoded to a PNG before the cover models are asked for it, so a store story's own pictures no longer stop the redraw |
| `b628b7d` | #85: keeping the pictures a pack carries and redrawing them are one choice in the window, which writes one of `--cover-original` / `--cover-scenes`; the CLI refuses both at once |
| `199a473` | #86: the wheel turns while a pack is read — its title, its parts, its own cover — and while the story teller window reads its card, with the buttons greyed for the length of that read; a job's report is carried through the re-read so the line under the list keeps saying what the job wrote |
| #87 | **Open Story teller** stands under **Open a pack**, on its left edge, carrying the app's own mark (`icon-18/22/26.png`), drawn whatever the output format is and greyed where no card can be read; the window it opens is named for the machine rather than repeating the button's words. The two columns of **Audio → Advanced** now follow the card's width. `tests/test_gui.py`: 428, 2 skipped |
| #88 | every file list opens in the folder the last one ended in — the list that opens a pack included, which no longer asks for the Options folder first. That folder is where the first list of a fresh install opens, and the ten locales say so |
| `09ac3a8` | #90: a store story's cover is the picture its title screen names, not one guessed from the names under `img/` |
| `5f6bdbf` | #89: a choice option's own picture becomes the chapter it offers — `story_reader._card_pictures` follows the card chain to the part it lands on, where that picture is, instead of taking the story's one generic title card for every branch |
| `fc512d7` | #89: a picture that is none of the players' screen sizes is laid at the size it was made at, in the middle of the card's field; a picture that is another player's screen is still grown to fill this one |
| `5730ea4` | #89: the choice screen's label moves above the picture and grows to 20 px when it fits 296 px of width — the store's choice screens are about those words. `web/flam_runtime/` carries the same `image-choice_1_0_0.lua` (`7024fc2`) |
| `188f8eb` | #91: a `.lif`'s transparent field is laid over black wherever one is read for a pack. The store leaves a near-white colour under its transparency — 159 of one story's 262 pictures — and a player that flattens it shows a white field where the store drew none. A part's own picture kept at its own size keeps the black room the story drew it in, rather than the card's field |
| #92 | the cover lookup has a ceiling: `covers.BUDGET = 12.0` seconds for the whole lookup, every ask given only the seconds left to it, and the four services stop being asked once they are spent. Against a stand-in that spends every ask's `TIMEOUT = 8.0`, the stalled lookup went from 64 s of nothing to 12.0 s. `tests/test_covers.py`: 26 |
| `44265e0` | #94 on the page: `web/lif.js` lays a `.lif`'s transparent pixels over black, the ground the Flam itself draws them on |
| `0d1fdc6` | #95 on the page: `BUDGET = 12000` in `web/covers.js` covers the whole `findCover`, each ask given only the seconds left to it, and the four services stop being asked once they are spent |
| `5331a1c` | `captionsOn()` was called by the page's build cache key and its build options with no definition behind the name — `6e4685a` deleted it — so every build threw a `ReferenceError`. The definition is back, and `tests/web/page.test.mjs` now reads `app.js` with its comments and string contents taken out and fails on any call whose name the page neither declares nor imports |
| #96 | the deb asks the machine for nothing: `tools/make_deb.py` no longer writes `Depends: ffmpeg`, because the binary it installs carries ffmpeg and espeak-ng inside it. `beta19`'s deb, rebuilt with it, installs on a clean Ubuntu 22.04 that has no ffmpeg, and re-encodes a WAV pack to 44100 Hz, 1 channel, CBR 128k there. `beta14`, `beta15` and `beta18`'s debs still carry the old line. `tests/test_make_deb.py`: 8 |
| `bead252` | #82 on the page: `web/flam_store.js` is the copy of `flam_store.py` — the sticky tokenizer, `_functions` / `_screen` / `_create`, the `Graph`, `readGraph` — and `RUNTIME_SCRIPTS` holds the 34 player modules the card ships beside the story, checked against `web/flam_runtime/runtime/manifest.txt` and the files in `web/flam_runtime/runtime/script/`. `web/story.js` names the layout `flam-store` for a pack carrying `info.plain`, `version` and a `main.lua` with no `script/nodes.lua`, reads it through the `graphStory` a `plain.pk` already uses, and takes the cover from the picture the story's own title screen names. Two shared functions were behind the desktop: `cardPictures` now follows the chain past a title card to the part behind it, and the Lunii archive passes its cover node as the opening stage. `tests/web/flam_store.test.mjs`: 16 tests on the fixture `tests/flam_store_story.py` writes, one of them writing the story through `buildStoryZip` and `buildFlamPk` and reading the `.plain.pk` back as a `plain` story with the same 5 chapters, its inventory and its item grant |
| #50 | low priority, the user's word 2026-12-12. explored, nothing built. The page has no speech of its own: `buildStoryFiles` refuses a pack whose parts carry no sound ("the desktop app speaks their text instead"), and `web/mp3.js` only counts, cuts and joins MP3 frames — the page has no encoder, and WebCodecs `AudioEncoder` is not Baseline. Two routes run in a tab on the page's own plain-module layout. **`piper-plus`** (npm `piper-plus` + `onnxruntime-web`, MIT, 251 stars, pushed 2026-12-11): 8-language G2P with its own rule-based French, no espeak-ng, importmap from unpkg (its WASM G2P is ~60 MB and jsDelivr refuses files over 50 MB), `synthesizeStream` handing a `Float32Array` per sentence, `toWav()` PCM 16-bit mono at 22050 Hz, models cached in IndexedDB, WebGPU with a WASM fallback. **Mintplex-Labs/piper-tts-web**: the rhasspy Piper voices in WASM, kept in OPFS — 44 stars, last pushed 2024-08, no licence file. The desktop already offers the seven `rhasspy/piper-voices` French voices (`fr_FR-upmc-medium`, `siwis-medium`, `siwis-low`, `tom-medium`, `mls-medium`, `mls_1840-low`, `gilles-low`); `fr_FR-siwis-medium.onnx` is 63.2 MB. The length is the hard part: piper-plus's own six-runtime benchmark gives WASM RTF 1.46 / 0.37 / 0.115 for short / medium / long text, so 15 h of audio is 1.7–5.5 h of synthesis in a tab, and its published models are Japanese-first. A story that long cannot be spoken in one sitting: it needs one file per part, cached under the voice and a hash of that part's text, so a reopened page speaks only what is missing. The MP3 half needs a JS encoder — `lamejs` 1.2.1 (npm 2021-12-02, LGPL-3.0, a LAME port, 906 stars), which asks to be credited as LAME and linked to lame.sourceforge.net |
| #93 | the pack in `~/tonies` is a Yoto card export, not a Toniebox pack: `cardId`, `trackUrl` written `yoto:#…`, its cover on `card-content.yotoplay.com`, a personal `creatorEmail`. `find_story` names it `yoto`, and the CLI converts it to a Lunii pack — 26 chapters, 26 spoken cards, its own cover, the greys for the Lunii — read from the extracted folder and straight out of its `.zip`. Its 26 per-chapter icons are 16×16, so drawing the cards from the cover is right. A Toniebox rip is a plain folder of audio with no table of contents, which the converter refuses (`no table of contents (ncc.html or *.ncx) found`); no Toniebox layout was found to read, so no reader was written |
| browser probe | the page's drawing was run in a real browser for the first time — Chrome for Testing 159 headless, driven over the devtools protocol against a local static server, drawing a plain red picture through `cover.coverPng` onto a 320×212 Flam card and reading the pixels back. `keep`: 14144 picture pixels — 104×136 — in the box from (108, 38) to (211, 173), and 53696 `#000` around it, painted rather than left transparent. `stretch`: all 67840 picture pixels. `crop`: all 67840. `crop` at zoom 0: 424 `#4e5c7a` — the card's band, not black — so `KEEP_FIELD` reaches no other fit. `groundFit` answers `keep` for 104×136 onto 320×212 and `stretch` for 600×400. The harness is scratch, not in the repo: `chrome-headless-shell` hangs inside `convertToBlob`, the full Chrome binary does not |
| `71e13c2` | `installLunii` on the page opened the card's story folder before it ciphered anything: `removeEntry` took the story the card held off the card, and an entry that failed in `cipherHead` — a `si.plain` under the 8 bytes XXTEA needs — threw halfway through the new folder, whose own catch took that away too, leaving the card holding no story. Every entry is ciphered into a plan first now, and the card is touched only once every byte it is asked to hold exists. A browser cannot stage a folder and move it into place the way `flam_device.install` does: probed in Chrome for Testing 159, `FileSystemDirectoryHandle.prototype.move` is undefined and `FileSystemFileHandle.move` throws a `TypeError` on a name that crosses a folder, so the swap cannot be atomic here. `tests/web/card.test.mjs`: 36, one new — the card's story folder is still there, with its own bytes, after a pack whose `si.plain` is 4 bytes is refused; that test fails on the file as it was (`Error: no folder D5E6F708`) |
| `c08e50a` | #100 on the page: `saveFlamStory` decides as `flam_device.backup` does — a story folder holding `script/nodes.lua` was written by this tool and is copied file for file, one that does not is handed to a `rewrite` or refused by name. Its own `main.lua` and `script/story.lua` call the 34 player modules only the store's card ships, and `installFlam` accepts any pack, so the copy path could carry a story off one card onto another where it would run nothing. `rewriteFlamStory` in `web/flam.js` is the copy of `_rewrite_pack`: `flam_store` reads the store's screens into `script/nodes.lua`, the story is built again with `carried` and `coverOwn`, `cardAudio` answering null for every part (`cover_audio_original=True`), and `cardLabel` from the caller, so the cards are lettered in the page's language. `stories_rewriting` in ten languages. `tests/web/card.test.mjs`: 35; `tests/web/flam_store.test.mjs`: 17, its export test now runs through `rewriteFlamStory` on real `.lif` pictures at the sizes the Python fixture gives them |
| `b0b4dd2` | #83 on the page: `web/card.js` gains `cardKeys` (the card's `.mdf` keys plus every `bt` its story folders hold, each named once) and `readsAsText`, and `storyCipher` asks the folder which key it was written with — the one that turns its `info` into text, the folder's own `bt` first — naming the refusal when none does. `flamStories` reads the keys once for the card and holds its try around the cipher, so a folder no key opens is still listed, named from the story lists. `saveCardStories` saves each ticked story on its own, logging and skipping one the card cannot open, the way `gui._backup` does. `tests/web/card.test.mjs`: 34, two new — two store folders where only one keeps the `bt` both were written with (the sibling opens on it, and saves as `Le_Louvre.flam.99887766.plain.pk`), and one written on a key the card does not hold (listed by name, refused by name) |
| `b4ee278` | #101 on the page: `web/card.js` ports `merlin_device.install`. `merlinMenu` — a `playlist.bin` at the root holding a `KIND_ROOT` record, or the folder is not a mounted Merlin; a file that is not whole records is not a menu either. `merlinMedia` — flat names only, the device's own three refused whatever their case, a stem over `MAX_NAME` refused. `joinCard` — our records renumbered above the card's highest id and hung under its root, `order = under + joined` for those under the root, the root's `children` bumped; `alreadyOnTheCard` installs a `--merlin-merge` export as it stands. `writeMerlinPlaylist` — a browser cannot write under a spare name and rename it in, so the card's own bytes go down as `.bak`, the new menu is written into `playlist.bin` itself, what comes back off the card is compared with what was written, and a card that answers something else gets its own menu back out of the `.bak`; a card that refuses the write keeps its menu and loses only the spare. Media written before a menu that failed is taken back off the card. `cardMachine` answers `merlin`; the panel asks a Merlin card for a `.zip` and not a `.pk`, `packMachine` names a `…-merlin.zip` for the Merlin, and `stories_no_readback` in ten languages says the card is a send target only — as it is in the window (`gui.py:80 CARD_STORIES`). `tests/web/card.test.mjs`: 53, 17 new, on `tests/test_merlin_device.py`'s own fixtures; `tests/web/page.test.mjs` gained the Merlin assertions. The page was loaded in Chrome for Testing 159 headless against a local static server: no console error, `#stories-pack` present and disabled with no card |
| `a9531ac` | the Intel mac leg's blocker, named from the job log: `brew install ffmpeg espeak-ng` on `macos-15-intel` upgraded ffmpeg's own dependencies from source — xz (1 min 52 s), then cmake 4.4.3 → 4.5.1 (`./bootstrap` 11 min, `make` still running when the job was cut at 45 min). `HOMEBREW_NO_INSTALL_UPGRADE` and `HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK` are set on that step. Not pushed: only a runner can prove it, and publishing `v1.8.7`'s five assets then needs the tag moved onto a pushed commit — the user's call |
| `84b470e` | #102: the page's archive box gains **Send to the Merlin**. `SEND_NAME`/`SEND_ARCHIVE` carry `send-merlin` → `merlin`, `installOnCard` answers `installMerlin`, and `fmt_send_merlin` joins the ten page dictionaries with the words `i18n.py` already holds. The box was put away for a Merlin (one name); it now holds *Merlin (bêta)* and *Envoyer vers le Merlin*, and the Save button takes the second. Chrome for Testing headless against a local static server: the two options, the button's name, no console error |
| `619bf40` | README's format rows name the three device sendings, the Merlin archive box's second name, **Options → Merlin folder**, the Merlin card's `playlist.bin` marker and the page's Merlin sending; the manual's Merlin section says what the page writes and how it replaces `playlist.bin` behind a `.bak` where no rename exists; the browser note names three sendings and both in-place writes; the manual's counts are the ones this run answered — 1295 Python outside `tests/test_gui.py` (1292 pass, 3 skip), 430 in it (428 pass, 2 skip), 468 browser (467 pass, 1 skip). `web/card.js` names `merlin_device.py` in its header |
| `19dad47` | **Test the story** was offered for a Merlin export on both sides and dead-ended: the window logged `ERROR: the test wrote no story to play` (`emulator.find_story` answers None for a folder holding `playlist.bin`), and the page's player threw `no nodes.json, story.json, script/nodes.lua or ni inside`. `cli.py` names `NO_GRAPH = (*NO_CARDS, "merlin")` — the four formats written without a card plus the one whose story is a flat folder whose menu lives in `playlist.bin`; `gui.py` greys the button with it and `app.js` hides its own with the page's list. The cover frame, the crop knobs, the cover line and the card text stay for a Merlin — its pictures are still cut to 128×128 — which `tests/test_gui.py` now holds beside the disabled button. The manual's Merlin section says the same. Gates: 1292 passed, 3 skipped outside `tests/test_gui.py`; 429 passed, 2 skipped in it; 468 passed, 1 skipped for the browser modules |

| `ab1b215` | the notes for the **Test the story** corrective, before its code |
| `05d86c9` | beta18/beta19's `ERROR: could not read title.lif: ffmpeg exited 1 … Invalid data found when processing input`: a Flam backup names `img/title.lif` as its cover, the window copied the launcher's run-length file into its own picture folder unchanged and handed it to ffmpeg. `covers.lif_pictures` names them apart from `pictures` and `_pack_pictures` redraws each into a PNG on the way in, so the preview, the crop frame and ffmpeg all open it; the pack's 42 cards become countable pictures, which puts the "a card per part" choice back in the Image options. One that will not decode is logged and skipped. `tests/test_covers.py`: 27 |
| `08186ab` | the Zoom row's percentage was a `ttk.Entry` beside step knobs; it is the label the two buttons write now, as the Ratio row does, and `_type_crop_zoom` is gone |
| `0d2791a` | a story built in the Telmi studio titles 415 of its 416 stages with their own ids (`s1`, `s420`, `a170`); read back those ids became the chapter menu and a Flam showed 276 graph names mixed with the questions they were never meant to name. A part named only by its node takes its place in the story instead, as a studio archive with no part list already does |
| `880f4ac` | the wheel was bound on the canvas holding the cards, and Tk hands a notch to the widget under the pointer first: a notch over a card — most of the window — scrolled nothing. Bound on the window now, giving way to the log, lists, treeviews and sliders Tk already scrolls. `tests/test_gui.py -k wheel`: 11 |
| `e28fe0b` | **Open Story teller** was greyed whenever the chosen archive was not a card format, which says nothing about what is plugged in — and at startup nothing is, which is exactly when it is asked for. It always stands now. Pressing it looks for a teller: the chosen archive's when it is really mounted, otherwise a lone one on the machine; two tellers, or none, opens a window naming each by the folder it was found under and, on Linux only, offering to mount what the desktop left unmounted. `tests/test_gui.py -k 'stories or teller or plugged or mount'`: 30 |
| `501503c` | the engine handed `progressionManager` the id a stage is reached by, so `chapterView.lua` wrote `s0`, `s420` under every visited chapter; it hands it the words the story put on the stage now and keeps the id in `cb`, where a revisited chapter is replaced by it, so two chapters sharing a name stay two lines. Reverted below |
| `b6e0823` | the reader renumbered a part named after its own stage id but the writer only rejected that id, so another node's id survived onto the card and the launcher printed `s420` as a chapter name. Both ends shared one rule. Reverted below |
| `a188551` `501503c` | both reverted: measured on a pack this tool wrote from a story the **Telmi** store sold, not one the Flam store sold — the reference was wrong, and the conclusion is re-taken from a genuine Flam pack in `501503c`'s successors |
| `0a8b608` | `backup` answers "a pack another Flam can take", which for a store story means rebuilding its screens before it leaves the card — the store's own scripts, the only record of how the story is built, gone by then. `--dump-flam MOUNT DEST` writes each story as a `.store.zip` instead, deciphered and left as the card holds it. The host suite: 1300 passed, 3 skipped |
| `c7332d1` | a story whose parts lead into each other by choice was written as a book — one menu card per part, every move routed through a card — which is the "mix of questions, chapters and etc. in the main menu" of the play test. The genuine store story (L'Hôtel Fantastique, 95 parts, 22 choices) and both Telmi references for a branching pack hold only their scenes: `startAction` names the first, `ok` names the scene a move reaches, no chapter card anywhere; the Flam's chapter book is its own module, reached from **Chapitres écoutés**. `build_story` picks the shape from the story: menu when no part has several targets, scenes alone when one does |
| `f392d14` | the same shape decision in `web/telmi.js`: `buildNodes` takes a menu argument and `buildStoryFiles` passes false when any part has several targets, so a branching story gets no card audio on the web either |
| `eb34d16` | a branching part that brought no picture is written with `image: null`, as the published packs do, instead of borrowing the card picture; the Flam runtime carries the last picture it drew into the screen and into the saved chapter entry, so a `*_suite` screen keeps the picture it was asked over |
| `57b7f4f` | measured on a story the Telmi store sold: the stages a branching action names carry `autoplay: false, ok: true` in 201 of 367 cases, and a part that asks the question ran on to them, resolving all 22 choices of the branching story silently. A part the wheel is scrolled onto waits for OK; a story read as a book is unchanged |
| `37d85a5` | `progressionManager` keeps one entry per label and the store gives all 27 of its chapters one of its own; our packs did not — a part with no words fell back to its stage id and six parts titled 一..六 all sanitised to the same `?` formed one entry, so the Japanese sample counted 1 chapter for 6 parts and its gauge read 100 after the first. The pack writes the part's words as its label, its number when the launcher's fonts cannot draw them, and the number after a label two parts share. `totalChapters` counts the parts reachable across every run: the branching story's 95 count 95 |
| `376f52b` | the web reader never looked at a stage's `control`/`ctrl.autoplay`, so every part it read ran on to the next, and the writer's wheel rule is only half the desktop rule. Measured on a store story: 121 of its 276 parts wait, 50 of them not the target of a choice; the web export wrote 114 waiting stages where the pack says 121 and the desktop writes 164 |
| `ec5bc0f` | the web reader dropped every stage with neither audio nor words — 119 of a store story's parts, and the choices hanging off them (114 branch targets against the desktop's 295). The writer's refusal is right for a text-only DAISY pack this page cannot speak and wrong for a part carrying only its picture, an inventory change or a wheel to scroll through: such a part gets no MP3 and plays its stage alone. Both sides now write 395 stages, 119 silent, over 276 MP3s |
| `db2b316` | `write_cover` takes `cards`, `telmi_builder` passes the story's own answer for a chapter menu and `web/convert.js` pushes `images/m<k>.png` only when there is one: Calico Jack carried 395 card pictures no stage referenced and now carries none, with the 240 its stages do reference still there on both sides |
| `cea2290` | the Flam lists a story under `img/thumbnail.lif` and shows `img/title_card.lif` when it is opened; the rewrite took the title screen's picture, so a rebuilt pack was listed under another picture than the store's. Both sides read the list picture first. The Hotel cover is `img/thumbnail.lif` (104×136, the two children with the hotel behind them), not `img/title_card.lif` (116×120, the children running) |
| `b5328ad` | the store numbers its chapters on the card announcing each: its own list holds those 27 and none of the 95 screens they run through. The rebuild draws a card and a chapter-menu slot for the announced chapters only, names a move to a screen the list does not hold by that screen itself, and opens where the list starts. A pack written that way marks the same parts when it is read back |
| `335cdc5` | #119: the store keeps its items in two lists on two screens and our player has one collection — the malle leads it and the souvenirs follow, each unlocked by the part that hands it over |
| `ca3e2bf` | a move the player picks — one option of a `list-choice`, one arm of a `Condition_*` test — writes the part it lands on to wait for OK; a move the story walks on its own still runs on, and the flag is sticky so a linear move reaching that part later never starts it running. The rebuild's 122 stages go from 66 running on to 29, and none of the 78 entries of its 23 branching actions runs on. The genuine Telmi pack the format is written for mixes both: 221 of 416 stages run on, and its chapter menu's entries wait |
| `a658710` | beta20: AppImage and deb in the `adbuild` container on `ca3e2bf`, newest glibc symbol 2.35; the arm64 macOS image frozen by `build_binary.py` on this Mac and packed by `hdiutil`. Both answered `--version` with 1.8.7 and converted the test pack; the macOS one read the Lunii archive back into 6 clips |
| `840677c` | the desktop copies the cover, unlettered, into `images/play.png` beside the cards; the web export wrote none, so a pack it wrote had nothing for a chapter stage to fall back on. The web Lunii export carries no asset for it, as the desktop Lunii pack carries 7 pictures and none for `play.png` |
| `31829ca` | #120: `--cover-original` is the saved choice on a machine that converts packs this tool wrote, so a pack with no cover of its own stopped the run — found on the Debian machine: `ERROR: --cover-original keeps the cover the pack carries: gon-ruby-mp3.zip carries none of its own`, exit 2, nothing written. The run says the pack has nothing to keep and draws the cover on a plain background, as the web export already does |
| `bb43356` | beta21: the same two Linux builds on `31829ca` and the same macOS image. The AppImage runtime does not start inside the emulated container, so its extracted AppDir was run instead: `--version` 1.8.7, and `--cover-original` on the coverless pack warned instead of refusing; the macOS binary did the same. Both copied to the laptop's `~/daisy/beta21/` |
| `7027412` | #121: `flam_store.js` compared the lowercased script name against a list spelled as the store spells them, so `chapterView.lua`, `image-Button.lua` and `progressionManager.lua` were read as screens and their functions became stages — the page wrote 243 stages, 326 actions and 413 entries where the app wrote 241, 308 and 409, two of them the chapter list's own `addEntry` and the chapter menu's `displayChapters`. Both readers write the same graph now |
| `bdbdcd8` | #122: `image-choice` calls its own picture `title_image` and neither reader looked for that name, so the screens a child picks from reached the pack with no picture and played on a black screen. The store graph goes from 91 stages carrying a picture to 98, the rebuilt pack ships 107 instead of 100, and s17, s19, s34, s35, s36, s37 and s54 hold their panorama — s17 is the B15 corridor with the doors 212 and 220 |
| `71f8a36` | #123: a `Condition_*` screen is a test, not a menu — the store writes `if clef.saved.hidden then … elseif meule.saved.locked then … else … end` and its player takes the arm whose test holds — and both readers flattened it into an ungated list, so the Telmi offered every arm at once. `saved.locked`/`saved.hidden` become a condition on that arm (comparator 2 / number 0 while the item is missing, 4 / 1 once held); a `*_played` mark has no count to gate on and is dropped, and an `or`-joined guard and the `else` arm stay ungated because an action whose every entry fails restarts the story. Gates travel with a part leading to more than one chapter, merged by `looser_gate`. Both readers agree on the genuine scripts: 241 stages, 308 actions, 47 fork actions gating 114 entries, 5 of 95 parts gated — Chambre du fou du roi (60, 76) on Clef dorée, and La piste de luge, Le bois, La patinoire and Le dragon des neiges on item 28. The rebuilt pack writes 122 stages, 127 actions, 182 entries, c70 the one gated action: s60 while the Clef dorée is missing, s76 once it is held |
| `bc741f5` | #124: the interactive packs the store sells leave HOME to the player's own way out — every scene names a `backAction` leading to a silent scene whose OK press opens `backChildAction`, a wheel of chapters each gated on a hidden `progression` counter every chapter sets to its own place, with the first entry left ungated because an action whose every entry fails calls `callback_stories_reset()`. `menu_back` writes that chain for the Telmi export of a story whose player lists its chapters; the Flam launcher keeps its own chapter book and a Lunii archive cannot open a list at the entry reached, so both keep the card under HOME. Reading such a pack back told a card from its part by `home` being null, which the chain breaks — the rebuilt Hotel read back as 122 parts named `Part 1` … `Part 122` instead of 95 with the store's titles — so `_story_stages` excludes the stages the story's own chapter menu holds, `_stage_ops` shares that rule instead of repeating it, `storyStages` does the same, and `_back_stages` leaves the routing scene out. Measured on the rebuilt pack: 123 stages, 129 actions, `progression` at inventory index 31, 27 chapter stages setting it 0..26, `backChildAction` with 27 entries and 26 gated, all 123 naming `backAction`, `validate_nodes` clean, read back as the same 95 parts and 27 titles; the emulator walks it |
| `86219c3` | beta22: the AppImage, the deb and the macOS image built on `bc741f5` |
| `94994f3` | #126: `open_pack`'s archive branch handed a layout-`flam` story straight to the pack builder, a path the folder branch never takes — it looks for the card's `.mdf` above the story first and refuses when none is there. A backup zip of a story folder answered "no chapter with audio or text found", naming a missing chapter instead of the missing card. A zip holding a whole card is read back through its `.mdf` now, and one holding only the story folder says its scripts are read with the card's own keys |
| `ae1a693` | #127: the store's chapter view walks the numbers 1..n and shows the chapter carrying each, so its book order is not the order the story reaches its chapters in; a rebuilt story listed them in story order, putting chapter 17 after chapter 8. The number travels from the store's `chapterData` through the graph, the story reader and the chapter book into the Telmi builder, which orders the cards by it and opens on the start chapter's own slot. A rewritten pack does not carry it yet |
| `e700af1` | #128: the store's item and souvenir announcements write none of their own wording — heading, line, sound and picture are the `notification` fields the story's inventory script fills — and `flam_store` could not read those dotted names, so all 62 of the Hotel's notification screens came out carrying nothing and the story reader dropped them as routing: chapter 1 skipped its "Nouvel objet ! / Curieux papier" beat and never granted the item. `_word` reads a screen's argument out of the parsed `inventory` and `compendium` tables, and a notification that shows something keeps a `home` of its own so it is a part the player stands on. The Hotel graph goes from 95 parts to 171, chapter 1 ends on the announcement with the store's own sound and picture, waiting for OK, the item granted there |
| `ce7ccb4` | #129: HOME from a chapter card resolved back onto that same card — the pack put `home: backAction` on every stage and `backStage.ok` picked its entry with `indexItem` on the hidden `progression` counter, so HOME landed on the card the player already stood on. At the Hotel's first three-option wheel a HOME press re-read the same screen: the "back button freezes the telmi" of the play test. The genuine interactive pack never routes HOME that way — all 416 stages name `backAction` at index 0, `backStage.ok` uses a fixed index, `backChildAction` holds seven hand-authored landing screens and never the current card, and the reference pack leaves it empty, which Telmi reads as leaving the story. A part goes home to the card of the chapter it runs through, a card to `backAction` and out through an empty `backChildAction`, and the hidden counter, its inventory entry and its per-chapter writes are gone (31 items, not 32) |
| `d9a4f7c` | #130: the store's player draws one picture behind every part, named once in `setup()` by `Global.setDefaultAudioPlayerCover(...)` — the Hotel names `player_cover.lif`, 110×142, and 80 of its 241 stages name no picture of their own — while each chapter is announced by its own card drawn over the coloured key its book numbers it with: 27 cards over `titre_chapitre_{bleu,vert,rouge}_fr_FR.lif`, 60×65. The rebuilt pack had neither: a part with no picture got nothing and the key was pushed off the card onto the part, so the play test saw the chapter mark where the scene should be. `flam_store` reads that call into `graph["player"]` (the store's own default when a story names none, nothing when it names `empty.lif`); a part naming no picture takes it, each chapter keeps its card's picture as `Chapter.card_image`, and `images.write_cover` takes `card_grounds` so the card is lettered over its own mark and the part plays over the story's scene. A choice option's illustration stays on the list it was drawn on. The rebuilt Hotel ships 171 parts, each with a picture, and 27 cards over their own blue, green or orange key |
| `e4f8c63` | #133: the same on the page — `flam_store` reads `setup()`'s call into `graph.player`, `story.js` gives it to a part whose own screen names none and keeps the card's picture as `cardImage` through `cardGrounds`, scoped to the stages a store graph marks `role: "chapter"`, and `convert.js` letters each card over `cardImage` and draws the part over its own ground, falling back to the part's picture where the card was drawn over none |
| `74c0dc7` | the store drew both of its pictures for its 320×212 screen — the keys at 60×65 and the scene at 110×142 — and a picture that keeps its own size was drawn that small on the Telmi. It is grown by the ratio between the story's screen and the one it is drawn on: the keys land at 120×130 and the scene at 220×284 |
| `5966434` | the Intel mac leg's blocker, removed instead of guarded: the step asks brew for a formula only when the runner image lacks one, with `HOMEBREW_NO_AUTO_UPDATE`, `HOMEBREW_NO_INSTALL_UPGRADE` and `HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK` set, so the leg that spent its 45 minutes building cmake 4.5.1 from source has nothing left to build. `a9531ac`'s two guards landed after both `v1.8.7` runs, so no runner ever saw them |
| `915ceb4` | #132: a rebuilt store story's chapter card is the list of chapter names the play test asked for — the announced chapter across the middle in true white with a heavier border than any other line, the chapters its own book numbers either side lettered past it in `CARD_WHEEL_GREY` at the size of a card's words, its key pasted in the bottom right corner at the grown size, and the counter carrying its number alone (`1/27`, no word "chapter"). A card is drawn as a wheel only when the story supplied `neighbours` for it and it has a name of its own, so a story that gave its chapters no keys keeps its cover cards. `images.py` `_wheel_lettering`/`key_of`/`neighbours`, `telmi_builder.py` `wheel`/`by_number`/`beside`, `web/cover.js` `wheelLettering` and `cardPng`'s `wheel` argument, `web/convert.js` `wheel`/`keySize`/`byNumber`. The counter was drawn at the card's middle with the corner's alignment; `line()` takes an `at` now and the label goes to `place(number_at, …)`'s x, as Python draws it. 6 Python tests, 3 browser tests; `test_a_card_of_a_story_that_lists_no_chapters_is_not_a_wheel` counts the card's middle band instead of grey pixels, which a normally lettered title's anti-aliased ink over a black border was passing |
| `1f256b1` | the `v1.8.8` tag run's `windows-exe` leg died in its Tk probe with `RuntimeError: Unable to load tkdnd library.` on one test and a bare `_tkinter.TclError` on the other's `PhotoImage`, while the `main` run on the same commit passed the same four tests. `tkinterdnd2` installs and still fails to load its library: `make_root` now falls back on plain `tk.Tk()` and clears `DND_FILES`/`TkinterDnD`, the state a machine that never installed the package is already in, so the window opens and says the drop is unavailable. The `app` fixture builds the `App` inside its `try`, so a runner whose Tk cannot draw the window skips instead of erroring. `test_the_window_still_opens_when_tkdnd_cannot_load` proves the fallback |
| `7a2d4a1` | that test broke the `test` job on run 49461778565: it asked Tk for a window on a headless runner, `_tkinter.TclError: no display name and no $DISPLAY environment variable`, `1 failed, 1362 passed, 442 skipped`. It now catches the `TclError`, asserts `make_root` still cleared `DND_FILES`/`TkinterDnD`, and skips — the same route the `app` fixture takes. In the gate container: `1 passed` on `DISPLAY=:99`, `1 skipped` with `DISPLAY` unset |
| `f5a7b93` | the Intel mac leg's real blocker, from both `v1.8.8` job logs: ffmpeg 9.1 built (openssl@4 5 min, cmake 4.5.1 17 min, python@3.15 9 min, x265 4.3 10 min, ffmpeg 6 min) and `brew install` then exited 1 on `Could not symlink bin/idle3.15` / `Target /usr/local/bin/idle3.15 already exists` — python@3.15 is one of ffmpeg's dependencies and the image already links that name — so `set -e` ended **Install** on that exit code before `espeak-ng` was asked for. brew does not abort on the link error — it installs the rest of the chain, pours ffmpeg 9.1 (291 files, 58.8 MB) at 04:34:23, prints the Tier 3 notice and exits 1. The step now tolerates brew's exit code and checks `command -v ffmpeg`. The matrix comment carries the measured times instead of the estimate |
| `d64dea7` | the same step's second half: `espeak-ng` is checked with a `::warning::` instead of `exit 1`, because `build_binary.py` only warns `speech will not be bundled` without it — a link collision on the optional fallback must not cost a release |

Proven since then: #69, against the box's own `config.json` (`language: en`, `language_chosen: true`, no `language_machine`, written by 1.8.6) — `settings.load()` answers `fr` both where `LANG=fr_FR.UTF-8` answers and where no locale variable is set and only `~/.config/user-dirs.locale` (`fr_FR`) does. The two AppImages side by side on the Debian box, against a card built to hold one store-sold story ciphered on its own `bt` — `daisy-convertor-1.8.6-x86_64.AppImage --backup-flam` answered `holds no script/nodes.lua: it is not a story graph` and left no folder behind, and `daisy-convertor-0.0.0-dev-e44b374-x86_64.AppImage --backup-flam` wrote `L_H_tel_Fantastique.flam.3F2A1B4C.plain.pk`; that pack installed onto a second card holding different keys, was listed under its title, and read back through that card's own keys with no `bt` in its folder. `--install-cover` on the Debian box (exit 0, 1.9 s, naming `~/.local/share/daisy2telmi/ombres/bin/python`); the cover install and the model download inside the Windows build job; the chapter-tick reset corrective (`tests/test_gui.py:1016`); the Flam corrective end to end on the Debian box and on the user's own card, with a story that carries an inventory; the Yoto reader end to end on the user's own card — `--list` gives its 7 parts at the card's own 2176 s in the language its metadata names, with its own cover, and a `--format mp3` run writes 19 files, re-encoding the seven AAC-in-MP4 clips to real MP3.

Open question, found while writing the page's rewrite: `_rewrite_pack` (`flam_device.py:623`) builds `Announce(mode="chapter")` with its own defaults, so a rewritten pack ignores every card setting the machine holds — `card_osd`, `card_word`, `card_total`, `card_title`, `card_number_at`, `card_title_at`, `card_contrast`, `card_luminosity`, `card_negative` — and is lettered in the language the book's own reading guesses (`Announce.language` is `"en"` with `auto_language=True`), not the one **Card language** holds. `card_title` is `True` in `settings.py:49` but `show_title` is `False` in `Announce`, so a rewritten pack loses the chapter names a normal run would have lettered. The page's rewrite matches that exactly, except that it letters the cards in the page's own language. Should the rewrite follow the machine's card settings and chosen card language, on both sides?

Not proven on a real card: the Merlin export and its install are written from the record layout read off `merlinator` and `pinpin`, and from nothing else. `web/card.js` is proven against a card held in memory and the Python suites' own cipher vectors; no browser has yet written onto a card. The page's **Stories on a card** section is the same: its list, its names and its two guards are tested, but `showDirectoryPicker` answers only a real click, so reading a mounted card and writing one back has to be done by the user in Chrome or Edge. The laptop does enumerate USB mass storage now — a Flam shows as `sda1`, `vfat`, label `FLAM` — but no Merlin card has been plugged in. The Stories window's drop target is proven against a synthesised `<<Drop>>` event under Xvfb, not against a pack dragged out of a real file manager.

## The three layouts one Flam card holds (task #74)

Census of the user's card, read 2026-12-10: `/media/<user>/FLAM/str`, **62 folders**, `vfat` 7,5 G with 1,2 G left, `.mdf` 126 B answering `firmware 2.3.1`, `serial 30023040001860`. Every folder carries a `key`; 8 carry a `bt`; the 62 hold 8 distinct `bt` values and 12 distinct `key` values. `.lif` pictures are plain — magic `liff` — whatever the layout.

| layout | folders | what the folder holds | read back? |
| :--- | :--- | :--- | :--- |
| this tool writes | 3 | `key`, `info`, `main.lsf`, `script/nodes.lsf`, `version`, `img/`, `sounds/` — ciphered with the card's `.mdf` key and IV | yes |
| the store sells | 8 | `bt` (32 B), `key`, `info`, `main.lsf`, 34 files under `script/`, `img/`, `sounds/`, `version` — ciphered with `bt[:16]` as the key and `bt[16:32]` as the IV; no `nodes.lsf` | yes, since `109b9a9` |
| Lunii layout | 51 | `key`, a plain 41–154 B `info`, `li`, `ni`, `nm`, `ri`, `si`, `rf/`, `sf/` — no `bt`, no `main.lsf`, no `script/` | no |

- The Lunii-layout folders are the tables `lunii_device` reads (`li`, `ri`, `si` plain, `ni` and `nm` plain, the media under `rf/000/` and `sf/000/`), but `lunii_device` finds a story through the card's `.content` index and a Flam card has none — it lists its stories as folders under `str/`. On a Flam card `lunii_device.stories()` answers 0, and `_story_dir` fails with `/media/<user>/FLAM/.content cannot be read`. Reading them needs a folder scan under `str/` feeding the Lunii table reader.
- `flam_device.stories` titles 46 of the 62: a folder's own `info` where its keys open it, otherwise the two story lists. The 16 it leaves nameless are uuids neither list carries.
- The 1.8.6 AppImage, run against the same card, wrote nothing: `--backup-flam /media/<user>/FLAM <dest>` answered `INFO: Flam at /media/<user>/FLAM: 62 story(ies)` then an `ERROR:` line per story and left `<dest>` empty (`total 0`). The store's own stories — "L'Hôtel Fantastique" among them — were refused as `holds no script/nodes.lua: it is not a story graph`; the Lunii-layout ones as `.../info is not a file this tool wrote: 41 bytes is not a whole number of blocks`, their plain `info` measured at 41, 54, 57, 59, 62, 65, 68, 73, 104, 113, 122, 149 and 154 bytes.

## Rules this project runs on

- Correctives first, features next, upstream PRs last.
- Every change that can apply to the other platforms goes to `web/` too. Documented exceptions: the jobs list, TTS and AI voice (including the TTS Engine and Voice comboboxes), the AI cover pipeline, the CLI-only mount fields, the GUI's drawn title band, the GUI **Browse** button opening on a pack's own pictures and the GUI **Story teller** window — a browser can do none of those. The three sendings are ported in `web/card.js`.
- `--ai-cover`, the cover buttons and the negative tick belong to the `lunii` export alone.
- A beta is a build copy under `beta/`, numbered up, never overwritten; only `beta10` and later are kept. A non-tag build carries `0.0.0-dev-<commit>` in its name.
- Commit co-author is `qwen-flash-next`, no email.
- Push a fix once it is proven, not before.
- The Debian box's host, user and password do not appear in reports, code or documents; SSH uses the key installed once with `ssh-copy-id`. A card path is written `/media/<user>/LUNII`.
- Binaries and models are downloaded fresh from their official source, never copied off the Debian box.
- Keep working through the queue: work the tasks, then report.
