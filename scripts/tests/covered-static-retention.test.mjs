import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

const root = new URL("../../", import.meta.url);
const directory = new URL("public/football-atlas/covered/", root);
const read = (location) => JSON.parse(fs.readFileSync(new URL(location, root), "utf8"));

test("the covered Atlas retains the current board, its evidence and its history", () => {
  const release = read("src/data/covered-leagues-release.json");
  assert.match(release.version, /^[a-f0-9]{12}$/);
  const prefix = "/football-atlas/covered/";
  assert.equal(release.boardUrl, prefix + "board-" + release.version + ".json");
  assert.equal(release.historyUrl, prefix + "history-" + release.version + ".json");
  const board = read("public" + release.boardUrl);
  assert.equal(board.version, release.version);
  assert.equal(board.evidenceUrl, prefix + "evidence-" + release.version + ".json");
  assert.equal(read("public" + board.evidenceUrl).version, release.version);
  assert.ok(fs.statSync(new URL("public" + release.historyUrl, root)).size > 0);
});

test("the superseded covered Atlas releases removed from production stay retired", () => {
  const retired = ["52f84eca0588", "6d67dae81d03", "c92d20046695"];
  const present = fs.readdirSync(directory).filter((file) =>
    retired.some((version) => file.endsWith("-" + version + ".json")),
  );
  assert.deepEqual(present, []);
});
