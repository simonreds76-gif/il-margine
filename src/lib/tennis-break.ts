/** The gap between ATP seasons. Outside it, an empty tennis list means something else. */
export const TENNIS_BREAK = {
  title: 'The ATP season is on its winter break',
  text: 'Matches return in early January. Player records are still available in Return Atlas.',
} as const;

/** 1 December to 1 January, UK date. */
export function inTennisBreak(now: number | null | undefined): boolean {
  if (!now) return false;
  const [month, day] = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', month: '2-digit', day: '2-digit' })
    .formatToParts(new Date(now)).filter(p => p.type === 'month' || p.type === 'day')
    .sort((a, b) => b.type.localeCompare(a.type)).map(p => Number(p.value));
  return month === 12 || (month === 1 && day === 1);
}
