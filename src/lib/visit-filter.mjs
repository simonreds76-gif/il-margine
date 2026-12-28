const PAGE = "/penalty-takers/world-cup-2026/morocco";
/** @param {string | undefined} value */
const path = value => { try { return new URL(value ?? "").pathname.replace(/\/$/, ""); } catch { return ""; } };

/**
 * One bot has opened the Morocco page every ten minutes since 22 December 2026, through rented proxies and always
 * straight in. True only for that pattern: landed on the page itself, with no site before it.
 * @param {{url:string,landing:string|undefined,referrer:string|undefined}} visit
 */
export function isMoroccoBot({ url, landing, referrer }) {
  return path(url) === PAGE && path(landing) === PAGE && referrer === "";
}
