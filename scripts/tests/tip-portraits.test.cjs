const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const os = require('node:os');
const { gzipSync } = require('node:zlib');
const { isBuiltin } = require('node:module');
const ts = require('typescript');
const root = path.resolve(__dirname, '../..');
function harness({ empty = false, queryError = false, updateError = false, unauthorized = false, allowPost = false, identityRoot, insertError } = {}) {
  const cache = new Map();
  const cachedValues = new Map(), invalidations = [], paths = [], insertions = [];
  let fetches = 0, queries = 0;
  const cached = (fn, parts = [], options = {}) => {
    return async (...args) => {
      const key = JSON.stringify([fn.toString(),parts,args]);
      if (!cachedValues.has(key)) cachedValues.set(key, {tags:options.tags || [],value:Promise.resolve().then(() => fn(...args)).catch((e) => { cachedValues.delete(key); throw e; })});
      return cachedValues.get(key).value;
    };
  };
  const pick = {id:123, market:'props',category:'ligue1',event:'Rennes vs Auxerre',player:'Cresswell'};
  const load = (file) => {
    if (!path.extname(file)) file += '.ts';
    if (file.endsWith('.json')) return JSON.parse(fs.readFileSync(file, 'utf8'));
    if (cache.has(file)) return cache.get(file).exports;
    const module = {exports:{}}; cache.set(file,module);
    const code = ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText;
    const req = (id) => {
      if(!identityRoot && id.endsWith('/football-identity-artwork')) return {footballArtwork:()=>undefined}; // pre-export legacy picks
      if(id === 'server-only') return {};
      if(isBuiltin(id)) return require(id);
      if(id === 'next/cache') return {unstable_cache:cached,revalidatePath:p=>paths.push(p),revalidateTag:(tag,profile)=>{
        invalidations.push({tag,profile});
        for(const [k,v] of cachedValues) if(v.tags.includes(tag)) cachedValues.delete(k);
      }};
      if(id === 'next/server') return {NextResponse:{json:(body,opts)=>Response.json(body,opts)}};
      if(id === 'next/headers') return {cookies:async()=>({get:()=>({value:unauthorized?'invalid':require('node:crypto').createHmac('sha256','portrait-test-only').update('admin_session').digest('base64url')})})};
      if(id === '@/lib/player-props-telegram') return {postPlayerPropTipToTelegram:()=>{if(allowPost)return {status:'posted'};throw new Error('Editing must not send Telegram');}};
      if(id === '@/lib/supabase-server') return {getSupabaseAdmin:()=>({from:()=>({
        select:()=>({eq:()=>({maybeSingle:async()=>{queries++;return {data:empty?null:{...pick},error:queryError ? {message:'unavailable'} : null};},single:async()=>({data:{...pick},error:null})})}),
        update:updates=>{
          const query={eq:()=>query,is:()=>query,select:()=>({single:async()=>{
            if(updateError)return {data:null,error:{message:'Update rejected'}};
            Object.assign(pick,updates);
            return {data:{...pick},error:null};
          }})};
          return query;
        },
        insert:rows=>({select:()=>({single:async()=>{
          insertions.push({...rows[0]});
          const error=insertError?.(rows[0]);
          return error ? {data:null,error} : {data:{...pick,...rows[0]},error:null};
        }})}),
        delete:()=>({eq:async()=>({error:null})}),
      })})};
      return load(id.startsWith('@/')?path.join(root,'src',id.slice(2)):path.resolve(path.dirname(file),id));
    };
    const mockedFetch = () => { fetches++; throw new Error('Unexpected network access'); };
    vm.runInThisContext('(function(require,module,exports,fetch,process){'+code+'\n})',{filename:file})(req,module,module.exports,mockedFetch,{cwd:()=>identityRoot ?? root,env:{ADMIN_PASSWORD:'portrait-test-only'}});
    return module.exports;
  };
  return {load,pick,invalidations,paths,insertions,counts:()=>({fetches,queries})};
}

test('only the 49 outside-league files survive and only on their published tips', async () => {
  const h = harness();
  const artwork = h.load(path.join(root, 'src/lib/tip-artwork.ts')).getTipArtwork;
  const tips = require('../../src/data/retained-tip-portraits.json');
  const files = new Set(tips.map(row => row.file));
  assert.equal(files.size, 49);
  assert.equal(new Set(tips.map(t => t.id)).size, 59);
  const dir = path.join(root, 'public/players/football');
  assert.deepEqual(fs.readdirSync(dir).sort(), [...files].sort());
  for (const file of files) {
    const bytes = fs.readFileSync(path.join(dir, file));
    const hash = require('node:crypto').createHash('sha256').update(bytes).digest('hex').slice(0,12);
    assert.equal(bytes.toString('ascii', 8, 12), 'WEBP');
    assert.ok(file.endsWith('-' + hash + '.webp'));
  }
  for (const {id,player,event,file} of tips) {
    const pick = {id,player,event,category:'ucl',market:'props'};
    const src = '/players/football/' + file;
    assert.equal(artwork(pick)[0]?.src,src);
    for (const change of [{id:999999},{player:'Another'},{event:'New vs Clubs'},{market:'goals'}]) {
      assert.ok(!artwork({...pick,...change}).some(p=>p.src===src));
    }
  }
  Object.assign(h.pick, { ...tips[0], market:'props', category:'ucl' });
  const {GET} = h.load(path.join(root, 'src/app/api/tip-portrait/[id]/route.ts'));
  const id = String(h.pick.id);
  const res = await GET(new Request('https://example.test/api/tip-portrait/'+id+'?thumb=96'), {params:Promise.resolve({id})});
  assert.equal(res.headers.get('location'), '/_next/image?url=' + encodeURIComponent('/players/football/'+tips[0].file) + '&w=96&q=75');
  assert.equal(h.counts().fetches,0);
});

test('the three legacy indexes have been retired',()=>{
  for(const name of ['football-player-portraits','football-squad-portraits','football-portrait-clubs'])
    assert.ok(!fs.existsSync(path.join(root,'src/data',name+'.json')));
});

const playerPlaceholder = '/images/placeholder-player.svg';
const blockedImage = { blocked: true, saved: false, version: null };
const savedImage = { blocked: false, saved: true, version: '3c716fea8e45' };
const gulerTip = {
  id: 1445, market: 'props', category: 'ucl', player: 'Guler',
  event: 'Arsenal vs Real Madrid', match_date: '2026-12-09',
};
const bobcekTip = {
  id: 1448, market: 'props', category: 'seriea', player: 'Bobcek',
  event: 'Udinese vs Frosinone', match_date: '2026-12-11',
};

function fixtureIdentityHarness(t, players, options = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tip-identity-map-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const clubs = Object.fromEntries(
    ['Arsenal', 'Real Madrid', 'Udinese', 'Frosinone'].map((name, index) => [
      'IMC-' + String(index + 1).padStart(5, '0'),
      { name, status: 'confirmed', leagues_seen: ['IML-0001'] },
    ]),
  );
  const pack = {
    version: 1, clubs, players,
    leagues: { 'IML-0001': { name: 'Serie A', country: 'Italy', status: 'confirmed' } },
  };
  fs.mkdirSync(path.join(dir, 'data/identity'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'data/identity/map.json.gz'), gzipSync(JSON.stringify(pack)));
  return harness({ identityRoot: dir, ...options });
}

function fixtureArtwork(t, players) {
  return fixtureIdentityHarness(t, players).load(path.join(root, 'src/lib/tip-artwork.ts')).getTipArtwork;
}

function fixturePlayer(name, club, image = savedImage, spellings = []) {
  return {
    name, status: 'confirmed', image, spellings,
    clubs: [{ club, from: '2026-11-28', to: null, status: 'confirmed' }],
  };
}

test('old shorthand tips use unique folded surnames across both fixture clubs, including review spellings', (t) => {
  const artwork = fixtureArtwork(t, {
    'IMP-000549': fixturePlayer('Arda Alternate', 'IMC-00002', savedImage, [
      { text: 'Arda Güler', status: 'review', club: 'IMC-00002' },
    ]),
    'IMP-010225': fixturePlayer('Tomáš Bobček', 'IMC-00004'),
    'IMP-000099': fixturePlayer('Someone Güler', 'IMC-00003'),
  });
  const photo = '/api/img/player/IMP-000549/256?v=3c716fea8e45';
  assert.equal(artwork(gulerTip)[0].src, photo);
  assert.equal(artwork({ ...gulerTip, event: 'Real Madrid vs Arsenal' })[0].src, photo);
  assert.equal(artwork(bobcekTip)[0].src, '/api/img/player/IMP-010225/256?v=3c716fea8e45');
  assert.notEqual(artwork({ ...gulerTip, player: 'Uler' })[0].src, photo);
  assert.notEqual(artwork({ ...gulerTip, match_date: '2026-11-27' })[0].src, photo);
});

test('missing or ambiguous fixture identities cannot resurrect retired images', (t) => {
  const artwork = fixtureArtwork(t, {
    'IMP-000549': fixturePlayer('Arda Güler', 'IMC-00002'),
    'IMP-000099': fixturePlayer('Someone Güler', 'IMC-00001', savedImage),
  });
  for (const tip of [gulerTip,bobcekTip]) assert.ok(artwork(tip).every(p=>p.kind==='club'));
  const noPhoto = { ...gulerTip, player: 'Unknown' };
  assert.ok(artwork(noPhoto).every((row) => row.kind === 'club' && row.src?.startsWith('/team-logos/')));
});

test('a taken-down surname match keeps the placeholder', (t) => {
  const artwork = fixtureArtwork(t, {
    'IMP-000549': fixturePlayer('Arda Güler', 'IMC-00002', blockedImage),
  });
  assert.deepEqual(artwork(gulerTip), [
    { name: 'Guler', kind: 'player', src: playerPlaceholder },
  ]);
});

test('a blocked identity wins even for an explicitly retained local exception', (t) => {
  const { id, event, player } = require('../../src/data/retained-tip-portraits.json')[0];
  const artwork = fixtureArtwork(t, { 'IMP-000549': fixturePlayer(player, 'IMC-00002', blockedImage) });
  const pick = {...gulerTip, id, event, player, player_identity_id:'IMP-000549',
    home_club_identity_id:'IMC-00001', away_club_identity_id:'IMC-00002'};
  assert.equal(artwork(pick)[0].src,playerPlaceholder);
});

test('historical player links require the original pick and never override stored IDs or bypass a block', (t) => {
  const tip = {id:1, player:"Saka ", event:"Arsenal vs Chelsea", market:"props", category:"pl", match_date:"2026-02-04"};
  const row = fixturePlayer('Bukayo Saka','IMC-00001',blockedImage);
  const h = fixtureIdentityHarness(t, {'IMP-000999':row});
  const {tipIdentityForDisplay: get} = h.load(path.join(root,'src/lib/tip-stored-identity.ts'));
  const pid = get(tip,false).player_identity_id;
  assert.match(pid ?? "", /^IMP-[0-9]{6}$/);
  assert.equal(get({...tip,player:"Saka"},false).player_identity_id,pid);
  for(const edit of [{id:999999},{event:"Chelsea vs Arsenal"},{match_date:"2026-02-05"},
    {market:"tennis"},{player:"Else"},{category:"other"}]){
    assert.equal(get({...tip,...edit},false).player_identity_id,undefined);
  }
  assert.equal(get({...tip,player_identity_id:"IMP-000999"},false).player_identity_id,"IMP-000999");
  const artwork = fixtureArtwork(t, {[pid]:row});
  assert.equal(artwork(tip)[0].src,playerPlaceholder);
});

test('the historical list contains only guarded player links including reversed records', () => {
  const {tipIdentityForDisplay: get} = harness().load(path.join(root,'src/lib/tip-stored-identity.ts'));
  const links = require('../../src/data/historical-tip-players.json');
  assert.equal(links.length,466);
  assert.equal(new Set(links.map(r=>r.id)).size,466);
  for(const {id,player,category,event,match_date,player_identity_id} of links){
    const tip = {id, player, category, event, match_date, market:'props'};
    assert.match(player_identity_id,/^IMP-[0-9]{6}$/);
    const saved = get(tip,false);
    assert.equal(saved.player_identity_id,player_identity_id);
    assert.equal(saved.home_club_identity_id,undefined);
    assert.equal(saved.away_club_identity_id,undefined);
    if(id===942){
      const reversed={...tip, player:'Over 1.5 Tackles',selection:'Vojvoda'};
      assert.equal(get(reversed,false).player_identity_id,player_identity_id);
      assert.equal(get({...reversed,selection:'Changed'},false).player_identity_id,undefined);
    }
  }
  for(const id of [929,930]) assert.equal(links.find(r=>r.id===id)?.player_identity_id,'IMP-001011');
});

test('all saved props tips retain their photo or use the appropriate badge or placeholder', {
  skip: process.env.PROPS_PORTRAIT_REPLAY ? false : 'requires a saved full props tip export',
}, () => {
  const rows = JSON.parse(fs.readFileSync(process.env.PROPS_PORTRAIT_REPLAY, 'utf8'));
  const h = harness({ identityRoot: root });
  const { getTipArtwork } = h.load(path.join(root, 'src/lib/tip-artwork.ts'));
  const totals = { map: 0, legacy: 0, badge: 0, placeholder: 0 };
  assert.ok(rows.some((row) => row.status === 'pending'));
  assert.ok(rows.some((row) => row.status !== 'pending'));
  for (const { legacyPhoto, ...row } of rows) {
    assert.equal(row.market, 'props');
    // The record progression stores the player in the selection for these older tips.
    const player = /^(over|under) \d/i.test(row.player ?? '') && !/^(over|under) \d/i.test(row.selection ?? '')
      ? row.selection : row.player;
    const cards = getTipArtwork({ ...row, player });
    const image = cards.find((card) => card.kind === 'player')?.src ?? '';
    const category = image.startsWith('/api/img/player/') ? 'map'
      : image.startsWith('/players/football/') ? 'legacy'
      : cards.some((card) => card.kind === 'club' && card.src && !card.src.includes('placeholder-')) ? 'badge'
      : 'placeholder';
    totals[category]++;
    if (legacyPhoto && category !== 'map' && category !== 'legacy') assert.ok(player?.trim(), 'no initials for tip ' + row.id);
  }
  console.log('Props portrait replay', JSON.stringify({ tips: rows.length, ...totals }));
});

test('admin posting stores the resolved IDs, keeps posted text and ignores client-supplied identity', async (t) => {
  const h = fixtureIdentityHarness(t, {
    'IMP-010225': fixturePlayer('Tomáš Bobček', 'IMC-00004'),
  }, {allowPost:true});
  const {POST} = h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
  const req = body => new Request('https://example.test/api/admin/bets', {method:'POST',body:JSON.stringify(body)});
  assert.equal((await POST(req({...bobcekTip,player_identity_id:'IMP-999999'}))).status,200);
  const [saved] = h.insertions;
  assert.equal(saved.player,'Bobcek');
  assert.equal(saved.player_identity_id,'IMP-010225');
  assert.equal(saved.home_club_identity_id,'IMC-00003');
  assert.equal(saved.away_club_identity_id,'IMC-00004');
  assert.equal(saved.identity_rule,'fixture-name-suffix');
  assert.ok(Number.isFinite(Date.parse(saved.identity_linked_at)));
  assert.equal((await POST(req({...bobcekTip,player:'Unmatched',player_identity_id:'IMP-999999'}))).status,200);
  assert.equal(h.insertions[1].player_identity_id,undefined);
});

test('posting stays available before the reviewed schema reaches the database cache', async (t) => {
  const h = fixtureIdentityHarness(t, {
    'IMP-010225': fixturePlayer('Tomáš Bobček', 'IMC-00004'),
  }, {allowPost:true,insertError:row=>row.player_identity_id ? {
      code:'PGRST204',message:"Could not find the 'player_identity_id' column of 'bets' in the schema cache",
    } : null});
  const {POST} = h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
  const request = new Request('https://example.test/api/admin/bets',{method:'POST',body:JSON.stringify(bobcekTip)});
  assert.equal((await POST(request)).status,200);
  assert.equal(h.insertions.length,2);
  assert.equal(h.insertions[1].player_identity_id,undefined);
});

test('stored IDs drive photos and page names without changing the posted card label; blocks keep the placeholder', (t) => {
  const h = fixtureIdentityHarness(t, {
    'IMP-010225': fixturePlayer('Tomáš Bobček', 'IMC-00004'),
    'IMP-000549': fixturePlayer('Arda Güler', 'IMC-00002', blockedImage),
  });
  const {getTipArtwork,tipPagePlayerName} = h.load(path.join(root,'src/lib/tip-artwork.ts'));
  const saved = {...bobcekTip, event:'Wrong name vs Unknown',player_identity_id:'IMP-010225',
    home_club_identity_id:'IMC-00003',away_club_identity_id:'IMC-00004'};
  assert.equal(getTipArtwork(saved)[0].src,'/api/img/player/IMP-010225/256?v=3c716fea8e45');
  assert.equal(getTipArtwork(saved)[0].name,'Bobcek');
  assert.equal(tipPagePlayerName(saved),'Tomáš Bobček');
  assert.equal(getTipArtwork({...gulerTip,player_identity_id:'IMP-000549'})[0].src,playerPlaceholder);
  assert.equal(tipPagePlayerName({...gulerTip,player_identity_id:'IMP-000549'}),'Arda Güler');
});

test('the preview uses reviewed IDs only for unchanged evidence and production uses stored data', () => {
  const h = harness();
  const {tipIdentityForDisplay} = h.load(path.join(root,'src/lib/tip-stored-identity.ts'));
  assert.equal(tipIdentityForDisplay(bobcekTip,false).player_identity_id,undefined);
  assert.equal(tipIdentityForDisplay(bobcekTip,true).player_identity_id,'IMP-010225');
  assert.equal(tipIdentityForDisplay({...bobcekTip, player:'Corrected'},true).player_identity_id,undefined);
  assert.equal(tipIdentityForDisplay({...bobcekTip, player_identity_id:'IMP-000001'},true).player_identity_id,'IMP-000001');
});

test('current ATP Berrettini shorthand resolves to the verified Matteo portrait',()=>{
  const h=harness(); const artwork=h.load(path.join(root,'src/lib/tip-artwork.ts')).getTipArtwork;
  const pick={id:1255,market:'tennis',category:'atp',event:'Cobolli vs Berrettini',player:'Berrettini',match_date:'2026-10-29'};
  assert.equal(artwork(pick)[1].name,'Matteo Berrettini');
  assert.equal(artwork(pick)[1].src,'https://a.espncdn.com/i/headshots/tennis/players/full/2622.png');
  assert.equal(artwork({...pick,event:'Berrettini vs Cobolli'})[0].name,'Matteo Berrettini');
  assert.equal(pick.event,'Cobolli vs Berrettini','artwork must not change the saved pick');
});

test('Berrettini shorthand never overrides Jacopo, Challenger ambiguity or historical ATP records',()=>{
  const h=harness(); const artwork=h.load(path.join(root,'src/lib/tip-artwork.ts')).getTipArtwork;
  const pick={market:'tennis',category:'atp',event:'Matteo Berrettini vs Jacopo Berrettini',player:null,match_date:'2026-10-29'};
  assert.deepEqual(artwork(pick).map(p=>p.name),['Matteo Berrettini','Jacopo Berrettini']);
  assert.equal(artwork(pick)[1].src,null);
  for(const edit of [{category:'challenger'},{category:'wta'},{match_date:'2023-12-31'}]) {
    assert.equal(artwork({...pick,event:'Cobolli vs Berrettini',...edit})[1].src,null);
  }
  assert.equal(artwork({...pick,category:'challenger'})[0].name,'Matteo Berrettini');
  assert.equal(artwork({...pick,event:'Cobolli vs Zverev'})[1].name,'Alexander Zverev');
  assert.equal(artwork({...pick,event:'Cobolli vs Mischa Zverev'})[1].name,'Mischa Zverev');
});

test('settlements refresh the exact pages and portraits without evicting unchanged social images', async()=>{
  for (const status of ['won','lost','void','pending']) {
    const h=harness(); Object.assign(h.pick,{match_date:'2026-10-28',odds:2,stake:.5});
    const {PATCH}=h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
    const result=await PATCH(new Request('https://example.test/api/admin/bets',{method:'PATCH',body:JSON.stringify({id:123,status,profit_loss:status==='won'?.5:status==='lost'?-.5:0,settled_at:'2026-10-28T12:00:00Z'})}));
    assert.equal(result.status,200);assert.equal(h.pick.status,status);
    assert.ok(h.paths.includes('/player-props'));
    assert.ok(h.paths.includes('/track-record'));
    assert.ok(h.paths.includes('/api/tip-portrait/123'));
    assert.ok(h.paths.some(p=>p.startsWith('/tips/')));
    assert.ok(h.paths.some(p=>p.startsWith('/betting-tips/')));
    assert.equal(h.paths.some(p=>p.endsWith('/opengraph-image')),false,status);
  }
});

test('content edits, moved fixtures and unknown fields still invalidate old and new images', async()=>{
  for (const updates of [{odds:2.5,status:'won',profit_loss:.75},{player:'Charlie Cresswell'},
    {event:'Auxerre vs Rennes',match_date:'2026-10-29'},{notes:'Updated analysis'},{future_field:'unknown'},{}]) {
    const h=harness();Object.assign(h.pick,{match_date:'2026-10-28',odds:2,stake:.5});
    const before={...h.pick};
    const {PATCH}=h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
    assert.equal((await PATCH(new Request('https://example.test/api/admin/bets',{method:'PATCH',body:JSON.stringify({id:123,...updates})}))).status,200);
    const {slugifyTip}=h.load(path.join(root,'src/lib/slugify.ts'));
    const {tipPreviewPath}=h.load(path.join(root,'src/lib/tip-seo.ts'));
    for(const pick of [before,h.pick]){
      assert.ok(h.paths.includes(`/tips/${slugifyTip(pick.event,pick.id)}/opengraph-image`));
      assert.ok(h.paths.includes(`${tipPreviewPath(pick)}/opengraph-image`));
    }
  }
});

test('adding or removing a selection invalidates its grouped fixture image', async()=>{
  for(const method of ['POST','DELETE']){
    const h=harness({allowPost:true}); Object.assign(h.pick,{match_date:'2026-10-28',odds:2,stake:.5});
    const route=h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
    const request=new Request('https://example.test/api/admin/bets?id=123',method==='POST'?{method,body:JSON.stringify(h.pick)}:{method});
    assert.equal((await route[method](request)).status,200);
    assert.ok(h.paths.some(p=>p.startsWith('/betting-tips/')&&p.endsWith('/opengraph-image')));
    assert.ok(h.paths.some(p=>p.startsWith('/tips/')&&p.endsWith('/opengraph-image')));
  }
});

test('failed or unauthorised settlements do not invalidate pages or images', async()=>{
  for(const opts of [{unauthorized:true},{updateError:true}]){
    const h=harness(opts);const {PATCH}=h.load(path.join(root,'src/app/api/admin/bets/route.ts'));
    assert.equal((await PATCH(new Request('https://example.test/api/admin/bets',{method:'PATCH',body:JSON.stringify({id:123,status:'won'})}))).status,opts.unauthorized?401:400);
    assert.deepEqual(h.paths,[]);assert.deepEqual(h.invalidations,[]);assert.equal(h.pick.status,undefined);
  }
});




test('national tennis ties show both local flags in fixture order, including an ATP-labelled tip', () => {
  const artwork = harness().load(path.join(root, 'src/lib/tip-artwork.ts')).getTipArtwork;
  const pick = { id: 1387, market: 'tennis', category: 'atp', event: 'Great Britain vs Spain', player: 'Great Britain' };
  const flags = artwork(pick);
  assert.deepEqual(flags.map(p => [p.name, p.src, p.kind]), [
    ['Great Britain', '/flags/gb.png', 'country'], ['Spain', '/flags/es.png', 'country'],
  ]);
  for (const flag of flags) assert.ok(fs.existsSync(path.join(root, 'public', flag.src)));
  assert.deepEqual(artwork({...pick, event: 'ESP v GBR'}).map(p => p.src), ['/flags/es.png', '/flags/gb.png']);
  for (const event of ['Carlos Alcaraz vs Jack Draper', 'Spain vs Jack Draper', 'Unknown vs Spain']) {
    assert.ok(artwork({...pick, event}).every(p => p.kind === 'player'));
  }
});

test('missing football photos use local fixture badges without an upstream lookup', () => {
  const h = harness();
  const artwork = h.load(path.join(root, 'src/lib/tip-artwork.ts')).getTipArtwork;
  const badges = artwork({...h.pick, player:'Unlisted Player'});
  assert.deepEqual(badges.map(row => row.name), ['Rennes', 'Auxerre']);
  assert.ok(badges.every(row => row.kind === 'club' && row.src.startsWith('/team-logos/')));
  assert.equal(h.counts().fetches, 0);
});

test('old portrait URLs reject invalid picks and fail safely on a database outage', async () => {
  for (const [options, id, status] of [[{},'../123',400], [{empty:true},'123',404], [{queryError:true},'123',503]]) {
    const h = harness(options);
    const {GET} = h.load(path.join(root,'src/app/api/tip-portrait/[id]/route.ts'));
    const response = await GET(new Request('https://example.test'), {params:Promise.resolve({id})});
    assert.equal(response.status, status);
    assert.equal(response.headers.get('location'), null);
    assert.equal(h.counts().fetches, 0);
  }
});

test('cached artwork can load local files and supported tennis photos only', () => {
  const { sitePhotoSource } = harness().load(path.join(root, 'src/lib/site-photo-source.ts'));
  for (const invalid of ['https://images.fotmob.com/image_resources/playerimages/42.png', '//images.fotmob.com/old.png', '/\\images.fotmob.com/old.png', 'https://a.espncdn.com.example.org/p.png']) {
    assert.equal(sitePhotoSource(invalid), null);
  }
  assert.equal(sitePhotoSource('/team-logos/epl/arsenal.png'), '/team-logos/epl/arsenal.png');
  assert.equal(sitePhotoSource('https://ilmargine.bet/team-logos/epl/arsenal.png'), '/team-logos/epl/arsenal.png');
  const tennis = 'https://a.espncdn.com/i/headshots/tennis/players/full/2622.png';
  assert.equal(sitePhotoSource(tennis), tennis);
});

test('the Basile homepage pick uses the verified portrait without guessing other Basiles',()=>{
  const h=harness(); const artwork=h.load(path.join(root,'src/lib/tip-artwork.ts')).getTipArtwork;
  const pick={id:1446,market:'tennis',category:'other',event:'Sakamoto vs Basile',player:'Basile'};
  const url='https://images.wimbledon.com/wide_nobg/atpb0vx.png';
  assert.deepEqual(artwork(pick)[1],{name:'Pierluigi Basile',src:url,kind:'player'});
  assert.equal(artwork({...pick,event:'Basile vs Rei Sakamoto'})[0].src,url);
  assert.equal(artwork({...pick,id:1500})[1].src,null);
  assert.equal(artwork({...pick,event:'Ujvary vs Basile'})[1].src,null);
  assert.equal(artwork({...pick,event:'Ujvary vs Alessio Basile'})[1].src,null);
  assert.equal(artwork({...pick,event:'Sakamoto vs Pierluigi Basile'})[1].src,url);
  assert.equal(pick.event,'Sakamoto vs Basile');
});
