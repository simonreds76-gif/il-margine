import test from "node:test";
import assert from "node:assert/strict";
import { createCipheriv, hkdfSync, randomBytes } from "node:crypto";
import { gzipSync } from "node:zlib";
import { publish, loadSport, loadPair, fileMark, loadRecord, loadSide } from "../../src/lib/odds-drop-store.mjs";

const football = { sport: "football", run: { poll: 17 }, health: {}, moves: [{ sport: "football", home: "hidden team" }] };
const basketball = { sport: "basketball", run: { poll: 17 }, health: {}, moves: [] };
const data = { football, basketball };

function mockStorage(isPublic = false) {
  let file;
  return {
    writes: 0,
    getBucket: async () => ({ data: { public: isPublic } }),
    from() { return this; },
    async upload(name, body, options) {
      assert.equal(options.cacheControl, "0");
      assert.equal(options.upsert, true);
      this.writes++;
      file = body;
      return {};
    },
    async download() { return { data: new Blob([file]) }; },
  };
}
test("private handoff replaces both sports together and verifies the read", async () => {
  const store = mockStorage();
  await publish(store, "test", data);
  assert.equal(store.writes, 1);
  assert.deepEqual(await loadSport(store, "test", "football"), football);
  assert.deepEqual(await loadSport(store, "test", "basketball"), basketball);
  await assert.rejects(loadSport(store, "wrong", "football"));
  const file = (await store.download()).data;
  assert.ok(!(await file.text()).includes("hidden team"));
  store.download = async () => ({ data: new Blob(["invalid"]) });
  await assert.rejects(publish(store, "test", data));
});
test("refuse missing, unknown or public bucket and mixed snapshots", async () => {
  for (const result of [{ data: { public: true } }, { data: {} }, { error: {} }]) {
    const store = mockStorage();
    store.getBucket = async () => result;
    await assert.rejects(publish(store, "test", data));
    await assert.rejects(loadSport(store, "test", "football"));
    assert.equal(store.writes, 0);
  }
  const store = mockStorage();
  await assert.rejects(publish(store, "test", { football, basketball: { ...basketball, run: { poll: 16 } } }));
  await assert.rejects(publish(store, "test", { football, basketball: football }));
  assert.equal(store.writes, 0);
});
test("one read gives both sports, and the label is read without the file", async () => {
  const store = mockStorage();
  await publish(store, "test", data);
  assert.deepEqual(await loadPair(store, "test"), data);
  store.download = async () => assert.fail("the label must not download the file");
  // The single file call says "not found" on the live storage. It must not be used.
  store.info = async () => assert.fail("info is not reliable");
  const listed = (at, eTag, name = "desk-v1.bin") => async (folder, options) => {
    assert.equal(folder, "");
    assert.equal(options.search, "desk-v1.bin");
    return { data: [{ name: "desk-v1.bin.old", updated_at: "x" }, { name, updated_at: at, metadata: { eTag, lastModified: at } }] };
  };
  store.list = listed("t1", "e1");
  const first = await fileMark(store);
  assert.ok(first);
  assert.equal(await fileMark(store), first);
  store.list = listed("t2", "e2");
  assert.notEqual(await fileMark(store), first);
  store.list = listed("t1", "e1", "other.bin");
  assert.equal(await fileMark(store), null);
  store.list = async () => ({ error: {} });
  assert.equal(await fileMark(store), null);
});

// Sealed the way the lab seals it: its own name in the key, IV, tag, then the text.
function sealedRecord(record, secret = "test", name = "paper-record-v1.bin") {
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", hkdfSync("sha256", secret, "odds-drop-private", name, 32), iv);
  const text = Buffer.concat([cipher.update(gzipSync(JSON.stringify(record))), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), text]);
}
const recordStore = (file, isPublic = false) => ({
  asked: [],
  getBucket: async () => ({ data: { public: isPublic } }),
  from() { return this; },
  async download(name) { this.asked.push(name); return file ? { data: new Blob([file]) } : { error: {} }; },
});
const record = { rule: "v2", bets: [{ home: "hidden team", odds: 2.1 }], totals: { test: [], earlier: [] } };

test("the paper record is read from its own sealed file", async () => {
  const store = recordStore(sealedRecord(record));
  assert.deepEqual(await loadRecord(store, "test"), record);
  assert.deepEqual(store.asked, ["paper-record-v1.bin"]);
});
test("no paper record yet is an empty answer, not a failure", async () => {
  assert.equal(await loadRecord(recordStore(null), "test"), null);
});
test("a paper record with the wrong key, the wrong shape or in a public bucket is refused", async () => {
  await assert.rejects(loadRecord(recordStore(sealedRecord(record)), "wrong"));
  await assert.rejects(loadRecord(recordStore(sealedRecord(record, "test", "desk-v1.bin")), "test"));
  await assert.rejects(loadRecord(recordStore(sealedRecord({ bets: "x" })), "test"));
  await assert.rejects(loadRecord(recordStore(sealedRecord(record), true), "test"));
  await assert.rejects(loadRecord(recordStore(sealedRecord(record)), ""));
});
test("corners and cards: opened under their own name, empty when not written yet, refused when wrong", async () => {
  const side = { schema: 1, written: 5, rows: [] };
  const store = recordStore(sealedRecord(side, "test", "side-markets-v1.bin"));
  assert.deepEqual(await loadSide(store, "test"), side);
  assert.deepEqual(store.asked, ["side-markets-v1.bin"]);
  assert.equal(await loadSide(recordStore(null), "test"), null);
  await assert.rejects(loadSide(recordStore(sealedRecord(side)), "test"));
  await assert.rejects(loadSide(recordStore(sealedRecord({ schema: 2 }, "test", "side-markets-v1.bin")), "test"));
  await assert.rejects(loadSide(recordStore(sealedRecord(side, "test", "side-markets-v1.bin"), true), "test"));
});
