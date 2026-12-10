import { unstable_cache } from "next/cache";
import sharp from "sharp";
import { imageParams, type ImageQuery } from "@/lib/identity-images";
import { publicImageMeta } from "@/lib/football-identity-artwork";
import {
  fetchRaster,
  imageResponse,
  notFound,
} from "@/lib/football-image-response";
import { sharedSource, type Backend } from "@/lib/football-image-retry";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const prefix = "statshub-daily-private/football-evidence-v1/";
async function storage(
  path: string,
  init: RequestInit = {},
  allowNotModified = false,
) {
  const base = process.env.NEXT_PUBLIC_SUPABASE_URL,
    key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key || !base || !base.startsWith("https://"))
    throw Error("Storage unavailable");
  const headers = new Headers(init.headers);
  headers.set("apikey", key);
  headers.set("Authorization", "Bearer " + key);
  headers.set("Content-Type", "application/json");
  const r = await fetch(new URL(path, base), {
    ...init,
    headers,
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(4000),
  });
  if (!r.ok && !(allowNotModified && r.status === 304))
    throw Error("Storage unavailable");
  return r;
}
const privateDoc = (path: string) =>
  storage("/storage/v1/object/authenticated/" + prefix + path).then((r) =>
    r.json(),
  );
const rpc = (name: string, body: object) =>
  storage("/rest/v1/rpc/football_image_" + name, {
    method: "POST",
    body: JSON.stringify(body),
  }).then((r) => r.json());
const backend: Backend = {
  begin: (key) => rpc("begin", { p_key: key }),
  finish: (key, lease, state) =>
    rpc("finish", { p_key: key, p_lease: lease, p_state: state }),
  cached: (key, fill) =>
    unstable_cache(fill, ["football-image-webp-v1", key], {
      revalidate: 31536000,
      tags: ["football-image-" + key.split("/")[0]],
    })(),
};
// Share a concurrent index read; subsequent requests see the latest committed takedowns.
type ImageIndex = { version: number; ids: Record<string, number | null> };
let last: { etag: string; index: ImageIndex } | undefined;
let pending: Promise<ImageIndex> | undefined;
async function readIndex(): Promise<ImageIndex> {
  const headers: Record<string, string> = last
    ? { "If-None-Match": last.etag }
    : {};
  const r = await storage(
    "/storage/v1/object/authenticated/" + prefix + "identity/image-ids.json",
    { headers },
    true,
  );
  if (r.status === 304 && last) return last.index;
  const index = await r.json();
  if (
    index.version !== 1 ||
    typeof index.ids !== "object" ||
    !index.ids ||
    Array.isArray(index.ids)
  )
    throw Error("Invalid index");
  const etag = r.headers.get("etag");
  last = etag ? { etag, index } : undefined;
  return index;
}
async function native(id: string) {
  pending ??= readIndex().finally(() => {
    pending = undefined;
  });
  const index = await pending!;
  const n = Object.hasOwn(index.ids, id) ? index.ids[id] : undefined;
  return n === null ||
    (typeof n === "number" && Number.isSafeInteger(n) && n > 0)
    ? n
    : undefined;
}
async function source(q: ImageQuery, n: number, version: string) {
  return sharedSource(q.id + "/" + version, backend, async () => {
    const config = process.env.FOOTBALL_IMAGE_ORIGIN;
    const base =
      config ||
      (await privateDoc("published-team-xg-v1/connection.json")).origin.replace(
        /\/$/,
        "",
      ) + "/img/";
    return fetchRaster({ origin: base, native: n, kind: q.kind });
  });
}
export async function GET(
  req: Request,
  { params }: { params: Promise<{ kind: string; id: string; size: string }> },
) {
  const { kind, id, size } = await params,
    q = imageParams(kind, id, size);
  if (!q) return notFound();
  return imageResponse(q, new URL(req.url).searchParams.get("v"), {
    meta: publicImageMeta,
    native,
    source,
    now: Date.now,
    saved: async (q, v) => {
      const r = await storage(
        "/storage/v1/object/authenticated/football-identity-thumbnails/" +
          q.id +
          "-" +
          v +
          "-" +
          q.size +
          ".webp",
      );
      const bytes = Buffer.from(await r.arrayBuffer());
      if (
        bytes.length > 2097152 ||
        (await sharp(bytes).metadata()).format !== "webp"
      )
        throw Error("Invalid thumbnail");
      return bytes;
    },
    resize: (bytes, size) =>
      sharp(bytes).resize(size, size).webp({ quality: 80 }).toBuffer(),
  });
}
