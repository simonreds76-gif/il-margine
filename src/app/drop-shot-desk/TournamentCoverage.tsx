"use client";

import { useEffect, useRef, useState } from "react";
import type { CoverageReport } from "./coverage-types";
import { DESK_SCAN_EVENT } from "./RefreshBoard";
import { SCAN_VALIDITY_MS } from "./desk";
import { playingDayUrl } from "./board-url";
import styles from "./coverage.module.css";

const interval = 15 * 60_000;
const label = (day: string) => new Intl.DateTimeFormat("en-GB", {
  weekday: "short", day: "numeric", month: "short", timeZone: "UTC",
}).format(new Date(day+"T12:00:00Z"));

export function TournamentCoverage({tour,initial,playingDay}: {tour: CoverageReport["tour"]; initial: CoverageReport | null; playingDay?:string}) {
  const [report,setReport] = useState(initial);
  const [offset,setOffset] = useState(1);
  const [failed,setFailed] = useState(false);
  const [now,setNow] = useState(() => Date.now());
  const observed = useRef(Date.parse(initial?.observed ?? "") || 0);
  useEffect(() => {
    if (initial && Date.parse(initial.observed) >= observed.current) {
      observed.current = Date.parse(initial.observed);
      setReport(initial);
      setFailed(false);
    }
  }, [initial]);
  useEffect(() => {
    let timer: number | undefined;
    let active: AbortController | undefined;
    let next = Math.min(Date.now() + interval, observed.current + interval + 30_000);
    let lastProbe = 0;
    let oddsScan = observed.current;
    let retriedScan = 0;
    const offerScan = () => {
      if (document.visibilityState === "visible" && oddsScan) {
        window.dispatchEvent(new CustomEvent(DESK_SCAN_EVENT, {detail: {tour, observed: oddsScan}}));
      }
    };
    const plan = () => {
      window.clearTimeout(timer);
      if (document.visibilityState === "visible") timer = window.setTimeout(update,Math.max(50,next-Date.now()));
    };
    const update = async () => {
      if (active || document.visibilityState !== "visible") return;
      lastProbe = Date.now();
      active = new AbortController();
      try {
        const response = await fetch("/api/drop-shot-desk/coverage?tour="+tour,{signal:active.signal});
        const priceTime = Date.parse(response.headers.get("X-Desk-Odds-Scan") ?? "");
        if (Number.isFinite(priceTime) && priceTime <= Date.now()) oddsScan = Math.max(oddsScan, priceTime);
        if (!response.ok) throw new Error("Coverage unavailable");
        const fresh: CoverageReport = await response.json();
        const stamp = Date.parse(fresh.observed);
        if (fresh.tour !== tour || !Number.isFinite(stamp) || stamp > Date.now()) throw new Error("Unexpected scan");
        if (stamp >= observed.current) {
          observed.current = stamp;
          setReport(fresh);
          oddsScan = Math.max(oddsScan, stamp);
        }
        setFailed(false);
      } catch { if (!active.signal.aborted) setFailed(true); }
      finally {
        if (!active.signal.aborted) {
          const now = Date.now();
          setNow(now);
          offerScan();
          // Allow one short follow-up when the collector has just missed its usual slot.
          const age = now - oddsScan;
          const due = oddsScan + interval + 90_000;
          if (due > now) next = Math.min(now + interval, Math.max(now + 60_000, due));
          else if (age < 2 * interval && retriedScan !== oddsScan) {
            retriedScan = oddsScan;
            next = now + 3 * 60_000;
          } else next = now + interval;
          plan();
        }
        active=undefined;
      }
    };
    const wake = () => {
      const time = Date.now();
      setNow(time);
      if (document.visibilityState === "visible") {
        if (time >= next || (time - oddsScan >= SCAN_VALIDITY_MS && time - lastProbe >= 5 * 60_000)) {
          void update();
          return;
        }
        offerScan();
      }
      plan();
    };
    // Let sibling effects subscribe before offering the initial coverage stamp.
    const frame = window.requestAnimationFrame(wake);
    document.addEventListener("visibilitychange",wake);
    window.addEventListener("pageshow",wake);
    window.addEventListener("focus",wake);
    window.addEventListener("online",wake);
    document.addEventListener("resume",wake);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      active?.abort();
      document.removeEventListener("visibilitychange",wake);
      window.removeEventListener("pageshow",wake);
      window.removeEventListener("focus",wake);
      window.removeEventListener("online",wake);
      document.removeEventListener("resume",wake);
    };
  },[tour]);
  const days = Object.keys(report?.days ?? {}).sort();
  const day = playingDay ?? days[offset];
  const programme = report?.programmes?.[day] ?? (report?.nextDay?.day === day ? report.nextDay : undefined);
  const tomorrow = new Date(now + 86400000).toISOString().slice(0,10);
  const today = new Date(now).toISOString().slice(0,10);
  const title = day===tomorrow ? "Tomorrow’s matches" : day===today ? "Today’s matches" : "Scheduled matches";
  const laterDays = Object.entries(report?.programmes ?? {}).filter(([d,p])=>d>tomorrow && p.groups.length).map(([d])=>d).sort();
  const groups = programme?.groups ?? [];
  const named = groups.reduce((n,g)=>n+g.matches.length,0);
  const withOdds = groups.reduce((n,g)=>n+g.odds,0);
  const withDrops = groups.reduce((n,g)=>n+g.drops,0);
  const rows = report?.days[day] ?? [];
  const unknown = !report?.calendarComplete || rows.some(r => r.scheduled === null);
  const known = rows.reduce((n,r) => n+(r.scheduled ?? 0),0);
  const scheduled = unknown ? (known ? known+"+" : "—") : String(known);
  const odds = rows.reduce((n,r) => n+r.odds,0), drops = rows.reduce((n,r) => n+r.drops,0);
  const stamp = report ? new Date(programme?.observed ?? report.observed).toISOString() : "";
  const late = failed || (stamp && now-Date.parse(stamp)>20*60_000);
  return <section id="tournament-coverage" className={styles.panel} aria-label={tour+" tournament coverage"}>
    <div className={styles.top}><h2>{programme || playingDay ? title : "Tournament coverage"}</h2>
      {report && !playingDay && <div className={styles.days} aria-label="Playing day">{days.map((d,i)=>
        <button type="button" key={d} aria-pressed={i===offset} onClick={()=>setOffset(i)}>{d===new Date(now).toISOString().slice(0,10) ? "Today · " : d===new Date(now+86400000).toISOString().slice(0,10) ? "Tomorrow · " : ""}{label(d)}</button>)}</div>}
    </div>
    {!report ? <p role="status">Coverage is temporarily unavailable.</p> : <>
      {programme ? <>
        <dl className={styles.stats} aria-label={label(day)+" UTC match counts"}>
          <div><dt>Scheduled singles ahead</dt><dd>{named}</dd></div><div><dt>With odds now</dt><dd>{withOdds}</dd></div><div><dt>With recorded drops</dt><dd>{withDrops}</dd></div>
        </dl>
        {withOdds===0 && named>0 && <p>Awaiting pre-match odds for {label(day)}. A drop needs two recorded prices on the same line.</p>}
        {!named && <p>No named singles verified for this UTC date yet.</p>}
        {programme.retained && <p>Showing the last verified schedule from {new Date(programme.checked).toISOString().slice(11,16)} UTC.</p>}
        {groups.map((g,i)=><details className={styles.breakdown} key={day+g.name} open={i===0}>
          <summary>{g.name}<span>{g.matches.length} listed · {g.odds} with odds · {g.drops} with drops</span></summary>
          <ul className={styles.matches}>{g.matches.map(m=><li key={JSON.stringify([m.home,m.away,m.start])}>
            <time dateTime={m.start}>{new Date(m.start).toISOString().slice(11,16)} UTC</time><span>{m.home} vs {m.away}</span>
          </li>)}</ul>
          {!!g.lastMoves?.length && <div><strong>Latest recorded drop per match</strong>
            {g.lastMoves.map(m=><p key={JSON.stringify([m.home,m.away,m.after])}>{m.home} vs {m.away} · {m.selection} · {m.old} → {m.new} · {label(m.after.slice(0,10))} {m.after.slice(11,16)} UTC</p>)}</div>}
        </details>)}
      </> : playingDay && !report.days[day] ? <p>Schedule coverage for {label(day)} is unavailable at the latest scan.</p> : <><dl className={styles.stats} aria-label={label(day)+" match counts"}>
        <div><dt>Scheduled</dt><dd>{scheduled}</dd></div>
        <div><dt>With odds</dt><dd>{odds}</dd></div>
        <div><dt>With drops</dt><dd>{drops}</dd></div>
      </dl>
      <details className={styles.breakdown}><summary>By tournament <span>{rows.length}</span></summary>
        {rows.length ? <table><thead><tr><th scope="col">Tournament</th><th>Scheduled</th><th>With odds</th><th>With drops</th></tr></thead>
          <tbody>{rows.map((r,i)=><tr key={r.name+i}><th scope="row">{r.name}</th><td>{r.scheduled ?? "—"}{r.retained && " *"}</td><td>{r.odds}</td><td>{r.drops}</td></tr>)}</tbody></table>
          : <p>{report.calendarComplete ? "No tournaments listed for this playing day." : "Schedule coverage is incomplete."}</p>}
        <p>Scheduled singles follow the local order of play, including resumptions. With odds counts matches priced at the scan. With drops counts each match once across all recorded lines. Country ties are listed separately when tracked.</p>
        {unknown && <p>— means the schedule is unverified. The scheduled total includes verified matches only.</p>}
        {rows.some(r=>r.retained) && <p>* Last verified order of play.</p>}
      </details></>}
      {!!laterDays.length && <nav className={styles.later} aria-label="Later playing dates">{laterDays.map(d=><a key={d} href={playingDayUrl(tour,d)} aria-current={d===day?"date":undefined}>{label(d)}</a>)}</nav>}
      <div className={styles.stamp}>{late && <strong>Delayed update · </strong>}Last coverage scan <time dateTime={stamp}>{label(stamp.slice(0,10))} · {stamp.slice(11,16)} UTC</time></div>
    </>}
  </section>;
}
