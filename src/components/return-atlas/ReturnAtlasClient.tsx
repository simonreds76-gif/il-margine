"use client";

import { useEffect, useRef, useState } from "react";
import { decodeAtlas } from "./decode.mjs";
import { challengerData, combinedData } from "./tour-data.mjs";
import { mountAtlas } from "./atlas-ui.mjs";
import atpRelease from "@/data/return-atlas-release.json";
import challenger from "@/data/challenger-atlas-release.json";
import "@/app/return-atlas/return-atlas-consistency.css";
import "@/app/return-atlas/tour-controls.css";

const tours = [
  {id:"atp", label:"ATP", note:"Main tour & Slams"},
  {id:"challenger", label:"Challenger", note:"Challenger Tour"},
  {id:"combined", label:"All", note:"Both tours together"}
] as const;
type Tour = typeof tours[number]["id"];
type Props = {indexUrl:string; detailsBase:string; version:string; checkedAt:string};
function locationTour(): Tour {
  const value = new URLSearchParams(window.location.search).get("tour");
  if(value==="all")return "combined";
  return value === "challenger" || value === "combined" ? value : "atp";
}

export default function ReturnAtlasClient({indexUrl,detailsBase,version,checkedAt}:Props) {
  const root = useRef<HTMLDivElement>(null);
  const cache = useRef(new Map());
  const filters = useRef({});
  const [tour,setTour] = useState<Tour>("atp");
  const [ready,setReady] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [error,setError] = useState(false);
  const [summary,setSummary] = useState("");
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
      dispose = mountAtlas(node,data,async (id:string) => {
        if (!atpIds.has(id)) return [];
        const detail = await read(detailsBase+"/"+encodeURIComponent(id)+".json");
        if(detail.schema!==1 || detail.version!==version || detail.playerId!==id || !Array.isArray(detail.matches)) throw new Error("Player release mismatch");
        return detail.matches;
      }, filters.current);
      const n=data.metadata.matches.toLocaleString("en-GB");
      const total = Object.values(data.metadata.coverage as Record<string,{archive_completed_main_draw_matches:number}>)
        .reduce((sum,row)=>sum+row.archive_completed_main_draw_matches,0);
      setSummary(n+" / "+total.toLocaleString("en-GB")+" completed matches priced · "+data.metadata.players.toLocaleString("en-GB")+" players");
    }
    void load().catch(()=>{if(!controller.signal.aborted)setError(true)});
    return ()=>{controller.abort();dispose?.()};
  },[tour,ready,attempt,indexUrl,checkedAt,detailsBase,version]);
  return <section data-tour-sample={tour}><div data-tc-route="return-atlas" data-tour={tour}>
    <fieldset className="tc-seg tc-seg--tour"><legend className="sr-only">Tour sample</legend>
      {tours.map(t=><label key={t.id} className="tc-seg__option" data-tour={t.id}>
        <input className="tc-seg__input" type="radio" name="return-tour" value={t.id} checked={tour===t.id} onChange={()=>change(t.id)}/>
        <span>{t.label}</span>
      </label>)}</fieldset>
    <p className="tc-sample" role="status"><strong className="tc-sample__tour">{tour==="combined"?"ATP + Challenger":tours.find(t=>t.id===tour)?.label}</strong>
      <span className="tc-sample__detail"> · {error ? "Archive unavailable" : summary || "Loading records…"}</span></p></div>
    {error && <div role="alert">The selected archive couldn’t load. <button type="button" onClick={()=>setAttempt(x=>x+1)}>Try again</button></div>}
    {summary && !error && <p className="atlas-sample-dates">
      {tour!=="challenger" && <>Latest ATP odds {atpRelease.through}. </>}
      {tour!=="atp" && <>Latest Challenger odds {challenger.through}. Challenger results through {challenger.resultsThrough}. </>}
      2021 uses opening odds. Later seasons use recorded pre-match odds.
    </p>}
    <div ref={root} hidden={error}/>
    <noscript>Enable JavaScript to explore the three tour samples.</noscript>
  </section>;
}
