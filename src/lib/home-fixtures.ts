import { managerPhoto } from "@/lib/manager-photo";
import type { FixtureBoard } from '@/components/football-atlas/fixtures/types';
import type { DavisProgramme, PlayerReturns, TennisBoard } from './tennis-matchday.mjs';

export type HomePerson = { name: string; image: string | null; returns?: PlayerReturns | null };
export type HomeHistory = { results: number[] | null; meetings: number | null };
export type HomeFixture = { id: string; start: string; competition: string; tour?: string; programme?: DavisProgramme; sides: HomePerson[]; history: HomeHistory; href: string | null; managers?: { sides: HomePerson[]; history: HomeHistory; href: string } };
export type HomeFeed = { checkedAt: string | null; expiresAt: string | null; fixtures: HomeFixture[] };
export type HomeFixturesData = { football: HomeFeed; tennis: HomeFeed };
export const londonDay = (time: string | number) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(time));
export function upcomingHomeFixtures(feed: HomeFeed, now: number, limit = 2) {
  const fresh = !!feed.checkedAt && !!feed.expiresAt && now < Date.parse(feed.expiresAt);
  return feed.fixtures.filter(f => f.programme ? f.programme.day >= londonDay(now) : fresh && Date.parse(f.start) > now)
    .sort((a, b) => Number(Boolean(b.programme)) - Number(Boolean(a.programme)) || Date.parse(a.start) - Date.parse(b.start) || (a.programme?.order ?? 0) - (b.programme?.order ?? 0) || a.id.localeCompare(b.id)).slice(0, limit);
}
const leagues: Record<string, string> = { 'premier-league': 'Premier League', 'serie-a': 'Serie A', 'la-liga': 'La Liga', bundesliga: 'Bundesliga', 'ligue-1': 'Ligue 1' };
export function footballHomeFeed(board: FixtureBoard): HomeFeed {
  return { checkedAt: board.checkedAt, expiresAt: board.expiresAt, fixtures: board.fixtures.map(f => {
    const href = `/football-atlas/fixtures?fixture=${encodeURIComponent(f.id)}`;
    const summary = (record: typeof f.clubs): HomeHistory => ({ results: record.results ?? null, meetings: record.meetings ?? null });
    return { id: f.id, start: f.kickoff, competition: leagues[f.league] ?? f.league, sides: [f.home, f.away].map(c => ({ name: c.name, image: c.crest })), history: summary(f.clubs), href: `${href}&history=clubs#${f.id}`, managers: { sides: [f.home, f.away].map(c => ({ name: c.manager?.name ?? 'Manager unconfirmed', image: managerPhoto(c.manager?.portrait, c.manager?.id) })), history: f.home.manager?.id && f.away.manager?.id ? summary(f.managers) : { results: null, meetings: null }, href: `${href}&history=managers#${f.id}` } };
  }) };
}
export function tennisHomeFeed(board: TennisBoard): HomeFeed {
  return { checkedAt: board.capturedAt, expiresAt: board.capturedAt ? new Date(Date.parse(board.capturedAt) + 86400000).toISOString() : null, fixtures: board.fixtures.map(f => ({ id: f.id, start: f.start, tour: f.tour, programme: f.programme, competition: `${f.event}${f.qualifying ? ' · Qualifying' : ''}`, sides: f.players.map(p => ({ name: p.name, image: p.portrait, ...(p.returns ? { returns: p.returns } : {}) })), history: { results: f.wins, meetings: f.meetings }, href: f.href })) };
}
