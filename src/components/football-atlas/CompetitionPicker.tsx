"use client";

import Image from "next/image";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { homeLeagueLogos } from "@/lib/home-competition";
import styles from "./CompetitionPicker.module.css";

const crests: Record<string, string> = {
  ...homeLeagueLogos,
  "Champions League": "/league-logos/champions-league.webp",
  "Europa League": "/league-logos/europa-league.webp",
  "Conference League": "/league-logos/conference-league.webp",
  "UEFA Super Cup": "/league-logos/uefa-super-cup.webp",
  "FA Cup": "/league-logos/fa-cup.webp",
  "Carabao Cup": "/league-logos/carabao-cup.webp",
  "DFB Pokal": "/league-logos/dfb-pokal.webp",
  "Coupe de France": "/league-logos/coupe-de-france.webp",
  "Coppa Italia": "/league-logos/coppa-italia.webp",
  "Copa del Rey": "/league-logos/copa-del-rey.webp",
};

function Crest({ name }: { name: string }) {
  const src = crests[name];
  if (src) return <span className={styles.crest} data-dark={name === "UEFA Super Cup" || undefined}>
    <Image unoptimized loading="eager" src={src} width={24} height={24} alt="" />
  </span>;
  return <span className={styles.collection} aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
    <path d="m3 7 9-4 9 4-9 4-9-4Zm0 5 9 4 9-4M3 17l9 4 9-4" strokeLinejoin="round" />
  </svg></span>;
}

type Props = { league: string; leagueValue: string; cups: string[]; value: string; onChange: (value: string) => void; label: string };

export function CompetitionPicker({ league, leagueValue, cups, value, onChange, label }: Props) {
  const options = [{ value: leagueValue, name: league }, { value: "all", name: "All covered competitions" },
    ...cups.map(name => ({ value: name, name }))];
  const selected = Math.max(0, options.findIndex(o => o.value === value));
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const search = useRef({ text: "", time: 0 });
  const [highlight, setHighlight] = useState<number | null>(null);
  const open = highlight !== null;
  useEffect(() => {
    if (!open) return;
    function dismiss(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setHighlight(null);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);
  useEffect(() => {
    if (highlight !== null) {
      const row = document.getElementById(id + "-" + highlight);
      const menu = row?.parentElement;
      if (row && menu) {
        if (row.offsetTop < menu.scrollTop) menu.scrollTop = row.offsetTop;
        else if (row.offsetTop + row.offsetHeight > menu.scrollTop + menu.clientHeight) menu.scrollTop = row.offsetTop + row.offsetHeight - menu.clientHeight;
      }
    }
  }, [highlight, id]);
  function choose(index: number) {
    onChange(options[index].value);
    setHighlight(null);
    trigger.current?.focus({ preventScroll: true });
  }
  function keyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const last = options.length - 1;
    switch (event.key) {
      case "ArrowDown": setHighlight(open ? Math.min(last, highlight + 1) : selected); break;
      case "ArrowUp": setHighlight(open ? Math.max(0, highlight - 1) : selected); break;
      case "Home": setHighlight(0); break;
      case "End": setHighlight(last); break;
      case "Enter": case " ": if (open) choose(highlight); else setHighlight(selected); break;
      case "Escape": if (!open) return; setHighlight(null); event.stopPropagation(); break;
      default: {
        if (event.key.length !== 1 || event.ctrlKey || event.altKey || event.metaKey) return;
        const now = Date.now();
        const text = (now - search.current.time < 700 ? search.current.text : "") + event.key.toLowerCase();
        search.current = { text, time: now };
        const match = options.findIndex(o => o.name.toLowerCase().startsWith(text));
        if (match >= 0) setHighlight(match);
      }
    }
    event.preventDefault();
  }
  return <div ref={root} className={styles.picker}>
    <span className={styles.label}>Competition</span>
    <button type="button" ref={trigger} role="combobox" aria-label={label} aria-describedby={id + "-value"} aria-expanded={open}
      aria-controls={id} aria-haspopup="listbox" aria-activedescendant={open ? id + "-" + highlight : undefined}
      className={styles.trigger} onClick={() => setHighlight(open ? null : selected)} onKeyDown={keyDown} onBlur={() => setHighlight(null)}>
      <Crest name={options[selected].name} /><span id={id + "-value"}>{options[selected].name}</span>
      <svg className={styles.arrow} aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="m3.5 6 4.5 4.5L12.5 6"/></svg>
    </button>
    <ul hidden={!open} role="listbox" id={id} aria-label={label} className={styles.menu}>
      {options.map((opt, index) => <li key={opt.value} role="option" id={id + "-" + index} aria-selected={index === selected}
        data-active={index === highlight} onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
        <Crest name={opt.name} /><span>{opt.name}</span>{index === selected && <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2"><path d="m2.5 8.5 3.5 3.2L13.5 4"/></svg>}
      </li>)}
    </ul>
  </div>;
}
