'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {sweepTabs,withCaptureTab,localEndpoint}=require('../statshub-tab-guard.cjs');
const site='https://www.statshub.com', home=site+'/prop-screener';
const tab=(id,url,extra={})=>({targetId:id,type:'page',url,...extra});
function fake(tabs,fail=[]){
 const left=new Map(tabs.map(t=>[t.targetId,t])),closed=[];
 return {list:async()=>[...left.values()],close:async id=>{
  closed.push(id); if(fail.includes(id))return false; return left.delete(id);
 },closed};
}
test('clears 14 restored dedicated tabs without closing unrelated pages and keeps one anchor',async()=>{
 const browser=fake([tab('anchor',home),tab('duplicate',home),tab('user','https://example.org'),
   tab('legacy',site+'/value-bets-v2?when=24h&act=1'),
   ...Array.from({length:10},(_,i)=>tab('f'+i,home+'?_ilmargine_fixture=1'))]);
 const s=await sweepTabs(browser);
 assert.deepEqual(s,{before:14,closed:12,remaining:2,overLimit:false,stopCapture:false});
 assert.deepEqual((await browser.list()).map(t=>t.targetId),['anchor','user']);
});
test('fixture run preserves temporary daily job tabs if the other lock is held',async()=>{
 const browser=fake([tab('anchor',home),tab('daily',home+'?_ilmargine_props=1'),
  tab('value',site+'/value-bets-v2?when=24h&act=1&_ilmargine_valuebets=1'),
  tab('fixture',home+'?_ilmargine_fixture=1')]);
 const s=await sweepTabs(browser,'daily');
 assert.equal(s.remaining,3);
 assert.deepEqual(browser.closed,['fixture']);
});
test('daily run preserves temporary fixture tabs when the fixture lock is held',async()=>{
 const browser=fake([tab('anchor',home),tab('fixture',home+'?_ilmargine_fixture=1'),
  tab('daily',home+'?_ilmargine_props=1')]);
 const s=await sweepTabs(browser,'fixture');
 assert.equal(s.remaining,2); assert.deepEqual(browser.closed,['daily']);
});
test('clears only recognized unattached blank pages in the dedicated browser',async()=>{
 const browser=fake([tab('anchor',home),tab('blank','about:blank'),tab('newtab','chrome://newtab/'),
   tab('opera','opera://startpage'),tab('similar','chrome://new-tab-page/'),
   tab('attached-blank','about:blank',{attached:true}),tab('internal-settings','opera://settings'),
   tab('external','https://example.org/about:blank'),tab('maybe-navigating',''),
   tab('frame','about:blank',{type:'iframe'})]);
 assert.deepEqual(await sweepTabs(browser,'daily'),{before:9,closed:4,remaining:5,overLimit:false,stopCapture:false});
 assert.deepEqual(browser.closed,['blank','newtab','opera','similar']);
});
test('alerts from a recount when six tabs remain, including rejected closes, and allows capture',async()=>{
 const browser=fake([tab('anchor',home),tab('left',home+'?_ilmargine_fixture=1'),
   ...Array.from({length:4},(_,i)=>tab(String(i),'https://example.org/'+i))],['left']);
 const s=await sweepTabs(browser);
 assert.deepEqual(s,{before:6,closed:0,remaining:6,overLimit:true,stopCapture:false});
});
test('continues with ten remaining tabs and only stops above ten',async()=>{
 for(const remaining of [10,11]){
  const browser=fake([tab('anchor',home),tab('blank','about:blank'),
    ...Array.from({length:remaining-1},(_,i)=>tab(String(i),'https://example.org/'+i))]);
  assert.deepEqual(await sweepTabs(browser),{before:remaining+1,closed:1,remaining,overLimit:true,
    stopCapture:remaining>10});
 }
});
test('never closes attached tabs, other origins, or similarly named paths',async()=>{
 const browser=fake([tab('anchor',home),tab('attached',home+'?_ilmargine_fixture=1',{attached:true}),
  tab('lookalike',site+'.example.org/prop-screener?_ilmargine_fixture=1'),
  tab('manual',home+'?filter=keeper'),tab('path',site+'/value-bets-v2-preview?when=24h&act=1'),
  tab('other',home+'?_ilmargine_fixture=1',{type:'iframe'})]);
 const s=await sweepTabs(browser); assert.equal(s.remaining,5); assert.deepEqual(browser.closed,[]);
});
test('only accepts a browser websocket on the configured loopback port',()=>{
 assert.equal(localEndpoint('ws://127.0.0.1:9222/devtools/browser/abc-123'),'ws://127.0.0.1:9222/devtools/browser/abc-123');
 for(const url of ['ws://example.org:9222/devtools/browser/abc','ws://127.0.0.1:9223/devtools/browser/abc',
  'ws://name@127.0.0.1:9222/devtools/browser/abc','ws://127.0.0.1:9222/devtools/page/abc',
  'ws://127.0.0.1:9222/devtools/browser/abc?data=private'])assert.throws(()=>localEndpoint(url),/TAB_GUARD_DEBUG/);
});
test('treats the new prop finder route like the old screener',async()=>{
 const finder=site+'/prop-finder/hit-rates';
 const browser=fake([tab('anchor',finder),tab('dup',finder),tab('fixture',finder+'?_ilmargine_fixture=1'),
  tab('daily',finder+'?_ilmargine_props=1'),tab('manual',finder+'?filter=keeper'),
  tab('other',site+'/prop-finder/hit-rates-beta')]);
 const s=await sweepTabs(browser,'daily');
 assert.deepEqual(browser.closed,['dup','fixture']);
 assert.equal(s.remaining,4);
});
test('treats the Team Screener job tab as a daily tab',async()=>{
 const team=site+'/team-screener';
 const keepDaily=fake([tab('anchor',home),tab('team',team+'?_ilmargine_team_screener=1'),tab('manual',team)]);
 assert.equal((await sweepTabs(keepDaily,'daily')).remaining,3);
 const sweep=fake([tab('anchor',home),tab('team',team+'?_ilmargine_team_screener=1'),tab('manual',team)]);
 await sweepTabs(sweep,'fixture');
 assert.deepEqual(sweep.closed,['team']);
});
for(const mode of ['success','navigation timeout','capture error','close error','close hangs'])test('job-owned tab is closed after '+mode,async()=>{
 let closed=0,called=0;
 const page={goto:async()=>{if(mode==='navigation timeout')throw Error('timeout');},
  close:async()=>{closed++;if(mode==='close error')throw Error('disconnected');if(mode==='close hangs')await new Promise(()=>{});}};
 const run=withCaptureTab({newPage:async()=>page},home,async p=>{
  assert.equal(p,page);called++;if(mode==='capture error')throw Error('capture failed');return 7;
 });
 if(mode==='navigation timeout')await assert.rejects(run,/timeout/);
 else if(mode==='capture error')await assert.rejects(run,/capture failed/);
 // The launcher's finish guard clears a leftover tab, so a finished capture keeps its result.
 else assert.equal(await run,7);
 assert.equal(closed,1);assert.equal(called,mode==='navigation timeout'?0:1);
});
