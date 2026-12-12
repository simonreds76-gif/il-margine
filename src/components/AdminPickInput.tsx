"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { pickSides } from "@/lib/pick-sides";
import { foldNameText } from "@/lib/player-name-matching";
import { PreviewImage } from "./AdminPickPreview";

type Pick = { market: string; category: string; match_date: string; event: string; player: string };
type Side = "home" | "away" | "player";
type Option = { name: string; club?: string; badge: string; photo?: string };

export function activeSide(event: string, caret: number): Side {
  const { start } = pickSides(event);
  return start < 0 || caret <= start ? "home" : "away";
}

export function applyChoice(value: string, side: Side, name: string) {
  if (side === "player") return name;
  const { home, separator, away } = pickSides(value);
  return side === "home" ? name + (separator || " vs ") + away : home + separator + name;
}

export function choiceIndex(count: number, active: number) {
  return count === 1 ? 0 : active >= 0 && active < count ? active : -1;
}

export function preventPickSubmit(key: string, choosing: boolean) {
  return key === "Enter" && choosing;
}

const fold = (s: string) => foldNameText(s).toLowerCase();

export default function AdminPickInput({ pick, field, onChange, placeholder }: {
  pick: Pick; field: "event" | "player"; onChange: (text: string) => void; placeholder?: string;
}) {
  const id = useId();
  const ref = useRef<HTMLInputElement>(null);
  const [editing, setEditing] = useState<{side: Side; inline: boolean} | null>(null);
  const [reply, setReply] = useState<{key: string; rows: Option[]} | null>(null);
  const [active, setActive] = useState(-1);
  const value = pick[field];
  const enabled = pick.market === "props" || (field === "event" && ["atg", "betbuilders"].includes(pick.market));
  const sides = pickSides(pick.event);
  const side = editing?.side ?? (field === "player" ? "player" : "home");
  const text = side === "player" ? value : sides[side];
  const query = enabled && editing && pick.category && text.trim().length >= 2 &&
    (side !== "player" || (sides.home && sides.away && pick.match_date))
    ? new URLSearchParams({ market: pick.market, category: pick.category, event: pick.event,
      match_date: pick.match_date, suggest: side, q: text.trim() }).toString() : "";

  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch("/api/admin/bets?" + query, { cache:"no-store", signal:controller.signal });
        if (!res.ok) return;
        const { suggestions } = await res.json();
        if (!controller.signal.aborted && Array.isArray(suggestions)) setReply({key:query, rows:suggestions});
      } catch { /* Typing and saving still work without the map. */ }
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query]);

  const rows = query && reply?.key === query ? reply.rows : [];
  const index = choiceIndex(rows.length, active);
  // The selected suffix is a suggestion. Never mutate a posted name just by opening Edit.
  const inline = editing?.inline && rows.length === 1 && fold(rows[0].name).startsWith(fold(text)) &&
    rows[0].name.length > text.length && value.endsWith(text)
    ? rows[0].name.slice(text.length) : "";
  useLayoutEffect(() => {
    if (inline) ref.current?.setSelectionRange(value.length, value.length + inline.length);
  }, [inline, value]);
  const close = () => { setEditing(null); setActive(-1); setReply(null); };
  function choose(option: Option) {
    const next = applyChoice(value, side, option.name);
    onChange(next);
    close();
    ref.current?.focus();
    requestAnimationFrame(() => {
      const el = ref.current;
      if (el && el === document.activeElement) el.setSelectionRange(next.length, next.length);
    });
  }
  function start(el: HTMLInputElement, typing: boolean) {
    const caret = el.selectionStart ?? el.value.length;
    setActive(-1);
    setEditing({side:field === "player" ? "player" : activeSide(el.value, caret),
      inline:typing && caret === el.value.length});
  }

  return <div className="relative">
    <input ref={ref} type="text" required={field === "event"} placeholder={placeholder}
      aria-label={field === "event" ? "Event" : "Player"}
      value={value + inline}
      {...(enabled ? {
        role:"combobox", autoComplete:"off", "aria-autocomplete":"both" as const,
        "aria-expanded":!!rows.length, "aria-controls":rows.length ? id : undefined,
        "aria-activedescendant":index >= 0 ? id + "-" + index : undefined,
      } : {})}
      onClick={e => { if (enabled) start(e.currentTarget, false); }}
      onChange={e => {
        onChange(e.currentTarget.value);
        if (enabled) start(e.currentTarget, (e.nativeEvent as InputEvent).inputType === "insertText");
      }}
      onBlur={close}
      onKeyDown={e => {
        if (!enabled || e.nativeEvent.isComposing) return;
        if (e.key === "Escape" && editing) { e.preventDefault(); e.stopPropagation(); close(); return; }
        if (preventPickSubmit(e.key, !!query)) e.preventDefault();
        if (!rows.length) return;
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const step = e.key === "ArrowDown" ? 1 : -1;
          const next = index < 0 ? (step === 1 ? 0 : rows.length-1) : (index+step+rows.length)%rows.length;
          setActive(next);
          document.getElementById(id + "-" + next)?.scrollIntoView({block:"nearest"});
        } else if (e.key === "Enter" || (e.key === "Tab" && !e.shiftKey)) {
          if (side === "home" && index >= 0 && !sides.away) e.preventDefault();
          if (index >= 0) choose(rows[index]);
        }
      }}
      className="w-full bg-slate-800 border border-slate-700 rounded px-4 py-3 focus:outline-none focus:border-emerald-500" />
    {rows.length > 0 && <div id={id} role="listbox" aria-label={side + " suggestions"}
      className="absolute z-50 mt-1 max-h-60 w-full overflow-y-auto rounded-lg border border-slate-600 bg-slate-900 p-1 shadow-xl">
      {rows.map((row, i) => <div id={id + "-" + i} key={row.name + i}
        role="option" aria-selected={i === index}
        onMouseDown={e => e.preventDefault()} onClick={() => choose(row)}
        className={"flex cursor-pointer items-center gap-3 rounded p-2 text-sm hover:bg-slate-700 " +
          (i === index ? "bg-emerald-900 text-white" : "text-slate-100")}>
        {row.photo && <PreviewImage player key={row.photo} src={row.photo} />}
        <div className="min-w-0 flex-1">
          <div className="font-semibold">{row.name}</div>
          {row.club && <div className="text-xs text-slate-300">{row.club}</div>}
        </div>
        <PreviewImage key={row.badge} src={row.badge} />
      </div>)}
    </div>}
  </div>;
}
