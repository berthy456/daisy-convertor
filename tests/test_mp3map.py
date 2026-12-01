"""The seek table a Flam sound is given beside it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from daisy2telmi import audio, mp3map

# MPEG 1 Layer III at 128 kbps and 44100 Hz: 417 bytes and 1152 samples a frame,
# which is 2304 of the machine's units.
FRAME = bytes((0xFF, 0xFB, 0x90, 0x00)) + bytes(413)
UNITS = 2304


def _sound(frames: int, junk_after: int = 0) -> bytes:
    return FRAME * frames + bytes(junk_after)


def _header(data: bytes) -> tuple[int, int]:
    return int.from_bytes(data[:4], "little"), int.from_bytes(data[4:8], "little")


def _records(data: bytes) -> list[tuple[int, int]]:
    body = data[12:]
    return [
        (int.from_bytes(body[i : i + 4], "little"), int.from_bytes(body[i + 4 : i + 8], "little"))
        for i in range(0, len(body), 8)
    ]


def test_a_sound_is_measured_in_the_machines_own_units() -> None:
    data, duration = mp3map.build(_sound(200))
    assert duration == pytest.approx((200 * UNITS - 34 * UNITS / 2) / mp3map.INTERNAL_RATE)
    assert _header(data)[0] == round(duration * mp3map.INTERNAL_RATE)


def test_the_table_holds_one_record_per_second() -> None:
    data, _ = mp3map.build(_sound(200))
    records = _records(data)
    assert len(records) == 4


def test_a_record_points_at_the_frame_that_reaches_its_second() -> None:
    data, _ = mp3map.build(_sound(200))
    for second, (byte_offset, unit_pos) in enumerate(_records(data), start=1):
        assert unit_pos >= second * mp3map.INTERNAL_RATE
        assert unit_pos - UNITS < second * mp3map.INTERNAL_RATE
        assert byte_offset // len(FRAME) * UNITS == unit_pos


def test_the_first_frame_of_the_audio_is_in_the_header() -> None:
    tag = b"ID3" + bytes((3, 0, 0)) + (100).to_bytes(4, "big") + bytes(100)
    data, _ = mp3map.build(tag + _sound(20))
    assert _header(data)[1] == len(tag)


def test_a_sound_with_no_tag_starts_at_zero() -> None:
    assert _header(mp3map.build(_sound(20))[0])[1] == 0


def test_a_sound_broken_in_the_middle_is_still_walked() -> None:
    broken = _sound(100) + bytes((0x7A, 0x11, 0x00, 0x99, 0x42)) + _sound(100)
    data, _ = mp3map.build(broken)
    records = _records(data)
    assert len(records) == 4
    assert records[0][1] >= mp3map.INTERNAL_RATE
    assert records[-1][1] <= 200 * UNITS


def test_a_sound_shorter_than_the_decoders_delay_is_timed_at_zero() -> None:
    data, duration = mp3map.build(_sound(1))
    assert duration == 0.0
    assert _header(data)[0] == 0
    assert _records(data) == []


def test_a_sound_that_is_not_mp3_says_so() -> None:
    with pytest.raises(mp3map.Mp3MapError):
        mp3map.build(bytes(range(256)) * 40)


def test_a_sound_with_nothing_in_it_says_so() -> None:
    with pytest.raises(mp3map.Mp3MapError):
        mp3map.build(b"")


def test_a_sound_too_long_for_the_header_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mp3map, "MAX_UNITS", 1000)
    with pytest.raises(mp3map.Mp3MapError):
        mp3map.build(_sound(200))


requires_ffmpeg = pytest.mark.skipif(audio.ffmpeg_executable() is None, reason="ffmpeg not installed")


@requires_ffmpeg
def test_a_real_sound_lands_on_its_own_seconds(tmp_path: Path) -> None:
    ffmpeg = audio.require_ffmpeg()
    sound = tmp_path / "chapter.mp3"
    subprocess.run(
        [ffmpeg, "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-b:a", "128k", sound],
        check=True,
        capture_output=True,
    )
    data, duration = mp3map.build(sound.read_bytes())
    records = _records(data)
    # The table says the sound is shorter than it is, by what the decoder takes
    # before it starts playing.
    assert 5.5 < duration < 6.0
    assert len(records) == 5
    bytes_of_sound = sound.read_bytes()
    for second, (byte_offset, unit_pos) in enumerate(records, start=1):
        assert second * mp3map.INTERNAL_RATE <= unit_pos < second * mp3map.INTERNAL_RATE + 4608
        assert bytes_of_sound[byte_offset] == 0xFF
