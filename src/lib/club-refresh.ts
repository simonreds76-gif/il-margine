/** How long a club page may be kept before it is rebuilt. Each rebuild is a paid write (24 Dec 2026). */
const MATCH_TIME_SECONDS = 600;
const QUIET_SECONDS = 10_800;
/** Expected and confirmed line-ups move in this window; the page's own clock stops 15 minutes after kick-off. */
const BEFORE = 2 * 3_600_000;
const AFTER = 15 * 60_000;

/** True while a new line-up can still reach the page for this match. */
export function lineupWatch(kickoff: string, now: number) {
  const start = Date.parse(kickoff);
  return now >= start - BEFORE && now <= start + AFTER;
}

/** 10 minutes around a match, otherwise 3 hours, and never past the moment the next line-up window opens. */
export function clubRefreshSeconds(kickoffs: string[], now = Date.now()) {
  if (kickoffs.some(kickoff => lineupWatch(kickoff, now))) return MATCH_TIME_SECONDS;
  const untilWindow = kickoffs.map(kickoff => Math.floor((Date.parse(kickoff) - BEFORE - now) / 1000)).filter(seconds => seconds > 0);
  return Math.max(MATCH_TIME_SECONDS, Math.min(QUIET_SECONDS, ...untilWindow));
}
