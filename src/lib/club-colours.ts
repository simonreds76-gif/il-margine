import colours from '@/data/club-colours.json';

const pale = '#e9eef1', sky = '#6fa8dc';
const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const apart = (a: string, b: string) => Math.hypot(...rgb(a).map((v, i) => v - rgb(b)[i]));
/** Dark club colours (navy, claret) are brightened, then lifted, until a thin bar of them can be seen on the dark page. */
function visible(hex: string) {
  const bright = (c: number[]) => c.reduce((sum, v, i) => sum + v * [.3, .59, .11][i], 0), want = 82;
  let c = rgb(hex);
  const scale = Math.max(1, Math.min(1.3, want / Math.max(1, bright(c)), 240 / Math.max(1, ...c)));
  c = c.map(v => v * scale);
  const lift = Math.max(0, (want - bright(c)) / (255 - bright(c)));
  return '#' + c.map(v => Math.round(v + (255 - v) * lift).toString(16).padStart(2, '0')).join('');
}
/** One colour a side, never two that look the same: the away club changes shirt, as on the pitch. */
export function matchColours(home: string, away: string, book: Record<string, string[]> = colours): [string, string] {
  const a = visible(book[home]?.[0] ?? '#8ce5bd');
  const options = [...(book[away] ?? [sky]), pale, sky].map(visible);
  return [a, options.find(b => apart(a, b) > 110) ?? sky];
}
