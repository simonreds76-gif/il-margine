"use client";

import { useState } from "react";

import type { Row } from "./picks";
import { bookmakerFor, oddsAt, postedTip, readForm, selectionFor, unitsFor, type Bookmaker, type Posted, type TipBase } from "./post";

const field = "mt-1 min-h-11 w-full min-w-0 rounded-lg border border-slate-600 bg-slate-950 px-3 text-base text-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-300 sm:text-sm";

/** Posts one signal through the same route as the normal Add Bet form: website first, then Telegram. */
export default function PostTip({ row, base, bookmakers, posted, onPosted }: {
  row: Row; base: TipBase; bookmakers: Bookmaker[]; posted: Posted[]; onPosted: (tip: Posted) => void;
}) {
  const selection = selectionFor(row);
  const first = bookmakerFor(bookmakers, row.shownBooks.find((b) => bookmakerFor(bookmakers, b)) ?? "");
  const [odds, setOdds] = useState(row.shownOdds.toFixed(2));
  const [book, setBook] = useState(first ? String(first.id) : "");
  const [units, setUnits] = useState(unitsFor(row.shownGrade, row.market));
  const [note, setNote] = useState(row.boost ? "Needs Bench Boost" : "");
  const [state, setState] = useState<"idle" | "sending" | "check">("idle");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const live = postedTip(posted, base, selection);
  const values = readForm(odds, units, book);
  const ev = values ? 100 * (values.odds * row.chance - 1) : null;

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!values || state !== "idle" || live) return;
    setState("sending");
    setMessage(null);
    const tip = { event: base.event, player: base.player, selection, odds: values.odds, stake: values.stake, match_date: base.date };
    try {
      const res = await fetch("/api/admin/bets", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ market: "props", category: base.category, ...tip, bookmaker_id: values.bookmaker_id, notes: note.trim() || null }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setState("idle");
        setMessage({ ok: false, text: res.status === 401 ? "Not posted: your login has expired. Sign in on the Admin page, then try again." : `Not posted: ${data.error || "the site refused it"}.` });
        return;
      }
      setState("idle");
      setMessage({ ok: true, text: `Posted on the website.${data.telegram?.status === "posted" ? " Sent to Telegram." : ` Not sent to Telegram (${data.telegram?.reason || "no answer"}).`}` });
      onPosted(tip);
    } catch {
      // The answer was lost, so the tip may be up. Never offer a second click here.
      setState("check");
      setMessage({ ok: false, text: "No answer from the site, so the tip may be up already. Check the player props page before you post it again, then refresh this page." });
    }
  }

  const status = message && <p role="status" className={`text-sm ${message.ok ? "text-emerald-200" : "text-amber-200"}`}>{message.text}</p>;
  if (live) return (
    <div className="space-y-1 text-sm">
      <p className="font-semibold text-emerald-200">On the website: {live.player}, {live.selection} at {Number(live.odds).toFixed(2)}, {live.stake}u.</p>
      {status}
      <a href="/admin" className="inline-flex min-h-11 items-center text-emerald-200 underline underline-offset-4">Change or remove it in Admin, Pending</a>
    </div>
  );
  return (
    <form onSubmit={send} className="space-y-3 text-sm">
      <p><strong className="text-white">{base.player}, {selection}</strong><span className="block text-xs text-slate-400">{base.event}</span></p>
      {!base.known && <p className="text-amber-200">The site does not recognise this player for sure. It will post without his photo, so check the name.</p>}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <label className="text-xs text-slate-400">Bookmaker
          <select required className={field} value={book} onChange={(e) => { setBook(e.target.value); const o = oddsAt(row, bookmakers, e.target.value); setOdds(o ? o.toFixed(2) : ""); }}>
            <option value="">Select</option>
            {bookmakers.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </label>
        <label className="text-xs text-slate-400">Odds<input required inputMode="decimal" className={`${field} tabular-nums`} value={odds} onChange={(e) => setOdds(e.target.value)} /></label>
        <label className="text-xs text-slate-400">Units<input required inputMode="decimal" className={`${field} tabular-nums`} value={units} onChange={(e) => setUnits(e.target.value)} /></label>
        <label className="text-xs text-slate-400">Note (optional)<input className={field} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      </div>
      <p aria-live="polite" className={ev != null && ev < 5 ? "text-amber-200" : "text-slate-300"}>
        {ev == null ? "Fill in the bookmaker, odds and units." : `EV at these odds: ${ev > 0 ? "+" : ""}${ev.toFixed(1)}%.${ev < 5 ? ` Too low: we take ${row.take.toFixed(2)} or more.` : ""}`}
      </p>
      <button type="submit" disabled={!values || state !== "idle"} className="min-h-11 w-full rounded-lg bg-emerald-400 px-5 font-semibold text-emerald-950 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-300 disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-400 sm:w-auto">
        {state === "sending" ? "Posting" : "Post to website and Telegram"}
      </button>
      {status}
    </form>
  );
}
