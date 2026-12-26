"use client";

import { useEffect, useRef, useState } from "react";
import { decodeAtlas } from "./decode.mjs";
import { challengerData, combinedData } from "./tour-data.mjs";
import { addContext, addOpening } from "./returns-core.mjs";
import { mountAtlas } from "./atlas-ui.mjs";
import atpRelease from "@/data/return-atlas-release.json";
import challenger from "@/data/challenger-atlas-release.json";
import opening from "@/data/return-atlas-opening.json";
import "@/app/return-atlas/return-atlas-consistency.css";
import "@/app/return-atlas/tour-controls.css";
import "@/app/return-atlas/atlas-redesign.css";
import "@/app/return-atlas/atlas-record.css";

const prettyDay = (iso:string) => new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(iso+'T12:00:00Z'));
const tours = [
  {id:"atp", label:"ATP", note:"Main tour & Slams"},
  {id:"challenger", label:"Challenger", note:"Challenger Tour"},
  {id:"combined", label:"All", note:"Both tours together"}
] as const;
type Tour = typeof tours[number]["id"];
type TourLogo = "atp" | "challenger";
type Props = {indexUrl:string; detailsBase:string; version:string; checkedAt:string};
// Existing site assets, served from this origin. The All mark joins both in one badge.
const tourLogo: Record<TourLogo,string> = {
  atp:"/icons/markets/atp-logo-small-v1.webp",
  challenger:"/icons/markets/challenger-tour.png"
};
function locationTour(): Tour {
  const value = new URLSearchParams(window.location.search).get("tour");
  if(value==="all")return "combined";
  return value === "challenger" || value === "combined" ? value : "atp";
}

// Decorative: the radio keeps its text label, so the mark carries no accessible name.
function TourMark({id}:{id:Tour}) {
  const logos: readonly TourLogo[] = id === "combined" ? ["atp","challenger"] : [id];
  return <span className={"tc-mark tc-mark--"+id} aria-hidden="true">
    {logos.map(logo=><span key={logo} className={"tc-mark__plate tc-mark__plate--"+logo}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={tourLogo[logo]} alt="" width={40} height={40} decoding="async" draggable={false}/>
    </span>)}
  </span>;
}

export default function ReturnAtlasClient({indexUrl,detailsBase,version,checkedAt}:Props) {
  const root = useRef<HTMLDivElement>(null);
  const cache = useRef(new Map());
  const filters = useRef({});
  const [tour,setTour] = useState<Tour>("atp");
  const [ready,setReady] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [error,setError] = useState(false);
  const [playerCount,setPlayerCount] = useState(0);
  const [summary,setSummary] = useState("");
  const [share,setShare] = useState(0);
  useEffect(() => {
    const sync = () => setTour(locationTour());
    sync(); setReady(true);
    window.addEventListener("popstate",sync);
    return () => window.removeEventListener("popstate",sync);
  },[]);
  function change(t:Tour) {
    const url = new URL(window.location.href);
    if (t === "atp") url.searchParams.delete("tour");
    else url.searchParams.set("tour",t==="combined"?"all":t);
    window.history.pushState(null,"",url);
    setTour(t);
  }
  useEffect(() => {
    const node = root.current;
    if (!ready || !node) return;
    const controller = new AbortController();
    let dispose:(()=>void)|undefined;
    setError(false); setSummary("");
    async function read(url:string) {
      if (cache.current.has(url)) return cache.current.get(url);
      const response = await fetch(url,{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(30000)])});
      if (!response.ok) throw new Error("Archive unavailable");
      const json = await response.json();
      cache.current.set(url,json);
      return json;
    }
    async function load() {
      const [a,c] = await Promise.all([tour === "challenger" ? null : read(indexUrl),tour === "atp" ? null : read(challenger.indexUrl)]);
      if (controller.signal.aborted || !node) return;
      const atp = a && {...decodeAtlas(a,checkedAt),scope:"ATP"};
      const lower = c && challengerData(c,challenger.checkedAt);
      const data = atp && lower ? combinedData(atp,lower) : atp || lower;
      const atpIds = new Set(atp?.players.map((p:{id:string})=>p.id));
      // Opening odds load with the first player record, not with the page. The record
      // still opens without them; the next record tries again.
      let openingReady = false;
      async function readOpening() {
        if (openingReady) return;
        try {
          const files = await Promise.all([atp && opening.atp, lower && opening.challenger].filter(Boolean).map(f=>read((f as {url:string}).url)));
          for (const file of files) addOpening(data.matches,file.matches);
          openingReady = true;
        } catch {}
      }
      dispose = mountAtlas(node,data,async (id:string) => {
        await readOpening();
        if (!atpIds.has(id)) return [];
        const detail = await read(detailsBase+"/"+encodeURIComponent(id)+".json");
        if(detail.schema!==1 || detail.version!==version || detail.playerId!==id || !Array.isArray(detail.matches)) throw new Error("Player release mismatch");
        return detail.matches;
      }, filters.current, async () => {
        const files = await Promise.all([atp && opening.context.atp, lower && opening.context.challenger].filter(Boolean).map(f=>read((f as {url:string}).url)));
        return addContext(data.matches,files).events;
      });
      const n=data.metadata.matches.toLocaleString("en-GB");
      const total = Object.values(data.metadata.coverage as Record<string,{archive_completed_main_draw_matches:number}>)
        .reduce((sum,row)=>sum+row.archive_completed_main_draw_matches,0);
      setSummary(n+" of "+total.toLocaleString("en-GB")+" matches priced ("+(100*data.metadata.matches/total).toFixed(1)+"%)");
      // Same ratio as the sentence above, drawn as a bar. Presentation only.
      setShare(total>0 ? Math.max(0,Math.min(100,100*data.metadata.matches/total)) : 0);
      setPlayerCount(data.metadata.players);
    }
    void load().catch(()=>{if(!controller.signal.aborted)setError(true)});
    return ()=>{controller.abort();dispose?.()};
  },[tour,ready,attempt,indexUrl,checkedAt,detailsBase,version]);
  return <section data-tour-sample={tour} className="ra-scope"><div data-tc-route="return-atlas" data-tour={tour}>
    <p className="ra-eyebrow"><span aria-hidden="true">Tour sample</span><span className="ra-eyebrow__note">{tours.find(t=>t.id===tour)?.note}</span></p>
    <fieldset className="tc-seg tc-seg--tour"><legend className="sr-only">Tour sample</legend>
      {tours.map(t=><label key={t.id} className="tc-seg__option" data-tour={t.id}>
        <input className="tc-seg__input" type="radio" name="return-tour" value={t.id} checked={tour===t.id} onChange={()=>change(t.id)}/>
        <span>{t.label}</span>
        <TourMark id={t.id}/>
      </label>)}</fieldset>
    <p className="tc-sample" role="status"><strong className="tc-sample__tour">{tour==="combined"?"ATP + Challenger":tours.find(t=>t.id===tour)?.label}</strong>
      <span className="tc-sample__detail"> · {error ? "Archive unavailable" : summary || "Loading records…"}</span>{summary && <span className="tc-players">{playerCount.toLocaleString("en-GB")} players</span>}</p>
    {summary && !error && <span className="tc-meter" aria-hidden="true"><i style={{width:share+"%"}}/></span>}</div>
    {error && <div role="alert">The selected archive couldn’t load. <button type="button" onClick={()=>setAttempt(x=>x+1)}>Try again</button></div>}
    {summary && !error && <p className="atlas-sample-dates">
      {tour!=="challenger" && <>ATP priced through {prettyDay(atpRelease.through)}. </>}
      {tour!=="atp" && <>Challenger priced through {prettyDay(challenger.through)}{challenger.through===challenger.resultsThrough?" (same as results)":", results through "+prettyDay(challenger.resultsThrough)}. </>}
      2021 uses opening odds. Later seasons use recorded pre-match odds.
    </p>}
    <div ref={root} hidden={error}/>
    <noscript>Enable JavaScript to explore the three tour samples.</noscript>
  </section>;
}
