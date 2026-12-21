const test=require('node:test');const assert=require('node:assert');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {probe,decide,run}=require('../../statshub-debug-probe.cjs');
const ok=async()=>({close:async()=>{}});
const hang=()=>new Promise(()=>{});
const fail=async()=>{throw new Error('timeout')};
const tmp=()=>path.join(fs.mkdtempSync(path.join(os.tmpdir(),'probe-')),'state.json');
const WS='ws://127.0.0.1:9222/devtools/browser/abc';

test('a working debugger passes',async()=>{assert.equal(await probe(ok,WS,50),true)});
test('a refused attach fails',async()=>{assert.equal(await probe(fail,WS,50),false)});
test('a hanging attach fails within the time limit',async()=>{
  const t=Date.now();assert.equal(await probe(hang,WS,80),false);assert.ok(Date.now()-t<1000)});
test('three failed attaches in a row ask for a restart',()=>{
  let s={};const acts=[];
  for(let i=0;i<3;i++){const r=decide(s,false,'t'+i);s=r.state;acts.push(r.action)}
  assert.deepEqual(acts,['skip','skip','restart'])});
test('one good attach clears the count',()=>{
  let r=decide({failures:2},true,'t');assert.equal(r.action,'ok');assert.equal(r.state.failures,0);
  r=decide(r.state,false,'t2');assert.equal(r.action,'skip')});
test('run saves the count between runs and exits 0, 10 or 20',async()=>{
  const f=tmp();const codes=[];
  for(const c of [fail,fail,fail]) codes.push((await run({connect:c,endpoint:WS,stateFile:f,timeoutMs:20})).code);
  assert.deepEqual(codes,[10,10,20]);
  assert.equal((await run({connect:ok,endpoint:WS,stateFile:f,timeoutMs:20})).code,0);
  assert.equal(JSON.parse(fs.readFileSync(f,'utf8')).failures,0)});
test('a damaged state file counts from zero',async()=>{
  const f=tmp();fs.writeFileSync(f,'{bad');
  assert.equal((await run({connect:fail,endpoint:WS,stateFile:f,timeoutMs:20})).code,10)});
test('only the local dedicated debugger is accepted',async()=>{
  for(const bad of ['ws://10.0.0.5:9222/devtools/browser/abc','ws://127.0.0.1:9333/devtools/browser/abc','http://127.0.0.1:9222/devtools/browser/abc','nonsense'])
    assert.equal((await run({connect:ok,endpoint:bad,stateFile:tmp(),timeoutMs:20})).code,1)});
