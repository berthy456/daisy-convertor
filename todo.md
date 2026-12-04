# Work to resume

State as of 2026-12-04. Version 1.8.1. Local `main` is at `7b2619d`; `origin/main` is at `2a3ab74`, so three commits are local only (see *Push what is pending*).

## Where things stand

| | |
| :--- | :--- |
| Version | `1.8.1` in `src/daisy2telmi/__init__.py`, `pyproject.toml` and `web/index.html` — `tests/test_version.py` keeps the three in step |
| Tags | `v1.8` → `5d1e423` (published, 5 assets), `v1.8.1` → `6d94bfc` (pushed, **no release made**) |
| Python tests | 1300 collected: 1003 pass on the Mac without the GUI file, 294 pass + 3 skip in the `gate` container |
| Browser tests | 315: 314 pass, 1 skip |
| CI | the last `main` push (`2a3ab74`) is **red** — see *Fix the red build* |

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

The `gate` container's Xvfb is often a defunct process; a stale `/tmp/.X99-lock` then makes the `pgrep Xvfb` guard skip starting a server and every GUI test skips. Clear both files first.

## 1. Fix the red build (corrective, first)

Run 47175861722, on `2a3ab74`:

| Job | Result | Where |
| :--- | :--- | :--- |
| `test`, `windows-exe`, `appimage`, `macos-dmg` ×2 | success | |
| `web` | failure | step 6 `actions/deploy-pages@v4` |
| `linux-deb` | cancelled | step 4 `Install`, after the full 20-minute job timeout |
| `release` | skipped | branch push |

- `web`: the known stale `github-pages` deploy artifact. Delete that run's `github-pages` artifact and re-run the job; if it goes red again, read the step log before changing the workflow.
- `linux-deb`: `sudo apt-get update && sudo apt-get install -y ffmpeg espeak-ng espeak-ng-data` spent 20 minutes and was killed. The `appimage` job runs the same install on the same image and finished in under 3 minutes in the same run, so this is a hang, not a slow job. Read the step log before raising the timeout — raising it would only make a hang take longer to notice.
- Both need a token to re-run, or the user can press **Re-run job** in the Actions page.

Earlier runs, for reference: `fca0cc8` failed `test`; `6d94bfc` failed `windows-exe`'s *Check the bar's icon* (fixed by `2a3ab74`); `a533e7f` was green.

## 2. Publish 1.8.1 in place of 1.8

The user's decision: delete the 1.8 release and publish 1.8.1 instead.

1. Delete the GitHub release `v1.8` and its tag (`git push origin --delete v1.8`).
2. Make the tag run go green. `v1.8.1` is already on the remote at `6d94bfc`, but its run was cancelled and no release was made. Delete the remote tag and push it again, or re-run that run with the release job included.
3. The release notes are the annotated tag's own message (`git tag -l --format='%(contents)' v1.8.1`), and every release note ends with the web converter's link.

Two things to settle first:

- **Which commit 1.8.1 names.** It points at `6d94bfc`, which has the launch crash fix and the exe icon fix but not `2a3ab74` (the flaky bar-mark test) and not the Lunii cover work. Re-tagging at `2a3ab74` carries the proven fixes only; re-tagging at HEAD would put an unproven-on-Windows feature into a release.
- **Why 1.8.1 was refused.** The user reported "1.8.1 isn't an accepted revision number". Nothing in the repo rejects it: `1.8.1` is valid for `pyproject.toml`, Inno Setup's `VersionInfoVersion`, dpkg's version field and the release job's `version=${GITHUB_REF_NAME#v}`. The exact message is needed before anything is changed.

## 3. Prove the Lunii cover on the other platforms

The shadow-and-light pipeline ran end to end on macOS only (`ombres.py`, `ombres_run.py`, pinned packages and pinned `.onnx` models, all verified by download and sha256).

- Install the cover tools from **Options** on Windows and on the Debian box, then run one `--ai-cover` conversion on each. `rembg[cpu]` needs a Python below 3.14, and this Mac's `python3` is 3.15.2 — what each machine has on `PATH` decides whether the install finds a usable interpreter or stops with the "Python 3.10 to 3.13" message.
- Check the frozen binary carries `ombres_run.py`: `build_binary.py` now bundles every `*_speak.py` and `*_run.py` through `_runnable_scripts()`, and `tests/test_build_binary.py` asserts the set. A Windows build that cannot find the helper is the failure to look for.
- The Advanced popup had a real crash: `ttk.Scale` has no `resolution` option, so opening it raised `TclError: unknown option "-resolution"`. Fixed by snapping the slider onto its step in `CoverAdvanced._snapped()`. Worth opening the popup on Windows and on Linux too.

## 4. Check the exe icon on a real Windows build

`tests/test_build_binary.py` proves `icon.ico` holds 16/32/48/256 entries whose bytes match their own headers, that its 16px entry is the same drawing as `icon-16.png`, and that `windows.iss` names it through `SetupIconFile`. The report was about what Windows shows. Build 1.8.1 on Windows, install it, and look at the Start Menu entry, the exe in Explorer, the taskbar and the installed app's own window.

## 5. Decide what happens to `gon-ruby-mp3.zip`

`gon-ruby-mp3-telmi.zip` was deleted: a converted output at the root that no test, document or job read.

`gon-ruby-mp3.zip` is the only story-shaped archive left at the root, and it is load-bearing: `tests/test_integration.py`, `test_jobs.py`, `test_playlist.py`, `test_daisy_writer.py`, `test_web_converter.py`, the six `tests/web/*.test.mjs` suites, four CI smoke steps and `manual.md` all name it. The `.mjs` tests read it with no fallback, so deleting it fails the browser suite unless each gains a skip. Keeping it leaves a 2009 audiobook in a public repository.

## 6. Remaining features

| Task | Note |
| :--- | :--- |
| Read and write the Yoto and Tonies formats | not started |
| Send a story onto a mounted Merlin card | the Merlin writer exists (`playlist.py`); the card install does not. `--install-flam` and `--install-lunii` are the pattern to follow |
| Sign the Windows setup and app exe | UPX is already off (`--noupx`); signing needs a certificate, which is the user's to buy |

## 7. Upstream PRs (last priority)

Open in other repositories, none open in `daisy-convertor`:

- Telmi-Sync: read a DAISY pack and build the story; import a Flam `.plain.pk` pack.
- open-story-teller: open a Telmi story; read a DAISY pack.

## 8. Loose ends from the cleanup

- `beta/` now holds `beta10`, `beta11` and `beta/README.md`; `beta1`…`beta9` were deleted locally and staged for deletion in the repo. The blobs stay in git history — only the folder contents were removed.
- `beta/beta13/` holds `daisy-convertor-0.0.0-dev-09590ca-macos-arm64.dmg`, untracked. `09590ca` is on `legacy/main`, not on this repo's `main`, so it is a build of an older commit than `beta11`. Decide whether to commit it or drop it.
- Deleted locally (they were gitignored and never tracked): `stories/`, `_00_La reine des pirates_fffffd-19d14f92f57/`, `Rachel-Corenblit-Wesh-la-fee.zip`. `manual.md` now says which packs it verified against are not in the repo.
- Three commits are local only: `3d9e9da` (the cover work), `2c5e7ea` (the beta and archive cleanup), `7b2619d` (the cover documentation). Push once the build is green and the `gon-ruby-mp3.zip` question is answered.

## Rules this project runs on

- Correctives first, features next, upstream PRs last.
- Every change that can apply to the other platforms goes to `web/` too. Documented exceptions: the jobs list, TTS and AI voice, the AI cover pipeline, "Send to the Flam", "Send to the Lunii", the GUI's drawn title band, and the GUI **Browse** button opening on a pack's own pictures — a browser can do none of those.
- `--ai-cover`, the cover buttons and the negative tick belong to the `lunii` export alone.
- A beta is a build copy under `beta/`, numbered up, never overwritten; only `beta10` and later are kept.
- Commit co-author is `qwen-flash-next`, no email.
- Push a fix once it is proven, not before.
- The Debian box's host, user and password do not appear in reports, code or documents; SSH uses the key installed once with `ssh-copy-id`. A card path is written `/media/<user>/LUNII`.
