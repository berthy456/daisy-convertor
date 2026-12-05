"""ffmpeg discovery: bundled inside a frozen build, otherwise from PATH."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from daisy2telmi import audio
from daisy2telmi.extractor import AudioSegment


@pytest.fixture()
def fake_bundle(tmp_path: Path, monkeypatch) -> Path:
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    (exe_dir / name).write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "daisy2telmi"), raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    return exe_dir


def test_no_bundle_lookup_outside_a_frozen_build(monkeypatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert audio.bundled_ffmpeg() is None


def test_bundled_ffmpeg_is_found_next_to_the_executable(fake_bundle: Path) -> None:
    assert audio.bundled_ffmpeg() == fake_bundle / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")


def test_bundled_ffmpeg_wins_over_path(fake_bundle: Path, monkeypatch) -> None:
    found = audio.ffmpeg_executable()
    assert found is not None and Path(found).parent == fake_bundle


def test_falls_back_to_path_when_nothing_is_bundled(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "daisy2telmi"), raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(audio.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert audio.ffmpeg_executable() == "/usr/bin/ffmpeg"


def test_render_rejects_an_empty_segment_list(tmp_path: Path) -> None:
    with pytest.raises(audio.AudioError):
        audio.render([], tmp_path / "out.mp3")


def test_a_concat_list_path_escapes_quotes() -> None:
    assert audio._quote(Path("/tmp/it's here.mp3")) == "'/tmp/it'\\''s here.mp3'"


requires_ffmpeg = pytest.mark.skipif(audio.ffmpeg_executable() is None, reason="ffmpeg not installed")


def _clip(tmp_path: Path, name: str, seconds: float) -> Path:
    dest = tmp_path / name
    subprocess.run(
        [
            audio.ffmpeg_executable(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-ar",
            "44100",
            "-ac",
            "1",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(dest),
        ],
        check=True,
    )
    return dest


@requires_ffmpeg
def test_probe_reads_the_stream_header(tmp_path: Path) -> None:
    assert audio.probe(_clip(tmp_path, "a.mp3", 1.0)) == ("mp3", 44100, "mono")


@requires_ffmpeg
def test_a_batch_of_clips_is_probed_in_one_run(tmp_path: Path, monkeypatch) -> None:
    """Starting ffmpeg costs more than the header it prints, so a chapter's clips are asked for at once."""
    clips = [_clip(tmp_path, f"c{index}.mp3", 1.0 + index) for index in range(5)]
    asked: list[list[str]] = []
    real = audio.subprocess.run

    def counted(args, **kwargs):
        asked.append(args)
        return real(args, **kwargs)

    monkeypatch.setattr(audio.subprocess, "run", counted)

    audio.prefetch(clips)
    assert len(asked) == 1, "one run answered for every clip"
    assert [audio.duration(clip) for clip in clips] == [
        pytest.approx(1.0 + index, abs=0.2) for index in range(5)
    ]
    assert [audio.probe(clip) for clip in clips] == [("mp3", 44100, "mono")] * 5
    assert len(asked) == 1, "a clip that already answered is not asked again"


@requires_ffmpeg
def test_a_batch_ffmpeg_could_not_answer_for_is_asked_again_one_by_one(tmp_path: Path, monkeypatch) -> None:
    clips = [_clip(tmp_path, "a.mp3", 1.0), tmp_path / "not-here.mp3"]
    asked: list[list[str]] = []
    real = audio.subprocess.run

    def counted(args, **kwargs):
        asked.append(args)
        return real(args, **kwargs)

    monkeypatch.setattr(audio.subprocess, "run", counted)

    audio.prefetch(clips)
    assert len(asked) == 1, "the batch was asked, and answered for no file of it"
    assert audio.duration(clips[1]) is None
    assert audio.duration(clips[0]) == pytest.approx(1.0, abs=0.2)
    assert len(asked) == 3, "each file was then asked for on its own"


@requires_ffmpeg
def test_whole_clips_are_joined_without_re_encoding(tmp_path: Path, monkeypatch) -> None:
    clips = [_clip(tmp_path, "a.mp3", 1.0), _clip(tmp_path, "b.mp3", 1.5)]
    joined: list[list[Path]] = []
    monkeypatch.setattr(audio, "_copy_concat", lambda paths, dest: joined.append(paths))
    audio.render([AudioSegment(clip) for clip in clips], tmp_path / "out.mp3")
    assert joined == [clips]


@requires_ffmpeg
def test_a_mark_that_stops_at_the_end_of_a_clip_is_not_a_trim(tmp_path: Path, monkeypatch) -> None:
    clip = _clip(tmp_path, "a.mp3", 2.0)
    whole = audio.duration(clip)
    joined: list[list[Path]] = []
    monkeypatch.setattr(audio, "_copy_concat", lambda paths, dest: joined.append(paths))
    audio.render([AudioSegment(clip, begin=0.0, end=whole - 0.1)], tmp_path / "out.mp3")
    assert joined == [[clip]]
    audio.render([AudioSegment(clip, begin=0.0, end=whole - 1.0)], tmp_path / "cut.mp3")
    assert joined == [[clip]]


@requires_ffmpeg
def test_a_trim_inside_a_file_still_goes_through_the_encoder(tmp_path: Path, monkeypatch) -> None:
    clips = [_clip(tmp_path, "a.mp3", 2.0)]
    monkeypatch.setattr(audio, "_copy_concat", lambda paths, dest: pytest.fail("trimmed clip was copied"))
    audio.render([AudioSegment(clips[0], begin=0.5)], tmp_path / "out.mp3")
    assert (tmp_path / "out.mp3").stat().st_size > 0


@requires_ffmpeg
def test_the_joined_file_is_the_two_clips_end_to_end(tmp_path: Path) -> None:
    clips = [_clip(tmp_path, "a.mp3", 1.0), _clip(tmp_path, "b.mp3", 1.5)]
    out = tmp_path / "out.mp3"
    audio.render([AudioSegment(clip) for clip in clips], out)
    assert audio.duration(out) == pytest.approx(2.5, abs=0.2)
    assert not list(tmp_path.glob("*.concat"))


def _tone(dest: Path, *filters: str) -> None:
    subprocess.run(
        [
            audio.require_ffmpeg(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:duration=2",
            *(["-af", ",".join(filters)] if filters else []),
            "-c:a",
            "libmp3lame",
            str(dest),
        ],
        check=True,
    )


@requires_ffmpeg
def test_the_loudness_meter_follows_the_level_of_a_voice(tmp_path: Path) -> None:
    loud, quiet = tmp_path / "loud.mp3", tmp_path / "quiet.mp3"
    _tone(loud)
    _tone(quiet, "volume=-10dB")
    # The absolute number depends on how loud the source was, so the pair is what
    # matters: a card levelled against a story has to hear the story's own spread.
    assert audio.loudness(loud) - audio.loudness(quiet) == pytest.approx(10.0, abs=0.5)


@requires_ffmpeg
def test_silence_reads_as_the_floor_rather_than_a_real_level(tmp_path: Path) -> None:
    quiet = tmp_path / "quiet.mp3"
    audio.render_silence(quiet, 1.0)
    assert audio.loudness(quiet) <= -70.0
