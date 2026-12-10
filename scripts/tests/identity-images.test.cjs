const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path'), ts=require('typescript');
require.extensions['.ts']=(mod,file)=>mod._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText,file);
const {imageFor, imageParams}=require('../../src/lib/identity-images.ts');
const {imageResponse,fetchRaster}=require('../../src/lib/football-image-response.ts');
const key='IMP-000001', ver='abc123def456';
const query={kind:'player',id:key,size:96};
const saved={saved:true,version:ver,blocked:false,on_demand:true};
const missing={saved:false,version:null,blocked:false,on_demand:true};
test('imageFor looks up the published metadata when called with just a canonical ID and size',t=>{
  const {IdentityMap}=require('../../src/lib/identity-map.ts');
  t.mock.method(IdentityMap,'load',()=>new IdentityMap({version:1,players:{[key]:{status:'confirmed',image:saved}},clubs:{},leagues:{}}));
  assert.equal(imageFor(query).src,'/api/img/player/'+key+'/96?v='+ver);
});
test('a missing club returns its letter shield and discards markup in its display name',async()=>{
  const d=deps({...missing,label:'North United <script>'});
  const r=await imageResponse({kind:'club',id:'IMC-00001',size:64},'1',{...d,source:async()=>({retryAt:4000000})});
  const svg=await r.text();
  assert.match(svg,/>NU<\/text>/); assert.doesNotMatch(svg,/<script/i);
});
test('valid PNG becomes a square WebP, without upstream metadata or a redirect',async()=>{
  const sharp=require('sharp');
  const png=await sharp({create:{width:25,height:10,channels:4,background:'#446688'}}).png().toBuffer();
  const cfg={origin:'https://example.invalid/img/',kind:'club',native:7};
  const result=await fetchRaster(cfg,async(url,init)=>{
    assert.equal(url.pathname,'/img/team/7/'); assert.equal(init.redirect,'error');assert.ok(init.signal);
    return new Response(png,{headers:{'content-type':'image/png','x-secret':'private'}});
  });
  assert.equal(result.state,'ready');
  const info=await sharp(result.bytes).metadata();
  assert.equal(info.format,'webp');assert.equal(info.width,128);assert.equal(info.height,128);
  for(const [mime,bytes] of [['image/jpeg',png],['image/png',Buffer.from('invalid')]]){
    assert.equal((await fetchRaster(cfg,async()=>new Response(bytes,{headers:{'content-type':mime}}))).state,'temporary');
  }
});
test('fixture artwork requires a unique confirmed player across every supplied side',()=>{
  const {IdentityMap}=require('../../src/lib/identity-map.ts');
  const {createRequire}=require('node:module'),filename=path.resolve(__dirname,'../../src/lib/football-identity-artwork.ts');
  const mod={exports:{}},req=createRequire(filename);
  const js=ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  new Function('module','exports','require',js)(mod,mod.exports,id=>id==='server-only'?{}:req(id));
  const {footballArtwork}=mod.exports;
  const club=id=>({status:'confirmed',name:id,image:missing});
  const person=(club,status='confirmed')=>({name:'Áda',status,clubs:[{club,from:'2026-01-01',to:null,status:'confirmed'}],image:saved});
  const pack={version:1,clubs:{'IMC-00001':club('North'),'IMC-00002':club('South')},leagues:{},players:{[key]:person('IMC-00001')}};
  const opts={kind:'player',name:'Ada',date:'2026-12-10',clubs:['North','South'],size:96};
  const choose=(other={})=>footballArtwork({...opts,...other},new IdentityMap(pack));
  assert.equal(choose(),'/api/img/player/'+key+'/96?v='+ver);
  assert.equal(choose({date:'2025-01-01'}),'/images/placeholder-player.svg');
  assert.equal(choose({clubs:['North','Unknown']}),'/images/placeholder-player.svg');
  pack.players['IMP-000002']=person('IMC-00002');
  pack.players['IMP-000003']=person('IMC-00002');
  assert.equal(choose(),'/images/placeholder-player.svg');
  pack.players={[key]:person('IMC-00001','probable')};
  assert.equal(choose(),'/images/placeholder-player.svg');
});
test('choose versioned saved or on-demand route, blocked or unknown always neutral',()=>{
  assert.deepEqual(imageFor(query,saved),{src:'/api/img/player/IMP-000001/96?v='+ver,placeholder:false});
  assert.equal(imageFor(query,missing).src,'/api/img/player/IMP-000001/96?v=1');
  for(const meta of [null,{...saved,blocked:true},{...missing,on_demand:false}])
    assert.deepEqual(imageFor(query,meta),{src:'/images/placeholder-player.svg',placeholder:true});
  assert.equal(imageParams('club',key,'64'),null);
  assert.equal(imageParams('player',key,'64'),null);
  assert.equal(imageParams('player','../../1','96'),null);
});
function deps(meta=missing){
  return {meta:()=>meta,native:async()=>42,saved:async()=>new Uint8Array([1]),source:async()=>({bytes:new Uint8Array([2])}),
    resize:async bytes=>bytes,now:()=>1000000};
}
test('route authenticates canonical id, applies block before IO, serves local bytes only',async()=>{
  let d=deps(),calls=0; d.source=async()=>{calls++;return {bytes:new Uint8Array([2])}};
  assert.equal((await imageResponse(query,'1',{...d,native:async()=>undefined})).status,404);
  let blocked=await imageResponse(query,'1',{...d,meta:()=>({...saved,blocked:true})});
  assert.match(blocked.headers.get('content-type'),/svg/);
  assert.equal(calls,0);
  let r=await imageResponse(query,ver,{...d,meta:()=>saved});
  assert.deepEqual([...new Uint8Array(await r.arrayBuffer())],[1]);
  assert.equal(calls,0);
  assert.equal(r.headers.get('cdn-cache-control'),'public, max-age=31536000');
  assert.equal(r.headers.get('cache-control'),'public, max-age=86400');
  assert.equal(r.headers.get('location'),null);
  assert.equal((await imageResponse(query,'old',{...d,meta:()=>saved})).status,404);
  r=await imageResponse(query,'1',d);
  assert.equal(calls,1);
});
test('placeholder TTLs respect an absolute deadline across sizes',async()=>{
  const d=deps();
  for(const [time,ttl,browser] of [[1000000,604800,3600],[605799500,0,0]]){
    d.source=async()=>({retryAt:605800000}); d.now=()=>time;
    const r=await imageResponse({...query,size:256},'1',d);
    assert.equal(r.headers.get('cdn-cache-control'),'public, max-age='+ttl);
    assert.equal(r.headers.get('cache-control'),'public, max-age='+browser);
  }
});
test('only explicit missing signal is weekly, invalid upstream responses are temporary',async()=>{
  const cfg={origin:'https://test.invalid/img/',kind:'player',native:42};
  assert.equal((await fetchRaster(cfg,async()=>new Response('',{headers:{'x-image-missing':'1'}}))).state,'missing');
  for(const make of [()=>new Response('',{status:404}),()=>Response.redirect('https://wrong.invalid'),()=>new Response('<svg/>',{headers:{'content-type':'image/svg+xml'}}),()=>new Response('x',{headers:{'content-type':'image/png','content-length':String(2*1024*1024+1)}}),()=>new Response(new Uint8Array(2*1024*1024+1),{headers:{'content-type':'image/png'}}),()=>{throw Error('timeout')}])
    assert.equal((await fetchRaster(cfg,async()=>make())).state,'temporary');
});
