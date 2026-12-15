"""Child processes that must not open a window of their own.

A windowed build has no console, so Windows hands every child that does have one
- ffmpeg, python, a media player - a console window of its own. The flag says
that window is not wanted; the pipes still carry what the child writes.

A frozen build also runs with its own libraries on the loader path, and every
child inherits it. `system_env` takes that back off the helpers that belong to
the machine itself; the binaries the build carries keep it.
"""

from __future__ import annotations

import os
import subprocess

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

LOADER_VARS = ("LD_LIBRARY_PATH", "LD_PRELOAD", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH")


def system_env() -> dict[str, str]:
    """The environment a helper belonging to the machine should be started with.

    The AppImage carries ffmpeg's whole library closure, `libglib-2.0.so.0.5600.0`
    among its 396 libraries, and its runtime puts that folder on `LD_LIBRARY_PATH`
    for the whole process. Debian 13's `udisksctl` then resolves `libudisks2`'s
    glib against our 2.56 copy and answers `undefined symbol:
    g_once_init_leave_pointer` - a symbol its own glib 2.82 has - so no card
    mounts. The same applies to `xdg-open`, `gio` and `defaults`.
    """
    env = os.environ.copy()
    for name in LOADER_VARS:
        env.pop(name, None)
    return env

# ffmpeg, pip and the voice lists all write UTF-8. `text=True` alone reads them
# back through the console's own code page on Windows, which turns an accented
# file or voice name into gibberish - and raises before the message is ever
# shown when a byte means nothing in that code page.
UTF8 = dict(encoding="utf-8", errors="replace")
