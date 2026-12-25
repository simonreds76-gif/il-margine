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
function harness({ empty = false, queryError = false, savedSquads = false, updateError = false, unauthorized = false, allowPost = false, identityRoot, insertError } = {}) {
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
      if(id === '../data/football-squad-portraits.json' && !savedSquads) return [];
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

test('saved football photos work on both fixture sides and stale thumbnail URLs without an upstream read', async () => {
  const h = harness({ savedSquads: true });
  const artwork = h.load(path.join(root, 'src/lib/tip-artwork.ts')).getTipArtwork;
  const { GET } = h.load(path.join(root, 'src/app/api/tip-portrait/[id]/route.ts'));
  Object.assign(h.pick, { category: 'bundesliga', event: 'Bayer Leverkusen vs Padeborn', player: 'Noll' });
  const [noll] = artwork(h.pick);
  assert.match(noll.src, /^\/players\/football\/nahuel-noll-[a-f0-9]{12}\.webp$/);
  assert.equal(artwork({ ...h.pick, event: 'SC Paderborn 07 vs Bayer Leverkusen', player: 'Nahuel Noll' })[0].src, noll.src);
  assert.notEqual(artwork({ ...h.pick, event: 'Rennes vs Auxerre' })[0].src, noll.src);
  assert.notEqual(artwork({ ...h.pick, player: 'Another Noll' })[0].src, noll.src);
  const res = await GET(new Request('https://example.test/api/tip-portrait/123?thumb=96'), { params: Promise.resolve({ id: '123' }) });
  assert.equal(res.headers.get('location'), '/_next/image?url=' + encodeURIComponent(noll.src) + '&w=96&q=75');
  assert.equal(h.counts().fetches, 0);
  for (const row of require('../../src/data/football-player-portraits.json')) {
    const bytes = fs.readFileSync(path.join(root, 'public', row.src));
    const hash = require('node:crypto').createHash('sha256').update(bytes).digest('hex').slice(0, 12);
    assert.equal(bytes.toString('ascii', 8, 12), 'WEBP');
    assert.ok(row.src.endsWith('-' + hash + '.webp'));
  }
});

test('club-scoped saved photos cover European tips without depending on a remote image', () => {
  const h=harness({savedSquads:true});
  const {localFootballPortrait:photo}=h.load(path.join(root,'src/lib/local-football-portrait.ts'));
  for(const [name,club] of [['Vinicius Junior','Real Madrid'],['Botheim','Viking FK'],['David Zima','Slavia Prague'],['Futkeu','SV Elversberg'],['Charlie Cresswell','Stade Rennais']]) {
    const saved=photo(name,[club]);
    assert.match(saved?.src ?? '',/^\/players\/football\/[a-z0-9-]+-[a-f0-9]{12}\.webp$/);
    assert.ok(fs.existsSync(path.join(root,'public',saved.src)));
    assert.equal(photo(name,['Unknown FC']),null);
  }
  assert.equal(h.counts().fetches,0);
});

test('saved squad files and compact club indexes agree with their content hashes',()=>{
  const groups=require('../../src/data/football-squad-portraits.json');
  const indexes=require('../../src/data/football-portrait-clubs.json');
  const {foldNameText}=harness().load(path.join(root,'src/lib/player-name-matching.ts'));
  const key=s=>foldNameText(s).toLowerCase().replace(/[^a-z0-9]/g,'');
  const crypto=require('node:crypto'),seen=new Set();
  const checked=(url,ext)=>{
    const bytes=fs.readFileSync(path.join(root,'public',url));
    assert.ok(url.endsWith('-'+crypto.createHash('sha256').update(bytes).digest('hex').slice(0,12)+ext),url);
    return bytes;
  };
  for(const group of groups){
    const url=indexes[key(group.clubs[0])], lookup=JSON.parse(checked(url,'.json'));
    assert.ok(group.clubs.every(c=>indexes[key(c)]===url));
    const aliases=new Map();
    for(const player of group.players){
      if(player.file && !seen.has(player.file)){
        assert.match(player.file,/^[a-z0-9-]+-[a-f0-9]{12}\.webp$/);
        assert.equal(checked('/players/football/'+player.file,'.webp').toString('ascii',8,12),'WEBP');
        seen.add(player.file);
      }
      for(const n of new Set([player.name,...player.aliases].map(key).filter(Boolean))){
        const rows=aliases.get(n) || []; rows.push(player.file); aliases.set(n,rows);
      }
    }
    assert.deepEqual(lookup,Object.fromEntries([...aliases].filter(([,values])=>values.length===1 && values[0]).map(([n,values])=>[n,values[0]])));
  }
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

function fixtureIdentityHarness(t, players, { extraClubs = {}, ...options } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tip-identity-map-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const clubs = Object.fromEntries(
    ['Arsenal', 'Real Madrid', 'Udinese', 'Frosinone'].map((name, index) => [
      'IMC-' + String(index + 1).padStart(5, '0'),
      { name, status: 'confirmed', leagues_seen: ['IML-0001'] },
    ]),
  );
  const pack = {
    version: 1, clubs: { ...clubs, ...extraClubs }, players,
    leagues: { 'IML-0001': { name: 'Serie A', country: 'Italy', status: 'confirmed' } },
  };
  fs.mkdirSync(path.join(dir, 'data/identity'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'data/identity/map.json.gz'), gzipSync(JSON.stringify(pack)));
  return harness({ savedSquads: true, identityRoot: dir, ...options });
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

test('missing or ambiguous fixture identities leave the older photo and badge fallbacks available', (t) => {
  const artwork = fixtureArtwork(t, {
    'IMP-000549': fixturePlayer('Arda Güler', 'IMC-00002'),
    'IMP-000099': fixturePlayer('Someone Güler', 'IMC-00001', savedImage),
  });
  assert.match(artwork(gulerTip)[0].src, /^\/players\/football\/arda-guler-/);
  assert.match(artwork(bobcekTip)[0].src, /^\/players\/football\/tomas-bobcek-/);
  const noPhoto = { ...gulerTip, player: 'Unknown' };
  assert.ok(artwork(noPhoto).every((row) => row.kind === 'club' && row.src?.startsWith('/team-logos/')));
});

test('a taken-down surname match shows the placeholder even when the earlier portrait remains on disk', (t) => {
  const artwork = fixtureArtwork(t, {
    'IMP-000549': fixturePlayer('Arda Güler', 'IMC-00002', blockedImage),
  });
  assert.deepEqual(artwork(gulerTip), [
    { name: 'Guler', kind: 'player', src: playerPlaceholder },
  ]);
});

test('all saved props tips retain their photo or use the appropriate badge or placeholder', {
  skip: process.env.PROPS_PORTRAIT_REPLAY ? false : 'requires a saved full props tip export',
}, () => {
  const rows = JSON.parse(fs.readFileSync(process.env.PROPS_PORTRAIT_REPLAY, 'utf8'));
  const h = harness({ savedSquads: true, identityRoot: root });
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
    if (legacyPhoto) assert.ok(['map', 'legacy'].includes(category), 'legacy photo lost for tip ' + row.id);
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

test('fixture crests follow stored club IDs without trusting the displayed team names', (t) => {
  const h = fixtureIdentityHarness(t, {}, { extraClubs: {
    'IMC-00052': { name: 'Sevilla', status: 'confirmed', image: savedImage },
    'IMC-00784': { name: 'Real Racing Club', status: 'confirmed' },
    'IMC-00999': { name: 'Real Racing Club', status: 'confirmed', image: blockedImage },
  } });
  const { getPropFixtureCrests } = h.load(path.join(root, 'src/lib/tip-artwork.ts'));
  const { smallTeamLogo } = h.load(path.join(root, 'src/lib/small-team-logo.ts'));
  const tip = {
    market: 'props', category: 'laliga', event: 'Sevilla vs Real Racing Club', player: 'Iker Luque',
    home_club_identity_id: 'IMC-00052', away_club_identity_id: 'IMC-00784',
  };
  const saved = getPropFixtureCrests(tip);
  assert.deepEqual(saved, {
    home: '/api/img/club/IMC-00052/128?v=3c716fea8e45',
    away: '/team-logos/la-liga/racing-santander.png',
  });
  assert.equal(smallTeamLogo(saved.away, 64), '/team-logos/thumbs-v1/la-liga/racing-santander-64.webp');
  assert.equal(getPropFixtureCrests({ ...tip, event: 'Sevilla vs Unrecognised abbreviation' }).away, saved.away);
  assert.equal(getPropFixtureCrests({ ...tip, event: 'Sevilla vs Barcelona' }).away, saved.away);
  assert.equal(getPropFixtureCrests({ ...tip, away_club_identity_id: 'IMC-00999' }).away, null);
  assert.equal(getPropFixtureCrests({ ...tip, away_club_identity_id: null }).away, saved.away);
  assert.equal(getPropFixtureCrests({ ...tip, away_club_identity_id: 'IMC-00888', event: 'Sevilla vs Barcelona' }).away, null);
  assert.equal(getPropFixtureCrests({ ...tip, market: 'tennis' }), undefined);
  assert.equal(h.counts().fetches, 0);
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
  assert.equal(artwork(pick)[1].src,'/players/atp/vbt-9837.webp');
  assert.equal(artwork({...pick,event:'Berrettini vs Cobolli'})[0].name,'Matteo Berrettini');
  assert.equal(pick.event,'Cobolli vs Berrettini','artwork must not change the saved pick');
});

test('Berrettini shorthand never overrides Jacopo, Challenger ambiguity or historical ATP records',()=>{
  const h=harness(); const artwork=h.load(path.join(root,'src/lib/tip-artwork.ts')).getTipArtwork;
  const pick={market:'tennis',category:'atp',event:'Matteo Berrettini vs Jacopo Berrettini',player:null,match_date:'2026-10-29'};
  assert.deepEqual(artwork(pick).map(p=>p.name),['Matteo Berrettini','Jacopo Berrettini']);
  // Jacopo has his own photo now. It is his, never Matteo's.
  assert.equal(artwork(pick)[1].src,'/players/atp/vbt-16845.webp');
  assert.notEqual(artwork(pick)[0].src,artwork(pick)[1].src);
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
  const url='/players/atp/vbt-84337.webp'; // our own copy, under his id
  assert.deepEqual(artwork(pick)[1],{name:'Pierluigi Basile',src:url,kind:'player'});
  assert.equal(artwork({...pick,event:'Basile vs Rei Sakamoto'})[0].src,url);
  assert.equal(artwork({...pick,id:1500})[1].src,null);
  assert.equal(artwork({...pick,event:'Ujvary vs Basile'})[1].src,null);
  assert.equal(artwork({...pick,event:'Ujvary vs Alessio Basile'})[1].src,null);
  assert.equal(artwork({...pick,event:'Sakamoto vs Pierluigi Basile'})[1].src,url);
  assert.equal(pick.event,'Sakamoto vs Basile');
});

test('the Guanzate Deckers vs Bertola pick resolves Alec Deckers from his surname', () => {
  const h = harness();
  const { getTipArtwork } = h.load(path.join(root, 'src/lib/tip-artwork.ts'));
  const { sitePhotoSource } = h.load(path.join(root, 'src/lib/site-photo-source.ts'));
  const pick = { market: 'tennis', category: 'challenger', event: 'Deckers vs Bertola', player: 'Deckers', match_date: '2026-12-15' };
  const url = '/players/atp/vbt-22369.webp'; // our own copy, under his id
  // The outside photo he had before stays allowed, so older saved picks that point at it still show.
  const outside = 'https://dutchopentournament.nl/wp-content/uploads/2023/07/Alec-Deckers-AD-15-juli-2023-Orange-Pictures.jpg';
  const [deckers, bertola] = getTipArtwork(pick);
  assert.deepEqual(deckers, { name: 'Alec Deckers', src: url, kind: 'player' });
  assert.equal(bertola.name, 'Remy Bertola');
  assert.notEqual(bertola.src, url);
  assert.equal(getTipArtwork({ ...pick, event: 'Bertola vs Alec Deckers' })[1].src, url);
  assert.notEqual(getTipArtwork({ ...pick, event: 'Other Deckers vs Bertola' })[0].src, url);
  assert.equal(sitePhotoSource(url), url);
  assert.equal(sitePhotoSource(outside), outside);
  assert.equal(sitePhotoSource('https://dutchopentournament.nl/other.jpg'), null);
  const config = ts.createSourceFile('next.config.ts', fs.readFileSync(path.join(root, 'next.config.ts'), 'utf8'), ts.ScriptTarget.Latest, true);
  const remotePatterns = [];
  function readPatterns(node) {
    if (ts.isPropertyAssignment(node) && node.name.getText(config) === 'remotePatterns' && ts.isArrayLiteralExpression(node.initializer)) {
      for (const entry of node.initializer.elements) {
        if (!ts.isObjectLiteralExpression(entry)) continue;
        remotePatterns.push(Object.fromEntries(entry.properties.filter(p =>
          ts.isPropertyAssignment(p) && ts.isStringLiteral(p.initializer)
        ).map(p => [p.name.getText(config), p.initializer.text])));
      }
    }
    ts.forEachChild(node, readPatterns);
  }
  readPatterns(config);
  const photo = new URL(outside);
  const rules = remotePatterns.filter(rule => rule.hostname === photo.hostname);
  assert.deepEqual(rules, [{ protocol: 'https', hostname: photo.hostname, pathname: photo.pathname, search: '' }]);
  const { matchRemotePattern } = require('next/dist/shared/lib/match-remote-pattern');
  assert.ok(matchRemotePattern(rules[0], photo));
  assert.equal(matchRemotePattern(rules[0], new URL('/other.jpg', outside)), false);
  assert.equal(matchRemotePattern(rules[0], new URL(outside + '?v=1')), false);
  assert.equal(h.counts().fetches, 0);
});
