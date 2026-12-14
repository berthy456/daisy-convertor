"""Reading a story the Flam's own store sold out of the scripts it ships."""

from __future__ import annotations

from pathlib import Path

import pytest

import flam_store_story as mini
from daisy2telmi import detector, flam_store, story_reader


@pytest.fixture
def story(tmp_path: Path) -> Path:
    """The story folder, as `unpack` hands it over: every file plain."""
    return mini.folder(tmp_path / "Mini-Story")


def _graph(story: Path) -> dict:
    return flam_store.read_graph(story)


def _chain(tmp_path: Path) -> Path:
    """The story with `Condition_A03_bis` written as a chain of three tests."""
    root = mini.folder(tmp_path / "Mini-Story")
    script = root / "script" / "Mini-Story.lua"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            """    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    else
        Mini_Story.Fin()
    end""",
            """    if (state.inventory.clef.saved.hidden) then
        Mini_Story.A03_hnotif()
    elseif (state.compendium.meule.saved.locked) then
        Mini_Story.A02()
    else
        Mini_Story.Fin()
    end""",
        ),
        encoding="utf-8",
    )
    return root


# The screens, and where they lead.


def test_the_story_opens_on_the_chapter_the_store_numbered_first(story: Path) -> None:
    graph = _graph(story)

    assert graph["start"] == {"action": "A01_c", "index": 0}
    assert graph["stages"]["A01_c"]["text"] == "Autour de la maison"
    assert graph["stages"]["A01_c"]["audio"] == "titre_A01.mp3"
    assert graph["stages"]["A01_c"]["image"] == "titre_chapitre.lif"


def test_the_chapter_title_the_store_showed_becomes_the_card_that_introduces_it(story: Path) -> None:
    graph = _graph(story)

    assert graph["stages"]["A01_c"]["ok"] == {"action": "A01", "index": 0}
    assert graph["stages"]["A01_list_0"]["ok"] == {"action": "A02_c", "index": 0}, (
        "the option leads to the chapter's title card, not past it"
    )
    assert graph["stages"]["A02_hnotif"]["ok"] == {"action": "A03_c", "index": 0}


def test_a_wheel_of_options_becomes_a_question_and_one_card_per_option(story: Path) -> None:
    graph = _graph(story)

    assert graph["stages"]["A01_list"]["ok"] == {"action": "A01_list_ch", "index": 0}
    assert [entry["stage"] for entry in graph["actions"]["A01_list_ch"]] == ["A01_list_0", "A01_list_1"]
    assert graph["stages"]["A01_list_0"]["text"] == "Le pont"
    assert graph["stages"]["A01_list_0"]["audio"] == "A01_list_ch1.mp3"
    assert graph["stages"]["A01_list_0"]["image"] == "A01_list_ch1.lif"
    assert not graph["stages"]["A01_list_0"]["ctrl"]["home"], "an option is not a place to come back to"


def test_the_picture_an_image_choice_screen_names_for_itself_is_read(tmp_path: Path) -> None:
    """`image-choice` calls its own picture `title_image`: it is the scene the child picks from."""
    root = mini.folder(tmp_path / "Mini-Story")
    script = root / "script" / "Mini-Story.lua"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            'Global.load_module("list-choice", "1_0_0").create({\n        title = "Ou vont le loup et le renard ?",',
            'Global.load_module("image-choice", "1_0_0").create({\n        title_image = "A01_panorama.lif",',
        ),
        encoding="utf-8",
    )

    graph = _graph(root)

    assert graph["stages"]["A01_list"]["image"] == "A01_panorama.lif"
    assert not graph["stages"]["A01_list"].get("text"), "the screen names no title, only its picture"


def test_the_screen_announcing_a_new_item_wins_it_on_its_own_part(story: Path) -> None:
    graph = _graph(story)

    assert graph["stages"]["A02_hnotif"]["home"] == {"action": "A01", "index": 0}, (
        "the announcement is a part the player stands on, not a card the story runs on from"
    )
    assert graph["stages"]["A02_hnotif"]["items"] == [{"type": 2, "item": 0, "number": 1}]
    assert graph["stages"]["A03_hnotif"]["items"] == [{"type": 2, "item": 1, "number": 1}], (
        "the souvenir the story unlocks is granted the same way as the item"
    )
    assert not graph["stages"]["A03"].get("items"), "and it is not granted a second time on the next part"
    assert not graph["stages"]["Fin"].get("items")
    assert graph["inventory"] == [
        {"name": mini.ITEM_TITLE, "init": 0, "max": 1, "image": "titre_inv_clef.lif"},
        {"name": mini.SOUVENIR_TITLE, "init": 0, "max": 1, "image": "titre_inv_meule.lif"},
    ], "the malle leads the one collection our player has, whatever number each list gave its own entry"


def test_a_screen_reading_its_wording_off_a_souvenir_keeps_that_wording(story: Path) -> None:
    """The souvenir announcement writes none of its own: the inventory script fills it for each."""
    graph = _graph(story)

    assert graph["stages"]["A03_hnotif"]["text"] == "Souvenir !"
    assert graph["stages"]["A03_hnotif"]["audio"] == "ajout_meule.mp3"
    assert graph["stages"]["A03_hnotif"]["image"] == "A03_hnotif.lif"


def test_a_test_calling_a_test_is_written_as_one_action(story: Path) -> None:
    """The graph has no name a second test could be reached by, so its screens stand in its place."""
    graph = _graph(story)

    assert [entry["stage"] for entry in graph["actions"]["Condition_A03"]] == ["A03_hnotif", "Fin"]
    assert "Condition_A03_bis" not in graph["stages"]
    assert graph["stages"]["A03"]["ok"] == {"action": "Condition_A03", "index": 0}


def test_an_arm_of_a_test_waits_for_the_item_that_test_looks_at(story: Path) -> None:
    """`saved.hidden` is one of the two ways the store says an item has not been won yet."""
    graph = _graph(story)

    assert graph["actions"]["Condition_A03_bis"] == [
        {"stage": "A03_hnotif", "conditions": [{"comparator": 2, "item": 0, "number": 0}]},
        {"stage": "Fin", "conditions": [{"comparator": 4, "item": 0, "number": 1}]},
    ]


def test_a_test_inside_a_test_keeps_the_test_around_it(story: Path) -> None:
    graph = _graph(story)

    assert graph["actions"]["Condition_A03"] == [
        {
            "stage": "A03_hnotif",
            "conditions": [
                {"comparator": 2, "item": 1, "number": 0},
                {"comparator": 2, "item": 0, "number": 0},
            ],
        },
        {"stage": "Fin"},
    ], "the screen every arm of the two tests reaches is not gated at all"


def test_the_arm_after_a_chain_of_tests_is_the_way_through_when_none_of_them_hold(tmp_path: Path) -> None:
    """The `else` of an `if`/`elseif` chain runs whenever no earlier test held — not only when the
    last one fails — so it is written ungated: a player handed entries that all fail restarts."""
    graph = _graph(_chain(tmp_path))

    assert graph["actions"]["Condition_A03_bis"] == [
        {"stage": "A03_hnotif", "conditions": [{"comparator": 2, "item": 0, "number": 0}]},
        {"stage": "A02_c", "conditions": [{"comparator": 2, "item": 1, "number": 0}]},
        {"stage": "Fin"},
    ]


def test_a_part_one_arm_of_a_test_leads_to_keeps_that_test(tmp_path: Path) -> None:
    with detector.open_pack(_chain(tmp_path)) as pack:
        book = story_reader.read_story(pack)

    at = {chapter.title: number for number, chapter in enumerate(book.chapters)}
    part = book.chapters[at["Le moulin"]]
    assert part.next == (at["Le pont"], at["Souvenir !"], at["Fin"])
    assert part.next_gates[0] == ({"comparator": 2, "item": 1, "number": 0},), "the chapter one arm leads to"
    assert part.next_gates[1] == (
        {"comparator": 2, "item": 1, "number": 0},
        {"comparator": 2, "item": 0, "number": 0},
    ), "the announcement the inner test's first arm leads to keeps both tests"
    assert not part.next_gates[2], "and the screen every arm leads to is taken either way"


def test_the_part_a_choice_leads_to_waits_for_ok(story: Path) -> None:
    graph = _graph(story)

    assert graph["stages"]["A01"]["ctrl"]["autoplay"], "the story walks its own opening on"
    assert graph["stages"]["A01_list"]["ctrl"]["autoplay"], "the question runs on to the wheel it shows"
    assert not graph["stages"]["A02"]["ctrl"]["autoplay"], "the chapter the first option leads to stops on its first part"
    assert not graph["stages"]["A03"]["ctrl"]["autoplay"], "and so does the chapter the second option leads to"
    assert not graph["stages"]["Fin"]["ctrl"]["autoplay"], "a part one arm of a test leads to waits too"


def test_the_closing_modal_sends_the_player_back_to_the_first_chapter(story: Path) -> None:
    graph = _graph(story)

    assert graph["stages"]["Fin"]["ok"] == {"action": "RestartStory", "index": 0}
    assert [entry["stage"] for entry in graph["actions"]["RestartStory"]] == ["A01_c"]
    assert graph["stages"]["Fin"]["home"] == {"action": "A01", "index": 0}


def test_the_player_s_own_menu_is_not_part_of_the_story(story: Path) -> None:
    graph = _graph(story)

    for name in ("Start", "DisplayInventory", "EndStory", "IntroCard", "setup"):
        assert name not in graph["stages"]
    assert graph["title"] == {"audio": "title_card.mp3", "image": "thumbnail.lif"}
    assert graph["meta"] == {"title": mini.TITLE, "subtitle": mini.SUBTITLE}


def test_the_story_list_s_own_picture_outranks_the_title_screen_s(story: Path) -> None:
    """The store kept both opening pictures; the one its own list draws is the cover."""
    graph = _graph(story)

    assert graph["title"]["image"] == "thumbnail.lif"
    assert (story / "img" / "title_card.lif").is_file(), "the title screen's picture stays in the pack"


def test_the_scene_the_story_sets_behind_every_part_it_plays_is_read(story: Path) -> None:
    """`setup()` names one picture for the player to draw behind its parts, once."""
    graph = _graph(story)

    assert graph["player"] == "player_cover.lif"
    assert graph["player"] != graph["title"]["image"], "the scene behind a chapter is not the cover its list shows"


def test_a_story_that_names_no_scene_behind_its_parts_gets_the_player_s_own(tmp_path: Path) -> None:
    """The store's own `global.lua` sets that default; a story that says nothing keeps it."""
    root = mini.folder(tmp_path / "Mini-Story")
    script = root / "main.lua"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            '    Global.setDefaultAudioPlayerCover("player_cover.lif", "script/empty.lif", "player_fg.lif")\n', ""
        ),
        encoding="utf-8",
    )

    assert _graph(root)["player"] == "player_cover.lif"


def test_a_story_that_names_the_store_s_blank_picture_shows_nothing_behind_its_parts(tmp_path: Path) -> None:
    root = mini.folder(tmp_path / "Mini-Story")
    script = root / "main.lua"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            'Global.setDefaultAudioPlayerCover("player_cover.lif"', 'Global.setDefaultAudioPlayerCover("empty.lif"'
        ),
        encoding="utf-8",
    )

    assert _graph(root)["player"] is None


def test_scripts_that_open_on_no_chapter_are_refused(tmp_path: Path) -> None:
    root = tmp_path / "No-Chapter"
    root.mkdir()
    (root / "info.plain").write_text("Rien\n", encoding="utf-8")
    (root / "version").write_bytes(b"1")
    (root / "main.lua").write_text("function setup() Global.init() end\n", encoding="utf-8")

    with pytest.raises(flam_store.FlamStoreError, match="no chapter"):
        flam_store.read_graph(root)


# The story the graph describes.


def test_the_store_s_own_folder_is_read_as_a_story(story: Path) -> None:
    with detector.open_pack(story) as pack:
        assert pack.layout == "flam-store"
        assert pack.cover is not None and pack.cover.name == "cover.png"
        assert story_reader.player_of(pack) == "flam"
        book = story_reader.read_story(pack)

    assert book.title == mini.TITLE
    assert [chapter.title for chapter in book.chapters] == list(mini.CHAPTERS)
    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == [
        "player_cover.lif",
        "player_cover.lif",
        "player_cover.lif",
        "player_cover.lif",
        "A02_hnotif.lif",
        "A03_hnotif.lif",
        "fin.lif",
    ], "a part shows the picture its own screen names, and the story's scene behind the rest"
    assert [chapter.card_image.name if chapter.card_image else None for chapter in book.chapters] == [
        "titre_chapitre.lif",
        None,
        "titre_chapitre.lif",
        "titre_chapitre.lif",
        None,
        None,
        None,
    ], "the chapter's card keeps the mark its own chapter book draws it with"
    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == [
        "titre_A01.mp3",
        None,
        "titre_A02.mp3",
        "titre_A03.mp3",
        None,
        None,
        None,
    ]
    assert book.chapters[1].next == (2, 3)
    assert [chapter.autoplay for chapter in book.chapters] == [True, True, False, False, False, False, False]
    assert [chapter.items[0].item for chapter in book.chapters[4:6]] == [0, 1], (
        "each announcement wins the item it announces, on its own part"
    )
    assert [item.name for item in book.inventory] == [mini.ITEM_TITLE, mini.SOUVENIR_TITLE]
    assert book.front_matter[0].src.name == "title_card.mp3", "the store's own spoken title"
    assert book.cover is not None and book.cover.name == "thumbnail.lif", "the picture its own story list shows"


def test_the_picture_a_choice_option_carries_is_left_on_the_list_it_was_drawn_on(story: Path) -> None:
    """The store drew a picture beside each option; the chapter it offers plays over its own scene.

    That picture is the list's, not the chapter's: the store's player draws one scene behind
    every part, and the chapter's card carries the mark its own chapter book numbers it with.
    """
    with detector.open_pack(story) as pack:
        book = story_reader.read_story(pack)

    assert book.chapters[1].next == (2, 3)
    assert [chapter.image.name for chapter in book.chapters[2:4]] == ["player_cover.lif", "player_cover.lif"]
    assert [chapter.card_image.name for chapter in book.chapters[2:4]] == ["titre_chapitre.lif", "titre_chapitre.lif"]
    assert [chapter.card_audio.name for chapter in book.chapters[2:4]] == [
        "titre_A02.mp3",
        "titre_A03.mp3",
    ], "the chapter is still announced by its own title"


def test_the_cover_a_story_names_in_its_own_scripts_is_read_whatever_it_is_called(tmp_path: Path) -> None:
    """A story that carries no picture of its own for its list keeps the one its scripts name."""
    root = mini.folder(tmp_path / "Mini-Story")
    (root / "img" / "thumbnail.lif").unlink()
    (root / "img" / "title_card.lif").rename(root / "img" / "le-loup.lif")
    (root / "main.lua").write_text(
        (root / "main.lua").read_text(encoding="utf-8").replace('img = "title_card.lif"', 'img = "le-loup.lif"'),
        encoding="utf-8",
    )

    with detector.open_pack(root) as pack:
        book = story_reader.read_story(pack)

    assert book.cover is not None and book.cover.name == "le-loup.lif"
    assert pack.cover is None, "the preview has no known name to reach a private one by"
