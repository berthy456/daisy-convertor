"""Copy the three typefaces into `web/fonts/`.

The page letters its cards with the same files the app ships, so it needs them at a
URL of its own. They are not tracked a second time: this writes them, and the `web`
job runs it before it tests the page and before it publishes it.

    .venv/bin/python tools/make_web_fonts.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "daisy2telmi" / "assets"
TARGET = ROOT / "web" / "fonts"

FONTS = ("Arimo", "NotoSansArabic", "NotoSansSC-Regular")


def main() -> int:
    missing = [name for name in FONTS if not (SOURCE / f"{name}.ttf").is_file() and not (SOURCE / f"{name}.otf").is_file()]
    if missing:
        print(f"no typeface in {SOURCE.relative_to(ROOT)}: {', '.join(missing)}", file=sys.stderr)
        return 1
    TARGET.mkdir(exist_ok=True)
    total = 0
    for name in FONTS:
        for suffix in (".ttf", ".otf", "-OFL.txt"):
            source = SOURCE / f"{name}{suffix}"
            if source.is_file():
                shutil.copy2(source, TARGET / source.name)
                total += 1
    print(f"copied {total} files into {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
