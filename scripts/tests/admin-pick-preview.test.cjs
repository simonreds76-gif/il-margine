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

const suggest = async (get, field, q, extra={}) => {
  const res = await get(request({suggest:field,q,...extra}));
  assert.match(res.headers.get("cache-control"),/no-store/);
  return (await res.json()).suggestions;
};
test("admin-only suggestions for either side exclude the opponent, even before choosing the date",async t=>{
  const get=setup(t);
  signedIn=false;
  try {assert.equal((await get(request({suggest:"home",q:"Ud"}))).status,401);} finally {signedIn=true;}
  assert.deepEqual((await suggest(get,"home","uD",{event:"ud vs Frosinone",match_date:""})),
    [{name:"Udinese",badge:"/api/img/club/IMC-00001/64?v=0123456789ab"}]);
  assert.equal((await suggest(get,"away","frO",{event:"Udinese v fro"}))[0].name,"Frosinone");
  assert.deepEqual(await suggest(get,"away","ud",{event:"Udinese vs ud"}),[]);
  for(const category of ["pl","worldcup","other"]) assert.deepEqual(await suggest(get,"home","Ud",{category}),[]);
  assert.deepEqual(await suggest(get,"home","u"),[]);
  assert.deepEqual(await suggest(get,"home","a".repeat(200)),[]);
});
test("fold accents, case, punctuation and scoped aliases and recheck every proposed name on save",async t=>{
  const get=setup(t,{"IMP-010225":{...person,name:"Enzo Fernández",
    spellings:[{text:"E. Fernández",status:"confirmed",club:"IMC-00002"}]},
    "IMP-010226":{...person,name:"Enzo Fernández",clubs:[{...person.clubs[0],club:"IMC-00003"}]},
    "IMP-010227":{...person,name:"Jean-Luc D’Or",image:{...packImage,blocked:true}}});
  for(const q of ["ENZO fer","fernand","enzo fernandez","e. fer"]){
    const rows=await suggest(get,"player",q);
    assert.deepEqual(rows,[{name:"Enzo Fernández",club:"Frosinone",photo:"/api/img/player/IMP-010225/96?v=0123456789ab",badge:"/api/img/club/IMC-00002/64?v=0123456789ab"}]);
    const linked=await (await get(request({player:rows[0].name}))).json();
    assert.equal(linked.outcome,"linked");
    assert.equal(linked.photo,rows[0].photo);
  }
  for(const q of ["jean lu","d'or","dor"])assert.equal((await suggest(get,"player",q))[0].photo,"/images/placeholder-player.svg");
  for(const change of [{match_date:"2026-11-30"},{event:"Udinese vs Udinese"},{event:"Udinese vs Unknown"},{match_date:""}])
    assert.deepEqual(await suggest(get,"player","Enzo",change),[]);
});
test("two dated clubs can both supply a surname, no hidden tie break or oversized response",async t=>{
  const people=Object.fromEntries(Array.from({length:12},(_,i)=>["IMP-"+(100000+i),{...person,
    name:"Name "+i+" Bobček",clubs:[{...person.clubs[0],club:i%2?"IMC-00001":"IMC-00002"}]}]));
  const get=setup(t,people);
  const matches=await suggest(get,"player","BOB");
  assert.equal(matches.length,8);
  assert.equal(new Set(matches.map(x=>x.club)).size,2);
  assert.deepEqual(await suggest(get,"player","bob",{event:"Udinese vs nope"}),[]);
});
test("autocomplete on create and edit preserves the opposite club and keyboard choices",()=>{
  const {default:Input,activeSide,applyChoice,choiceIndex}=require("@/components/AdminPickInput");
  const page=fs.readFileSync(path.join(root,"app/admin/page.tsx"),"utf8");
  for(const pick of ["form","editForm"])for(const field of ["event","player"])
    assert.ok(page.includes('<AdminPickInput pick={'+pick+'} field="'+field+'"'));
  assert.equal(activeSide("Udinese vs Fro",2),"home");
  assert.equal(activeSide("Udinese vs Fro",14),"away");
  assert.equal(activeSide("Paris Saint-Germain",19),"home");
  assert.equal(applyChoice("Ud","home","Udinese"),"Udinese vs ");
  assert.equal(applyChoice("Ud v Roma","home","Udinese"),"Udinese v Roma");
  assert.equal(applyChoice("Udinese - Ro","away","Roma"),"Udinese - Roma");
  assert.equal(applyChoice("enzo fer","player","Enzo Fernández"),"Enzo Fernández");
  assert.equal(choiceIndex(1,-1),0);
  assert.equal(choiceIndex(2,-1),-1);
  assert.equal(choiceIndex(2,1),1);
  const html=market=>renderToStaticMarkup(React.createElement(Input,{pick:{...fields,market},field:"player",onChange:()=>{}}));
  assert.match(html("props"),/role="combobox"/);
  assert.doesNotMatch(html("tennis"),/role="combobox"/);
});

test("club completion for football events never enables player lookup outside props",async t=>{
  const get=setup(t);
  for(const market of ["atg","betbuilders"]){
    assert.equal((await suggest(get,"home","Ud",{market}))[0].name,"Udinese");
    assert.equal(await suggest(get,"player","Bob",{market}),undefined);
  }
  assert.equal(await suggest(get,"home","Ud",{market:"tennis"}),undefined);
});
test("the picker offers reviewed aliases even when absent from the pack, and validates canonical IDs",async()=>{
  const {IdentityMap}=require("@/lib/identity-map");
  const {pickSuggestions}=require("@/lib/admin-pick-suggestions");
  const club={name:"Real Racing Club",status:"confirmed",leagues_seen:["IML-0003"],image:packImage};
  const pack={version:1,leagues:{"IML-0003":{name:"La Liga",country:"Spain",status:"confirmed"}},
    clubs:{"IMC-00784":club},players:{}};
  const query=()=>pickSuggestions(new IdentityMap(pack),new URLSearchParams({
    market:"props",category:"laliga",event:"racing de s",q:"racing de s",suggest:"home"}));
  assert.equal(query()[0].name,club.name);
  pack.clubs={"IMC-00999":club};
  assert.deepEqual(query(),[]);
});
test("an unresolved suggestion request must not submit the form on Enter",()=>{
  const {preventPickSubmit}=require("@/components/AdminPickInput");
  assert.equal(preventPickSubmit("Enter",true),true);
  assert.equal(preventPickSubmit("Enter",false),false);
  assert.equal(preventPickSubmit("Tab",true),false);
});
