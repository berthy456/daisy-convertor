// The seek table the Flam reads to jump inside a sound: a `.mp3map`.
// Port of src/daisy2telmi/mp3map.py.
//
// The Flam has no decoder that can scan an MP3 to find where a second starts, so
// every sound it is given comes with a table saying which byte of the file to
// read to land on each second. The table is a header — how long the sound is, and
// where its audio starts — followed by one record per second.
//
// The two are counted in the machine's own unit: a sample at 88200 Hz, whatever
// rate the sound itself was written at.

const INTERNAL_RATE = 88200;
const SYNC_CHAIN = 2;
const MAX_UNITS = 2 ** 32 - 1;

export class Mp3MapError extends Error {}

const BITRATES = {
  "3,3": [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
  "3,2": [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
  "3,1": [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
  "2,3": [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],
  "2,2": [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
  "2,1": [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
};
// MPEG 2.5 reuses the MPEG 2 rates.
BITRATES["0,3"] = BITRATES["2,3"];
BITRATES["0,2"] = BITRATES["2,2"];
BITRATES["0,1"] = BITRATES["2,1"];

const SAMPLERATES = { 3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000] };

const samples = (version, layer) => {
  if (layer === 1) return version === 3 ? 1152 : 576;
  if (layer === 2) return 1152;
  return 384;
};

/** Python's `round`: a half goes to the even neighbour. */
function roundHalfEven(value) {
  const floor = Math.floor(value);
  const rest = value - floor;
  if (rest > 0.5) return floor + 1;
  if (rest < 0.5) return floor;
  return floor % 2 === 0 ? floor : floor + 1;
}

/** Where the audio starts: past the tag some writers put in front of it. */
function id3End(sound) {
  if (sound.length >= 10 && sound[0] === 0x49 && sound[1] === 0x44 && sound[2] === 0x33) {
    const size = ((sound[6] & 0x7f) << 21) | ((sound[7] & 0x7f) << 14) | ((sound[8] & 0x7f) << 7) | (sound[9] & 0x7f);
    return 10 + size + (sound[5] & 0x10 ? 10 : 0);
  }
  return 0;
}

/** The length, sample count and rate of the frame starting here, or nothing. */
function frame(sound, offset) {
  if (offset + 4 > sound.length) return null;
  const first = sound[offset];
  const second = sound[offset + 1];
  const third = sound[offset + 2];
  if (first !== 0xff || (second & 0xe0) !== 0xe0) return null;
  const version = (second >> 3) & 0x03;
  const layer = (second >> 1) & 0x03;
  if (version === 1 || layer === 0) return null;
  const rateIndex = (third >> 2) & 0x03;
  const bitrateIndex = (third >> 4) & 0x0f;
  if (rateIndex === 3 || bitrateIndex === 0 || bitrateIndex === 15) return null;
  const bitrate = BITRATES[`${version},${layer}`][bitrateIndex] * 1000;
  const rate = SAMPLERATES[version][rateIndex];
  const padding = (third >> 1) & 0x01;
  let length;
  if (layer === 3) {
    length = (Math.floor((12 * bitrate) / rate) + padding) * 4;
  } else {
    // Layer II carries 1152 samples whatever the version; only Layer III drops to
    // 576, and only off MPEG 1.
    const coef = version === 3 || layer === 2 ? 144 : 72;
    length = Math.floor((coef * bitrate) / rate) + padding;
  }
  if (length <= 0) return null;
  return [length, samples(version, layer), rate];
}

/** Whether the frames after this one are headers too, which is what tells a real
 *  frame from four bytes of audio that happen to start with 0xFF. */
function follows(sound, offset, current) {
  for (let step = 0; step < SYNC_CHAIN; step += 1) {
    offset += current[0];
    if (offset >= sound.length) return true;
    current = frame(sound, offset);
    if (current === null) return false;
  }
  return true;
}

/** The next frame, skipping whatever is not one. */
function next(sound, offset) {
  while (offset < sound.length) {
    offset = sound.indexOf(0xff, offset);
    if (offset < 0) return [sound.length, null];
    const found = frame(sound, offset);
    if (found !== null && follows(sound, offset, found)) return [offset, found];
    offset += 1;
  }
  return [sound.length, null];
}

/** The `.mp3map` for an MP3, and how long the sound is in seconds. */
export function build(sound) {
  const body = id3End(sound);
  let [offset, current] = next(sound, body);
  if (current === null) throw new Mp3MapError("this sound holds no MP3 frame");

  const frames = [];
  let covered = 0;
  let units = 0;
  while (offset < sound.length) {
    current = frame(sound, offset);
    if (current === null) {
      [offset, current] = next(sound, offset + 1);
      if (current === null) break;
    }
    const [length, count, rate] = current;
    frames.push([offset, roundHalfEven(units)]);
    covered += Math.min(length, sound.length - offset);
    units += (count * INTERNAL_RATE) / rate;
    offset += length;
  }

  if (covered * 2 < sound.length - body) throw new Mp3MapError("this sound is mostly not MP3 data");

  // The decoder reports a sound this much shorter than its frames add up to,
  // because it starts playing that much of the way in.
  const halfFrames = frames.length > 100 ? 34 : 22;
  const total = Math.max(0, roundHalfEven(units - (halfFrames * (units / frames.length)) / 2));
  if (total > MAX_UNITS) throw new Mp3MapError(`this sound is too long for the table's header: ${total} units`);
  const seconds = Math.floor(total / INTERNAL_RATE);

  const out = new Uint8Array(12 + seconds * 8);
  const view = new DataView(out.buffer);
  view.setUint32(0, total, true);
  view.setUint32(4, frames[0][0], true);
  view.setUint32(8, 0, true);
  let index = 0;
  for (let second = 1; second <= seconds; second += 1) {
    const target = second * INTERNAL_RATE;
    while (index < frames.length - 1 && frames[index][1] < target) index += 1;
    view.setUint32(12 + (second - 1) * 8, frames[index][0], true);
    view.setUint32(12 + (second - 1) * 8 + 4, frames[index][1], true);
  }
  return { map: out, seconds: total / INTERNAL_RATE };
}
