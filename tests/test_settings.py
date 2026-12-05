"""Saved options: the window writes them, the command line reads them."""

from __future__ import annotations

import json

import pytest

from daisy2telmi import cli, settings


def _machine_language(monkeypatch, value: str) -> None:
    """Ask the settings module what it would see on a machine set to `value`."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", value)
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")


def test_missing_file_gives_the_defaults(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "absent"))
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    assert settings.load() == dict(settings.DEFAULTS, language="fr")


def test_the_machine_language_is_the_one_the_window_starts_in(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "absent"))
    _machine_language(monkeypatch, "de_DE.UTF-8")
    assert settings.load()["language"] == "de"


def test_a_language_the_app_has_no_words_for_leaves_english(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "absent"))
    _machine_language(monkeypatch, "cy_GB.UTF-8")
    assert settings.load()["language"] == "en"


def test_a_saved_language_beats_the_machine(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "de_DE.UTF-8")
    settings.save(dict(settings.DEFAULTS, language="tr", language_chosen=True))
    assert settings.load()["language"] == "tr"


def _written_at(tmp_path, version: str) -> None:
    """Say the file was written by `version`, whatever this run's own version is."""
    stored = json.loads(settings.config_path().read_text(encoding="utf-8"))
    stored["written_by"] = version
    settings.config_path().write_text(json.dumps(stored), encoding="utf-8")


def test_an_english_window_pinned_by_an_older_version_is_asked_again(tmp_path, monkeypatch) -> None:
    """Up to 1.8.4 the Options page wrote `language_chosen` from a comparison with the
    machine's own language, so a run that had not read the machine pinned English for
    every launch that followed, on a machine that answers in another language."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, language="en", language_chosen=True))
    _written_at(tmp_path, "1.8.4")
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    assert settings.load()["language"] == "fr"


def test_an_english_window_pinned_by_this_version_stays_pinned(tmp_path, monkeypatch) -> None:
    """From 1.8.5 the flag is written only when the box moved, so a saved one is a choice."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, language="en", language_chosen=True))
    _written_at(tmp_path, "1.8.5")
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    assert settings.load()["language"] == "en"


def test_a_language_the_window_only_guessed_is_guessed_again(tmp_path, monkeypatch) -> None:
    """An AppImage that could not read the machine wrote English; the next launch reads it."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, language="en"))
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    assert settings.load()["language"] == "fr"


def test_the_locale_files_answer_when_the_environment_is_silent(tmp_path, monkeypatch) -> None:
    """A desktop launcher that starts the app with no LANG leaves Debian's own file behind."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    locale = tmp_path / "locale"
    locale.write_text("#  File written by the Console Setup\nLANG=fr_FR.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (locale,))
    assert settings.system_language() == "fr"


def test_the_session_locale_beats_the_machine_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    session = tmp_path / "user-dirs.locale"
    session.write_text("de_DE\n", encoding="utf-8")
    machine = tmp_path / "locale"
    machine.write_text("LANG=nl_BE.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (session, machine))
    assert settings.system_language() == "de"


def test_a_locale_file_naming_no_language_the_app_reads_leaves_english(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    locale = tmp_path / "locale"
    locale.write_text("LANG=cy_GB.UTF-8\nLC_TIME=el_GR.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (locale,))
    assert settings.system_language() == "en"


def test_nothing_pinned_for_the_cards_leaves_the_book_s_own_language(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "de_DE.UTF-8")
    assert settings.load()["speech_language"] is None


def test_a_pinned_card_language_survives_the_next_run(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "de_DE.UTF-8")
    settings.save(dict(settings.DEFAULTS, speech_language="tr"))
    assert settings.load()["speech_language"] == "tr"


def test_the_card_audio_says_the_chapter_title_by_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "absent"))
    assert settings.load()["announce"] == "title"


def test_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = dict(
        settings.DEFAULTS, language="tr", language_chosen=True, announce="chapter", autoplay=True, voice="Cem"
    )
    path = settings.save(options)
    assert settings.load() == options
    assert json.loads(path.read_text(encoding="utf-8"))["language"] == "tr"


def test_the_folder_the_last_file_list_ended_in_is_kept(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, last_dir=str(tmp_path / "books")))
    assert settings.load()["last_dir"] == str(tmp_path / "books")


def test_the_folder_the_flam_is_mounted_under_is_kept(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, flam_mount=str(tmp_path / "media" / "fred" / "FLAM")))
    assert settings.load()["flam_mount"] == str(tmp_path / "media" / "fred" / "FLAM")


def test_the_engine_versions_are_written_and_read_back(tmp_path, monkeypatch) -> None:
    """The options page names the version each engine was installed at, off this file."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = settings.load()
    options["tts_versions"]["piper"] = "1.4.2"
    settings.save(options)
    assert settings.load()["tts_versions"] == {"piper": "1.4.2"}
    assert settings.DEFAULTS["tts_versions"] == {}, "the run wrote its own copy, not the defaults"


def test_unknown_keys_are_ignored(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, language="de", language_chosen=True, cover="nope"))
    assert settings.load()["language"] == "de"
    assert "cover" not in settings.load()


def test_a_file_written_before_the_own_bar_default_loses_that_default(tmp_path, monkeypatch) -> None:
    """1.3 wrote `frameless: false` for everyone, and no one was asked."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, language="fr"))
    stored = json.loads(settings.config_path().read_text(encoding="utf-8"))
    stored["frameless"] = False
    stored["written_by"] = "1.3"
    settings.config_path().write_text(json.dumps(stored), encoding="utf-8")
    assert settings.load()["frameless"] is settings.DEFAULTS["frameless"]


def test_a_system_bar_put_back_after_that_version_stays_back(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.save(dict(settings.DEFAULTS, frameless=True, frameless_chosen=True))
    assert settings.load()["frameless"] is True


def test_a_broken_file_does_not_stop_a_conversion(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "en_US.UTF-8")
    settings.config_path().parent.mkdir(parents=True, exist_ok=True)
    settings.config_path().write_text("{not json", encoding="utf-8")
    assert settings.load() == settings.DEFAULTS
