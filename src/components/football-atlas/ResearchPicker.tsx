"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import styles from "./CompetitionPicker.module.css";

type Option = {value: string; name: string; icon?: ReactNode; detail?: string};
type Props = {options: Option[]; value: string; onChange: (value: string) => void; label: string; caption: string};

export function ResearchPicker({options, value, onChange, label, caption}: Props) {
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
    <span className={styles.label}>{caption}</span>
    <button type="button" ref={trigger} role="combobox" aria-label={label} aria-describedby={id + "-value"} aria-expanded={open}
      aria-controls={id} aria-haspopup="listbox" aria-activedescendant={open ? id + "-" + highlight : undefined}
      className={styles.trigger} onClick={() => setHighlight(open ? null : selected)} onKeyDown={keyDown} onBlur={() => setHighlight(null)}>
      {options[selected].icon}<span id={id + "-value"}>{options[selected].name}</span>
      <svg className={styles.arrow} aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="m3.5 6 4.5 4.5L12.5 6"/></svg>
    </button>
    <ul hidden={!open} role="listbox" id={id} aria-label={label} className={styles.menu}>
      {options.map((opt, index) => <li key={opt.value} role="option" id={id + "-" + index} aria-selected={index === selected}
        data-active={index === highlight} onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
        {opt.icon}<span>{opt.name}{opt.detail && <small className={styles.detail}>{opt.detail}</small>}</span>{index === selected && <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2"><path d="m2.5 8.5 3.5 3.2L13.5 4"/></svg>}
      </li>)}
    </ul>
  </div>;
}
