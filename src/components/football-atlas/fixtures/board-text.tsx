import FixturePhoto from '@/components/FixturePhoto';
import ResearchIcon from '@/components/ResearchIcon';

/* Words, dates and small icons shared by the fixture list and an opened match. All times are UK time. */
export const leagues: Record<string, string> = { 'premier-league': 'Premier League', 'serie-a': 'Serie A', 'la-liga': 'La Liga', bundesliga: 'Bundesliga', 'ligue-1': 'Ligue 1', championship: 'Championship' };
export const leagueLogo = (key: string) => `/league-logos/${key === 'premier-league' ? 'epl' : key}.png`;
export const number = (n: number, digits = 1) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(digits)}`;
const dayFormatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit' });
export const dayKey = (value: string | number) => dayFormatter.format(new Date(value));
const noon = (value: string) => new Date(value.length === 10 ? `${value}T12:00:00Z` : value);
const dateFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', day: 'numeric', month: 'short' });
export const dateText = (value: string) => dateFormatter.format(noon(value));
const longFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', weekday: 'short', day: 'numeric', month: 'short' });
export const longDate = (value: string) => longFormatter.format(noon(value));
const timeFormatter = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit' });
export const timeText = (value: string) => timeFormatter.format(new Date(value));
export const offsetDay = (value: string, days: number) => new Date(Date.parse(`${value}T12:00:00Z`) + days * 86400000).toISOString().slice(0, 10);
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

const paths = {
  arrow: 'M4 12h16m-6-6 6 6-6 6', search: 'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14m5 12 6 6', clock: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20m0 4v6l4 2', chevron: 'm6 9 6 6 6-6', filter: 'M4 7h16M7 12h10M10 17h4',
  odds: 'M20 13 13 20a2 2 0 0 1-3 0l-7-7V4h9l8 7a1.5 1.5 0 0 1 0 2ZM7.5 8.5h.01', meetings: 'M7 7h13m-4-4 4 4-4 4M17 17H4m4-4-4 4 4 4', season: 'M4 20V10m5.3 10V4m5.4 16v-7M20 20V7',
  players: 'M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9ZM4 21c.6-4 4-6 8-6s7.4 2 8 6',
};
export function Icon({ name }: { name: keyof typeof paths | 'calendar' | 'manager' | 'club' }) {
  if (name === 'manager' || name === 'club' || name === 'calendar') return <ResearchIcon name={name === 'manager' ? 'managers' : name === 'club' ? 'football' : 'matchday'} width={18} height={18} />;
  return <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}
export function Crest({ src }: { src: string | null }) {
  return <FixturePhoto src={src} className="fm-crest" size={48} fallback={<Icon name="club" />} />;
}
export function Face({ src }: { src: string | null }) {
  return <FixturePhoto src={src} className="fm-face" size={56} fallback={<Icon name="players" />} />;
}
