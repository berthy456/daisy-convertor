"""The seek table the Flam reads to jump inside a sound: a `.mp3map`.

The Flam has no decoder that can scan an MP3 to find where a second starts, so
every sound it is given comes with a table saying which byte of the file to read
to land on each second. The table is a header — how long the sound is, and where
its audio starts — followed by one record per second: the byte to read, and how
far into the sound that byte sits.

The two are counted in the machine's own unit: a sample at 88200 Hz, whatever
rate the sound itself was written at. A duration is therefore the header's first
number divided by 88200.

The table is built by walking the file's own frame headers, so it needs no
decoder — but a frame header is four bytes that could be anything, so a sync is
only taken when the frames after it are headers too.

The rules are the ones `scarlaty/flam-player` documents against its
`src/formats/mp3map_parser.c`.
"""

from __future__ import annotations

# The machine's own cadence: two samples for every 44100 Hz sample.
INTERNAL_RATE = 88200

# A sync is taken only when this many frames after it are headers as well.
SYNC_CHAIN = 2

_BITRATES = {
    (3, 3): [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
    (3, 2): [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
    (3, 1): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    (2, 3): [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],
    (2, 2): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
    (2, 1): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
# MPEG 2.5 reuses the MPEG 2 rates.
_BITRATES[(0, 3)] = _BITRATES[(2, 3)]
_BITRATES[(0, 2)] = _BITRATES[(2, 2)]
_BITRATES[(0, 1)] = _BITRATES[(2, 1)]

_SAMPLERATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}

# The header's first number is 32 bits wide.
MAX_UNITS = 2**32 - 1


class Mp3MapError(RuntimeError):
    """A sound the table cannot be built for."""


def _samples(version: int, layer: int) -> int:
    if layer == 1:
        return 1152 if version == 3 else 576
    if layer == 2:
        return 1152
    return 384


def _id3_end(sound: bytes) -> int:
    """Where the audio starts: past the tag some writers put in front of it."""
    if sound[:3] == b"ID3" and len(sound) >= 10:
        size = ((sound[6] & 0x7F) << 21) | ((sound[7] & 0x7F) << 14) | ((sound[8] & 0x7F) << 7) | (sound[9] & 0x7F)
        return 10 + size + (10 if sound[5] & 0x10 else 0)
    return 0


def _frame(sound: bytes, offset: int) -> tuple[int, int, int] | None:
    """The length, sample count and rate of the frame starting here, or nothing."""
    if offset + 4 > len(sound):
        return None
    first, second, third, _ = sound[offset : offset + 4]
    if first != 0xFF or (second & 0xE0) != 0xE0:
        return None
    version = (second >> 3) & 0x03
    layer = (second >> 1) & 0x03
    if version == 1 or layer == 0:
        return None
    rate_index = (third >> 2) & 0x03
    bitrate_index = (third >> 4) & 0x0F
    if rate_index == 3 or bitrate_index in (0, 15):
        return None
    bitrate = _BITRATES[(version, layer)][bitrate_index] * 1000
    rate = _SAMPLERATES[version][rate_index]
    if layer == 3:
        length = (12 * bitrate // rate + ((third >> 1) & 0x01)) * 4
    else:
        # Layer II carries 1152 samples whatever the version; only Layer III drops
        # to 576, and only off MPEG 1.
        coef = 144 if version == 3 or layer == 2 else 72
        length = coef * bitrate // rate + ((third >> 1) & 0x01)
    if length <= 0:
        return None
    return length, _samples(version, layer), rate


def _follows(sound: bytes, offset: int, frame: tuple[int, int, int]) -> bool:
    """Whether the frames after this one are headers too, which is what tells a
    real frame from four bytes of audio that happen to start with 0xFF."""
    for _ in range(SYNC_CHAIN):
        offset += frame[0]
        if offset >= len(sound):
            return True
        frame = _frame(sound, offset)
        if frame is None:
            return False
    return True


def _next(sound: bytes, offset: int) -> tuple[int, tuple[int, int, int] | None]:
    """The next frame, skipping whatever is not one."""
    while offset < len(sound):
        offset = sound.find(b"\xff", offset)
        if offset < 0:
            return len(sound), None
        frame = _frame(sound, offset)
        if frame is not None and _follows(sound, offset, frame):
            return offset, frame
        offset += 1
    return len(sound), None


def build(sound: bytes) -> tuple[bytes, float]:
    """The `.mp3map` for an MP3, and how long the sound is in seconds."""
    body = _id3_end(sound)
    offset, frame = _next(sound, body)
    if frame is None:
        raise Mp3MapError("this sound holds no MP3 frame")

    frames: list[tuple[int, int]] = []
    covered = 0
    units = 0.0
    while offset < len(sound):
        frame = _frame(sound, offset)
        if frame is None:
            offset, frame = _next(sound, offset + 1)
            if frame is None:
                break
        length, samples, rate = frame
        frames.append((offset, round(units)))
        covered += min(length, len(sound) - offset)
        units += samples * INTERNAL_RATE / rate
        offset += length

    if covered * 2 < len(sound) - body:
        raise Mp3MapError("this sound is mostly not MP3 data")

    # The decoder reports a sound this much shorter than its frames add up to,
    # because it starts playing that much of the way in.
    half_frames = 34 if len(frames) > 100 else 22
    total = max(0, round(units - half_frames * (units / len(frames)) / 2))
    if total > MAX_UNITS:
        raise Mp3MapError(f"this sound is too long for the table's header: {total} units")
    seconds = total // INTERNAL_RATE

    out = bytearray()
    out += total.to_bytes(4, "little")
    out += frames[0][0].to_bytes(4, "little")
    out += (0).to_bytes(4, "little")
    index = 0
    for second in range(1, seconds + 1):
        target = second * INTERNAL_RATE
        while index < len(frames) - 1 and frames[index][1] < target:
            index += 1
        out += frames[index][0].to_bytes(4, "little")
        out += frames[index][1].to_bytes(4, "little")
    return bytes(out), total / INTERNAL_RATE
