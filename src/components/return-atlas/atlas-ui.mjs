import { mountProfitChart } from './profit-chart.mjs';
import { ownTennisPhoto, resolveAtlasPortraitFallback } from '../../lib/tennis-portrait.mjs';
import { countryFlag } from '../../lib/country-flag.mjs';

// `byName` is the men's editorial fallback. The women's pages turn it off: a photo is shown for an exact id only.
export function atlasPlayerPortrait(player, portraits, byName = true) {
  const ours = ownTennisPhoto(player.id);
  if (ours) return {url: ours};
  const saved = portraits?.[player.id];
  if (saved?.url) return saved;
  if (!byName) return null;
  const url = resolveAtlasPortraitFallback(player.name);
  return url ? {url} : null;
}
import { readAtlasResearch } from './research-links.mjs';
import { RANKING_DEFAULTS, RECORD_DEFAULTS, LINK_KEYS, SURFACES as surfaces, TIERS, viewToQuery, startingViews, viewForScope, describeView } from './atlas-view.mjs';
import { playerReturns } from '../../lib/atlas-player-links.mjs';
import { VARIANCE_RANGE, rangeLabel } from '../../lib/variance-range.mjs';
import { shareCardContent, drawShareCard } from './share-card.mjs';
import { observations, summarise, leaderboard, recentlyActivePlayers, ODDS_BANDS, resolveOddsRange, oddsRangeLabel, priceMoves, seasonSurfaceGrid, featuredMinimum, LUCK_MINIMUM, ROUNDS } from './returns-core.mjs';

// This isolated DOM renderer owns only its mount node; shared navigation stays in React.
// The women's page passes its own words, levels and links. These defaults are the men's page, unchanged.
const MENS={tiers:TIERS,tourShort:'ATP',portraits:true,hideLevel:null,
 playerPage:id=>playerReturns(id)?.href,
 levelLabel:r=>r.level==='Challenger-main'?'Challenger':'ATP',
 sourceLabel:r=>['Valuebetennis opening','Opening odds'].includes(r.source)?'Opening odds':['Valuebetennis','Last recorded pre-match'].includes(r.source)?'Last pre-match odds':r.source==='Il Margine capture'?'Pre-match captured odds':'Archived odds snapshot',
 recordNote:'The record combines last pre-match odds with archived snapshots and timestamp-checked pre-match captures. Not every archived price is verified as the closing price. Retirements, walkovers, team events and unresolved records are excluded.',
 priceNote:'Prices combine last pre-match odds, archived snapshots and timestamp-checked pre-match captures; not every archived price is verified as the closing price.',
 supplementNote:c=>`${(c.archive_supplement||0)+(c.captured_supplement||0)} supplemental snapshots / captures`};
export function mountAtlas(root,data,loadPlayer,savedFilters={},loadContext=async()=>new Map(),options={}){
const opt={...MENS,...options};
const {players,matches,metadata,eligibleRecords,portraits}=data;
const scope=data.scope||'ATP';
const look='ledger';
const archiveYears=[...metadata.years].sort((a,b)=>a-b);
const archiveRange=`${archiveYears[0]}–${archiveYears.at(-1)}`;
const currentPlayers=recentlyActivePlayers(matches,players,metadata.checkedAt);
const playerPool=()=>state.activity==='all'?players:currentPlayers;
root.innerHTML='<div id="atlas-app"></div><dialog id="atlas-player-dialog" aria-labelledby="detail-title"><button type="button" class="close-dialog" aria-label="Close player record"><svg class="ra-glyph" viewBox="0 0 20 20" aria-hidden="true" focusable="false"><path d="M5 5l10 10M15 5 5 15"/></svg></button><div id="atlas-player-detail"></div></dialog>';
const loadedPlayers=new Set();const pending=new Map();const matchById=new Map(matches.map(m=>[m.id,m]));
let destroyed=false;let loadSequence=0;
const formatDate=value=>new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(value+'T12:00:00Z'));
async function loadRecord(id,role,all,side,detailOdds){
 const sequence=++loadSequence;selected=id;
 const content=root.querySelector('#atlas-player-detail');
 content.innerHTML=`<h2 id="detail-title">${escape(byId[id].name)}</h2><p role="status">Loading match history…</p>`;
 if(!dialog.open)dialog.showModal();
 try{
  if(!pending.has(id))pending.set(id,loadPlayer(id).finally(()=>pending.delete(id)));
  const [details]=await Promise.all([pending.get(id),ensureContext()]);
  if(destroyed)return;
  for(const [key,event,score] of details){const match=matchById.get(key);if(match)Object.assign(match,{event,score});}
  loadedPlayers.add(id);
  if(sequence===loadSequence&&dialog.open)openPlayer(id,role,all,side,detailOdds);
 }catch{
  if(destroyed||sequence!==loadSequence||!dialog.open)return;
  content.innerHTML=`<h2 id="detail-title">${escape(byId[id].name)}</h2><p role="alert">We couldn’t load this player’s match history. Please try again.</p><button type="button" class="show-history" data-retry>Try again</button>`;
  content.querySelector('[data-retry]').addEventListener('click',()=>loadRecord(id,role,all,side,detailOdds),{once:true});
 }
}
// "Last 12 months" ends on the day the archive was checked, not on the visitor's date.
const since=(()=>{const day=new Date(metadata.checkedAt+'T12:00:00Z');day.setUTCFullYear(day.getUTCFullYear()-1);return day.toISOString().slice(0,10);})();
const defaults={...RANKING_DEFAULTS,since};
const research=readAtlasResearch(window.location.search,players);
const start=startingViews(window.location.search,{ids:research.ids,players:new Set(players.map(p=>p.id)),years:archiveYears,tiers:opt.tiers});
const state=viewForScope({...defaults,...savedFilters,...start.ranking},scope);
// Tournament names, levels and rounds arrive when a filter or a record first needs them.
let events=null,contextRequest=null,contextFailed=false;
const usesContext=view=>view.tier!=='all'||view.round!=='all'||view.tournament!=='all';
function ensureContext(){
 contextRequest??=loadContext().then(found=>{events=found;contextFailed=false;},()=>{contextRequest=null;contextFailed=true;});
 return contextRequest;
}
const colours={'outdoor-hard':'#8cbfdf',clay:'#de9a78',grass:'#9cc79a','indoor-hard':'#b0a2e3'};
const byId=Object.fromEntries(players.map(player=>[player.id,player]));
const viewText=view=>describeView(view,{events,name:id=>byId[id]?.name??'Opponent',range:archiveRange,tiers:opt.tiers});
let recordOpen=research.ids.length>0;
function syncLink(view,id){
 const url=new URL(window.location.href);
 for(const key of LINK_KEYS)url.searchParams.delete(key);
 if(id){url.searchParams.set('player',id);const other=research.ids.length>1&&research.ids.includes(id)&&research.ids.find(p=>p!==id);if(other)url.searchParams.set('compare',other);}
 for(const [key,value] of viewToQuery(view,id?RECORD_DEFAULTS:RANKING_DEFAULTS))url.searchParams.set(key,value);
 if(url.href!==window.location.href)window.history.replaceState(window.history.state,'',url);
}
async function copyLink(button){
 const label=button.querySelector('span');
 try{await navigator.clipboard.writeText(window.location.href);label.textContent='Link copied';}
 catch{label.textContent='Copy it from the address bar';}
 setTimeout(()=>{label.textContent='Copy link';},2500);
}
const app=root.querySelector('#atlas-app');
const dialog=root.querySelector('#atlas-player-dialog');
let selected=null;
let filtersOpen=false;
let loweredFrom=null;
let page=0;const pageSize=40;
const number=(value,precision=1)=>value===null?'—':`${value>=0?'+':''}${value.toFixed(precision)}`;
const tone=value=>value===null?'':value>=0?'positive':'negative';
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roleName=role=>role==='all'?'All matches':role==='favourite'?'Favourite':'Underdog';
const portraitFor=player=>opt.portraits?atlasPlayerPortrait(player,portraits,opt.portraitByName!==false):null;
// Women's pages: her country's flag in the corner, with or without a photo.
const flagFor=player=>{const flag=opt.flags?countryFlag(player.country):null;return flag?`<img class="avatar-flag" src="${flag}" alt="" width="20" height="15" loading="lazy" decoding="async">`:'';};
const avatar=player=>`<span class="avatar tone-${player.index%3} ${portraitFor(player)?'has-portrait':''}" aria-hidden="true"><span>${player.initials}</span>${portraitFor(player)?`<img src="${escape(portraitFor(player).url)}" alt="" width="96" height="96" loading="lazy" decoding="async" data-portrait>`:''}${flagFor(player)}</span>`;
function researchPanel(active){
 if(!research.ids.length)return research.missing?'<p class="research-notice" role="status">The linked player is not in this archive. Search the available records below.</p>':'';
 return `<section class="research-handoff" aria-label="Selected players"><div><span class="research-eyebrow">SELECTED PLAYERS</span><p>${escape(viewText({...RECORD_DEFAULTS,...start.record}))}</p></div><div class="research-player-links">${research.ids.map(id=>`<button type="button" data-research-player="${escape(id)}" aria-pressed="${id===active}">${avatar(byId[id])}<span>${escape(byId[id].name)}<small>${id===active?'Viewing returns':'View betting returns'}</small></span><span aria-hidden="true">↗</span></button>`).join('')}</div>${research.missing?'<p role="status">One linked player is not available in this archive.</p>':''}</section>`;
}
function openLinked(id){
 const {role,side,...view}={...RECORD_DEFAULTS,...start.record};
 openPlayer(id,role,false,side,view);
}
function bindResearch(scope){
 bindPortraits(scope);
 scope.querySelectorAll('[data-research-player]').forEach(button=>button.addEventListener('click',()=>{
  openLinked(button.dataset.researchPlayer);
 }));
}
function bindPortraits(scope){scope.querySelectorAll('[data-portrait]').forEach(img=>{const failed=()=>{img.hidden=true;img.parentElement.classList.remove('has-portrait');};img.addEventListener('error',failed,{once:true});if(img.complete&&!img.naturalWidth)failed();});}
function chart(values, small=false){
 const width=small?110:580,height=small?36:190,pad=small?2:14;
 const min=Math.min(0,...values),max=Math.max(0,...values),range=max-min||1;
 const x=i=>pad+(width-2*pad)*i/Math.max(1,values.length-1),y=v=>height-pad-(v-min)/range*(height-2*pad);
 const points=values.map((v,i)=>`${x(i).toFixed(2)},${y(v).toFixed(2)}`).join(' ');
 const color=values.at(-1)>=0?'var(--accent)':'var(--negative)';
 return `<svg class="${small?'spark':'chart'}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Cumulative flat-stake profit, ending ${number(values.at(-1))} units">${!small?[0,.5,1].map(t=>`<line x1="${pad}" x2="${width-pad}" y1="${pad+(height-2*pad)*t}" y2="${pad+(height-2*pad)*t}" stroke="var(--line)" stroke-dasharray="3 6"/>`).join(''):''}<line x1="${pad}" x2="${width-pad}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)"/><polygon points="${pad},${y(0)} ${points} ${width-pad},${y(0)}" fill="${color}" opacity=".06"/><polyline points="${points}" fill="none" stroke="${color}" stroke-width="${small?1.7:2.2}" stroke-linejoin="round"/><circle cx="${width-pad}" cy="${y(values.at(-1))}" r="${small?2:3}" fill="${color}"/>${!small?`<text x="${pad+2}" y="${Math.max(12,y(0)-6)}" fill="var(--muted)" font-size="9">0u</text>`:''}</svg>`;
}
function field(label,name,options,waiting=false){return `<label class="filter-field field-${name}"><span>${label}</span><select data-filter="${name}" ${waiting?'disabled':''}>${options.map(([value,title])=>`<option value="${value}" ${String(state[name])===String(value)?'selected':''}>${title}</option>`).join('')}</select>${name==='minimum'?'<small class="sample-help">Minimum within your selected odds range, season and surface.</small>':''}</label>`;}
function oddsControls(current){
 const choice=(id,label)=>`<button type="button" class="odds-choice" data-odds-choice="${id}" aria-pressed="${current.oddsRange===id}"><span>${label}</span><span class="odds-choice-check" aria-hidden="true">${current.oddsRange===id?'✓':'○'}</span></button>`;
 return `<div class="odds-controls"><span class="odds-field-label">Player’s odds range</span><details class="odds-picker"><summary data-odds-range data-selected-range="${current.oddsRange}" aria-label="Player’s odds range: ${escape(oddsRangeLabel(current))}"><span class="odds-picker-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 19V13m5 6V9m5 10V5m5 14V2" stroke-linecap="round"/></svg></span><span class="odds-picker-value"><strong>${escape(oddsRangeLabel(current))}</strong><small>Choose a price band</small></span><svg class="odds-picker-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary><div class="odds-menu"><div class="odds-menu-top">${choice('all','Any odds')}${choice('custom','Custom range')}</div><div class="odds-menu-groups">${['Short prices','Mid-range prices','Longer prices'].map((group,i)=>`<section class="odds-menu-group" aria-label="${group}"><h4><span class="odds-group-dot group-${i}" aria-hidden="true"></span>${group}</h4><div class="odds-choice-grid">${ODDS_BANDS.filter(b=>b.group===group).map(b=>choice(b.id,b.label)).join('')}</div></section>`).join('')}</div><p class="odds-menu-note">Ranges use the named player’s odds. A boundary price starts the next band: 2.50 belongs to 2.50–3.00.</p></div></details>${current.oddsRange==='custom'?`<form class="custom-odds" data-odds-form><label class="filter-field"><span>From (inclusive)</span><input name="oddsMin" type="number" min="1" step="any" inputmode="decimal" placeholder="e.g. 1.21" value="${escape(current.oddsMin)}"></label><label class="filter-field"><span>To (inclusive)</span><input name="oddsMax" type="number" min="1" step="any" inputmode="decimal" placeholder="No maximum" value="${escape(current.oddsMax)}"></label><button class="odds-apply" type="submit">Apply range</button><small>Leave either end blank for no limit. Apply to update the results.</small></form>`:''}<small class="odds-help">Also applies when betting against the player.</small></div>`;
}

function bindOddsControls(scope,current,change){
 scope.querySelectorAll('[data-odds-choice]').forEach(button=>button.addEventListener('click',()=>change({oddsRange:button.dataset.oddsChoice,oddsMin:current.oddsMin,oddsMax:current.oddsMax},'[data-odds-range]')));
 const picker=scope.querySelector('.odds-picker');
 picker?.addEventListener('keydown',event=>{if(event.key==='Escape'&&picker.open){event.preventDefault();event.stopPropagation();picker.open=false;picker.querySelector('summary').focus();}});
 const form=scope.querySelector('[data-odds-form]');
 form?.addEventListener('input',()=>form.elements.oddsMax.setCustomValidity(''));
 form?.addEventListener('submit',event=>{
  event.preventDefault();
  const next={oddsRange:'custom',oddsMin:form.elements.oddsMin.value,oddsMax:form.elements.oddsMax.value};
  if(!resolveOddsRange(next)){form.elements.oddsMax.setCustomValidity('Use prices above 1.00, with the upper price at least as large as the lower price.');form.reportValidity();return;}
  change(next,'.odds-apply');
 });
}
function oddsBreakdown(id,current){
 const all=summarise(observations(matches,id,{...current,oddsRange:'all'}));
 const bands=ODDS_BANDS.map(band=>({...band,...summarise(observations(matches,id,{...current,oddsRange:band.id}))}));
 return `<details class="odds-breakdown"><summary><span>Results by odds range<small>Select a band to filter the record</small></span><span class="breakdown-arrow" aria-hidden="true">⌄</span></summary><p>Ranges describe ${escape(byId[id].name)}. ${current.side==='opponent'?'Returns use their opponents’ odds.':'Returns use this player’s odds.'} Same season and surface filters; select a range to update the record below.</p><div class="detail-ledger"><table aria-label="Player returns by odds range"><thead><tr><th>Player’s odds</th><th>Bets</th><th>ROI</th><th class="band-extra-col">Bet W–L</th><th class="band-extra-col">Profit</th></tr></thead><tbody>${[{id:'all',label:'Any odds',...all},...bands].map(b=>`<tr class="${current.oddsRange===b.id?'selected-band':''}"><td><button type="button" data-odds-band="${b.id}" aria-pressed="${current.oddsRange===b.id}">${b.label}<span aria-hidden="true">${current.oddsRange===b.id?' ✓':' →'}</span></button>${b.bets>0&&b.bets<30?'<small class="sample-note">Small sample</small>':''}</td><td>${b.bets}</td><td class="${tone(b.roi)}">${number(b.roi)}${b.roi===null?'':'%'}<small class="band-mobile-extra">${b.wins}–${b.losses} W–L<br>${b.bets?number(b.profit)+'u':'—'} profit</small></td><td class="band-extra-col">${b.wins}–${b.losses}</td><td class="band-extra-col ${tone(b.profit)}">${b.bets?number(b.profit)+'u':'—'}</td></tr>`).join('')}</tbody></table></div><p>A boundary price starts the next band: 2.50 belongs to 2.50–3.00. Each match appears in one band. Small samples can be driven by a handful of wins.</p></details>`;
}
function strategySwitch(side, name='', detail=false){
 const icon=against=>`<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M${against?19:5} 3h8l-4 6z" fill="currentColor"/>${tennisBall(23,21,6.5,false)}${tennisBall(9,21,6.5,true)}</svg>`;
 return `<div class="strategy-switch ${detail?'detail-strategy':'board-strategy'}" role="group" aria-label="${detail?'Player record betting strategy':'Betting strategy'}">${[['player','Bet on'],['opponent','Bet against']].map(([value,label])=>`<button type="button" class="strategy-button strategy-${value}" ${detail?'data-detail-side':'data-side'}="${value}" aria-pressed="${side===value}"><span class="strategy-icon">${icon(value==='opponent')}</span><span class="strategy-copy"><strong>${label}</strong><small>${escape(name||(value==='player'?'The named player':'The named player’s opponent'))}</small></span><span class="strategy-indicator" aria-hidden="true">${side===value?'✓':'○'}</span><span class="strategy-state">${side===value?'Selected':'Choose'}</span></button>`).join('')}</div>`;
}
function playerSearch(){return `<label class="filter-field atlas-search"><span>Find a player</span><input type="search" data-filter="search" placeholder="Search player name…" value="${escape(state.search)}" aria-label="Search player name"></label>`;}
function sideField(){return `<div class="field-side"><span class="strategy-field-label">Betting strategy</span>${strategySwitch(state.side)}</div>`;}
const tierOptions=Object.entries(opt.tiers).filter(([key])=>scope==='ATP'?key!=='challenger':true);
const roundOptions=ROUNDS.map(round=>[round.id,round.label]);
const eventOptions=()=>[...(events??[])].map(([key,label])=>[key,escape(label)]).sort((a,b)=>a[1].localeCompare(b[1]));
function contextFields(){
 const waiting=!events,first=label=>[['all',contextFailed?'Unavailable, reopen to retry':waiting?'Loading…':label]];
 return `${(opt.hideLevel??scope==='Challenger')?'':field('Level','tier',[...first('All levels'),...(waiting?[]:tierOptions)],waiting)}${field('Round','round',[...first('All rounds'),...(waiting?[]:roundOptions)],waiting)}${field('Tournament','tournament',[...first('All tournaments'),...(waiting?[]:eventOptions())],waiting)}`;
}
function filters(withSide=true){return `<div class="filters">${field('Period','year',[['all',archiveRange],['last12','Last 12 months'],...archiveYears.toReversed().map(y=>[String(y),String(y)])])}${field('Surface','surface',[['all','All surfaces'],...Object.entries(surfaces)])}${contextFields()}${oddsControls(state)}${field('Matches in the record','minimum',[[0,'Any number'],[5,'5+ matches'],[10,'10+ matches'],[30,'30+ matches'],[50,'50+ matches'],[100,'100+ matches']])}${field('Players','activity',[['recent','Current players'],['all','All players']])}${withSide?sideField():''}</div>`;}

const roleDescription={all:'All player price roles, including equal prices',favourite:'The named player had shorter odds than their opponent',underdog:'The named player had longer odds than their opponent'};
// Authored pictograms share one grammar: the solid ball is the named player, the ring is
// their opponent. Size shows who the market favoured; the marker shows which side is backed.
// Labels and the adjacent price-role definition carry the filter's meaning.
const glyphSvg=(body,extra='')=>`<svg class="ra-glyph${extra}" viewBox="0 0 20 20" aria-hidden="true" focusable="false">${body}</svg>`;
const glyph={link:glyphSvg('<path d="M8.4 11.6a3 3 0 0 0 4.3 0l2.6-2.6a3 3 0 0 0-4.3-4.3l-1 1M11.6 8.4a3 3 0 0 0-4.3 0L4.7 11a3 3 0 0 0 4.3 4.3l1-1"/>'),picture:glyphSvg('<path d="M3 4.5h14v11H3zM3 13l4-4 3.5 3.5L13 10l4 3.5"/><circle cx="13" cy="7.5" r="1"/>'),open:glyphSvg('<path d="M6.5 13.5 13.5 6.5M8 6.5h5.5V12"/>'),reset:glyphSvg('<path d="M4.6 8A6 6 0 1 1 4 10.6M4.2 4v4h4"/>'),filters:glyphSvg('<path d="M3 6h6.3m4.4 0H17M3 14h2.3m4.4 0H17"/><circle cx="11.5" cy="6" r="2.2"/><circle cx="7.5" cy="14" r="2.2"/>'),chevron:glyphSvg('<path d="m5.5 7.5 4.5 4.5 4.5-4.5"/>',' ra-chevron')};
const roleHint={favourite:'Shorter odds',underdog:'Longer odds',all:'Every price'};
const round2=value=>+value.toFixed(2);
const tennisBall=(x,y,r,solid)=>`<circle cx="${x}" cy="${y}" r="${r}"${solid?' fill="currentColor"':' opacity=".6"'}/><path d="M${round2(x-r*.72)} ${round2(y-r*.7)}q${round2(r*.62)} ${round2(r*.7)} 0 ${round2(r*1.4)}M${round2(x+r*.72)} ${round2(y-r*.7)}q${round2(-r*.62)} ${round2(r*.7)} 0 ${round2(r*1.4)}" stroke-width="1.5"${solid?' stroke="#0f1721"':' opacity=".45"'}/>`;
function roleIcon(role){
 const [big,small,even]=[13,8,10.5];
 const shape=role==='favourite'?tennisBall(38,32,small,false)+tennisBall(17,27,big,true):role==='underdog'?tennisBall(33,27,big,false)+tennisBall(11,32,small,true):tennisBall(33,29.5,even,false)+tennisBall(16,29.5,even,true);
 return `<svg class="role-icon" viewBox="0 0 48 48" width="40" height="40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M3 44h42" stroke-dasharray="1 4" opacity=".5"/>${shape}</svg>`;
}
function tabs(){return `<div class="tabs" role="group" aria-label="Player role">${['favourite','underdog','all'].map(role=>`<button data-role="${role}" title="${roleDescription[role]}" class="${state.role===role?'active':''}" aria-pressed="${state.role===role}">${roleIcon(role)}<span>${roleName(role)}</span><small aria-hidden="true">${roleHint[role]}</small></button>`).join('')}</div>`;}
function feature(role){return leaderboard(matches,currentPlayers,{...state,role,search:'',minimum:featuredMinimum(state.minimum),sort:'roi',direction:'desc'})[0];}
function highlights(){
 const fav=feature('favourite'),dog=feature('underdog');
 return `<section class="metric-strip" aria-label="Historical leaderboard highlights within selected odds range">${[[state.side==='opponent'?'Best to oppose · favourite':'Best to back · favourite',fav,'favourite'],[state.side==='opponent'?'Best to oppose · underdog':'Best to back · underdog',dog,'underdog']].map(([label,player,role])=>player?`<button data-player="${player.id}" data-detail-role="${role}"><div class="metric-label">${label}</div><span class="metric-arrow" aria-hidden="true">${glyph.open}</span><div class="highlight-player">${avatar(player)}<div class="highlight-identity"><span class="highlight-name">${escape(player.name)}</span><strong class="${tone(player.roi)}">${number(player.roi)}%<small>ROI</small></strong></div></div>${chart(player.curve,true)}<div class="metric-note">${player.bets} bets · ${number(player.profit)}u · ${escape(oddsRangeLabel(state))} · current player</div></button>`:`<div><div class="metric-label">${label}</div><p>No matching sample</p><div class="metric-note">${escape(oddsRangeLabel(state))} · ${featuredMinimum(state.minimum)}+ matches required</div></div>`).join('')}<div><div class="metric-label">Explore the full record</div><div class="metric-main"><strong>${archiveYears.length}</strong><span>seasons · ${archiveRange}</span></div><div class="metric-note">Featured players: activity in this tour sample in the last 12 months. Older profiles remain under All players.</div></div></section>`;
}
function scoreboards(){return `<section class="scoreboard-splits" aria-label="Explore either price role">${['favourite','underdog'].map(role=>{const p=feature(role);return `<button class="scoreboard ${state.role===role?'active':''}" data-role="${role}"><span>${role==='favourite'?'01 / When expected to win':'02 / When the odds are against'} </span><div><small>${state.side==='opponent'?'Best to oppose':'Best to back'} · ${role}</small><strong class="${tone(p?.roi??null)}">${p?number(p.roi)+'%':'—'}</strong><em>Explore ↗</em></div></button>`;}).join('')}</section>`;}
function statusLine(list){return `<div class="filter-tail"><span><b>${list.length}</b> ${list.length===1?'player':'players'}${state.minimum?` · at least ${state.minimum} matches in this selection`:''} · ${escape(viewText(state))}</span><div><button type="button" class="subtle-button ra-copy" data-copy-link>${glyph.link}<span>Copy link</span></button><button class="subtle-button" data-reset>${glyph.reset}Reset filters</button></div></div>`;}
function caption(){return `<p class="selection-caption"><strong>${state.side==='opponent'?'Betting against the named player':'Betting on the named player'}</strong> ${state.role==='all'?'in all eligible matches':`when the named player was the ${state.role}`}. ${state.side==='opponent'?'The player stays the reference: each bet is on their opponent. Favourite / Underdog describes the named player. ':''}${state.surface==='all'?'All surfaces':surfaces[state.surface]}. <strong>Player’s odds: ${escape(oddsRangeLabel(state))}.</strong> Recorded odds. ROI is profit divided by stakes.</p>`;}
const beyondLuck=luck=>luck&&luck.position!=='inside'?`<em class="ra-beyond">${rangeLabel[luck.position]}</em>`:'';
function table(list){
 // Bar length is each ROI against the largest on this page. Presentation only.
 const peak=Math.max(1,...list.map(p=>Math.abs(p.roi??0)));
 const roiBar=roi=>roi===null?'':`<i class="roi-bar" aria-hidden="true"><b style="width:${(Math.abs(roi)/peak*50).toFixed(1)}%;${roi>=0?'left':'right'}:50%"></b></i>`;
 const head=(label,key,cls='')=>`<th class="${cls}"><button data-sort="${key}" aria-label="Sort by ${label}">${key==='roi'?'<span class="ra-sort-compact">ROI</span><span class="ra-sort-full">'+label+'</span>':label}${state.sort===key?(state.direction==='desc'?' ↓':' ↑'):''}</button></th>`;
 return `<div class="table-wrap"><table aria-label="${scope} player historical returns"><thead><tr>${head('Player','name')}${head(state.side==='opponent'?'ROI betting against':'ROI betting on','roi')}${head('Profit','profit','secondary-col')}${head('Bets','bets')}${head('Wins vs expected','winsAbove','secondary-col ra-expected-col')}<th class="wide-col">Median odds</th><th class="trend-col">Profit curve</th><th class="arrow-col"><span aria-hidden="true">↗</span></th></tr></thead><tbody>${list.length?list.map((p,i)=>`<tr><td><div class="player-cell"><span class="rank">${String(page*pageSize+i+1).padStart(2,'0')}</span><button class="name-button" data-player="${p.id}" aria-label="Open ${p.name} record">${avatar(p)}<span><span class="player-name">${p.name}</span><span class="player-country" style="display:block">${p.country||opt.tourShort} ${p.bets<30?'<span class="sample-note">Small sample</span>':' · View record ↗'}</span></span></button></div></td><td class="roi-value ${tone(p.roi)}">${number(p.roi)}%${roiBar(p.roi)}</td><td class="secondary-col num ${tone(p.profit)}">${number(p.profit)}u</td><td class="num">${p.bets}</td><td class="secondary-col num ra-expected-col"><span class="${tone(p.winsAbove)}">${number(p.winsAbove)}</span><small>${p.wins}–${p.losses} W–L<span>, ${p.expectedWins.toFixed(1)} expected</span></small>${beyondLuck(p.luck)}</td><td class="wide-col num">${p.median.toFixed(2)}</td><td class="trend-col">${chart(p.curve,true)}</td><td class="arrow-col"><button class="row-open" data-player="${p.id}" aria-label="View ${p.name}">${glyph.open}</button></td></tr>`).join(''):`<tr><td colspan="8" class="empty">${usesContext(state)&&!events?(contextFailed?'Tournament details could not load. Open Filters to try again.':'Loading tournaments and rounds…'):`No players have ${state.minimum || 1}+ matches in this selection.${Number(state.minimum)>5?' <button type="button" class="ra-lower" data-lower-minimum>Show 5+ matches</button>':' Try a longer period or fewer filters.'}`}</td></tr>`}</tbody></table></div>`;
}
function cards(list){return `<div class="player-grid">${list.length?list.map((p,i)=>`<article class="player-card"><div class="card-top">${avatar(p)}<span>${String(page*pageSize+i+1).padStart(2,'0')} / ${p.country||opt.tourShort}</span></div><h3>${p.name}</h3><div class="card-role">${roleName(state.role)} · ${state.side==='player'?'Betting on this player':'Betting against this player'}</div><div class="card-result"><div><strong class="${tone(p.roi)}">${number(p.roi)}%</strong><div class="card-result-label">Return on stakes</div></div>${chart(p.curve,true)}</div><div class="card-stats"><div><span>Bets</span><strong>${p.bets}</strong></div><div><span>Bet wins–losses</span><strong>${p.wins}–${p.losses}</strong></div><div><span>Profit</span><strong class="${tone(p.profit)}">${number(p.profit)}u</strong></div></div><button class="card-link" data-player="${p.id}">Open player record <span>↗</span></button></article>`).join(''):'<div class="empty">No matching players. Broaden your filters.</div>'}</div>`;}
function surfaceButtons(){return `<div class="court-key">${[['all','All courts'],...Object.entries(surfaces)].map(([key,label])=>`<button data-surface="${key}" class="surface-chip ${state.surface===key?'active':''}">${label}</button>`).join('')}</div>`;}
function method(){return `<details class="method" id="how-it-works"><summary>What these numbers mean</summary><div class="method-content"><section><h3>A fixed, comparable stake</h3><p>Each eligible match uses a hypothetical 1-unit stake. A win at 2.50 returns 1.50u profit; a loss is −1u. ROI is total profit ÷ total stakes.</p></section><section><h3>Wins vs expected</h3><p>We take the bookmaker margin out of both prices to get each side’s fair chance of winning, then add those chances up. If the prices implied 38 wins and the player won 43, that is +5 wins vs expected.</p></section><section><h3>The variance range</h3><p>${VARIANCE_RANGE} We show it from ${LUCK_MINIMUM} bets. With hundreds of players listed, a few will sit outside it by chance too.</p></section><section><h3>Favourite ≠ odds below 2.00</h3><p>A player is the favourite when their price is shorter than their opponent’s. Equal prices belong to “All matches” only. “Bet against the player” stakes 1u on their opponent at the opponent’s actual price. Favourite and Underdog always describe the named player, even when betting against them. Returns are recalculated from the bets placed, not simply reversed.</p></section><section><h3>Why filter by number of matches?</h3><p>A player with two lucky wins can top a return table. The sample filter hides very short records; it does not prove reliability. Choose “Any number” to include them.</p><h3>A record, not a prediction</h3><p>Completed ${scope} main-draw results matched to paired prices. ${opt.recordNote} Missing records can affect rankings; coverage is shown below.</p></section></div></details>`;}
function atlasPanels(list){
 const player=list[0];
 const metrics=player?Object.entries(surfaces).map(([key,label])=>({key,label,...summarise(observations(matches,player.id,{...state,surface:key}))})):[];
 return `<div class="surface-overview">${Object.entries(surfaces).map(([key,label])=>`<button class="surface-tile ${state.surface===key?'active':''}" data-surface="${state.surface===key?'all':key}" style="--surface:${colours[key]}"><span>${label}</span><small>${state.surface===key?'Selected · click to clear':'Explore this court ↗'}</small></button>`).join('')}</div><div class="atlas-summary"><section class="analysis-panel"><div class="analysis-title"><h3>${player?player.name:'Choose your cohort'}</h3>${player?`<button data-player="${player.id}">Full record ↗</button>`:''}</div><p>Top of this filtered leaderboard · historical returns</p><div class="atlas-large-number ${tone(player?.roi??null)}">${player?number(player.roi)+'%':'—'}</div><div class="atlas-stat-row"><span>Profit<strong>${player?number(player.profit)+'u':'—'}</strong></span><span>Bets<strong>${player?.bets??0}</strong></span><span>W–L<strong>${player?`${player.wins}–${player.losses}`:'—'}</strong></span></div>${player?chart(player.curve,true):''}</section><section class="analysis-panel"><h3>Same player. Different courts.</h3><p>${player?player.name:'No selection'} · ${roleName(state.role).toLowerCase()}</p>${metrics.map(m=>{const size=Math.min(48,Math.abs(m.roi??0)*1.3);return `<div class="surface-bar-row"><span>${m.label.replace('Outdoor ','').replace('Indoor hard','Indoor')}</span><div class="surface-track"><i style="width:${size}%;left:${m.roi>=0?50:50-size}%;background:${m.roi>=0?colours[m.key]:'var(--negative)'}"></i></div><b class="${tone(m.roi)}">${m.roi===null?'—':number(m.roi)+'%'}</b></div>`;}).join('')}</section></div>`;
}
function coverage(){return `<details class="coverage"><summary><span><b>${metadata.matches.toLocaleString()} matches with recorded odds · ${metadata.players} players</b><small>${metadata.years[0]}–${metadata.years.at(-1)} · Latest included match ${formatDate(metadata.through)}</small></span><span>View coverage ＋</span></summary><p><strong>Data checked ${formatDate(metadata.checkedAt)}.</strong> Each included match has a verified result and prices for both players. The season totals below show included matches against eligible completed matches in our results archive. Missing matches can affect returns and rankings. ${opt.priceNote}</p><div class="coverage-grid">${Object.entries(metadata.coverage).map(([year,c])=>`<div><b>${year}</b><strong>${c.accepted.toLocaleString()} / ${c.archive_completed_main_draw_matches.toLocaleString()}</strong><small>matched / completed matches in our results archive</small><span>${c.first} → ${c.last}</span><small>${opt.supplementNote(c)}</small></div>`).join('')}</div><p>Qualifying, team events, unfinished matches and unresolved records excluded. The latest included match is ${formatDate(metadata.through)}. Tour sample: ${scope} main-draw singles. No bookmaker substitution.</p></details>`;}
function playerCoverage(id,state){if(usesContext(state)||state.year==='last12'||state.opponent!=='all')return `${observations(matches,id,{...state,role:'all',oddsRange:'all'}).length} priced matches fit these filters. Coverage is measured by season and surface only.`;const eligible=eligibleRecords.filter(([p,d,s])=>p===id&&(state.year==='all'||d.startsWith(state.year))&&(state.surface==='all'||s===state.surface)).reduce((n,row)=>n+(row[3]??1),0);const priced=observations(matches,id,{...state,role:'all',oddsRange:'all'}).length;return `${priced} priced matches / ${eligible} completed matches in the results archive for this period and surface. Coverage includes all price roles and odds ranges.`;}
function render(){
 const waiting=usesContext(state)&&!events&&!contextFailed;
 if(waiting)ensureContext().then(()=>{if(!destroyed)render();});
 const list=waiting?[]:leaderboard(matches,playerPool(),state);
 if(!recordOpen)syncLink(state);
 page=Math.min(page,Math.max(0,Math.ceil(list.length/pageSize)-1));const visible=list.slice(page*pageSize,(page+1)*pageSize);
 const sectionHeading=`<div class="section-heading"><h2>${look==='match'?'The player board':'Player returns'}</h2><p class="tc-stamp">${scope} · Open a record ↗</p></div>`;
 const body=`${sectionHeading}${look==='atlas'?`<div class="category-row">${tabs()}</div>`:`<div class="ra-console"><div class="ra-console-group ra-group-role"><span class="ra-eyebrow" aria-hidden="true">Player’s price role</span><div class="category-row">${tabs()}<span>Historical returns · 1u per bet</span></div><p class="ra-legend" aria-hidden="true"><i class="ra-legend-ball"></i>Named player<i class="ra-legend-ring"></i>Opponent</p></div><div class="ra-console-group ra-group-side">${sideField()}</div><details class="atlas-filter-drawer" ${filtersOpen?'open':''}><summary>${glyph.filters}<span>Filters</span> <small>${escape(viewText(state))} · ${state.minimum}+ matches</small>${glyph.chevron}</summary>${filters(false)}</details></div>${playerSearch()}`}${statusLine(list)}${caption()}${look==='match'?cards(visible):table(visible)}<div class="under-table"><span>${list.length} player ${list.length===1?'record':'records'} · recorded odds · ROI bars are relative to the largest on this page</span>${list.length>pageSize?`<div class="pagination"><button data-page="${page-1}" ${page===0?'disabled':''} aria-label="Previous player page">← Previous</button><span>Page ${page+1} of ${Math.ceil(list.length/pageSize)}</span><button data-page="${page+1}" ${(page+1)*pageSize>=list.length?'disabled':''} aria-label="Next player page">Next →</button></div>`:''}<span>All results shown, including losses</span></div>`;
 app.innerHTML=(look==='atlas'?`<div class="atlas-layout" id="explorer"><aside class="atlas-side ${filtersOpen?'open':''}"><h2>Build your view</h2><button class="filter-toggle" aria-expanded="${filtersOpen}">Filters · year, surface & backing</button>${filters()}<button class="subtle-button" data-reset>${glyph.reset}Reset filters</button><div class="side-foot"><b>Paired odds</b><br>Matched player/opponent prices.<br>Completed ${scope} main draws.<br><br>Verified result joins. Coverage is incomplete.</div></aside><div class="atlas-main">${atlasPanels(list)}${body}${method()}</div></div>`:`<section class="workspace ra-workspace" id="explorer">${look==='match'?surfaceButtons():''}${body}</section>${look==='ledger'?highlights():scoreboards()}${look==='ledger'?`<div class="ledger-bottom"><section class="insight-card"><span class="insight-number">01 / CHANGE THE QUESTION</span><h3>What if you backed the opponent?</h3><p>Choose “Bet against the player” to see the return from backing each of their opponents at the opponent’s actual price. Their return is not simply the negative of this player’s.</p></section><section class="insight-card"><span class="insight-number">02 / LOOK BEYOND THE HEADLINE</span><h3>A big return needs context.</h3><p>Open any player to see the sample, profit curve and match ledger behind the percentage.</p></section></div>`:''}${coverage()}${method()}`);
 bind();
}
function bind(){
 const handoff=document.createElement('div');handoff.innerHTML=researchPanel();app.prepend(handoff);bindResearch(handoff);
 app.querySelector('.atlas-filter-drawer')?.addEventListener('toggle',event=>{const opened=event.currentTarget.open&&!filtersOpen;filtersOpen=event.currentTarget.open;if(opened&&app.querySelector('[data-filter="round"]:disabled')){contextFailed=false;ensureContext().then(()=>{if(!destroyed)render();});}});
 bindOddsControls(app,state,(next,focus)=>{Object.assign(state,next);page=0;const scroll=window.scrollY;render();app.querySelector(focus)?.focus({preventScroll:true});window.scrollTo(0,scroll);});
 app.querySelectorAll('[data-side]').forEach(el=>el.addEventListener('click',()=>{state.side=el.dataset.side;page=0;const scroll=window.scrollY;render();app.querySelector(`[data-side="${state.side}"]`).focus({preventScroll:true});window.scrollTo(0,scroll);}));
 bindPortraits(app);
 app.querySelectorAll('[data-page]').forEach(el=>el.addEventListener('click',()=>{page=Number(el.dataset.page);render();app.querySelector('.section-heading').scrollIntoView({block:'start'});}));
 app.querySelectorAll('[data-filter]').forEach(el=>el.addEventListener(el.tagName==='INPUT'?'input':'change',()=>{
   const cursor=el.selectionStart;const key=el.dataset.filter;state[key]=el.value;page=0;
   // Nobody plays one tournament 30 times in six seasons: start from 5, and undo it on the way out.
   if(key==='tournament'&&el.value!=='all'&&Number(state.minimum)>5){loweredFrom=state.minimum;state.minimum=5;}
   else if(key==='tournament'&&el.value==='all'&&loweredFrom){state.minimum=loweredFrom;loweredFrom=null;}
   else if(key==='minimum')loweredFrom=null;
   const isSearch=key==='search';const scroll=window.scrollY;render();
   if(isSearch){const input=app.querySelector('[data-filter="search"]');input.focus({preventScroll:true});try{input.setSelectionRange(cursor,cursor);}catch{}window.scrollTo(0,scroll);}
 }));
 app.querySelectorAll('[data-role]').forEach(el=>el.addEventListener('click',()=>{state.role=el.dataset.role;page=0;render();}));
 app.querySelectorAll('[data-surface]').forEach(el=>el.addEventListener('click',()=>{state.surface=el.dataset.surface;page=0;render();}));
 app.querySelectorAll('[data-sort]').forEach(el=>el.addEventListener('click',()=>{const key=el.dataset.sort;state.direction=state.sort===key&&state.direction==='desc'?'asc':'desc';state.sort=key;page=0;render();}));
 app.querySelectorAll('[data-player]').forEach(el=>el.addEventListener('click',()=>openPlayer(el.dataset.player,el.dataset.detailRole)));
 app.querySelectorAll('[data-reset]').forEach(el=>el.addEventListener('click',()=>{Object.assign(state,defaults);loweredFrom=null;page=0;render();}));
 app.querySelector('[data-lower-minimum]')?.addEventListener('click',()=>{state.minimum=5;page=0;render();});
 app.querySelector('[data-copy-link]')?.addEventListener('click',event=>copyLink(event.currentTarget));
 app.querySelector('.filter-toggle')?.addEventListener('click',event=>{filtersOpen=event.currentTarget.closest('aside').classList.toggle('open');event.currentTarget.setAttribute('aria-expanded',String(filtersOpen));});
}
function globalFilters(){return state;}
const cleared={year:'all',surface:'all',tier:'all',round:'all',tournament:'all',opponent:'all',oddsRange:'all',oddsMin:'',oddsMax:''};
const narrowed=view=>['year','surface','tier','round','tournament','opponent','oddsRange'].some(key=>view[key]!=='all');
// Only what this player has actually played, with the number of matches behind each choice.
function recordFilters(id,current){
 const all=observations(matches,id),count=key=>{const found=new Map();for(const row of all){const value=key(row);if(value!==undefined)found.set(value,(found.get(value)||0)+1);}return found;};
 const select=(label,name,first,options)=>options.length?`<label class="filter-field"><span>${label}</span><select data-record-filter="${name}"><option value="all">${first}</option>${options.map(([value,text,n])=>`<option value="${escape(value)}" ${String(current[name])===String(value)?'selected':''}>${escape(text)} (${n})</option>`).join('')}</select></label>`:'';
 const years=count(r=>r.date.slice(0,4)),courts=count(r=>r.surface),tiers=count(r=>r.tier),tournaments=count(r=>r.tournament),rivals=count(r=>r.opponent),recent=all.filter(r=>r.date>=since).length;
 const byName=(a,b)=>a[1].localeCompare(b[1]);
 return `<details class="ra-record-filters" ${narrowed(current)?'open':''}><summary>${glyph.filters}<span>Filter this record</span><small>Season, tournament, round, opponent</small>${glyph.chevron}</summary><div class="ra-record-fields">${select('Period','year','All seasons',[...(recent?[['last12','Last 12 months',recent]]:[]),...[...years].reverse().map(([y,n])=>[y,y,n])])}${select('Surface','surface','All surfaces',Object.keys(surfaces).filter(k=>courts.has(k)).map(k=>[k,surfaces[k],courts.get(k)]))}${select('Opponent','opponent','All opponents',[...rivals].map(([key,n])=>[key,byId[key].name,n]).sort((a,b)=>b[2]-a[2]||byName(a,b)))}${tiers.size>1?select('Level','tier','All levels',Object.keys(opt.tiers).filter(k=>tiers.has(k)).map(k=>[k,opt.tiers[k],tiers.get(k)])):''}${events?select('Round','round','All rounds',ROUNDS.map(r=>[r.id,r.label,all.filter(m=>r.codes.includes(m.round)).length]).filter(r=>r[2])):''}${events?select('Tournament','tournament','All tournaments',[...tournaments].map(([key,n])=>[key,events.get(key),n]).sort(byName)):''}</div></details>`;
}
async function shareImage(button,id,view,rows,summary){
 const label=button.querySelector('span'),player=byId[id],say=text=>{label.textContent=text;setTimeout(()=>{label.textContent='Share image';},2500);};
 try{
  label.textContent='Drawing…';
  const logo=await new Promise(done=>{const image=new Image();image.onload=()=>done(image);image.onerror=()=>done(null);image.src='/logo.png';});
  const canvas=drawShareCard(document.createElement('canvas'),shareCardContent({name:player.name,role:view.role,side:view.side,summary,view:viewText(view),scope}),rows,{logo,family:getComputedStyle(root).fontFamily});
  const blob=await new Promise(done=>canvas.toBlob(done,'image/png'));
  const file=new File([blob],`return-atlas-${player.name.normalize('NFKD').replace(/[^A-Za-z0-9]+/g,'-').toLowerCase()}.png`,{type:'image/png'});
  // Phones open their own share sheet; elsewhere the picture is saved to attach by hand.
  if(window.matchMedia('(pointer: coarse)').matches&&navigator.canShare?.({files:[file]})){
   await navigator.share({files:[file],text:`${player.name}: ${percent(summary.roi)} ROI over ${summary.bets} bets`,url:window.location.href});
   return say('Share image');
  }
  const link=document.createElement('a');link.href=URL.createObjectURL(file);link.download=file.name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
  say('Image saved');
 }catch(error){say(error?.name==='AbortError'?'Share image':'Could not make the image');}
}
const percent=value=>value===null?'—':`${number(value)}%`;
function luckPanel(summary){
 if(!summary.bets)return '';
 if(!summary.luck)return `<section class="ra-luck"><h3>Variance range</h3><p><strong>Too few bets to judge.</strong> We show the variance range from ${LUCK_MINIMUM} bets. This selection has ${summary.bets}.</p></section>`;
 const {low,high,position}=summary.luck;
 const min=Math.min(low,summary.roi,0),max=Math.max(high,summary.roi,0),margin=(max-min)*.06||1;
 const at=value=>(100*(value-min+margin)/(max-min+2*margin)).toFixed(2);
 const meaning={inside:'This return is no stronger than variance alone would explain.',above:'It is still a past record, not a forecast.',below:'The results were worse than variance usually explains.'}[position];
 return `<section class="ra-luck" data-position="${position}"><h3>Variance range</h3><p><strong>${rangeLabel[position]}.</strong> ${meaning} ${VARIANCE_RANGE}</p><div class="ra-luck-track" role="img" aria-label="ROI ${percent(summary.roi)}. Variance range from ${percent(low)} to ${percent(high)}."><i class="ra-luck-zone" style="left:${at(low)}%;right:${(100-at(high)).toFixed(2)}%"></i><i class="ra-luck-zero" style="left:${at(0)}%"></i><b class="ra-luck-dot ${tone(summary.roi)}" style="left:${at(summary.roi)}%"></b></div><div class="ra-luck-scale" aria-hidden="true"><span style="left:clamp(24px,${at(low)}%,calc(100% - 24px))">${percent(low)}</span><span style="left:clamp(24px,${at(high)}%,calc(100% - 24px))">${percent(high)}</span></div></section>`;
}
function movesPanel(id,rows,side){
 if(!rows.length)return '';
 const {covered,groups}=priceMoves(rows),name=escape(byId[id].name);
 const heading=`<section class="ra-moves"><h3>Opening to last price</h3>`;
 if(!covered)return `${heading}<p>We don’t have both prices for these matches. The comparison starts in 2022.</p></section>`;
 return `${heading}<p>How ${name}’s price moved before the match, and what ${side==='opponent'?'backing the opponent':'backing '+name} returned at each price (ROI). ${covered} of ${rows.length} bets have both.</p><div class="detail-ledger"><table aria-label="Returns by price move"><thead><tr><th>Move</th><th>Bets</th><th><span class="ra-long">ROI at </span>opening</th><th><span class="ra-long">ROI at </span>last price</th></tr></thead><tbody>${groups.map(g=>`<tr data-move="${g.id}"><td>${g.label}<small>${g.wins}–${g.losses} W–L</small></td><td>${g.bets}</td><td class="${tone(g.roiOpening)}">${percent(g.roiOpening)}</td><td class="${tone(g.roiClosing)}">${percent(g.roiClosing)}</td></tr>`).join('')}</tbody></table></div><p class="ra-foot">Shortened or drifted means the fair chance moved by one percentage point or more. The two switch rows repeat matches from the rows above. Nobody knows the move when the market opens, so this is not a system.</p></section>`;
}
// Rounds first, so a tiny loss reads 0% and never -0%.
const wholePercent=value=>{const whole=Math.round(value)||0;return `${whole>0?'+':''}${whole}%`;};
function gridPanel(id,current){
 const courts=Object.keys(surfaces),short={'outdoor-hard':'Hard',clay:'Clay',grass:'Grass','indoor-hard':'Indoor'};
 const rows=observations(matches,id,{...current,year:'all',surface:'all'});
 if(!rows.length)return '';
 const lines=[...seasonSurfaceGrid(rows,metadata.years,courts),...seasonSurfaceGrid(rows,['all'],courts)];
 const cell=(year,surface,value)=>{
  const chosen=String(current.year)===String(year)&&current.surface===surface;
  const name=`${year==='all'?'All seasons':year}, ${surface==='all'?'all surfaces':surfaces[surface]}`;
  if(!value.bets)return '<td><span class="ra-cell is-empty" aria-label="No bets">–</span></td>';
  const strength=value.bets<10?0:Math.min(46,8+Math.abs(value.roi)*1.1);
  return `<td><button type="button" class="ra-cell ${value.bets<10?'is-small':''}" data-grid-year="${year}" data-grid-surface="${surface}" aria-pressed="${chosen}" aria-label="${name}: ${percent(value.roi)} from ${value.bets} ${value.bets===1?'bet':'bets'}" style="--heat:${strength.toFixed(0)}%;--tone:${value.roi>=0?'var(--accent)':'var(--negative)'}"><strong>${wholePercent(value.roi)}</strong><small>${value.bets}</small></button></td>`;
 };
 return `<section class="ra-grid"><h3>Season by surface</h3><p>ROI, with the number of bets below it. Select a box to see only those matches. Boxes under 10 bets stay uncoloured.</p><table aria-label="ROI by season and surface"><thead><tr><th scope="col"><span class="sr-only">Season</span></th>${courts.map(s=>`<th scope="col">${short[s]}</th>`).join('')}<th scope="col">All</th></tr></thead><tbody>${lines.map(line=>`<tr class="${line.year==='all'?'is-total':''}"><th scope="row">${line.year==='all'?'All':line.year}</th>${line.cells.map(c=>cell(line.year,c.surface,c)).join('')}${cell(line.year,'all',line.all)}</tr>`).join('')}</tbody></table></section>`;
}
function openPlayer(id,detailRole,allMatches=false,detailSide,detailOdds={}){
 if(!Object.hasOwn(byId,id))return;
 if(!loadedPlayers.has(id)){loadRecord(id,detailRole,allMatches,detailSide,detailOdds);return;}

 const state={...globalFilters(),opponent:'all',...(detailRole?{role:detailRole}:{}),...(detailSide?{side:detailSide}:{}),...detailOdds};
 recordOpen=true;syncLink(state,id);
 selected=id;const player=byId[id];const rows=observations(matches,id,state),summary=summarise(rows);
 const parts=['all','favourite','underdog'].map(role=>({role,...summarise(observations(matches,id,{...state,role}))}));
 const segments=`<section class="detail-segmentation" aria-label="Returns by player price status"><h3>${state.side==='opponent'?'Bet against':'Bet on'} ${escape(player.name)}</h3><div class="detail-role-options" role="group" aria-label="Player record price status">${parts.map(p=>`<button type="button" data-detail-role="${p.role}" title="${roleDescription[p.role]}" aria-pressed="${state.role===p.role}">${roleIcon(p.role)}<span class="role-selected-mark" aria-hidden="true">✓</span><span class="role-title">${p.role==='all'?'All matches':p.role==='favourite'?'As favourite':'As underdog'}</span><strong class="${tone(p.roi)}">${number(p.roi)}${p.roi===null?'':'%'}</strong><small>${p.bets} ${p.bets===1?'bet':'bets'}</small></button>`).join('')}</div><p>Favourite = the shorter price of the two players. These groups always describe ${escape(player.name)}.</p></section>`;
 root.querySelector('#atlas-player-detail').innerHTML=`<p class="detail-eyebrow">${scope} / PLAYER RECORD</p><div class="detail-head">${avatar(player)}<div><h2 id="detail-title">${player.name}</h2><p>${escape(viewText(state))}</p></div></div>${strategySwitch(state.side,player.name,true)}${segments}${recordFilters(id,state)}<p class="selection-caption ra-now-showing" tabindex="-1"><strong>${state.side==='opponent'?'Betting against':'Betting on'} ${escape(player.name)}${state.role==='all'?'':' as '+state.role}</strong> · ${escape(viewText(state))}${narrowed(state)?' <button type="button" data-clear-view>Show everything</button>':''}<br>${state.side==='opponent'?`Each bet backs the opponent. Wins and losses describe your bets.`:'1u on every match at the recorded odds.'}</p><div class="ra-share" role="group" aria-label="Share this record"><button type="button" class="ra-copy" data-copy-link>${glyph.link}<span>Copy link</span></button><button type="button" data-share-image ${summary.bets?'':'disabled'}>${glyph.picture}<span>Share image</span></button>${opt.playerPage(id)?`<a href="${opt.playerPage(id)}">${glyph.open}<span>Player page</span></a>`:''}</div><div class="detail-stats"><div class="detail-stat"><span>${state.side==='opponent'?'ROI betting against':'ROI betting on'}</span><strong class="${tone(summary.roi)}">${number(summary.roi)}${summary.roi===null?'':'%'}</strong></div><div class="detail-stat"><span>Net profit</span><strong class="${tone(summary.profit)}">${number(summary.profit)}u</strong></div><div class="detail-stat"><span>Bets</span><strong>${summary.bets}</strong>${summary.bets>0&&summary.bets<30?'<span class="sample-note">Small sample</span>':''}<small>${summary.wins}–${summary.losses} W–L</small></div><div class="detail-stat"><span>Wins vs expected</span><strong class="${tone(summary.bets?summary.winsAbove:null)}">${summary.bets?number(summary.winsAbove):'—'}</strong><small>${summary.expectedWins.toFixed(1)} expected</small></div></div><section class="chart-block interactive-profit" data-profit-chart data-scope="${scope}" aria-label="Interactive profit history"></section>${luckPanel(summary)}${movesPanel(id,rows,state.side)}${gridPanel(id,state)}<div class="detail-odds-controls">${oddsControls(state)}</div>${oddsBreakdown(id,state)}<p class="player-coverage">${playerCoverage(id,state)}</p><details class="season-record"><summary>Season totals with profit and wins</summary><div class="detail-ledger"><table><thead><tr><th>Year</th><th>Bets</th><th>Bet W–L</th><th>Profit</th><th>ROI</th></tr></thead><tbody>${metadata.years.filter(y=>state.year==='all'||rows.some(r=>r.date.startsWith(String(y)))).map(y=>{const a=summarise(rows.filter(r=>r.date.startsWith(String(y))));return `<tr><td>${y}</td><td>${a.bets}</td><td>${a.wins}–${a.losses}</td><td class="${tone(a.profit)}">${number(a.profit)}u</td><td class="${tone(a.roi)}">${number(a.roi)}${a.roi===null?'':'%'}</td></tr>`;}).join('')}</tbody></table></div><p class="selection-caption">Largest winning bet: ${number(Math.max(0,...rows.filter(r=>r.won).map(r=>r.profit)))}u. A single long-priced winner can strongly affect ROI.</p></details><h3 class="detail-subtitle">${scope} match ledger <span style="font-size:11px;font-weight:400;color:var(--muted)">· ${allMatches?'all matching':`latest ${Math.min(30,rows.length)}`} matches</span></h3><div class="detail-ledger"><table aria-label="Player historical match ledger"><thead><tr><th>Date / opponent</th><th class="ledger-event">Court</th><th>Odds backed</th><th>Bet W/L</th><th>Profit</th></tr></thead><tbody>${(allMatches?[...rows]:rows.slice(-30)).reverse().map(r=>`<tr><td><span style="display:block;color:var(--muted);font-size:9px;margin-bottom:5px">${r.date}</span>${escape(byId[r.opponent].name)}<small class="ledger-context">Bet on: ${escape(state.side==='opponent'?byId[r.opponent].name:player.name)}<br>Player’s odds: ${r.openPlayer?`opened ${r.openPlayer}, last ${r.playerOdds}`:r.playerOdds}<br>${opt.levelLabel(r)} · ${escape(r.event)} · ${escape(r.score)}<br>${escape(opt.sourceLabel(r))}</small></td><td class="ledger-event">${surfaces[r.surface]}</td><td>${r.odds.toFixed(2)}</td><td class="${r.won?'positive':'negative'}">${r.won?'W':'L'}</td><td class="${tone(r.profit)}">${number(r.profit,2)}u</td></tr>`).join('')||'<tr><td colspan="5">No matching records.</td></tr>'}</tbody></table></div>${!allMatches&&rows.length>30?`<button class="show-history" data-show-all>Show all ${rows.length} matches ↓</button>`:''}<p class="details-demo">Historical returns from recorded odds. Scores show the winner first. <a href="/return-atlas/credits" target="_blank" rel="noopener">Data &amp; photo credits</a>.</p>`;
 if(research.ids.length>1||research.missing){const handoff=document.createElement('div');handoff.innerHTML=researchPanel(id);root.querySelector('#atlas-player-detail').prepend(handoff);bindResearch(handoff);}
 mountProfitChart(dialog.querySelector('[data-profit-chart]'),rows,byId,{side:state.side,drawdown:summary.drawdown});
 const changeOdds=(next,focus)=>{
  const scroll=dialog.scrollTop;
  const expanded=dialog.querySelector('.odds-breakdown').open,filtering=dialog.querySelector('.ra-record-filters').open;
  openPlayer(id,state.role,allMatches,state.side,{...detailOdds,...next});
  dialog.querySelector('.odds-breakdown').open=expanded;
  if(filtering)dialog.querySelector('.ra-record-filters').open=true;
  dialog.scrollTop=scroll;dialog.querySelector(focus)?.focus({preventScroll:true});
 };
 bindOddsControls(dialog,state,changeOdds);
 dialog.querySelectorAll('[data-record-filter]').forEach(select=>select.addEventListener('change',()=>changeOdds({[select.dataset.recordFilter]:select.value},`[data-record-filter="${select.dataset.recordFilter}"]`)));
 dialog.querySelector('[data-copy-link]').addEventListener('click',event=>copyLink(event.currentTarget));
 dialog.querySelector('[data-share-image]').addEventListener('click',event=>shareImage(event.currentTarget,id,state,rows,summary));
 dialog.querySelectorAll('[data-grid-year]').forEach(button=>button.addEventListener('click',()=>{
  const {gridYear:year,gridSurface:surface}=button.dataset,clear=button.getAttribute('aria-pressed')==='true';
  changeOdds(clear?{year:'all',surface:'all'}:{year,surface},`[data-grid-year="${year}"][data-grid-surface="${surface}"]`);
 }));
 dialog.querySelector('[data-clear-view]')?.addEventListener('click',()=>changeOdds(cleared,'.ra-now-showing'));
 dialog.querySelectorAll('[data-odds-band]').forEach(button=>button.addEventListener('click',()=>changeOdds({oddsRange:button.dataset.oddsBand,oddsMin:state.oddsMin,oddsMax:state.oddsMax},`[data-odds-band="${button.dataset.oddsBand}"]`)));
 dialog.querySelectorAll('[data-detail-role]').forEach(button=>button.addEventListener('click',()=>{const role=button.dataset.detailRole;if(role===state.role)return;const scrollTop=dialog.scrollTop;const expanded=dialog.querySelector('.odds-breakdown').open;openPlayer(id,role,allMatches,state.side,detailOdds);dialog.querySelector('.odds-breakdown').open=expanded;dialog.scrollTop=scrollTop;dialog.querySelector(`[data-detail-role="${role}"]`).focus({preventScroll:true});}));
 dialog.querySelectorAll('[data-detail-side]').forEach(button=>button.addEventListener('click',()=>{const side=button.dataset.detailSide;if(side===state.side)return;const scrollTop=dialog.scrollTop;const expanded=dialog.querySelector('.odds-breakdown').open;openPlayer(id,state.role,allMatches,side,detailOdds);dialog.querySelector('.odds-breakdown').open=expanded;dialog.scrollTop=scrollTop;dialog.querySelector(`[data-detail-side="${side}"]`).focus({preventScroll:true});}));
 dialog.querySelector('[data-show-all]')?.addEventListener('click',()=>openPlayer(id,state.role,true,state.side,detailOdds));bindPortraits(dialog);if(!dialog.open)dialog.showModal();if(allMatches)dialog.querySelector('.detail-subtitle').scrollIntoView();else dialog.scrollTop=0;
}
root.querySelector('.close-dialog').addEventListener('click',()=>dialog.close());
dialog.addEventListener('click',event=>{if(event.target===dialog&&event.clientX<dialog.getBoundingClientRect().left)dialog.close();});
dialog.addEventListener('close',()=>{loadSequence++;recordOpen=false;if(destroyed)return;syncLink(state);app.querySelector(`[data-player="${selected}"]`)?.focus({preventScroll:true});});
render();
if(research.ids.length)openLinked(research.ids[0]);
return ()=>{Object.assign(savedFilters,state);destroyed=true;loadSequence++;if(dialog.open)dialog.close();root.replaceChildren();};

}
