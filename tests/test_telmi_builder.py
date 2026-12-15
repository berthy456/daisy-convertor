"""JSON builder tests; no audio, no ffmpeg, no network."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from PIL import Image

from daisy2telmi import lif, tts
from daisy2telmi.images import card_png, placeholder_png
from daisy2telmi.extractor import AudioSegment, Book, Chapter, Item, ItemOp
from daisy2telmi.telmi_builder import (
    Announce,
    StoryError,
    card_language,
    build_card_audio,
    build_metadata,
    build_nodes,
    build_notes,
    build_story,
    narrate,
    part_title,
    pause_points,
    story_dir_name,
    story_uuid,
)
from nodes_validator import validate_nodes

SAMPLE = ["s0", "s1", "s2"]


def make_book(**overrides) -> Book:
    defaults = dict(
        title="ごんぎつね",
        chapters=(),
        front_matter=(),
        author="新美南吉",
        language="ja",
        publisher="ATDO",
        narrator="持田怜香",
        identifier="81353847207-020",
    )
    defaults.update(overrides)
    return Book(**defaults)


def test_the_cards_take_the_language_the_pack_declares() -> None:
    assert card_language(Announce(language="en"), make_book(language="fr")) == ("fr", "the pack's metadata")


def test_a_language_the_user_pinned_stands_over_the_book() -> None:
    announce = Announce(language="de", auto_language=False)
    assert card_language(announce, make_book(language="fr")) == ("de", "the language you chose")


def test_a_pack_that_says_nothing_is_read_off_the_words_it_carries() -> None:
    book = make_book(
        language=None,
        title="Le loup et l'agneau",
        chapters=(
            Chapter("Un", (), body="Le loup sortit de la foret. Il cherchait de quoi manger un agneau."),
            Chapter("Deux", (), body="Un agneau buvait a la riviere quand le loup vint vers lui."),
        ),
    )
    assert card_language(Announce(language="en"), book) == ("fr", "the pack's own text")


def test_a_pack_that_declares_a_language_with_no_words_here_says_so() -> None:
    assert card_language(Announce(language="en"), make_book()) == (
        "en",
        "your machine: the pack says ja, which has no words here",
    )


def test_nodes_have_no_structural_problems() -> None:
    assert validate_nodes(build_nodes(SAMPLE)) == []


def test_single_chapter_story_is_valid() -> None:
    nodes = build_nodes(["s0"])
    assert validate_nodes(nodes) == []
    assert nodes["stages"]["s0"]["ok"] is None


def test_start_action_enters_the_first_chapter_card() -> None:
    nodes = build_nodes(SAMPLE)
    assert nodes["startAction"] == {"action": "m", "index": 0}


def test_the_menu_lists_every_chapter_card_in_order() -> None:
    nodes = build_nodes(SAMPLE)
    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m1"}, {"stage": "m2"}]


def test_a_card_shows_its_image_and_waits_for_ok() -> None:
    """A card has no audio, so autoplay must stay off or the player skips it."""
    card = build_nodes(SAMPLE)["stages"]["m1"]
    assert card == {
        "image": "m1.png",
        "audio": None,
        "ok": {"action": "s1", "index": 0},
        "home": None,
        "control": {"ok": True, "home": True, "autoplay": False},
    }


CARDS = ["c0.mp3", "c1.mp3", "c2.mp3"]


def test_a_telmi_card_carries_no_role() -> None:
    """`role` is a field of the Flam runtime's own graph; a Telmi pack has no use for it."""
    assert "role" not in build_nodes(SAMPLE, CARDS)["stages"]["m1"]


def test_a_flam_card_is_marked_a_spoken_title() -> None:
    """The Flam gauge counts every stage it reads aloud, so a card that only announces the
    part it leads into would be counted beside that part.

    `role = "title"` is the runtime's marker for an announced title: the card is still read
    and still shown, and is left out of the chapter count. The part behind it keeps no role,
    so it stays the chapter the gauge counts and the chapter menu lists.
    """
    nodes = build_nodes(SAMPLE, CARDS, card_role="title")
    assert nodes["stages"]["m1"] == {
        "image": "m1.png",
        "audio": "c1.mp3",
        "ok": {"action": "s1", "index": 0},
        "home": None,
        "control": {"ok": True, "home": True, "autoplay": False},
        "role": "title",
    }
    assert "role" not in nodes["stages"]["s1"]
    assert validate_nodes(nodes) == []


def test_a_part_hidden_behind_a_chapter_is_not_a_title() -> None:
    """A hidden part has no card announcing it, so it carries no announcement either."""
    nodes = build_nodes(SAMPLE, CARDS, card_role="title", **HINT)
    assert "role" not in nodes["stages"]["s2"]


def test_a_chapter_returns_to_the_next_card() -> None:
    """A chapter runs on by itself and waits for no button, which is what lets
    either player put it on its bedtime playlist: Telmi OS reads these same two
    controls (`stories_reader.h:744`), and a Lunii is told in one word that
    `lunii.build_story_json` writes."""
    stage = build_nodes(SAMPLE)["stages"]["s1"]
    assert stage["audio"] == "s1.mp3"
    assert stage["image"] is None
    assert stage["ok"] == {"action": "m2", "index": 0}
    assert stage["home"] == {"action": "m", "index": 1}
    assert stage["control"] == {"ok": False, "home": True, "autoplay": True}


def test_last_chapter_ends_the_story() -> None:
    """Published packs use a null `ok` to end, not a wrap-around to the menu."""
    assert build_nodes(SAMPLE)["stages"]["s2"]["ok"] is None


def test_a_part_that_waits_for_an_answer_waits_for_ok() -> None:
    """A game node asks its question, plays it, and stays on its picture until the
    player answers. `ok` has to be live there: a stage that waits for nothing and
    advances by nothing is a dead end."""
    nodes = build_nodes(SAMPLE, chapter_autoplay=[True, False, True])
    assert nodes["stages"]["s1"]["control"] == {"ok": True, "home": True, "autoplay": False}
    assert nodes["stages"]["s0"]["control"] == {"ok": False, "home": True, "autoplay": True}
    assert validate_nodes(nodes) == []


HINT = dict(chapter_hidden=[False, False, True], chapter_back=[None, 2, None])


def test_a_part_only_the_back_button_reaches_gets_no_card(tmp_path) -> None:
    """The hint a chapter keeps behind its Back button is a part of the story, but
    nothing announces it: no card, and no place in the chapter menu."""
    nodes = build_nodes(SAMPLE, **HINT)

    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m1"}]
    assert "m2" not in nodes["stages"]
    assert nodes["stages"]["s1"]["home"] == {"action": "s2", "index": 0}
    assert validate_nodes(nodes) == []


def test_the_hidden_part_leads_back_to_the_chapter_that_kept_it() -> None:
    """Its OK press replays the chapter the player left; its own Back button gives
    up on the hint and lands on the chapter menu, at the card of that chapter."""
    hint = build_nodes(SAMPLE, **HINT)["stages"]["s2"]

    assert hint["ok"] == {"action": "s1", "index": 0}
    assert hint["home"] == {"action": "m", "index": 1}
    assert hint["control"] == {"ok": True, "home": True, "autoplay": False}


def test_a_chapter_running_on_leads_to_the_next_card_not_the_part_after_it() -> None:
    """A chapter that runs on by itself is carried to the next chapter the player is
    taken to, not to the hint sitting at the end of the part list."""
    nodes = build_nodes(SAMPLE, chapter_hidden=[False, True, False], chapter_back=[1, None, None])

    assert nodes["stages"]["s0"]["ok"] == {"action": "m2", "index": 0}
    assert nodes["stages"]["s2"]["ok"] is None
    assert validate_nodes(nodes) == []


BRANCH = dict(chapter_next=[(1,), (0, 2), ()])


def test_a_story_that_branches_writes_no_chapter_menu() -> None:
    """Neither published interactive pack holds a chapter menu: their stages are the
    scenes, and `startAction` is named after the first of them."""
    nodes = build_nodes(SAMPLE, menu=False)

    assert "m" not in nodes["actions"]
    assert not any(name.startswith("m") for name in nodes["stages"])
    assert nodes["startAction"] == {"action": "s0", "index": 0}
    assert validate_nodes(nodes) == []


def test_a_branching_story_leads_onto_the_scene_a_choice_reaches() -> None:
    """A choice names the parts themselves, not a card the player presses through to
    reach the part it was scrolled onto."""
    nodes = build_nodes(SAMPLE, **BRANCH, menu=False)

    assert nodes["stages"]["s1"]["ok"] == {"action": "c1", "index": 0}
    assert nodes["actions"]["c1"] == [{"stage": "s0"}, {"stage": "s2"}]
    assert nodes["stages"]["s0"]["ok"] == {"action": "s1", "index": 0}
    assert nodes["stages"]["s2"]["ok"] is None
    assert validate_nodes(nodes) == []


def test_a_choice_is_asked_because_its_options_wait() -> None:
    """A player that reaches an autoplaying option takes it without ever showing the
    wheel, so every option of a choice waits for OK and the part asking it runs on."""
    nodes = build_nodes(SAMPLE, **BRANCH, menu=False)

    assert [nodes["stages"][f"s{k}"]["control"] for k in range(3)] == [
        {"ok": True, "home": True, "autoplay": False},
        {"ok": False, "home": True, "autoplay": True},
        {"ok": True, "home": True, "autoplay": False},
    ]


def test_a_book_read_with_a_menu_keeps_its_parts_running_on() -> None:
    """There the wheel holds the cards, and a card scrolled onto already waits for OK;
    the part behind it runs on as the book was cut."""
    nodes = build_nodes(SAMPLE, card_autoplay=True, **BRANCH)

    assert [nodes["stages"][f"m{k}"]["control"]["autoplay"] for k in range(3)] == [False, True, False]
    assert [nodes["stages"][f"s{k}"]["control"]["autoplay"] for k in range(3)] == [True, True, True]


def test_a_branching_story_hands_the_back_button_to_the_player() -> None:
    """A published stage names its Back button after itself, which is how it leaves the
    Back button to the player's own way out of the story rather than onto a menu."""
    nodes = build_nodes(SAMPLE, menu=False)

    assert [nodes["stages"][f"s{k}"]["home"] for k in range(3)] == [
        {"action": f"s{k}", "index": 0} for k in range(3)
    ]


def test_a_branching_story_carries_no_announcement_stage() -> None:
    """With no card there is nothing to announce a part with: the card audio it was
    given has no stage to play on."""
    nodes = build_nodes(SAMPLE, [f"c{k}.mp3" for k in range(3)], card_role="title", menu=False)

    assert all("role" not in stage for stage in nodes["stages"].values())
    assert all(stage["audio"] is None or stage["audio"].startswith("s") for stage in nodes["stages"].values())


def test_a_branching_story_names_no_card_in_its_notes() -> None:
    book = make_book(
        chapters=(
            Chapter("Un", (AudioSegment(Path("a.mp3")),), next=(1,)),
            Chapter("Deux", (AudioSegment(Path("b.mp3")),), next=(0,)),
        )
    )
    notes = build_notes(book, menu=False)

    assert sorted(notes) == ["s0", "s1"]
    assert notes["s0"]["title"] == "Un"


def test_a_branching_story_is_written_as_its_scenes(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, images

    rendered: list[str] = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: rendered.append(dest.name) or "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: rendered.append(dest.name) or "silence")
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: True)

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), next=(1,)),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), next=(0, 2)),
                Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), next=()),
            )
        ),
        out,
        Announce(mode="chapter"),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert "m" not in nodes["actions"]
    assert nodes["startAction"] == {"action": "s0", "index": 0}
    assert nodes["stages"]["s1"]["ok"] == {"action": "c1", "index": 0}
    # No card to speak a chapter over: the announcement audio is never made.
    assert "c0.mp3" not in rendered
    assert validate_nodes(nodes) == []


def test_a_branching_part_that_brought_no_picture_is_left_without_one(tmp_path, monkeypatch) -> None:
    """The published branching packs leave such a stage with `image: null`, and their
    player keeps showing the picture of the part before it."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: True)

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), next=(1, 2)),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), next=()),
                Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), next=()),
            )
        ),
        out,
        Announce(mode="chapter"),
        pictures=(tmp_path / "own.png", None, None),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert nodes["stages"]["s0"]["image"] == "s0.png"
    assert [nodes["stages"][f"s{k}"]["image"] for k in (1, 2)] == [None, None]
    assert validate_nodes(nodes) == []


def test_a_branching_story_asks_for_no_card_picture(tmp_path, monkeypatch) -> None:
    """The card pictures are drawn by `write_cover`. A branching story names none of them
    in its graph, so it asks for none."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list[bool] = []
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: asked.append(named["cards"]) or True)

    branch = (
        Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), next=(1, 2)),
        Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), next=()),
        Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), next=()),
    )
    book = (
        Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),)),
        Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),)),
    )
    for out, chapters in ((tmp_path / "branch", branch), (tmp_path / "ordered", book)):
        build_story(
            make_book(chapters=chapters),
            out,
            Announce(mode="chapter"),
            pictures=(tmp_path / "own.png",) + (None,) * (len(chapters) - 1),
        )

    assert asked == [[False] * 3, [True] * 2]


def test_a_listed_chapter_card_is_asked_for_over_the_picture_its_own_story_gave_it(tmp_path, monkeypatch) -> None:
    """`card_pictures` reaches the card, and only the card: the part keeps its own ground."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list[list] = []
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: asked.append(named["card_grounds"]) or True)

    chapters = (
        Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), listed=True, card_image=tmp_path / "key1.png"),
        Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), listed=True, card_image=tmp_path / "key2.png"),
        Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), card_image=tmp_path / "key3.png"),
    )
    build_story(
        make_book(chapters=chapters),
        tmp_path / "story",
        Announce(mode="chapter"),
        pictures=[tmp_path / "scene.png"] * 3,
        card_pictures=[chapter.card_image for chapter in chapters],
    )

    assert asked == [[tmp_path / "key1.png", tmp_path / "key2.png", None]], (
        "the card the story lists takes its own picture; the part it introduces is not a card"
    )


def test_a_chapter_card_letters_the_chapters_its_own_book_numbers_beside_it(tmp_path, monkeypatch) -> None:
    """A story that gives each of its chapters a key is one the listener picks a chapter out
    of, so its cards are lettered as that list: the counter carries its number alone, and the
    two names beside it are the ones its own numbering puts there, not the parts sitting
    either side of the card."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list[tuple] = []
    monkeypatch.setattr(
        images,
        "write_cover",
        lambda *args, **named: asked.append((args[2], args[12], named["neighbours"])) or True,
    )

    chapters = (
        Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), listed=True, listed_at=2, card_image=tmp_path / "k1.png"),
        Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), listed=True, listed_at=3, card_image=tmp_path / "k2.png"),
        Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), listed=True, listed_at=1, card_image=tmp_path / "k3.png"),
    )
    build_story(
        make_book(chapters=chapters),
        tmp_path / "story",
        Announce(mode="chapter"),
        pictures=[tmp_path / "scene.png"] * 3,
        card_pictures=[chapter.card_image for chapter in chapters],
    )

    labels, titles, neighbours = asked[0]
    assert titles == ["UN", "DEUX", "TROIS"], "each card letters its own chapter's name"
    assert labels == ["2/3", "3/3", "1/3"], "and its number alone: the name it stands under says which chapter it is"
    assert neighbours == [("TROIS", "DEUX"), ("UN", ""), ("", "UN")], (
        "the names beside a chapter are the ones its own book numbers beside it"
    )


def test_a_story_that_gives_its_chapters_no_keys_still_says_the_chapter_word(tmp_path, monkeypatch) -> None:
    """The counter drops the word only where the card is a list of chapter names: a story
    whose cards are covers keeps it."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list[list] = []
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: asked.append(args[2]) or True)

    chapters = (
        Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), listed=True),
        Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), listed=True),
        Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),)),
    )
    build_story(
        make_book(chapters=chapters),
        tmp_path / "story",
        Announce(mode="chapter"),
        pictures=[tmp_path / "scene.png"] * 3,
    )

    assert asked[0][:2] == ["CHAPTER 1/2", "CHAPTER 2/2"]
    assert asked[0][2:] == [""], "a part that is not a card carries no counter at all"


def test_the_screen_a_story_drew_its_pictures_for_reaches_the_cards_they_are_drawn_on(tmp_path, monkeypatch) -> None:
    """A story drawn for a small screen gets its pictures grown by the ratio to ours, and that
    needs the screen it was drawn for to reach the drawing at all."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list = []
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: asked.append(named["own_screen"]) or True)

    build_story(
        make_book(chapters=(Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),)),)),
        tmp_path / "story",
        Announce(mode="off"),
        pictures=[tmp_path / "scene.png"],
        own_screen=(320, 212),
    )

    assert asked == [(320, 212)]


def test_the_menu_holds_only_the_parts_the_story_lists() -> None:
    """A story the store sold numbers its chapters on the card it announces each one on,
    and its own list holds those and none of the screens a chapter runs through. HOME from
    such a screen lands on the card of the chapter it runs through."""
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, True])

    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m2"}]
    assert sorted(name for name in nodes["stages"] if name.startswith("m")) == ["m0", "m2"]
    assert nodes["stages"]["s1"]["home"] == {"action": "m", "index": 0}
    assert validate_nodes(nodes) == []


def test_a_listed_chapter_holds_the_slot_the_menu_counts() -> None:
    """The menu's slots are counted over the cards it holds, not over the parts of the
    story, or a chapter listed far down asks for a slot the menu never wrote."""
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, True])

    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m2"}]
    assert nodes["stages"]["s2"]["home"] == {"action": "m", "index": 1}
    assert validate_nodes(nodes) == []


def test_home_lands_on_the_chapter_card_and_leaves_from_it() -> None:
    """HOME from a part lands on the card of its chapter, as the published packs write it, and
    HOME from that card names the silent scene that ends the story. A card whose HOME led back
    onto itself is what the player felt as a frozen Back button: every press replayed the same
    screen."""
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, True], menu_back=True)

    assert nodes["stages"]["s0"]["home"] == {"action": "m", "index": 0}
    assert nodes["stages"]["s1"]["home"] == {"action": "m", "index": 0}
    assert nodes["stages"]["s2"]["home"] == {"action": "m", "index": 1}
    assert nodes["stages"]["m0"]["home"] == {"action": "backAction", "index": 0}
    assert nodes["actions"]["backAction"] == [{"stage": "backStage"}]
    assert nodes["stages"]["backStage"] == {
        "image": None,
        "audio": None,
        "ok": {"action": "backChildAction", "index": 0},
        "home": {"action": "backAction", "index": 0},
        "control": {"ok": True, "home": False, "autoplay": True},
    }
    assert validate_nodes(nodes) == []


def test_a_second_home_leaves_the_story() -> None:
    """An action with no entry is the published packs' own way out, and `backChildAction` is
    left empty for exactly that: the player is back at the story list, not on a chapter."""
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, True], menu_back=True)

    assert nodes["actions"]["backChildAction"] == []
    assert validate_nodes(nodes) == []


def test_no_home_lands_on_the_part_it_was_pressed_on() -> None:
    """A part whose HOME names the part itself answers every press by replaying that part, and
    the player has no way out of the story. HOME leads to a card instead, in either menu."""
    for nodes in (
        build_nodes(SAMPLE, menu_parts=[True, False, True], menu_back=True),
        build_nodes(SAMPLE, menu_parts=[True, False, True]),
    ):
        for name, stage in nodes["stages"].items():
            home = stage["home"]
            # `backStage` names itself in the published packs too, and its control closes HOME.
            if home is None or name == "backStage":
                continue
            landed = nodes["actions"][home["action"]][home["index"]]["stage"]
            assert landed != name, f"{name}'s HOME lands on {landed}"


def test_the_chapter_list_follows_the_numbers_the_story_gives_its_chapters() -> None:
    """The Flam's chapter view walks the numbers 1..n and takes the chapter carrying each,
    so a story whose own path reaches its chapters in another order is still listed the way
    its book lists them. The story still runs in its own order; only the list moves."""
    nodes = build_nodes(SAMPLE, menu_back=True, chapter_order=[3, 1, 2])

    assert [entry["stage"] for entry in nodes["actions"]["m"]] == ["m1", "m2", "m0"]
    assert nodes["startAction"] == {"action": "m", "index": 2}
    assert nodes["stages"]["s0"]["ok"] == {"action": "m1", "index": 0}, "the story still runs in its own order"
    assert nodes["stages"]["s0"]["home"] == {"action": "m", "index": 2}, "and HOME lands on its own slot"
    assert validate_nodes(nodes) == []


def test_a_story_the_player_numbers_is_written_in_the_order_it_numbers_them(tmp_path, monkeypatch) -> None:
    """Read through `build_story`, where the card pictures and the card sounds are named by
    the same slots the chapter menu counts them in."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: True)

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), listed=True, listed_at=3),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), listed=True, listed_at=1),
                Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), listed=True, listed_at=2),
            )
        ),
        out,
        Announce(mode="chapter"),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [entry["stage"] for entry in nodes["actions"]["m"]] == ["m1", "m2", "m0"]
    assert nodes["startAction"] == {"action": "m", "index": 2}
    assert [nodes["stages"][f"s{k}"]["home"]["index"] for k in (0, 1, 2)] == [2, 0, 1]
    assert validate_nodes(nodes) == []


def test_a_story_that_numbers_only_some_of_its_chapters_keeps_its_own_order() -> None:
    """A story that numbers some of its parts says nothing about the rest, so nothing here
    can say where its book would have put them."""
    nodes = build_nodes(SAMPLE, chapter_order=[3, None, 1])

    assert [entry["stage"] for entry in nodes["actions"]["m"]] == ["m0", "m1", "m2"]
    assert validate_nodes(nodes) == []


def test_a_story_with_one_chapter_needs_no_way_back_to_it() -> None:
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, False], menu_back=True)

    assert "backAction" not in nodes["actions"]
    assert nodes["stages"]["s0"]["home"] == {"action": "m", "index": 0}
    assert nodes["stages"]["m0"]["home"] is None
    assert validate_nodes(nodes) == []


def test_a_story_the_player_never_lists_keeps_its_own_back() -> None:
    nodes = build_nodes(SAMPLE, menu_parts=[True, False, True])

    assert "backAction" not in nodes["actions"]
    assert nodes["stages"]["m0"]["home"] is None
    assert validate_nodes(nodes) == []


def test_a_story_whose_list_starts_later_opens_on_its_first_part() -> None:
    """The menu holds the chapters the story lists, but the story still begins on its first
    part, or the parts before the first listed chapter would have nothing leading to them."""
    nodes = build_nodes(SAMPLE, menu_parts=[False, True, True])

    assert nodes["startAction"] == {"action": "s0", "index": 0}
    assert nodes["actions"]["m"] == [{"stage": "m1"}, {"stage": "m2"}]
    assert validate_nodes(nodes) == []


def test_a_move_to_an_unlisted_part_names_the_part_itself() -> None:
    """The player is not pressed through a card the story never showed."""
    nodes = build_nodes(SAMPLE, **BRANCH, menu_parts=[True, False, True])

    assert nodes["stages"]["s0"]["ok"] == {"action": "s1", "index": 0}
    assert validate_nodes(nodes) == []


def test_a_choice_names_the_card_of_one_option_and_the_stage_of_another() -> None:
    nodes = build_nodes(SAMPLE, **BRANCH, menu_parts=[True, False, False])

    assert nodes["actions"]["c1"] == [{"stage": "m0"}, {"stage": "s2"}]
    assert validate_nodes(nodes) == []


def test_a_branching_story_that_numbers_its_own_chapters_keeps_the_menu(tmp_path, monkeypatch) -> None:
    """The chapter list is the story's own, so branching among the parts it lists does not
    take the list away."""
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: True)

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), next=(1, 2), listed=True),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), next=()),
                Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), next=(), listed=True),
            )
        ),
        out,
        Announce(mode="chapter"),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m2"}]
    assert nodes["actions"]["c0"] == [{"stage": "s1"}, {"stage": "m2"}]
    assert validate_nodes(nodes) == []


def test_only_a_listed_part_is_drawn_a_card(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    asked: list[list[bool]] = []
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: asked.append(named["cards"]) or True)

    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), listed=True),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),)),
                Chapter("Trois", (AudioSegment(tmp_path / "c.mp3"),), listed=True),
            )
        ),
        tmp_path / "story",
        Announce(mode="chapter"),
        pictures=(tmp_path / "own.png",) + (None,) * 2,
    )

    assert asked == [[True, False, True]]


def test_the_notes_name_only_the_parts_the_menu_holds() -> None:
    book = make_book(
        chapters=(
            Chapter("Un", (AudioSegment(Path("a.mp3")),), listed=True),
            Chapter("Deux", (AudioSegment(Path("b.mp3")),)),
            Chapter("Trois", (AudioSegment(Path("c.mp3")),), listed=True),
        )
    )
    notes = build_notes(book, True, [True, False, True])

    assert sorted(notes) == ["m0", "m2", "s0", "s1", "s2"]
    assert notes["m0"]["notes"] == "Un"


def test_a_story_that_runs_in_order_keeps_its_chapter_menu(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, images

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(images, "write_cover", lambda *args, **named: True)

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),)),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),)),
            )
        ),
        out,
        Announce(mode="chapter"),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert nodes["actions"]["m"] == [{"stage": "m0"}, {"stage": "m1"}]
    assert nodes["startAction"] == {"action": "m", "index": 0}


def test_a_hidden_part_is_spoken_but_never_lettered_on_a_card(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, images
    from daisy2telmi.extractor import AudioSegment

    seen: dict[str, list] = {}

    def draw(source, out_dir, labels, texts, *args, **named):
        seen["labels"] = list(labels)
        (out_dir / "images").mkdir(parents=True, exist_ok=True)
        for index in range(len(labels)):
            (out_dir / "images" / f"m{index}.png").write_bytes(b"card")
        (out_dir / "images" / images.PLAY_IMAGE).write_bytes(b"cover")

    rendered: list[str] = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: rendered.append(dest.name) or "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: rendered.append(dest.name) or "silence")
    monkeypatch.setattr(images, "write_cover", draw)

    cover = tmp_path / "cover.png"
    cover.write_bytes(b"x")
    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),)),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), back=2),
                Chapter("Indice", (AudioSegment(tmp_path / "h.mp3"),), hidden=True),
            )
        ),
        out,
        Announce(mode="off"),
        cover=cover,
    )

    assert rendered[:3] == ["s0.mp3", "s1.mp3", "s2.mp3"]
    assert seen["labels"][2] == ""
    assert seen["labels"][0] and seen["labels"][1]
    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert nodes["stages"]["s1"]["home"] == {"action": "s2", "index": 0}
    assert validate_nodes(nodes) == []


def test_a_chapter_can_carry_its_own_picture() -> None:
    """A captioned part shows its sentence while its audio plays; a stage left with
    no picture keeps showing the card it was read from."""
    nodes = build_nodes(SAMPLE, chapter_images=["s0.png", None, "s2.png"])
    assert nodes["stages"]["s0"]["image"] == "s0.png"
    assert nodes["stages"]["s1"]["image"] is None
    assert validate_nodes(nodes) == []


def test_a_part_the_story_wrote_no_audio_for_names_none() -> None:
    """The stage that carries only its picture, its inventory change or the choice it
    offers has no sound to play: it says so, rather than naming a file never written."""
    nodes = build_nodes(SAMPLE, chapter_audio=["s0.mp3", None, "s2.mp3"])

    assert [nodes["stages"][f"s{k}"]["audio"] for k in range(3)] == ["s0.mp3", None, "s2.mp3"]
    assert validate_nodes(nodes) == []


def test_a_chapter_with_no_picture_of_its_own_plays_over_its_card(tmp_path, monkeypatch) -> None:
    """A part that brought no picture and whose words the font cannot write still
    names a picture: its own card, the one picture that says which part it is."""
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    out = tmp_path / "story"
    build_story(carried_card_book(tmp_path), out, Announce(mode="off"))

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [nodes["stages"][f"s{k}"]["image"] for k in range(2)] == ["m0.png", "m1.png"]
    assert all((out / "images" / f"m{k}.png").is_file() for k in range(2))


def test_a_part_that_brought_its_own_picture_plays_over_it(tmp_path, monkeypatch) -> None:
    """A story pack carries an illustration for each of its parts. The card letters the
    chapter number over it and the story waits there; the stage that plays the audio
    names the same picture unlettered, so the illustration is on screen while the part
    is heard, exactly as the pack it came from shows it."""
    from daisy2telmi import audio, images
    from daisy2telmi.extractor import AudioSegment

    def draw(source, out_dir, labels, texts, *args, **named):
        (out_dir / "images").mkdir(parents=True, exist_ok=True)
        for index, ground in enumerate(args[-1]):
            (out_dir / "images" / f"m{index}.png").write_bytes(b"card")
            if ground is not None:
                (out_dir / "images" / f"s{index}.png").write_bytes(b"own")
        (out_dir / "images" / images.PLAY_IMAGE).write_bytes(b"cover")

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(images, "write_cover", draw)

    own = tmp_path / "own.png"
    own.write_bytes(b"x")
    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), image=own),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),)),
            )
        ),
        out,
        Announce(mode="off"),
        pictures=[own, None],
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [nodes["stages"][f"s{k}"]["image"] for k in range(2)] == ["s0.png", "m1.png"]
    assert (out / "images" / "s0.png").read_bytes() == b"own"
    assert (out / "images" / "m1.png").read_bytes() == b"card"
    assert validate_nodes(nodes) == []


def test_a_part_with_neither_audio_nor_words_gets_no_mp3(tmp_path, monkeypatch) -> None:
    """A part a story pack carries without a sound or a word of its own is still a part
    of the story: it keeps its card, its picture and its place in the graph, and gets no
    MP3 it would only fail to play."""
    from daisy2telmi import audio, images
    from daisy2telmi.extractor import AudioSegment

    def render(segments, dest, limit=None):
        dest.write_bytes(b"x")
        return "cut"

    def draw(source, out_dir, labels, texts, *args, **named):
        (out_dir / "images").mkdir(parents=True, exist_ok=True)
        for index, ground in enumerate(args[-1]):
            (out_dir / "images" / f"m{index}.png").write_bytes(b"card")
            if ground is not None:
                (out_dir / "images" / f"s{index}.png").write_bytes(b"own")
        (out_dir / "images" / images.PLAY_IMAGE).write_bytes(b"cover")

    monkeypatch.setattr(audio, "render", render)
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(images, "write_cover", draw)

    own = tmp_path / "own.png"
    own.write_bytes(b"x")
    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),)),
                Chapter("Deux", (), image=own),
            )
        ),
        out,
        Announce(mode="off"),
        pictures=[None, own],
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [nodes["stages"][f"s{k}"]["audio"] for k in range(2)] == ["s0.mp3", None]
    assert [nodes["stages"][f"s{k}"]["image"] for k in range(2)] == ["m0.png", "s1.png"]
    assert (out / "audios" / "s0.mp3").is_file()
    assert not (out / "audios" / "s1.mp3").exists()
    assert (out / "images" / "s1.png").read_bytes() == b"own"
    assert validate_nodes(nodes) == []


def test_a_part_keeps_the_wait_its_own_pack_had(tmp_path, monkeypatch) -> None:
    """A game pack says which of its parts run on and which stay put until the player
    answers. The rebuilt story keeps that answer on the stage that plays the part."""
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")

    out = tmp_path / "story"
    build_story(
        make_book(
            chapters=(
                Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), autoplay=True),
                Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), autoplay=False),
            )
        ),
        out,
        Announce(mode="off"),
    )

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [nodes["stages"][f"s{k}"]["control"]["autoplay"] for k in range(2)] == [True, False]
    assert nodes["stages"]["s1"]["control"]["ok"] is True, "the player needs a way to carry on"
    assert validate_nodes(nodes) == []


def test_a_card_with_its_osd_switched_off_is_the_plain_cover(tmp_path, monkeypatch) -> None:
    """Nothing lettered tells two cards apart when the OSD is off: the number was
    the only difference between cards drawn from one picture."""
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    off, on = tmp_path / "off", tmp_path / "on"
    build_story(carried_card_book(tmp_path), off, Announce(mode="off", show_osd=False))
    build_story(carried_card_book(tmp_path), on, Announce(mode="off"))

    cards = [(off / "images" / f"m{k}.png").read_bytes() for k in range(2)]
    assert cards[0] == cards[1]
    lettered = [(on / "images" / f"m{k}.png").read_bytes() for k in range(2)]
    assert lettered[0] != lettered[1]


def test_a_story_with_no_inventory_says_nothing_about_one() -> None:
    nodes = build_nodes(SAMPLE)
    assert "inventory" not in nodes
    assert all("items" not in stage and "inventoryReset" not in stage for stage in nodes["stages"].values())


def test_an_inventory_is_written_out_with_its_icons_and_its_operations() -> None:
    nodes = build_nodes(
        SAMPLE,
        inventory=[Item("Épée", 1, 3, 1, Path("i0.png")), Item("Clé")],
        chapter_items=[(ItemOp(type=1, item=0, number=2),), (), (ItemOp(type=4, item=1, playing_time=True),)],
        chapter_resets=[False, True, False],
    )
    assert validate_nodes(nodes) == []
    assert nodes["inventory"] == [
        {"name": "Épée", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "i0.png"},
        {"name": "Clé", "initialNumber": 0, "maxNumber": 0, "display": 0},
    ]
    assert nodes["stages"]["s0"]["items"] == [{"type": 1, "item": 0, "number": 2}]
    assert nodes["stages"]["s2"]["items"] == [{"type": 4, "item": 1, "playingTime": True}]
    assert nodes["stages"]["s1"]["inventoryReset"] is True


def test_the_inventory_and_its_icons_survive_a_conversion(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    png = tmp_path / "sword.png"
    Image.new("RGB", (40, 40), "red").save(png)
    lif_path = tmp_path / "key.lif"
    lif_path.write_bytes(lif.encode(Image.new("L", (20, 30), 128)))
    book = make_book(
        chapters=(
            Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), items=(ItemOp(type=1, item=0, number=2),)),
            Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),), inventory_reset=True),
        ),
        inventory=(Item("Épée", 1, 3, 1, png), Item("Clé", 0, 2, 0, lif_path)),
    )
    out = tmp_path / "story"
    build_story(book, out)

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [entry["image"] for entry in nodes["inventory"]] == ["i0.png", "i1.png"]
    assert nodes["stages"]["s0"]["items"] == [{"type": 1, "item": 0, "number": 2}]
    assert nodes["stages"]["s1"]["inventoryReset"] is True
    assert Image.open(out / "images" / "i0.png").size == (40, 40)
    assert Image.open(out / "images" / "i1.png").size == (20, 30)


def test_the_sentence_pictures_ask_for_the_cut_and_the_screen_they_need() -> None:
    from daisy2telmi.extractor import Chapter

    book = make_book(chapters=[Chapter("Un", (), text="Un", body="Un")])
    with pytest.raises(StoryError, match="one sentence per part"):
        build_story(book, Path("nowhere"), cut="chapter", captions=True)
    with pytest.raises(StoryError, match="not lunii"):
        build_story(book, Path("nowhere"), cut="sentence", player="lunii", captions=True)


def test_the_sentence_pictures_are_lettered_in_capitals_when_they_are_asked_for(
    tmp_path, monkeypatch
) -> None:
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    sentence = "Elle ouvrit la porte et découvrit une salle immense."
    book = make_book(
        chapters=[Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), text=sentence, body=sentence)]
    )

    plain = tmp_path / "plain"
    build_story(book, plain, Announce(mode="off"), cut="sentence", captions=True)
    capitals = tmp_path / "capitals"
    build_story(book, capitals, Announce(mode="off"), cut="sentence", captions=True, captions_upper=True)

    assert (plain / "images" / "s0.png").read_bytes() != (capitals / "images" / "s0.png").read_bytes()


def test_empty_chapter_list_is_rejected() -> None:
    with pytest.raises(StoryError):
        build_nodes([])


def test_notes_carry_the_chapter_titles() -> None:
    from daisy2telmi.extractor import Chapter

    book = make_book(chapters=[Chapter("Premier chapitre", ()), Chapter("Second", ())])
    notes = build_notes(book)
    assert notes["m0"] == {"title": "m0", "notes": "Premier chapitre"}
    assert notes["s0"] == {"title": "Premier chapitre", "notes": ""}


def test_metadata_contains_the_required_keys() -> None:
    metadata = build_metadata(make_book())
    for key in ("title", "uuid", "image", "version", "age", "category"):
        assert key in metadata
    assert metadata["title"] == "ごんぎつね"
    assert metadata["image"] == "cover.png"
    assert metadata["version"] == 0
    assert metadata["age"] == 0


def test_a_book_read_off_a_card_writes_the_id_the_card_named_it_by() -> None:
    metadata = build_metadata(make_book(card_uuid="9A36CCCD-1111-2222-3333-444444444444"))
    assert metadata["card_uuid"] == "9a36cccd-1111-2222-3333-444444444444"
    assert "card_uuid" not in build_metadata(make_book())


def test_uuid_is_stable_for_the_same_book() -> None:
    assert story_uuid(make_book()) == story_uuid(make_book())


def test_uuid_differs_between_books() -> None:
    assert story_uuid(make_book()) != story_uuid(make_book(identifier="other"))


def test_description_lists_the_chapters() -> None:
    from daisy2telmi.extractor import Chapter

    book = make_book(chapters=[Chapter("Gon", ()), Chapter("The hunter", ())])
    description = build_metadata(book)["description"]
    assert "- Gon (1/2)" in description
    assert "- The hunter (2/2)" in description
    assert "Author: 新美南吉" in description


def test_dir_name_matches_a_real_published_story() -> None:
    """Pinned to the folder name Telmi-Sync produced for a published pack."""
    assert story_dir_name("La reine des pirates", "fffffd-19d14f92f57", 0, "") == (
        "_00_La reine des pirates_fffffd-19d14f92f57"
    )


def test_dir_name_strips_accents_and_odd_characters() -> None:
    name = story_dir_name("L'été de l'île", "8f2c-44", 7)
    assert name == "_07_L ete de l ile_8f2c-44"


def test_dir_name_pads_a_single_digit_age_and_caps_the_title() -> None:
    name = story_dir_name("a" * 50, "u", 12)
    assert name.startswith("_12_" + "a" * 32 + "_")


def test_dir_name_keeps_a_readable_word_when_the_title_normalizes_to_nothing() -> None:
    """`ごんぎつね` leaves nothing behind, and a blank before the uuid reads as a
    broken pack in the player's list."""
    assert story_dir_name("ごんぎつね", "8f2c-44", 0, "", "gon-ruby-mp3") == "_00_gon-ruby-mp3_8f2c-44"
    assert story_dir_name("ごんぎつね", "8f2c-44") == "_00_story_8f2c-44"


def test_dir_name_does_not_start_with_the_punctuation_a_title_leaves() -> None:
    assert story_dir_name("ごんぎつね", "8f2c-44", 0, "", "ごんぎつね-daisy2") == "_00_daisy2_8f2c-44"


def test_placeholder_png_is_a_valid_640x480_rgb_image() -> None:
    data = placeholder_png()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert data[12:16] == b"IHDR"
    width, height, depth, color_type = struct.unpack(">IIBB", data[16:26])
    assert (width, height, depth, color_type) == (640, 480, 8, 2)
    assert data.endswith(b"IEND\xaeB`\x82")


def test_card_png_is_a_valid_image_that_differs_per_part() -> None:
    for number in (1, 12):
        data = card_png(f"{number}/12")
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (640, 480)
    assert card_png("1/12") != card_png("2/12")


def test_a_card_can_carry_spoken_audio_and_autoplay() -> None:
    nodes = build_nodes(SAMPLE, ["c0.mp3", "c1.mp3", "c2.mp3"], card_autoplay=True)
    assert validate_nodes(nodes) == []
    assert nodes["stages"]["m1"]["audio"] == "c1.mp3"
    assert nodes["stages"]["m1"]["control"]["autoplay"] is True


def test_cards_stay_silent_by_default() -> None:
    nodes = build_nodes(SAMPLE)
    assert all(stage["audio"] is None for name, stage in nodes["stages"].items() if name.startswith("m"))
    assert all(stage["control"]["autoplay"] is False for name, stage in nodes["stages"].items() if name.startswith("m"))


def test_a_story_cut_to_chapters_stops_at_every_one_of_them() -> None:
    parts = [Chapter(f"Ch {k}", (), group=k) for k in range(3)]
    assert pause_points(parts, "chapter", "never") == [False, False, False]
    assert pause_points(parts, "chapter", "sentence") == [True, True, True]
    assert pause_points(parts, "chapter", "chapter") == [True, True, True]


def test_a_finer_cut_keeps_its_chapters_as_the_places_it_stops() -> None:
    """A book cut to sentences still knows which chapter each sentence came from."""
    parts = [Chapter("", (), group=group) for group in (0, 0, 1, 2, 2)]
    assert pause_points(parts, "sentence", "chapter") == [True, False, True, True, False]
    assert pause_points(parts, "sentence", "paragraph") == [True, False, True, True, False]
    assert pause_points(parts, "sentence", "sentence") == [True] * 5
    assert pause_points(parts, "sentence", "never") == [False] * 5


def test_a_cut_that_matches_the_pause_stops_at_every_part() -> None:
    parts = [Chapter("", (), group=group) for group in (0, 0, 1)]
    assert pause_points(parts, "paragraph", "paragraph") == [True, True, True]


def test_only_the_stopping_cards_get_a_card(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment
    from daisy2telmi.telmi_builder import build_snippets

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    parts = [Chapter("", (AudioSegment(tmp_path / "p.mp3"),)) for _ in range(4)]
    assert build_snippets(parts, tmp_path, pauses=[True, False, False, True]) == ["c0.mp3", None, None, "c3.mp3"]


def test_a_card_that_runs_on_does_not_wait_for_ok() -> None:
    nodes = build_nodes(SAMPLE, card_autoplay=[False, True, True])
    assert validate_nodes(nodes) == []
    assert [nodes["stages"][f"m{k}"]["control"]["autoplay"] for k in range(3)] == [False, True, True]


def test_a_choice_becomes_an_action_of_its_own() -> None:
    nodes = build_nodes(SAMPLE, chapter_next=[(1, 2), (2,), ()])
    assert validate_nodes(nodes) == []
    assert nodes["actions"]["c0"] == [{"stage": "m1"}, {"stage": "m2"}]
    assert nodes["stages"]["s0"]["ok"] == {"action": "c0", "index": 0}
    assert nodes["stages"]["s1"]["ok"] == {"action": "m2", "index": 0}
    assert nodes["stages"]["s2"]["ok"] is None


def test_an_option_the_story_only_takes_when_an_item_is_missing_is_gated() -> None:
    """The device picks the entry itself: it walks the action from the index it was given and
    takes the first entry whose test passes, skipping the rest."""
    nodes = build_nodes(
        SAMPLE,
        chapter_next=[(1, 2), (2,), ()],
        chapter_gates=[
            [
                [{"comparator": 2, "item": 0, "number": 0}],
                [{"comparator": 4, "item": 0, "number": 1}],
            ],
            [],
            [],
        ],
    )
    assert validate_nodes(nodes) == []
    assert nodes["actions"]["c0"] == [
        {"stage": "m1", "conditions": [{"comparator": 2, "item": 0, "number": 0}]},
        {"stage": "m2", "conditions": [{"comparator": 4, "item": 0, "number": 1}]},
    ]
    assert nodes["stages"]["s0"]["ok"] == {"action": "c0", "index": 0}


def test_a_part_leading_to_one_other_part_is_taken_there() -> None:
    """A move to one part names that part alone, in an action holding nothing else.

    The chapter menu holds every part of the story, and a player handed it is left
    scrolling it rather than carried on: a Flam played a 276-card wheel after every
    part of a converted story of 276 parts.
    """
    nodes = build_nodes(SAMPLE, chapter_next=[(2,), None, ()])
    assert validate_nodes(nodes) == []
    assert nodes["stages"]["s0"]["ok"] == {"action": "m2", "index": 0}
    assert nodes["stages"]["s1"]["ok"] == {"action": "m2", "index": 0}
    assert nodes["actions"]["m2"] == [{"stage": "m2"}]
    assert "c1" not in nodes["actions"]


def test_a_part_that_ends_the_story_has_no_way_on() -> None:
    nodes = build_nodes(SAMPLE, chapter_next=[None, None, ()])
    assert validate_nodes(nodes) == []
    assert nodes["stages"]["s2"]["ok"] is None


def test_a_card_the_player_reaches_by_choosing_never_runs_on() -> None:
    """Scrolling the wheel onto a branch only works while its card waits for OK."""
    nodes = build_nodes(
        SAMPLE, ["c0.mp3", "c1.mp3", "c2.mp3"], card_autoplay=True, chapter_next=[(1, 2), (2,), ()]
    )
    assert validate_nodes(nodes) == []
    assert [nodes["stages"][f"m{k}"]["control"]["autoplay"] for k in range(3)] == [True, False, False]


def test_a_chosen_card_waits_even_when_it_speaks_nothing() -> None:
    nodes = build_nodes(SAMPLE, card_autoplay=True, chapter_next=[(1, 2), (2,), ()])
    assert validate_nodes(nodes) == []
    assert [nodes["stages"][f"m{k}"]["control"]["autoplay"] for k in range(3)] == [True, False, False]


def test_the_card_clip_is_as_long_as_the_window_asks_for_by_default() -> None:
    """The box on the audio card and the clip a story is built with start at one length."""
    from daisy2telmi import settings
    from daisy2telmi.telmi_builder import CARD_SNIPPET_SECONDS

    assert CARD_SNIPPET_SECONDS == settings.DEFAULTS["card_seconds"]


def test_a_card_snippet_is_the_opening_seconds_of_its_part(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment, Chapter
    from daisy2telmi.telmi_builder import CARD_SNIPPET_SECONDS, build_snippets

    asked: list = []

    def render(segments, dest, limit=None):
        asked.append((dest.name, limit))
        return "cut"

    monkeypatch.setattr(audio, "render", render)
    parts = [Chapter("", (AudioSegment(tmp_path / f"p{k}.mp3"),)) for k in range(3)]
    assert build_snippets(parts, tmp_path) == ["c0.mp3", "c1.mp3", "c2.mp3"]
    assert asked == [(f"c{k}.mp3", CARD_SNIPPET_SECONDS) for k in range(3)]


def test_a_part_shorter_than_the_clip_gives_its_card_the_part_itself(tmp_path, monkeypatch) -> None:
    """Cut to sentences, many parts are under three seconds: a second copy would be pure size."""
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment, Chapter
    from daisy2telmi.telmi_builder import CARD_SNIPPET_SECONDS, build_snippets

    asked: list = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: asked.append(dest.name) or "cut")
    parts = [
        Chapter("", (AudioSegment(tmp_path / "p.mp3", 0.0, CARD_SNIPPET_SECONDS - 1.0),)),
        Chapter("", (AudioSegment(tmp_path / "p.mp3", 0.0, CARD_SNIPPET_SECONDS + 30.0),)),
    ]
    assert build_snippets(parts, tmp_path) == ["s0.mp3", "c1.mp3"]
    assert asked == ["c1.mp3"]


def test_a_part_with_no_audio_gives_its_card_nothing(tmp_path, monkeypatch) -> None:
    """A part the story wrote no audio for has no opening to play: its card says nothing,
    and the cards beside it keep theirs."""
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment, Chapter
    from daisy2telmi.telmi_builder import build_snippets

    asked: list = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: asked.append(dest.name) or "cut")
    parts = [
        Chapter("", (AudioSegment(tmp_path / "p0.mp3"),)),
        Chapter("", ()),
        Chapter("", (AudioSegment(tmp_path / "p2.mp3"),)),
    ]

    assert build_snippets(parts, tmp_path) == ["c0.mp3", None, "c2.mp3"]
    assert asked == ["c0.mp3", "c2.mp3"]


def test_the_card_audio_length_is_the_one_asked_for(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment, Chapter
    from daisy2telmi.telmi_builder import build_snippets

    asked: list = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: asked.append(limit) or "cut")
    parts = [
        Chapter("", (AudioSegment(tmp_path / "p.mp3", 0.0, 4.0),)),
        Chapter("", (AudioSegment(tmp_path / "p.mp3", 0.0, 40.0),)),
    ]
    assert build_snippets(parts, tmp_path, seconds=6.0) == ["s0.mp3", "c1.mp3"]
    assert asked == [6.0]


def test_one_failing_snippet_leaves_every_card_silent(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio
    from daisy2telmi.extractor import AudioSegment, Chapter
    from daisy2telmi.telmi_builder import build_snippets

    def refuse(segments, dest, limit=None):
        raise audio.AudioError("no audio in that range")

    monkeypatch.setattr(audio, "render", refuse)
    parts = [Chapter("", (AudioSegment(tmp_path / "p.mp3"),)) for _ in range(2)]
    assert build_snippets(parts, tmp_path) == [None, None]


def carried_card_book(tmp_path) -> Book:
    """Two parts, the first arriving on a card that already speaks."""
    from daisy2telmi.extractor import AudioSegment

    own = tmp_path / "pack" / "own0.mp3"
    return make_book(
        chapters=(
            Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),), card_audio=own),
            Chapter("Deux", (AudioSegment(tmp_path / "b.mp3"),)),
        )
    )


def card_audio_of(story_dir: Path) -> list:
    nodes = json.loads((story_dir / "nodes.json").read_text(encoding="utf-8"))
    return [nodes["stages"][f"m{k}"]["audio"] for k in range(2)]


def test_a_card_the_story_already_speaks_keeps_its_own_audio(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, tts

    asked: list = []

    def render(segments, dest, limit=None):
        asked.append((dest.name, [Path(segment.src).name for segment in segments], limit))
        return "cut"

    made: list = []
    monkeypatch.setattr(audio, "render", render)
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(audio, "loudness", lambda path: None)
    monkeypatch.setattr(tts, "synthesize_all", lambda phrases, language, paths, **kwargs: made.extend(paths))
    out = tmp_path / "story"
    report = build_story(carried_card_book(tmp_path), out, Announce(mode="number"))

    assert ("c0.mp3", ["own0.mp3"], None) in asked
    assert [Path(path).name for path in made] == ["c1.mp3"]
    assert card_audio_of(out) == ["c0.mp3", "c1.mp3"]
    assert report.cards == 2


def test_a_silent_card_silences_the_one_the_story_brought(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    out = tmp_path / "story"
    report = build_story(carried_card_book(tmp_path), out, Announce(mode="off"))

    assert card_audio_of(out) == [None, None]
    assert report.cards == 0


def test_a_story_with_nothing_to_say_never_stops_on_a_card(tmp_path, monkeypatch) -> None:
    """A card with no audio is not a stop: it would be a silent screen to press through."""
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    out = tmp_path / "story"
    build_story(carried_card_book(tmp_path), out, Announce(mode="off"))

    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert [nodes["stages"][f"m{k}"]["control"]["autoplay"] for k in range(2)] == [True, True]


def test_a_card_the_story_runs_through_keeps_no_sound(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, tts

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(audio, "loudness", lambda path: None)
    monkeypatch.setattr(tts, "synthesize_all", lambda *args, **kwargs: None)
    out = tmp_path / "story"
    report = build_story(carried_card_book(tmp_path), out, Announce(autoplay=True, pause_after="never"))

    assert card_audio_of(out) == [None, None]
    assert report.cards == 0


def test_a_snippet_card_keeps_the_sound_the_story_already_plays(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio
    from daisy2telmi.telmi_builder import CARD_SNIPPET_SECONDS

    asked: list = []

    def render(segments, dest, limit=None):
        asked.append((dest.name, [Path(segment.src).name for segment in segments], limit))
        return "cut"

    monkeypatch.setattr(audio, "render", render)
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    out = tmp_path / "story"
    build_story(carried_card_book(tmp_path), out, Announce(mode="snippet"))

    assert ("c0.mp3", ["own0.mp3"], None) in asked
    assert ("c1.mp3", ["b.mp3"], CARD_SNIPPET_SECONDS) in asked


def test_one_card_that_cannot_be_copied_leaves_the_others_alone(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, tts

    def render(segments, dest, limit=None):
        if dest.name == "c0.mp3":
            raise audio.AudioError("not an audio file")
        return "cut"

    made: list = []
    monkeypatch.setattr(audio, "render", render)
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(audio, "loudness", lambda path: None)
    monkeypatch.setattr(tts, "synthesize_all", lambda phrases, language, paths, **kwargs: made.extend(paths))
    out = tmp_path / "story"
    build_story(carried_card_book(tmp_path), out, Announce(mode="number"))

    # The card that could not keep its own sound gets one made instead.
    assert [Path(path).name for path in made] == ["c0.mp3", "c1.mp3"]
    assert card_audio_of(out) == ["c0.mp3", "c1.mp3"]


def test_keeping_the_chapter_sounds_makes_no_card_speak(tmp_path, monkeypatch) -> None:
    """A pack whose parts carry their own recordings is a story that was already heard:
    keeping those sounds means the converter adds none, so the card the pack left
    unspeaking keeps its picture and its lettering and plays nothing."""
    from daisy2telmi import audio, tts

    made: list = []
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    monkeypatch.setattr(audio, "loudness", lambda path: None)
    monkeypatch.setattr(tts, "synthesize_all", lambda phrases, language, paths, **kwargs: made.extend(paths))
    out = tmp_path / "story"
    report = build_story(carried_card_book(tmp_path), out, Announce(mode="chapter_of"), keep_cover_audio=True)

    assert made == [], "no card was spoken"
    nodes = json.loads((out / "nodes.json").read_text(encoding="utf-8"))
    assert card_audio_of(out) == ["c0.mp3", None], "the card the pack speaks keeps its own sound"
    assert nodes["stages"]["m1"]["image"] == "m1.png", "and the silent card is still drawn"
    assert nodes["stages"]["m0"]["control"]["autoplay"] is False, "the card that speaks still waits"
    assert nodes["stages"]["m1"]["control"]["autoplay"] is True, "the silent one is run through"
    assert report.cards == 1


def test_keeping_the_cover_sound_copies_the_file_the_pack_carries(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio

    own = tmp_path / "own-title.mp3"
    own.write_bytes(b"the pack's own cover sound")

    def render(segments, dest, limit=None):
        assert Path(dest).name != "title.mp3", "the pack's own cover sound was rewritten"
        return "cut"

    monkeypatch.setattr(audio, "render", render)
    book = make_book(
        chapters=(Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),),),),
        front_matter=(AudioSegment(own),),
    )
    out = tmp_path / "story"
    report = build_story(book, out, Announce(mode="off"), keep_cover_audio=True)

    assert (out / "title.mp3").read_bytes() == own.read_bytes()
    assert report.title_source == "the pack's own cover sound"


def test_keeping_a_cover_sound_the_pack_does_not_carry_says_so(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio

    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    silence: list = []
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: silence.append(Path(dest).name))
    book = make_book(chapters=(Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),),),))
    out = tmp_path / "story"
    report = build_story(book, out, Announce(mode="off"), keep_cover_audio=True)

    # title.mp3 is one of the entries Telmi-Sync deletes a story folder without, so a
    # pack with nothing to keep still gets one - and the run says which one it wrote.
    assert silence == ["title.mp3"]
    assert report.title_source == "generated silence"


def test_keeping_the_cover_leaves_the_framing_to_the_user(tmp_path, monkeypatch) -> None:
    from daisy2telmi import audio, images

    seen: list = []

    def write_cover(
        cover, target, labels, words, crop, style, scene, cover_size, view, grey, contrast, luminosity, *rest, **named
    ):
        seen.append((crop, view, contrast, luminosity))

    monkeypatch.setattr(images, "write_cover", write_cover)
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    monkeypatch.setattr(audio, "render_silence", lambda dest, seconds: "silence")
    book = make_book(chapters=(Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),),),))
    asked = dict(
        cover=tmp_path / "cover.png",
        crop="top",
        view={"zoom": 1.5, "focus": [0.2, 0.9]},
    )
    announce = Announce(mode="off", contrast=1.4, luminosity=0.7)
    build_story(book, tmp_path / "kept", announce, **asked, keep_cover_audio=True)
    build_story(book, tmp_path / "framed", announce, **asked)

    assert seen == [("top", {"zoom": 1.5, "focus": [0.2, 0.9]}, 1.4, 0.7)] * 2, (
        "keeping the picture the pack carries does not reframe it"
    )


def test_a_bigger_chapter_name_reaches_the_covers_that_letter_it(tmp_path, monkeypatch) -> None:
    """The tick that doubles the chapter name is carried into the pictures a story is
    built with, not only into the window's preview."""
    from daisy2telmi import audio, images

    seen: list = []

    def write_cover(
        cover, target, labels, words, crop, style, scene, cover_size, view, grey, contrast, luminosity, *rest, **named
    ):
        seen.append(named["title_big"])

    monkeypatch.setattr(images, "write_cover", write_cover)
    monkeypatch.setattr(audio, "render", lambda segments, dest, limit=None: "cut")
    book = make_book(chapters=(Chapter("Un", (AudioSegment(tmp_path / "a.mp3"),),),))
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"x")

    build_story(book, tmp_path / "small", Announce(mode="off", show_title=True), cover=cover)
    build_story(book, tmp_path / "big", Announce(mode="off", show_title=True, title_big=True), cover=cover)

    assert seen == [False, True], "each cover is lettered at the size its story asked for"


def test_the_description_lists_only_the_first_parts() -> None:
    """A book cut to the sentence level has hundreds of them; Telmi-Sync shows this list."""
    from daisy2telmi.extractor import Chapter
    from daisy2telmi.telmi_builder import LISTED_PARTS

    book = make_book(chapters=[Chapter(f"Part {k}", ()) for k in range(LISTED_PARTS + 5)])
    description = build_metadata(book)["description"]
    assert f"- Part {LISTED_PARTS - 1} ({LISTED_PARTS}/{LISTED_PARTS + 5})" in description
    assert "... 5 more" in description
    assert f"Part {LISTED_PARTS}" not in description


def test_an_announcement_phrase_carries_the_chapter_number() -> None:
    assert Announce(language="fr").phrase(3) == "Chapitre 3 Écouter le chapitre suivant ?"
    assert Announce(mode="chapter", language="nl").phrase(2) == "Hoofdstuk 2"
    assert Announce(mode="off").phrase(1) is None


def test_a_card_can_read_the_part_it_introduces() -> None:
    """The DAISY outline names its parts, and that name is what a child recognises."""
    assert Announce(mode="title").phrase(2, 7, "La fee des bois") == "La fee des bois"
    assert Announce(mode="number_title", language="fr").phrase(2, 7, "La fee") == "2. La fee"
    assert Announce(mode="title_number", language="fr").phrase(2, 7, "La fee") == "La fee. 2"
    assert Announce(mode="number").phrase(2, 7, "La fee") == "2"
    assert Announce(mode="number_of", language="fr").phrase(2, 7) == "2 sur 7"


def test_a_card_can_say_the_chapter_its_number_and_the_total() -> None:
    """A pack whose parts are only numbered still says how many there are."""
    assert Announce(mode="chapter_of", language="fr").phrase(2, 7) == "Chapitre 2 sur 7"
    assert Announce(mode="chapter_of").phrase(4, 9, "La fee") == "Chapter 4 of 9"
    assert Announce(mode="chapter_of").phrase(4) == "Chapter 4"


def test_a_pack_whose_parts_have_no_names_falls_back_to_the_number_and_the_total() -> None:
    """Sentence-level cuts and packs without synced text have nothing to read out."""
    assert Announce(mode="title").phrase(4, 9, "") == "Chapter 4 of 9"
    assert Announce(mode="number_title", language="fr").phrase(4, 9, "") == "Chapitre 4 sur 9"
    assert Announce(mode="chapter").phrase(4, 9, "La fee") == "Chapter 4"
    assert Announce(mode="number_of").phrase(4) == "Chapter 4"


def test_a_label_that_only_repeats_the_chapter_word_is_not_a_title() -> None:
    """An outline that names its parts "Chapter 1" gives the card nothing to add."""
    assert part_title("Chapitre 1", "fr") == ""
    assert part_title("CHAPITRE IV", "fr") == ""
    assert part_title("Chapitre 1er", "fr") == ""
    assert part_title("Part 2", "en") == ""
    assert part_title("第 1 章", "zh") == ""
    assert part_title("الفصل 2", "ar") == ""
    assert part_title("Kapitel 3", "de") == ""


def test_a_label_with_a_word_beside_the_number_is_the_part_s_name() -> None:
    assert part_title("Chapitre 1 : Le lapin", "fr") == "Chapitre 1 : Le lapin"
    assert part_title("La fee des bois", "fr") == "La fee des bois"
    assert part_title("Kapitel 3 - Der Wald", "de") == "Kapitel 3 - Der Wald"


def test_the_titles_reach_the_speech_engine(tmp_path, monkeypatch) -> None:
    heard: list[list[str]] = []

    def fake_synth(phrases, lang_code, dests, **options):
        heard.append(list(phrases))
        for dest in dests:
            Path(dest).write_bytes(b"mp3")

    monkeypatch.setattr(tts, "synthesize_all", fake_synth)
    build_card_audio(2, Announce(mode="number_title", language="fr"), tmp_path, None,
                     ["Le lapin", "La foret"])
    assert heard == [["1. Le lapin", "2. La foret"]]


def test_one_failing_engine_leaves_every_card_silent(tmp_path) -> None:
    absent = next((e.name for e in tts.engines() if not e.found), None)
    if absent is None:
        pytest.skip("this machine has every speech engine")
    cards, spoken = build_card_audio(3, Announce(engine=absent), tmp_path)
    assert cards == [None, None, None]
    assert spoken == 0


def test_each_spoken_card_is_named_after_its_chapter(tmp_path, monkeypatch) -> None:
    def fake_synth(phrases, lang_code, dests, **options):
        assert [Path(dest).name for dest in dests] == ["c0.mp3", "c1.mp3", "c2.mp3"]
        for dest in dests:
            Path(dest).write_bytes(b"mp3")

    monkeypatch.setattr(tts, "synthesize_all", fake_synth)
    cards, spoken = build_card_audio(3, Announce(language="fr"), tmp_path)
    assert cards == ["c0.mp3", "c1.mp3", "c2.mp3"]
    assert spoken == 3


def test_the_book_text_can_be_read_by_another_voice_than_the_cards() -> None:
    """A card says a few words; a chapter is a page. The voice wanted for one is
    not always the voice wanted for the other."""
    split = Announce(
        voice="card", clip="card.wav", device="cpu", speed="slow", expression="natural",
        read_voice="reader", read_clip="reader.wav", read_device="cuda", read_speed="fast", read_expression="expressive",
    )
    assert split.reading() == ("auto", "reader", "reader.wav", "cuda", "fast", "expressive")


def test_the_book_text_falls_back_to_the_card_settings() -> None:
    card = Announce(voice="card", clip="card.wav", device="cpu", speed="slow", expression="natural")
    assert card.reading() == ("auto", "card", "card.wav", "cpu", "slow", "natural")


def test_a_voice_is_only_shared_between_the_two_readings_of_the_same_engine() -> None:
    """A Piper model name is not a Coqui model: reading the book with another engine
    leaves the cards' voice with the cards."""
    split = Announce(engine="piper", voice="en_US-lessac-medium", read_engine="coqui", read_speed="fast")
    assert split.reading() == ("coqui", None, None, "auto", "fast", "natural")

    same = Announce(engine="piper", voice="en_US-lessac-medium", read_engine="piper")
    assert same.reading() == ("piper", "en_US-lessac-medium", None, "auto", "normal", "natural")


def test_the_reading_voice_is_the_one_the_book_is_spoken_with(tmp_path, monkeypatch) -> None:
    asked: dict = {}

    def fake_narrate(text, lang_code, dest, **options):
        asked.update(options)
        Path(dest).write_bytes(b"mp3")

    monkeypatch.setattr(tts, "narrate", fake_narrate)
    narrate("Une phrase.", Announce(voice="card", read_voice="reader"), tmp_path / "s0.mp3")
    assert asked["voice"] == "reader", "the card's voice is not the one a chapter is read with"


def test_the_book_is_spoken_with_the_expressiveness_the_cards_chose(tmp_path, monkeypatch) -> None:
    asked: dict = {}

    def fake_narrate(text, lang_code, dest, **options):
        asked.update(options)
        Path(dest).write_bytes(b"mp3")

    monkeypatch.setattr(tts, "narrate", fake_narrate)
    narrate("Une phrase.", Announce(expression="expressive"), tmp_path / "s0.mp3")
    assert asked["expression"] == "expressive"
