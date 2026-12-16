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


def _no_record(tmp_path) -> None:
    """Take the record of the machine the saved language was picked against out of the file."""
    stored = json.loads(settings.config_path().read_text(encoding="utf-8"))
    stored.pop("language_machine", None)
    settings.config_path().write_text(json.dumps(stored), encoding="utf-8")


def test_an_english_window_pinned_without_a_machine_record_is_asked_again(tmp_path, monkeypatch) -> None:
    """Up to 1.8.6 the Options page wrote `language_chosen` from a comparison with the
    machine's own language, so a run that had not read the machine pinned English for
    every launch that followed, on a machine that answers in another language."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    settings.save(dict(settings.DEFAULTS, language="en", language_chosen=True))
    _no_record(tmp_path)
    assert settings.load()["language"] == "fr"


def test_an_english_window_pinned_against_the_machine_stays_pinned(tmp_path, monkeypatch) -> None:
    """The flag is written only when the box moved, and the file says what it moved away from."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    settings.save(dict(settings.DEFAULTS, language="en", language_chosen=True))
    assert json.loads(settings.config_path().read_text())["language_machine"] == "fr"
    assert settings.load()["language"] == "en"


def test_a_machine_that_answered_nothing_records_no_choice(tmp_path, monkeypatch) -> None:
    """An AppImage run with no language to read leaves no record, so the next launch asks."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_locale_files", lambda: ())
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    settings.save(dict(settings.DEFAULTS, language="en", language_chosen=True))
    assert "language_machine" not in json.loads(settings.config_path().read_text())
    _machine_language(monkeypatch, "fr_FR.UTF-8")
    assert settings.load()["language"] == "fr"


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


def test_the_account_record_answers_when_the_machine_still_says_english(tmp_path, monkeypatch) -> None:
    """A box installed from an English disc and switched to French in the desktop's own
    settings: `/etc/default/locale` stayed English, and the account record is where the
    change was written."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    account = tmp_path / "freebox"
    account.write_text("[User]\nLanguage=fr_FR.UTF-8\nXSession=gnome\n", encoding="utf-8")
    machine = tmp_path / "locale"
    machine.write_text("LANG=en_US.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (account, machine))
    assert settings.system_language() == "fr"


def test_the_kde_session_file_answers_when_the_environment_is_silent(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    kde = tmp_path / "plasma-localerc"
    kde.write_text("[Locale]\nLANG=nl_NL.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (kde,))
    assert settings.system_language() == "nl"


def test_an_account_record_naming_no_language_the_app_reads_leaves_the_machine_answer(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "_apple_languages", lambda: "")
    for name in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    account = tmp_path / "freebox"
    account.write_text("[User]\nLanguage=cy_GB.UTF-8\n", encoding="utf-8")
    machine = tmp_path / "locale"
    machine.write_text("LANG=de_DE.UTF-8\n", encoding="utf-8")
    monkeypatch.setattr(settings, "_locale_files", lambda: (account, machine))
    assert settings.system_language() == "de"


def test_the_files_asked_for_are_the_ones_a_linux_desktop_writes(monkeypatch, tmp_path) -> None:
    """The real walk, not a stand-in: the account record and both machine files are named."""
    monkeypatch.setenv("HOME", str(tmp_path))
    paths = [str(path) for path in settings._locale_files()]
    assert str(tmp_path / ".config" / "user-dirs.locale") in paths
    assert str(tmp_path / ".config" / "plasma-localerc") in paths
    assert any("AccountsService" in path for path in paths), "the record the desktop settings write"
    assert "/etc/default/locale" in paths and "/etc/locale.conf" in paths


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


def test_the_folders_one_box_held_are_kept_in_order(tmp_path, monkeypatch) -> None:
    """A folder is picked again instead of retyped, so the box lists them most recent first."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = settings.load()
    settings.remember_folder(options, "output_dir", tmp_path / "first")
    settings.remember_folder(options, "output_dir", str(tmp_path / "second"))
    settings.remember_folder(options, "output_dir", tmp_path / "first")
    settings.save(options)
    assert settings.folder_choices(settings.load(), "output_dir") == [
        str(tmp_path / "first"),
        str(tmp_path / "second"),
    ]


def test_one_folder_box_s_history_is_not_another_s(tmp_path, monkeypatch) -> None:
    """The folder the packs live in and the folder a story is written to are different
    answers, and a history of one is noise in the other."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = settings.load()
    settings.remember_folder(options, "input_dir", tmp_path / "packs")
    settings.remember_folder(options, "output_dir", tmp_path / "stories")
    assert settings.folder_choices(options, "input_dir") == [str(tmp_path / "packs")]
    assert settings.folder_choices(options, "output_dir") == [str(tmp_path / "stories")]


def test_a_folder_box_keeps_only_the_folders_it_was_last_pointed_at(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = settings.load()
    for n in range(settings.FOLDER_CHOICES + 4):
        settings.remember_folder(options, "output_dir", tmp_path / f"out{n}")
    kept = settings.folder_choices(options, "output_dir")
    assert len(kept) == settings.FOLDER_CHOICES, "the list a box offers stays readable"
    assert kept[0] == str(tmp_path / f"out{settings.FOLDER_CHOICES + 3}")
    assert str(tmp_path / "out0") not in kept


def test_a_folder_box_left_empty_remembers_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    options = settings.load()
    settings.remember_folder(options, "output_dir", None)
    settings.remember_folder(options, "output_dir", "")
    assert settings.folder_choices(options, "output_dir") == []


def test_a_file_written_before_the_folder_lists_had_one(tmp_path, monkeypatch) -> None:
    """Up to 1.8.9 no folder history was saved, and such a file still loads."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "daisy2telmi").mkdir(parents=True)
    (tmp_path / "daisy2telmi" / "config.json").write_text(
        json.dumps({"output_dir": "/stories", "folder_history": ["retyped"]}), encoding="utf-8"
    )
    assert settings.load()["output_dir"] == "/stories"
    assert settings.folder_choices(settings.load(), "output_dir") == []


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
