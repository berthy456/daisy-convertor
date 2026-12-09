"""Keep the suite off the developer's real config file and the real download folder."""

from __future__ import annotations

import pytest

from daisy2telmi import settings


@pytest.fixture(scope="session", autouse=True)
def isolated_config(tmp_path_factory):
    home = tmp_path_factory.mktemp("xdg-config")
    data = tmp_path_factory.mktemp("xdg-data")
    patch = pytest.MonkeyPatch()
    patch.setenv("XDG_CONFIG_HOME", str(home))
    patch.setenv("APPDATA", str(home))
    # macOS has no environment variable for the data folder, and the story name cache
    # lives there: a suite reading the developer's own cache would name stories it was
    # meant to leave unnamed.
    patch.setattr(settings, "data_dir", lambda: data)
    yield home
    patch.undo()
