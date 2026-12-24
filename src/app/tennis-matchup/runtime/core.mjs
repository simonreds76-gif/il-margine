import {fairProbability,luckBand,LUCK_MINIMUM} from '../../../components/return-atlas/returns-core.mjs';
export const METRICS = {
  serve: ['Service points won', 'service points'],
  return: ['Return points won', 'return points'],
  first: ['First-serve points won', 'first-serve points'],
  second: ['Second-serve points won', 'second-serve points'],
  aces: ['Aces', 'An untouched serve that wins the point'],
  doubleFaults: ['Double faults', 'Two missed serves that lose the point'],
};
export const SURFACES = {'outdoor-hard':'Outdoor hard','indoor-hard':'Indoor hard',clay:'Clay',grass:'Grass'};

export function startDate(asOf, months, from = '2021-01-01') {
  if (months === 'archive') return from;
  const end = new Date(`${asOf}T00:00:00Z`);
  const first = new Date(Date.UTC(end.getUTCFullYear(),end.getUTCMonth()-Number(months),1));
  const lastDay = new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+1,0)).getUTCDate();
  first.setUTCDate(Math.min(end.getUTCDate(),lastDay));
  return [first.toISOString().slice(0,10),from].sort().at(-1);
}

// The same margin-free chance as the Return Atlas, so both pages count the same wins expected.
export function marketProbability(own, other) {
  if (!Number.isFinite(own) || !Number.isFinite(other) || own<=1 || other<=1) return null;
  const first=Math.min(own,other), chance=fairProbability(first,Math.max(own,other));
  return own===first?chance:1-chance;
}

/** What 1u on the player in each priced match returned, and whether luck alone explains it. */
export function returns(rows) {
  const bets=rows.filter(r=>r.probability!==null).map(r=>({odds:r.odds,fair:r.probability,profit:r.won?r.odds-1:-1}));
  if(!bets.length) return {bets:0,profit:0,roi:null,luck:null};
  const profit=bets.reduce((n,b)=>n+b.profit,0), roi=100*profit/bets.length;
  if(bets.length<LUCK_MINIMUM) return {bets:bets.length,profit,roi,luck:null};
  const end=luckBand(bets).at(-1), low=100*end.low/bets.length, high=100*end.high/bets.length;
  return {bets:bets.length,profit,roi,luck:{low,high,position:roi>high?'above':roi<low?'below':'inside'}};
}

export function rowsFor(data, player, filters) {
  const h2h = filters.opponent !== undefined;
  const start = startDate(filters.asOf, filters.months, h2h ? data.historyFrom : undefined);
  return [...data.matches,...(h2h ? data.results ?? [] : [])].filter(m => (m.p1===player || m.p2===player)
    && (filters.opponent===undefined || (m.p1===player?m.p2:m.p1)===filters.opponent)
    && m.date>=start && m.date<filters.asOf
    && (filters.surface==='all' || m.surface===filters.surface)
    && (filters.region==='all' || m.region===filters.region)
    && (filters.country==='all' || m.country===filters.country))
    .map(m=>{
      const first=m.p1===player;
      return {...m,won:m.winner===(first?0:1),opponent:first?m.p2:m.p1,odds:first?m.o1:m.o2,
        probability:marketProbability(first?m.o1:m.o2,first?m.o2:m.o1),
        stats:first?m.stats1:m.stats2};
    }).sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id));
}

export function recordedCount(stats,key) {
  const pair=stats?.[key];
  return Array.isArray(pair)&&pair.length===2&&pair.every(Number.isFinite)&&pair[1]>0&&pair[0]>=0&&pair[0]<=pair[1]?pair[0]:null;
}

export function summary(rows) {
  const wins=rows.reduce((n,r)=>n+Number(r.won),0);
  const priced=rows.filter(r=>r.probability!==null);
  const expected=priced.reduce((n,r)=>n+r.probability,0);
  const actual=priced.reduce((n,r)=>n+Number(r.won),0);
  const metrics={};
  for(const key of Object.keys(METRICS)) {
    let numerator=0,denominator=0,matches=0;
    for(const row of rows) {
      const rate=row.stats?.[key];
      if(!Array.isArray(rate)||rate.length!==2||!rate.every(Number.isFinite)||rate[1]<=0||rate[0]<0||rate[0]>rate[1]) continue;
      numerator+=rate[0];denominator+=rate[1];matches++;
    }
    metrics[key]={numerator,denominator,matches,perMatch:matches?numerator/matches:null,rate:denominator?100*numerator/denominator:null};
  }
  return {n:rows.length,wins,losses:rows.length-wins,winRate:rows.length?100*wins/rows.length:null,
    priced:priced.length,expected,actual,
    residual:priced.length?actual-expected:null,
    residualPer100:priced.length?100*(actual-expected)/priced.length:null,
    first:rows[0]?.date,last:rows.at(-1)?.date,metrics};
}
