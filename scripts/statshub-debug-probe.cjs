// Checks that Playwright can still attach to the dedicated StatsHub Opera.
// After Windows sleep the debugger can answer /json/version yet hang every
// attach. Three failed attaches in a row ask the launcher to restart Opera.
// Exit codes: 0 attach ok, 10 failed (skip this run), 20 failed 3 times (restart), 1 bad input.
const fs=require('node:fs');
const THRESHOLD=3;

async function probe(connect,endpoint,timeoutMs){
  let timer;
  const limit=new Promise(resolve=>{timer=setTimeout(()=>resolve(null),timeoutMs)});
  try{
    const b=await Promise.race([connect(endpoint,{timeout:timeoutMs}),limit]);
    if(!b)return false;
    await Promise.race([b.close().catch(()=>{}),new Promise(r=>setTimeout(r,2000))]);
    return true;
  }catch{return false}
  finally{clearTimeout(timer)}
}

function decide(state,ok,now){
  if(ok)return {state:{failures:0,lastOk:now},action:'ok'};
  const failures=(Number(state&&state.failures)||0)+1;
  return {state:{...state,failures,lastFail:now},action:failures>=THRESHOLD?'restart':'skip'};
}

function localEndpoint(value){
  let u;try{u=new URL(value)}catch{return null}
  if(u.protocol!=='ws:'||!['127.0.0.1','[::1]','localhost'].includes(u.hostname)||u.port!=='9222'
     ||!/^\/devtools\/browser\/[a-z0-9-]+$/i.test(u.pathname)||u.username||u.password||u.search||u.hash)return null;
  return u.href;
}

function readState(file){try{return JSON.parse(fs.readFileSync(file,'utf8'))}catch{return {}}}

async function run({connect,endpoint,stateFile,timeoutMs=8000,now=()=>new Date().toISOString()}){
  const url=localEndpoint(endpoint);
  if(!url)return {code:1,action:'invalid'};
  const ok=await probe(connect,url,timeoutMs);
  const r=decide(readState(stateFile),ok,now());
  const tmp=stateFile+'.tmp';
  fs.writeFileSync(tmp,JSON.stringify(r.state));fs.renameSync(tmp,stateFile);
  return {code:r.action==='ok'?0:r.action==='restart'?20:10,action:r.action,failures:r.state.failures};
}

module.exports={probe,decide,run,THRESHOLD};
if(require.main===module){
  const [endpoint,stateFile]=process.argv.slice(2);
  const {chromium}=require('playwright-core');
  run({connect:(e,o)=>chromium.connectOverCDP(e,o),endpoint,stateFile})
    .then(r=>{console.log(JSON.stringify(r));process.exit(r.code)})
    .catch(()=>{console.log('{"action":"error"}');process.exit(10)});
}
