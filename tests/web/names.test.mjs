// The story names the stores answer with, and how the page keeps them.

import assert from "node:assert/strict";
import { test } from "node:test";

const held = new Map();
globalThis.localStorage = {
  getItem: (key) => (held.has(key) ? held.get(key) : null),
  setItem: (key, value) => {
    held.set(key, String(value));
  },
};

const { SOURCES, count, ensure, load, names, refresh, sources } = await import("../../web/names.js");

const FIRST = "00112233-4455-6677-8899-aabbccddeeff";
const SECOND = "11223344-5566-7788-99aa-bbccddeeff00";
const THIRD = "22334455-6677-8899-aabbccddeeff00";
const FOURTH = "33445566-7788-99aa-bbccddeeff00";
const FIFTH = "44556677-8899-aabbccddeeff00";
const TOKEN_URL = "https://server-auth-prod.lunii.com/guest/create";
const OFFICIAL_URL = "https://server-data-prod.lunii.com/v2/packs";
const COMMUNITY_URL = "https://raw.githubusercontent.com/o-daneel/Lunii.QT/master/res/unofficial.json";

const OFFICIAL = {
  response: {
    token: { server: "a-guest-token" },
  },
};
const PACKS = {
  response: {
    p1: {
      uuid: FIRST.toUpperCase(),
      title: "Le loup et le renard",
      localized_infos: { fr_FR: { title: "Le loup et le renard" }, en_US: { title: "The wolf and the fox" } },
    },
    p2: { uuid: SECOND, title: "", localized_infos: { de_DE: { title: "Der Wolf" }, xx: { title: "  " } } },
    p3: { title: "no story id" },
    p4: { uuid: THIRD, localized_infos: { de_DE: { title: "Der Rabe" } } },
    p5: { uuid: FIFTH, title: "   ", localized_infos: {} },
  },
};
const UNOFFICIAL = {
  a: { uuid: SECOND, title: "Une histoire du village" },
  b: { uuid: FOURTH, title: "Le géant" },
  c: { uuid: "", title: "no story id" },
};

/** The three store answers, and every call made to them. */
function stores(over = {}) {
  const bodies = { [TOKEN_URL]: OFFICIAL, [OFFICIAL_URL]: PACKS, [COMMUNITY_URL]: UNOFFICIAL, ...over };
  const asked = [];
  const fetchText = async (url, init) => {
    asked.push({ url, headers: init.headers });
    const body = bodies[url];
    if (body instanceof Error) throw body;
    if (body === undefined) return { ok: false, status: 404, text: async () => "" };
    return { ok: true, status: 200, text: async () => JSON.stringify(body) };
  };
  return { asked, fetchText };
}

function clear() {
  held.clear();
}

/** Rewrites the copy this browser holds as if it had been read `days` ago. */
function age(days) {
  const key = [...held.keys()][0];
  const copy = JSON.parse(held.get(key));
  copy.written = new Date(Date.now() - days * 24 * 3600 * 1000).toISOString();
  held.set(key, JSON.stringify(copy));
}

test("the official list is read with the guest token it hands back", async () => {
  clear();
  const { asked, fetchText } = stores();
  assert.deepEqual(await refresh(fetchText), { official: 3, community: 2 });
  assert.deepEqual(
    asked.map((call) => call.url),
    [TOKEN_URL, OFFICIAL_URL, COMMUNITY_URL],
  );
  assert.deepEqual(asked[0].headers, { Accept: "application/json" });
  assert.deepEqual(asked[1].headers, {
    Accept: "application/json",
    "X-AUTH-TOKEN": "a-guest-token",
    "Application-Sender": "luniistore_desktop",
  });
});

test("a pack with no story id or no title is not kept", async () => {
  clear();
  await refresh(stores().fetchText);
  assert.deepEqual(Object.keys(load()).sort(), [FIRST, SECOND, THIRD, FOURTH]);
  assert.equal(load()[FIFTH], undefined);
  assert.equal(load()[FIRST].title, "Le loup et le renard");
  assert.deepEqual(load()[FIRST].locales.en_US, "The wolf and the fox");
});

test("the community list names the stories no store sells, and wins where both speak", async () => {
  clear();
  await refresh(stores().fetchText);
  assert.equal(load()[FOURTH].title, "Le géant");
  assert.equal(load()[SECOND].title, "Une histoire du village");
});

test("a name says which list gave it", async () => {
  clear();
  await refresh(stores().fetchText);
  const given = sources();
  assert.equal(given[FIRST], "official");
  assert.equal(given[THIRD], "official");
  assert.equal(given[FOURTH], "community");
  assert.equal(given[FIFTH], undefined);
});

test("a story both lists name stays the story the store sells", async () => {
  clear();
  await refresh(stores().fetchText);
  assert.equal(load()[SECOND].title, "Une histoire du village");
  assert.equal(sources()[SECOND], "official");
});

test("a list read on its own says only what it knows", async () => {
  clear();
  await refresh(stores({ [OFFICIAL_URL]: new Error("no route to the store") }).fetchText);
  assert.equal(sources()[FIRST], undefined);
  assert.equal(sources()[FOURTH], "community");
});

test("a name is given in the language the page is written in", async () => {
  clear();
  await refresh(stores().fetchText);
  assert.equal(names("fr")[FIRST], "Le loup et le renard");
  assert.equal(names("en")[FIRST], "The wolf and the fox");
  // The community list gave this one its title, but the store carries it in German.
  assert.equal(names("de")[SECOND], "Der Wolf");
  assert.equal(names("fr")[SECOND], "Une histoire du village");
  assert.equal(names("de")[THIRD], "Der Rabe");
  // A language the stores do not carry takes the title they list first.
  assert.equal(names("zh")[FIRST], "Le loup et le renard");
  assert.equal(names("zh")[THIRD], "Der Rabe");
  assert.equal(names(undefined)[FIRST], "Le loup et le renard");
});

test("a store that cannot be reached keeps the names it gave before", async () => {
  clear();
  await refresh(stores().fetchText);
  const broken = stores({ [OFFICIAL_URL]: new Error("no route to the store") });
  assert.deepEqual(await refresh(broken.fetchText), { official: 0, community: 2 });
  assert.equal(load()[FIRST].title, "Le loup et le renard");
  assert.equal(load()[FOURTH].title, "Le géant");
});

test("a store that answers with nothing of its own keeps the names too", async () => {
  clear();
  await refresh(stores().fetchText);
  const empty = stores({ [COMMUNITY_URL]: {} });
  assert.deepEqual(await refresh(empty.fetchText), { official: 3, community: 0 });
  assert.equal(load()[FOURTH].title, "Le géant");
});

test("a run that answered nothing writes nothing, so the next start asks again", async () => {
  clear();
  const down = stores({ [TOKEN_URL]: new Error("no route"), [COMMUNITY_URL]: new Error("no route") });
  assert.deepEqual(await refresh(down.fetchText), { official: 0, community: 0 });
  assert.deepEqual(count(), [0, ""]);
  assert.equal(held.size, 0);
});

test("the lists are read once, and only when the browser holds nothing", async () => {
  clear();
  const first = stores();
  assert.deepEqual(await ensure(first.fetchText), { official: 3, community: 2 });
  const again = stores();
  assert.equal(await ensure(again.fetchText), null);
  assert.equal(again.asked.length, 0);
  // Asked for, they are read again even when they are already held.
  assert.deepEqual((await refresh(stores().fetchText)).official, 3);
});

test("a copy read less than three days ago is kept", async () => {
  clear();
  assert.deepEqual(await ensure(stores().fetchText), { official: 3, community: 2 });
  age(2);
  const again = stores();
  assert.equal(await ensure(again.fetchText), null);
  assert.equal(again.asked.length, 0);
});

test("a copy more than three days old is read again", async () => {
  clear();
  await ensure(stores().fetchText);
  age(4);
  assert.deepEqual(await ensure(stores().fetchText), { official: 3, community: 2 });
  assert.equal(count()[0], 4);
});

test("the stamp says when the lists were last read", async () => {
  clear();
  await refresh(stores().fetchText);
  const [total, written] = count();
  assert.equal(total, 4);
  assert.match(written, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
});

test("a blocked localStorage only costs the names it held", async () => {
  clear();
  const blocked = new Map();
  globalThis.localStorage = {
    getItem: () => {
      throw new Error("storage is blocked");
    },
    setItem: () => {
      throw new Error("storage is full");
    },
  };
  try {
    assert.deepEqual(await refresh(stores().fetchText), { official: 3, community: 2 });
    assert.deepEqual(load(), {});
    assert.deepEqual(names("fr"), {});
    assert.deepEqual(await ensure(stores().fetchText), { official: 3, community: 2 });
  } finally {
    globalThis.localStorage = {
      getItem: (key) => (blocked.has(key) ? blocked.get(key) : null),
      setItem: (key, value) => {
        blocked.set(key, String(value));
      },
    };
  }
});

test("the lists this page reads are the ones the app reads", () => {
  assert.deepEqual(SOURCES, ["official", "community"]);
});
