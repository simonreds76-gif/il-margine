import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {compare,countryName,findPlayer,RIVALRIES,VIEW,viewFromQuery,viewToQuery} from '../../src/app/tennis-matchup/runtime/view.mjs';
import {decodeAtlas} from '../../src/components/return-atlas/decode.mjs';
import {observations,summarise} from '../../src/components/return-atlas/returns-core.mjs';
const read=p=>JSON.parse(fs.readFileSync(p,'utf8')),release=read('src/data/tennis-matchup-release.json'),base='public'+release.indexUrl.replace('index.json',''),index=read(base+'index.json');
const load=pair=>{const shards=pair.map(i=>read(`${base}${i}.json`)),once=rows=>[...new Map(rows.map(r=>[r.id,r])).values()];return {...index,matches:once(shards.flatMap(s=>s.matches)),results:once(shards.flatMap(s=>s.results??[])),schedules:Object.fromEntries(shards.map(s=>[s.player,s.schedule??[]]))};};
const pairs=RIVALRIES.map(names=>names.map(name=>findPlayer(index.players,name)?.index)).filter(p=>p.every(Number.isInteger));
const row=(result,label)=>result.groups.flatMap(g=>g.rows).find(r=>r.label===label);
test('the page always has a pair to open on, and each has met',()=>{assert.ok(pairs.length>=4);for(const pair of pairs)assert.ok(compare(load(pair),pair,VIEW).h2h.last);});
test('returns are the same numbers as the Tennis Return Atlas',()=>{
 const atlas=read('src/data/return-atlas-release.json'),data=decodeAtlas(read('public'+atlas.indexUrl),atlas.checkedAt);
 for(const pair of pairs.slice(0,3)){const result=compare(load(pair),pair,{...VIEW,history:'archive'});
  pair.forEach((i,slot)=>{const own=summarise(observations(data.matches,index.players[i].id));assert.equal(result.groups[0].rows[1].bets[slot],own.bets);
   assert.ok(Math.abs(row(result,'ROI').values[slot].value-own.roi)<1e-9);assert.ok(Math.abs(row(result,'Won vs expected').values[slot].value-own.winsAbove)<1e-6);});}
});
test('swapping the players mirrors every number, and only-when-they-met adds up',()=>{
 const [a,b]=pairs[0],data=load([a,b]),view={...VIEW,record:'h2h',history:'archive'},one=compare(data,[a,b],view),two=compare(data,[b,a],view);
 assert.deepEqual([one.h2h.won,one.h2h.lost],[two.h2h.lost,two.h2h.won]);assert.equal(one.meetings.length,one.h2h.won+one.h2h.lost);
 for(const line of one.groups.flatMap(g=>g.rows)){const other=row(two,line.label);assert.deepEqual(line.values.map(v=>v.text),other.values.map(v=>v.text).reverse(),line.label);if(line.lead!==null)assert.equal(line.lead,1-other.lead);}
 assert.equal(one.surfaces.reduce((n,s)=>n+s.sides[0].n,0),one.sides[0].stats.n);
});
test('no statistics means no number and no winner, never a zero',()=>{
 const data={...index,matches:[],results:[],schedules:{}},result=compare(data,[0,1],VIEW);
 for(const line of result.groups.flatMap(g=>g.rows)){assert.equal(line.lead,null,line.label);if(line.label!=='Matches in 14 days')assert.ok(line.values.every(v=>v.text==='No data'||v.text===''),line.label);}
});
test('links keep every choice, survive nonsense and still open the older kind',()=>{
 const ids=pairs[0].map(i=>index.players[i].id),view={record:'h2h',history:'archive',surface:'clay',region:'Europe',country:'FRA',before:'2025-06-01'};
 assert.deepEqual(viewFromQuery('?'+viewToQuery(ids,view),index),{ids,missing:false,view});
 assert.equal(viewToQuery(ids,VIEW).toString(),`player=${ids[0]}&compare=${ids[1]}`);
 assert.deepEqual(viewFromQuery(`?player=${ids[0]}&compare=${ids[1]}&record=z&history=7&surface=ice&region=Mars&country=QQ&before=soon`,index),{ids,missing:false,view:VIEW});
 assert.equal(viewFromQuery('?player=nobody&compare=x',index).ids,null);assert.equal(viewFromQuery('?player=nobody&compare=x',index).missing,true);
 assert.equal(findPlayer(index.players,'jannik sinner (ITA)').name,'Jannik Sinner');assert.equal(findPlayer(index.players,'Sinner'),null);
});
test('every country in the filter has its full name',()=>{for(const c of index.countries)assert.notEqual(countryName(c),c.code,c.code);});
