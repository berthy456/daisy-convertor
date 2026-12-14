"""Reading a story pack back in, against synthetic story folders; no ffmpeg."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from PIL import Image

from daisy2telmi import story_reader
from daisy2telmi.detector import StoryPack, open_pack
from daisy2telmi.extractor import CUT_LEVELS, Item, ItemOp, extract
from daisy2telmi.telmi_builder import build_nodes, story_uuid

UUID = "fe3ea2d2-4b0d-55eb-b18a-9a4d143ae318"
DESCRIPTION = (
    "Author: 新美南吉 - Narrator: 持田怜香 - Publisher: ATDO - Language: ja\n"
    "- 一 (1/2)\n- 二 (2/2)"
)


def stage(image: str | None, audio: str, ok: dict | None, home: dict | None) -> dict:
    return {
        "image": image,
        "audio": audio,
        "ok": ok,
        "home": home,
        "control": {"ok": True, "home": True, "autoplay": False},
    }


NODES = {
    "startAction": {"action": "m", "index": 0},
    "stages": {
        "m0": stage("m0.png", "c0.mp3", {"action": "s0", "index": 0}, None),
        "s0": stage(None, "s0.mp3", {"action": "m", "index": 1}, {"action": "m", "index": 0}),
        "m1": stage("m1.png", "c1.mp3", {"action": "s1", "index": 0}, None),
        "s1": stage(None, "s1.mp3", None, {"action": "m", "index": 1}),
    },
    "actions": {
        "m": [{"stage": "m0"}, {"stage": "m1"}],
        "s0": [{"stage": "s0"}],
        "s1": [{"stage": "s1"}],
    },
}

NOTES = {
    "m0": {"title": "m0", "notes": "一"},
    "s0": {"title": "一", "notes": ""},
    "m1": {"title": "m1", "notes": "二"},
    "s1": {"title": "二", "notes": ""},
}

SRT = """1
00:00:00,000 --> 00:00:02,500
一

2
00:00:02,500 --> 00:00:05,000
二
"""

LRC = """[ti:一]
[au:新美南吉]
[00:00.00]一
[00:02.50]二
"""


def write_story(root: Path, nodes: dict = NODES, notes: dict = NOTES) -> Path:
    """A Telmi-layout story folder, with the files the layout names beside its graph."""
    (root / "audios").mkdir(parents=True, exist_ok=True)
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "text").mkdir(parents=True, exist_ok=True)
    (root / "metadata.json").write_text(
        json.dumps(
            {"title": "ごんぎつね", "uuid": UUID, "image": "cover.png", "description": DESCRIPTION},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (root / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")
    (root / "notes.json").write_text(json.dumps(notes, ensure_ascii=False), encoding="utf-8")
    for name in ("title.mp3", "cover.png", "title.png"):
        (root / name).write_bytes(b"x")
    for key, stage in nodes["stages"].items():
        if stage["audio"]:
            (root / "audios" / stage["audio"]).write_bytes(b"x")
        if stage["image"]:
            (root / "images" / stage["image"]).write_bytes(b"x")
    for entry in nodes.get("inventory", []):
        if entry.get("image"):
            (root / "images" / entry["image"]).write_bytes(b"x")
    (root / "text" / "s0.srt").write_text(SRT, encoding="utf-8")
    (root / "text" / "s0.lrc").write_text(LRC, encoding="utf-8")
    return root


def pack_of(root: Path, layout: str = "telmi") -> StoryPack:
    return StoryPack(root=root, layout=layout, cover=root / "cover.png")


def test_a_telmi_story_reads_back_as_its_parts(tmp_path: Path) -> None:
    story = write_story(tmp_path)
    book = extract(pack_of(story))

    assert book.title == "ごんぎつね"
    assert book.author == "新美南吉"
    assert book.narrator == "持田怜香"
    assert book.publisher == "ATDO"
    assert book.language == "ja"
    assert book.identifier == UUID
    assert [chapter.title for chapter in book.chapters] == ["一", "二"]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == ["s0.mp3", "s1.mp3"]
    assert all(len(chapter.segments) == 1 for chapter in book.chapters)
    assert book.front_matter[0].src.name == "title.mp3"


def test_a_story_without_a_choice_leads_from_each_part_to_the_next(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path)))

    assert [chapter.next for chapter in book.chapters] == [None, ()]


def test_a_part_named_after_a_node_is_named_after_its_place(tmp_path: Path) -> None:
    notes = {key: dict(value) for key, value in NOTES.items()}
    notes["s0"]["title"] = "s420"
    book = extract(pack_of(write_story(tmp_path, NODES, notes)))

    assert [chapter.title for chapter in book.chapters] == ["Part 1", "二"]


def test_a_story_with_no_title_of_its_own_is_named_after_the_folder_it_lives_in(
    tmp_path: Path,
) -> None:
    story = tmp_path / "story"
    story.mkdir()
    write_story(story)
    (story / "metadata.json").write_text(json.dumps({"uuid": UUID}), encoding="utf-8")

    nested = tmp_path / "nested.zip"
    with zipfile.ZipFile(nested, "w") as zf:
        for file in sorted(story.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(story.parent))
    with open_pack(nested) as pack:
        assert extract(pack).title == "story"

    flat = tmp_path / "flat.zip"
    with zipfile.ZipFile(flat, "w") as zf:
        for file in sorted(story.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(story))
    with open_pack(flat) as pack:
        assert extract(pack).title == "Untitled"


def test_the_story_keeps_its_own_id_when_it_is_written_out_again(tmp_path: Path) -> None:
    assert story_uuid(extract(pack_of(write_story(tmp_path)))) == UUID


def test_a_story_cut_at_sentences_uses_the_timings_it_ships(tmp_path: Path) -> None:
    story = write_story(tmp_path)
    book = extract(pack_of(story), "sentence")

    first, second = book.chapters[0].segments
    assert (first.begin, first.end) == (0.0, 2.5)
    assert (second.begin, second.end) == (2.5, 5.0)
    assert all(segment.src.name == "s0.mp3" for segment in book.chapters[0].segments)
    # The part with no text of its own stays one part.
    assert len(book.chapters[1].segments) == 1


def test_the_synced_text_a_story_ships_is_read_back_with_it(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path)))
    chapter = book.chapters[0]

    assert chapter.text == "一"
    assert chapter.body == "一 二"
    assert [span.text for span in chapter.spans] == ["一", "二"]
    assert [span.end for span in chapter.spans] == [2.5, 5.0]


def test_a_story_with_no_text_gives_the_same_parts_at_every_level(tmp_path: Path) -> None:
    story = write_story(tmp_path)
    (story / "text" / "s0.srt").unlink()
    (story / "text" / "s0.lrc").unlink()
    books = {level: extract(pack_of(story), level) for level in CUT_LEVELS}

    assert {len(book.chapters) for book in books.values()} == {2}
    assert books["chapter"].chapters[0].segments == books["sentence"].chapters[0].segments


def test_a_story_that_only_reads_its_lyric_file_keeps_its_lines(tmp_path: Path) -> None:
    story = write_story(tmp_path)
    (story / "text" / "s0.srt").unlink()
    book = extract(pack_of(story), "sentence")

    lines = book.chapters[0].spans
    assert [line.begin for line in lines] == [0.0, 2.5]
    # A lyric file stamps the start of each line, so the last one plays to the end.
    assert lines[-1].end is None


def test_a_story_without_cards_takes_every_stage_as_a_part(tmp_path: Path) -> None:
    nodes = {
        "startAction": {"action": "a", "index": 0},
        "stages": {
            "a0": stage("0.png", "0.mp3", {"action": "a", "index": 1}, None),
            "a1": stage("1.png", "1.mp3", None, None),
        },
        "actions": {"a": [{"stage": "a0"}, {"stage": "a1"}]},
    }
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes={})))

    assert [chapter.title for chapter in book.chapters] == ["Part 1", "Part 2"]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == ["0.mp3", "1.mp3"]


def test_a_story_whose_menu_holds_some_of_its_parts_lists_only_those(tmp_path: Path) -> None:
    """A story that runs some of its screens straight through holds only the others in its
    own chapter list, and the list is what a rebuild counts as its chapters."""
    nodes = {
        "startAction": {"action": "m", "index": 0},
        "stages": {
            "m0": stage("m0.png", "c0.mp3", {"action": "s0", "index": 0}, None),
            "s0": stage(None, "s0.mp3", {"action": "s1", "index": 0}, {"action": "m", "index": 0}),
            "s1": stage("s1.png", "s1.mp3", None, {"action": "s1", "index": 0}),
        },
        "actions": {"m": [{"stage": "m0"}], "s0": [{"stage": "s0"}], "s1": [{"stage": "s1"}]},
    }
    notes = {
        "m0": {"title": "m0", "notes": "一"},
        "s0": {"title": "一", "notes": ""},
        "s1": {"title": "二", "notes": ""},
    }
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.listed for chapter in book.chapters] == [True, False]


def test_a_card_marked_as_a_chapter_lists_the_part_it_announces(tmp_path: Path) -> None:
    """The store stories mark the card they announce a chapter on; the screens that chapter
    runs through after it carry no mark."""
    nodes = {
        "startAction": {"action": "ch0", "index": 0},
        "stages": {
            "ch0": stage("m0.png", "c0.mp3", {"action": "s0", "index": 0}, None),
            "s0": stage(None, "s0.mp3", {"action": "s1", "index": 0}, {"action": "ch0", "index": 0}),
            "s1": stage("s1.png", "s1.mp3", None, {"action": "s1", "index": 0}),
        },
        "actions": {"ch0": [{"stage": "ch0"}], "s0": [{"stage": "s0"}], "s1": [{"stage": "s1"}]},
    }
    nodes["stages"]["ch0"]["role"] = "chapter"
    notes = {
        "s0": {"title": "一", "notes": ""},
        "s1": {"title": "二", "notes": ""},
    }
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.listed for chapter in book.chapters] == [True, False]


def test_a_story_whose_menu_holds_every_card_lists_every_part(tmp_path: Path) -> None:
    """An ordinary book holds a card for every part, so its own list marks them all."""
    book = extract(pack_of(write_story(tmp_path)))

    assert [chapter.listed for chapter in book.chapters] == [True, True]


def test_a_story_that_numbers_nothing_leaves_its_parts_unmarked(tmp_path: Path) -> None:
    """A graph with no chapter menu says nothing about its own list; the conversion counts
    every part it plays."""
    nodes = {
        "startAction": {"action": "a", "index": 0},
        "stages": {
            "a0": stage("0.png", "0.mp3", {"action": "a", "index": 1}, None),
            "a1": stage("1.png", "1.mp3", None, None),
        },
        "actions": {"a": [{"stage": "a0"}, {"stage": "a1"}]},
    }
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes={})))

    assert [chapter.listed for chapter in book.chapters] == [False, False]


def test_a_story_whose_graph_loops_is_read_once(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s1"]["ok"] = {"action": "m", "index": 0}
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    assert [chapter.title for chapter in book.chapters] == ["一", "二"]


BRANCHING = {
    "startAction": {"action": "m", "index": 0},
    "stages": {
        "m0": stage("m0.png", "c0.mp3", {"action": "s0", "index": 0}, None),
        "s0": stage(None, "s0.mp3", {"action": "choice", "index": 0}, {"action": "m", "index": 0}),
        "q1": stage(None, "q1.mp3", {"action": "join", "index": 0}, {"action": "m", "index": 0}),
        "q2": stage(None, "q2.mp3", None, {"action": "m", "index": 0}),
        "q3": stage(None, "q3.mp3", None, {"action": "m", "index": 0}),
    },
    "actions": {
        "m": [{"stage": "m0"}],
        "s0": [{"stage": "s0"}],
        "choice": [{"stage": "q1"}, {"stage": "q2"}, {"stage": "q3"}],
        "join": [{"stage": "q3"}],
    },
}

BRANCH_NOTES = {
    "m0": {"title": "m0", "notes": "一"},
    "s0": {"title": "一", "notes": ""},
    "q1": {"title": "二", "notes": ""},
    "q2": {"title": "三", "notes": ""},
    "q3": {"title": "四", "notes": ""},
}


def test_a_story_with_a_choice_keeps_the_parts_sitting_on_each_branch(tmp_path: Path) -> None:
    story = write_story(tmp_path, nodes=BRANCHING, notes=BRANCH_NOTES)
    book = extract(pack_of(story))

    assert [chapter.title for chapter in book.chapters] == ["一", "二", "三", "四"]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == [
        "s0.mp3",
        "q1.mp3",
        "q2.mp3",
        "q3.mp3",
    ]


def test_a_choice_says_which_parts_it_offers(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path, nodes=BRANCHING, notes=BRANCH_NOTES)))

    # 0-based part numbers: part 0 offers the three branches, and the first of them
    # runs on into the last.
    assert [chapter.next for chapter in book.chapters] == [(1, 2, 3), (3,), (), ()]


def test_a_choice_the_converter_wrote_reads_back_as_it_was(tmp_path: Path) -> None:
    nodes = build_nodes(["s0", "s1", "s2"], ["c0.mp3", "c1.mp3", "c2.mp3"], chapter_next=[(1, 2), (2,), ()])
    notes = {name: {"title": name, "notes": ""} for name in nodes["stages"] if name.startswith("s")}
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.next for chapter in book.chapters] == [(1, 2), None, ()]


SILENT_BRANCH = {
    "startAction": {"action": "m", "index": 0},
    "stages": {
        "m0": stage("m0.png", "c0.mp3", {"action": "s0", "index": 0}, None),
        "s0": stage(None, "s0.mp3", {"action": "choice", "index": 0}, {"action": "m", "index": 0}),
        "q1": stage("pic.png", None, {"action": "on", "index": 0}, {"action": "m", "index": 0}),
        "q2": stage(None, "q2.mp3", None, {"action": "m", "index": 0}),
    },
    "actions": {
        "m": [{"stage": "m0"}],
        "s0": [{"stage": "s0"}],
        "choice": [{"stage": "q1"}, {"stage": "q2"}],
        "on": [{"stage": "q2"}],
    },
}

SILENT_NOTES = {
    "m0": {"title": "m0", "notes": "一"},
    "s0": {"title": "一", "notes": ""},
    "q1": {"title": "二", "notes": ""},
    "q2": {"title": "三", "notes": ""},
}


def test_a_part_that_carries_only_a_picture_is_still_a_part(tmp_path: Path) -> None:
    """A game's stage can carry nothing but the picture it shows. A part list built
    from the parts that speak would drop it, and with it the branch that leads there."""
    book = extract(pack_of(write_story(tmp_path, nodes=SILENT_BRANCH, notes=SILENT_NOTES)))

    assert [chapter.title for chapter in book.chapters] == ["一", "二", "三"]
    assert [len(chapter.segments) for chapter in book.chapters] == [1, 0, 1]
    assert book.chapters[1].body == ""
    assert book.chapters[1].image.name == "pic.png"


def test_a_choice_keeps_the_branch_that_carries_no_audio(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path, nodes=SILENT_BRANCH, notes=SILENT_NOTES)))

    assert [chapter.next for chapter in book.chapters] == [(1, 2), None, ()]


HINT_NODES = json.loads(json.dumps(NODES))
HINT_NODES["stages"]["s0"]["home"] = {"action": "h0", "index": 0}
HINT_NODES["stages"]["h0"] = stage("h0.png", "h0.mp3", {"action": "s0", "index": 0}, {"action": "m", "index": 0})
HINT_NODES["actions"]["h0"] = [{"stage": "h0"}]
HINT_NOTES = {**NOTES, "h0": {"title": "Indice", "notes": ""}}


def test_the_hint_a_chapter_keeps_behind_its_back_button_reads_back_as_a_part(tmp_path: Path) -> None:
    """`h0` sits off the story's own path: only part one's Back button reaches it.
    A part list built by walking the OK transitions alone would drop it, and the
    chapter would lose the screen it keeps behind HOME."""
    book = extract(pack_of(write_story(tmp_path, nodes=HINT_NODES, notes=HINT_NOTES)))

    assert [chapter.title for chapter in book.chapters] == ["一", "二", "Indice"]
    assert [chapter.hidden for chapter in book.chapters] == [False, False, True]
    assert [chapter.back for chapter in book.chapters] == [2, None, None]
    assert book.chapters[2].segments[0].src.name == "h0.mp3"
    assert book.chapters[2].image.name == "h0.png"


def test_a_back_menu_made_of_the_story_s_own_parts_adds_no_part(tmp_path: Path) -> None:
    """A chapter menu and a game's back menu are stages the story walks to anyway,
    so rebuilding the part list already carries them."""
    book = extract(pack_of(write_story(tmp_path)))

    assert [chapter.hidden for chapter in book.chapters] == [False, False]
    assert [chapter.back for chapter in book.chapters] == [None, None]


def test_a_hint_the_converter_wrote_reads_back_as_a_hint(tmp_path: Path) -> None:
    nodes = build_nodes(
        ["s0", "s1", "h0"],
        ["c0.mp3", "c1.mp3", None],
        chapter_hidden=[False, False, True],
        chapter_back=[None, 2, None],
    )
    notes = {name: {"title": name, "notes": ""} for name in nodes["stages"] if name.startswith("s")}
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.hidden for chapter in book.chapters] == [False, False, True]
    assert [chapter.back for chapter in book.chapters] == [None, 2, None]


def test_a_story_that_rewinds_through_its_menu_reads_the_same_parts(tmp_path: Path) -> None:
    """The chapter list HOME walks to is made of the story's own cards, and a card is not a
    part: naming those cards on Back does not add them to the part list, nor move a part's
    title onto the card that introduces it."""
    nodes = build_nodes(["s0", "s1", "s2"], ["c0.mp3", "c1.mp3", "c2.mp3"], menu_back=True)
    notes = {name: {"title": f"Chapitre {name}", "notes": ""} for name in nodes["stages"] if name.startswith("s")}
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.title for chapter in book.chapters] == ["Chapitre s0", "Chapitre s1", "Chapitre s2"]
    assert [chapter.listed for chapter in book.chapters] == [True, True, True]
    assert book.inventory[-1].name == "progression"


def test_a_branch_running_back_into_the_story_is_read_once(tmp_path: Path) -> None:
    # `q1` runs into `q3`, which the choice already offers beside it, and `q2` runs
    # back to `s0`, which is where the choice came from.
    nodes = json.loads(json.dumps(BRANCHING))
    nodes["stages"]["q2"]["ok"] = {"action": "s0", "index": 0}
    story = write_story(tmp_path, nodes=nodes, notes=BRANCH_NOTES)
    book = extract(pack_of(story))

    assert [chapter.segments[0].src.name for chapter in book.chapters] == [
        "s0.mp3",
        "q1.mp3",
        "q2.mp3",
        "q3.mp3",
    ]


INVENTORY_NODES = json.loads(json.dumps(NODES))
INVENTORY_NODES["inventory"] = [
    {"name": "Renard", "initialNumber": 1, "maxNumber": 3, "display": 1, "image": "i0.png"},
    {"name": "Clé", "initialNumber": 0, "maxNumber": 0, "display": 0},
]
INVENTORY_NODES["stages"]["m0"]["items"] = [{"type": 1, "item": 0, "number": 2}]
INVENTORY_NODES["stages"]["s1"]["items"] = [{"type": 3, "item": 1, "assignItem": 0}]
INVENTORY_NODES["stages"]["s1"]["inventoryReset"] = True


def test_the_inventory_a_story_carries_reads_back_with_it(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path, nodes=INVENTORY_NODES)))

    assert [
        (item.name, item.initial_number, item.max_number, item.display) for item in book.inventory
    ] == [("Renard", 1, 3, 1), ("Clé", 0, 0, 0)]
    assert book.inventory[0].image.name == "i0.png"
    assert book.inventory[1].image is None


def test_the_operations_a_story_performs_stay_on_the_part_that_plays(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path, nodes=INVENTORY_NODES)))

    # `m0` is a card the rebuilt story has no stage of its own for, so the operation
    # it performs moves onto the part it leads into.
    assert book.chapters[0].items == (ItemOp(type=1, item=0, number=2),)
    assert book.chapters[1].items == (ItemOp(type=3, item=1, assign_item=0),)
    assert book.chapters[1].inventory_reset is True


def test_a_story_with_no_inventory_carries_none(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path)))

    assert book.inventory == ()
    assert all(chapter.items == () and not chapter.inventory_reset for chapter in book.chapters)


def test_a_part_picture_the_pack_carries_reads_back_with_it(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s0"]["image"] = "scene0.png"
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == [
        "scene0.png",
        None,
    ]
    assert book.chapters[0].image.parent.name == "images"


def test_a_part_keeps_the_ground_the_converter_drew_under_its_card(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s0"]["image"] = "s0.png"
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    # `s0.png` is the picture the card `m0.png` was lettered over: the part's own, and
    # the only copy of it a pack this tool wrote carries.
    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == ["s0.png", None]


def test_the_lettered_card_a_part_plays_over_is_not_read_back_as_its_picture(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s0"]["image"] = "m0.png"
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    # `m0.png` is the card, lettering and all: handing it to the part would letter it twice.
    assert [chapter.image for chapter in book.chapters] == [None, None]


def test_a_story_drawn_in_the_editor_carries_the_picture_each_part_plays_with(tmp_path: Path) -> None:
    """A story drawn in Telmi Sync Studio's editor has no `m` menu: each stage carries
    the illustration it plays with, named after the stage. Those are the story's own
    pictures, and the same name shape that marks a card this tool drew."""
    nodes = {
        "startAction": {"action": "a0", "index": 0},
        "stages": {
            "s1": stage("s1.png", "s1.mp3", {"action": "a1", "index": 0}, None),
            "s2": stage("s2.png", "s2.mp3", None, None),
        },
        "actions": {"a0": [{"stage": "s1"}], "a1": [{"stage": "s2"}]},
    }
    notes = {"s1": {"title": "Un", "notes": ""}, "s2": {"title": "Deux", "notes": ""}}
    book = extract(pack_of(write_story(tmp_path, nodes=nodes, notes=notes)))

    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == [
        "s1.png",
        "s2.png",
    ]


def test_the_cover_a_part_plays_over_is_not_read_back_as_a_part_picture(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s0"]["image"] = "play.png"
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    # `play.png` is the unlettered cover this tool drew for the part to play over.
    assert [chapter.image for chapter in book.chapters] == [None, None]


def test_a_part_takes_the_picture_of_the_card_that_leads_into_it(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["m0"]["image"] = "gon.png"
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    # The part shows the card it was read from, so that card is where its picture is.
    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == ["gon.png", None]


def test_a_card_picture_the_converter_wrote_is_not_handed_to_the_part_behind_it(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path)))

    assert [chapter.image for chapter in book.chapters] == [None, None]


def test_a_part_keeps_the_sound_its_card_already_plays(tmp_path: Path) -> None:
    book = extract(pack_of(write_story(tmp_path)))

    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == [
        "c0.mp3",
        "c1.mp3",
    ]
    assert book.chapters[0].card_audio.parent.name == "audios"


def test_a_card_that_plays_nothing_leaves_its_part_without_a_sound(tmp_path: Path) -> None:
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["m1"]["audio"] = None
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == ["c0.mp3", None]


def test_a_part_that_waits_for_an_answer_reads_back_as_waiting(tmp_path: Path) -> None:
    """Each stage says whether the story runs on when its audio ends. A game asks a
    question and stays on its picture for the answer; a chapter of a linear story
    plays on to the next one."""
    nodes = json.loads(json.dumps(NODES))
    nodes["stages"]["s0"]["control"]["autoplay"] = True
    book = extract(pack_of(write_story(tmp_path, nodes=nodes)))

    assert [chapter.autoplay for chapter in book.chapters] == [True, False]


STORY_JSON = {
    "format": "v1",
    "version": 1,
    "title": "ごんぎつね",
    "description": DESCRIPTION,
    "nightModeAvailable": True,
    "stageNodes": [
        {
            "uuid": "cover",
            "type": "cover",
            "name": "ごんぎつね",
            "image": "A1.png",
            "audio": "A0.mp3",
            "okTransition": {"actionNode": "m", "optionIndex": 0},
            "homeTransition": None,
        },
        {
            "uuid": "u0",
            "type": "stage",
            "name": "m0",
            "image": "B1.png",
            "audio": "B0.mp3",
            "okTransition": {"actionNode": "s0", "optionIndex": 0},
            "homeTransition": None,
        },
        {
            "uuid": "u1",
            "type": "stage",
            "name": "s0",
            "image": None,
            "audio": "C0.mp3",
            "okTransition": {"actionNode": "m", "optionIndex": 1},
            "homeTransition": {"actionNode": "m", "optionIndex": 0},
        },
        {
            "uuid": "u2",
            "type": "stage",
            "name": "m1",
            "image": "D1.png",
            "audio": "D0.mp3",
            "okTransition": {"actionNode": "s1", "optionIndex": 0},
            "homeTransition": None,
        },
        {
            "uuid": "u3",
            "type": "stage",
            "name": "s1",
            "image": None,
            "audio": "E0.mp3",
            "okTransition": None,
            "homeTransition": {"actionNode": "m", "optionIndex": 1},
        },
    ],
    "actionNodes": [
        {"id": "m", "name": "menu", "options": ["u0", "u2"]},
        {"id": "s0", "name": "s0", "options": ["u1"]},
        {"id": "s1", "name": "s1", "options": ["u3"]},
    ],
}


def write_studio_archive(root: Path) -> Path:
    (root / "assets").mkdir(parents=True, exist_ok=True)
    (root / "story.json").write_text(json.dumps(STORY_JSON), encoding="utf-8")
    (root / "thumbnail.png").write_bytes(b"x")
    for node in STORY_JSON["stageNodes"]:
        for asset in (node["image"], node["audio"]):
            if asset:
                (root / "assets" / asset).write_bytes(b"x")
    return root


def test_a_studio_archive_reads_back_as_the_same_story(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    book = extract(pack_of(archive, "studio"))

    assert book.title == "ごんぎつね"
    assert book.author == "新美南吉"
    assert [chapter.title for chapter in book.chapters] == ["一", "二"]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == ["C0.mp3", "E0.mp3"]
    assert book.front_matter[0].src.name == "A0.mp3"


def test_a_studio_archive_names_its_parts_after_the_graph_when_it_lists_none(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    story = json.loads((archive / "story.json").read_text(encoding="utf-8"))
    story["description"] = "A story told without a part list."
    (archive / "story.json").write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
    book = extract(pack_of(archive, "studio"))

    # The stage names are the graph's own, so they are no title to read off.
    assert [chapter.title for chapter in book.chapters] == ["Part 1", "Part 2"]


def test_a_studio_part_keeps_the_picture_its_archive_carries(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    story = json.loads((archive / "story.json").read_text(encoding="utf-8"))
    # The archive names its assets its own way and calls the part by its title.
    story["stageNodes"][2]["name"] = "一"
    story["stageNodes"][2]["image"] = "C1.png"
    (archive / "story.json").write_text(json.dumps(story), encoding="utf-8")
    (archive / "assets" / "C1.png").write_bytes(b"x")
    book = extract(pack_of(archive, "studio"))

    assert [chapter.image.name if chapter.image else None for chapter in book.chapters] == ["C1.png", None]


def test_a_studio_part_of_a_story_the_converter_wrote_carries_no_picture_of_its_own(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    story = json.loads((archive / "story.json").read_text(encoding="utf-8"))
    story["stageNodes"][2]["image"] = "C1.png"
    (archive / "story.json").write_text(json.dumps(story), encoding="utf-8")
    (archive / "assets" / "C1.png").write_bytes(b"x")
    book = extract(pack_of(archive, "studio"))

    # The stage is named `s0`, one of the names this tool gives its own stages.
    assert [chapter.image for chapter in book.chapters] == [None, None]


def test_the_picture_on_the_cover_is_not_given_to_every_part(tmp_path: Path) -> None:
    book = extract(pack_of(write_studio_archive(tmp_path), "studio"))

    # The cover sits above the menu it opens, not on the way to any one part.
    assert [chapter.image for chapter in book.chapters] == [None, None]


def test_a_studio_part_keeps_the_sound_its_card_already_plays(tmp_path: Path) -> None:
    book = extract(pack_of(write_studio_archive(tmp_path), "studio"))

    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == [
        "B0.mp3",
        "D0.mp3",
    ]


def test_the_sound_on_the_cover_is_not_taken_as_a_card_sound(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    story = json.loads((archive / "story.json").read_text(encoding="utf-8"))
    # A published story opens straight on its first part, with no card between them.
    story["stageNodes"] = [node for node in story["stageNodes"] if node["uuid"] != "u0"]
    story["stageNodes"][0]["okTransition"] = {"actionNode": "s0", "optionIndex": 0}
    story["actionNodes"][0]["options"] = ["u2"]
    (archive / "story.json").write_text(json.dumps(story), encoding="utf-8")
    book = extract(pack_of(archive, "studio"))

    # That sound is the title the player already plays before any part of the story.
    assert [chapter.card_audio.name if chapter.card_audio else None for chapter in book.chapters] == [
        None,
        "D0.mp3",
    ]


def branch_off(story: dict, from_uuid: str, *audio: str) -> None:
    """A choice hanging off one stage, with a part of its own on each branch."""
    options = []
    for index, name in enumerate(audio):
        uuid = f"u{4 + index}"
        story["stageNodes"].append(
            {
                "uuid": uuid,
                "type": "stage",
                "name": f"s{2 + index}",
                "image": None,
                "audio": name,
                "okTransition": None,
                "homeTransition": {"actionNode": "m", "optionIndex": 0},
            }
        )
        options.append(uuid)
    for node in story["stageNodes"]:
        if node["uuid"] == from_uuid:
            node["okTransition"] = {"actionNode": "choice", "optionIndex": 0}
    story["actionNodes"].append({"id": "choice", "name": "choice", "options": options})


def write_branching_archive(root: Path, *audio: str) -> Path:
    story = json.loads((write_studio_archive(root) / "story.json").read_text(encoding="utf-8"))
    branch_off(story, "u1", *audio)
    (root / "story.json").write_text(json.dumps(story), encoding="utf-8")
    for name in audio:
        (root / "assets" / name).write_bytes(b"x")
    return root


def test_a_studio_archive_with_a_choice_keeps_the_parts_on_each_branch(tmp_path: Path) -> None:
    archive = write_branching_archive(tmp_path, "F0.mp3", "G0.mp3")
    book = extract(pack_of(archive, "studio"))

    assert [chapter.title for chapter in book.chapters] == ["Part 1", "Part 2", "Part 3", "Part 4"]
    assert [chapter.segments[0].src.name for chapter in book.chapters] == [
        "C0.mp3",
        "E0.mp3",
        "F0.mp3",
        "G0.mp3",
    ]


def test_a_studio_choice_says_which_parts_it_offers(tmp_path: Path) -> None:
    book = extract(pack_of(write_branching_archive(tmp_path, "F0.mp3", "G0.mp3"), "studio"))

    # The choice replaces the way on to `E0.mp3`, so it offers the two parts added
    # beside it and nothing else.
    assert [chapter.next for chapter in book.chapters] == [(2, 3), (), (), ()]


def test_a_branch_running_back_to_the_cover_does_not_read_it_twice(tmp_path: Path) -> None:
    archive = write_studio_archive(tmp_path)
    story = json.loads((archive / "story.json").read_text(encoding="utf-8"))
    story["stageNodes"][0]["homeTransition"] = {"actionNode": "m", "optionIndex": 0}
    story["stageNodes"][-1]["okTransition"] = {"actionNode": "again", "optionIndex": 0}
    story["actionNodes"].append({"id": "again", "name": "again", "options": ["cover"]})
    (archive / "story.json").write_text(json.dumps(story), encoding="utf-8")
    book = extract(pack_of(archive, "studio"))

    assert [chapter.segments[0].src.name for chapter in book.chapters] == ["A0.mp3", "C0.mp3", "E0.mp3"]


def draw(path: Path, size: tuple[int, int]) -> None:
    Image.new("RGB", size).save(path)


def test_a_story_says_which_player_its_pictures_were_drawn_for(tmp_path: Path) -> None:
    story = write_story(tmp_path)
    draw(story / "title.png", (640, 480))
    assert story_reader.player_of(pack_of(story)) == "telmi"

    draw(story / "title.png", (320, 212))
    assert story_reader.player_of(pack_of(story)) == "flam"

    draw(story / "title.png", (320, 240))
    assert story_reader.player_of(pack_of(story)) == "lunii"


def test_a_studio_archive_is_always_a_lunii_story(tmp_path: Path) -> None:
    assert story_reader.player_of(pack_of(write_studio_archive(tmp_path), "studio")) == "lunii"
