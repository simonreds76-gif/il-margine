import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {decodeAtlas} from '../../src/components/return-atlas/decode.mjs';
import {challengerData,combinedData} from '../../src/components/return-atlas/tour-data.mjs';
import {observations,summarise} from '../../src/components/return-atlas/returns-core.mjs';
import {challengerEdition} from '../../src/lib/challenger-editions.mjs';
const json=file=>JSON.parse(readFileSync(new URL('../../'+file,import.meta.url)));
function load(pointer,decode) {
  const p=json('src/data/'+pointer);
  return decode(json('public'+p.indexUrl),p.checkedAt);
}
const a=load('return-atlas-release.json',decodeAtlas);
const c=load('challenger-atlas-release.json',challengerData);
const both=combinedData(a,c);
test('all three scopes use the same stake and player identity for every return',()=>{
  assert.equal(both.matches.length,a.matches.length+c.matches.length);
  assert.ok(a.matches.every(m=>m.level==='ATP-main'));
  assert.ok(c.matches.every(m=>m.level==='Challenger-main'&&m.event&&m.score));
  assert.equal(new Set(both.players.map(p=>p.index)).size,both.players.length);
  for (const p of both.players) {
    const rows=(d)=>observations(d.matches,p.id,{role:'all'});
    const x=summarise(rows(a)),y=summarise(rows(c)),z=summarise(rows(both));
    assert.equal(z.bets,x.bets+y.bets);
    assert.equal(z.wins,x.wins+y.wins);
    assert.ok(Math.abs(z.profit-x.profit-y.profit)<1e-8);
  }
});
test('archive denominators reconcile across tours for every season',()=>{
 for(const y of both.metadata.years) {
   const n=d=>d.metadata.coverage[y]?.archive_completed_main_draw_matches||0;
   assert.equal(n(both),n(a)+n(c));
   assert.equal(both.metadata.coverage[y].accepted,both.matches.filter(m=>+m.date.slice(0,4)===y).length);
 }
});
test('edition, venue and surface stay bound across adjacent Challenger weeks and qualifying',()=>{
 const e=[{name:'Trnava Challenger',date:'2026-11-30',rank:'1',country:'SVK',court_id:'3'},
          {name:'Trnava 2 Challenger',date:'2026-12-07',rank:'1',country:'SVK',court_id:'2'}];
 assert.equal(challengerEdition('Trnava - R1','2026-12-06',false,e).surface,'indoor-hard');
 assert.equal(challengerEdition('Trnava - Qualifiers','2026-12-06',true,e).surface,'clay');
 assert.equal(challengerEdition('Trnava 2 Challenger','2026-12-07',false,e).country.code,'sk');
 assert.equal(challengerEdition('Trnava','2027-11-30',false,e),null);
 assert.equal(challengerEdition('Unknown','2026-11-30',false,e),null);
 assert.equal(challengerEdition('Trnava','2026-11-30',false,[e[0],e[0]]),null);
});
