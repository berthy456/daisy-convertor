# Beta

Builds from runs of the `build` workflow, before they are a release. Each build keeps its own folder, numbered up from `beta1`; an older beta is never overwritten. Only `beta10` and later are kept; older folders were deleted.

| Beta | Commit | Build run |
| :--- | :--- | :--- |
| `beta10` | `7606b98` | [46236342209](https://github.com/berthy456/daisy-convertor/actions/runs/46236342209), except its AppImage |
| `beta11` | `d555dc5` | [46289077945](https://github.com/berthy456/daisy-convertor/actions/runs/46289077945) |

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

`beta10`'s AppImage was built on this machine instead of by the workflow; its Windows setup and its two macOS images are the artifacts of the run named beside it.

The workflow's AppImage is packed on Ubuntu 22.04 and needs glibc 2.35 or newer.

A build of a commit that is not a release tag carries `0.0.0-dev-<commit>` in its name instead of a version; the app inside still reports the version it was built with. `beta10`'s and `beta11`'s Windows setup keep the `1.6` name because the app inside still reports 1.6.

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

`beta10`'s and `beta11`'s Windows build is a setup: it installs the app into `%LOCALAPPDATA%\daisy2telmi\app`, adds a Start Menu entry, and offers Python 3.11. From that folder the installed app answers to the same two commands as `daisy-convertor.exe`.

```
daisy-convertor.exe --verbose
daisy-convertor.exe "C:\path\book.zip" C:\path\story --find-cover -v
```

The first opens the window with the detailed log in it. The second converts from the command line and writes the log into the terminal it was started from.
