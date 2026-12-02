"""The Lua table a Flam pack's `script/nodes.lua` holds, read back into Python."""

from __future__ import annotations

import pytest

from daisy2telmi import flam_pk, lua_table


def test_the_table_a_return_leads() -> None:
    assert lua_table.parse('return { title = "Asuna", total = 3 }') == {"title": "Asuna", "total": 3}


def test_a_run_of_values_comes_back_as_a_list() -> None:
    assert lua_table.parse("return { 1, 2, 3 }") == [1, 2, 3]


def test_named_fields_and_a_run_do_not_mix() -> None:
    assert lua_table.parse("return { 1, two = 2 }") == {1: 1, "two": 2}


def test_a_field_named_by_a_string_holds_that_string() -> None:
    assert lua_table.parse('return { ["start action"] = 1, [2] = "b" }') == {"start action": 1, 2: "b"}


def test_the_shapes_the_story_table_is_built_from() -> None:
    text = """
return {
  meta = { title = "Asuna", subtitle = "" },
  totalChapters = 2,
  start = { action = "m", index = 0 },
  title = nil,
  stages = {
    m0 = { audio = "s0.mp3", ok = { action = "s0", index = 0 }, ctrl = { ok = true, autoplay = false } }
  },
  actions = { m = { { stage = "m0" }, { stage = "m1", cond = { { chapter = 1 } } } } }
}
"""
    assert lua_table.parse(text) == {
        "meta": {"title": "Asuna", "subtitle": ""},
        "totalChapters": 2,
        "start": {"action": "m", "index": 0},
        "title": None,
        "stages": {
            "m0": {
                "audio": "s0.mp3",
                "ok": {"action": "s0", "index": 0},
                "ctrl": {"ok": True, "autoplay": False},
            }
        },
        "actions": {"m": [{"stage": "m0"}, {"stage": "m1", "cond": [{"chapter": 1}]}]},
    }


def test_an_empty_table() -> None:
    assert lua_table.parse("return { ctrl = {} }") == {"ctrl": {}}


def test_the_numbers_the_writer_emits() -> None:
    assert lua_table.parse("return { -1, 1.5, -2.25, 1e3, 0.0 }") == [-1, 1.5, -2.25, 1000.0, 0.0]


def test_the_escapes_the_writer_emits() -> None:
    assert lua_table.parse(r'return { "a\"b", "c\\d", "e\nf", "g\rg", "\233" }') == [
        'a"b',
        "c\\d",
        "e\nf",
        "g\rg",
        "é",
    ]


def test_the_header_and_the_separators_are_not_part_of_the_table() -> None:
    text = """-- written by daisy2telmi, do not edit by hand
return {
  a = 1,;
  b = 2,
}
"""
    assert lua_table.parse(text) == {"a": 1, "b": 2}


def test_a_table_that_is_never_closed_is_refused() -> None:
    with pytest.raises(lua_table.LuaTableError, match="never closed"):
        lua_table.parse("return { a = 1")


def test_a_bare_name_is_not_a_value() -> None:
    with pytest.raises(lua_table.LuaTableError, match="not a value"):
        lua_table.parse("return { a = chapter }")


def test_a_field_key_that_is_never_closed_is_refused() -> None:
    with pytest.raises(lua_table.LuaTableError, match=r"expected \]"):
        lua_table.parse('return { ["a" = 1 }')


def test_a_second_table_after_the_first_is_refused() -> None:
    with pytest.raises(lua_table.LuaTableError, match="more than one"):
        lua_table.parse("return { a = 1 } { b = 2 }")


def test_a_character_the_reader_has_no_rule_for_is_refused() -> None:
    with pytest.raises(lua_table.LuaTableError, match="unexpected"):
        lua_table.parse("return { a = 1 @ 2 }")


def test_every_table_the_writer_can_write_comes_back_as_it_was() -> None:
    graph = {
        "meta": {"title": "Une vie", "subtitle": "Maupassant"},
        "totalChapters": 3,
        "start": {"action": "m", "index": 0},
        "title": {"image": "title.lif", "audio": "title.mp3"},
        "inventory": [{"image": "item.lif", "name": "clé"}],
        "stages": {
            "m0": {
                "image": "m0.lif",
                "audio": "c0.mp3",
                "ok": {"action": "s0", "index": 0},
                "ctrl": {"ok": True, "home": True, "autoplay": False},
                "text": "Partie 0",
                "role": "chapter",
            },
            "s0": {"audio": "s0.mp3", "ok": {"action": "m", "index": 1}, "reset": None},
        },
        "actions": {"m": [{"stage": "m0"}, {"stage": "m1", "cond": [{"chapter": 2}]}]},
        "selector": "carousel",
        "wait": 1.25,
        "odd key": "quoted",
        "end": "ligne\nfin",
    }
    assert lua_table.parse(flam_pk._lua(graph)) == graph
