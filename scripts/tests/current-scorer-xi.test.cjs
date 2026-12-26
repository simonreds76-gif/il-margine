const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");

// Supply the server-only imports for the plain Node test runner.
const load = Module._load;
Module._load = function(id, ...args) {
  if (id === "server-only") return {};
  if (id === "@/data/football-fixture-scorer-model.json") return [];
  if (id === "./football-research-links") return {researchNameKey:s=>s.toLowerCase()};
  return load.call(this,id,...args);
};
const fs = require("node:fs");
const ts = require("typescript");
const file = require.resolve("../../src/lib/fixture-scorer-model.ts");
const projection = new Module(file,module);
try {
  projection._compile(ts.transpileModule(fs.readFileSync(file,"utf8"), {
    compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022},
  }).outputText,file);
} finally { Module._load=load; }
const {liveScorerForecast}=projection.exports;
const checked="2026-12-04T01:05:00Z", generated="2026-12-04T01:06:00Z", published="2026-12-04T01:07:00Z";
function fixture() {
  const teams=["Bologna","Roma"].map(club => ({
    name:club,formation:"",lineupComplete:true,activePenaltyTaker:null,
    players:Array.from({length:11},(_,i)=>({name:club+" "+i,role:i?"D":"GK",modelProbability:i ? .1 : null,
      modelGeneratedAt:generated,pricingStatus:"available",penaltyActive:false}))
  }));
  const selected=teams.map(t=>({club:t.name,status:"expected",formation:null,taker:null,rank:null,hierarchy:[],
    players:t.players,playerNames:t.players.map(p=>p.name),identity:name=>name}));
  return {board:{league:"serie-a",kickoffUtc:"2026-12-04T19:45:00Z",lineupStatus:"expected",teams},selected};
}
const run=({board,selected})=>liveScorerForecast(board,published,selected,checked,Date.parse(published));
test("a complete current XI may carry its own prices with no known formation",()=>{
  const result=run(fixture());
  assert.ok(result);
  assert.equal(result.teams.flatMap(t=>t.players).filter(p=>p.probability).length,20);
  assert.ok(result.teams.every(t=>t.formation===null));
});
test("a stale shape, substitution, changed status, or earlier price invalidates the pair",()=>{
  for (const change of [
    r=>r.selected[0].formation="3-4-2-1",r=>r.board.teams[1].formation="4-4-2",
    r=>r.selected[1].playerNames[7]="Another player",r=>r.selected[0].status="confirmed",
    r=>r.board.teams[0].players[4].modelGeneratedAt="2026-12-04T01:04:59Z",
  ]) {
    const row=fixture();change(row);assert.equal(run(row),null);
  }
});
test("a penalty taker our guide does not name holds that player only, not the whole match",()=>{
  // Leeds v Villa, 26 Dec 2026: the model had no Leeds taker, the guide had one, and all 20 prices vanished.
  const row=fixture();
  const [home,away]=row.board.teams;
  home.players[2].penaltyActive=true;home.activePenaltyTaker=home.players[2].name;
  row.selected[1].taker=away.players[9].name;
  const result=run(row);
  assert.ok(result);
  const players=result.teams.flatMap(t=>t.players);
  assert.equal(players.filter(p=>p.probability).length,20);
  assert.deepEqual(players.filter(p=>p.penaltyUnsupported).map(p=>p.name),[home.players[2].name]);
});
test("nobody is held when the model and the guide name the same taker",()=>{
  const row=fixture(), team=row.board.teams[0];
  team.players[2].penaltyActive=true;team.activePenaltyTaker=team.players[2].name;row.selected[0].taker=team.players[2].name;
  assert.equal(run(row).teams.flatMap(t=>t.players).filter(p=>p.penaltyUnsupported).length,0);
});
test("a guide spelling the squad data does not know is settled by our player ID",()=>{
  // Hull, 26 Dec 2026: "Oli" McBurnie in the guide, "Oliver" in the squad, so nobody could be marked.
  const source=fs.readFileSync("src/components/fair-odds-lab/lineup-penalty.ts","utf8");
  assert.match(source,/takerMatcher\(club\.name, guide\.href/);
  assert.match(source,/twins\.length === 1/);
});
