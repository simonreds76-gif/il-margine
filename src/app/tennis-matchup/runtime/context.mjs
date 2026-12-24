const dayMs=86400000;
const stamp=v=>Date.parse(v+'T00:00:00Z');

export function scheduleDays(summary,asOf){
  if(!summary)return [];
  return Array.from({length:14},(_,i)=>{
    const date=new Date(stamp(asOf)-(14-i)*dayMs).toISOString().slice(0,10);
    return {date,count:summary.fortnight.rows.filter(r=>r.date===date).length,recent:i>=7};
  });
}

export function scheduleSummary(schedule,asOf,meta,mapped=true){
  if(!meta?.from||!mapped||asOf<meta.from||asOf>meta.asOf)return null;
  const rows=(schedule??[]).filter(r=>r.date<asOf&&r.date>=meta.from);
  const window=n=>{const from=stamp(asOf)-n*dayMs;const recent=rows.filter(r=>stamp(r.date)>=from);return {matches:recent.length,sets:recent.reduce((n,r)=>n+r.sets,0),games:recent.reduce((n,r)=>n+r.games,0),retirements:recent.filter(r=>r.retired).length,rows:recent};};
  const last=[...rows].sort((a,b)=>b.date.localeCompare(a.date))[0];
  return {week:window(7),fortnight:window(14),last,gap:last?Math.round((stamp(asOf)-stamp(last.date))/dayMs):null};
}
