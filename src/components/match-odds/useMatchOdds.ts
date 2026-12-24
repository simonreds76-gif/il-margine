'use client';

import { useEffect, useState } from 'react';
import { MATCH_ODDS_URL, readMatchOdds, type MatchOddsBoard } from '@/lib/match-odds';

const EVERY = 5 * 60000;
/** One small shared file straight from storage, so page views cost no server work. Reread while the tab is open. */
export function useMatchOdds() {
  const [state, setState] = useState<{ board: MatchOddsBoard | null; ready: boolean }>({ board: null, ready: false });
  useEffect(() => {
    const controller = new AbortController();
    let last = 0;
    const load = () => {
      if (document.hidden || Date.now() - last < 60000) return;
      last = Date.now();
      fetch(MATCH_ODDS_URL, { signal: controller.signal }).then(r => { if (!r.ok) throw new Error('Unavailable'); return r.json(); })
        .then(data => setState(old => ({ board: readMatchOdds(data) ?? old.board, ready: true })))
        .catch(() => { if (!controller.signal.aborted) setState(old => ({ ...old, ready: true })); });
    };
    load();
    const timer = setInterval(load, EVERY);
    document.addEventListener('visibilitychange', load);
    return () => { controller.abort(); clearInterval(timer); document.removeEventListener('visibilitychange', load); };
  }, []);
  return state;
}
