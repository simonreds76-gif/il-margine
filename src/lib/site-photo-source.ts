// Cached tip and fixture payloads may predate the current artwork policy.
const site = "https://ilmargine.bet";
const photoOrigins = new Set([
  "https://a.espncdn.com", "https://images.wimbledon.com", "https://www.atptour.com",
  "https://thumb.wikimedia.org", "https://upload.wikimedia.org", "https://flagcdn.com",
]);

export function sitePhotoSource(value?: string | null): string | null {
  if (!value || value.includes("\\") || /\s/.test(value)) return null;
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  if (!value.startsWith("https://")) return null;
  try {
    const url = new URL(value);
    if (url.username || url.password) return null;
    if (url.origin === site) return url.pathname.startsWith("//") ? null : url.pathname + url.search;
    return photoOrigins.has(url.origin) ? value : null;
  } catch {
    return null;
  }
}
