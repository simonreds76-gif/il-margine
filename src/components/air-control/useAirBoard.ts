'use client';

import { useEffect, useState } from 'react';
import { AIR_CONTROL_URL, readAirBoard, type AirBoard } from '@/lib/air-control';

const EVERY = 10 * 60000;
/** One shared file straight from storage, so page views cost no server work. */
export function useAirBoard() {
  const [state, setState] = useState<{ board: AirBoard | null; ready: boolean; now: number }>({ board: null, ready: false, now: 0 });
  useEffect(() => {
    const controller = new AbortController();
    let last = 0;
    const load = () => {
      if (document.hidden || Date.now() - last < 60000) return;
      last = Date.now();
      fetch(AIR_CONTROL_URL, { signal: controller.signal }).then(r => { if (!r.ok) throw new Error('Unavailable'); return r.json(); })
        .then(data => setState(old => ({ board: readAirBoard(data) ?? old.board, ready: true, now: Date.now() })))
        .catch(() => { if (!controller.signal.aborted) setState(old => ({ ...old, ready: true, now: Date.now() })); });
    };
    load();
    const timer = setInterval(load, EVERY);
    document.addEventListener('visibilitychange', load);
    return () => { controller.abort(); clearInterval(timer); document.removeEventListener('visibilitychange', load); };
  }, []);
  return state;
}
