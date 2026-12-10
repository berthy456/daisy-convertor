"""Where a story on a card came from, read off the layout its folder uses.

A card holds stories written by three different tools, and each leaves its own files:

- `converter`: this tool wrote it. Its graph is `script/nodes.lsf`, and its title is in
  the `info` this tool ciphered with the card's own keys.
- `flam`: the Flam's own store sold it. The folder holds the store's runtime under
  `script/` and no graph of ours, and it is ciphered on the key the story keeps beside it
  in `bt` rather than on the card's.
- `lunii` / `unofficial`: the story uses the Lunii layout - `li`, `ni`, `ri`, `si` - which
  the Lunii app writes. Which of the two it is comes from the story lists: a uuid the
  Lunii store sells is `lunii`, one only the Lunii.QT list carries is `unofficial`.

Nothing here reads a story: the files a folder holds are enough to tell the three apart.
"""

from __future__ import annotations

CONVERTER = "converter"
FLAM = "flam"
LUNII = "lunii"
UNOFFICIAL = "unofficial"
UNKNOWN = ""

#: Every layout this tool can tell apart, in the order a list shows them.
KNOWN = (CONVERTER, FLAM, LUNII, UNOFFICIAL)


def label(origin: str) -> str:
    """The i18n key naming this origin, or the key for "unknown" when nothing says."""
    return f"origin_{origin}" if origin in KNOWN else "origin_unknown"
