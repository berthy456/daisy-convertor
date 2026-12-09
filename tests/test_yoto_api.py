"""A story put on a Yoto card through Yoto's own servers.

Nothing here reaches Yoto: every call is answered by a stand-in. The sign-in needs a
client only the user can make, and a card only the user can hold, so what is checked is
the shape of each call and what the tool keeps from the answer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

import pytest

from daisy2telmi import audio, settings, yoto_api, yoto_export
from daisy2telmi.cli import main
from daisy2telmi.extractor import AudioSegment, Book, Chapter
from daisy2telmi.yoto_api import YotoApiError

DEVICE_START = {
    "device_code": "dc",
    "user_code": "ABCD-1234",
    "verification_uri": "https://yoto.dev/activate",
    "expires_in": 300,
    "interval": 5,
}


def stand_in(monkeypatch: pytest.MonkeyPatch, routes: dict) -> list:
    """Answer every Yoto call out of `routes`, and keep the calls in order.

    A route is the part of the URL it answers for, and either the JSON it gives back or
    a function of the call.
    """
    calls: list[tuple[str, str, dict]] = []

    def request(method: str, url: str, **kw):
        calls.append((method, url, kw))
        for part, answer in routes.items():
            if part in url:
                return answer(method, url, kw) if callable(answer) else answer
        raise AssertionError(f"nothing here answers {method} {url}")

    monkeypatch.setattr(yoto_api, "request", request)
    return calls


def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []
    monkeypatch.setattr(yoto_api.time, "sleep", lambda seconds: waited.append(seconds))
    return waited


def signed_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expires_in: float = 3600.0) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    yoto_api.save_token(
        {
            "client_id": "client",
            "access_token": "live",
            "refresh_token": "fresh",
            "expires_at": time.time() + expires_in,
        }
    )


def clips(tmp_path: Path, count: int = 2) -> list[Path]:
    folder = tmp_path / "clips"
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    for number in range(count):
        path = folder / f"c{number}.mp3"
        audio.render_silence(path, seconds=1.0 + number)
        made.append(path)
    return made


def written(tmp_path: Path, cover: bool = False) -> Path:
    """An export this tool wrote, ready to be sent."""
    sound = clips(tmp_path)
    out = tmp_path / "card"
    book = Book(
        title="Test Story",
        chapters=(Chapter("One", (AudioSegment(sound[0]),)), Chapter("Two", (AudioSegment(sound[1]),), next=())),
        author="Someone",
        language="fr",
    )
    sleeve = tmp_path / "cover.png"
    sleeve.write_bytes(b"cover")
    yoto_export.export(book, out, cover=sleeve if cover else None)
    return out


def body_of(calls: list) -> dict:
    """What was posted to the content endpoint."""
    return next(kw["body"] for method, url, kw in calls if method == "POST" and url.endswith("/content"))


def test_the_sign_in_is_kept_in_the_data_folder_and_only_by_its_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    stand_in(
        monkeypatch,
        {
            "/oauth/device/code": DEVICE_START,
            "/oauth/token": {"access_token": "live", "refresh_token": "fresh", "expires_in": 3600},
        },
    )
    sleeps(monkeypatch)

    token = yoto_api.sign_in("client")
    path = yoto_api.token_file()

    assert path.parent == tmp_path
    assert token["refresh_token"] == "fresh"
    assert "fresh" in path.read_text(encoding="utf-8")
    # The refresh token signs in as the user, so the other accounts on the machine
    # must not be able to read it.
    assert path.stat().st_mode & 0o777 == 0o600


def test_the_code_is_shown_once_and_the_wait_is_the_one_yoto_asks_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    said: list[str] = []
    waited = sleeps(monkeypatch)
    polls: list[dict] = []

    def say(*args: object) -> None:
        said.append(" ".join(str(a) for a in args))

    def token(method: str, url: str, kw: dict):
        polls.append(kw["form"])
        if len(polls) < 3:
            return {"error": "authorization_pending"}
        return {"access_token": "live", "refresh_token": "fresh", "expires_in": 3600}

    stand_in(monkeypatch, {"/oauth/device/code": DEVICE_START, "/oauth/token": token})

    yoto_api.sign_in("client", say=say)

    assert len(said) == 1
    assert "ABCD-1234" in said[0]
    assert "https://yoto.dev/activate" in said[0]
    assert waited == [5] * len(polls)
    assert polls[0]["grant_type"] == yoto_api.DEVICE_GRANT
    assert polls[0]["device_code"] == "dc"


def test_a_sign_in_yoto_is_answering_slowly_is_waited_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    waited = sleeps(monkeypatch)
    polls = 0

    def token(method: str, url: str, kw: dict):
        nonlocal polls
        polls += 1
        if polls == 1:
            return {"error": "slow_down"}
        return {"access_token": "live", "refresh_token": "fresh", "expires_in": 3600}

    stand_in(monkeypatch, {"/oauth/device/code": DEVICE_START, "/oauth/token": token})

    yoto_api.sign_in("client", say=lambda *args: None)

    assert waited == [5, 10]


def test_a_run_out_sign_in_is_refreshed_and_the_new_one_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch, expires_in=-1.0)
    calls = stand_in(
        monkeypatch,
        {"/oauth/token": {"access_token": "again", "refresh_token": "fresher", "expires_in": 3600}},
    )

    token = yoto_api.access_token()

    assert token == "again"
    form = calls[0][2]["form"]
    assert form["grant_type"] == "refresh_token"
    assert form["refresh_token"] == "fresh"
    assert form["client_id"] == "client"
    assert yoto_api.saved_token()["access_token"] == "again"


def test_a_live_sign_in_is_used_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    signed_in(tmp_path, monkeypatch)
    calls = stand_in(monkeypatch, {})

    assert yoto_api.access_token() == "live"
    assert calls == []


def test_nothing_signed_in_says_which_client_is_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)

    with pytest.raises(YotoApiError, match="--send-yoto CLIENT_ID"):
        yoto_api.access_token()


def test_a_sound_yoto_already_holds_is_not_put_up_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    put: list[tuple[str, int]] = []
    monkeypatch.setattr(yoto_api, "_put", lambda url, data, ctype: put.append((url, len(data))))
    sound = clips(tmp_path, 1)[0]
    name = yoto_api.hash_name(hashlib.sha256(sound.read_bytes()).digest())
    calls = stand_in(monkeypatch, {"/uploadUrl": {"upload": {"uploadId": "id", "uploadUrl": None}}})

    assert yoto_api.upload_audio(sound, "live") == name
    assert put == []
    assert f"sha256={name}" in calls[0][1]
    assert "filename=c0.mp3" in calls[0][1]


def test_a_sound_is_put_up_and_named_by_what_yoto_made_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    put: list[tuple[str, int]] = []
    monkeypatch.setattr(yoto_api, "_put", lambda url, data, ctype: put.append((url, len(data))))
    sound = clips(tmp_path, 1)[0]
    stand_in(
        monkeypatch,
        {
            "/uploadUrl": {"upload": {"uploadId": "id42", "uploadUrl": "https://storage/yoto"}},
            "/transcoded": {"transcode": {"transcodedSha256": "aac42"}},
        },
    )

    assert yoto_api.upload_audio(sound, "live") == "aac42"
    assert put == [("https://storage/yoto", sound.stat().st_size)]


def test_a_transcode_that_never_finishes_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    monkeypatch.setattr(yoto_api, "_put", lambda *args: None)
    monkeypatch.setattr(yoto_api, "TRANSCODE_TRIES", 3)
    monkeypatch.setattr(yoto_api, "TRANSCODE_QUICK", 1)
    waited = sleeps(monkeypatch)
    stand_in(
        monkeypatch,
        {"/uploadUrl": {"upload": {"uploadId": "id", "uploadUrl": "u"}}, "/transcoded": {}},
    )

    with pytest.raises(YotoApiError, match="never finished transcoding"):
        yoto_api.upload_audio(clips(tmp_path, 1)[0], "live")
    # The poll starts quick and gets patient: a long chapter is not given up on.
    assert waited == [
        yoto_api.TRANSCODE_WAIT,
        yoto_api.TRANSCODE_PATIENT,
        yoto_api.TRANSCODE_PATIENT,
    ]


def test_the_card_names_the_sound_yoto_made_and_its_own_cover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    monkeypatch.setattr(yoto_api, "_put", lambda *args: None)
    out = written(tmp_path, cover=True)
    sent: list[str] = []

    def transcoded(method: str, url: str, kw: dict):
        sent.append(url.split("/media/upload/")[1].split("/")[0])
        return {"transcode": {"transcodedSha256": f"aac{len(sent)}"}}

    calls = stand_in(
        monkeypatch,
        {
            "/uploadUrl": lambda method, url, kw: {
                "upload": {
                    "uploadId": url.split("filename=")[1].split(".")[0],
                    "uploadUrl": "https://storage",
                }
            },
            "/transcoded": transcoded,
            "/coverImage": {"coverImage": {"mediaUrl": "https://cdn/cover.png"}},
            "/content": {"card": {"cardId": "newcard"}},
        },
    )

    assert yoto_api.send(out) == "newcard"
    # Each sound's transcode is waited for under the id its own upload was given.
    assert sorted(sent) == sorted(p.stem for p in (out / yoto_api.YOTO_AUDIO_DIR).iterdir())
    body = body_of(calls)
    tracks = [track for chapter in body["content"]["chapters"] for track in chapter["tracks"]]
    # What the player plays is the sound Yoto made from the MP3, named by Yoto, not by
    # the file on disk.
    assert [track["trackUrl"] for track in tracks] == ["yoto:#aac1", "yoto:#aac2"]
    assert [track["format"] for track in tracks] == ["aac", "aac"]
    assert body["content"]["cover"] == {"imageL": "https://cdn/cover.png"}
    assert body["title"] == "Test Story"
    assert body["metadata"] == {"category": "stories", "author": "Someone", "languages": ["fr"]}
    assert "cardId" not in body
    assert any("coverType=stories" in url for _, url, _ in calls)


def test_a_card_id_updates_the_card_that_is_already_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    monkeypatch.setattr(yoto_api, "_put", lambda *args: None)
    out = written(tmp_path)
    calls = stand_in(
        monkeypatch,
        {
            "/uploadUrl": {"upload": {"uploadId": "id", "uploadUrl": "https://storage"}},
            "/transcoded": {"transcode": {"transcodedSha256": "aac"}},
            "/content": {"card": {"cardId": "kept"}},
        },
    )

    assert yoto_api.send(out, card_id="kept") == "kept"
    assert body_of(calls)["cardId"] == "kept"


def test_a_chapter_listing_several_sounds_sends_each_of_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An export taken off a card lists one chapter's sounds, not one sound per chapter."""
    signed_in(tmp_path, monkeypatch)
    monkeypatch.setattr(yoto_api, "_put", lambda *args: None)
    out = tmp_path / "card"
    sounds = out / yoto_api.YOTO_AUDIO_DIR
    sounds.mkdir(parents=True)
    for name in ("aKey1-One.mp3", "aKey2-Two.mp3"):
        (sounds / name).write_bytes(b"sound")
    data = out / "data"
    data.mkdir(parents=True)
    (data / "card-data.json").write_text(
        json.dumps(
            {
                "title": "Test Card",
                "content": {
                    "chapters": [
                        {
                            "key": "aKey1",
                            "title": "One",
                            "tracks": [
                                {"key": "aKey1", "title": "One", "trackUrl": "yoto:#old"},
                                {"key": "aKey2", "title": "Two", "trackUrl": "yoto:#older"},
                            ],
                        }
                    ]
                },
                "metadata": {},
            }
        ),
        encoding="utf-8",
    )
    calls = stand_in(
        monkeypatch,
        {
            "/uploadUrl": lambda method, url, kw: {
                "upload": {
                    "uploadId": url.split("filename=")[1].split(".")[0],
                    "uploadUrl": "https://storage",
                }
            },
            "/transcoded": lambda method, url, kw: {
                "transcode": {"transcodedSha256": url.split("/media/upload/")[1].split("/")[0]}
            },
            "/content": {"card": {"cardId": "card"}},
        },
    )

    yoto_api.send(out)

    assert [track["trackUrl"] for track in body_of(calls)["content"]["chapters"][0]["tracks"]] == [
        "yoto:#aKey1-One",
        "yoto:#aKey2-Two",
    ]


def test_an_export_with_no_sound_for_a_chapter_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(tmp_path, monkeypatch)
    out = written(tmp_path)
    for sound in (out / yoto_api.YOTO_AUDIO_DIR).iterdir():
        sound.unlink()

    with pytest.raises(YotoApiError, match="holds no sound"):
        yoto_api.send(out)


def test_the_command_line_refuses_to_send_a_pack_written_for_another_player(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    sound = tmp_path / "one.mp3"
    audio.render_silence(sound, seconds=1.0)

    with caplog.at_level(logging.ERROR):
        code = main([str(sound), str(tmp_path / "out"), "--format", "telmi", "--send-yoto"])

    assert code == 2
    assert "--format yoto" in caplog.text
