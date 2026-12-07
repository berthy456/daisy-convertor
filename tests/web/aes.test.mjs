// AES-128 in CBC mode, the cipher a Flam card holds its story scripts with.
// The same questions tests/test_flam_device.py asks of src/daisy2telmi/aes.py.

import assert from "node:assert/strict";
import { test } from "node:test";

const { cbcDecrypt, cbcEncrypt, decryptBlock, encryptBlock, expandKey, pad, unpad } = await import("../../web/aes.js");

const bytes = (hex) => Uint8Array.from(hex.match(/../g).map((pair) => parseInt(pair, 16)));
const hex = (data) => [...data].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const text = (bytes) => new TextDecoder().decode(bytes);

test("the cipher answers the published question", () => {
  const keys = expandKey(bytes("000102030405060708090a0b0c0d0e0f"));
  assert.equal(hex(keys[1]), "d6aa74fdd2af72fadaa678f1d6ab76fe");
  assert.equal(hex(keys.at(-1)), "13111d7fe3944a17f307a78b4d2b30c5");
  assert.equal(hex(encryptBlock(bytes("00112233445566778899aabbccddeeff"), keys)), "69c4e0d86a7b0430d8cdb78070b4c55a");
});

test("the cipher chains block on block", () => {
  const key = bytes("2b7e151628aed2a6abf7158809cf4f3c");
  const iv = bytes("000102030405060708090a0b0c0d0e0f");
  const plain = bytes("6bc1bee22e5e6f36983638798265c4d0afe4f7713d3b6874309071d98cad9ae9");
  const keys = expandKey(key);
  const xor = (a, b) => Uint8Array.from(a.map((byte, at) => byte ^ b[at]));
  const first = encryptBlock(xor(plain.subarray(0, 16), iv), keys);
  const second = encryptBlock(xor(plain.subarray(16), first), keys);
  assert.equal(hex(cbcEncrypt(plain, key, iv)), hex(first) + hex(second));
});

test("the cipher runs backwards", () => {
  const key = bytes("2b7e151628aed2a6abf7158809cf4f3c");
  const iv = bytes("000102030405060708090a0b0c0d0e0f");
  const plain = bytes("6bc1bee22e5e6f36983638798265c4d0afe4f7713d3b6874309071d98cad9ae9");
  const cipher = bytes("a57fe4bb42a93c195faa4b020ee4064e157ff3f84374f535375622788a1267cb");
  assert.equal(hex(cbcEncrypt(plain, key, iv)), hex(cipher));
  assert.equal(hex(cbcDecrypt(cipher, key, iv)), hex(plain));
  const keys = expandKey(key);
  const back = decryptBlock(cipher.subarray(0, 16), keys);
  assert.equal(hex(back), hex(Uint8Array.from(plain.subarray(0, 16).map((byte, at) => byte ^ iv[at]))));
});

test("the cipher holds the flam padding rule", () => {
  assert.equal(hex(pad(bytes("616263"))), "616263" + "00".repeat(13));
  assert.equal(hex(pad(new Uint8Array(16))), "00".repeat(16));
  assert.equal(hex(pad(new Uint8Array(0))), "");
  assert.equal(hex(cbcEncrypt(new Uint8Array(0), new Uint8Array(16), new Uint8Array(16))), "");
  assert.throws(() => cbcEncrypt(bytes("616263"), new Uint8Array(16), new Uint8Array(16)), /whole number of blocks/);
});

test("the cipher refuses what it cannot use", () => {
  assert.throws(() => expandKey(new Uint8Array(15)), /the key is 15 bytes, not 16/);
  assert.throws(() => encryptBlock(new Uint8Array(15), expandKey(new Uint8Array(16))), /the block is 15 bytes, not 16/);
  assert.throws(() => cbcEncrypt(new Uint8Array(0), new Uint8Array(16), new Uint8Array(15)), /the IV is 15 bytes, not 16/);
});

test("the cipher unpads what it padded", () => {
  const key = Uint8Array.from(Array.from({ length: 16 }, (_, at) => at));
  const iv = Uint8Array.from(Array.from({ length: 16 }, (_, at) => at + 16));
  for (const value of ["", "abc", "\x00".repeat(16), "return {}\n".repeat(40)]) {
    const data = new TextEncoder().encode(value);
    const back = unpad(cbcDecrypt(cbcEncrypt(pad(data), key, iv), key, iv));
    assert.equal(text(back), value.replace(/\x00+$/, ""));
  }
});
