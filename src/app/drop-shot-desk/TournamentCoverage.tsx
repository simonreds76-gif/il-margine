"use client";

import { useEffect, useState } from "react";
import type { CoverageReport } from "./coverage-types";
import styles from "./coverage.module.css";

const interval = 15 * 60_000;
const label = (day: string) => new Intl.DateTimeFormat("en-GB", {
  weekday: "short", day: "numeric", month: "short", timeZone: "UTC",
}).format(new Date(day+"T12:00:00Z"));

export function TournamentCoverage({tour,initial}: {tour: CoverageReport["tour"]; initial: CoverageReport | null}) {
  const [report,setReport] = useState(initial);
  const [offset,setOffset] = useState(1);
  const [failed,setFailed] = useState(false);
  const [now,setNow] = useState(() => Date.now());
  useEffect(() => { setReport(initial); setFailed(false); },[initial]);
  useEffect(() => {
    let timer: number | undefined;
    let active: AbortController | undefined;
    let next = Date.now() + interval;
    const plan = () => {
      window.clearTimeout(timer);
      if (document.visibilityState === "visible") timer = window.setTimeout(update,Math.max(50,next-Date.now()));
    };
    const update = async () => {
      if (active || document.visibilityState !== "visible") return;
      active = new AbortController();
      try {
        const response = await fetch("/api/drop-shot-desk/coverage?tour="+tour,{signal:active.signal});
        if (!response.ok) throw new Error("Coverage unavailable");
        const fresh: CoverageReport = await response.json();
        if (fresh.tour !== tour) throw new Error("Unexpected board");
        setReport(old => !old || Date.parse(fresh.observed)>=Date.parse(old.observed) ? fresh : old);
        setFailed(false);
      } catch { if (!active.signal.aborted) setFailed(true); }
      finally {
        if (!active.signal.aborted) { setNow(Date.now()); next=Date.now()+interval; plan(); }
        active=undefined;
      }
    };
    const wake = () => {
      setNow(Date.now());
      if (document.visibilityState === "visible" && Date.now()>=next) void update();
      else plan();
    };
    plan();
    document.addEventListener("visibilitychange",wake);
    window.addEventListener("pageshow",wake);
    return () => { window.clearTimeout(timer); active?.abort();
      document.removeEventListener("visibilitychange",wake); window.removeEventListener("pageshow",wake); };
  },[tour]);
  const days = Object.keys(report?.days ?? {}).sort();
  const day = days[offset];
  const rows = report?.days[day] ?? [];
  const unknown = !report?.calendarComplete || rows.some(r => r.scheduled === null);
  const known = rows.reduce((n,r) => n+(r.scheduled ?? 0),0);
  const scheduled = unknown ? (known ? known+"+" : "—") : String(known);
  const odds = rows.reduce((n,r) => n+r.odds,0), drops = rows.reduce((n,r) => n+r.drops,0);
  const stamp = report ? new Date(report.observed).toISOString() : "";
  const late = failed || (report && now-Date.parse(report.observed)>20*60_000);
  return <section id="tournament-coverage" className={styles.panel} aria-label={tour+" tournament coverage"}>
    <div className={styles.top}><h2>Tournament coverage</h2>
      {report && <div className={styles.days} aria-label="Playing day">{days.map((d,i)=>
        <button type="button" key={d} aria-pressed={i===offset} onClick={()=>setOffset(i)}>{label(d)}</button>)}</div>}
    </div>
    {!report ? <p role="status">Coverage is temporarily unavailable.</p> : <>
      <dl className={styles.stats} aria-label={label(day)+" match counts"}>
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
      </details>
      <div className={styles.stamp}>{late && <strong>Delayed update · </strong>}Last coverage scan <time dateTime={stamp}>{label(stamp.slice(0,10))} · {stamp.slice(11,16)} UTC</time></div>
    </>}
  </section>;
}
