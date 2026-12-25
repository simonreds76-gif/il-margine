import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveTennisPortrait as portrait } from '../../src/lib/tennis-portrait.mjs';
import { buildTennisMatchday } from '../../src/lib/tennis-matchday.mjs';
import { atlasPlayerPortrait } from '../../src/components/return-atlas/atlas-ui.mjs';

test('Basile has one verified portrait across future Matchday fixtures and Challenger Atlas', () => {
  // Our own copy, kept under his id. It comes before the outside photo he had before.
  const url='/players/atp/vbt-84337.webp';
  const basile={id:'vbt-84337',name:'Pierluigi Basile'};
  assert.equal(portrait('P. Basile')?.src,url);
  assert.equal(portrait('Basile P.')?.src,url);
  assert.equal(portrait('Alessio Basile')?.src,null);
  assert.equal(portrait('Basile'),null);
  assert.deepEqual(atlasPlayerPortrait(basile,{}),{url});
  assert.deepEqual(atlasPlayerPortrait(basile,{'vbt-84337':{url:'/already-verified.png'}}),{url});
  assert.equal(atlasPlayerPortrait({id:'other',name:'Alessio Basile'},{}),null);
  assert.equal(atlasPlayerPortrait({id:'other',name:'Basile'},{}),null);
  const history={players:[{...basile,portrait:null},{id:'sakamoto',name:'Rei Sakamoto',portrait:null}],matches:[],asOf:'2027-02-01',through:'2027-01-31'};
  const fixture={captured_at:'2027-02-01T10:00:00Z',kickoff_iso:'2027-02-01T13:00:00Z',league:'Challenger',league_name:'Challenger Example',player1_name:'Pierluigi Basile',player2_name:'Rei Sakamoto'};
  const f=buildTennisMatchday([fixture],history,new Date('2027-02-01T11:00:00Z')).fixtures[0];
  assert.equal(f.players[0].portrait,url);
  assert.equal(history.players[0].portrait,null);
});

test('initials identify brothers, with punctuation, spacing and accents', () => {
  for (const name of ['S. Tsitsipas','S Tsitsipas','Stefanos Tsitsipas','Tsitsipas S.','Tsitsipas S']) assert.equal(portrait(name)?.name,'Stefanos Tsitsipas');
  for (const name of ['F. Cerundolo','F Cerúndolo','Francisco Cerundolo','Cerundolo F.','Cerúndolo F']) assert.equal(portrait(name)?.name,'Francisco Cerundolo');
  for (const name of ['J.M. Cerundolo','J. M. Cerundolo','JM Cerundolo','Cerundolo J.M.','Cerundolo J. M.']) assert.equal(portrait(name)?.name,'Juan Manuel Cerundolo');
  assert.equal(portrait('P. Tsitsipas')?.name,'Petros Tsitsipas');
  assert.equal(portrait('P. Tsitsipas')?.src,'/players/atp/vbt-15061.webp');
  for (const name of ['Tsitsipas','Cerundolo','X. Tsitsipas','S. Tsitsipas / P. Tsitsipas']) assert.equal(portrait(name),null);
});
test('our own photo keeps every short name working, also for a player with two known names', () => {
  for (const name of ['J. Munar','Jaume Munar','Munar J.','Jaume Antoni Munar Clar']) assert.equal(portrait(name)?.src,'/players/atp/vbt-10698.webp',name);
  for (const name of ['F. Cerundolo','Francisco Cerundolo']) assert.equal(portrait(name)?.src,'/players/atp/vbt-15308.webp',name);
  assert.equal(portrait('J.M. Cerundolo')?.src,'/players/atp/vbt-19326.webp');
  assert.equal(portrait('Cerundolo'),null);
  assert.equal(portrait('M. Berrettini')?.src,'/players/atp/vbt-9837.webp');
  assert.notEqual(portrait('Jacopo Berrettini')?.src,'/players/atp/vbt-9837.webp');
});
test('ambiguous initials cannot borrow the only available photo', () => {
  assert.equal(portrait('J. Doe',[{name:'John Doe',src:'john.png'},{name:'Jane Doe',src:null}]),null);
});
test('verified Kouame artwork reaches Matchday/home H2H despite an older archive portrait', () => {
  const history={players:[{id:'kouame',name:'Moise Kouame',portrait:null},{id:'tsitsipas',name:'Stefanos Tsitsipas',portrait:null}],matches:[],asOf:'2026-11-03',through:'2026-11-02'};
  const fixture={captured_at:'2026-11-03T10:00:00Z',kickoff_iso:'2026-11-03T13:00:00Z',league:'ATP',league_name:'ATP Paris',player1_name:'Moise Kouame',player2_name:'Stefanos Tsitsipas'};
  const f=buildTennisMatchday([fixture],history,new Date('2026-11-03T11:00:00Z')).fixtures[0];
  assert.equal(f.players[0].portrait,'/players/tennis/moise-kouame.png');
  assert.equal(f.players[1].portrait,portrait('S. Tsitsipas').src);
  assert.deepEqual(f.wins,[0,0]);assert.equal(f.meetings,0);
  assert.equal(history.players[0].portrait,null,'Do not mutate historical records');
});

test('Challenger recovery is shared and does not borrow sibling portraits', () => {
  assert.equal(portrait('Kosuke Ogura')?.src, '/players/tennis/kosuke-ogura.webp');
  assert.equal(portrait('Hikaru Shiraishi')?.src, '/players/tennis/hikaru-shiraishi.webp');
  assert.equal(portrait('K. Ogura')?.name, 'Kosuke Ogura');
  assert.equal(portrait('Ewan Ogura'), null);
  assert.ok(portrait('Shunsuke Mitsui')?.src);
  assert.ok(portrait('Felipe Meligeni Rodrigues Alves')?.src);
});

test('known logos cannot return through recovered or old history artwork', () => {
  const bad = 'https://images.wimbledon.com/wide_nobg/atpp0e9.png';
  const legacy = [{ name: 'Dominik Palan', src: bad }];
  assert.equal(portrait('Dominik Palan', legacy)?.src, null);
  assert.equal(portrait('D. Palan', legacy)?.name, 'Dominik Palan');
  assert.notEqual(portrait('Dominik Palan')?.src, bad);
  assert.equal(portrait('Other Person', [{ name:'Other Person',src:bad }])?.src, null);
  const history={players:[{id:'palan',name:'Dominik Palan',portrait:bad},{id:'zhu',name:'Evan Zhu',portrait:null}],matches:[],asOf:'2026-11-15',through:'2026-11-14'};
  const fixture={captured_at:'2026-11-15T10:00:00Z',kickoff_iso:'2026-11-15T22:00:00Z',league:'Challenger',league_name:'Challenger Sydney',player1_name:'Dominik Palan',player2_name:'Evan Zhu'};
  const f=buildTennisMatchday([fixture],history,new Date('2026-11-15T11:00:00Z')).fixtures[0];
  assert.equal(f.players[0].portrait,null);
  assert.equal(history.players[0].portrait,bad, 'Historical source remains unchanged');
});

test('surname-first full names resolve when the player identity is unique', () => {
  for (const name of ['Donald Matthew', 'Donald Matthew William', 'Matthew Donald', 'Donald M.']) {
    assert.equal(portrait(name)?.src, '/players/tennis/matthew-william-donald.webp');
  }
  assert.equal(portrait('Donald Ewan'), null);
  const ambiguous = [{ name: 'Matthew William Donald', src: 'one' }, { name: 'Matthew James Donald', src: null }];
  assert.equal(portrait('Donald Matthew', ambiguous), null);
});
