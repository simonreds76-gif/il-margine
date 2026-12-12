const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const {renderToStaticMarkup} = require("react-dom/server");
const root = path.resolve(__dirname, "../../src");
const load = Module._load;
let signedIn = true;
process.env.ADMIN_PASSWORD = "preview-only-test";
const token = require("node:crypto").createHmac("sha256",process.env.ADMIN_PASSWORD).update("admin_session").digest("base64url");
Module._load = function(id,...args) {
  if (id === "server-only" || id === "next/cache") return {};
  if (id === "next/headers") return {cookies:async()=>({get:()=>({value:signedIn ? token : ""})})};
  if (id === "@/lib/supabase-server" || id === "@/lib/player-props-telegram")
    return new Proxy({}, {get(){throw Error("Preview must not touch the database or messaging");}});
  return load.call(this,id.startsWith("@/") ? path.join(root,id.slice(2)) : id,...args);
};
require.extensions[".tsx"] = require.extensions[".ts"] = (m,p)=>m._compile(
  ts.transpileModule(fs.readFileSync(p,"utf8"),{compilerOptions:{
    target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true,
  }}).outputText,p);

const packImage={saved:true,blocked:false,version:"0123456789ab"};
const person={name:"Tomáš Bobček",status:"confirmed",image:packImage,clubs:[
  {club:"IMC-00002",from:"2026-12-01",to:null,status:"confirmed"}
]};
function setup(t,players={"IMP-010225":person}) {
  const {IdentityMap}=require("@/lib/identity-map");
  const images=require("@/lib/identity-images");
  const club=name=>({name,status:"confirmed",leagues_seen:["IML-0001"],image:packImage});
  const pack={version:1,leagues:{"IML-0001":{name:"Serie A",country:"Italy",status:"confirmed"}},
    clubs:{"IMC-00001":club("Udinese"),"IMC-00002":club("Frosinone")},players};
  t.mock.method(images,"siteIdentities",()=>players ? new IdentityMap(pack) : null);
  return require("@/app/api/admin/bets/route").GET;
}
const fields={market:"props",category:"seriea",match_date:"2026-12-11",event:"Udinese vs Frosinone",player:"Bobcek"};
const request=(changes={})=>new Request("https://example.test/api/admin/bets?"+new URLSearchParams({...fields,...changes}));
test("authenticated preview resolves the player's own club and ignores supplied IDs", async t=>{
  const get=setup(t);
  signedIn=false;
  try {assert.equal((await get(request())).status,401);} finally {signedIn=true;}
  const res=await get(request({player_identity_id:"IMP-999999"}));
  assert.match(res.headers.get("cache-control"),/no-store/);
  const data=await res.json();
  assert.deepEqual(data,{outcome:"linked",name:"Tomáš Bobček",club:"Frosinone",
    photo:"/api/img/player/IMP-010225/96?v=0123456789ab",badge:"/api/img/club/IMC-00002/64?v=0123456789ab"});
  for(const change of [{player:"Unknown"},{match_date:"2026-10-01"},{market:"tennis"}])
    assert.notEqual((await (await get(request(change))).json()).outcome,"linked");
});
test("no guessing between namesakes",async t=>{
  const get=setup(t,{"IMP-010225":person,"IMP-010226":{...person,name:"Other Bobček"}});
  assert.deepEqual(await (await get(request())).json(),{outcome:"ambiguous"});
});
test("a blocked photo never falls through to an old face", async t=>{
  const get=setup(t,{"IMP-010225":{...person,image:{...packImage,blocked:true}}});
  const data=await (await get(request())).json();
  assert.equal(data.photo,"/images/placeholder-player.svg");
  assert.match(data.badge,/IMC-00002/);
});
test("absent map leaves the form usable",async t=>{
  const get=setup(t,null);
  assert.deepEqual(await (await get(request())).json(),{outcome:"unavailable"});
});
test("both forms preview only complete props and render the two images",()=>{
  const {previewKey,PreviewResult}=require("@/components/AdminPickPreview");
  assert.equal(previewKey({...fields,player:" "}),"");
  assert.equal(previewKey({...fields,market:"tennis"}),"");
  assert.notEqual(previewKey(fields),previewKey({...fields,match_date:"2026-12-15"}));
  const html=renderToStaticMarkup(React.createElement(PreviewResult,{result:{outcome:"linked",name:"Tomáš Bobček",club:"Frosinone",
    photo:"/api/img/player/IMP-010225/96?v=1",badge:"/api/img/club/IMC-00002/64?v=1"}}));
  for(const part of ["Tomáš Bobček","Frosinone","IMP-010225","IMC-00002"]) assert.ok(html.includes(part));
  const page=fs.readFileSync(path.join(root,"app/admin/page.tsx"),"utf8");
  assert.match(page,/<AdminPickPreview pick=\{form\}/);
  assert.match(page,/<AdminPickPreview pick=\{editForm\}/);
});
test("changing player cancels an in-flight preview and hides the previous answer immediately", async t=>{
  const {default:Preview,previewKey}=require("@/components/AdminPickPreview");
  let begin,dispose,complete,updates=0;
  t.mock.method(React,"useState",()=>[{query:previewKey(fields),result:{outcome:"linked",name:"Old"}},()=>{updates++;}]);
  t.mock.method(React,"useEffect",fn=>{dispose=fn();});
  t.mock.method(global,"setTimeout",fn=>{begin=fn;return 1;});
  t.mock.method(global,"clearTimeout",()=>{});
  t.mock.method(global,"fetch",()=>new Promise(resolve=>{complete=resolve;}));
  const pending=Preview({pick:{...fields,player:"Other"}});
  assert.doesNotMatch(renderToStaticMarkup(pending),/Old|<img/);
  const reading=begin();
  dispose();
  complete({ok:true,json:async()=>({outcome:"unmatched"})});
  await reading;
  assert.equal(updates,0);
});
