import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {clubRecords} from '../build-club-records.mjs';
const read=p=>JSON.parse(fs.readFileSync(new URL(`../../${p}`,import.meta.url),'utf8'));
const release=read('src/data/football-atlas-release.json'),records=clubRecords(read(`public${release.indexUrl}`));
const key=t=>t.normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/[^a-z0-9]/g,'');
test('every club page has one record, matched by a known name',()=>{
 const clubs=read('src/data/football-research-clubs.json');assert.equal(records.length,clubs.length);
 for(const club of clubs)assert.equal(records.filter(r=>key(r.league)===key(club.league)&&club.aliases.some(a=>key(a)===key(r.name))).length,1,club.slug);
});
test('seasons add up to the whole record, and so do favourite, underdog and level matches',()=>{
 for(const r of records){const sum=(rows,k)=>rows.reduce((n,x)=>n+x[k],0);
  assert.equal(sum(r.seasons,'bets'),r.bets,r.name);assert.ok(Math.abs(sum(r.seasons,'profit')-r.profit)<.1,r.name);
  const [fav,dog,home,away]=r.ways;assert.ok(fav.bets+dog.bets<=r.bets);assert.equal(home.bets+away.bets,r.bets);}
});
test('the chart ends on the final profit and stays short; no verdict under 30 bets',()=>{
 for(const r of records.filter(r=>r.bets)){assert.ok(r.chart.length<=90);assert.ok(Math.abs(r.chart.at(-1)[1]-r.profit)<.06,r.name);assert.equal(r.luck===null,r.bets<30,r.name);}
});
test('every coming league match leads to two club pages',()=>{
 const clubs=read('src/data/football-research-clubs.json');
 for(const f of read('src/data/atlas-fixtures.json').fixtures)for(const side of [f.home,f.away])
  assert.equal(clubs.filter(c=>key(c.league)===key(f.league)&&c.aliases.some(a=>key(a)===key(side.name))).length,1,side.name);
});
