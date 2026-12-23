'use strict';
const fs=require('node:fs'), path=require('node:path');
const {chromium}=require('playwright-core');
const {withCaptureTab}=require('./statshub-tab-guard.cjs');
const URL_BOARD='https://www.statshub.com/team-screener';
const SEED_URL=new URL(URL_BOARD);
for(const [k,v] of Object.entries({_ilmargine_team_screener:'1',minOdds:'1.01',minHit:'0',oppMinHit:'0',page:'1'}))SEED_URL.searchParams.set(k,v);

function responseAt(response,offset){
 const u=new URL(response.url());
 const minOdds=u.searchParams.get('minOdds');
 return u.origin===SEED_URL.origin && u.pathname==='/api/props/team-screener'
 && +(u.searchParams.get('offset')||0)===offset
 && minOdds!==null && Math.abs(Number(minOdds)-1.01)<0.000001;
}
async function pageResponse(p,page,offset,trigger,timeout=20000){
 // Attach before the action: the board can send its initial response during navigation.
 // Handle rejection immediately if navigation or the pagination button fails first.
 const pending=p.waitForResponse(r=>responseAt(r,offset),{timeout}).then(
  response=>({response}),error=>({error})
 );
 try{await trigger();}catch{throw Error('TEAM_PAGE_'+page+'_ACTION_FAILED');}
 const {response,error}=await pending;
 if(error)throw Error('TEAM_PAGE_'+page+(error.name==='TimeoutError'?'_RESPONSE_TIMEOUT':'_RESPONSE_FAILED'));
 return response;
}
function assertResponse(data,fields){
 if (!Array.isArray(data?.data)||!data.pagination) throw Error('TEAM_UNEXPECTED_SCHEMA');
 function scan(v,d=0){
  if(d>20)throw Error('TEAM_SCHEMA_DEPTH');
  if(!v||typeof v!=='object'){ if(typeof v==='string'&&(/\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b/.test(v)||/[?&](?:token|api_key|access_token|session)=/i.test(v)))throw Error('TEAM_UNSAFE_PAYLOAD');return; }
  for(const [k,x] of Object.entries(v)){
   if(/^(?:access_?token|refresh_?token|csrf_?token|session_?id|cookies?|authorization|api_?key|password|email|account_?id|user_?id)$/i.test(k))throw Error('TEAM_UNSAFE_FIELD');
   if(x!=null && /(?:age|seenat|updatedat|timestamp|lastupdate|changedat|fetchedat|pricedat|recordedat)/i.test(k)&& !/^(?:id|eventTimestamp|page|totalPages|pageSize|currentPage|hasNextPage|hasPreviousPage|marketName)$/i.test(k)) fields.add(k);
   scan(x,d+1);
  }
 }
 scan(data);
}
async function capture(browser){
 const ctx=browser.contexts()[0];
 if(!ctx)throw Error('TEAM_SESSION_MISSING');
 const priority=require('./capture-priority.cjs').forContext(ctx,process.env.STATSHUB_PRIORITY_KIND,'team-screener');
 if(priority)await priority();
 return withCaptureTab(ctx,'about:blank',async p=>{
  // StatsHub can be slow around 22:00 (20 and 21 Dec). Each page gets 45 s and up to
  // three loads, 15 s apart; retries open that page directly by its number.
  // A stuck Next button (22:01 on 22 Dec) gets the same fallback.
  const pause=Number(process.env.TEAM_SEED_RETRY_PAUSE_MS??15000);
  async function load(page,offset,first){
   const direct=()=>{const u=new URL(SEED_URL);u.searchParams.set('page',String(page));return p.goto(u.href,{waitUntil:'domcontentloaded',timeout:45000});};
   for(let attempt=1;;attempt++){
    try{return await pageResponse(p,page,offset,attempt===1?first:direct,45000);}
    catch(e){if(attempt>=3||!/_(?:RESPONSE_TIMEOUT|ACTION_FAILED)$/.test(e.message))throw e;await new Promise(f=>setTimeout(f,pause));}
   }
  }
  let r=await load(1,0,()=>p.goto(SEED_URL.href,{waitUntil:'domcontentloaded',timeout:45000}));
  // Collapsed filters keep the range input mounted outside the accessibility tree.
  const min=p.getByRole('slider',{name:'Odds min',exact:true,includeHidden:true});
  if(Number(await min.inputValue())!==1.01)throw Error('TEAM_MIN_NOT_SET');
  const ranges=await p.locator('input[type=range]').evaluateAll(ns=>ns.map(n=>[n.getAttribute('aria-label'),Number(n.value)]));
  for(const [k,v] of ranges) if(k?.match(/hit rate.*min/i)&&v!==0) throw Error('TEAM_HIT_RATE_NOT_ZERO');
  if(!ranges.some(([k])=>/opponent hit rate.*min/i.test(k)))throw Error('TEAM_OPPONENT_FILTER_UNVERIFIED');
  let advertised, offset=0, pages=[], duplicates=0, totals=[], rows=[], ids=new Set(), fields=new Set(), counts={};
  const start=new Date().toISOString();
  for(let page=1;page<=60;page++){
   if(!r.ok())throw Error('TEAM_HTTP_'+r.status());
   const body=await r.text();
   const at=new Date().toISOString(), z=JSON.parse(body);
   assertResponse(z,fields);
   if(+z.pagination.currentPage!==page)throw Error('TEAM_PAGE_NOT_SEQUENTIAL');
   const ct=Number(z.pagination.totalCount);
   if(!Number.isInteger(ct)||ct<1)throw Error('TEAM_TOTAL_INVALID');
   if(advertised===undefined)advertised=ct;
   totals.push(ct);
   const u=new URL(r.url());
   if([...u.searchParams.entries()].some(([k,v])=>/min.*hit|hit.*min/i.test(k)&&Number(v)!==0))throw Error('TEAM_HIT_RATE_REQUEST_FILTERED');
   const limit=+(u.searchParams.get('limit')||250);
   pages.push({page,captured_at:at,raw_response:body});
   for(const v of z.data){
    const id=String(v.id??'');if(!id)throw Error('TEAM_NO_ID');if(ids.has(id)){duplicates++;continue;}
    ids.add(id);
    if(!v.eventId||!v.eventTimestamp||!v.leagueName||!v.statType||!v.teamId||!v.oddsType||v.line==null||!Array.isArray(v.bookmakers)||!v.bookmakers.length)throw Error('TEAM_REQUIRED_FIELD_MISSING');
    rows.push(v);
    const league=(counts[v.leagueName]??={});league[v.statDisplay||v.statType]=(league[v.statDisplay||v.statType]||0)+1;
   }
   if(priority)await priority();
   if(!z.pagination.hasNextPage){return {schema_version:1,price_timestamp_note:'Capture time only. The source responses do not provide a per-price timestamp or price age.',kind:'statshub-team-screener',source:URL_BOARD,captured_at:start,completed_at:new Date().toISOString(),minimum_odds:1.01,minimum_hit_rate:0,advertised_count:advertised,advertised_counts:totals,duplicates,row_count:rows.length,complete:duplicates===0&&totals.every(n=>n===rows.length),market_type_counts:Object.fromEntries([...new Set(rows.map(v=>v.statDisplay||v.statType))].sort().map(k=>[k,rows.filter(v=>(v.statDisplay||v.statType)===k).length])),league_market_counts:counts,seen_fields:[...fields].sort(),book_odds_shape:Object.fromEntries(Object.entries(rows[0].bookmakers[0].odds||{}).map(([k,x])=>[k,x&&typeof x==='object'?Object.keys(x):typeof x])),pages};}
   offset+=limit;
   r=await load(page+1,offset,()=>p.getByRole('button',{name:'Next page',exact:true}).click({timeout:10000}));
   await new Promise(resolve=>setTimeout(resolve,1200));
  }
  throw Error('TEAM_PAGE_LIMIT');
 },{waitUntil:'domcontentloaded',timeout:20000});
}
function ownedEndpoint(value){
 let u;
 try{u=new URL(value);}catch{throw Error('TEAM_DEBUG_ENDPOINT_INVALID');}
 if(u.protocol!=='ws:'||!['127.0.0.1','[::1]','localhost'].includes(u.hostname)
    ||u.port!=='9222'||!/^\/devtools\/browser\/[a-z0-9-]+$/i.test(u.pathname)
    ||u.username||u.password||u.search||u.hash)throw Error('TEAM_DEBUG_ENDPOINT_INVALID');
 return u.href;
}
async function main(){
 // The launcher checks that the debugger belongs to the dedicated Opera.
 // Use that address directly, as the other capture jobs do.
 const endpoint=ownedEndpoint(process.env.STATSHUB_LOCAL_DEBUG);
 const b=await chromium.connectOverCDP(endpoint,{timeout:14000});
 try{
  const z=await capture(b);
  const iso=z.captured_at, name=iso.slice(0,10)+'-'+iso.slice(11,16).replace(':','')+'.json';
  const dir=path.join(__dirname,'team-screener-outbox');fs.mkdirSync(dir,{recursive:true});
  const output=path.join(dir,name);fs.writeFileSync(output,JSON.stringify(z)+'\n',{flag:'wx'});
  const {pages,league_market_counts,...summary}=z;
  console.log(JSON.stringify({...summary,league_market_counts,pages:pages.length,file:name,bytes:fs.statSync(output).size}));
 }finally{await b.close();}
}
if(require.main===module)main().catch(e=>{console.error(String(e.message).split('\n')[0]);process.exitCode=1;});
module.exports={responseAt,assertResponse,capture};
