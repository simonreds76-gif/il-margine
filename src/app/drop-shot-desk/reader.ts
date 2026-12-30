import "server-only";
import { deskTournament, type TournamentLabels } from "./tournament-labels";
import type { HostTournaments } from "./host-country";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { SCAN_VALIDITY_MS, markQualifyingMatches, sameMoveEvent, verifiedPreMatchReference } from "./desk";
import { inCircuit, type Circuit, type Move, type Fixture, type Quote, type Limit, type LimitRun } from "./types";

const storage = () => getSupabaseAdmin().storage.from("tennis-price-moves-private");
// A brief transport outage on one saved object must not discard a whole board.
async function stored<T>(load: () => PromiseLike<{data:T|null;error:unknown}>): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    let failure: unknown;
    try {
      const {data, error} = await load();
      if (!error && data !== null) return data;
      failure = error;
    } catch (error) { failure = error; }
    const e = failure as { status?:number; statusCode?:string; message?:string; originalError?:{status?:number;message?:string} } | null;
    const status = Number(e?.statusCode ?? e?.status ?? e?.originalError?.status);
    const temporary = status === 408 || status === 429 || status >= 500 ||
      (!status && /network|fetch failed|failed to fetch|timed? ?out|socket|connection|terminated/i.test([e?.message,e?.originalError?.message].join(" ")));
    if (attempt || !temporary) {
      console.warn("Drop Shot Desk saved read unavailable", Number.isFinite(status) ? status : "transport or missing data");
      throw new Error("Saved board unavailable");
    }
    await new Promise(resolve => setTimeout(resolve, status === 429 ? 1_500 : 350));
  }
}
async function read<T>(path: string): Promise<T> {
  const data = await stored(() => storage().download(path));
  return JSON.parse(await data.text()) as T;
}
async function readTournamentLabels(): Promise<TournamentLabels | null> {
  try {
    const { data, error } = await storage().download("presentation/desk-tournament-labels-v1/latest.json");
    return !error && data ? JSON.parse(await data.text()) as TournamentLabels : null;
  } catch {
    return null;
  }
}

/** Host countries from our own daily export. The board is complete without them, so a failed read is only a missing flag. */
export async function readTourCountries(): Promise<HostTournaments | null> {
  try {
    const { data, error } = await storage().download("presentation/oncourt-tours/recent.json");
    return !error && data ? JSON.parse(await data.text()) as HostTournaments : null;
  } catch { return null; }
}

async function files(prefix: string) {
  const data = await stored(() => storage().list(prefix, { limit: 200, sortBy: { column: "name", order: "asc" } }));
  if (data.length === 200) throw new Error("Scan listing incomplete");
  return data.map(row => row.name).filter(name => /^\d{6}-\d{6}\.json$/.test(name));
}

// The scan filenames contain their UTC observation time, including microseconds.
// Read one index entry; the odds archive stays on the server.
export async function latestScanTime(): Promise<string | null> {
  const day = new Date().toISOString().slice(0, 10);
  const directory = "drop-scans-v2/" + day.replaceAll("-", "/");
  const entries = await stored(() => storage().list(directory, {
    limit: 1, sortBy: { column: "name", order: "desc" },
  }));
  const match = /^(\d{2})(\d{2})(\d{2})-(\d{3})\d{3}\.json$/.exec(entries[0]?.name ?? "");
  return match ? `${day}T${match[1]}:${match[2]}:${match[3]}.${match[4]}Z` : null;
}
type Saved = {
  alert_reference_limit?: RawLimit; alert_detection_limit?: RawLimit; reported_market_max_at_detection?: RawLimit;
  fixture: string; event_id: string; contract?:string; market?:string; side?:number; selection?:string; opposite?:string;
  tour: string; league: string; player: string; opponent: string; start: string; before: string; after: string;
  old: number; new: number; old_opponent: number; new_opponent: number; move_id: string;
};
type RawLimit = {amount:number; currency?:string};
type Event = { verified_until?:string; reported_market_max?:RawLimit; match_period_limits?:{max_money_line?:number;max_moneyline?:number}; contracts?: Record<string,{reported_market_max?:RawLimit;labels:[string,string];prices:[number,number]}>; id: string; fixture: string; tour:string; league:string; start:string; home:string; away:string; home_price:number; away_price:number };
type Listing = Pick<Event,"id"|"fixture"|"tour"|"league"|"start"|"home"|"away"> & {
  previous_start?:string; play_state?:Fixture["playState"]; verified_until?:string;
};
type Latest = {observed:string; events:Record<string,Event>; listings?:Record<string,Listing>; guards?:Record<string,{blocked:boolean;start:string}>};

async function listedFixtures(latest: Latest): Promise<Record<string,Listing>> {
  if (latest.listings) return latest.listings;
  const listings:Record<string,Listing> = {...latest.events};
  if (!Object.values(latest.guards ?? {}).some(g=>g.blocked && Date.parse(g.start)>Date.parse(latest.observed))) return listings;
  // During a collector rollout the immutable snapshot still contains the listed fixtures.
  const slot = new Date(Math.floor(Date.parse(latest.observed)/900000)*900000).toISOString();
  const path = slot.slice(0,10).replaceAll("-","/")+"/"+slot.slice(11,16).replace(":","")+".json";
  try {
    const snapshot = await read<{observed:string;events:Record<string,Event>}>("snapshots/"+path);
    if (snapshot.observed === latest.observed) for (const [id,e] of Object.entries(snapshot.events)) {
      if (!listings[id] && latest.guards?.[e.fixture]?.blocked && latest.guards[e.fixture].start===e.start)
        listings[id] = {...e,play_state:"unknown"};
    }
  } catch { /* Open fixtures remain available during a legacy snapshot outage. */ }
  return listings;
}

type Scan = { policy?: string; alert_ids?: string[]; observed: string; moves: Saved[]; compared_pairs: number; compared_by_circuit?: Partial<Record<Circuit, number>> };
// Both tours use the same timestamped scans. Keep only recent, successful reads
// in this server instance; indexes, latest odds, results and receipts still refresh.
const recentScans = new Map<string, {value:Promise<Scan>;expires:number}>();
function readScan(path: string): Promise<Scan> {
  const now = Date.now();
  const existing = recentScans.get(path);
  if (existing && existing.expires > now) return existing.value;
  recentScans.delete(path);
  if (recentScans.size >= 128) {
    const oldest = recentScans.keys().next();
    if (!oldest.done) recentScans.delete(oldest.value);
  }
  const value: Promise<Scan> = read<Scan>(path).then(scan => ({policy:scan.policy, observed:scan.observed,
    alert_ids:scan.alert_ids, moves:scan.moves, compared_pairs:scan.compared_pairs, compared_by_circuit:scan.compared_by_circuit
  })).catch((error:unknown) => {
    if (recentScans.get(path)?.value === value) recentScans.delete(path);
    throw error;
  });
  recentScans.set(path,{value,expires:now+300_000});
  return value;
}
type Receipt = { state: string; move_ids: string[]; delivered_at: string; observed: string };
type Outcome = { result:string; score:string; profit?:number };
type ArchiveRow = Omit<Saved,"tour"> & { level:string; quotes:Quote[]; qualifying:boolean; result:{state:string; score?:string} };
type Archive = { moves: ArchiveRow[]; summary:{ wins:number; losses:number; voids:number; settled_stake:number; net_units:number; roi_pct:number } };

export async function readArchive() {
  const packet = await read<Archive>("presentation/archive-v1.json");
  const moves: Move[] = packet.moves.map(m => ({ fixtureRef:m.fixture,tour:m.level,league:m.league,player:m.player,opponent:m.opponent,start:m.start,
    before:m.before,after:m.after,old:m.old,new:m.new,quotes:m.quotes.map(q=>({time:q.time,price:q.price,other:q.other,gap:q.gap})),
    result:m.result.state,score:m.result.score,notified:false,qualifying:m.qualifying }));
  return { moves, summary:packet.summary };
}
type Tape = { slots: Record<string,string>; series: Record<string, {
  players: [string,string]; quotes: [string,number,number][]; limits?:Record<string,RawLimit>;
}> };
type Delivery = { fourPointAlert: boolean; batchId:string; batchAt:string; alertedAt:string };

async function readTapes(moves:Saved[], observed:string) {
  if (!moves.length) return [];
  const days = new Set<string>();
  const earliest = Date.parse("2026-11-19T00:00:00Z");
  for (const move of moves) {
    const begin = Math.max(earliest,Date.parse(move.before)-86400000);
    const end = Math.min(Date.parse(observed),Date.parse(move.start));
    for (let t=Math.floor(begin/86400000)*86400000; t<=end; t+=86400000)
      days.add(new Date(t).toISOString().slice(0,10));
  }
  return Promise.all([...days].map(async day => {
    const name = day+".json";
    const listed = await stored(() => storage().list("presentation/desk-tapes",{search:name,limit:2}));
    return listed.some(f=>f.name===name) ? read<Tape>("presentation/desk-tapes/"+name) : null;
  }));
}

function availableUntil(start: string, observed: string, now: number): string | undefined {
  const seen = Date.parse(observed);
  const cutoff = Math.min(Date.parse(start), seen + SCAN_VALIDITY_MS);
  return seen <= now && now < cutoff ? new Date(cutoff).toISOString() : undefined;
}

function matchingMoveEvent(move: Saved, event: Event | undefined) {
  // The event is already looked up by the move's Pinnacle event id; sameMoveEvent explains why the
  // fixture hash is not required to match.
  if (sameMoveEvent(move, event)) return event;
}

function moveWindow(move: Saved, latest: Latest, now: number) {
  const event = matchingMoveEvent(move, latest.events[move.event_id]);
  if (!event || latest.guards?.[event.fixture]?.blocked ||
      ["started", "unknown"].includes(latest.listings?.[event.id]?.play_state ?? "") ||
      Date.parse(latest.observed) > now) return {};
  return {
    activeUntil: availableUntil(event.verified_until ?? event.start, latest.observed, now),
    referenceUntil: verifiedPreMatchReference(event.start, event.verified_until, latest.observed),
  };
}

function limitOf(raw?: RawLimit): Limit | undefined {
  if (!raw || !Number.isFinite(raw.amount) || raw.amount < 0) return;
  const currency = raw.currency ?? "USD";
  return /^[A-Z]{3}$/.test(currency) ? {amount:raw.amount,currency} : undefined;
}

function limitRuns(quotes: Quote[]): LimitRun[] {
  const runs: LimitRun[] = [];
  let preceding: LimitRun | undefined;
  for (const q of quotes) {
    if (!q.limit) { preceding=undefined; continue; }
    const contiguous = !!preceding && !q.gap;
    if (contiguous && preceding && preceding.amount===q.limit.amount && preceding.currency===q.limit.currency) {
      preceding.end = q.time;
    } else {
      const next:LimitRun = { ...q.limit, start:q.time, end:q.time, joined:contiguous && preceding?.currency===q.limit.currency };
      runs.push(next);
      preceding=next;
    }
  }
  return runs;
}

function quotesFor(m:Saved,tapes:(Tape|null)[],latest:{observed:string;events:Record<string,Event>}):Quote[] {
  const quotes = new Map<string,Quote>();
  const games = !!m.contract && m.contract !== "winner";
  const seriesKey = [m.event_id,m.fixture,m.start,...(games?[m.contract]:[])].join("|");
  const label = games ? m.selection : m.player, opposite = games ? m.opposite : m.opponent;
  for (const tape of tapes) {
    const series = tape?.series[seriesKey];
    if (!series) continue;
    const side = series.players.indexOf(label ?? "");
    if (side<0 || series.players[1-side]!==opposite) continue;
    for (const [time,a,b] of series.quotes)
      if (Date.parse(time)<Date.parse(m.start)) quotes.set(time,{time,price:side?b:a,other:side?a:b,limit:limitOf(series.limits?.[time])});
  }
  const e=latest.events[m.event_id];
  if(e?.fixture===m.fixture && e.start===m.start && Date.parse(latest.observed)<Date.parse(m.start)) {
    const home=e.home===m.player && e.away===m.opponent, away=e.away===m.player && e.home===m.opponent;
    const contract = games && m.contract ? e.contracts?.[m.contract] : undefined;
    if(contract && m.side !== undefined && contract.labels[m.side]===label)
      quotes.set(latest.observed,{time:latest.observed,price:contract.prices[m.side],other:contract.prices[1-m.side],limit:limitOf(contract.reported_market_max) ?? quotes.get(latest.observed)?.limit});
    if(!games && (home || away)) {
      const cap = e.match_period_limits?.max_money_line ?? e.match_period_limits?.max_moneyline;
      const limit = limitOf(e.reported_market_max ?? (cap === undefined ? undefined : {amount:cap}));
      quotes.set(latest.observed,{time:latest.observed,price:home?e.home_price:e.away_price,other:home?e.away_price:e.home_price,limit:limit ?? quotes.get(latest.observed)?.limit});
    }
  }
  for (const q of [{time:m.before,price:m.old,other:m.old_opponent},{time:m.after,price:m.new,other:m.new_opponent}])
    quotes.set(q.time,{...quotes.get(q.time),...q});
  const sorted=[...quotes.values()].sort((a,b)=>Date.parse(a.time)-Date.parse(b.time));
  return sorted.map((q,i)=>({...q,gap:i>0 && Math.floor(Date.parse(q.time)/900000)-Math.floor(Date.parse(sorted[i-1].time)/900000)>1}));
}

// Share simultaneous renders for the same board inside one server instance. Completed
// reads and failures are evicted so Refresh always starts a new read.
const inFlight = new Map<string, ReturnType<typeof loadDay>>();
export function readDay(day: string, circuit: Circuit = "ATP", playingDay?:string) {
  const key = [circuit,day,playingDay].join("/");
  const pending = inFlight.get(key);
  if (pending) return pending;
  const next = loadDay(day,circuit,playingDay).finally(() => { inFlight.delete(key); });
  inFlight.set(key,next);
  return next;
}
async function earlyScanFiles(day:string, playingDay:string, circuit:Circuit) {
  const index = await read<{moved:Record<string,{start:string;tour:string;earlyScans?:string[]}>}>("presentation/tournament-coverage-v1/latest.json");
  const paths = new Set<string>();
  for (const match of Object.values(index.moved)) {
    if (!inCircuit(match.tour,circuit) || (playingDay==="upcoming" ? match.start.slice(0,10)<day : match.start.slice(0,10)!==playingDay)) continue;
    for (const t of match.earlyScans ?? []) {
      const m = /^(\d{4}-\d\d-\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(t);
      if (m && m[1]<day) paths.add(m[1].replaceAll("-","/")+"/"+m[2]+m[3]+m[4]+"-"+(m[5]??"").padEnd(6,"0")+".json");
    }
  }
  return [...paths].sort();
}
async function loadDay(day: string, circuit: Circuit, playingDay?:string) {
  const path = day.replaceAll("-", "/");
  const scans = "drop-scans-v2/" + path, deliveries = "drop-deliveries-v2/" + path;
  const results="presentation/outcomes";
  const [latest, tournamentLabels, names, notices, listed, earlier] = await Promise.all([read<Latest>("latest.json"), readTournamentLabels(),files(scans),files(deliveries),stored(() => storage().list(results,{search:day+".json",limit:2})),
    playingDay ? earlyScanFiles(day,playingDay,circuit) : []]);
  const outcomes=listed.some(row=>row.name===day+".json")?await read<Record<string,Outcome>>(results+"/"+day+".json"):{};
  const notified = new Map<string,Delivery>();
  const batches: Scan[] = [];
  const earlierDirs = [...new Set(earlier.map(p=>p.slice(0,10)))];
  const oldNotices = new Set((await Promise.all(earlierDirs.map(async dir=>
    (await files("drop-deliveries-v2/"+dir)).map(name=>dir+"/"+name)))).flat());
  const keepMove = (m: Saved) => inCircuit(m.tour,circuit) && (!playingDay || playingDay==="upcoming" || m.start.slice(0,10)===playingDay);
  for (let i=0;i<earlier.length;i+=8) {
    const past=await Promise.all(earlier.slice(i,i+8).map(async p=>{
      const [b,receipt]=await Promise.all([readScan("drop-scans-v2/"+p),oldNotices.has(p)?read<Receipt>("drop-deliveries-v2/"+p):undefined]);
      if (receipt?.state==="sent" && receipt.observed===b.observed) {
        for (const id of receipt.move_ids) notified.set(id,{batchId:p.slice(11,-5),batchAt:receipt.delivered_at,
          alertedAt:receipt.delivered_at,fourPointAlert:!!b.alert_ids?.includes(id)});
      }
      return {...b,moves:b.moves.filter(m=>keepMove(m) && (playingDay!=="upcoming" || Boolean(moveWindow(m,latest,Date.now()).referenceUntil && Date.parse(m.start)>Date.now())))};
    }));
    batches.push(...past);
  }
  for (let i=0;i<names.length;i+=8) {
    const chunk=names.slice(i,i+8);
    const checked=await Promise.all(chunk.map(async name => {
      const [scan,receipt]=await Promise.all([readScan(scans+"/"+name),notices.includes(name)?read<Receipt>(deliveries+"/"+name):undefined]);
      if (receipt?.state==="sent" && receipt.observed===scan.observed) {
        const batchId=name.slice(0,-5);
        const eligible = new Set(scan.alert_ids ?? []);
        for (const id of receipt.move_ids) {
          notified.set(id, { batchId, batchAt: receipt.delivered_at, alertedAt: receipt.delivered_at, fourPointAlert: eligible.has(id) });
        }
      }
      return { ...scan, moves:scan.moves.filter(keepMove) };
    }));
    batches.push(...checked);
  }
  const tapes=await readTapes(batches.flatMap(b=>b.moves),latest.observed);
  const now = Date.now();
  const quoteCache = new Map<string,Quote[]>();
  function historyFor(m:Saved){
    const key=[m.event_id,m.fixture,m.start,m.contract??"winner",m.selection??m.player].join("|");
    let qs=quoteCache.get(key);
    if(!qs || !qs.some(q=>q.time===m.before) || !qs.some(q=>q.time===m.after)){
      qs=quotesFor(m,tapes,latest);
      quoteCache.set(key,qs);
    }
    return qs;
  }
  const runCache = new WeakMap<Quote[],LimitRun[]>();
  function limitsFor(quotes: Quote[]) {
    let runs=runCache.get(quotes);
    if (!runs) { runs=limitRuns(quotes); runCache.set(quotes,runs); }
    return runs;
  }
  const moves: Move[] = batches.reverse().flatMap(batch=>batch.moves.map(m=>{
    const quotes = historyFor(m);
    // Use the recorded market and observation time. A later limit can belong to a different odds move.
    const beforeLimit = limitOf(m.alert_reference_limit) ?? quotes.find(q => q.time === m.before)?.limit;
    const detectionLimit = limitOf(m.reported_market_max_at_detection) ?? limitOf(m.alert_detection_limit)
      ?? quotes.find(q => q.time === m.after)?.limit;
    return {
      fixtureRef:m.fixture,tour:m.tour,league:m.league,market:m.market,
      ...deskTournament(tournamentLabels, latest.observed, m.event_id, m.fixture, m.start),player:m.selection??m.player,opponent:m.opposite??m.opponent,
      fixtureLabel:m.market && m.market!=="winner" ? [m.player,m.opponent].join(" vs "):undefined,
      start:m.start,before:m.before,after:m.after,profit:outcomes[m.move_id]?.profit,
      old:m.old,new:m.new,beforeLimit,detectionLimit,quotes,limitRuns:limitsFor(quotes),...notified.get(m.move_id),
      ...(outcomes[m.move_id] ? {} : moveWindow(m,latest,now)),
      result:outcomes[m.move_id]?.result??"Awaiting verified result",score:outcomes[m.move_id]?.score,notified:notified.has(m.move_id),
    };
  }));
  const sharedMoves = markQualifyingMatches(moves);
  const listings = await listedFixtures(latest);
  const fixtures:Fixture[]=Object.values(listings).filter(e => inCircuit(e.tour, circuit)).map(e=>{
    const price = latest.events[e.id];
    return {tour:e.tour,league:e.league,start:e.start,home:e.home,away:e.away,
            ...deskTournament(tournamentLabels, latest.observed, e.id, e.fixture, e.start),
      previousStart:e.previous_start,playState:e.play_state,verifiedUntil:e.verified_until,priced:!!price,
      homePrice:price?.home_price,awayPrice:price?.away_price,
      activeUntil:price ? availableUntil(e.verified_until ?? e.start,latest.observed,now) : undefined};
  });
  return { moves:sharedMoves,fixtures,observed:latest.observed,scans:batches.filter(b=>circuit==="ATP" || b.compared_by_circuit !== undefined).length,compared:batches.reduce((n,b)=>n+(b.compared_by_circuit?.[circuit] ?? (circuit==="ATP" ? b.compared_pairs : 0)),0) };
}

export { read as readSavedDeskObject };
