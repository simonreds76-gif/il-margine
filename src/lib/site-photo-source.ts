// Cached tip and fixture payloads may predate the current artwork policy.
const site = "https://ilmargine.bet";
const photoOrigins = new Set([
  "https://a.espncdn.com", "https://images.wimbledon.com", "https://www.atptour.com",
  "https://thumb.wikimedia.org", "https://upload.wikimedia.org", "https://flagcdn.com",
  "https://dutchopentournament.nl",
]);

export function sitePhotoSource(value?: string | null): string | null {
  if (!value || value.includes("\\") || /\s/.test(value)) return null;
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  if (!value.startsWith("https://")) return null;
  try {
    const url = new URL(value);
    if (url.username || url.password) return null;
    if (url.origin === site) return url.pathname.startsWith("//") ? null : url.pathname + url.search;
    if (url.origin === "https://dutchopentournament.nl" && (url.pathname !== "/wp-content/uploads/2023/07/Alec-Deckers-AD-15-juli-2023-Orange-Pictures.jpg" || url.search || url.hash)) return null;
    return photoOrigins.has(url.origin) ? value : null;
  } catch {
    return null;
  }
}
