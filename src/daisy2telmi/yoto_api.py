"""Put a story on a Yoto card, through Yoto's own servers.

A Yoto card holds a link rather than a story: it carries `https://yoto.io/<cardId>`, and
the player fetches the story when it scans it. Writing onto one is therefore an upload —
each chapter's sound first, then the card's JSON naming the sounds it got back.

Signing in is Yoto's device flow. The user makes a Public client at dashboard.yoto.dev,
this tool names it, Yoto hands back a code the user types into their browser once, and the
token that follows is kept in the data folder with the speech models — never in a file of
the repository. Yoto refreshes it from then on.

The sounds are uploaded as MP3 and transcoded by Yoto into the AAC the player plays, which
is what the card's JSON ends up naming.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from . import settings
from .detector import YOTO_AUDIO_DIR, YOTO_COVER_DIR
from .yoto import card_json, named
from .yoto_export import hash_name

log = logging.getLogger(__name__)

LOGIN = "https://login.yotoplay.com"
API = "https://api.yotoplay.com"
USER_AGENT = "daisy-convertor"
TIMEOUT = 60
TOKEN_FILE = "yoto.json"
# The scopes a story needs, and the three the client has to be made with: a scope the
# client was not made with answers `access_denied: scopes not pre-approved`.
SCOPES = "offline_access user:content:view user:content:manage"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
# The cover the Yoto store cuts a story's sleeve to.
COVER_TYPE = "stories"
# How long one sound's transcode is waited for: Yoto does it on its own time, and a
# chapter of a long story is not done in a few seconds. The poll starts quick and gets
# patient, so a short chapter is not held up by the wait for a long one.
TRANSCODE_TRIES = 90
TRANSCODE_WAIT = 1.0
TRANSCODE_QUICK = 30
TRANSCODE_PATIENT = 5.0


class YotoApiError(RuntimeError):
    """A call Yoto's servers refused, or a card that cannot be written."""


def request(
    method: str,
    url: str,
    *,
    form: dict | None = None,
    body: dict | None = None,
    raw: bytes | None = None,
    content_type: str | None = None,
    token: str | None = None,
) -> dict:
    """One call, answered as JSON.

    `form` is what the sign-in endpoints take, `body` what the content endpoint takes, and
    `raw` the picture or the sound being put up.
    """
    data: bytes | None = None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = content_type or "application/octet-stream"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    call = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(call, timeout=TIMEOUT) as response:
            text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace").strip()[:200]
        raise YotoApiError(f"{method} {url} answered {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise YotoApiError(f"{method} {url} reached nothing: {exc.reason}") from exc
    try:
        return json.loads(text) if text else {}
    except ValueError as exc:
        raise YotoApiError(f"{method} {url} answered something that is not JSON: {text[:120]}") from exc


def token_file() -> Path:
    return settings.data_dir() / TOKEN_FILE


def saved_token() -> dict | None:
    """The sign-in kept from a previous run, or None when there is none."""
    try:
        token = json.loads(token_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return token if isinstance(token, dict) and token.get("refresh_token") else None


def save_token(token: dict) -> None:
    path = token_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(token, indent=2), encoding="utf-8")
    # The refresh token signs in as the user, so it is not readable by the other
    # accounts on the machine.
    path.chmod(0o600)


def _kept(answer: dict, client_id: str) -> dict:
    token = {
        "client_id": client_id,
        "access_token": answer["access_token"],
        "refresh_token": answer.get("refresh_token") or "",
        "expires_at": time.time() + int(answer.get("expires_in") or 3600),
    }
    save_token(token)
    return token


def sign_in(client_id: str, say: Callable[..., None] = log.info) -> dict:
    """Yoto's device flow: the user types one code into their browser, once.

    `client_id` is the Public client the user made at dashboard.yoto.dev, with the content
    scopes and `offline_access` on it. No redirect address is needed: the player of the
    code is another device, not this one.
    """
    start = request(
        "POST",
        f"{LOGIN}/oauth/device/code",
        form={"client_id": client_id, "scope": SCOPES, "audience": API},
    )
    say(
        "open %s and type %s to sign this tool in to Yoto",
        start.get("verification_uri_complete") or start.get("verification_uri"),
        start.get("user_code"),
    )
    wait = int(start.get("interval") or 5)
    deadline = time.monotonic() + int(start.get("expires_in") or 300)
    while time.monotonic() < deadline:
        time.sleep(wait)
        answer = request(
            "POST",
            f"{LOGIN}/oauth/token",
            form={
                "client_id": client_id,
                "device_code": start.get("device_code"),
                "grant_type": DEVICE_GRANT,
            },
        )
        if answer.get("access_token"):
            return _kept(answer, client_id)
        error = answer.get("error")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            wait += 5
            continue
        raise YotoApiError(f"Yoto refused the sign-in: {error}")
    raise YotoApiError("the sign-in code expired before it was typed in")


def access_token(client_id: str | None = None) -> str:
    """A live access token: the saved one, refreshed when it has run out."""
    token = saved_token()
    if token is None:
        raise YotoApiError(
            "nothing is signed in to Yoto yet: pass --send-yoto CLIENT_ID, with the client "
            "id of a Public client made at dashboard.yoto.dev"
        )
    if token["expires_at"] - 60 < time.time():
        answer = request(
            "POST",
            f"{LOGIN}/oauth/token",
            form={
                "client_id": client_id or token.get("client_id") or "",
                "refresh_token": token["refresh_token"],
                "grant_type": "refresh_token",
            },
        )
        if not answer.get("access_token"):
            raise YotoApiError("Yoto would not refresh the sign-in: pass --send-yoto CLIENT_ID again")
        token = _kept(answer, client_id or token.get("client_id") or "")
    return token["access_token"]


def _put(url: str, data: bytes, content_type: str) -> None:
    """The signed storage URL is not a Yoto call: it takes the file and answers nothing."""
    call = urllib.request.Request(url, data=data, headers={"Content-Type": content_type}, method="PUT")
    try:
        with urllib.request.urlopen(call, timeout=TIMEOUT) as response:
            if response.status >= 300:
                raise YotoApiError(f"the upload URL refused the sound: HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        raise YotoApiError(f"the upload URL refused the sound: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise YotoApiError(f"the upload URL reached nothing: {exc.reason}") from exc


def _transcoded(upload_id: str, token: str) -> str:
    """Wait for Yoto to turn the uploaded MP3 into the AAC the player plays."""
    url = f"{API}/media/upload/{upload_id}/transcoded?{urllib.parse.urlencode({'loudnorm': 'false'})}"
    for number in range(TRANSCODE_TRIES):
        answer = request("GET", url, token=token)
        done = (answer.get("transcode") or {}).get("transcodedSha256")
        if done:
            return done
        time.sleep(TRANSCODE_WAIT if number < TRANSCODE_QUICK else TRANSCODE_PATIENT)
    raise YotoApiError(f"Yoto never finished transcoding {upload_id}")


def upload_audio(sound: Path, token: str) -> str:
    """Put one chapter's sound on Yoto, and name what it stored.

    Yoto keeps a sound by its hash, so a story sent twice is not uploaded twice: the
    upload URL comes back null and the sound already there is named instead.
    """
    digest = hashlib.sha256(sound.read_bytes()).digest()
    name = hash_name(digest)
    query = urllib.parse.urlencode({"sha256": name, "filename": sound.name})
    answer = request("GET", f"{API}/media/transcode/audio/uploadUrl?{query}", token=token)
    upload = answer.get("upload") or {}
    if not upload.get("uploadUrl"):
        log.info("%s is already on Yoto", sound.name)
        return name
    _put(upload["uploadUrl"], sound.read_bytes(), "audio/mpeg")
    return _transcoded(upload.get("uploadId") or name, token)


def upload_cover(cover: Path, token: str) -> str:
    """The card's sleeve, cut to the size the store keeps a story's cover at."""
    query = urllib.parse.urlencode(
        {"autoconvert": "true", "coverType": COVER_TYPE, "filename": cover.stem}
    )
    answer = request(
        "POST",
        f"{API}/media/coverImage/user/me/upload?{query}",
        raw=cover.read_bytes(),
        content_type="image/png",
        token=token,
    )
    image = answer.get("coverImage") or {}
    if not image.get("mediaUrl"):
        raise YotoApiError("Yoto gave back no cover for the card")
    return image["mediaUrl"]


def send(export: Path, client_id: str | None = None, card_id: str | None = None) -> str:
    """Put an export this tool wrote onto Yoto's servers, and give back its card id.

    `card_id` updates a card that is already there; without one Yoto makes a card and
    answers its id.
    """
    token = access_token(client_id)
    draft = card_json(export)
    content = draft.get("content") if isinstance(draft.get("content"), dict) else {}
    chapters = content.get("chapters") if isinstance(content.get("chapters"), list) else []
    if not chapters:
        raise YotoApiError(f"{export} carries no chapters to put on a card")
    sounds = sorted(
        p for p in (export / YOTO_AUDIO_DIR).iterdir() if p.is_file() and not p.name.startswith(".")
    )
    uploaded: dict[Path, str] = {}
    # A story's sounds go up one at a time, each waited for while Yoto transcodes it, so
    # the log has to say how far through the story the run is.
    total = sum(len(chapter.get("tracks") or []) for chapter in chapters)
    done = 0
    for chapter in chapters:
        key = str(chapter.get("key") or "")
        for track in chapter.get("tracks") or []:
            sound = named(sounds, str(track.get("key") or key))
            if sound is None:
                raise YotoApiError(f"{export / YOTO_AUDIO_DIR} holds no sound for the chapter {key}")
            done += 1
            if sound not in uploaded:
                log.info("uploading %d/%d: %s", done, total, sound.name)
                uploaded[sound] = upload_audio(sound, token)
            # What the player plays is the AAC Yoto made from the MP3, not the MP3 itself.
            track["trackUrl"] = f"yoto:#{uploaded[sound]}"
            track["format"] = "aac"
    sleeve = export / YOTO_COVER_DIR
    if sleeve.is_dir():
        cover = next((p for p in sorted(sleeve.iterdir()) if p.is_file()), None)
        if cover is not None:
            content["cover"] = {"imageL": upload_cover(cover, token)}
    # The card's own JSON carries more than the content endpoint takes: `slug` and
    # `sortkey` are what Yoto files the stored card under, not part of an upload.
    body = {
        "title": draft.get("title") or "",
        "content": content,
        "metadata": draft.get("metadata") or {},
    }
    if card_id:
        body["cardId"] = card_id
    answer = request("POST", f"{API}/content", body=body, token=token)
    written = answer.get("card") or answer
    return written.get("cardId") or card_id or ""
