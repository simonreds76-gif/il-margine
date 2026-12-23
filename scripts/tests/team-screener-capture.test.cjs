'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const file = process.env.TEAM_SCREENER_TEST_SOURCE || path.join(__dirname, '..', 'team-screener-capture.cjs');
const base = 'https://www.statshub.com';
function mock({clickFails=0, failPage, failTimes, filtered, sliders=[{name:'Odds min',value:'1.01'}]}={}) {
  let clickTimeout, failed=0, seeds=0, loads={}, waiter, openedURL, observedURL, nextClicks=0, homes=0, closed=false, late=false;
  const emit = (page, minOdds='1.01') => {
    if (page===1) seeds++;
    loads[page]=(loads[page]||0)+1;
    if (page===failPage && (failTimes===undefined || failed++<failTimes)) { waiter?.reject(Object.assign(new Error('simulated response timeout'),{name:'TimeoutError'})); return; }
    if (!waiter) { late=true; return; }
    const url=base+'/api/props/team-screener?limit=1&offset='+(page-1)+'&minOdds='+minOdds+(filtered?'&minOpponentHitRateL10=5':'');
    const obj={data:[{id:String(page),eventId:'e',eventTimestamp:'2026-12-20', leagueName:'test',statType:'shots',teamId:'team',oddsType:'over',line:1.5,bookmakers:[{odds:{}}]}],pagination:{currentPage:page,totalCount:2,hasNextPage:page===1}};
    const response={url:()=>url,ok:()=>true,text:async()=>JSON.stringify(obj)};
    if (waiter.predicate(response)) waiter.resolve(response);
    else waiter.reject(Object.assign(new Error('simulated response timeout'),{name:'TimeoutError'}));
  };
  const p={
    goto:async url=>{observedURL=url;if(url.startsWith(base)){const q=new URL(url).searchParams;emit(Number(q.get('page')||1),q.get('minOdds')||'1.40');}},
    waitForResponse(predicate){return new Promise((resolve,reject)=>{waiter={predicate,resolve,reject};});},
    locator(selector){return selector==='input[type=range]'?{evaluateAll:async()=>[['Opponent hit rate min',0],['Hit rate min',0]]}:{first:()=>({waitFor:async()=>{}})};},
    getByRole(role,options){
      if(role!=='slider')return {click:async options=>{nextClicks++;clickTimeout=options?.timeout;if(clickFails-->0)throw new Error('locator.click: Timeout exceeded');emit(2);}};
      return {
        press:async()=>{homes++; if(waiter)waiter.reject(Object.assign(new Error('slider value set without a page response'),{name:'TimeoutError'}));},
        inputValue:async()=>{
          const matches=sliders.filter(s=>s.name===options.name && (!s.hidden || options.includeHidden));
          if(!matches.length)throw Error('locator.inputValue: Timeout 30000ms exceeded');
          assert.equal(matches.length,1);
          return matches[0].value;
        }
      };
    }
  };
  const mod={exports:{}};
  function requireMock(name) {
    if(name==='playwright-core')return {};
    if(name==='./capture-priority.cjs')return {forContext:()=>null};
    if(name==='./statshub-tab-guard.cjs')return {withCaptureTab:async(ctx,url,action)=>{
      openedURL=url;try{await p.goto(url);return await action(p);}finally{closed=true;}
    }};
    return require(name);
  }
  vm.runInNewContext(fs.readFileSync(file,'utf8'),{require:requireMock,module:mod,process:{env:{TEAM_SEED_RETRY_PAUSE_MS:'0'}},URL,setTimeout,Date});
  return {run:()=>mod.exports.capture({contexts:()=>[{}]}),responseAt:mod.exports.responseAt,details:()=>({openedURL,observedURL,nextClicks,homes,closed,late,seeds,loads,clickTimeout})};
}

test('observes first filtered response before navigation; never presses the odds slider',async()=>{
  const m=mock();
  const result=await m.run();
  assert.equal(result.complete,true);
  assert.equal(result.row_count,2);
  assert.equal(result.pages.length,2);
  assert.equal(m.details().openedURL,'about:blank');
  const u=new URL(m.details().observedURL);
  assert.equal(u.searchParams.get('minOdds'),'1.01');
  assert.equal(u.searchParams.get('minHit'),'0');
  assert.equal(u.searchParams.get('oppMinHit'),'0');
  assert.equal(m.details().homes,0);
  assert.equal(m.details().nextClicks,1);
  assert.equal(m.details().closed,true);
  assert.equal(m.details().late,false);
});
test('reads the minimum in collapsed filters and still rejects the wrong value',async()=>{
  // Sanitised Team Screener range inputs at 1126 x 754. Neither had a layout box.
  const sliders=[
    {name:'Odds min',value:'1.01',hidden:true},
    {name:'Odds max',value:'9.96',hidden:true}
  ];
  const m=mock({sliders});
  assert.equal((await m.run()).complete,true);
  assert.equal(m.details().homes,0);
  const wrong=mock({sliders:[{...sliders[0],value:'1.40'},sliders[1]]});
  await assert.rejects(wrong.run(),/TEAM_MIN_NOT_SET/);
  assert.equal(wrong.details().nextClicks,0);
  assert.equal(wrong.details().closed,true);
});
test('rejects missing or wrong initial minimum rather than accepting a default view',()=>{
  const {responseAt:f}=mock();
  function r(query){return {url:()=>base+'/api/props/team-screener?'+query};}
  assert.equal(f(r('offset=0'),0),false);
  assert.equal(f(r('offset=0&minOdds=1.40'),0),false);
  assert.equal(f(r('offset=0&minOdds=1.01'),0),true);
  assert.equal(f(r('offset=2&minOdds=1.01'),0),false);
});
test('distinguishes seed and pagination timeouts, and closes only the managed tab',async()=>{
  for(const p of [1,2]){
    const m=mock({failPage:p});
    await assert.rejects(m.run(),new RegExp('TEAM_PAGE_'+p+'_RESPONSE_TIMEOUT'));
    assert.equal(m.details().closed,true);
  }
});
test('retries a slow first page up to three times before giving up',async()=>{
  const once=mock({failPage:1,failTimes:1});
  const z=await once.run();
  assert.equal(z.row_count,2);
  assert.equal(once.details().seeds,2);
  const twice=mock({failPage:1,failTimes:2});
  assert.equal((await twice.run()).row_count,2);
  assert.equal(twice.details().seeds,3);
  const always=mock({failPage:1});
  await assert.rejects(always.run(),/TEAM_PAGE_1_RESPONSE_TIMEOUT/);
  assert.equal(always.details().seeds,3);
});
test('a slow later page is reloaded by its page number instead of failing the run',async()=>{
  const m=mock({failPage:2,failTimes:1});
  const z=await m.run();
  assert.equal(z.row_count,2);
  assert.equal(m.details().loads[2],2);
  assert.match(m.details().observedURL,/[?&]page=2(&|$)/);
  assert.match(m.details().observedURL,/minOdds=1\.01/);
  const always=mock({failPage:2});
  await assert.rejects(always.run(),/TEAM_PAGE_2_RESPONSE_TIMEOUT/);
  assert.equal(always.details().loads[2],3);
});
test('a Next button that cannot be clicked falls back to opening the page directly',async()=>{
  const m=mock({clickFails:1});
  const z=await m.run();
  assert.equal(z.row_count,2);
  assert.equal(z.complete,true);
  assert.equal(m.details().nextClicks,1);
  assert.match(m.details().observedURL,/[?&]page=2(&|$)/);
  assert.equal(m.details().clickTimeout,10000);
});
test('fails closed if the request actually applies a positive hit-rate minimum',async()=>{
  const m=mock({filtered:true});
  await assert.rejects(m.run(),/TEAM_HIT_RATE_REQUEST_FILTERED/);
});

function runEntryPoint(endpoint) {
  const proc={env:{STATSHUB_LOCAL_DEBUG:endpoint}};
  const mod={exports:{}};
  const calls=[], errors=[];
  let resolved;
  const finished=new Promise(resolve=>{resolved=resolve;});
  const mockRequire=name=>{
    if(name==='playwright-core')return {chromium:{connectOverCDP:async(url,opts)=>{
      calls.push([url,opts.timeout]);
      throw Error('stub ended at connection');
    }}};
    if(name==='./statshub-tab-guard.cjs')return {};
    return require(name);
  };
  mockRequire.main=mod;
  vm.runInNewContext(fs.readFileSync(file,'utf8'),{require:mockRequire,module:mod,
    process:proc,URL,console:{error:message=>{errors.push(message);resolved();}}});
  return finished.then(()=>({calls,errors,code:proc.exitCode}));
}

test('entry point uses the launcher-verified debugger without HTTP discovery',async()=>{
  for(const host of ['127.0.0.1','[::1]','localhost']){
    const endpoint='ws://'+host+':9222/devtools/browser/recent-browser-id';
    assert.deepEqual(await runEntryPoint(endpoint),{
      calls:[[endpoint,14000]],errors:['stub ended at connection'],code:1,
    });
  }
});

test('entry point rejects unverified debugger addresses without connecting',async()=>{
  for(const endpoint of [undefined,'http://127.0.0.1:9222','ws://example.net:9222/devtools/browser/id',
    'ws://127.0.0.1:9223/devtools/browser/id','ws://127.0.0.1:9222/devtools/page/id',
    'ws://user:pw@127.0.0.1:9222/devtools/browser/id','ws://127.0.0.1:9222/devtools/browser/id?extra=1']){
    assert.deepEqual(await runEntryPoint(endpoint),{
      calls:[],errors:['TEAM_DEBUG_ENDPOINT_INVALID'],code:1,
    });
  }
});
