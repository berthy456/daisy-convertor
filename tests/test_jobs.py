"""The jobs list: one run's whole settings, kept in a file and run again from it."""

from __future__ import annotations

from pathlib import Path

import pytest

from daisy2telmi import cli, jobs
from daisy2telmi.cli import main
from daisy2telmi.telmi_builder import Announce

_PACK_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "gon-ruby-mp3.zip",
    Path("~/daisy/gon-ruby-mp3.zip").expanduser(),
)
PACK = next((p for p in _PACK_CANDIDATES if p.exists()), _PACK_CANDIDATES[-1])
requires_pack = pytest.mark.skipif(not PACK.exists(), reason=f"test pack missing: {PACK}")


def _job(out: Path, pack: Path = Path("book.zip"), announce: Announce | None = None, **changes) -> jobs.Job:
    return jobs.Job(pack=pack, out=out, announce=announce or Announce(mode="off"), **changes)


def test_a_job_survives_the_file_it_was_written_to(tmp_path) -> None:
    kept = [
        _job(
            tmp_path / "a",
            cut="sentence",
            fmt="lunii",
            crop="top",
            zoom=1.4,
            focus=(0.3, 0.7),
            aspect=1.15,
            cover=tmp_path / "cover.jpg",
            negative=True,
            captions=True,
            captions_upper=True,
            cover_scenes=True,
            cover_original=True,
            cover_audio_original=True,
            install_on="lunii",
            force=True,
            drop=(2, 5),
            announce=Announce(mode="title", language="fr", auto_language=False, autoplay=True, contrast=0.8),
        ),
        _job(tmp_path / "b"),
    ]
    jobs.save(kept, tmp_path / jobs.FILE)
    assert jobs.load(tmp_path / jobs.FILE) == kept


def test_the_shape_a_job_was_set_to_reaches_its_command_line(tmp_path) -> None:
    """A job that never touched the shape row asks for nothing: the flag belongs to the
    row, it is not a default carried on every line."""
    assert "--cover-aspect" not in _job(tmp_path / "a").words()
    words = _job(tmp_path / "a", aspect=0.75).words()
    assert words[words.index("--cover-aspect") + 1] == "0.75"


def test_the_capitals_are_written_into_the_command_line_only_with_the_picture_they_letter(
    tmp_path,
) -> None:
    """The journal line has to run the same story: capitals are asked for on the line
    that asks for the sentence picture, and not on a line that draws none."""
    words = _job(tmp_path / "a", cut="sentence", captions=True, captions_upper=True).words()
    assert words[words.index("--captions") + 1] == "--captions-uppercase"
    assert "--captions-uppercase" not in _job(tmp_path / "b", captions_upper=True).words()


def test_a_cover_found_by_the_window_is_asked_for_again(tmp_path) -> None:
    """The picture a lookup wrote into a folder of its own is gone by the time a batch runs."""
    job = _job(tmp_path / "out", find_cover=True)
    jobs.save([job], tmp_path / jobs.FILE)
    assert jobs.load(tmp_path / jobs.FILE) == [job]
    assert "--find-cover" in job.words()


def test_a_job_kept_for_a_card_is_kept_for_that_card(tmp_path) -> None:
    """A job added while the window was sending to a card is a job for that card."""
    job = _job(tmp_path / "out", fmt="flam-pk", install_on="flam")
    jobs.save([job], tmp_path / jobs.FILE)
    assert jobs.load(tmp_path / jobs.FILE) == [job]
    assert job.words(job.announce, tmp_path / "FLAM") == cli.command_line(
        job.pack, job.out, announce=job.announce, fmt="flam-pk",
        install=tmp_path / "FLAM", install_on="flam",
    )


def test_a_job_naming_a_card_this_converter_cannot_send_to_writes_to_its_folder(tmp_path) -> None:
    path = tmp_path / jobs.FILE
    path.write_text(
        '{"jobs": [{"pack": "book.zip", "out": "out", "install_on": "yoto"}]}', encoding="utf-8"
    )
    assert jobs.load(path)[0].install_on is None


def test_a_file_written_by_a_newer_converter_still_opens(tmp_path) -> None:
    path = tmp_path / jobs.FILE
    path.write_text(
        '{"jobs": [{"pack": "book.zip", "out": "out", "engine_of_the_future": true,'
        ' "announce": {"mode": "off", "not_a_setting_yet": 1}}]}',
        encoding="utf-8",
    )
    assert jobs.load(path)[0].announce.mode == "off"


def test_a_job_without_its_pack_or_its_folder_is_said_so(tmp_path) -> None:
    with pytest.raises(jobs.JobError):
        jobs.from_dict({"out": str(tmp_path / "out")})


def test_a_file_that_holds_nothing_is_said_so(tmp_path) -> None:
    path = tmp_path / jobs.FILE
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(jobs.JobError):
        jobs.load(path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(jobs.JobError):
        jobs.load(path)


def test_a_job_names_the_command_that_runs_it(tmp_path) -> None:
    job = _job(tmp_path / "out", fmt="flam", cut="paragraph", drop=(1, 3), force=True)
    assert job.words() == cli.command_line(
        job.pack, job.out, force=True, announce=job.announce, drop="1,3", cut="paragraph", fmt="flam"
    )


def test_the_command_shows_the_engine_the_batch_ended_with(tmp_path) -> None:
    job = _job(tmp_path / "out")
    assert "--tts" not in job.words()
    assert "--tts piper" in " ".join(job.words(Announce(mode="off", engine="piper")))


def test_naming_neither_a_pack_nor_a_job_list_is_refused() -> None:
    with pytest.raises(SystemExit):
        main(["--format", "lunii"])


@requires_pack
def test_the_command_line_runs_every_job_on_the_list(tmp_path) -> None:
    kept = [_job(tmp_path / "telmi", pack=PACK), _job(tmp_path / "lunii", pack=PACK, fmt="lunii")]
    jobs.save(kept, tmp_path / jobs.FILE)
    assert main(["--jobs", str(tmp_path / jobs.FILE)]) == 0
    for folder in (tmp_path / "telmi", tmp_path / "lunii"):
        assert list(folder.iterdir()), f"{folder} was left empty"


@requires_pack
def test_a_job_that_cannot_run_is_said_so_and_the_others_still_run(tmp_path) -> None:
    kept = [_job(tmp_path / "gone", pack=tmp_path / "not-here.zip"), _job(tmp_path / "read", pack=PACK)]
    jobs.save(kept, tmp_path / jobs.FILE)
    assert main(["--jobs", str(tmp_path / jobs.FILE)]) == 1
    assert list((tmp_path / "read").iterdir()), "the job that could run was kept waiting"


def test_a_job_run_from_the_file_is_sent_to_the_card_it_was_kept_for(tmp_path, monkeypatch) -> None:
    from daisy2telmi import flam_device

    card = tmp_path / "FLAM"
    monkeypatch.setattr(flam_device, "find_mounts", lambda: [card])
    seen: list[tuple] = []
    monkeypatch.setattr(cli, "convert", lambda *_a, **kw: seen.append((kw["install"], kw["install_on"])) or 0)
    jobs.save([_job(tmp_path / "out", fmt="flam-pk", install_on="flam")], tmp_path / jobs.FILE)
    assert main(["--jobs", str(tmp_path / jobs.FILE)]) == 0
    assert seen == [(card, "flam")]


def test_a_job_naming_a_card_that_is_not_mounted_is_said_so(tmp_path, monkeypatch) -> None:
    from daisy2telmi import flam_device

    monkeypatch.setattr(flam_device, "find_mounts", lambda: [])
    monkeypatch.setattr(flam_device, "auto_mount", lambda: [])
    ran: list[Path] = []
    monkeypatch.setattr(cli, "convert", lambda *a, **_kw: ran.append(Path(a[1])) or 0)
    kept = [_job(tmp_path / "gone", fmt="flam-pk", install_on="flam"), _job(tmp_path / "read")]
    jobs.save(kept, tmp_path / jobs.FILE)
    assert main(["--jobs", str(tmp_path / jobs.FILE)]) == 1
    assert ran == [tmp_path / "read"], "the job that could run still ran"


def test_a_file_that_is_not_a_job_list_stops_the_run(tmp_path) -> None:
    path = tmp_path / jobs.FILE
    path.write_text("nope", encoding="utf-8")
    assert main(["--jobs", str(path)]) == 2
