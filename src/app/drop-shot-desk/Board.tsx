"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import styles from "./board.module.css";
import { AfterMove } from "./AfterMove";
import OddsChart, { KeyGlyph, spanText } from "./OddsChart";
import { priceAxis } from "./odds-scale";
import { DeskIcon, marketIcon } from "./DeskIcon";
import Roundups from "./Roundups";
import { SETTLING_NOTE, State, VenueFlag, impliedText, marketName, pointsText } from "./DeskParts";
import { tournamentHost, tournamentKey, tournamentLeague } from "./tournament-labels";
import type { VenueMap } from "./DeskParts";
import { DESK_REFRESH_EVENT, DESK_REFRESH_STATE_EVENT } from "./RefreshBoard";
import {
  SCAN_VALIDITY_MINUTES, SCAN_VALIDITY_MS, availability, buildRoundups, cutoffOf, defaultRoundup, delta, dropPct, isOpen, isUpcomingListing,
  isQualifying, largestHidden, moveKey, outcomeLabel, outcomeOf, paper, displayedLimit, groupDrops, matchKey, orderDrops, percent, price,
  tally, timeToStart, units, observedStamp, utcClock, utcDate, utcStamp,
} from "./desk";
import type { DeskFixture, DeskMove, DropOrder } from "./desk";
import type { Circuit } from "./types";

const ATP_LEVELS = ["All levels", "ATP", "Challenger"];
const WTA_LEVELS = ["All levels", "WTA", "WTA 125"];
const ITF_LEVELS = ["All levels", "ITF Men", "ITF Women"];
const DRAWS = ["All rounds", "Main draw", "Qualifying"];
type Scope = "upcoming" | "all";
/** Upcoming matches can be ranked by the move, its detection or the scheduled start. */
const SORTS: { value: Exclude<DropOrder, "oldest">; label: string; note: string }[] = [
  { value: "largest", label: "Largest", note: "largest rise first" },
  { value: "newest", label: "Newest", note: "latest drop first, each match led by its latest drop" },
  { value: "soonest", label: "Starting soonest", note: "earliest scheduled match first" },
];
const NO_VENUES: VenueMap = {};
const UPCOMING_ID = "desk-upcoming";
const UPCOMING_HASH = "#desk-upcoming";
const ROUNDUPS_HASH = "#desk-roundups";
/** Longest the local clock sleeps between checks; it wakes exactly on the next cutoff anyway. */
const TICK_MS = 60_000;

function searchText(value: string) {
  return value.normalize("NFKD").toLowerCase().replace(/\p{M}/gu, "")
    .replace(/['’ʼ]/g, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

function matchesSearch(terms: string[], fields: string[]) {
  if (!terms.length) return true;
  const text = searchText(fields.join(" "));
  return terms.every(term => text.includes(term));
}

function latestQuoteOf(move: DeskMove | undefined) {
  if (!move?.quotes?.length) return undefined;
  const detection = Date.parse(move.after);
  let best: DeskMove["quotes"][number] | undefined;
  let bestTime = -Infinity;
  for (const quote of move.quotes) {
    const t = Date.parse(quote.time);
    if (Number.isFinite(t) && Number.isFinite(quote.price) && t >= bestTime) {
      best = quote;
      bestTime = t;
    }
  }
  if (!best || (Number.isFinite(detection) && bestTime < detection)) return undefined;
  return best;
}

/** "ATP Challenger Helsinki - R1" reads as "Helsinki": the tour is already said beside it. */

const roundOf = (league: string) => { const parts = league.split(" - "); return parts.length > 1 ? parts[parts.length - 1].trim() : ""; };
const fixtureTitle = (r: DeskMove) => r.fixtureLabel ?? `${r.player} vs ${r.opponent}`;

/** Tiny time-true trace of the recorded prices; breaks in capture stay open. */
function Spark({ move }: { move: DeskMove }) {
  const w = 104, h = 32, pad = 3;
  const pts = move.quotes
    .map(q => ({ t: Date.parse(q.time), p: q.price, gap: q.gap === true || q.omittedChanges === true }))
    .filter(q => Number.isFinite(q.t) && Number.isFinite(q.p) && q.p >= 1);
  if (!pts.length) return null;
  const t0 = pts[0].t, t1 = pts[pts.length - 1].t;
  const x = (t: number) => (t1 > t0 ? pad + ((t - t0) / (t1 - t0)) * (w - 2 * pad) : w / 2);
  const axis = priceAxis([...pts.map(q => q.p), move.old, move.new]);
  const y = (p: number) => pad + axis.fraction(p) * (h - 2 * pad);
  const d = pts.map((q, i) => (i === 0 || q.gap ? "M" : "L") + x(q.t).toFixed(1) + " " + y(q.p).toFixed(1)).join(" ");
  const ta = Date.parse(move.after);
  const hit = pts.find(q => q.t === ta);
  return <svg className={styles.spark} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
    <path d={`M${pad} ${y(pts[0].p)}H${w - pad}`} stroke="#74838d" strokeOpacity="0.26" strokeDasharray="2 3" />
    <path d={d} fill="none" stroke="#b7c6d0" strokeOpacity="0.75" strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round" />
    {pts.length === 1 && <circle cx={x(pts[0].t)} cy={y(pts[0].p)} r="2" fill="#b7c6d0" />}
    {hit && <circle cx={x(hit.t)} cy={y(hit.p)} r="2.8" fill="#8ce5bd" />}
  </svg>;
}

function RowLimit({ move }: { move: DeskMove }) {
  const earlier = move.beforeLimit;
  const detected = move.detectionLimit;
  const changed = earlier && (earlier.amount !== detected?.amount || earlier.currency !== detected?.currency);
  return <span className={styles.rowLimit} data-role="row-limit">
    <span>Max stake at detection <strong>{detected ? displayedLimit(detected.amount, detected.currency) : "Unrecorded"}</strong></span>
    {changed && <span>Earlier {displayedLimit(earlier.amount, earlier.currency)}</span>}
  </span>;
}

function ScheduledStart({ move, at, stale = false }: { move: DeskMove; at: number | null; stale?: boolean }) {
  const start = Date.parse(move.start);
  if (!Number.isFinite(start)) return <span className={styles.rowStart}>Start time TBC</span>;
  const countdown = !stale && at !== null && isOpen(move, at) ? timeToStart(start, at) : null;
  const today = at !== null && Math.floor(start / 86_400_000) === Math.floor(at / 86_400_000);
  return <span className={styles.rowStart}>
    {countdown && <span className={styles.countdown}>Starts in {countdown}</span>}
    <span>Scheduled <time dateTime={move.start}>{today ? utcClock(start) + " UTC" : utcStamp(start)}</time></span>
  </span>;
}

function DropRow({ move: r, selected, archive, at, stale, venue, onChoose }: {
  move: DeskMove; selected: boolean; archive: boolean; at: number | null; stale: boolean;
  venue?: VenueMap[string]; onChoose: (move: DeskMove) => void;
}) {
  const settled = archive ? paper(r) : null;
  const tag = archive && !r.market ? "" : marketName(r);
  const sym = tag ? marketIcon(r.market) : null;
  return (
    <button type="button" className={styles.item} data-drop="" aria-pressed={selected} onClick={() => onChoose(r)}>
      <span className={styles.itemTop}>
        <span className={styles.itemMeta}>
          <VenueFlag venue={venue} />
          <span>{[r.tour + (isQualifying(r) ? " qual." : ""), tournamentHost(r)].filter(Boolean).join(" · ")}</span>
        </span>
        <span className={styles.itemState}>
          {stale ? <span className={styles.state}>Last seen</span> : <State move={r} now={at} archive={archive} />}
          {settled !== null && <small data-tone={settled > 0 ? "won" : settled < 0 ? "lost" : undefined}>{units(settled)}</small>}
        </span>
      </span>
      <span className={styles.itemMatch}>{fixtureTitle(r)}</span>
      <span className={styles.itemSchedule}>
        <ScheduledStart move={r} at={at} stale={stale} />
        {tag && <span className={styles.mk}>{sym && <DeskIcon name={sym} size={13} />}{tag}</span>}
      </span>
      <span className={styles.itemMain}>
        <strong className={styles.itemName}>{r.player}</strong>
        <span className={styles.itemFigures}>
          <b className={styles.itemGain}>{pointsText(r)}<span className={styles.vh}> implied probability</span></b>
          <span className={styles.itemOdds}><span>{price(r.old)} → </span>{price(r.new)}</span>
        </span>
      </span>
      <span className={styles.itemFoot}>
        <span className={styles.itemWhen}>observed <time dateTime={r.after}>{archive ? utcStamp(r.after, true) : observedStamp(r.after, at, true)}</time></span>
        <Spark move={r} />
      </span>
      <RowLimit move={r} />
    </button>
  );
}

export default function Board({ moves, fixtures, archive, circuit = "ATP", initialBatchId, day, now, scanSeen, today, playingDay, venues = NO_VENUES, afterDrops, children }: {
  afterDrops?: ReactNode;
  children?: ReactNode;
  circuit?: Circuit;
  moves: DeskMove[];
  fixtures: DeskFixture[];
  archive: boolean;
  initialBatchId?: string;
  day?: string;
  playingDay?: string;
  /** Server render time in ms. The first paint uses it, so server and browser agree on what is still open. */
  now?: number;
  /** Latest saved scan timestamp in ms, when known, so the board shares the 20-minute validity boundary. */
  scanSeen?: number | null;
  /** True when `day` is the current UTC date. */
  today?: boolean;
  /** Host-country flags resolved on the server from the shared tournament registry; unknown venues are simply absent. */
  venues?: VenueMap;
}) {
  const listId = useId();
  const headId = useId();
  const sortId = useId();
  const noteId = useId();
  const resultsId = useId();
  const filterTrayId = useId();
  // Roundups are built from every recorded move, whatever the list is showing.
  const roundups = useMemo(() => (archive ? [] : buildRoundups(moves)), [moves, archive]);
  // Today opens on what is still open; past dates and direct roundup links open on the full record.
  const defaultScope: Scope = today && !initialBatchId ? "upcoming" : "all";
  const [scope, setScope] = useState<Scope>(defaultScope);
  // All recorded keeps the chronological record, including matches that have started.
  const [upcomingOrder, setUpcomingOrder] = useState<Exclude<DropOrder, "oldest">>("largest");
  const [scopeDay, setScopeDay] = useState(day);
  const [clock, setClock] = useState<number | null>(now ?? null);
  if (scopeDay !== day) { setScopeDay(day); setScope(defaultScope); }
  const levels = circuit === "WTA" ? WTA_LEVELS : circuit === "ITF" ? ITF_LEVELS : ATP_LEVELS;
  const [tour, setTour] = useState(levels[0]);
  const [market,setMarket] = useState("all");
  const [draw, setDraw] = useState(DRAWS[0]);
  const [alertedOnly, setAlertedOnly] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [query, setQuery] = useState("");
  const searchId = useId();
  const searchInput = useRef<HTMLInputElement>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickedBatch, setPickedBatch] = useState<string | undefined>(initialBatchId);
  // The receipt history is folded away for normal browsing; a direct ?batch= link arrives with it open.
  const [roundupsOpen, setRoundupsOpen] = useState(!!initialBatchId);
  const [selectedKey, setSelectedKey] = useState<string | null>(() => {
    const linked = initialBatchId ? roundups.find(r => r.id === initialBatchId) : undefined;
    return linked && linked.picks.length ? moveKey(linked.picks[0]) : null;
  });
  const listRef = useRef<HTMLOListElement>(null);
  const pickerRef = useRef<HTMLButtonElement>(null);
  const stageRef = useRef<HTMLElement>(null);
  const roundupsRef = useRef<HTMLElement>(null);
  const revealed = useRef(false);
  const scopeRef = useRef<Scope>(scope);
  scopeRef.current = scope;
  const pendingUpcomingJump = useRef(false);
  const [refreshState, setRefreshState] = useState<{ pending: boolean; cooling: boolean }>({ pending: false, cooling: false });

  useEffect(() => { setPickedBatch(initialBatchId); if (initialBatchId) setRoundupsOpen(true); }, [initialBatchId]);

  useEffect(() => {
    const onRefreshState = (e: Event) => {
      const detail = (e as CustomEvent<{ pending?: boolean; cooling?: boolean }>).detail;
      if (detail) setRefreshState({ pending: Boolean(detail.pending), cooling: Boolean(detail.cooling) });
    };
    window.addEventListener(DESK_REFRESH_STATE_EVENT, onRefreshState);
    return () => window.removeEventListener(DESK_REFRESH_STATE_EVENT, onRefreshState);
  }, []);

  const scrollUpcomingIntoView = useCallback(() => {
    window.requestAnimationFrame(() => {
      const heading = document.getElementById(UPCOMING_ID);
      if (!heading) return;
      const container = heading.closest<HTMLElement>("[data-upcoming-container]") ?? heading;
      container.scrollIntoView({ block: "start" });
      heading.focus({ preventScroll: true });
    });
  }, []);

  useEffect(() => {
    if (scope === "upcoming" && pendingUpcomingJump.current) {
      pendingUpcomingJump.current = false;
      scrollUpcomingIntoView();
    }
  }, [scope, scrollUpcomingIntoView]);

  // Jump to upcoming matches from the top date bar, including when viewing All recorded or filtered empty states.
  useEffect(() => {
    if (archive || !today) return;
    const jumpToUpcoming = () => {
      if (scopeRef.current !== "upcoming") {
        pendingUpcomingJump.current = true;
        setScope("upcoming");
        setSelectedKey(null);
      } else {
        scrollUpcomingIntoView();
      }
    };
    const onHash = () => {
      if (window.location.hash === UPCOMING_HASH) jumpToUpcoming();
    };
    const onClick = (e: MouseEvent) => {
      const link = (e.target as Element | null)?.closest?.(`a[href="${UPCOMING_HASH}"]`);
      if (!link) return;
      e.preventDefault();
      if (window.location.hash !== UPCOMING_HASH) {
        try { window.history.replaceState(null, "", UPCOMING_HASH); } catch { /* ignore */ }
      }
      jumpToUpcoming();
    };
    onHash();
    window.addEventListener("hashchange", onHash);
    document.addEventListener("click", onClick);
    return () => {
      window.removeEventListener("hashchange", onHash);
      document.removeEventListener("click", onClick);
    };
  }, [archive, today, scrollUpcomingIntoView]);

  // A direct ?batch= link lands on that roundup.
  useEffect(() => {
    if (revealed.current || !initialBatchId || !roundups.some(r => r.id === initialBatchId)) return;
    revealed.current = true;
    roundupsRef.current?.scrollIntoView({ block: "start" });
  }, [initialBatchId, roundups]);

  // The plain #desk-roundups anchor, on arrival or later, opens the history and reveals it.
  useEffect(() => {
    if (archive) return;
    const sync = () => {
      if (window.location.hash !== ROUNDUPS_HASH) return;
      setRoundupsOpen(true);
      window.requestAnimationFrame(() => roundupsRef.current?.scrollIntoView({ block: "start" }));
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [archive]);

  // The desk's "now": never earlier than the latest server stamp, and unknown (nothing open) without one.
  const at = archive || clock === null ? null : Math.max(clock, now ?? 0);
  const upcomingOnly = !archive && scope === "upcoming";

  const terms = useMemo(() => searchText(query).split(" ").filter(Boolean), [query]);
  const passes = useCallback((r: DeskMove) =>
    (archive || !alertedOnly || r.notified)
    && (tour === levels[0] || r.tour === tour)
    && (market==="all" || (r.market??"winner")===market)
    && (draw === DRAWS[0] || isQualifying(r) === (draw === "Qualifying"))
    && matchesSearch(terms, [r.player, r.opponent, r.fixtureLabel ?? "", tournamentLeague(r), tournamentHost(r)]), [tour, levels, draw, terms, market, alertedOnly, archive]);
  const matching = useMemo(() => moves.filter(passes), [moves, passes]);
  const scanLate = Boolean(!archive && today && scanSeen !== undefined && scanSeen !== null && at !== null && at >= scanSeen + SCAN_VALIDITY_MS);
  const upcoming = useMemo(() => (archive ? [] : matching.filter(r => isUpcomingListing(r, at, scanLate))), [archive, matching, at, scanLate]);
  const order = upcomingOnly ? upcomingOrder : "oldest";
  const groups = useMemo(() => groupDrops(
    archive ? matching : orderDrops(upcomingOnly ? upcoming : matching, order),
  ), [archive, matching, upcoming, upcomingOnly, order]);
  const rows = useMemo(() => groups.flatMap(group => group.drops), [groups]);
  const index = Math.max(0, rows.findIndex(m => moveKey(m) === selectedKey));
  const m = rows.length ? rows[index] : undefined;
  const currentKey = m ? moveKey(m) : null;
  const groupIndex = m ? Math.max(0, groups.findIndex(group => group.drops.includes(m))) : -1;
  const activeGroup = groupIndex >= 0 ? groups[groupIndex] : undefined;
  const lineIndex = activeGroup && m ? Math.max(0, activeGroup.drops.indexOf(m)) : 0;
  const activeRoundup = roundups.find(r => r.id === pickedBatch) ?? defaultRoundup(roundups);

  // Every moment at which a move, watchlist match, or today's 20-minute scan window stops being actionable.
  const cutoffs = useMemo(() => {
    if (archive) return [];
    const set = new Set<number>();
    if (today && scanSeen !== undefined && scanSeen !== null) set.add(scanSeen + SCAN_VALIDITY_MS);
    for (const r of moves) {
      const c = cutoffOf(r); if (c !== null) set.add(c);
      const start = Date.parse(r.start); if (Number.isFinite(start)) set.add(start);
    }
    for (const f of fixtures) { const c = cutoffOf(f); if (c !== null) set.add(c); }
    return Array.from(set).sort((a, b) => a - b);
  }, [archive, today, scanSeen, moves, fixtures]);
  // Keep start times and availability current locally, including after the tab wakes.
  useEffect(() => {
    if (archive || now === undefined) return;
    const wall = Date.now(), mono = performance.now();
    // The later of the device clock and the server stamp plus elapsed time, so a slow device clock cannot keep a record open.
    const serverClock = () => now + Math.max(0, Date.now() - wall, performance.now() - mono);
    let timer: number | undefined;
    const tick = () => {
      window.clearTimeout(timer);
      if (document.visibilityState !== "visible") return;
      const serverTime = serverClock(), t = Math.max(Date.now(), serverTime);
      setClock(t);
      const next = cutoffs.find(c => c > t);
      const untilMinute = TICK_MS - (t % TICK_MS);
      const delay = next === undefined ? untilMinute : Math.min(untilMinute, next - t);
      timer = window.setTimeout(tick, Math.max(50, delay + 25));
    };
    tick();
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("pageshow", tick);
    window.addEventListener("focus", tick);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", tick);
      window.removeEventListener("pageshow", tick);
      window.removeEventListener("focus", tick);
    };
  }, [archive, now, cutoffs]);

  // Keep the selected row visible inside the rail without moving the page.
  useEffect(() => {
    const list = listRef.current;
    const row = list?.querySelector<HTMLElement>('[data-drop][aria-pressed="true"]');
    if (!list || !row) return;
    const top = row.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
    const bottom = top + row.offsetHeight;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
  }, [currentKey, pickerOpen]);

  const choose = (move: DeskMove) => {
    setSelectedKey(moveKey(move));
    setPickerOpen(false);
    const key = matchKey(move);
    if (expandedGroups[key] === false) {
      setExpandedGroups(previous => {
        const next = { ...previous };
        delete next[key];
        return next;
      });
    }
  };
  const chooseRow = (move: DeskMove) => {
    choose(move);
    if (pickerOpen && pickerRef.current?.getClientRects().length) pickerRef.current.focus({ preventScroll:true });
  };
  const step = (dir: number) => {
    if (groups.length < 2 || groupIndex < 0) return;
    const target = groups[(groupIndex + dir + groups.length) % groups.length];
    if (target?.drops.length) choose(target.drops[0]);
  };
  const requestRefresh = () => {
    window.dispatchEvent(new CustomEvent(DESK_REFRESH_EVENT));
  };
  const clearFilters = () => { setTour(levels[0]); setDraw(DRAWS[0]); setMarket("all"); setQuery(""); setAlertedOnly(false); };
  const changeScope = (next: Scope) => { setScope(next); setSelectedKey(null); };
  // A new order starts from its own first entry; pressing the order already in use changes nothing.
  const changeOrder = (value: Exclude<DropOrder, "oldest">) => {
    if (value === order) return;
    setUpcomingOrder(value);
    setSelectedKey(null);
  };
  const toStage = () => window.requestAnimationFrame(() => stageRef.current?.scrollIntoView({ block: "start" }));
  // A roundup row always opens its chart: a closed selection switches the list to the
  // full record, and the filters are only cleared when they would hide that selection.
  const openFromRoundup = (move: DeskMove) => {
    if (!passes(move)) clearFilters();
    if (upcomingOnly && !isOpen(move, at)) setScope("all");
    choose(move);
    toStage();
  };
  const selectBatch = (id: string) => {
    setPickedBatch(id);
    try {
      const url = new URL(window.location.href);
      if (day) url.searchParams.set("day", day);
      url.searchParams.set("batch", id);
      window.history.replaceState(null, "", url);
    } catch { /* the address bar is a convenience, not a requirement */ }
  };
  const toRoundup = (id: string) => {
    selectBatch(id);
    setRoundupsOpen(true);
    window.requestAnimationFrame(() => roundupsRef.current?.scrollIntoView({ block: "start" }));
  };
  // As in the original ledger: up, down, Home and End move focus between entries.
  const onListKey = (e: KeyboardEvent<HTMLOListElement>) => {
    if (e.key === "Escape" && pickerOpen && pickerRef.current?.getClientRects().length) {
      e.preventDefault();
      setPickerOpen(false);
      pickerRef.current.focus({ preventScroll:true });
      return;
    }
    const buttons = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("button"));
    const i = buttons.findIndex(b => b === document.activeElement);
    const j = e.key === "ArrowDown" ? i + 1 : e.key === "ArrowUp" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? buttons.length - 1 : -1;
    if (i < 0 || j < 0 || !buttons[j]) return;
    e.preventDefault();
    buttons[j].focus();
  };

  const activeFilterCount = Number(!archive && alertedOnly) + Number(market !== "all") + Number(tour !== levels[0]) + Number(draw !== DRAWS[0]);
  const filtered = activeFilterCount > 0 || terms.length > 0;
  const lastQuote = latestQuoteOf(m);
  const latestIsDetection = Boolean(m && lastQuote && Date.parse(lastQuote.time) === Date.parse(m.after));
  const latestDiff = m && lastQuote ? Number((lastQuote.price - m.new).toFixed(3)) : 0;
  const outcome = m ? outcomeOf(m.result) : "pending";
  const pl = m ? paper(m) : null;
  const ownRoundup = m && m.batchId ? roundups.find(r => r.id === m.batchId) : undefined;
  const status = m && !archive && !scanLate ? availability(m, at, lastQuote?.time) : null;
  const noScanYet = Boolean(!archive && today && scanSeen === null);
  // The stage figures: the gap between the two captures and the lead before the scheduled start.
  const tBefore = m ? Date.parse(m.before) : NaN, tAfter = m ? Date.parse(m.after) : NaN, tStart = m ? Date.parse(m.start) : NaN;
  const apart = tAfter - tBefore, lead = tStart - tAfter;
  const showOut = !!m && (archive || outcome !== "pending");
  const round = m ? roundOf(m.league) : "";
  const marketLabel = m ? marketName(m) : "";
  const marketSym = m && marketLabel ? marketIcon(m.market) : null;
  const stagePlace = m ? ([tournamentHost(m), round, isQualifying(m) && !/^q/i.test(round) ? "Qualifying" : ""].filter(Boolean).join(" · ") || m.league) : "";
  const dayFixtures = fixtures.filter(f => (tour === levels[0] || tour === f.tour) &&
    matchesSearch(terms, [f.home, f.away, tournamentLeague(f), tournamentHost(f)])).sort((a, b) => a.start.localeCompare(b.start));
  const openFixtures = scanLate ? [] : dayFixtures.filter(f => isOpen(f, at));
  const upcomingFixtures = dayFixtures.filter(f => f.playState !== "started" && Date.parse(f.start) > (at ?? now ?? 0));
  const shownFixtures = upcomingOnly ? upcomingFixtures : dayFixtures;
  const revised = !archive && today ? upcomingFixtures.filter(f =>
    (f.previousStart || f.playState === "unknown" || f.playState === "started") &&
    (draw === DRAWS[0] || /qualif/i.test(f.league) === (draw === "Qualifying"))) : [];
  function listingStatus(f:DeskFixture) {
    if (f.playState === "started") return "Play already started · pre-match drops closed";
    if (f.playState === "unknown" || (f.playState === "unplayed" &&
        (scanLate || Date.parse(f.verifiedUntil ?? f.start) <= (at ?? now ?? 0))))
      return "First point unconfirmed · drops on hold";
    if (f.playState === "unplayed") return f.priced ? "Verified as unstarted · tracking odds" : "Verified as unstarted · awaiting odds";
    return f.priced === false ? "Listed · awaiting odds" : "Revised scheduled start";
  }
  const plural = (n: number, one: string, many: string) => n + " " + (n === 1 ? one : many);
  const sortNote = order === "newest" && scanLate
    ? "latest match detection first"
    : SORTS.find(s => s.value === order)?.note ?? "earliest detection first";
  const blank = !moves.length
    ? (archive
      ? "No recorded drops are in the replay."
      : noScanYet
        ? "No saved scan has been recorded yet today."
        : scanLate
          ? `No price drops recorded so far today, and the latest scan is over ${SCAN_VALIDITY_MINUTES} minutes old.`
          : playingDay ? "No price drops have been recorded for matches starting on this date."
          : today
            ? "No price drops have been recorded yet today."
            : "No price drops were recorded on this date.")
    : upcomingOnly && matching.length
      ? (scanLate
        ? `No last-seen drops match these filters and are still before their scheduled start.`
        : (matching.length === 1 ? "The one recorded drop here has" : "All " + matching.length + " recorded drops here have") + " passed their scheduled start or pre-match cutoff.")
      : terms.length ? "No drops match your search with the current filters." : alertedOnly ? "No confirmed Telegram alerts match these filters." : "No recorded drops match these filters.";

  const sortControls = upcomingOnly && <div className={styles.sortRow} role="group" aria-labelledby={sortId}>
    <span className={styles.lab} id={sortId}>Sort</span>
    <div className={styles.sort}>
      {SORTS.map(s => <button key={s.value} type="button" aria-pressed={order === s.value} onClick={() => changeOrder(s.value)}>{s.label}</button>)}
    </div>
  </div>;

  return <div className={styles.board} data-archive={archive ? "true" : undefined} data-stale={scanLate || undefined}>
    <div className={styles.tools}>
      <div className={styles.toolsBar}>
        <div className={`${styles.pick} ${styles.search}`} role="search" aria-label="Search this board">
          <label htmlFor={searchId}>Search</label>
          <input id={searchId} ref={searchInput} type="search" value={query}
            placeholder="Player or tournament" aria-label="Search by player or tournament"
            autoComplete="off" spellCheck={false} onChange={e => setQuery(e.target.value)}/>
          {query && <button type="button" className={styles.clearSearch} aria-label="Clear search"
            onClick={() => { setQuery(""); searchInput.current?.focus(); }}>Clear</button>}
        </div>
        {!archive && <div className={styles.scope} role="group" aria-label="Show drops">
          <button type="button" aria-pressed={scope === "upcoming"} onClick={() => changeScope("upcoming")}>Upcoming <small>{upcoming.length}</small></button>
          <button type="button" aria-pressed={scope === "all"} onClick={() => changeScope("all")}>All<span className={styles.scopeExtra}> recorded</span> <small>{matching.length}</small></button>
        </div>}
        <button type="button" className={styles.filterToggle} data-on={activeFilterCount ? "true" : undefined}
          aria-expanded={filtersOpen} aria-controls={filterTrayId} onClick={() => setFiltersOpen(open => !open)}>
          Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}
        </button>
        {activeFilterCount > 0 && !filtersOpen && <button type="button" className={styles.clearQuick} onClick={clearFilters}>Reset</button>}
        {!archive && roundups.length > 0 && <a className={styles.jump} href={ROUNDUPS_HASH} onClick={() => setRoundupsOpen(true)}>
          <span className={styles.jumpLong}>Telegram roundups</span><span className={styles.jumpShort} aria-hidden="true">Receipts</span> ({roundups.length}) <span aria-hidden="true">↓</span>
        </a>}
      </div>
      <div id={filterTrayId} className={styles.filterTray} hidden={!filtersOpen}>
        <div className={styles.filters} role="group" aria-label="Filter drops">
          <label className={styles.pick} data-on={tour !== levels[0] ? "true" : undefined}><span>Level</span>
            <select value={tour} onChange={e => setTour(e.target.value)}>{levels.map(v => <option key={v}>{v}</option>)}</select></label>
          <label className={styles.pick} data-on={draw !== DRAWS[0] ? "true" : undefined}><span>Draw</span>
            <select value={draw} onChange={e => setDraw(e.target.value)}>{DRAWS.map(v => <option key={v}>{v}</option>)}</select></label>
          {!archive && <label className={styles.pick} data-on={market !== "all" ? "true" : undefined}><span>Market</span>
            <select value={market} onChange={e=>setMarket(e.target.value)}><option value="all">All markets</option><option value="winner">Match winner</option><option value="totals">Total games</option><option value="spreads">Games handicap</option></select></label>}
          {!archive && <label className={styles.alertFilter}>
            <input type="checkbox" checked={alertedOnly} onChange={e => setAlertedOnly(e.target.checked)} />
            Alerted only
          </label>}
          {filtered && <button type="button" className={styles.clear} onClick={clearFilters}>Clear filters</button>}
        </div>
      </div>
    </div>

    {scanLate && <p className={styles.staleNotice} role="status">Last-seen prices only. Prices haven’t refreshed; live drop signals are paused.</p>}
    {m ? <div className={styles.desk} data-upcoming-container="">
      <section className={styles.rail} data-upcoming={upcomingOnly || undefined} aria-label={upcomingOnly ? "Upcoming moves" : "Recorded moves"}>
        <div className={styles.railHead}>
          <h2 id={!archive && today ? UPCOMING_ID : undefined} tabIndex={!archive && today ? -1 : undefined}>
            {upcomingOnly ? (scanLate ? "Last-seen pre-match drops" : "Upcoming drops") : "Price drops"} <small>{plural(groups.length, "match", "matches")} · {plural(rows.length, "drop", "drops")}</small>
          </h2>
          {sortControls}
          <p className={styles.railNote} id={noteId}>
            <b>pp</b> is the rise in implied probability (1 ÷ price){!archive && <> · {upcomingOnly ? (scanLate ? "last-seen records, not live" : "open pre-match drops") : "all recorded drops"}, {sortNote}</>}.
          </p>
        </div>
        <button ref={pickerRef} type="button" className={styles.picker} aria-expanded={pickerOpen} aria-controls={listId} onClick={() => setPickerOpen(open => !open)}>
          <span className={styles.pickerSummary}>
            <span className={styles.pickerLabel}>
              Match {groupIndex + 1} of {groups.length}{activeGroup && activeGroup.drops.length > 1 ? ` · drop ${lineIndex + 1} of ${activeGroup.drops.length}` : ""}
            </span>
            <span className={styles.pickerWho}>
              {m.fixtureLabel
                ? <><strong>{m.fixtureLabel}</strong> · {m.player} </>
                : <><strong>{m.player}</strong> vs {m.opponent} · </>}
              <b>{pointsText(m)}</b>
            </span>
          </span>
          <span className={styles.pickerCue}>{pickerOpen ? "Close list" : "Browse " + plural(groups.length, "match", "matches")}</span>
        </button>
        <ol id={listId} className={styles.railList} ref={listRef} data-open={pickerOpen ? "true" : "false"} onKeyDown={onListKey}>
          {groups.map(({key, drops}, i) => {
            const lead = drops[0];
            const more = drops.length - 1;
            // A large move folded behind a smaller, newer one stays visible on the match's own row.
            const biggest = largestHidden(drops);
            const otherOpen = !archive && !scanLate && !upcomingOnly && !isOpen(lead, at)
              ? drops.slice(1).filter(drop => isOpen(drop, at)).length : 0;
            const expanded = expandedGroups[key] ?? (!!m && m !== lead && drops.includes(m));
            const linesId = listId + "-lines-" + i;
            const renderRow = (r: DeskMove) => <DropRow key={moveKey(r)} move={r} selected={r === m} archive={archive}
              at={at} stale={scanLate} venue={venues[tournamentKey(r)]} onChoose={chooseRow} />;
            return <li key={key}>
              {renderRow(lead)}
              {more > 0 && <>
                <button type="button" className={styles.moreDrops} aria-expanded={expanded} aria-controls={linesId}
                  onClick={() => setExpandedGroups(previous => ({...previous, [key]: !expanded}))}>
                  <span aria-hidden="true">{expanded ? "−" : "+"}</span>
                  {expanded ? "Hide" : "Show"} {more} more {more === 1 ? "drop" : "drops"}
                  {otherOpen > 0 && <span> · {otherOpen} open</span>}
                  {!expanded && biggest && <span> · largest <b>{pointsText(biggest)}</b> {biggest.player}</span>}
                  <span className={styles.vh}> for {lead.fixtureLabel ?? (lead.player + " vs " + lead.opponent)}</span>
                </button>
                <div id={linesId} className={styles.otherDrops} hidden={!expanded}>
                  {expanded && drops.slice(1).map(renderRow)}
                </div>
              </>}
            </li>;
          })}
        </ol>
      </section>

      <article className={styles.stage} ref={stageRef} aria-labelledby={headId}>
        <div className={styles.stageTop}>
          <p className={styles.kick}>
            <VenueFlag venue={venues[tournamentKey(m)]} />
            <span><b>{m.tour}</b> · {stagePlace}</span>
            {archive && <span className={styles.tagMode}>Historical replay</span>}
            {!archive && lead > 0 && lead <= 3600000 && <span className={styles.tagMode}>
              {Date.parse(m.start)-Date.parse(m.before) <= 3600000 ? "Final-hour move" : "Detected in final hour"}
            </span>}
          </p>
          <div className={styles.stepper} role="group" aria-label="Step through matches">
            <button type="button" aria-label="Previous match" disabled={groups.length < 2} onClick={() => step(-1)}><span aria-hidden="true">‹</span></button>
            <span>{groupIndex + 1} / {groups.length}</span>
            <button type="button" aria-label="Next match" disabled={groups.length < 2} onClick={() => step(1)}><span aria-hidden="true">›</span></button>
          </div>
        </div>

        <div className={styles.hero} data-out={showOut ? "true" : undefined}>
          <div className={styles.heroWho}>
            <p className={styles.heroMatch}>{fixtureTitle(m)}</p>
            <div className={styles.heroSub}>
              {archive
                ? <span className={styles.rowStart}>Start <time dateTime={m.start}>{utcStamp(m.start)}</time></span>
                : <ScheduledStart move={m} at={at} stale={scanLate} />}
              {marketLabel && <p className={styles.market}>{marketSym && <DeskIcon name={marketSym} size={15} />}{marketLabel}</p>}
            </div>
            <div className={styles.heroPickRow}>
              <h2 id={headId}>{m.player}</h2>
              <span className={styles.heroGain}>{pointsText(m)}<small>implied prob.</small></span>
            </div>
          </div>
          <div className={styles.pair} role="group" aria-label="Observed move in decimal odds">
            <div className={styles.leg} data-role="earlier">
              <p className={styles.legCap}><KeyGlyph kind="earlier" />Earlier</p>
              <p className={styles.legOdds}>{price(m.old)}</p>
              <p className={styles.legTime}><time dateTime={m.before}>{utcClock(m.before, true)} UTC</time><span>{utcDate(m.before)}</span></p>
            </div>
            <span className={styles.arrow} aria-hidden="true">→</span>
            <div className={styles.leg} data-role="detected">
              <p className={styles.legCap}><KeyGlyph kind="detected" />Move observed</p>
              <p className={styles.legOdds}>{price(m.new)}</p>
              <p className={styles.legTime}><time dateTime={m.after}>{utcClock(m.after, true)} UTC</time><span>{utcDate(m.after)}</span></p>
            </div>
          </div>
          {showOut && <div className={styles.heroOut}>
            <p className={styles.settled} data-outcome={outcome}><b>{outcomeLabel(m)}</b>{archive && pl !== null && <span>{units(pl)}</span>}</p>
            {m.score ? <p className={styles.score}>{m.score}</p> : null}
          </div>}
          <div className={styles.heroLatest} data-role="latest" data-state={status?.open ? "fresh" : "historical"}>
            <span className={styles.latestCap}>
              <KeyGlyph kind={latestIsDetection ? "detected" : "latest"} />
              {scanLate ? "Last seen · not live" : status?.open ? "Latest recorded" : "Last pre-match"}
            </span>
            {lastQuote ? <span className={styles.latestBody}>
              <strong className={styles.latestOdds}>{price(lastQuote.price)}</strong>
              <time className={styles.latestTime} dateTime={lastQuote.time}>{utcStamp(lastQuote.time, true)}</time>
              <span className={styles.latestNote} data-drift={!latestIsDetection ? (latestDiff > 0 ? "rebound" : latestDiff < 0 ? "further" : "same") : undefined}>
                {latestIsDetection
                  ? (status?.open ? "Move detection is the latest scan" : "Move detection was the last pre-match scan")
                  : latestDiff > 0
                    ? delta(lastQuote.price - m.new) + " rebound since move"
                    : latestDiff < 0
                      ? delta(lastQuote.price - m.new) + " further drop since move"
                      : "Unchanged since move"}
              </span>
            </span> : <span className={styles.latestBody}>
              <span className={styles.latestNote}>No observations recorded for this selection</span>
            </span>}
            <RowLimit move={m} />
          </div>
          <div className={styles.statusLine}>
            {status && <p className={styles.avail} data-state={status.open ? "open" : "closed"}>
              <b>{status.label}</b> · {status.reason}. {status.detail}
            </p>}
            {scanLate && <span>Historical observation only</span>}
            {!showOut && m.notified && <span className={styles.pill} data-outcome={outcome}>{outcomeLabel(m)}</span>}
            {archive
              ? <span>{pl === null ? "Not settled in the replay" : "Historical replay · 1u at the price at detection"}</span>
              : <span>{m.notified || m.alertedAt ? "Private alert delivered" : "Observed drop"}{m.alertedAt ? " · sent " + observedStamp(m.alertedAt, at, true) : ""}</span>}
            {ownRoundup && <button type="button" className={styles.linkish} onClick={() => toRoundup(ownRoundup.id)}>In the {utcClock(ownRoundup.at)} UTC roundup</button>}
          </div>
        </div>

        {!archive && <AfterMove key={"after-" + (currentKey ?? "")} move={m} siblings={activeGroup?.drops ?? []} onChoose={choose} />}

        <details className={styles.fold}>
          <summary>Move details · implied chance {impliedText(m.old)} → {impliedText(m.new)}</summary>
          <dl className={styles.timing}>
          {/* The two magnitudes are never left bare: probability in points first, odds in percent second. */}
          <div data-role="gain">
            <dt>Implied probability</dt>
            <dd>{pointsText(m)}<small>{impliedText(m.old)} → {impliedText(m.new)}</small></dd>
          </div>
          <div data-role="shift">
            <dt>Odds change</dt>
            <dd>{delta(m.new - m.old)}<small>{percent(dropPct(m))}{Number.isFinite(apart) && apart > 0 ? " · captures " + spanText(apart) + " apart" : ""}</small></dd>
          </div>
          <div data-role="lead">
            <dt>Lead time</dt>
            <dd>{lead >= 0 ? spanText(lead) : "—"}<small>{lead >= 0 ? "before the scheduled start" : lead < 0 ? "observed after the scheduled time" : "no scheduled time recorded"}</small></dd>
          </div>
          </dl>
        </details>

        <OddsChart key={currentKey ?? "chart"} move={m} archive={archive} />
      </article>
    </div> : <section className={styles.blank} data-upcoming-container="" aria-label={upcomingOnly ? "Upcoming drops" : "Price drops"}>
      <div>
        <h2 id={!archive && today ? UPCOMING_ID : undefined} tabIndex={!archive && today ? -1 : undefined} className={styles.blankTitle}>
          {upcomingOnly ? "Upcoming drops" : "Price drops"}
        </h2>
        {sortControls}
        <p role="status">{blank}</p>
        {!archive && today && !initialBatchId && <a className={styles.back} href="#tournament-coverage">See the match schedule ↓</a>}
        {scanLate && <button type="button" className={styles.ghost} disabled={refreshState.pending || refreshState.cooling} onClick={requestRefresh}>
          {refreshState.pending ? "Checking…" : "Refresh board"}
        </button>}
        {filtered && moves.length > 0 && <button type="button" className={styles.ghost} onClick={clearFilters}>Clear filters</button>}
        {upcomingOnly && matching.length > 0 && <button type="button" className={styles.ghost} onClick={() => changeScope("all")}>Show all recorded ({matching.length})</button>}
      </div>
      {/* The empty-court drawing from the original "no price drop seen yet" state. */}
      <svg className={styles.court} viewBox="0 0 238 112" aria-hidden="true" focusable="false">
        <g fill="none" stroke="#33454f" strokeWidth="2"><rect x="2" y="2" width="234" height="108" /><path d="M2 15.5H236M2 96.5H236M56 15.5V96.5M182 15.5V96.5M56 56H182" /></g>
        <path d="M119 0V112" stroke="#8497a4" strokeWidth="2" strokeDasharray="2 4" />
      </svg>
    </section>}

    {afterDrops}

    {/* The day's alert results stay in the open: three ruled cells, one per market, the same tallies as before. */}
    {!archive && <section className={styles.results} aria-labelledby={resultsId}>
      <header className={styles.resultsHead}>
        <h2 id={resultsId}>Alert results <small>{day} UTC</small></h2>
        <p>Confirmed Telegram deliveries under the four-point policies in force at the time. Each selection is tracked at 1u using its alerted line and price.</p>
      </header>
      <div className={styles.returnGrid}>{[["winner","Match winner"],["spreads","Games handicap"],["totals","Total games"]].map(([key,label])=>{
        const sum=tally(moves.filter(row=>row.fourPointAlert && (row.market ?? "winner") === key));
        return <section key={key}><h3>{label}</h3>
          <p className={styles.returnNet} data-tone={sum.settled ? (sum.net > 0 ? "won" : sum.net < 0 ? "lost" : undefined) : undefined}>{sum.settled ? units(sum.net) : "—"} <small>paper P/L</small></p>
          <p>{sum.won}W · {sum.lost}L · {sum.pending} pending{sum.pushed ? " · "+sum.pushed+" push" : ""}{sum.voided ? " · "+sum.voided+" void" : ""}{sum.split ? " · "+sum.split+" split" : ""}</p>
          <p>{sum.settled}u settled · ROI {sum.roi===null ? "—" : percent(sum.roi)}</p>
        </section>;
      })}</div>
      <details className={styles.fold}>
        <summary>How results are settled</summary>
        <p className={styles.fine}>{SETTLING_NOTE} A push returns the stake. Voids and pending selections are left out of settled stake.</p>
      </details>
    </section>}
    {!archive && <Roundups roundups={roundups} active={activeRoundup} currentKey={currentKey} now={at} open={roundupsOpen} onToggle={() => setRoundupsOpen(open => !open)} onSelect={selectBatch} onOpen={openFromRoundup} sectionRef={roundupsRef} />}

    {fixtures.length > 0 && <details className={styles.fold}>
      <summary>{upcomingOnly
        ? "Upcoming watchlist (" + plural(upcomingFixtures.length, "match", "matches") + ")"
        : "Latest watchlist (" + plural(dayFixtures.length, "match", "matches") + " · " + openFixtures.length + " still open)"}</summary>
      {shownFixtures.length ? <div className={styles.scroll}>
        <table className={styles.table}>
          <thead><tr><th scope="col">Match</th><th scope="col">Tournament</th><th scope="col">Scheduled start (UTC)</th></tr></thead>
          <tbody>{shownFixtures.map(f => {
            const a = availability(f, at);
            return <tr key={[f.home, f.away, f.start].join("/")}>
              <td>{f.home} {f.homePrice !== undefined && <b>{price(f.homePrice)}</b>}<br />{f.away} {f.awayPrice !== undefined && <b>{price(f.awayPrice)}</b>}</td>
              <td><span className={styles.venue}><VenueFlag venue={venues[tournamentKey(f)]} /><span>{tournamentLeague(f)}</span></span></td>
              <td>{utcStamp(f.start)}<br /><span className={styles.state} data-open={!scanLate && a.open ? "true" : undefined}>{scanLate && f.playState !== "started" && f.playState !== "unknown" && f.priced !== false ? "Last seen · not live" : f.playState === "unknown" || f.playState === "started" || f.priced === false || f.playState === "unplayed" ? listingStatus(f) : a.label+" · "+a.reason}</span></td>
            </tr>;
          })}</tbody>
        </table>
      </div> : <p className={styles.empty} role="status">{upcomingOnly
        ? (scanLate
          ? "No watchlist match is still before its scheduled start."
          : "No watchlist match is still verified open before its scheduled start.")
        : "No watchlist match fits this tour."}</p>}
    </details>}
    {children}
    {revised.length > 0 && <section className={styles.revisions} aria-label="Revised starts">
      <h3>Revised starts <small>{revised.length}</small></h3>
      <ul>{revised.map(f=><li key={[f.home,f.away,f.start].join("|")}>
        <span><strong>{f.home} vs {f.away}</strong><small>{tournamentHost(f)} · {listingStatus(f)}</small></span>
        <span><time dateTime={f.start}>{utcStamp(f.start)}</time>
          {f.previousStart && <small>Previously {utcStamp(f.previousStart)}</small>}</span>
      </li>)}</ul>
    </section>}
  </div>;
}
