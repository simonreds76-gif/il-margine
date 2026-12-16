"use client";

import { useEffect, useRef, useState } from "react";
import { freshSignals, SIGNAL_POINTS, type Signal } from "./signal-bell";
import styles from "./board.module.css";

const CHECK_MS = 60_000;
const ON_KEY = "desk-bell-on";
const SEEN_KEY = "desk-bell-seen";

function load(key: string) {
  try { return window.localStorage.getItem(key); } catch { return null; }
}
function save(key: string, value: string) {
  try { window.localStorage.setItem(key, value); } catch { /* private mode: the bell still works for this visit */ }
}

/** Short two-note chime made in the page, so no sound file is needed. */
function chime(ctx: AudioContext) {
  const t = ctx.currentTime;
  for (const [i, freq] of [880, 1320].entries()) {
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, t + i * 0.18);
    gain.gain.exponentialRampToValueAtTime(0.25, t + i * 0.18 + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.18 + 0.35);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t + i * 0.18);
    osc.stop(t + i * 0.18 + 0.4);
  }
}

/**
 * Private desk bell: checks every minute, also while the tab is hidden, and rings
 * with a sound and a desktop notification for each new move above the threshold.
 */
export function SignalBell() {
  const [on, setOn] = useState(false);
  const [note, setNote] = useState("");
  const audio = useRef<AudioContext | null>(null);
  const seen = useRef<Set<string>>(new Set());

  useEffect(() => {
    try { seen.current = new Set(JSON.parse(load(SEEN_KEY) ?? "[]")); } catch { seen.current = new Set(); }
    if (load(ON_KEY) === "1") { setOn(true); setNote("Click once to allow sound"); }
  }, []);

  useEffect(() => {
    if (!on) return;
    let first = seen.current.size === 0, stopped = false;
    async function check() {
      try {
        const res = await fetch("/api/drop-shot-desk/signals", { cache: "no-store" });
        if (!res.ok) return;
        const body = (await res.json()) as { signals: Signal[] };
        const fresh = freshSignals(body.signals, seen.current, first);
        first = false;
        save(SEEN_KEY, JSON.stringify([...seen.current].slice(-500)));
        if (stopped || !fresh.length) return;
        if (audio.current) { void audio.current.resume().then(() => audio.current && chime(audio.current)); }
        if ("Notification" in window && Notification.permission === "granted") {
          for (const s of fresh) {
            const n = new Notification("Drop Shot Desk", { body: s.text, tag: s.key });
            n.onclick = () => { window.focus(); n.close(); };
          }
        }
        setNote(fresh[fresh.length - 1].text);
      } catch { /* next check retries */ }
    }
    void check();
    const timer = window.setInterval(check, CHECK_MS);
    return () => { stopped = true; window.clearInterval(timer); };
  }, [on]);

  async function turnOn() {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (Ctx && !audio.current) audio.current = new Ctx();
    await audio.current?.resume();
    if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission();
    if (audio.current) chime(audio.current);
    save(ON_KEY, "1");
    setOn(true);
    setNote(`On · rings for new moves above ${SIGNAL_POINTS} pp`);
  }
  function turnOff() {
    save(ON_KEY, "0");
    setOn(false);
    setNote("");
  }

  const needsClick = on && !audio.current;
  return <div className={styles.bell}>
    <button type="button" className={styles.refreshButton} aria-pressed={on && !needsClick}
      onClick={on && !needsClick ? turnOff : turnOn}>
      {needsClick ? "Click for sound" : on ? "Alerts on" : "Alerts off"}
    </button>
    {note && <span className={styles.bellNote} role="status">{note}</span>}
  </div>;
}
