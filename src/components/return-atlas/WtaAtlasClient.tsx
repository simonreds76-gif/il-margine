"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { bookNote, decodeWta, WTA_TIERS, WTA_TOURS } from "./wta-data.mjs";
import photos from "@/data/wta-portraits.json";
import { mountAtlas } from "./atlas-ui.mjs";
import "@/app/return-atlas/return-atlas-consistency.css";
import "@/app/return-atlas/tour-controls.css";
import "@/app/return-atlas/atlas-redesign.css";
import "@/app/return-atlas/atlas-record.css";
import "@/app/return-atlas/wta/wta-marks.css";

type Tour = "main" | "125";
type Book = "pinnacle" | "bet365";
type BookInfo = { label: string; kind: string; source: string; first: string; last: string; matches: number };
type Props = { tours: Record<Tour, { indexUrl: string; books: Partial<Record<Book, BookInfo>> }>; pages: Record<string, string>; checkedAt: string };

const tourChoices = WTA_TOURS as readonly { id: Tour; label: string; note: string; logo: string; tag?: string }[];
// Decorative: the radio keeps its text label, so the mark carries no accessible name.
function TourMark({ logo, tag }: { logo: string; tag?: string }) {
  return <span className="tc-mark tc-mark--wta" aria-hidden="true"><span className={"tc-mark__plate" + (tag ? " tc-mark__plate--tagged" : "")}>
    {/* eslint-disable-next-line @next/next/no-img-element */}
    <img src={logo} alt="" width={40} height={16} decoding="async" draggable={false} />
    {tag && <span className="tc-mark__tag">{tag}</span>}
  </span></span>;
}
// The shared control is laid out for three choices in one grid cell. These have two, and the bookmaker gets its own row.
const two = { gridTemplateColumns: "repeat(2, minmax(0, 1fr))" };
const bookChoices = [{ id: "pinnacle", label: "Pinnacle", logo: "/bookmakers/pinnacle.png" }, { id: "bet365", label: "Bet365", logo: "/bookmakers/bet365.svg" }] as const;

function parse(search: string): { tour: Tour; book: Book } {
  const query = new URLSearchParams(search);
  const tour: Tour = query.get("tour") === "125" ? "125" : "main";
  return { tour, book: tour === "main" && query.get("book") === "bet365" ? "bet365" : "pinnacle" };
}
// The address is the one place the choice of tour and bookmaker is kept, so Back and shared links work.
const VIEW_EVENT = "wta-atlas-view";
function subscribe(changed: () => void) {
  window.addEventListener("popstate", changed);
  window.addEventListener(VIEW_EVENT, changed);
  return () => { window.removeEventListener("popstate", changed); window.removeEventListener(VIEW_EVENT, changed); };
}

type Loaded = { key: string; error: boolean; text: string; share: number; players: number; note: string };

/** The women's records. Main tour and WTA 125 are two separate samples and are never added together. */
export default function WtaAtlasClient({ tours, pages, checkedAt }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const cache = useRef(new Map<string, unknown>());
  const filters = useRef({});
  const search = useSyncExternalStore(subscribe, () => window.location.search, () => null);
  const ready = search !== null, { tour, book } = parse(search ?? "");
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const key = `${tour}:${book}:${attempt}`, current = loaded?.key === key ? loaded : null;
  const error = Boolean(current?.error), summary = current && !current.error ? current : null;
  function change(next: { tour: Tour; book: Book }) {
    const url = new URL(window.location.href);
    if (next.tour === "main") url.searchParams.delete("tour"); else url.searchParams.set("tour", "125");
    if (next.book === "pinnacle" || next.tour !== "main") url.searchParams.delete("book"); else url.searchParams.set("book", "bet365");
    window.history.pushState(null, "", url);
    window.dispatchEvent(new Event(VIEW_EVENT));
  }
  useEffect(() => {
    const node = root.current;
    if (!ready || !node) return;
    const controller = new AbortController();
    let dispose: (() => void) | undefined;
    async function load() {
      const url = tours[tour].indexUrl;
      if (!cache.current.has(url)) {
        const response = await fetch(url, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]) });
        if (!response.ok) throw new Error("Archive unavailable");
        cache.current.set(url, await response.json());
      }
      if (controller.signal.aborted || !node) return;
      const data = decodeWta(cache.current.get(url), book, checkedAt, photos.players);
      const note = bookNote(data.book);
      dispose = mountAtlas(node, data, async () => [], filters.current, async () => data.events, {
        tiers: WTA_TIERS, tourShort: "WTA", portraits: true, portraitByName: false, flags: true, hideLevel: tour === "125",
        playerPage: (id: string) => tour === "main" && book === "pinnacle" && pages[id] ? `/return-atlas/wta/players/${pages[id]}` : undefined,
        levelLabel: () => data.scope,
        sourceLabel: (row: { source: string }) => row.source,
        recordNote: `Prices: ${note} Retirements and walkovers are void. Qualifying, team events, ITF events and unclear records are left out.`,
        priceNote: `Prices: ${note}`,
        supplementNote: (c: { archive_supplement: number; void: number }) => `${c.archive_supplement ? `${c.archive_supplement} Pinnacle prices from Tennis-Data, no clock time · ` : ""}${c.void} retirements void`,
      });
      const total = Object.values(data.metadata.coverage as Record<string, { archive_completed_main_draw_matches: number }>).reduce((sum, row) => sum + row.archive_completed_main_draw_matches, 0);
      setLoaded({ key, error: false, text: `${data.metadata.matches.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")} finished matches priced (${(100 * data.metadata.matches / total).toFixed(1)}%)`,
        share: total > 0 ? Math.max(0, Math.min(100, 100 * data.metadata.matches / total)) : 0, players: data.metadata.players, note });
    }
    void load().catch(() => { if (!controller.signal.aborted) setLoaded({ key, error: true, text: "", share: 0, players: 0, note: "" }); });
    return () => { controller.abort(); dispose?.(); };
  }, [tour, book, ready, key, tours, pages, checkedAt]);
  const tourLabel = tourChoices.find(choice => choice.id === tour)!;
  return <section data-tour-sample={tour} className="ra-scope"><div data-tc-route="return-atlas" data-tour={tour}>
    <p className="ra-eyebrow"><span aria-hidden="true">Tour sample</span><span className="ra-eyebrow__note">{tourLabel.note}</span></p>
    <fieldset className="tc-seg tc-seg--tour" style={two}><legend className="sr-only">Tour sample</legend>
      {tourChoices.map(choice => <label key={choice.id} className="tc-seg__option" data-tour={choice.id}>
        <input className="tc-seg__input" type="radio" name="wta-tour" value={choice.id} checked={tour === choice.id} onChange={() => change({ tour: choice.id, book })} />
        <span>{choice.label}</span>
        <TourMark logo={choice.logo} tag={choice.tag} />
      </label>)}</fieldset>
    {tour === "main" && <fieldset className="tc-seg tc-seg--tour" style={{ ...two, gridArea: "auto / 1 / auto / -1" }}><legend className="sr-only">Bookmaker</legend>
      {bookChoices.filter(choice => tours.main.books[choice.id]).map(choice => <label key={choice.id} className="tc-seg__option" data-tour={choice.id}>
        <input className="tc-seg__input" type="radio" name="wta-book" value={choice.id} checked={book === choice.id} onChange={() => change({ tour, book: choice.id })} />
        <span>{choice.label} odds</span>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <span className="tc-mark tc-mark--book" data-book={choice.id} aria-hidden="true"><img src={choice.logo} alt="" width={66} height={28} decoding="async" draggable={false} /></span>
      </label>)}</fieldset>}
    <p className="tc-sample" role="status"><strong className="tc-sample__tour">{tourLabel.label}</strong>
      <span className="tc-sample__detail"> · {error ? "Archive unavailable" : summary?.text || "Loading records…"}</span>{summary && <span className="tc-players">{summary.players.toLocaleString("en-GB")} players</span>}</p>
    {summary && !error && <span className="tc-meter" aria-hidden="true"><i style={{ width: summary.share + "%" }} /></span>}</div>
    {error && <div role="alert">The selected archive couldn’t load. <button type="button" onClick={() => setAttempt(x => x + 1)}>Try again</button></div>}
    {summary && !error && <p className="atlas-sample-dates">Prices: {summary.note} {tour === "main" ? "WTA 125 is a separate sample." : "The main tour is a separate sample."}</p>}
    <div ref={root} hidden={error} />
    <noscript>Enable JavaScript to explore the women’s records.</noscript>
  </section>;
}
