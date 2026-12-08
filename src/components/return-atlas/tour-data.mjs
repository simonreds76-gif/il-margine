import { decodeAtlas } from './decode.mjs';

export function challengerData(index, checkedAt) {
  if (index.tour !== 'Challenger' || !Array.isArray(index.events) || !Array.isArray(index.scores)) throw new Error('Invalid Challenger index');
  const data = decodeAtlas(index, checkedAt);
  data.matches.forEach((match, i) => {
    const row = index.matches[i];
    if(match.id!==row[0]) throw new Error("Challenger row order mismatch");
    Object.assign(match, {level:'Challenger-main', event:index.events[row[9]], score:index.scores[row[10]]});
  });
  data.eligibleRecords = index.eligible.map(([p,year,s,n]) => [index.players[p].id, year, index.surfaces[s], n]);
  return {...data, portraits:{}, scope:'Challenger'};
}

export function combinedData(atp, challenger) {
  const matches = [...atp.matches, ...challenger.matches];
  if (new Set(matches.map(m => m.id)).size !== matches.length) throw new Error('Duplicate cross-tour fixture');
  const players = new Map(challenger.players.map(player => [player.id,player]));
  for (const player of atp.players) players.set(player.id,player);
  const roster = [...players.values()].map((p,index)=>({...p,index}));
  const years = [...new Set([...atp.metadata.years,...challenger.metadata.years])].sort();
  const coverage = {};
  for (const year of years) {
    const rows=[atp.metadata.coverage[year],challenger.metadata.coverage[year]].filter(Boolean);
    const sum=k=>rows.reduce((total,row)=>total+(row[k]||0),0);
    coverage[year]={accepted:sum('accepted'),archive_completed_main_draw_matches:sum('archive_completed_main_draw_matches'),
      archive_supplement:sum('archive_supplement'),captured_supplement:sum('captured_supplement'),
      first:rows.map(r=>r.first).filter(Boolean).sort()[0],last:rows.map(r=>r.last).filter(Boolean).sort().at(-1)};
  }
  return {players:roster, matches, portraits:atp.portraits, scope:'ATP + Challenger',
    eligibleRecords:[...atp.eligibleRecords,...challenger.eligibleRecords],
    metadata:{matches:matches.length,players:players.size,coverage,years,through:[atp.metadata.through,challenger.metadata.through].sort().at(-1),
      checkedAt:[atp.metadata.checkedAt,challenger.metadata.checkedAt].sort().at(-1)}};
}
