'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {canParkOpera}=require(require('node:path').join(process.env.STATSHUB_IDLE_COLLECTOR, 'fixture-props.js'));
const minute=60000, now=Date.UTC(2026,11,17,15,0);
function calendar(lead,extra={}){
 const f={id:'10',tournamentId:1,start:(now+lead*minute)/1000};
 return {activated:now-3600e3,lastDiscovery:now,fixtures:{one:f},status:{},...extra};
}
test('no close across any upcoming or open scoring window',()=>{
 for(const m of [65,60,50,41,40,16,15,10,7])assert.equal(canParkOpera(calendar(m),now),false,String(m));
});
test('allow when scoring windows are safely away',()=>{
 for(const m of [90,38,20,4,-1])assert.equal(canParkOpera(calendar(m),now),true,String(m));
});
test('missing, stale or invalid state fails closed',()=>{
 for(const s of [null,{},calendar(90,{lastDiscovery:now-30*minute}),calendar(90,{lastDiscovery:now+1}),calendar(90,{fixtures:{bad:{start:'bad',tournamentId:1}}})]){
  assert.equal(canParkOpera(s,now),false);
 }
});
test('retry state never overrides protection for a scoring slot',()=>{
 assert.equal(canParkOpera(calendar(14,{nextRetry:now+600000}),now),false);
});
