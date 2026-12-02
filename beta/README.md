# Beta

Builds from runs of the `build` workflow, before they are a release. Each build keeps its own folder, numbered up from `beta1`; an older beta is never overwritten.

| Beta | Commit | Build run | Joined size |
| :--- | :--- | :--- | :--- |
| `beta1` | `cdf5add` | [45655770154](https://github.com/berthy456/daisy-convertor/actions/runs/45655770154) | 162535356 bytes |
| `beta2` | `b46df2f` | [45693256180](https://github.com/berthy456/daisy-convertor/actions/runs/45693256180) | 162551078 bytes |
| `beta3` | `5e3224b` | [45711277806](https://github.com/berthy456/daisy-convertor/actions/runs/45711277806) | 162548979 bytes |
| `beta4` | `6e4685a` | [45790528738](https://github.com/berthy456/daisy-convertor/actions/runs/45790528738) | 162564634 bytes |
| `beta5` | `abb3750` | [45878975449](https://github.com/berthy456/daisy-convertor/actions/runs/45878975449) | 142644817 bytes |
| `beta6` | `7cafdf9` | [45956814893](https://github.com/berthy456/daisy-convertor/actions/runs/45956814893) | 142652807 bytes |
| `beta7` | `057541e` | [45976688144](https://github.com/berthy456/daisy-convertor/actions/runs/45976688144) | 142649492 bytes |
| `beta8` | `bee5722` | built on this machine, not a workflow run | 121525440 bytes |
| `beta9` | `a0dfbe0` | built on this machine, not a workflow run | 121541824 bytes |
| `beta10` | `7606b98` | [46236342209](https://github.com/berthy456/daisy-convertor/actions/runs/46236342209), except its AppImage | 148954378 bytes |
| `beta11` | `d555dc5` | [46289077945](https://github.com/berthy456/daisy-convertor/actions/runs/46289077945) | 149061721 bytes |
| `beta12` | `6be725f` | built on this machine, not a workflow run | 138900672 bytes |

`beta1` to `beta3` hold the Windows build only; the other builds of those commits (macOS, .deb, AppImage) are the artifacts of the run named beside it. `beta4` to `beta7` hold four builds each:

| File in `beta4` | Size |
| :--- | :--- |
| `daisy-convertor-1.5-windows-x86_64.zip` | 162564634 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-6e4685a-x86_64.AppImage` | 125789376 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-6e4685a-macos-arm64.dmg` | 53249719 bytes |
| `daisy-convertor-0.0.0-dev-6e4685a-macos-x86_64.dmg` | 55609717 bytes |

| File in `beta5` | Size |
| :--- | :--- |
| `daisy-convertor-1.6-setup.exe` | 142644817 bytes, in two parts |
| `daisy-convertor-1.6-x86_64.AppImage` | 125793472 bytes, in two parts |
| `daisy-convertor-1.6-macos-arm64.dmg` | 53257124 bytes |
| `daisy-convertor-1.6-macos-x86_64.dmg` | 55609056 bytes |

| File in `beta6` | Size |
| :--- | :--- |
| `daisy-convertor-1.6-setup.exe` | 142652807 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-7cafdf9-x86_64.AppImage` | 125805760 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-7cafdf9-macos-arm64.dmg` | 53270982 bytes |
| `daisy-convertor-0.0.0-dev-7cafdf9-macos-x86_64.dmg` | 55609405 bytes |

| File in `beta7` | Size |
| :--- | :--- |
| `daisy-convertor-1.6-setup.exe` | 142649492 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-057541e-x86_64.AppImage` | 125805760 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-057541e-macos-arm64.dmg` | 53266814 bytes |
| `daisy-convertor-0.0.0-dev-057541e-macos-x86_64.dmg` | 55609404 bytes |

| File in `beta8` | Size |
| :--- | :--- |
| `daisy-convertor-0.0.0-dev-bee5722-x86_64.AppImage` | 121525440 bytes, in two parts |

| File in `beta9` | Size |
| :--- | :--- |
| `daisy-convertor-0.0.0-dev-a0dfbe0-x86_64.AppImage` | 121541824 bytes, in two parts |

| File in `beta10` | Size |
| :--- | :--- |
| `daisy-convertor-1.6-setup.exe` | 148954378 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-7606b98-x86_64.AppImage` | 121554112 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-7606b98-macos-arm64.dmg` | 61137856 bytes |
| `daisy-convertor-0.0.0-dev-7606b98-macos-x86_64.dmg` | 63529688 bytes |

| File in `beta11` | Size |
| :--- | :--- |
| `daisy-convertor-1.6-setup.exe` | 149061721 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-d555dc5-x86_64.AppImage` | 133567680 bytes, in two parts |
| `daisy-convertor-0.0.0-dev-d555dc5-macos-arm64.dmg` | 61142539 bytes |
| `daisy-convertor-0.0.0-dev-d555dc5-macos-x86_64.dmg` | 63532771 bytes |

| File in `beta12` | Size |
| :--- | :--- |
| `daisy-convertor-0.0.0-dev-6be725f-x86_64.AppImage` | 138900672 bytes |
| `daisy-convertor-0.0.0-dev-6be725f-macos-arm64.dmg` | 63674314 bytes |

`beta8` and `beta9` hold the Linux AppImage only: each was built on this machine instead of by the workflow, so the other three builds of those commits were not made. `beta10`'s AppImage was built the same way; its Windows setup and its two macOS images are the artifacts of the run named beside it. `beta12` was built entirely on this machine, and neither file is in parts.

The `beta12` AppImage was packed on Debian 12, so it needs glibc 2.36 or newer: Debian 13 and Ubuntu 24.04 have it, Ubuntu 22.04 does not. The workflow's AppImage is packed on Ubuntu 22.04 and needs only glibc 2.35.

A build of a commit that is not a release tag carries `0.0.0-dev-<commit>` in its name instead of a version; the app inside still reports the version it was built with. `beta5` is the `v1.6` build, and `beta6`'s and `beta7`'s Windows setup keep that name because the app inside still reports 1.6.

A file bigger than GitHub's 100 MB per-file limit is stored in parts, and neither part opens on its own — 7-Zip fails on each until they are joined. Join them with the script in the folder:

```
sh join.sh
join.bat
```

or join them yourself:

```
copy /b daisy-convertor-1.6-setup.exe.part* daisy-convertor-1.6-setup.exe
cat daisy-convertor-1.6-x86_64.AppImage.part* > daisy-convertor-1.6-x86_64.AppImage
```

A joined file is the size in its own row of the table above; anything smaller is a part that was missing.

`beta4`'s Windows build is a zip: unzip it and run `daisy-convertor.exe`. Double-clicked it opens the window with no log; started from a terminal it writes one:

```
daisy-convertor.exe --verbose
daisy-convertor.exe "C:\path\book.zip" C:\path\story --find-cover -v
```

The first opens the window with the detailed log in it. The second converts from the command line and writes the log into the terminal it was started from.

`beta5`'s Windows build is a setup: it installs the app into `%LOCALAPPDATA%\daisy2telmi\app`, adds a Start Menu entry, and offers Python 3.11. From that folder the installed app answers to the same two commands as `daisy-convertor.exe`.
