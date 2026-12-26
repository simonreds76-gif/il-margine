const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const ts = require("typescript");

// Load the pure TypeScript resolver against the same archive used in production.
require.extensions[".ts"] = (module, file) => {
  const js = ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true},
  });
  module._compile(js.outputText, file);
};
const { reviewArticle, resolveReviewSource } = require("../../src/lib/penalty-review-news.ts");
const { articles } = require("../../data/penalty-news/articles.json");
const club = "/penalty-takers/bundesliga/freiburg";
const incident = { date: "2026-11-29", opponent: "RB Leipzig", player: "Maximilian Eggestein", minute: "43", outcome: "scored" };
const expected = "https://ilmargine.bet/penalty-news/2026-11-29-maximilian-eggestein-5881235-3003322875";

test("Freiburg ticket finds the exact published penalty, including a verified opponent alias", () => {
  assert.equal(resolveReviewSource(articles, club, "", incident), expected);
  assert.equal(resolveReviewSource(articles, club, expected, {...incident, opponent:"RasenBallsport Leipzig"}), expected);
});
test("an unpublished penalty stays unlinked until the exact article arrives", () => {
  const earlier = articles.filter(a => a.date < incident.date);
  assert.equal(resolveReviewSource(earlier, club, "", incident), "");
  assert.equal(reviewArticle(articles, club, "", incident)?.player, incident.player);
  for (const field of ["date", "opponent", "player", "minute", "outcome"]) {
    assert.equal(reviewArticle(articles, club, expected, {...incident, [field]: "wrong"}), undefined, field);
  }
});
test("same-match retakes and wrong supplied sources cannot silently pick one report", () => {
  const a = reviewArticle(articles, club, "", incident);
  assert.equal(reviewArticle([a,{...a, eventId:"other",slug:"other"}], club, "", incident), undefined);
  const grifo = articles.find(a=>a.clubUrl === club && a.player === "Vincenzo Grifo");
  assert.throws(()=>resolveReviewSource(articles, club, "https://ilmargine.bet/penalty-news/"+grifo.slug, incident));
  assert.throws(()=>resolveReviewSource(articles, club, "https://example.org/article"));
  assert.throws(()=>resolveReviewSource(articles, "/penalty-takers/epl/arsenal", expected));
});
test("legacy reviews do not inherit another penalty from the same club", () => {
  const brighton = "/penalty-takers/epl/brighton";
  assert.equal(reviewArticle(articles, brighton, "https://fantasy.premierleague.com/"), undefined);
  assert.equal(reviewArticle(articles, brighton, ""), undefined);
  assert.equal(resolveReviewSource(articles, club, expected), expected);
});
