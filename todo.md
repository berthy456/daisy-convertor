# Work to resume

State as of 2026-12-04. Version 1.8.3. `main` and `origin/main` are both at `d4c731d`, nothing local to push.

## Where things stand

| | |
| :--- | :--- |
| Version | `1.8.3` in `src/daisy2telmi/__init__.py:3`, `pyproject.toml:3` and `web/index.html:21` — `tests/test_version.py` keeps the three in step |
| Tags | `v1.0` … `v1.7`, `v1.8.1`, `v1.8.2`, `v1.8.3` on the remote. `v1.8` was deleted, tag and release |
| Releases | one per tag above, 5 assets each (`v1.6` has 6). `v1.8.3` published 2026-12-04T07:04:14Z from `463efe6` |
| Python tests | 1019 collected: 1016 pass + 3 skip on the Mac without the GUI file, 297 pass + 3 skip in the `gate` container |
| Browser tests | 323: 322 pass, 1 skip |
| CI | the last `main` push (run 47304151931) is green: `test`, `linux-deb`, `windows-exe`, `macos-dmg` ×2, `web`, `appimage` success, `release` skipped |
| GitHub issues | none open in `daisy-convertor`. The task numbers below are ours, not issue numbers |

### Running the suites

```
cd ~/daisy
.venv/bin/python -m pytest tests -q -p no:cacheprovider --ignore=tests/test_gui.py
node --test tests/web/*.test.mjs

docker start gate
docker exec gate bash -lc "rm -f /tmp/.X99-lock /tmp/.X11-unix/X99"
docker exec -d gate bash -lc "Xvfb :99 -screen 0 1280x1024x24 >/dev/null 2>&1"
docker exec gate bash -lc "cd /repo && DISPLAY=:99 PYTHONPATH=/repo/src python3 -m pytest tests/test_gui.py -q -p no:cacheprovider"
```

The CLI is `.venv/bin/python -m daisy2telmi.cli <input> <output> --format telmi`; `.venv/bin/daisy-convertor` is not created by the local install.

The `gate` container's Xvfb is often a defunct process; a stale `/tmp/.X99-lock` then makes the `pgrep Xvfb` guard skip starting a server and every GUI test skips. Clear both files first.

The 3 skips are `tests/test_published_pack.py:21`, `:26` and `:34`: `published sample missing: /Users/admin/daisy/_00_La reine des pirates_fffffd-19d14f92f57`. That folder is gitignored and was deleted from disk.

## 1. Install the cover tools on Windows and on Debian (task #405)

The shadow-and-light cover pipeline is written and runs end to end on macOS: `ombres.py`, `ombres_run.py`, pinned packages and pinned `.onnx` models, the Options install button, the GUI's **Auto Lunii cover** button with its **Advanced** popup, and `--ai-cover` on the CLI. It has never been installed or run on Windows or on the Debian box.

- Install from **Options** on each machine, then run one `--ai-cover` conversion there. `rembg[cpu]` needs a Python below 3.14, and this Mac's `python3` is 3.15.2 — what each machine has on `PATH` decides whether the install finds a usable interpreter or stops with the "Python 3.10 to 3.13" message.
- Check the frozen binary finds `ombres_run.py`: `build_binary.py` bundles every `*_speak.py` and `*_run.py` through `_runnable_scripts()`, and `tests/test_build_binary.py` asserts the set. A Windows build that cannot find the helper is the failure to look for.
- Open the **Advanced** popup on Windows and on Linux. `ttk.Scale` has no `resolution` option, so it used to raise `TclError: unknown option "-resolution"`; `CoverAdvanced._snapped()` snaps the slider onto its step instead.
- The cover tools are not shipped in the binaries; they are installed on demand into the app's own folder.

## 2. Decide what happens to `gon-ruby-mp3.zip` (task #407)

`gon-ruby-mp3.zip` is the only story-shaped archive left at the root, and it is load-bearing: `tests/test_integration.py`, `test_jobs.py`, `test_playlist.py`, `test_daisy_writer.py`, `test_web_converter.py`, the six `tests/web/*.test.mjs` suites, four CI smoke steps and `manual.md` all name it. The `.mjs` tests read it with no fallback, so deleting it fails the browser suite unless each gains a skip. Keeping it leaves a 2009 audiobook in a public repository.

Options: keep it as it is; replace it with a generated pack built by a fixture in the tests; or delete it and give each test that reads it a skip.

## 3. Remaining features

| Task | Note |
| :--- | :--- |
| Read and write the Yoto and Tonies formats (#393) | not started |
| Send a story onto a mounted Merlin card (#394) | the Merlin writer exists (`playlist.py`); the card install does not. `--install-flam` and `--install-lunii` are the pattern to follow |
| Sign the Windows setup and app exe (#317) | UPX is already off (`--noupx`); signing needs a certificate, which is the user's to buy |

## 4. Upstream PRs (last priority)

Open in other repositories, none open in `daisy-convertor`:

- Telmi-Sync: read a DAISY pack and build the story (#83, in progress); import a Flam `.plain.pk` pack (#357).
- open-story-teller: open a Telmi story (#212); read a DAISY pack (#213).

## 5. Loose ends

- `beta/` holds `beta10`, `beta11` and `beta/README.md`, all tracked, 8 files each: the macOS arm64 and x86_64 dmgs, the AppImage and the Windows setup split into `.part1`/`.part2` under the 100 MB per-file limit, plus `join.sh` and `join.bat`. `beta1`…`beta12` are gone from the repo and from disk; the blobs stay in git history.
- `beta/beta13/` holds `daisy-convertor-0.0.0-dev-09590ca-macos-arm64.dmg` (63 MB), untracked. `09590ca` is on `legacy/main`, not on this repo's `main`, so it is a build of an older commit than `beta11`. It is not committed and not deleted; `rm -rf beta/beta13` drops it.
- Local tags `v1.0.0-beta1`, `v2.0.0`, `v2.5.0`, `v3.0.0` and `v3.0.1` exist on this Mac only, on `legacy/main` commits, from the versioning that was dropped for 1.x. The published repo has none of them.
- `daisy-convertor.spec` and `daisy2telmi.spec` are written by the build and gitignored; they are not tracked.
- Tracked files hold no host, user, password, token or private key: a search over `git grep` for the Debian box's address and credentials, the token's account name and an OpenSSH private-key header returns nothing. A card path is written `/media/<user>/LUNII`.
- `stories/`, `_00_La reine des pirates_fffffd-19d14f92f57/` and `Rachel-Corenblit-Wesh-la-fee.zip` were deleted from disk; they were gitignored and never tracked. `manual.md` names the packs it was verified against that are not in the repo.

## Done since the last notes

| Commit | |
| :--- | :--- |
| `0fbd034` | the resume notes, and the manual names the samples it is not shipped with |
| `c4db3ff` | 1.8.2 |
| `d470ff6` | a newly opened book draws its own parts: the chapter ticks no longer carry over from the previous book |
| `99412c6` | a story pack's own card audio is copied instead of being replaced by generated or silent audio |
| `463efe6` | 1.8.3, published as `v1.8.3` |
| `d4c731d` | `tools/check_exe_icon.py` reads each built Windows exe's icon back out of its PE resources and fails when it is not the app's own; `tests/test_exe_icon.py` proves the reader on a synthetic PE32; the `windows-exe` job runs it as its tenth step |

The icon check printed, on the 1.8.3 build:

```
dist\daisy-convertor\daisy-convertor.exe: icon 16x16 32bpp, 32x32 32bpp, 48x48 32bpp, 256x256 png
dist\daisy-convertor-1.8.3-setup.exe: icon 16x16 32bpp, 32x32 32bpp, 48x48 32bpp, 256x256 png
```

## Rules this project runs on

- Correctives first, features next, upstream PRs last.
- Every change that can apply to the other platforms goes to `web/` too. Documented exceptions: the jobs list, TTS and AI voice (including the TTS Engine and Voice comboboxes), the AI cover pipeline, "Send to the Flam", "Send to the Lunii", the CLI-only mount fields, the GUI's drawn title band, and the GUI **Browse** button opening on a pack's own pictures — a browser can do none of those.
- `--ai-cover`, the cover buttons and the negative tick belong to the `lunii` export alone.
- A beta is a build copy under `beta/`, numbered up, never overwritten; only `beta10` and later are kept. A non-tag build carries `0.0.0-dev-<commit>` in its name.
- Commit co-author is `qwen-flash-next`, no email.
- Push a fix once it is proven, not before.
- The Debian box's host, user and password do not appear in reports, code or documents; SSH uses the key installed once with `ssh-copy-id`. A card path is written `/media/<user>/LUNII`.
- Binaries and models are downloaded fresh from their official source, never copied off the Debian box.
