const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const root = path.resolve(__dirname, "../../src");
const load = Module._load;
Module._load = function (id, ...args) {
  if (id === "server-only" || id.endsWith(".css")) return {};
  if (id === "next/image") return "img";
  return load.call(this, id.startsWith("@/") ? path.join(root, id.slice(2)) : id, ...args);
};
require.extensions[".tsx"] = require.extensions[".ts"] = (m, p) => m._compile(
  ts.transpileModule(fs.readFileSync(p, "utf8"), {compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
    esModuleInterop: true,
  }}).outputText, p);
const render = (C, props) => renderToStaticMarkup(React.createElement(C, props));
const placeholder = "/images/placeholder-player.svg";
const name = "Tomáš Bobček";

test("missing or blocked player and cached badge-only props use initials", () => {
  const Tips = require("@/components/TipPortraits").default;
  for (const portraits of [[], undefined, [{name, kind:"player", src:placeholder, fallbackSrc:"/club.png"}],
    [{name:"Club", kind:"club", src:"/club.png"}]]) {
    const html = render(Tips, {portraits, playerName:name});
    assert.match(html, />TB</);
    assert.doesNotMatch(html, /<img/);
  }
  assert.match(render(Tips, {portraits:[{name:"Club",kind:"club",src:"/club.png"}]}), /club.png/);
});

test("error and empty inputs give a visible fallback and a new URL can recover", t => {
  const Player = require("@/components/PlayerPortrait").default;
  assert.match(render(Player,{name,size:52}), />TB</);
  assert.match(render(Player,{name:"",size:48}), /<svg/);
  let failed = null;
  t.mock.method(React,"useState", () => [failed, v => {failed=v}]);
  const face = src => Player({name,src,size:52});
  const img = face("/one.webp");
  img.props.onError();
  assert.equal(face("/one.webp").props.children,"TB");
  assert.equal(face("/two.webp").props.src,"/two.webp");
});

test("Atlas choices override automatic hits only for the exact season, club and player", () => {
  const {IdentityMap} = require("@/lib/identity-map");
  const {atlasPortrait} = require("@/lib/football-identity-artwork");
  const id = "IMP-001234";
  const pack = {version:1,players:{},clubs:{},leagues:{},
    atlas_portraits:{"atlas-portrait/2026-27/paris-fc/zabi":id,"atlas-portrait/2026-27/paris-fc/held":null},
    atlas_images:{[id]:{saved:false,on_demand:true,blocked:false}}};
  const map = new IdentityMap(pack);
  assert.equal(atlasPortrait("2026/27","paris-fc","zabi",map),"/api/img/player/IMP-001234/96?v=1");
  assert.equal(map.lookupPublic({kind:"players",id}),null);
  assert.equal(atlasPortrait("2026/27","paris-fc","held",map),placeholder);
  assert.equal(atlasPortrait("2026/28","paris-fc","zabi",map),undefined);
  assert.equal(atlasPortrait("2026/27","other","zabi",map),undefined);
  pack.atlas_images[id].blocked = true;
  assert.equal(atlasPortrait("2026/27","paris-fc","zabi",map),placeholder);
});

test("all football portrait surfaces use the guarded renderer", () => {
  for (const file of ["app/football-atlas/clubs/[club]/ClubForm","components/football-atlas/PlayerPicker",
    ...["DailyPitchBoard","TacticalPitch","FixtureResearchView","LabHitsSection"].map(n=>"components/fair-odds-lab/"+n)]) {
    assert.match(fs.readFileSync(path.join(root,file+".tsx"),"utf8"), /<PlayerPortrait\b/,file);
  }
  for (const file of ["app/tips/[slugId]/page","app/betting-tips/[slugId]/page",
    "components/PropSelectionCard","components/PublicBetsTable","components/TodaysEdge"]) {
    assert.match(fs.readFileSync(path.join(root,file+".tsx"),"utf8"), /<TipPortraits playerName=/,file);
  }
});

test("each saved props record renders a photo or a fallback, including a failed request", {
  skip: !process.env.PROPS_PORTRAIT_REPLAY,
}, () => {
  const { getTipArtwork } = require("@/lib/tip-artwork");
  const Tips = require("@/components/TipPortraits").default;
  const rows = JSON.parse(fs.readFileSync(process.env.PROPS_PORTRAIT_REPLAY, "utf8"));
  const kept = new Set();
  for (const row of rows) {
    const playerName = /^(over|under) \d/i.test(row.player ?? "") && !/^(over|under) \d/i.test(row.selection ?? "")
      ? row.selection : row.player;
    const portraits = getTipArtwork({...row, player:playerName});
    for (const p of portraits) if (p.src?.startsWith("/players/football/")) kept.add(p.src);
    const html = render(Tips,{playerName, portraits});
    assert.match(html, /<img|aria-hidden="true"/, String(row.id));
    assert.match(render(Tips,{playerName, portraits:[]}), /aria-hidden="true"/, String(row.id));
  }
  assert.ok(kept.size <= 49);
});
