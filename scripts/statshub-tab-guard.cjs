'use strict';
// Only the Windows launcher invokes the CLI, after verifying the dedicated profile owns the listener.
const origin='https://www.statshub.com';
const alertThreshold=5, stopThreshold=10;
const blankPage=/^(?:about:(?:blank|newtab)|(?:chrome|opera):\/\/(?:newtab|new-tab-page|startpage)\/?)$/i;
function localEndpoint(value){
 let u;try{u=new URL(value)}catch{throw Error('TAB_GUARD_DEBUG')}
 if(u.protocol!=='ws:'||!['127.0.0.1','[::1]','localhost'].includes(u.hostname)||u.port!=='9222'||
    u.username||u.password||u.search||u.hash||!/^\/devtools\/browser\/[A-Za-z0-9_-]+$/.test(u.pathname))throw Error('TAB_GUARD_DEBUG');
 return u.href;
}
function classify(tab){
 if(typeof tab.url==='string'&&blankPage.test(tab.url))return 'blank';
 let u;try{u=new URL(tab.url)}catch{return ''}
 if(u.origin!==origin)return '';
// StatsHub moved the Prop Screener to /prop-finder/hit-rates on 17 Dec 2026; the old address redirects.
 const propPages=['/prop-screener','/prop-finder/hit-rates'];
 if(propPages.includes(u.pathname)){
  if(u.searchParams.get('_ilmargine_fixture')==='1')return 'fixture';
  if(u.searchParams.get('_ilmargine_props')==='1')return 'daily';
  if(!u.search&&!u.hash)return 'anchor';
 }
 if(u.pathname==='/team-screener'&&u.searchParams.get('_ilmargine_team_screener')==='1')return 'daily';
 if(u.pathname==='/value-bets-v2'){
  if(u.searchParams.get('_ilmargine_valuebets')==='1')return 'daily';
  if(!u.hash&&u.searchParams.size===2&&u.searchParams.get('when')==='24h'&&u.searchParams.get('act')==='1')return 'daily';
 }
 return '';
}
async function sweepTabs(browser,preserve=''){
 const before=(await browser.list()).filter(t=>t.type==='page');
 const anchors=before.filter(t=>classify(t)==='anchor');
 const keep=anchors.find(t=>t.attached)||anchors[0];
 let closed=0;
 for(const t of before){
  if(t.attached||t===keep)continue;
  const group=classify(t);
  if(group&&group!==preserve){
   try{if(await browser.close(t.targetId))closed++;}catch{/* recount and alert below */}
  }
 }
 const remaining=(await browser.list()).filter(t=>t.type==='page').length;
 return {before:before.length,closed,remaining,overLimit:remaining>alertThreshold,stopCapture:remaining>stopThreshold};
}
async function withCaptureTab(ctx,url,action,{waitUntil='commit',timeout=20000}={}){
 const page=await ctx.newPage();
 let failed=false;
 try{
  await page.goto(url,{waitUntil,timeout});
  return await action(page);
 }catch(e){failed=true;throw e}
 finally{
  let timer;
  try{
   await Promise.race([page.close(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('TAB_GUARD_CLOSE_FAILED')),5000)})]);
  }catch{
   // Do not hide the original capture error. The launcher also checks cleanup after exit.
   if(!failed)throw Error('TAB_GUARD_CLOSE_FAILED');
  }finally{clearTimeout(timer)}
 }
}
async function localBrowser(endpoint){
 const ws=new WebSocket(localEndpoint(endpoint)), pending=new Map();
 let seq=0;
 const abort=()=>{for(const p of pending.values())p(null);pending.clear()};
 try{
  await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('TAB_GUARD_DEBUG')),5000);
   ws.addEventListener('open',()=>{clearTimeout(timer);resolve()},{once:true});
   ws.addEventListener('error',()=>{clearTimeout(timer);reject(Error('TAB_GUARD_DEBUG'))},{once:true});
   ws.addEventListener('close',()=>{clearTimeout(timer);reject(Error('TAB_GUARD_DEBUG'));abort()},{once:true});
  });
  ws.addEventListener('message',event=>{
   let msg;try{msg=JSON.parse(event.data)}catch{return}
   const finish=pending.get(msg.id);
   if(finish){pending.delete(msg.id);finish(msg)}
  });
 }catch(e){ws.close();throw e}
 const send=(method,params={})=>new Promise((resolve,reject)=>{
  const id=++seq;
  const finish=msg=>{clearTimeout(timer);if(!msg||msg.error)reject(Error('TAB_GUARD_DEBUG'));else resolve(msg.result)};
  const timer=setTimeout(()=>{pending.delete(id);finish(null)},3500);
  pending.set(id,finish);
  try{ws.send(JSON.stringify({id,method,params}))}catch{pending.delete(id);finish(null)}
 });
 return {
  list:async()=>(await send('Target.getTargets')).targetInfos,
  close:async targetId=>(await send('Target.closeTarget',{targetId})).success===true,
  disconnect:()=>ws.close(),
 };
}
async function main(){
 if(process.env.STATSHUB_CAPTURE_LOCKED!=='1'||process.env.STATSHUB_OWNED_OPERA!=='0')throw Error('TAB_GUARD_NOT_LAUNCHER');
 const preserve=process.argv[2]||'';
 if(!['','daily','fixture'].includes(preserve))throw Error('TAB_GUARD_KIND');
 const b=await localBrowser(process.env.STATSHUB_LOCAL_DEBUG);
 try{
  const summary=await sweepTabs(b,preserve);
  console.log(JSON.stringify(summary));
  if(summary.stopCapture)process.exitCode=20;
 }finally{b.disconnect()}
}
if(require.main===module)main().catch(e=>{
 console.error(e.message==='TAB_GUARD_NOT_LAUNCHER'?'TAB_GUARD_NOT_LAUNCHER':'TAB_GUARD_FAILED');
 process.exitCode=21;
});
module.exports={sweepTabs,withCaptureTab,localEndpoint};
