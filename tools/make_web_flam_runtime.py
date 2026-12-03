"""Copy the Flam story runtime into `web/flam_runtime/`.

The web page writes a `.plain.pk`, so it needs the same story runtime the desktop
build ships inside one. The page fetches these files when it builds a pack.

    .venv/bin/python tools/make_web_flam_runtime.py

The two copies are kept byte-identical: `tests/web/flam.test.mjs` compares them
file by file, so a runtime updated on one side fails until the other is refreshed.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "daisy2telmi" / "flam_runtime"
TARGET = ROOT / "web" / "flam_runtime"

FOLDERS = ("engine", "runtime")
NOTICES = ("NOTICE.txt", "flam-player-GPL-3.0.txt")


def main() -> int:
    if not SOURCE.is_dir():
        print(f"no runtime at {SOURCE}", file=sys.stderr)
        return 1
    if TARGET.exists():
        shutil.rmtree(TARGET)
    copied = 0
    for folder in FOLDERS:
        shutil.copytree(SOURCE / folder, TARGET / folder)
        copied += sum(1 for path in (TARGET / folder).rglob("*") if path.is_file())
    for name in NOTICES:
        shutil.copy2(SOURCE / name, TARGET / name)
        copied += 1
    print(f"copied {copied} files into {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
