import hosts from '../data/challenger-host-countries.json' with {type:'json'};
const surfaces = {1:'outdoor-hard',2:'clay',3:'indoor-hard',5:'grass'};
const names = new Intl.DisplayNames(['en-GB'],{type:'region'});
function eventName(value) {
  return String(value).normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase()
    .replace(/^atp\s+/,'').replace(/\bchallenger\b(?:\s+(?:50|75|100|125|175))?/g,'')
    .replace(/\s+[-–—]\s+(?:r\d+|q\d+|qf|sf|f|final|semi.?finals?|quarter.?finals?|qualif\w*(?:\s+[rq]?\d+)?)$/i,'')
    .replace(/[^\p{L}\d]+/gu,' ').trim();
}
export function challengerEdition(event,date,qualifying,editions) {
  const wanted = eventName(event);
  if (!wanted || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  const at = Date.parse(date);
  const candidates = editions.filter(row=>{
    const day=(at-Date.parse(String(row.date).slice(0,10)))/86400000;
    return Number(row.rank)===1 && day>=(qualifying?-3:0) && day<=(qualifying?2:6);
  });
  let hits=candidates.filter(row=>eventName(row.name)===wanted);
  if (!hits.length && !/ \d+$/.test(wanted)) hits=candidates.filter(row=>eventName(row.name).replace(/ \d+$/,'')===wanted);
  if (hits.length!==1) return null;
  const edition=hits[0], code=hosts[edition.country], surface=surfaces[edition.court_id]||'unknown';
  return { surface, displayName:String(edition.name).replace(/\s+Challenger$/i,'').trim(), country:/^[a-z]{2}$/.test(code||'')?{code,name:names.of(code.toUpperCase()),flag:'/flags/'+code+'.png'}:null };
}
export function enrichChallengerVenues(board,editions) {
  const enrich=(f,day)=>f.tour==='Challenger'? {...f,venue:challengerEdition(f.event,day,f.qualifying,editions)}:f;
  return {...board, fixtures:board.fixtures.map(f=>enrich(f,f.start.slice(0,10))),
    results:board.results?{...board.results,matches:board.results.matches.map(m=>enrich(m,m.date))}:board.results};
}
