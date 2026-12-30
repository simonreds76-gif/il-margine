import { TournamentCoverage } from "./TournamentCoverage";
import { readCoverage } from "./coverage-reader";
import type { ReactNode } from "react";
import Link from "next/link";
import Image from "next/image";
import { redirect } from "next/navigation";
import { isAdminSession } from "@/lib/admin-auth";
import { publicFixture, publicMove } from "./public-view";
import brand from "./drop-shot-mark.png";
import { DeskIcon } from "./DeskIcon";
import Board from "./Board";
import { RefreshBoard } from "./RefreshBoard";
import { SignalBell } from "./SignalBell";
import { tournamentDay, tournamentHost, tournamentKey } from "./tournament-labels";
import type { VenueMap } from "./DeskParts";
import { hostCountry } from "./host-country";
import { readArchive, readDay, readTourCountries } from "./reader";
import styles from "./board.module.css";
import { TourSwitch } from "./TourSwitch";
import { circuitOf, type Circuit } from "./types";
import { boardUrl, playingDayUrl } from "./board-url";
import { PaperReturns } from "./PaperReturns";
import { countryForTournament } from "@/lib/tennis-tournament-country.mjs";

export const dynamic="force-dynamic";
export const fetchCache="force-no-store";
export const metadata={title:"Drop Shot Desk · Tennis odds moves",robots:{index:false,follow:false,noarchive:true}};
const route="/drop-shot-desk";
const firstDay="2026-11-19";
type Query=string|string[]|undefined;
const one=(v:Query)=>Array.isArray(v)?v[0]:v;
const signed=(n:number)=>(n>0?"+":"")+n;
function validDay(input:string|undefined,today:string) {
  if(!input||!/^\d{4}-\d{2}-\d{2}$/.test(input)||input<firstDay||input>today)return today;
  const d=new Date(input+"T00:00:00Z");return Number.isFinite(+d)&&d.toISOString().slice(0,10)===input?input:today;
}
function shiftDay(day:string,by:number) {
  return new Date(Date.parse(day+"T00:00:00Z")+by*86400000).toISOString().slice(0,10);
}
/** Resolved on the server, so the registry never ships to the browser; the board receives a plain map. */
async function venuesFor(rows: Parameters<typeof tournamentHost>[0][]) {
  const saved = rows.length ? await readTourCountries() : null;
  const out: VenueMap = {}, tried = new Set<string>();
  for (const r of rows) {
    const key = tournamentKey(r);
    if (tried.has(key)) continue;
    tried.add(key);
    const venue = countryForTournament(tournamentHost(r), r.tour, tournamentDay(r.start))
      ?? hostCountry(saved, tournamentHost(r), r.tour, tournamentDay(r.start));
    if (venue) out[key] = venue;
  }
  return out;
}
export default async function PriceMoves({searchParams}:{searchParams:Promise<{view?:Query;day?:Query;batch?:Query;tour?:Query;record?:Query}>}) {
  const fullBoard = await isAdminSession();
  const params=await searchParams,archive=one(params.view)==="archive",today=new Date().toISOString().slice(0,10);
  const tomorrow=shiftDay(today,1);
  const weekEnd=shiftDay(today,7);
  const view=one(params.view), requested=one(params.day);
  const calendar=view==="calendar" && requested && /^\d{4}-\d{2}-\d{2}$/.test(requested) &&
    Number.isFinite(Date.parse(requested+"T00:00:00Z")) && shiftDay(requested,0)===requested ? requested : undefined;
  const playingDay=view==="tomorrow" ? tomorrow : calendar && calendar>today ? calendar : undefined;
  const day=playingDay ?? validDay(requested,today);
  const circuit=circuitOf(one(params.tour));
  const batchParam=one(params.batch);
  const batch=batchParam&&/^[A-Za-z0-9_-]{1,64}$/.test(batchParam)?batchParam:undefined;
  const historyDay=!archive && day<today ? day : undefined;
  // Old live tour links carried a date. Only an explicit history view or a dated receipt pins a day.
  const historyRequested=one(params.view)==="history";
  if (calendar && calendar<=today) redirect(boardUrl(circuit,calendar<today ? calendar : undefined));
  if (!archive && !batch && !playingDay && (historyRequested ? !historyDay : params.day !== undefined)) {
    redirect(boardUrl(circuit, undefined, one(params.record)));
  }
  const dailyUrl=(tour: Circuit, date?:string)=>date && date>today
    ? playingDayUrl(tour,date===tomorrow ? undefined : date) : boardUrl(tour,date && date<today ? date : undefined);
  const yesterday=shiftDay(today,-1);
  const dateText=new Intl.DateTimeFormat("en-GB",{weekday:"short",day:"numeric",month:"long",timeZone:"UTC"}).format(new Date(day+"T00:00:00Z"));
  const standfirstText = <>Follow big odds moves before the first serve. We check {circuit==="ATP"?"ATP, Challenger, United Cup and Davis Cup":circuit==="ITF"?"ITF men’s and women’s":"WTA Tour, WTA 125 and United Cup"} odds about every 15 minutes. Follow moves on match winners, total games and games handicaps.{circuit==="ATP" && " Davis Cup also includes country tie winners."} Each chart shows how the odds and the reported market limit changed before play.</>;
  const live=!archive && !batch && (day===today || !!playingDay);
  const showCoverage=live;
  const coverageTask = showCoverage ? (circuit==="ITF" ? Promise.resolve(null) : readCoverage(circuit)).then(initial => (
    <TournamentCoverage key={`coverage-${circuit}-${playingDay ?? "daily"}`} tour={circuit} initial={initial} playingDay={playingDay ?? today}/>
  )) : null;
  let content;
  function deskGuide(activityFold?: ReactNode) {
    return (
      <section className={styles.deskMeta} aria-label="Desk guide and activity">
        {activityFold}
        <details className={styles.fold}>
          <summary>What triggers an alert?</summary>
          <p className={styles.standfirst}>{standfirstText}</p>
          <p className={styles.fine}>Telegram sends at most one alert per match. The implied probability must rise by more than four percentage points before play. The reported limit on that exact selection and line must be at least $500 when we detect the move. If several lines qualify in the first eligible scan, the largest rise gets the alert. For example, odds shortening from 2.00 to 1.85 imply a rise from 50% to 54.1%. Moves with a smaller or unknown limit still appear on the board. A gap in scans starts a fresh comparison. Final-hour moves carry a timing label.</p>
          <p className={styles.fine}>The market limit is the maximum reported when we checked the odds. The amount actually wagered is unknown. Paper returns use the recorded odds at detection.</p>
        </details>
        {!archive && <details className={styles.fold}>
          <summary>Historical replay · October–November 2026</summary>
          <p className={styles.fine}>The original ATP and Challenger study found seven qualifying moves across 852 comparable fixtures. It used the old 3-point rule. Daily paper returns and Telegram results are tracked separately.</p>
          <Link prefetch={false} className={styles.back} href={route+"?view=archive&tour=atp"}>View the seven replayed moves →</Link>
        </details>}
      </section>
    );
  }
  let scanTime: number | null = null;
  let loadedAt = Date.now();
  let loadFailed = false;
  try{
    if(archive && circuit!=="ATP"){
      content=<p className={styles.empty}>The historical replay covers ATP and Challenger matches. <Link href={dailyUrl(circuit)}>See {circuit} daily moves</Link></p>;
    } else if(archive){
      const {moves,summary:s}=await readArchive();
      const lastDetection = moves.reduce((latest, move) => Math.max(latest, Date.parse(move.after) || 0), 0);
      content=<>
        <section className={styles.replay} aria-label="Historical replay record">
          <p className={styles.replayNote}><span className={styles.replayTag}><DeskIcon name="replay"/>Historical replay</span>Archive checked from 22 October to 18 November 2026.{" "}
            {lastDetection > 0 && <>Last qualifying move on {new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"long",timeZone:"UTC"}).format(lastDetection)}.{" "}</>}
            <Link href={dailyUrl("ATP",firstDay)}>Daily moves from 19 November →</Link></p>
          <p className={styles.record}>
            <span className={styles.wl}><b>{s.wins}</b> won · <b>{s.losses}</b> lost · <b>{s.voids}</b> void</span>
            <span className={styles.net} data-tone={s.net_units>0?"won":s.net_units<0?"lost":undefined}><b>{signed(s.net_units)}u</b> on {s.settled_stake}u settled · <b>{signed(s.roi_pct)}%</b> replay ROI · {moves.length} {moves.length===1?"move":"moves"}</span>
          </p>
          <p className={styles.fine}>The old rule tracked match winners whose margin-adjusted probability rose by at least 3 percentage points in the final two hours. Each settled selection uses 1u at the odds recorded when the move was detected. The daily paper record starts separately.</p>
        </section>
        <Board moves={fullBoard ? moves : moves.map(publicMove)} fixtures={[]} archive venues={await venuesFor(moves)}/></>;
    } else {
      // Stamped after the read so the first paint never treats a record as open later than the server saw it.
      // Future views select the fixture's start date from observations already made.
      const saved=await readDay(playingDay ? today : day,circuit,playingDay ?? (live ? "upcoming" : undefined));
      const data=playingDay ? {...saved, moves:saved.moves.filter(m=>m.start.slice(0,10)===playingDay),
        fixtures:saved.fixtures.filter(f=>f.start.slice(0,10)===playingDay)} : saved;
      const now=Date.now(),seen=Date.parse(data.observed),known=Number.isFinite(seen);
      loadedAt = now;
      scanTime = known ? seen : null;
      const activityFold = <details className={styles.fold}>
        <summary>Board activity · {data.scans} {data.scans===1?"scan":"scans"} · {data.moves.length} {data.moves.length===1?"drop":"drops"}</summary>
        <dl className={styles.facts} aria-label="Board activity">
          <div><dt>Recorded scans</dt><dd>{data.scans}</dd></div>
          <div><dt>Match comparisons</dt><dd>{data.compared}</dd></div>
          <div><dt>Price drops</dt><dd>{data.moves.length}</dd></div>
          <div><dt>Watchlist matches</dt><dd>{data.fixtures.length}</dd></div>
        </dl>
      </details>;
      const paperRecord = playingDay ? null : <PaperReturns day={day} circuit={circuit}/>;
      content=<>
        {day !== today && paperRecord}
        <Board key={circuit+(playingDay ?? "")} circuit={circuit} moves={fullBoard ? data.moves : data.moves.map(publicMove)} fixtures={fullBoard ? data.fixtures : data.fixtures.map(publicFixture)} archive={false} initialBatchId={batch} day={playingDay ? today : day} playingDay={playingDay} now={now} scanSeen={scanTime} today={day===today || !!playingDay} venues={await venuesFor([...data.moves,...data.fixtures])}
          afterDrops={day===today || playingDay ? <>{await coverageTask}{paperRecord}</> : undefined}>
          {deskGuide(activityFold)}
        </Board>
      </>;
    }
  } catch {
    loadedAt = Date.now();
    loadFailed = true;
    content = <p className={styles.problem} role="status">{archive ? "The replay could not be loaded. Reload to try again." : "The saved board could not be loaded right now. Use Refresh above to try again."}</p>;
  }
  return <main className={styles.page} data-mode={archive?"archive":"daily"}>
    <header className={styles.deskHeader}>
      <div className={styles.topline}>
        <Link className={styles.back} href="/tennis-matchday">← Tennis Matchday</Link>
        {archive
          ? <Link className={styles.back} href={dailyUrl(circuit,today)}>← Back to today’s moves</Link>
          : <span className={styles.lab}>Unlisted pilot</span>}
      </div>
      <div className={styles.mast}>
        <div className={styles.brand}><Image src={brand} unoptimized alt="" width={44} height={24} priority/><div><p className={styles.kicker}>Tennis odds moves</p><h1>Drop Shot Desk</h1></div></div>
        <TourSwitch circuit={circuit} historyDay={historyDay} archive={archive} forward={view==="tomorrow" ? true : playingDay}/>
      </div>
      {!archive && <section className={styles.dayBar} aria-label="Board date">
        <div className={styles.dayRow}>
          <div className={styles.dayHeading}>
            <h2>{playingDay ? (day===tomorrow ? "Tomorrow’s board" : "Upcoming match board") : historyDay ? "Historical moves" : "Today’s moves"}</h2>
            <time dateTime={day}>{dateText} · UTC</time>
          </div>
          <nav className={styles.dateNav} aria-label="Choose board date">
            {yesterday>=firstDay && <Link href={dailyUrl(circuit,yesterday)} prefetch={false} aria-current={day===yesterday?"date":undefined}>Yesterday</Link>}
            <Link href={dailyUrl(circuit)} prefetch={false} aria-current={day===today?"date":undefined}>Today</Link>
            <Link href={playingDayUrl(circuit)} prefetch={false} aria-current={day===tomorrow?"date":undefined}>Tomorrow</Link>
            <details key={day} className={styles.datePicker}>
              <summary>Choose date</summary>
              <form className={styles.date} action={route}>
                <input type="hidden" name="tour" value={circuit.toLowerCase()}/>
                <input type="hidden" name="view" value="calendar"/>
                <label htmlFor="desk-day">Board date (UTC)</label>
                <div className={styles.dateRow}>
                  {day>firstDay && <Link className={styles.dayStep} prefetch={false} href={dailyUrl(circuit,shiftDay(day,-1))} aria-label="Previous day">‹</Link>}
                  <input id="desk-day" name="day" type="date" min={firstDay} max={day>weekEnd?day:weekEnd} defaultValue={day} required/>
                  {day<weekEnd && <Link className={styles.dayStep} prefetch={false} href={dailyUrl(circuit,shiftDay(day,1))} aria-label="Next day">›</Link>}
                  <button>Show date</button>
                </div>
              </form>
            </details>
          </nav>
        </div>
        <RefreshBoard key={[circuit, day, batch].join("/")} seen={scanTime} loadedAt={loadedAt} tour={circuit}
          liveDay={live ? today : undefined} isToday={day===today || !!playingDay} failed={loadFailed}
          jumpHref={live && !loadFailed ? "#desk-upcoming" : undefined}/>
        {fullBoard && <SignalBell/>}
      </section>}
    </header>
    {loadFailed && await coverageTask}
    {content}
    {(archive || loadFailed) && deskGuide()}
  </main>;
}
