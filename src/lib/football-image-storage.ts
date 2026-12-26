import { randomBytes } from "node:crypto";

const table = "/rest/v1/football_image_takedowns";
const thumbnails = "football-identity-thumbnails";

export async function imageStorage(
  path: string,
  init: RequestInit = {},
  allowNotModified = false,
) {
  const base = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key || !base || !base.startsWith("https://")) throw Error("Storage unavailable");
  const headers = new Headers(init.headers);
  headers.set("apikey", key);
  headers.set("Authorization", "Bearer " + key);
  headers.set("Content-Type", "application/json");
  const response = await fetch(new URL(path, base), {
    ...init,
    headers,
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(4000),
  });
  if (!response.ok && !(allowNotModified && response.status === 304))
    throw Error("Storage unavailable");
  return response;
}

export async function hasImageTakedown(id: string) {
  const response = await imageStorage(table + "?select=id&id=eq." + encodeURIComponent(id));
  const rows = await response.json();
  if (!Array.isArray(rows) || rows.length > 1 || rows.some((row) => row?.id !== id))
    throw Error("Invalid image takedown state");
  return rows.length === 1;
}

export async function blockFootballImage(id: string) {
  await imageStorage(table + "?on_conflict=id", {
    method: "POST",
    headers: { Prefer: "resolution=ignore-duplicates,return=minimal" },
    body: JSON.stringify({ id, version: randomBytes(6).toString("hex") }),
  });
}

export async function removeFootballThumbnails(id: string) {
  const valid = new RegExp("^" + id + "-[a-f0-9]{12}-(64|96|128|256)\\.webp$");
  const names = new Set<string>();
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const response = await imageStorage("/storage/v1/object/list/" + thumbnails, {
      method: "POST",
      body: JSON.stringify({
        prefix: "", search: id + "-", limit, offset,
        sortBy: { column: "name", order: "asc" },
      }),
    });
    const rows = await response.json();
    if (!Array.isArray(rows) || rows.length > limit) throw Error("Invalid thumbnail inventory");
    for (const row of rows) {
      if (typeof row?.name !== "string") throw Error("Invalid thumbnail inventory");
      if (valid.test(row.name)) names.add(row.name);
    }
    if (rows.length < limit) break;
  }
  const paths = [...names];
  for (let offset = 0; offset < paths.length; offset += 100) {
    await imageStorage("/storage/v1/object/" + thumbnails, {
      method: "DELETE",
      body: JSON.stringify({ prefixes: paths.slice(offset, offset + 100) }),
    });
  }
}
