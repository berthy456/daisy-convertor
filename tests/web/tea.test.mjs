// XXTEA as the Lunii runs it: its own round count, and only a file's head.
// The same questions tests/test_tea.py asks of src/daisy2telmi/tea.py.

import assert from "node:assert/strict";
import { test } from "node:test";

const { TeaError, cipherHead, decipherHead, decrypt, encrypt, teaRounds } = await import("../../web/tea.js");

const bytes = (hex) => Uint8Array.from(hex.match(/../g).map((pair) => parseInt(pair, 16)));
const hex = (data) => [...data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const GENERIC_KEY = bytes("0a7abd91a94054a76c9dd4bbe3c0dce0");

// Lunii.RE's `lunii.c`: the first 512 bytes of a picture read off a card.
const BMP_HEAD = bytes(
  "5a54209c30867adcc2428c2612f2974c87094f5ea1731dbcf5e6160c96861b3c" +
    "27d023f68caad8dc2b24ec3fea7da036b0b82040a99137190938b7c4ba1b5caa" +
    "8ac8e1c210069c2f6599415b301c37366c2ad01b8b47894bc2dac4df56ade0bc" +
    "0d70d92a536158faaee846bcd370ed6a78fcc42f4c588291d22d0083b9da5efb" +
    "a46208640651f9612c1fb3afb855b0a82bbf953e273a9e966829c1cc922277d9" +
    "82bc0a9e51eb90f955136b995ee12241dcdd198eb55c31ea4c1724be5b479460" +
    "49a4fb72d0603f01d893b83bf7a93987eae33fa1c2a111fa809ec5ad1564c34b" +
    "0d28da310012487152e2e96acd6fffdaf7be7048a963e8cf2aef88faf410f747" +
    "aa0ac81eefdf5374b14069ffd4336a1f81479cbbd9114a183a91bfc067c05417" +
    "fd614788b005729d605720775790199f1c1baff9568a165ed1327a9ba37f1a6a" +
    "4c16e57b38d243ab13a25bf5deb77baf155bcc56c31536eb88e839c015e71b15" +
    "d53ed17bda20b92b77cd3114b4a93e2b502885c73de221605d6275e0c7dd96ca" +
    "52499fd8d09dc48d8da340a09bf0e073ef6ad1159c2c825e8d538a3a202bee32" +
    "c8ba136ef8aa7fdf7e264b1269bdc62f47f71742889588bf3607eb641d4eab74" +
    "e93e6ff8180c3e73d55620c535670b58b58de2ba348c5a59615346d10ffca8e0" +
    "fc1c0df986be12ed5017ff2126f21817f4a9703a75336f83e024eaddf9d64380",
);

test("the card head deciphers to a picture", () => {
  const plain = decrypt(BMP_HEAD, GENERIC_KEY);
  assert.equal(hex(plain.subarray(0, 2)), "424d");
  assert.equal(hex(plain.subarray(18, 22)), "40010000");
  assert.equal(hex(plain.subarray(22, 26)), "f0000000");
  assert.equal(hex(plain.subarray(28, 30)), "0400");
});

test("the published round count leaves the head ciphered", () => {
  assert.notEqual(hex(decrypt(BMP_HEAD, GENERIC_KEY, 6 + Math.floor(52 / (BMP_HEAD.length / 4))).subarray(0, 2)), "424d");
});

test("the round count is the device's own", () => {
  for (const [size, rounds] of [[8, 27], [12, 18], [16, 14], [64, 4], [512, 1], [1024, 1]]) {
    assert.equal(teaRounds(size), rounds, `${size} bytes`);
  }
});

test("a block round trips at every size", () => {
  for (const size of [8, 12, 16, 64, 72, 256, 512, 1024]) {
    const data = Uint8Array.from(Array.from({ length: size }, (_, at) => (at * 7 + 3) % 256));
    const ciphered = encrypt(data, GENERIC_KEY);
    assert.notEqual(hex(ciphered), hex(data));
    assert.equal(hex(decrypt(ciphered, GENERIC_KEY)), hex(data));
  }
});

test("only the head of a long file is ciphered", () => {
  const data = Uint8Array.from(Array.from({ length: 2000 }, (_, at) => (at * 11 + 5) % 256));
  const ciphered = cipherHead(data, GENERIC_KEY);
  assert.equal(ciphered.length, data.length);
  assert.notEqual(hex(ciphered.subarray(0, 512)), hex(data.subarray(0, 512)));
  assert.equal(hex(ciphered.subarray(512)), hex(data.subarray(512)));
  assert.equal(hex(decipherHead(ciphered, GENERIC_KEY)), hex(data));
});

test("a file shorter than the head is ciphered whole", () => {
  const data = Uint8Array.from(Array.from({ length: 72 }, (_, at) => (at * 3 + 1) % 256));
  const ciphered = cipherHead(data, GENERIC_KEY);
  assert.equal(hex(ciphered), hex(encrypt(data, GENERIC_KEY)));
  assert.equal(hex(decipherHead(ciphered, GENERIC_KEY)), hex(data));
});

test("a block XXTEA cannot take is refused", () => {
  for (const size of [0, 4, 6, 7, 513]) {
    assert.throws(() => encrypt(new Uint8Array(size), GENERIC_KEY), TeaError);
  }
});

test("a key of the wrong size is refused", () => {
  assert.throws(() => encrypt(new Uint8Array(8), GENERIC_KEY.subarray(0, 15)), TeaError);
  assert.throws(() => encrypt(new Uint8Array(8), Uint8Array.from([...GENERIC_KEY, 0])), TeaError);
});
