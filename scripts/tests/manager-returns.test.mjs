import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {clubRecords,fixturesByManager,inCharge,managerHistory,managerRows,managerViewFromQuery,managerViewToQuery,opponentRecords,resultRecord} from '../../src/app/manager-atlas/runtime/core.mjs';
import {defaults,luckSummary,RANKING,summary} from '../../src/components/football-atlas/football-core.ts';
const read=p=>JSON.parse(fs.readFileSync(p,'utf8')),release=read('src/data/manager-atlas-release.json'),packed=read('public'+release.indexUrl);
const fixtures=packed.rows.map(row=>Object.fromEntries(packed.columns.map((key,i)=>[key,row[i]]))),index=fixturesByManager(fixtures),latest=[...new Set(fixtures.map(f=>f.season))].sort().at(-1);
const id=name=>packed.managers.find(m=>m.name===name).id,f=(patch={})=>({id:'1',date:'2026-09-01',league:'premier-league',season:'2026-2027',home:'A',away:'B',homeManager:'x',awayManager:'y',hg:1,ag:0,odds:[2,3.5,4],basis:'closing',...patch});
test('the table reads each manager on his own and gets the same record as the whole archive',()=>{
 for(const who of ['Pep Guardiola','Jürgen Klopp','Carlo Ancelotti'].map(id))for(const filters of [defaults,{...defaults,season:'latest:3'},{...defaults,side:'draw',role:'underdog'}])
  assert.deepEqual(summary(managerRows(index.get(who),who,filters,'all','all',latest)),summary(managerRows(fixtures,who,filters)));
});
test('clubs managed and managers met both add up to the whole record',()=>{
 const who=id('Carlo Ancelotti'),rows=managerRows(index.get(who),who,defaults,'all','all',latest),add=list=>list.reduce((n,x)=>n+x.bets,0);
 assert.equal(add(clubRecords(rows)),rows.length);assert.equal(add(opponentRecords(rows)),rows.length);assert.ok(luckSummary(rows).luck);
 const rival=opponentRecords(rows)[0];assert.equal(managerRows(index.get(who),who,defaults,rival.id,'all',latest).length,rival.bets);
 const his=resultRecord(managerHistory(index.get(who),who,defaults,rival.id,'all',latest)),theirs=resultRecord(managerHistory(index.get(rival.id),rival.id,defaults,who,'all',latest));
 assert.deepEqual(his,{W:theirs.L,D:theirs.D,L:theirs.W});
});
test('in charge now follows the latest match of each club, so a sacked manager drops out',()=>{
 const now=inCharge([f(),f({id:'2',date:'2026-10-01',homeManager:'new'}),f({id:'3',date:'2026-05-01',season:'2025-2026',home:'C',homeManager:'old'})]);
 assert.deepEqual([...now],[['new','A'],['y','B']]);
 const real=inCharge(fixtures);assert.ok(real.size>=90&&real.size<=96,String(real.size));
});
test('links keep the manager, his club, his rival and every filter, and ignore nonsense',()=>{
 const view={filters:{...defaults,league:'serie-a',role:'favourite',venue:'home'},ranking:{...RANKING,sort:'won'},manager:'mgr-0501',club:'Bayern Munich',against:'mgr-0330'};
 assert.deepEqual(managerViewFromQuery('?'+managerViewToQuery(view)),view);
 assert.deepEqual(managerViewFromQuery('?manager=<b>&against=1&league=championship'),{filters:defaults,ranking:RANKING,manager:null,club:null,against:null});
 assert.equal(managerViewFromQuery('?manager=mgr-0501').manager,'mgr-0501');
});
