import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import { gunzipSync, gzipSync } from "node:zlib";

// The private route with a stand-in for the login and the odds, so the test can see
// whether the odds were touched at all.
const calls = [];
const state = { admin: false, scan: 100, fail: false, record: true };
globalThis.deskTest = {
  isAdminSession: async () => state.admin,
  SPORTS: ["football", "basketball"],
  packedList: async (...args) => {
    calls.push(["list", ...args]);
    if (state.fail) throw Error("secret detail");
    return { scan: state.scan, body: gzipSync(JSON.stringify({ sport: args[0], scope: args[1] })), took: { open: 12.3, build: 4.6 } };
  },
  oneMatch: async (...args) => {
    calls.push(["match", ...args]);
    if (state.fail) throw Error("secret detail");
    return args[1] === "gone" ? null : gzipSync(JSON.stringify({ fx: args[1] }));
  },
  paperRecord: async () => {
    calls.push(["record"]);
    if (state.fail) throw Error("secret detail");
    return state.record ? gzipSync(JSON.stringify({ rule: "v2", bets: [] })) : null;
  },
};
const stand = (names) =>
  "data:text/javascript," + encodeURIComponent(names.map((n) => `export const ${n} = globalThis.deskTest.${n};`).join(""));
registerHooks({
  resolve(name, context, next) {
    if (name === "@/lib/admin-auth") return { url: stand(["isAdminSession"]), shortCircuit: true };
    if (name === "@/app/ops/odds-drop-desk/source")
      return { url: stand(["SPORTS", "packedList", "oneMatch", "paperRecord"]), shortCircuit: true };
    return next(name, context);
  },
});
const { GET } = await import("../../api/ops/odds-drop-desk/route.ts");
const get = (query) => GET(new Request("https://desk.test/x?" + query));
const read = async (r) => JSON.parse(gunzipSync(Buffer.from(await r.arrayBuffer())).toString());
const reset = (next) => {
  calls.length = 0;
  Object.assign(state, { admin: true, scan: 100, fail: false, record: true }, next);
};

test("without the admin login nothing is read and nothing is sent", async () => {
  reset({ admin: false });
  for (const query of ["sport=football", "sport=basketball&scope=all", "", "sport=football&fx=football/ev1/5", "record=1"]) {
    const r = await get(query);
    assert.equal(r.status, 404);
    assert.equal(await r.text(), "");
  }
  assert.deepEqual(calls, []);
});
test("answers are never stored on the way", async () => {
  reset();
  for (const query of ["sport=football", "sport=football&fx=a", "sport=tennis"]) {
    const r = await get(query);
    assert.equal(r.headers.get("cache-control"), "private, no-store");
    assert.equal(r.headers.get("x-robots-tag"), "noindex");
  }
});
test("the list: short by default, full when asked, empty answer when nothing is new", async () => {
  reset();
  assert.deepEqual(await read(await get("sport=football")), { sport: "football", scope: "upcoming" });
  assert.deepEqual(await read(await get("sport=basketball&scope=all")), { sport: "basketball", scope: "all" });
  assert.equal((await get("sport=football&have=100")).status, 204);
  assert.equal((await get("sport=football&have=99")).status, 200);
  assert.equal((await get("sport=tennis")).status, 400);
});
test("only a list that is sent says how long the server took", async () => {
  reset();
  assert.equal((await get("sport=football")).headers.get("server-timing"), "open;dur=12, build;dur=5");
  assert.equal((await get("sport=football&have=100")).headers.get("server-timing"), null);
  reset({ admin: false });
  assert.equal((await get("sport=football")).headers.get("server-timing"), null);
});
test("one match, with the scan on screen passed on", async () => {
  reset();
  assert.deepEqual(await read(await get("sport=football&fx=football%2Fev1%2F5&scan=100")), { fx: "football/ev1/5" });
  assert.deepEqual(calls, [["match", "football", "football/ev1/5", 100]]);
  assert.equal((await get("sport=football&fx=gone")).status, 410);
  assert.equal((await get("sport=football&fx=")).status, 400);
  assert.equal((await get("sport=football&fx=" + "x".repeat(301))).status, 400);
});
test("a failure says nothing about its cause", async () => {
  reset({ fail: true });
  for (const query of ["sport=football", "sport=football&fx=a"]) {
    const r = await get(query);
    assert.equal(r.status, 503);
    assert.equal(await r.text(), "");
  }
});
test("the paper record: sent when there is one, an empty answer when there is none yet", async () => {
  reset();
  const r = await get("record=1");
  assert.deepEqual(await read(r), { rule: "v2", bets: [] });
  assert.equal(r.headers.get("cache-control"), "private, no-store");
  assert.deepEqual(calls, [["record"]]);
  reset({ record: false });
  assert.equal((await get("record=1")).status, 204);
  reset({ fail: true });
  const failed = await get("record=1");
  assert.equal(failed.status, 503);
  assert.equal(await failed.text(), "");
});
