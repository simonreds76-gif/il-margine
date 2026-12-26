// The latest bookmaker margins, copied into the build so the page is plain HTML. A bad or older file changes nothing.
import fs from 'node:fs';
import path from 'node:path';

export const URL_ = 'https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/bookmaker-margins/football.json';
const number = value => typeof value === 'number' && Number.isFinite(value);

/** 26 Dec 2026: BetVictor reads 12.6% here against 5.5 to 10.1% in seven autumn captures. Out until its odds are confirmed. */
export const HELD_BACK = ['BetVictor'];
/** @param {any} data */
export const confirmed = data => data?.groups ? { ...data, groups: Object.fromEntries(Object.entries(data.groups).map(([name, group]) =>
  [name, { ...group, books: group?.books?.filter?.(row => !HELD_BACK.includes(row?.book)) }])) } : data;

/** @param {any} data */
export function validMargins(data) {
  return data?.schema === 1 && Number.isFinite(Date.parse(data.checkedAt)) && [data.first, data.last].every(day => /^\d{4}-\d\d-\d\d$/.test(day))
    && !!data.groups?.all && Object.values(data.groups).every(group => number(group.matches) && Array.isArray(group.books) && group.books.length >= 3
      && group.books.every((row, i, all) => typeof row.book === 'string' && number(row.margin) && row.margin >= 0 && row.margin < 25 && number(row.best) && row.best >= 0 && row.best <= 100
        && number(row.matches) && row.matches <= group.matches && (i === 0 || all[i - 1].margin <= row.margin)));
}
if (import.meta.main) {
  const file = path.resolve(import.meta.dirname, '../src/data/bookmaker-margins.json');
  const held = JSON.parse(fs.readFileSync(file, 'utf8'));
  try {
    const reply = await fetch(`${URL_}?at=${Date.now()}`, { signal: AbortSignal.timeout(10000) });
    const data = reply.ok ? confirmed(await reply.json()) : null;
    if (validMargins(data) && data.checkedAt > held.checkedAt) fs.writeFileSync(file, JSON.stringify(data) + '\n');
    console.log(`[bookmaker-margins] ${validMargins(data) ? `${data.groups.all.matches} matches, checked ${data.checkedAt}` : `kept ${held.checkedAt}`}`);
  } catch (error) { console.log(`[bookmaker-margins] kept ${held.checkedAt}: ${error.name}`); }
}
