"""The story names this app keeps: what the two lists give, and what the cache does with them."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from daisy2telmi import settings, story_names


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)


@pytest.fixture
def lists(monkeypatch):
    """Both stores, answered from memory instead of over the network."""
    official = {
        "aaaa-1": {"title": "Treasure", "locales": {"fr_FR": "Le trésor", "en_GB": "Treasure"}},
        "bbbb-2": {"title": "Le loup", "locales": {"fr_FR": "Le loup"}},
    }
    community = {"cccc-3": {"title": "A friend's story"}}

    def install(official_map=official, community_map=community):
        monkeypatch.setitem(story_names.FETCHERS, "official", lambda: dict(official_map))
        monkeypatch.setitem(story_names.FETCHERS, "community", lambda: dict(community_map))

    install()
    return official, community


def test_refresh_writes_both_lists(cache_dir, lists) -> None:
    counts = story_names.refresh()
    assert counts == {"official": 2, "community": 1}
    known, written = story_names.count()
    assert known == 3
    assert datetime.fromisoformat(written)


def test_the_cache_holds_every_uuid_it_was_given(cache_dir, lists) -> None:
    story_names.refresh()
    saved = json.loads(story_names.cache_path().read_text(encoding="utf-8"))
    assert sorted(saved["names"]) == ["aaaa-1", "bbbb-2", "cccc-3"]


def test_a_refresh_leaves_no_temporary_file_behind(cache_dir, lists) -> None:
    story_names.refresh()
    assert list(settings.data_dir().glob("*.new")) == []


def test_the_official_title_is_the_one_in_the_languages_asked_for(cache_dir, lists) -> None:
    story_names.refresh()
    assert story_names.title("AAAA-1", "fr") == "Le trésor"
    assert story_names.title("AAAA-1", "en") == "Treasure"
    # The store sells this one in French only: the language asked for cannot be served.
    assert story_names.title("BBBB-2", "de") == "Le loup"


def test_a_language_with_no_locale_of_its_own_takes_the_store_title(cache_dir, lists) -> None:
    story_names.refresh()
    assert story_names.title("AAAA-1", "it") == "Treasure"


def test_the_second_locale_of_a_language_is_used_when_the_first_is_absent(cache_dir, monkeypatch) -> None:
    monkeypatch.setitem(
        story_names.FETCHERS, "official", lambda: {"X-1": {"title": "A", "locales": {"en_GB": "B"}}}
    )
    monkeypatch.setitem(story_names.FETCHERS, "community", lambda: {})
    story_names.refresh()
    assert story_names.title("x-1", "en") == "B"


def test_a_uuid_is_found_whatever_case_the_card_writes_it_in(cache_dir, lists) -> None:
    story_names.refresh()
    assert story_names.title("aaaa-1") == "Treasure"
    assert story_names.title("AAAA-1") == "Treasure"


def test_a_story_no_list_names_has_no_title(cache_dir, lists) -> None:
    story_names.refresh()
    assert story_names.title("dddd-4") == ""


def test_a_name_says_which_list_gave_it(cache_dir, lists) -> None:
    story_names.refresh()
    assert story_names.source("AAAA-1") == "official"
    assert story_names.source("cccc-3") == "community"
    assert story_names.source("dddd-4") == ""


def test_a_story_both_lists_name_stays_the_store_sells_it(cache_dir, monkeypatch) -> None:
    """The community list may be the one whose title is shown, but the story was sold by the store."""
    monkeypatch.setitem(
        story_names.FETCHERS, "official", lambda: {"a-1": {"title": "Der Wolf", "locales": {"de_DE": "Der Wolf"}}}
    )
    monkeypatch.setitem(story_names.FETCHERS, "community", lambda: {"a-1": {"title": "A neighbour's title"}})
    story_names.refresh()
    assert story_names.title("a-1") == "A neighbour's title"
    assert story_names.title("a-1", "de") == "Der Wolf", "the title the store sells it in is kept"
    assert story_names.source("A-1") == "official"


def test_ensure_fetches_once_and_never_again(cache_dir, lists) -> None:
    assert story_names.ensure() == {"official": 2, "community": 1}
    assert story_names.ensure() is None


def _aged(cache_dir, seconds: int) -> None:
    """Rewrites the cache as if it had been written `seconds` ago."""
    saved = json.loads(story_names.cache_path().read_text(encoding="utf-8"))
    when = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    saved["written"] = when.isoformat(timespec="seconds")
    story_names.cache_path().write_text(json.dumps(saved), encoding="utf-8")


def test_a_copy_younger_than_three_days_is_kept(cache_dir, lists) -> None:
    story_names.refresh()
    _aged(cache_dir, story_names.AGE - 60)
    assert story_names.ensure() is None


def test_a_copy_older_than_three_days_is_asked_again(cache_dir, lists) -> None:
    story_names.refresh()
    _aged(cache_dir, story_names.AGE + 60)
    assert story_names.ensure() == {"official": 2, "community": 1}


def test_ensure_asks_again_when_no_list_answered(cache_dir, monkeypatch) -> None:
    def down():
        raise OSError("no network")

    monkeypatch.setitem(story_names.FETCHERS, "official", down)
    monkeypatch.setitem(story_names.FETCHERS, "community", down)
    assert story_names.ensure() == {"official": 0, "community": 0}
    # Nothing was written, so the next start is still a first start.
    assert not story_names.cache_path().exists()
    assert story_names.ensure() == {"official": 0, "community": 0}


def test_a_store_that_is_down_keeps_the_names_it_gave_before(cache_dir, lists, monkeypatch) -> None:
    story_names.refresh()

    def down():
        raise OSError("no network")

    monkeypatch.setitem(story_names.FETCHERS, "official", down)
    assert story_names.refresh() == {"official": 0, "community": 1}
    assert story_names.title("AAAA-1") == "Treasure"
    assert story_names.count()[0] == 3


def test_a_cache_that_cannot_be_read_names_nothing(cache_dir) -> None:
    story_names.cache_path().write_text("not json at all", encoding="utf-8")
    assert story_names.load() == {}
    assert story_names.count() == (0, "")


def test_an_entry_with_no_title_is_left_out(cache_dir, monkeypatch) -> None:
    monkeypatch.setitem(story_names.FETCHERS, "official", lambda: {"X-1": {"title": ""}, "X-2": {"title": "Kept"}})
    monkeypatch.setitem(story_names.FETCHERS, "community", lambda: {})
    story_names.refresh()
    assert sorted(story_names.load()) == ["x-2"]


def test_the_official_list_is_read_as_the_store_serves_it(cache_dir, monkeypatch) -> None:
    """The shape the Lunii store answers with, taken from what it serves today."""
    body = {
        "response": {
            "pack-1": {
                "uuid": "9A36CCCD-A3F6-BFFA-A554-78E877D089B2",
                "title": "Le trésor de Calico Jack",
                "localized_infos": {
                    "fr_FR": {"title": "Le trésor de Calico Jack"},
                    "en_US": {"title": None},
                    "it_IT": {"title": "Il tesoro di Calico Jack"},
                },
            },
            "pack-2": {"uuid": "", "title": "No uuid"},
            "pack-3": {"uuid": "E-3", "title": ""},
        }
    }
    asked = _answers(monkeypatch, {"token": {"response": {"token": {"server": "t"}}}, "packs": body})
    found = story_names._official()
    assert asked == [story_names.TOKEN_URL, story_names.OFFICIAL_URL]
    assert sorted(found) == ["9a36cccd-a3f6-bffa-a554-78e877d089b2"]
    assert found["9a36cccd-a3f6-bffa-a554-78e877d089b2"]["locales"]["it_IT"] == "Il tesoro di Calico Jack"


def test_the_community_list_is_read_as_the_project_keeps_it(cache_dir, monkeypatch) -> None:
    body = {"a": {"uuid": "C-1", "title": " Une histoire ", "description": "x"}, "b": {"uuid": "", "title": "x"}}
    _answers(monkeypatch, {"community": body})
    assert story_names._community() == {"c-1": {"title": "Une histoire"}}


def _answers(monkeypatch, bodies: dict[str, object]) -> list[str]:
    """Feed the fetchers canned bodies instead of web answers, and record which were asked for."""
    asked: list[str] = []
    urls = {
        story_names.TOKEN_URL: "token",
        story_names.OFFICIAL_URL: "packs",
        story_names.COMMUNITY_URL: "community",
    }

    def canned(url, headers=None):
        asked.append(url)
        return json.dumps(bodies[urls[url]])

    monkeypatch.setattr(story_names, "_read", canned)
    return asked
