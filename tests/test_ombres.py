"""The Lunii cover the shadow-and-light models draw: its values, its names and its gates."""

from __future__ import annotations

import argparse
import builtins
import json
import os
import re
import subprocess
import symtable
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from daisy2telmi import cli, i18n, images, jobs, lif, ombres, settings, tts
from daisy2telmi.cli import main
from daisy2telmi.extractor import AudioSegment, Book, Chapter


def book(*images: Path | None) -> Book:
    chapters = tuple(
        Chapter(f"Part {index}", (AudioSegment(Path(f"{index}.mp3")),), image=image)
        for index, image in enumerate(images, start=1)
    )
    return Book(title="Wesh la fée", chapters=chapters)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch) -> Path:
    """Nothing here touches the machine's real data folder or its real settings."""
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    return tmp_path


# A machine's own Python: the base an environment of the app's own is built from.
MACHINE = "/usr/bin/python3"


def test_the_values_start_at_the_ones_the_snapshot_was_checked_on() -> None:
    values = ombres.params()
    assert values[ombres.PAINT] is True
    for name, param in ombres.PARAMS.items():
        assert values[name] == param.default
        if param.whole:
            assert isinstance(values[name], int)


def test_a_saved_value_moves_only_the_value_it_names() -> None:
    values = ombres.params({"blur": 3.0, "nonsense": 1})
    assert values["blur"] == 3.0
    assert values["outline"] == ombres.PARAMS["outline"].default
    assert "nonsense" not in values


def test_a_second_run_over_a_drawn_cover_replaces_it() -> None:
    first = ombres.drawn(Path("/x/Le tresor.png"))
    again = ombres.drawn(first)
    assert first == again == settings.cover_out() / "Le tresor-ombres.png"


def test_a_book_whose_cards_all_reuse_the_cover_is_left_as_it_is(monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(ombres, "make_covers", lambda pairs, values=None: asked.append(pairs) or [])
    unchanged = book(None, None)
    assert ombres.restyle(unchanged, Path("/scratch")) is unchanged
    assert asked == []


def _fake_run(monkeypatch, tmp_path) -> list[dict]:
    """Stand in for the model run: read the job it was handed, and leave the pictures it was told to."""
    seen: list[dict] = []

    def run(exe, args, env) -> None:
        job = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
        seen.append(job)
        for source, dest in job["covers"]:
            assert Path(source).is_file(), f"{source} was handed to the models but is not there"
            Path(dest).write_bytes(b"png")

    monkeypatch.setattr(ombres, "available", lambda: True)
    monkeypatch.setattr(ombres, "python", lambda: "python")
    monkeypatch.setattr(ombres, "models", lambda: tmp_path / "models")
    monkeypatch.setattr(ombres, "_run", run)
    return seen


def test_the_models_get_one_job_and_the_folder_they_write_into(monkeypatch, tmp_path) -> None:
    seen = _fake_run(monkeypatch, tmp_path)
    source = tmp_path / "cover.png"
    source.write_bytes(b"original")
    out = tmp_path / "never-made" / "cover-ombres.png"

    ombres.make_covers([(source, out)])

    assert out.read_bytes() == b"png"
    assert len(seen) == 1
    assert seen[0]["covers"] == [[str(source), str(out)]]
    assert seen[0]["canvas"] == list(images.screen("lunii")[1])


def test_the_job_file_is_shut_before_it_is_removed(monkeypatch, tmp_path) -> None:
    """Windows refuses to delete a file its own process still holds open, so a job
    left open drew the cover and then ended the run in a PermissionError there."""
    handles: list[int] = []
    real = tempfile.mkstemp

    def kept(*args, **kwargs):
        handle, name = real(*args, **kwargs)
        handles.append(handle)
        return handle, name

    _fake_run(monkeypatch, tmp_path)
    monkeypatch.setattr(tempfile, "mkstemp", kept)
    source = tmp_path / "cover.png"
    source.write_bytes(b"original")

    ombres.make_covers([(source, tmp_path / "cover-ombres.png")])

    assert handles, "the job came from mkstemp"
    for handle in handles:
        with pytest.raises(OSError):
            os.fstat(handle)


def test_every_picture_the_pack_carries_is_redrawn_once(monkeypatch, tmp_path) -> None:
    def draw(pairs, values=None):
        for _, dest in pairs:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"png")
        return [dest for _, dest in pairs]

    monkeypatch.setattr(ombres, "make_covers", draw)
    source = tmp_path / "scene0.png"
    source.write_bytes(b"original")
    restyled = ombres.restyle(book(source, None), tmp_path / "scratch")

    assert [chapter.image for chapter in restyled.chapters] == [
        tmp_path / "scratch" / f"scene0{ombres.SUFFIX}.png",
        None,
    ]
    # The pack's own picture is an input: it is never overwritten.
    assert source.read_bytes() == b"original"


def test_a_scene_the_store_shipped_as_a_lif_is_decoded_before_the_models(monkeypatch, tmp_path) -> None:
    """The store's own pictures are `.lif`, which the cover pipeline cannot open."""
    asked: list[list[tuple[Path, Path]]] = []

    def draw(pairs, values=None):
        for source, dest in pairs:
            assert source.suffix == ".png", "the models are handed a picture they can open"
            dest.write_bytes(b"png")
        asked.append(pairs)
        return [dest for _, dest in pairs]

    monkeypatch.setattr(ombres, "make_covers", draw)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    scene = tmp_path / "s0.lif"
    scene.write_bytes(lif.encode(Image.new("RGBA", (8, 8), (26, 30, 42, 255))))

    restyled = ombres.restyle(book(scene), scratch)

    assert asked[0][0][0] == scratch / "lif0.png"
    assert restyled.chapters[0].image == scratch / f"scene0{ombres.SUFFIX}.png"


def test_a_second_cover_is_asked_of_the_pipeline_a_different_way() -> None:
    """The models answer one picture the same way every time, so a second cover of the
    same crop only comes from asking differently. Each try stands on the saved values.
    """
    saved = {"blur": 2.0}
    asked = ombres.variants(saved)

    assert asked[0] == saved, "the first cover is the values as they stand"
    assert all(values["blur"] == 2.0 for values in asked), "a saved value carries into every try"
    assert len({tuple(sorted(values.items())) for values in asked}) == len(asked), (
        "no two tries ask the same thing"
    )
    for values in asked:
        for name, value in values.items():
            param = ombres.PARAMS[name]
            assert param.low <= value <= param.high, f"{name}={value} is outside the slider"


def test_each_cover_tried_from_one_crop_is_kept_under_its_own_name(tmp_path) -> None:
    first = ombres.drawn(tmp_path / "cover.png")
    second = ombres.drawn(tmp_path / "cover.png", 1)
    again = ombres.drawn(second, 1)

    assert first.name == f"cover{ombres.SUFFIX}.png"
    assert second.name == f"cover{ombres.SUFFIX}2.png"
    assert again == second, "a run over a cover already drawn does not stack another behind it"


def test_the_cover_environment_is_not_built_from_a_speech_one(monkeypatch, tmp_path) -> None:
    """The cover models get an environment of their own. The interpreter the app built
    for a speech engine - which the options still hold after an install - is not the
    Python this one is built from, and the answer about whether an install is possible
    is given with the Python the install would actually use."""
    started: list[list[str]] = []
    speech = settings.speech_env(tts.PIPER)
    (speech / "bin").mkdir(parents=True)
    (speech / "bin" / "python").symlink_to(MACHINE)

    def fake_run(argv, **kwargs):
        started.append(argv)
        return subprocess.CompletedProcess(argv, 0, "3.13\n", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts, "_stream", lambda exe, args, label: started.append([exe, *args]))
    monkeypatch.setattr(tts, "_names", lambda: [MACHINE])
    monkeypatch.setattr(ombres, "models", lambda: tmp_path / "models")
    tts._answers.clear()

    named = str(speech / "bin/python")
    assert tts._bounded(named, ombres.MAX_PYTHON) == MACHINE, "the speech environment is not a base, the machine's is"
    assert ombres.has_python(named) is True, "so the page says yes because of the machine, not because of it"

    exe = ombres.install(named)

    built = [argv for argv in started if "venv" in argv]
    assert built == [[MACHINE, "-m", "venv", str(ombres.env())]], "the environment is built from the machine's Python"
    assert exe == str(ombres.env() / "bin/python")


def test_the_cover_tools_refuse_to_draw_before_they_are_installed(monkeypatch) -> None:
    monkeypatch.setattr(ombres, "available", lambda: False)
    with pytest.raises(ombres.CoverError, match="Options page"):
        ombres.make_covers([(Path("a.png"), Path("b.png"))])


def test_the_cover_is_only_drawn_for_the_grey_lunii_export(tmp_path, caplog) -> None:
    for fmt in ("telmi", "lunii-pk", "flam", "merlin"):
        assert main([str(tmp_path / "pack.zip"), str(tmp_path / fmt), "--format", fmt, "--ai-cover"]) == 2
    assert "grey Lunii card's own look" in caplog.text


def test_the_command_line_installs_the_cover_tools_without_a_pack(monkeypatch) -> None:
    asked: list = []
    monkeypatch.setattr(ombres, "install", lambda python=None: asked.append(python) or "python")
    assert main(["--install-cover"]) == 0
    assert asked == [None]


def test_the_cover_install_takes_the_run_s_python_as_its_base(monkeypatch) -> None:
    """One Python is the base of every environment the app builds, so the one named for
    the speech engines is the base the cover tools are built from too."""
    asked: list = []
    monkeypatch.setattr(ombres, "install", lambda python=None: asked.append(python) or "python")
    assert main(["--install-cover", "--tts-python", "/opt/python"]) == 0
    assert asked == ["/opt/python"]


def test_a_cover_install_that_fails_says_why(monkeypatch, caplog) -> None:
    def fail(python=None):
        raise ombres.CoverError("no Python")

    monkeypatch.setattr(ombres, "install", fail)
    assert main(["--install-cover"]) == 2
    assert "no Python" in caplog.text


def test_a_cover_param_names_a_value_the_models_know() -> None:
    assert cli._cover_param("blur=2.5") == ("blur", 2.5)
    assert cli._cover_param("outline=4") == ("outline", 4.0)
    assert cli._cover_param("paint=no") == (ombres.PAINT, False)
    assert cli._cover_param("paint=YES") == (ombres.PAINT, True)
    for word in ("blur", "blur 2", "shade=2", "blur=fast", "paint=maybe"):
        with pytest.raises(argparse.ArgumentTypeError):
            cli._cover_param(word)


def _args(**changes) -> argparse.Namespace:
    return argparse.Namespace(**{"cover_scenes": None, "cover_param": None, **changes})


def test_the_saved_cover_values_are_kept_and_the_flags_set_over_them(monkeypatch) -> None:
    monkeypatch.setattr(settings, "load", lambda: dict(settings.DEFAULTS, cover_params={"blur": 2.0}))
    assert cli.cover_params(_args()) == {"blur": 2.0}
    assert cli.cover_params(_args(cover_param=[("blur", 4.0), ("outline", 6.0)])) == {"blur": 4.0, "outline": 6.0}


def test_the_saved_redraw_choice_is_kept_until_a_flag_answers(monkeypatch) -> None:
    monkeypatch.setattr(settings, "load", lambda: dict(settings.DEFAULTS, cover_scenes=True))
    assert cli.cover_scenes(_args()) is True
    assert cli.cover_scenes(_args(cover_scenes=False)) is False
    monkeypatch.setattr(settings, "load", lambda: dict(settings.DEFAULTS, cover_scenes=False))
    assert cli.cover_scenes(_args(cover_scenes=True)) is True


def test_the_command_line_a_job_prints_redraws_the_pictures_it_said_it_would(tmp_path) -> None:
    redraw = jobs.Job(pack=tmp_path / "book.zip", out=tmp_path / "out", fmt="lunii", cover_scenes=True)
    cover_only = jobs.Job(pack=tmp_path / "book.zip", out=tmp_path / "out", fmt="lunii")
    assert "--cover-scenes" in redraw.words()
    assert "--cover-scenes" not in cover_only.words()


def test_every_cover_word_the_window_asks_for_exists_in_every_language() -> None:
    gui = Path(__file__).resolve().parents[1] / "src" / "daisy2telmi" / "gui.py"
    asked = set(re.findall(r'"(cover_[a-z_]+)"', gui.read_text(encoding="utf-8")))
    asked -= set(settings.DEFAULTS)
    # The window names each slider after its parameter, so those never appear as a literal.
    asked |= {f"cover_{name}" for name in ombres.PARAMS}
    assert asked
    for code, words in i18n.UI.items():
        assert not sorted(asked - set(words)), f"{code} is missing {sorted(asked - set(words))}"


def test_each_script_the_app_runs_outside_itself_binds_every_name_it_reads() -> None:
    """These scripts are run by another Python and never imported here, so a name they
    read without ever binding it only shows up in a published binary.

    `ombres_run.py` cut, blurred and rebuilt the cover, then stopped on the `canvas` the
    job handed it and its `main` never read out of the JSON.
    """
    package = Path(__file__).resolve().parents[1] / "src" / "daisy2telmi"
    scripts = sorted(package.glob("*_run.py")) + sorted(package.glob("*_speak.py"))
    assert scripts
    for script in scripts:
        top = symtable.symtable(script.read_text(encoding="utf-8"), script.name, "exec")
        bound = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported()}
        tables = list(top.get_children())
        while tables:
            table = tables.pop()
            tables.extend(table.get_children())
            read = {
                s.get_name()
                for s in table.get_symbols()
                if s.is_referenced() and s.is_global() and not (s.is_local() or s.is_parameter())
            }
            missing = sorted(read - bound - set(dir(builtins)))
            assert not missing, f"{script.name}: {table.get_name()} reads {missing}, which nothing binds"


def test_a_python_that_cannot_start_arrives_as_a_cover_error(monkeypatch) -> None:
    """The GUI reads only CoverError: an environment step handed a Python that is
    not there has to say so as one, not as an OSError that stops it with no word."""

    def fail(env, label, python=None, maximum=None):
        raise OSError(2, "No such file or directory", "/usr/bin/python3")

    monkeypatch.setattr(tts, "make_env", fail)
    with pytest.raises(ombres.CoverError, match="No such file"):
        ombres.install()
