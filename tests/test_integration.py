"""End-to-end conversion of the real gon-ruby-mp3 DAISY 2.02 pack."""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from PIL import Image
import pytest

from daisy2telmi import audio, cli, covers, flam_device, images, lunii_device, lua_table, merlin, settings, story_reader, tea
from daisy2telmi.cli import CARD_FORMATS, main
from daisy2telmi.detector import StoryPack, open_pack
from daisy2telmi.extractor import ItemOp, extract
from daisy2telmi.telmi_builder import Announce, story_dir_name
from lunii_validator import validate_studio_zip
from nodes_validator import validate_story_dir, validate_story_zip

_PACK_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "gon-ruby-mp3.zip",
    Path("~/daisy/gon-ruby-mp3.zip").expanduser(),
)
PACK = next((p for p in _PACK_CANDIDATES if p.exists()), _PACK_CANDIDATES[-1])
requires_pack = pytest.mark.skipif(not PACK.exists(), reason=f"test pack missing: {PACK}")

# Declared by ncc.html (ncc:totalTime 00:22:56) and er_book_info.xml.
TOTAL_SECONDS = 1376.645
FRONT_MATTER_SECONDS = 7.197
EXPECTED_CHAPTERS = 6


@pytest.fixture(scope="module")
def story(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("story")
    assert main([str(PACK), str(out)]) == 0
    folders = [entry for entry in out.iterdir() if entry.is_dir()]
    assert len(folders) == 1, f"expected one story folder, got {[f.name for f in folders]}"
    return folders[0]


def probe(path: Path) -> dict[str, str]:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,sample_rate,channels,bit_rate:format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return dict(line.split("=", 1) for line in out.strip().splitlines())


@requires_pack
def test_the_folder_passes_telmis_own_import_checks(story: Path) -> None:
    """The six entries Telmi-Sync requires, plus every referenced media file."""
    assert validate_story_dir(story) == []


@requires_pack
def test_the_zip_passes_telmis_zip_import_checks(story: Path) -> None:
    zip_path = story.with_name(story.name + "-telmi.zip")
    assert zip_path.is_file(), f"no zip next to {story}"
    assert validate_story_zip(zip_path) == []
    with zipfile.ZipFile(zip_path) as archive:
        entries = archive.namelist()
    assert all(name.startswith(f"{story.name}/") for name in entries)
    assert f"{story.name}/nodes.json" in entries


@requires_pack
def test_the_story_folder_uses_telmis_naming(story: Path) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    assert story.name == story_dir_name(metadata["title"], metadata["uuid"], fallback=PACK.stem)


@requires_pack
def test_metadata_json_is_complete(story: Path) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["title"] == "ごんぎつね"
    assert metadata["image"] == "cover.png"
    assert metadata["uuid"]


@requires_pack
def test_nodes_json_has_one_chapter_per_top_level_chapter(story: Path) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    assert [name for name in nodes["stages"] if name.startswith("s")] == [
        f"s{k}" for k in range(EXPECTED_CHAPTERS)
    ]


@requires_pack
def test_every_chapter_has_a_card_image(story: Path) -> None:
    for k in range(EXPECTED_CHAPTERS):
        image = story / "images" / f"m{k}.png"
        assert image.is_file(), f"missing {image}"
        assert image.stat().st_size > 1000


@requires_pack
def test_the_story_keeps_the_books_own_words(story: Path) -> None:
    """The pack's synced text survives the conversion, although no story teller reads it."""
    with open_pack(PACK) as pack:
        timed = [k for k, chapter in enumerate(extract(pack).chapters) if chapter.spans]
    assert timed, "the test pack carries no synced text to keep"

    assert (story / "text" / "book.txt").read_text(encoding="utf-8").strip()
    for k in timed:
        for extension in (".lrc", ".srt"):
            assert (story / "text" / f"s{k}{extension}").is_file(), f"missing text/s{k}{extension}"
    for path in (story / "text").glob("*.lrc"):
        lines = path.read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("[ti:")
        assert any(line.startswith("[0") for line in lines[1:]), path

    zip_path = story.with_name(story.name + "-telmi.zip")
    with zipfile.ZipFile(zip_path) as archive:
        assert f"{story.name}/text/book.txt" in archive.namelist()


def _clip_count() -> int:
    with open_pack(PACK) as pack:
        return sum(len(chapter.segments) for chapter in extract(pack).chapters)


@requires_pack
@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe not installed")
def test_no_audio_is_dropped_from_the_book(story: Path) -> None:
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    scenes = sum(
        float(probe(story / "audios" / stage["audio"])["duration"])
        for name, stage in nodes["stages"].items()
        if name.startswith("s")
    )
    title = float(probe(story / "title.mp3")["duration"])
    # Joined clips keep their container's own padding, so the book can come out a
    # tolerance per clip longer than the marks declare. Nothing may be shorter.
    slack = audio.WHOLE_CLIP_TOLERANCE * _clip_count()
    assert scenes + title >= TOTAL_SECONDS - 0.5
    assert scenes + title <= TOTAL_SECONDS + slack
    assert title == pytest.approx(FRONT_MATTER_SECONDS, abs=audio.WHOLE_CLIP_TOLERANCE + 0.2)


@requires_pack
@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe not installed")
def test_audio_is_an_mp3_the_player_can_decode(story: Path) -> None:
    """Whole clips are joined as the pack wrote them; the player resamples to 44100 Hz."""
    for path in [story / "title.mp3", *(story / "audios").glob("s*.mp3")]:
        info = probe(path)
        assert info["codec_name"] == "mp3", path
        assert float(info["sample_rate"]) == 22050.0, path
        assert info["channels"] == "1", path
        assert 24_000 <= float(info["bit_rate"]) <= 320_000, path
    for path in (story / "audios").glob("c*.mp3"):
        assert float(probe(path)["sample_rate"]) == 44100.0, path


@requires_pack
def test_an_already_extracted_folder_is_accepted(tmp_path: Path) -> None:
    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(PACK) as archive:
        archive.extractall(unpacked)
    out = tmp_path / "out"
    assert main([str(unpacked), str(out)]) == 0
    story_folders = [entry for entry in out.iterdir() if entry.is_dir()]
    assert len(story_folders) == 1
    assert validate_story_dir(story_folders[0]) == []


@requires_pack
def test_an_existing_story_folder_is_refused_without_force(tmp_path: Path, caplog) -> None:
    out = tmp_path / "out"
    assert main([str(PACK), str(out)]) == 0
    (out / "keep.txt").write_text("do not clobber", encoding="utf-8")
    assert main([str(PACK), str(out)]) == 2
    assert (out / "keep.txt").read_text(encoding="utf-8") == "do not clobber"
    assert "a file of the same name already exists" in caplog.text, "the log names the clash"


@requires_pack
def test_a_file_that_will_not_be_given_up_says_so(tmp_path: Path, monkeypatch, caplog) -> None:
    """A story folder the machine holds — read-only, open elsewhere, on a full disk —
    is an overwrite that failed, and the log has to name it as the reason."""
    out = tmp_path / "out"
    assert main([str(PACK), str(out)]) == 0
    story = next(entry for entry in out.iterdir() if entry.is_dir())

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(story))

    monkeypatch.setattr(cli, "build_story", refuse)
    with caplog.at_level(logging.ERROR):
        assert main([str(PACK), str(out), "--force"]) == 1
    assert "Permission denied" in caplog.text
    assert "could not be overwritten" in caplog.text, "the failure is named as an overwrite"


def test_a_non_daisy_folder_fails_cleanly(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main([str(empty), str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()


def test_a_corrupt_table_of_contents_fails_cleanly(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    root.mkdir()
    (root / "ncc.html").write_text("", encoding="utf-8")
    assert main([str(root), str(tmp_path / "out")]) == 1


@requires_pack
def test_a_failure_no_handler_names_still_reaches_the_log(tmp_path: Path, monkeypatch, caplog) -> None:
    """A converter bug used to die in the caller's thread: the log frame stayed
    silent and the run never ended. It is logged, and the folder it left is named."""

    def broken(*args, **kwargs):
        raise TypeError("'int' object is not iterable")

    monkeypatch.setattr(cli, "build_story", broken)
    with caplog.at_level(logging.ERROR):
        assert main([str(PACK), str(tmp_path / "out")]) == 1
    assert "TypeError: 'int' object is not iterable" in caplog.text
    assert "unfinished story" in caplog.text


@requires_pack
def test_a_missing_cover_is_refused_before_the_audio_runs(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--cover", str(tmp_path / "nope.png")]) == 2
    assert not out.exists()


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_cover_that_will_not_decode_does_not_stop_the_conversion(tmp_path: Path, caplog) -> None:
    """The audio is the work; a picture that will not decode is not worth losing it."""
    broken = tmp_path / "cover.jpg"
    broken.write_bytes(b"not a jpeg")
    out = tmp_path / "out"
    with caplog.at_level(logging.ERROR):
        assert main([str(PACK), str(out), "--cover", str(broken)]) == 0

    pack = next(entry for entry in out.iterdir() if entry.is_dir())
    assert validate_story_dir(pack) == []
    assert len(list((pack / "audios").glob("c*.mp3"))) == EXPECTED_CHAPTERS
    assert (pack / images.TITLE_IMAGE).read_bytes() == images.placeholder_png(*images.screen("telmi")[0])
    assert "drawing without the cover" in caplog.text


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_cover_replaces_every_generated_image(tmp_path: Path, story: Path) -> None:
    cover = tmp_path / "cover.png"
    cover.write_bytes(images.placeholder_png(300, 200))
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--cover", str(cover), "--language", "fr"]) == 0

    covered = next(entry for entry in out.iterdir() if entry.is_dir())
    assert validate_story_dir(covered) == []
    for name in (images.TITLE_IMAGE, images.COVER_IMAGE):
        assert (covered / name).read_bytes() != (story / name).read_bytes()
    cards = [covered / "images" / f"m{index}.png" for index in range(EXPECTED_CHAPTERS)]
    assert all(card.read_bytes() != (story / "images" / card.name).read_bytes() for card in cards)
    # The number is the only thing separating two cards drawn from one picture.
    assert cards[0].read_bytes() != cards[1].read_bytes()


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_listing_needs_no_output_folder(tmp_path: Path) -> None:
    assert main(["--list", str(PACK)]) == 0
    assert list(tmp_path.iterdir()) == []


def test_an_output_folder_is_still_required_to_convert() -> None:
    with pytest.raises(SystemExit) as stop:
        main([str(PACK)])
    assert stop.value.code == 2


def test_a_crop_outside_the_three_bands_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stop:
        main([str(PACK), str(tmp_path / "out"), "--cover-crop", "middle"])
    assert stop.value.code == 2


def test_the_dragged_frame_wants_both_of_its_fractions(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stop:
        main([str(PACK), str(tmp_path / "out"), "--cover-focus", "0.2"])
    assert stop.value.code == 2


def test_a_command_line_repeats_only_what_the_run_changed(tmp_path: Path) -> None:
    """A run that changed nothing is the two paths: the converter's own defaults are
    not written out as flags that say nothing."""
    assert cli.command_line(tmp_path / "book.zip", tmp_path / "out") == [
        "daisy-convertor",
        str(tmp_path / "book.zip"),
        str(tmp_path / "out"),
    ]


def test_a_command_line_carries_everything_the_run_changed(tmp_path: Path) -> None:
    words = cli.command_line(
        tmp_path / "book.zip",
        tmp_path / "out",
        force=True,
        cover=tmp_path / "cover.jpg",
        drop="2,4-6",
        cut="sentence",
        fmt="lunii",
        crop="top",
        zoom=1.25,
        focus=(0.3, 0.7),
        negative=True,
        captions=True,
    )
    assert words[3:] == [
        "--force",
        "--cover",
        str(tmp_path / "cover.jpg"),
        "--cover-crop",
        "top",
        "--cover-zoom",
        "1.25",
        "--cover-focus",
        "0.3",
        "0.7",
        "--cut",
        "sentence",
        "--captions",
        "--drop",
        "2,4-6",
        "--card-negative",
        "--format",
        "lunii",
    ]


def test_the_capital_flag_overrides_the_saved_choice(tmp_path: Path, monkeypatch) -> None:
    def saved(**overridden):
        monkeypatch.setattr(settings, "load", lambda: dict(settings.DEFAULTS, **overridden))

    def typed(*words: str) -> argparse.Namespace:
        return cli._parse_args([str(tmp_path / "book.zip"), str(tmp_path / "out"), *words])

    saved(captions_upper=True)
    assert cli.captions_upper(typed()) is True, "the saved choice is used when nothing was typed"
    assert cli.captions_upper(typed("--no-captions-uppercase")) is False

    saved(captions_upper=False)
    assert cli.captions_upper(typed("--captions-uppercase")) is True


@pytest.mark.parametrize("card", ["flam", "lunii", "merlin"])
def test_a_run_sent_to_a_card_says_which_card(tmp_path: Path, card: str) -> None:
    words = cli.command_line(
        tmp_path / "book.zip",
        tmp_path / "out",
        fmt=cli.CARD_PACKS[card],
        install=tmp_path / card.upper(),
        install_on=card,
    )
    assert words[3:] == ["--format", cli.CARD_PACKS[card], f"--install-{card}", str(tmp_path / card.upper())]


def test_a_path_with_a_space_survives_the_command_line(tmp_path: Path) -> None:
    words = cli.command_line(tmp_path / "the book.zip", tmp_path / "the out")
    assert words[1:] == [f'"{tmp_path / "the book.zip"}"', f'"{tmp_path / "the out"}"']


def test_the_card_settings_join_the_command_as_their_own_flags(tmp_path: Path) -> None:
    words = cli.command_line(
        tmp_path / "book.zip",
        tmp_path / "out",
        announce=Announce(
            mode="title",
            show_word=False,
            autoplay=True,
            pause_after="never",
            contrast=1.4,
            engine="piper",
            voice="fr_FR-blaise_medium",
        ),
    )
    assert words[3:] == [
        "--announce",
        "title",
        "--autoplay",
        "--pause-after",
        "never",
        "--no-card-word",
        "--card-contrast",
        "1.4",
        "--tts",
        "piper",
        "--tts-voice",
        "fr_FR-blaise_medium",
    ]


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_each_cover_crop_draws_a_different_pack(tmp_path: Path) -> None:
    cover = tmp_path / "tall.png"
    # Detail across the whole height, so no two bands of it are the same picture.
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=300x900,format=rgb24", "-frames:v", "1", str(cover),
        ],
        check=True,
    )
    titles = {}
    for mode in images.CROP_MODES:
        out = tmp_path / mode
        assert main([str(PACK), str(out), "--cover", str(cover), "--cover-crop", mode]) == 0
        folder = next(entry for entry in out.iterdir() if entry.is_dir())
        titles[mode] = (folder / images.TITLE_IMAGE).read_bytes()
    assert len(set(titles.values())) == 3, "each band has to land somewhere else in the pack"


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_the_card_contrast_comes_from_the_flag_or_from_the_saved_slider(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    cover = tmp_path / "ramp.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=300x300,geq=lum='64+127*X/W':cb=128:cr=128",
            "-frames:v", "1", str(cover),
        ],
        check=True,
    )

    def card(name: str, *flag: str) -> bytes:
        out = tmp_path / name
        assert main([str(PACK), str(out), "--cover", str(cover), *flag]) == 0
        return (_story(out) / images.TITLE_IMAGE).read_bytes()

    flat = card("flat")
    deep = card("deep", "--card-contrast", "1.5")
    assert flat != deep, "the flag moves the cover's shades"

    settings.save({"card_contrast": 1.5})
    assert card("saved") == deep, "the slider's saved value reaches a run with no flag"
    assert card("overridden", "--card-contrast", "1") == flat, "the flag still outranks it"


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_the_card_luminosity_comes_from_the_flag_or_from_the_saved_slider(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    cover = tmp_path / "ramp.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=300x300,geq=lum='64+127*X/W':cb=128:cr=128",
            "-frames:v", "1", str(cover),
        ],
        check=True,
    )

    def card(name: str, *flag: str) -> bytes:
        out = tmp_path / name
        assert main([str(PACK), str(out), "--cover", str(cover), *flag]) == 0
        return (_story(out) / images.TITLE_IMAGE).read_bytes()

    flat = card("flat")
    lifted = card("lifted", "--card-luminosity", "1.4")
    assert flat != lifted, "the flag moves the whole cover up"

    settings.save({"card_luminosity": 1.4})
    assert card("saved") == lifted, "the slider's saved value reaches a run with no flag"
    assert card("overridden", "--card-luminosity", "1") == flat, "the flag still outranks it"


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_keeping_the_cover_leaves_the_framing_to_the_run(story: Path, tmp_path: Path) -> None:
    """Keeping the cover chooses which picture the cards are drawn from, not how it is
    fitted out: the picture a pack carries was drawn for that pack's own screen."""

    def run(name: str, *flag: str) -> Path:
        out = tmp_path / name
        assert main([str(story), str(out), *flag]) == 0
        return _story(out)

    kept = run("kept", "--cover-original", "--cover-crop", "top", "--cover-zoom", "1.5")
    framed = run("framed", "--cover-crop", "top", "--cover-zoom", "1.5")
    plain = run("plain", "--cover-original")

    assert (kept / images.TITLE_IMAGE).read_bytes() == (framed / images.TITLE_IMAGE).read_bytes(), (
        "the crop and the zoom reach the picture the pack carries as they reach any other"
    )
    assert (kept / images.TITLE_IMAGE).read_bytes() != (plain / images.TITLE_IMAGE).read_bytes(), (
        "keeping the cover does not keep the frame it was drawn for"
    )


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_the_shape_flag_moves_the_cover_against_the_card(tmp_path, monkeypatch) -> None:
    """A cover whose shades change across its width: a wider picture cuts different sides
    of it away, a narrower one leaves the band visible at the sides."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    cover = tmp_path / "ramp.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=300x300,geq=lum='64+127*X/W':cb=128:cr=128",
            "-frames:v", "1", str(cover),
        ],
        check=True,
    )

    def card(name: str, *flag: str) -> bytes:
        out = tmp_path / name
        assert main([str(PACK), str(out), "--cover", str(cover), *flag]) == 0
        return (_story(out) / images.TITLE_IMAGE).read_bytes()

    one = card("one")
    assert card("wide", "--cover-aspect", "1.5") != one, "the picture grows wider than the frame"
    assert card("narrow", "--cover-aspect", "0.5") != one, "the band fills the room left at the sides"
    assert card("past", "--cover-aspect", "9") == card("ceiling", "--cover-aspect", "2"), (
        "the drawing stops at the row's ceiling"
    )


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_keeping_the_cover_sound_copies_the_file_the_story_carries(story: Path, tmp_path: Path) -> None:
    out = tmp_path / "sound"
    assert main([str(story), str(out), "--cover-audio-original"]) == 0
    assert (_story(out) / "title.mp3").read_bytes() == (story / "title.mp3").read_bytes()


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_keeping_a_cover_the_pack_does_not_carry_says_so_and_goes_on(tmp_path: Path, caplog) -> None:
    """A pack written before this tool drew covers has nothing to keep, which is not a reason to write nothing."""
    out = tmp_path / "out"
    with caplog.at_level(logging.WARNING):
        assert main([str(PACK), str(out), "--cover-original"]) == 0

    pack = next(entry for entry in out.iterdir() if entry.is_dir())
    assert validate_story_dir(pack) == []
    assert (pack / images.TITLE_IMAGE).read_bytes() == images.placeholder_png(*images.screen("telmi")[0])
    assert "carries none of its own" in caplog.text


@requires_pack
def test_keeping_the_cover_refuses_the_run_that_asked_for_another(tmp_path: Path, caplog) -> None:
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\nnot a real png")
    for other in ("--cover", "--find-cover", "--cover-scenes"):
        flag = [str(cover)] if other == "--cover" else []
        with caplog.at_level(logging.ERROR):
            assert main([str(PACK), str(tmp_path / "out"), "--cover-original", other, *flag]) == 2
        assert "Ask for one of them" in caplog.text


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_preview_writes_one_playable_file_per_chapter(tmp_path: Path) -> None:
    listen = tmp_path / "listen"
    assert main(["--preview", str(listen), str(PACK)]) == 0
    files = sorted(p.name for p in listen.glob("*.mp3"))
    assert len(files) == EXPECTED_CHAPTERS
    assert files[0].startswith("01 ") and files[-1].startswith("06 ")
    assert float(probe(listen / files[0])["duration"]) > 60


@requires_pack
def test_dropping_chapters_leaves_a_valid_shorter_story(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--drop", "1,4-6"]) == 0
    story = next(entry for entry in out.iterdir() if entry.is_dir())
    assert validate_story_dir(story) == []
    assert len(list((story / "audios").glob("s*.mp3"))) == 2
    nodes = json.loads((story / "nodes.json").read_text(encoding="utf-8"))
    assert sorted(k for k in nodes["stages"] if k.startswith("s")) == ["s0", "s1"]
    notes = json.loads((story / "notes.json").read_text(encoding="utf-8"))
    assert [notes[f"m{k}"]["notes"] for k in (0, 1)] == ["二", "三"]


@requires_pack
def test_a_chapter_selection_that_does_not_fit_is_refused_early(tmp_path: Path) -> None:
    out = tmp_path / "out"
    for spec in ("7", "1-6", "two"):
        assert main([str(PACK), str(out), "--drop", spec]) == 2, spec
    assert not out.exists()


MINIMAL_PACK = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><meta name="dc:title" content="No Front Matter"/></head>
  <body><h1 id="c1"><a href="a.smil#c1">One</a></h1></body>
</html>
"""


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_pack_without_front_matter_gets_a_silent_title(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    root.mkdir()
    (root / "ncc.html").write_text(MINIMAL_PACK, encoding="utf-8")
    (root / "a.smil").write_text('<smil><body><audio src="one.mp3"/></body></smil>', encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440", "-t", "2",
         "-c:a", "libmp3lame", str(root / "one.mp3")],
        check=True,
    )
    out = tmp_path / "out"
    assert main([str(root), str(out)]) == 0
    story = next(entry for entry in out.iterdir() if entry.is_dir())
    assert float(probe(story / "title.mp3")["duration"]) == pytest.approx(1.0, abs=0.2)
    assert float(probe(story / "audios" / "s0.mp3")["duration"]) == pytest.approx(2.0, abs=0.2)


def _greys(png: Path) -> set[int]:
    """The grey levels one picture holds."""
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png),
         "-vf", "format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return set(raw)


@requires_pack
def test_the_lunii_format_writes_an_archive_lunii_imports(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--format", "lunii"]) == 0
    story = next(entry for entry in out.iterdir() if entry.is_dir())
    archive = out / f"{story.name}-lunii.zip"
    assert archive.is_file(), f"no Lunii archive beside {story}"
    assert validate_studio_zip(archive) == []


@requires_pack
def test_the_lunii_format_draws_every_picture_in_four_greys(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--format", "lunii"]) == 0
    story = next(entry for entry in out.iterdir() if entry.is_dir())

    with zipfile.ZipFile(out / f"{story.name}-lunii.zip") as packed:
        pictures = [name for name in packed.namelist() if name.endswith(".png")]
        assert pictures, "a Lunii story carries its cards"
        for name in pictures:
            picture = tmp_path / "assets" / name
            picture.parent.mkdir(parents=True, exist_ok=True)
            picture.write_bytes(packed.read(name))
            levels = _greys(picture)
            assert len(levels) <= 4, f"{name} holds {sorted(levels)}"
            assert max(levels) == 255, f"{name} is not drawn light on dark"

    assert (story / "title.png").read_bytes() != (tmp_path / "assets" / "thumbnail.png").read_bytes(), (
        "the story folder keeps its colour pictures"
    )


@requires_pack
def test_the_negative_lunii_cards_leave_the_colour_ones_alone(tmp_path, monkeypatch) -> None:
    """The negative answers the Lunii screen behind its plastic window. The Telmi
    folder the same run writes keeps its own colours, and its own card numbers."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    colour: dict[str, bytes] = {}
    grey: dict[str, bytes] = {}
    for flag in ([], ["--card-negative"]):
        out = tmp_path / f"out-{'negative' if flag else 'plain'}"
        assert main([str(PACK), str(out), "--format", "lunii", *flag]) == 0
        story = _story(out)
        key = "negative" if flag else "plain"
        colour[key] = (story / "title.png").read_bytes()
        with zipfile.ZipFile(out / f"{story.name}-lunii.zip") as packed:
            grey[key] = packed.read("thumbnail.png")

    assert colour["plain"] == colour["negative"], "the colour cards do not turn inside out"
    assert grey["plain"] != grey["negative"], "the Lunii's own pictures do"


def _png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def _average(png: Path) -> tuple[int, int, int]:
    """The colour a whole picture averages to: one pixel, averaged by the resize."""
    return Image.open(png).convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))


def _colour_distance(one: tuple[int, int, int], other: tuple[int, int, int]) -> int:
    return sum(abs(a - b) for a, b in zip(one, other))


def _story(out: Path) -> Path:
    """The story folder a run wrote, whichever way round the folder listing came."""
    return next(entry for entry in out.iterdir() if entry.is_dir() and not entry.name.endswith("-merlin"))


def _card(out: Path) -> Path:
    """The Merlin card folder, which a `--format merlin` run leaves beside the story."""
    return next(entry for entry in out.iterdir() if entry.is_dir() and entry.name.endswith("-merlin"))


@requires_pack
def test_each_format_draws_at_its_own_screen(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for player in CARD_FORMATS:
        out = tmp_path / f"out-{player}"
        assert main([str(PACK), str(out), "--format", player]) == 0
        story = _story(out)
        scene, cover_size = images.screen(player)
        assert _png_size(story / "title.png") == scene, player
        assert _png_size(story / "cover.png") == cover_size, player
        assert _png_size(next((story / "images").glob("m*.png"))) == scene, player


@requires_pack
def test_no_lunii_archive_is_written_unless_asked(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    assert main([str(PACK), str(out)]) == 0
    assert not list(out.glob("*-lunii.zip"))


# The name each format writes its archive under, as manual.md's table says. The two
# `.pk` carry their tag before the `.plain.pk` tail their card reads.
ARCHIVE_SUFFIX = {
    "telmi": "-telmi.zip",
    "lunii": "-lunii.zip",
    "lunii-pk": ".lunii.",
    "flam": "-flam.zip",
    "flam-pk": ".flam.",
    "merlin": "-merlin.zip",
    "mp3": "-mp3.zip",
    "daisy2": "-daisy2.zip",
    "daisy3": "-daisy3.zip",
}


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_each_archive_is_named_after_the_format_it_holds(tmp_path, monkeypatch) -> None:
    """A download folder holding a book in every format has to say which is which."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for fmt, tag in ARCHIVE_SUFFIX.items():
        out = tmp_path / f"out-{fmt}"
        assert main([str(PACK), str(out), "--format", fmt]) == 0
        packed = sorted(entry.name for entry in out.iterdir() if entry.suffix in (".zip", ".pk"))
        assert len(packed) == 1, f"{fmt}: {packed}"
        assert tag in packed[0], f"{fmt} wrote {packed[0]}"
        assert packed[0].endswith(".plain.pk" if fmt.endswith("-pk") else ".zip"), f"{fmt} wrote {packed[0]}"


FLAM_SERIAL = "0123456789abcd"


def _flam(tmp_path: Path) -> Path:
    """A mounted Flam: its `.mdf`, its story folder, its story list and its cache."""
    root = tmp_path / "FLAM"
    (root / "str").mkdir(parents=True)
    (root / "etc" / "library").mkdir(parents=True)
    (root / "usr" / "0").mkdir(parents=True)
    field = bytearray(126)
    field[0:2] = b"\x01\x00"
    field[2 : flam_device.MDF_SERIAL_OFFSET] = b"main: 2.4.2-1199".ljust(48, b"\x00")
    field[0x32 : 0x32 + 24] = FLAM_SERIAL.encode("ascii").ljust(24, b"\x00")
    field[0x4E : 0x4E + 16] = bytes(range(16))
    field[0x5E : 0x5E + 16] = bytes(range(16, 32))
    (root / ".mdf").write_bytes(bytes(field))
    (root / "usr" / "0" / "library.cache").write_bytes(b"the firmware's cache")
    return root


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_install_flam_writes_the_story_onto_the_card(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    card = _flam(tmp_path)
    assert main([str(PACK), str(out), "--format", "flam-pk", "--install-flam", str(card)]) == 0

    assert [entry.name for entry in out.iterdir() if entry.suffix == ".pk"]
    stories = list((card / "str").iterdir())
    assert len(stories) == 1, stories
    assert flam_device.is_uuid(stories[0].name)
    made = {p.relative_to(stories[0]).as_posix() for p in stories[0].rglob("*") if p.is_file()}
    assert {"info", "key", "main.lsf", "script/nodes.lsf", "version"} <= made
    assert any(name.startswith("img/") and name.endswith(".lif") for name in made)
    assert any(name.startswith("sounds/") and name.endswith(".mp3map") for name in made)
    assert "uuid.bin" not in made
    assert (card / "etc" / "library" / "list").read_text() == f"{stories[0].name}\n"
    assert not (card / "usr" / "0" / "library.cache").exists()


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_install_flam_needs_the_flam_pk_format(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    card = _flam(tmp_path)
    assert main([str(PACK), str(tmp_path / "out"), "--install-flam", str(card)]) == 2
    assert "flam-pk" in caplog.text
    assert not list((card / "str").iterdir())


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_backup_flam_copies_the_story_off_the_card_without_its_key(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    card = _flam(tmp_path)
    assert main([str(PACK), str(tmp_path / "out"), "--format", "flam-pk", "--install-flam", str(card)]) == 0
    story = next(iter((card / "str").iterdir()))
    dest = tmp_path / "backup"

    assert main(["--backup-flam", str(card), str(dest)]) == 0

    digest = bytes.fromhex(story.name.replace("-", ""))
    packs = [entry for entry in dest.iterdir() if entry.suffix == ".pk"]
    assert len(packs) == 1, packs
    assert packs[0].name == f"story.flam.{digest[:4].hex().upper()}.plain.pk"
    with zipfile.ZipFile(packs[0]) as archive:
        names = archive.namelist()
        assert "key" not in names
        assert digest == archive.read("uuid.bin")
        assert archive.read("info.plain").split(b"\n", 1)[0]
        assert b"return {" in archive.read("script/nodes.lua")
    assert "1 of 1 story pack(s) written" in caplog.text


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_dump_flam_writes_the_story_as_the_card_holds_it(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    card = _flam(tmp_path)
    assert main([str(PACK), str(tmp_path / "out"), "--format", "flam-pk", "--install-flam", str(card)]) == 0
    story = next(iter((card / "str").iterdir()))
    dest = tmp_path / "dumps"

    assert main(["--dump-flam", str(card), str(dest)]) == 0

    digest = bytes.fromhex(story.name.replace("-", ""))
    dumps = [entry for entry in dest.iterdir() if entry.suffix == ".zip"]
    assert len(dumps) == 1, dumps
    assert dumps[0].name == f"story.flam.{digest[:4].hex().upper()}.store.zip"
    with zipfile.ZipFile(dumps[0]) as archive:
        names = archive.namelist()
        assert "key" not in names
        assert digest == archive.read("uuid.bin")
        assert b"return {" in archive.read("script/nodes.lua")
    assert "1 of 1 story dump(s) written" in caplog.text


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_story_pack_converted_for_the_flam_keeps_its_inventory(tmp_path, story, monkeypatch, caplog) -> None:
    """A story pack that carries an inventory, run through the command line for a Flam card."""
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    source = tmp_path / "source"
    shutil.copytree(story, source)
    nodes = json.loads((source / "nodes.json").read_text(encoding="utf-8"))
    parts = [key for key, stage in nodes["stages"].items() if re.fullmatch(r"s\d+", key) and stage.get("audio")]
    (source / "images" / "item.png").write_bytes(images.placeholder_png(128, 128))
    nodes["inventory"] = [{"name": "Clé dorée", "initialNumber": 0, "maxNumber": 3, "display": 1, "image": "item.png"}]
    nodes["stages"][parts[0]]["items"] = [{"type": 1, "item": 0, "number": 2}]
    nodes["stages"][parts[1]]["inventoryReset"] = True
    (source / "nodes.json").write_text(json.dumps(nodes, ensure_ascii=False), encoding="utf-8")

    out = tmp_path / "out"
    assert main([str(source), str(out), "--format", "flam-pk"]) == 0

    pack = next(out.glob("*.plain.pk"))
    with zipfile.ZipFile(pack) as archive:
        icons = [name for name in archive.namelist() if name.startswith("img/") and name.endswith("_inv.lif")]
        body = archive.read("script/nodes.lua").decode("utf-8")
    assert len(icons) == 1, icons
    assert 'name = "Clé dorée"' in body
    assert "init = 0" in body and "max = 3" in body

    with open_pack(pack) as found:
        book = extract(found, "chapter")
    assert [(item.name, item.initial_number, item.max_number, item.display) for item in book.inventory] == [
        ("Clé dorée", 0, 3, 1)
    ]
    assert book.inventory[0].image.name == icons[0][len("img/") :]
    given = [chapter for chapter in book.chapters if chapter.items]
    assert len(given) == 1, [c.title for c in given]
    assert given[0].items == (ItemOp(type=1, item=0, number=2),)
    assert sum(1 for chapter in book.chapters if chapter.inventory_reset) == 1
    assert "keeping the story's 1 inventory item(s)" in caplog.text


GROUND_COLOURS = [(220, 30, 30), (30, 200, 60), (40, 70, 220), (235, 215, 40), (215, 45, 200), (35, 200, 210)]


def _own_pictures(source: Path) -> list[str]:
    """Give each part of a story folder a picture of its own, one colour each."""
    nodes = json.loads((source / "nodes.json").read_text(encoding="utf-8"))
    parts = [key for key, stage in nodes["stages"].items() if re.fullmatch(r"s\d+", key) and stage.get("audio")]
    for index, key in enumerate(parts):
        Image.new("RGB", images.screen("telmi")[0], GROUND_COLOURS[index % len(GROUND_COLOURS)]).save(
            source / "images" / f"{key}.png"
        )
        nodes["stages"][key]["image"] = f"{key}.png"
    (source / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")
    return parts


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_flam_pack_converted_again_keeps_the_picture_of_each_part(tmp_path, story, monkeypatch, caplog) -> None:
    """Converting a pack this tool wrote a second time: each part keeps its own picture."""
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    source = tmp_path / "source"
    shutil.copytree(story, source)
    parts = _own_pictures(source)

    flam = tmp_path / "flam"
    assert main([str(source), str(flam), "--format", "flam-pk"]) == 0
    pack = next(flam.glob("*.plain.pk"))

    again = tmp_path / "again"
    assert main([str(pack), str(again), "--format", "telmi"]) == 0

    rebuilt = _story(again)
    grounds = [_average(rebuilt / "images" / f"s{k}.png") for k in range(len(parts))]
    assert len(set(grounds)) == len(parts), grounds
    assert f"{len(parts)} of them over the story's own picture" in caplog.text


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_flam_pack_counts_its_parts_not_the_cards_announcing_them(tmp_path, story, monkeypatch) -> None:
    """The Flam's gauge and chapter menu hold the story's parts, not twice as many entries."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    source = tmp_path / "source"
    shutil.copytree(story, source)
    nodes = json.loads((source / "nodes.json").read_text(encoding="utf-8"))
    cards = sorted(key for key in nodes["stages"] if re.fullmatch(r"m\d+", key))
    for key in cards:
        nodes["stages"][key]["audio"] = f"s{key[1:]}.mp3"
    (source / "nodes.json").write_text(json.dumps(nodes, ensure_ascii=False), encoding="utf-8")

    out = tmp_path / "flam"
    assert main([str(source), str(out), "--format", "flam-pk"]) == 0
    pack = next(out.glob("*.plain.pk"))
    with zipfile.ZipFile(pack) as archive:
        graph = lua_table.parse(archive.read("script/nodes.lua").decode("utf-8"))

    parts = sorted(key for key in graph["stages"] if re.fullmatch(r"s\d+", key))
    assert [graph["stages"][key].get("role") for key in cards] == ["title"] * len(cards)
    assert all("role" not in graph["stages"][key] for key in parts)
    spoken = [key for key in parts if graph["stages"][key].get("audio")]
    assert graph["totalChapters"] == len(spoken), graph["totalChapters"]


def test_flam_mounts_names_each_disk_and_says_which_is_a_flam(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    card = _flam(tmp_path)
    other = tmp_path / "OTHER"
    other.mkdir()
    monkeypatch.setattr(flam_device, "mount_roots", lambda: [card, other])
    assert main(["--flam-mounts"]) == 0
    assert f"{card}: a Flam's .mdf at its root" in caplog.text
    assert f"{other}: no .mdf at its root" in caplog.text
    assert "1 Flam mounted" in caplog.text


def test_flam_mounts_exits_1_when_no_disk_carries_the_keys(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    other = tmp_path / "OTHER"
    other.mkdir()
    monkeypatch.setattr(flam_device, "mount_roots", lambda: [other])
    assert main(["--flam-mounts"]) == 1
    assert "0 Flam mounted" in caplog.text


def test_flam_mounts_says_so_when_no_disk_is_mounted(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(flam_device, "mount_roots", lambda: [])
    assert main(["--flam-mounts"]) == 1
    assert "no disk is mounted" in caplog.text


def test_a_command_naming_two_cards_is_refused(tmp_path, caplog) -> None:
    with pytest.raises(SystemExit) as stop:
        main([str(PACK), str(tmp_path / "out"), "--install-flam", str(tmp_path / "FLAM"),
              "--install-lunii", str(tmp_path / "LUNII")])
    assert stop.value.code == 2


LUNII_KEY = bytes.fromhex("9e3779b9c2b2ae3549f2f0b8c1c2d3e4")


def _lunii(tmp_path: Path) -> Path:
    """A mounted Lunii: its `.md`, its story folder and its story list."""
    root = tmp_path / "LUNII"
    (root / ".content").mkdir(parents=True)
    md = bytearray(512)
    md[0:2] = (1).to_bytes(2, "little")
    md[6:8] = (1).to_bytes(2, "little")
    md[0x0A:0x12] = bytes(range(1, 9))
    md[0x12:0x14] = (0x0C45).to_bytes(2, "little")
    md[0x14:0x16] = (0x6820).to_bytes(2, "little")
    swapped = LUNII_KEY[8:16] + LUNII_KEY[0:8] + bytes(240)
    md[0x100:0x200] = tea.encrypt(swapped, lunii_device.GENERIC_KEY)
    (root / ".md").write_bytes(bytes(md))
    (root / ".pi").write_bytes(b"")
    return root


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_install_lunii_writes_the_story_ciphered_onto_the_card(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    card = _lunii(tmp_path)
    assert main([str(PACK), str(out), "--format", "lunii-pk", "--install-lunii", str(card)]) == 0

    assert [entry.name for entry in out.iterdir() if entry.suffix == ".pk"]
    stories = list((card / ".content").iterdir())
    assert len(stories) == 1, stories
    assert re.fullmatch(r"[0-9A-F]{8}", stories[0].name)
    made = {p.relative_to(stories[0]).as_posix() for p in stories[0].rglob("*") if p.is_file()}
    assert {"li", "ni", "ri", "si", "bt"} <= made
    assert any(name.startswith("rf/000/") for name in made)
    assert any(name.startswith("sf/000/") for name in made)
    assert not any(name in ("uuid.bin", "_metadata.json", "_thumbnail.png") for name in made)
    listed = (card / ".pi").read_bytes()
    assert len(listed) == 16
    assert listed.hex()[24:].upper() == stories[0].name
    assert not list((card / ".content").glob(".partiel-*"))


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_install_lunii_needs_the_lunii_pk_format(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    card = _lunii(tmp_path)
    assert main([str(PACK), str(tmp_path / "out"), "--install-lunii", str(card)]) == 2
    assert "lunii-pk" in caplog.text
    assert not list((card / ".content").iterdir())


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_backup_lunii_copies_the_story_off_the_card_without_its_bt(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    card = _lunii(tmp_path)
    assert main([str(PACK), str(tmp_path / "out"), "--format", "lunii-pk", "--install-lunii", str(card)]) == 0
    story = next(iter((card / ".content").iterdir()))
    dest = tmp_path / "backup"

    assert main(["--backup-lunii", str(card), str(dest)]) == 0

    packs = [entry for entry in dest.iterdir() if entry.suffix == ".pk"]
    assert len(packs) == 1, packs
    assert packs[0].name == f"story.lunii.{story.name}.plain.pk"
    with zipfile.ZipFile(packs[0]) as archive:
        names = archive.namelist()
        assert "bt" not in names
        assert {"li.plain", "ni", "ri.plain", "si.plain", "uuid.bin"} <= set(names)
        assert archive.read("uuid.bin").hex()[24:].upper() == story.name
        # A deciphered table reads as the records it was: a head still ciphered is noise.
        for table in ("ri.plain", "si.plain"):
            assert re.fullmatch(rb"(?:000\\[0-9A-F]{8})+", archive.read(table)), table
    assert LUNII_KEY.hex().encode() not in packs[0].read_bytes()
    assert "1 of 1 story pack(s) written" in caplog.text


def test_lunii_mounts_names_each_disk_and_says_which_is_a_lunii(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    card = _lunii(tmp_path)
    other = tmp_path / "OTHER"
    other.mkdir()
    monkeypatch.setattr(lunii_device, "mount_roots", lambda: [card, other])
    assert main(["--lunii-mounts"]) == 0
    assert f"{card}: a Lunii's .md and story list at its root" in caplog.text
    assert f"{other}: no .md and story list at its root" in caplog.text
    assert "1 Lunii mounted" in caplog.text


def test_lunii_mounts_exits_1_when_no_disk_carries_the_keys(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    other = tmp_path / "OTHER"
    other.mkdir()
    monkeypatch.setattr(lunii_device, "mount_roots", lambda: [other])
    assert main(["--lunii-mounts"]) == 1
    assert "0 Lunii mounted" in caplog.text


def test_lunii_mounts_says_so_when_no_disk_is_mounted(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(lunii_device, "mount_roots", lambda: [])
    assert main(["--lunii-mounts"]) == 1
    assert "no disk is mounted" in caplog.text


CHAPTER_TITLES = ["一", "二", "三", "四", "五", "六"]


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_the_merlin_format_writes_a_card_of_flat_named_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--format", "merlin"]) == 0
    story, card = _story(out), _card(out)

    items = merlin.read_playlist(card / merlin.PLAYLIST)
    root = next(item for item in items if item.kind == merlin.KIND_ROOT)
    book = next(item for item in items if item.kind == merlin.KIND_FOLDER)
    assert book.parent == root.id, "the story hangs off the card's root"
    assert book.children == EXPECTED_CHAPTERS
    parts = [item for item in items if item.kind == merlin.KIND_AUDIO]
    assert [item.parent for item in parts] == [book.id] * EXPECTED_CHAPTERS
    assert [item.order for item in parts] == list(range(EXPECTED_CHAPTERS))
    assert [item.title for item in parts] == CHAPTER_TITLES, "the title lives in the record"
    assert all(item.name.isascii() for item in items), "and never in the file name"

    for item in parts:
        assert (card / f"{item.name}.mp3").is_file(), item.name
        assert (card / f"{item.name}.jpg").is_file(), item.name
    assert (card / f"{book.name}.jpg").is_file(), "the menu's own picture"
    assert (card / "IMPORT.txt").is_file()
    assert (out / f"{card.name}.zip").is_file()
    assert (story / "title.png").is_file(), "the Telmi story the card was cut from is kept"


@requires_pack
@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe not installed")
def test_merlin_audio_is_the_cards_spec_and_starts_with_its_spoken_title(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--format", "merlin"]) == 0
    story, card = _story(out), _card(out)
    parts = [item for item in merlin.read_playlist(card / merlin.PLAYLIST) if item.kind == merlin.KIND_AUDIO]
    assert len(parts) == EXPECTED_CHAPTERS

    for index, item in enumerate(parts):
        sound = card / f"{item.name}.mp3"
        info = probe(sound)
        assert info["codec_name"] == "mp3", item.name
        assert float(info["sample_rate"]) == merlin.SAMPLE_RATE, item.name
        assert info["channels"] == str(merlin.CHANNELS), item.name
        assert float(info["bit_rate"]) == 128_000, item.name
        with sound.open("rb") as handle:
            assert handle.read(3) != b"ID3", "the card reads its own tags, not ffmpeg's"
        # The Merlin has no screen and reads no record aloud, so the only way a
        # chapter's name is heard is glued onto the front of its audio.
        spoken = float(probe(story / "audios" / f"c{index}.mp3")["duration"])
        scene = float(probe(story / "audios" / f"s{index}.mp3")["duration"])
        assert float(info["duration"]) == pytest.approx(scene + spoken, abs=0.5), item.name

    for picture in card.glob("*.jpg"):
        raw = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(picture)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert raw == f"{merlin.PICTURE},{merlin.PICTURE}", picture.name


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_merlin_merge_keeps_the_cards_own_records_and_joins_our_story_to_them(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    factory = [
        merlin.Item(id=1, parent=0, order=0, kind=merlin.KIND_ROOT, title="Root", children=1),
        merlin.Item(id=2, parent=1, order=0, kind=merlin.KIND_FOLDER, name="a" * 36, title="Contes", children=1),
        merlin.Item(id=3, parent=2, order=0, kind=merlin.KIND_AUDIO, name="b" * 36, title="Le loup"),
    ]
    card_of_the_device = tmp_path / merlin.PLAYLIST
    merlin.write_playlist(card_of_the_device, factory)

    out = tmp_path / "out"
    assert main([str(PACK), str(out), "--format", "merlin", "--merlin-merge", str(card_of_the_device)]) == 0
    card = _card(out)

    items = merlin.read_playlist(card / merlin.PLAYLIST)
    assert [(item.id, item.kind, item.title) for item in items[:3]] == [
        (1, merlin.KIND_ROOT, "Root"),
        (2, merlin.KIND_FOLDER, "Contes"),
        (3, merlin.KIND_AUDIO, "Le loup"),
    ], "the card's own tree is written back as it was read"
    assert all(item.id > 3 for item in items[3:]), "our ids start after the card's highest"
    assert [item.order for item in items if item.parent == 1] == [0, 1], "our story joins the card's menus"
    assert not (card / ("b" * 36 + ".mp3")).exists(), "the card already holds its own files"


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_install_merlin_writes_the_story_onto_the_card(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "out"
    card = tmp_path / "MERLIN"
    card.mkdir()
    held = "b" * 36
    factory = merlin.Playlist()
    book = factory.folder(factory.add(0, merlin.KIND_ROOT, "Root").id, "Contes")
    factory.audio(book.id, "Le loup", held)
    factory.write(card / merlin.PLAYLIST)
    (card / f"{held}.mp3").write_bytes(b"the card already holds this")
    (card / "sleep.cfg").write_bytes(b"the device made this")

    assert main([str(PACK), str(out), "--format", "merlin", "--install-merlin", str(card)]) == 0

    items = merlin.read_playlist(card / merlin.PLAYLIST)
    assert [(item.id, item.kind, item.title) for item in items[:3]] == [
        (1, merlin.KIND_ROOT, "Root"),
        (2, merlin.KIND_FOLDER, "Contes"),
        (3, merlin.KIND_AUDIO, "Le loup"),
    ], "the card's own tree is written back as it was read"
    assert items[0].children == 2, "and our story joins the card's own menu"
    ours = [item for item in items if item.kind == merlin.KIND_AUDIO and item.name != held]
    assert len(ours) == EXPECTED_CHAPTERS
    for item in ours:
        assert (card / f"{item.name}.mp3").is_file(), item.name
        assert (card / f"{item.name}.jpg").is_file(), item.name
    assert (card / f"{held}.mp3").read_bytes() == b"the card already holds this"
    assert (card / "sleep.cfg").read_bytes() == b"the device made this"
    assert not (card / merlin.IMPORT_FILE).exists(), "the note for a copy by hand stays off the card"
    assert not list(card.glob(f"{merlin.PLAYLIST}.*")), "and the menu is replaced in place"
    assert list(out.glob("*.zip"))


@requires_pack
def test_force_reuses_an_existing_output_folder(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main([str(PACK), str(out)]) == 0
    assert main([str(PACK), str(out), "--force"]) == 0
    story_folder = next(entry for entry in out.iterdir() if entry.is_dir())
    audios = story_folder / "audios"
    assert len(list(audios.glob("s*.mp3"))) == EXPECTED_CHAPTERS
    assert len(list(audios.glob("c*.mp3"))) == EXPECTED_CHAPTERS


requires_espeak = pytest.mark.skipif(
    shutil.which("espeak-ng") is None and shutil.which("espeak") is None,
    reason="no espeak-ng on this machine",
)

TEXT_ONLY = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><meta name="dc:title" content="Le loup et l agneau"/><meta name="dc:language" content="fr"/></head>
  <body>
    <h1 id="c1"><a href="a.smil#t1">Premiere partie</a></h1>
    <h1 id="c2"><a href="b.smil#t3">Seconde partie</a></h1>
  </body>
</html>
"""

TEXT_WORDS = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body>
  <p id="s1">Le loup sortit de la foret pour chercher de quoi manger.</p>
  <p id="s2">Il descendit vers la riviere ou l eau etait claire.</p>
  <p id="s3">Un agneau buvait, et ne le vit pas venir.</p>
</body></html>
"""


def text_only_smil(*anchors: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<smil><body><seq>\n'
        + "\n".join(f'<par><text src="words.html#{anchor}"/></par>' for anchor in anchors)
        + "\n</seq></body></smil>\n"
    )


@requires_espeak
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_pack_with_no_audio_at_is_spoken_from_its_text(tmp_path: Path) -> None:
    """A text-only DAISY pack has an outline and words, and nothing to hear."""
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "ncc.html").write_text(TEXT_ONLY, encoding="utf-8")
    (pack / "words.html").write_text(TEXT_WORDS, encoding="utf-8")
    (pack / "a.smil").write_text(text_only_smil("s1", "s2"), encoding="utf-8")
    (pack / "b.smil").write_text(text_only_smil("s3"), encoding="utf-8")

    out = tmp_path / "out"
    assert main([str(pack), str(out), "--tts", "espeak"]) == 0
    story = _story(out)

    scenes = sorted((story / "audios").glob("s*.mp3"))
    assert len(scenes) == 2
    for scene in scenes:
        assert audio.probe(scene) == ("mp3", 44100, "mono")
        assert audio.duration(scene) > 1.0
    # A story with no recorded title says its own name rather than play a second of silence.
    assert audio.duration(story / "title.mp3") > 1.0
    assert validate_story_dir(story) == []


EPUB_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uid" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Le loup et l agneau</dc:title>
    <dc:language>fr</dc:language>
  </metadata>
  <manifest>
    <item id="ncx" href="navigation.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="b" href="book.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="b"/></spine>
</package>
"""

EPUB_NCX = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <docTitle><text>Le loup et l agneau</text></docTitle>
  <navMap>
    <navPoint class="h1" id="t1" playOrder="1">
      <navLabel><text>Premiere partie</text></navLabel>
      <content src="book.xhtml#c1"/>
    </navPoint>
    <navPoint class="h1" id="t2" playOrder="2">
      <navLabel><text>Seconde partie</text></navLabel>
      <content src="book.xhtml#c2"/>
    </navPoint>
  </navMap>
</ncx>
"""

EPUB_XHTML = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body>
  <h1 id="c1">Premiere partie</h1>
  <p>Le loup sortit de la foret pour chercher de quoi manger.
     Il descendit vers la riviere ou l eau etait claire.</p>
  <h1 id="c2">Seconde partie</h1>
  <p>Un agneau buvait, et ne le vit pas venir.</p>
</body></html>
"""


@requires_espeak
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_an_epub_is_spoken_from_its_pages(tmp_path: Path) -> None:
    """An EPUB has an outline and pages, and no audio to fall back on."""
    archive = tmp_path / "book.epub"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("OEBPS/package.opf", EPUB_OPF)
        zf.writestr("OEBPS/navigation.ncx", EPUB_NCX)
        zf.writestr("OEBPS/book.xhtml", EPUB_XHTML)

    out = tmp_path / "out"
    assert main([str(archive), str(out), "--tts", "espeak"]) == 0
    story = _story(out)

    scenes = sorted((story / "audios").glob("s*.mp3"))
    assert len(scenes) == 2
    for scene in scenes:
        assert audio.probe(scene) == ("mp3", 44100, "mono")
        assert audio.duration(scene) > 1.0
    assert validate_story_dir(story) == []


@requires_pack
def test_a_story_folder_reads_back_into_the_parts_it_plays(story: Path) -> None:
    with open_pack(story) as pack:
        assert isinstance(pack, StoryPack)
        assert pack.layout == "telmi"
        book = extract(pack)

    assert [chapter.title for chapter in book.chapters] == CHAPTER_TITLES
    assert [chapter.segments[0].src for chapter in book.chapters] == sorted((story / "audios").glob("s*.mp3"))
    assert book.front_matter[0].src == story / "title.mp3"


@requires_pack
def test_a_story_read_back_in_keeps_the_id_its_player_knows(story: Path) -> None:
    metadata = json.loads((story / "metadata.json").read_text(encoding="utf-8"))
    with open_pack(story) as pack:
        assert extract(pack).identifier == metadata["uuid"]


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_story_converted_again_lands_in_the_folder_its_player_knows(story: Path, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    out = tmp_path / "again"
    assert main([str(story), str(out)]) == 0
    again = _story(out)

    assert again.name == story.name, "re-converting a story does not make a second story"
    assert validate_story_dir(again) == []


# One flat colour per part, far from every other one, so the nearest colour a card's
# average has is the colour its own picture was made of.
SCENES = ((235, 30, 30), (30, 235, 30), (30, 30, 235), (235, 235, 30), (235, 30, 235), (30, 235, 235))


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_story_keeping_its_own_pictures_draws_each_card_over_its_part_s(story: Path, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    source = tmp_path / "pack"
    shutil.copytree(story, source)
    nodes = json.loads((source / "nodes.json").read_text(encoding="utf-8"))
    for index in range(EXPECTED_CHAPTERS):
        Image.new("RGB", images.IMAGE_SIZE, SCENES[index]).save(source / "images" / f"scene{index}.png")
        nodes["stages"][f"m{index}"]["image"] = f"scene{index}.png"
    (source / "nodes.json").write_text(json.dumps(nodes), encoding="utf-8")

    out = tmp_path / "again"
    assert main([str(source), str(out)]) == 0
    again = _story(out)

    for index in range(EXPECTED_CHAPTERS):
        card = _average(again / "images" / f"m{index}.png")
        own = _colour_distance(card, SCENES[index])
        others = [_colour_distance(card, colour) for colour in SCENES if colour != SCENES[index]]
        assert own < min(others), f"card {index} was not drawn over its own picture"
    assert validate_story_dir(again) == []


# A cover colour nothing else in the run draws, and nothing the placeholder would average to.
SHIPPED = (30, 200, 200)


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_pack_shipping_a_cover_uses_it_without_asking_anyone(tmp_path, monkeypatch) -> None:
    """Some DAISY packs ship the print book's cover among their own files."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))

    def asked(*_args, **_kwargs):
        raise AssertionError("the pack carries the cover, so no service is asked")

    monkeypatch.setattr(covers, "find", asked)

    pack = tmp_path / "shipped.zip"
    shutil.copyfile(PACK, pack)
    picture = io.BytesIO()
    Image.new("RGB", (600, 800), SHIPPED).save(picture, "PNG")
    with zipfile.ZipFile(pack, "a") as archive:
        archive.writestr("gon-ruby-mp3/cover.png", picture.getvalue())

    out = tmp_path / "out"
    assert main([str(pack), str(out)]) == 0
    made = _story(out)

    drawn = _average(made / "cover.png")
    assert _colour_distance(drawn, SHIPPED) < _colour_distance(drawn, images.BACKGROUND)
    assert validate_story_dir(made) == []


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_lunii_archive_converts_into_a_telmi_story(tmp_path, monkeypatch) -> None:
    """The two story layouts are one story: a Lunii archive reads back and writes out as Telmi's."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    lunii = tmp_path / "lunii"
    assert main([str(PACK), str(lunii), "--format", "lunii"]) == 0
    archive = next(lunii.glob("*-lunii.zip"))

    out = tmp_path / "telmi"
    assert main([str(archive), str(out)]) == 0
    story = _story(out)

    assert validate_story_dir(story) == []
    with open_pack(story) as pack:
        assert [chapter.title for chapter in extract(pack).chapters] == CHAPTER_TITLES


@requires_pack
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_story_says_which_player_it_was_drawn_for(story: Path, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    with open_pack(story) as pack:
        assert story_reader.player_of(pack) == "telmi"

    for player in ("lunii", "flam"):
        out = tmp_path / f"out-{player}"
        assert main([str(PACK), str(out), "--format", player]) == 0
        archive = next(out.glob(f"*-{player}.zip"))
        with open_pack(archive) as pack:
            assert story_reader.player_of(pack) == player
