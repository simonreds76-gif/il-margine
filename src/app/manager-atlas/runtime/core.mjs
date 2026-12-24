import { clubViewFromQuery, clubViewToQuery, observations, eligible, seasonMatches, latestSeason, summary, secondLeagues } from '../../../components/football-atlas/football-core.ts';

/** Results survive absent prices; price-dependent filters require recorded odds. */
export function managerHistory(fixtures, manager, f, opponent='all', club='all', latest=latestSeason(fixtures)) {
  const priced=managerRows(fixtures,manager,f,opponent,club,latest);
  if(f.role!=='all'||f.min>1||f.max!==Infinity)return priced;
  const selected=fixtures.filter(m=>{
    const home=m.homeManager===manager,away=m.awayManager===manager;
    return (home||away)&&(opponent==='all'||(home?m.awayManager:m.homeManager)===opponent)
      &&(club==='all'||(home?m.away:m.home)===club)&&seasonMatches(m.season,f.season,latest);
  });
  const pricedById=new Map(priced.map(r=>[r.id,r]));
  const teams=new Set(selected.map(m=>m.homeManager===manager?m.home:m.away));
  return [...teams].flatMap(team=>eligible(selected.filter(m=>(m.homeManager===manager?m.home:m.away)===team),team,{...f,season:'all'}).map(m=>{
    if(pricedById.has(m.id))return pricedById.get(m.id);
    const home=m.homeManager===manager;
    return {...m,team,opponent:home?m.away:m.home,venue:home?'home':'away',price:null,profit:null,
      result:m.hg===m.ag?'D':(home?m.hg>m.ag:m.ag>m.hg)?'W':'L'};
  })).sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id));
}

export function resultRecord(rows) {
  return rows.reduce((r,m)=>(r[m.result]++,r),{W:0,D:0,L:0});
}

export function managerRows(fixtures, manager, f, opponent='all', club='all', latest=latestSeason(fixtures)) {
  const selected=fixtures.filter(m=>{
    const home=m.homeManager===manager, away=m.awayManager===manager;
    return (home||away) && (opponent==='all'||(home?m.awayManager:m.homeManager)===opponent)
      && (club==='all'||(home?m.away:m.home)===club) && seasonMatches(m.season,f.season,latest);
  });
  const teams=new Set(selected.map(m=>m.homeManager===manager?m.home:m.away));
  return [...teams].flatMap(team=>observations(selected.filter(m=>(m.homeManager===manager?m.home:m.away)===team),team,{...f,season:'all'}))
    .sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id));
}

export function clubRecords(rows){
  const clubs=new Map();
  for(const row of rows){if(!clubs.has(row.team))clubs.set(row.team,[]);clubs.get(row.team).push(row);}
  return [...clubs].map(([club,matches])=>({club,first:matches[0].date,last:matches.at(-1).date,...summary(matches)})).sort((a,b)=>b.bets-a.bets);
}

/** Each manager's own fixtures, so a table of hundreds never rereads the whole archive. */
export function fixturesByManager(fixtures) {
  const index=new Map();
  for(const m of fixtures)for(const id of new Set([m.homeManager,m.awayManager])){if(!index.has(id))index.set(id,[]);index.get(id).push(m);}
  return index;
}

/** Who took charge of each club's latest league match this season: manager ID -> club. */
export function inCharge(fixtures) {
  const latest=latestSeason(fixtures),last=new Map();
  for(const m of fixtures)if(m.season===latest)for(const [club,id] of [[m.home,m.homeManager],[m.away,m.awayManager]])if(!last.has(club)||last.get(club).date<=m.date)last.set(club,{id,date:m.date});
  return new Map([...last].map(([club,{id}])=>[id,club]));
}

/** Every manager he has met in this selection, most meetings first. */
export function opponentRecords(rows) {
  const met=new Map();
  for(const row of rows){const id=row.venue==='home'?row.awayManager:row.homeManager;if(!met.has(id))met.set(id,[]);met.get(id).push(row);}
  return [...met].map(([id,matches])=>({id,...summary(matches)})).sort((a,b)=>b.bets-a.bets||b.profit-a.profit);
}

/** Same address rules as Club returns, with a manager, the club he managed and the manager he faced. */
export function managerViewToQuery({filters,ranking,manager,club,against}) {
  const query=clubViewToQuery({filters,ranking,club:null});
  for(const [key,value] of Object.entries({manager,at:club,against}))if(value)query.set(key,value);
  return query;
}
export function managerViewFromQuery(search) {
  const query=new URLSearchParams(search),{filters,ranking}=clubViewFromQuery(search),id=key=>/^mgr-\d+$/.test(query.get(key)??'')?query.get(key):null,club=query.get('at');
  if(filters.league in secondLeagues)filters.league='all'; // Managers are only known in the top five.
  return {filters,ranking,manager:id('manager'),club:club&&club.length<=60?club:null,against:id('against')};
}
