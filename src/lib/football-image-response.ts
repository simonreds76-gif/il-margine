import sharp from "sharp";
import { clubInitials } from "./identity-image-params";
import { footballImageTag } from "./football-image-takedown";
import { imageFor, type ImageQuery, type ImageMeta } from "./identity-images";
export type FetchResult =
  { state: "ready"; bytes: Uint8Array } | { state: "missing" | "temporary" };
export type Source = { bytes: Uint8Array } | { retryAt: number };
const maxBytes = 2 * 1024 * 1024;

export async function fetchRaster(
  cfg: { origin: string; kind: ImageQuery["kind"]; native: number },
  fetcher: typeof fetch = fetch,
): Promise<FetchResult> {
  try {
    const base = new URL(cfg.origin);
    if (
      base.protocol !== "https:" ||
      base.username ||
      base.password ||
      base.search ||
      base.hash ||
      !Number.isSafeInteger(cfg.native) ||
      cfg.native <= 0
    )
      return { state: "temporary" };
    base.pathname =
      base.pathname.replace(/\/?$/, "/") +
      (cfg.kind === "club" ? "team" : cfg.kind) +
      "/" +
      cfg.native +
      "/";
    if (cfg.kind === "player") base.searchParams.set("sor", "true");
    const response = await fetcher(base, {
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(4000),
    });
    if (
      response.status === 200 &&
      response.headers.get("x-image-missing") === "1"
    ) {
      await response.body?.cancel();
      return { state: "missing" };
    }
    const mime = response.headers
      .get("content-type")
      ?.split(";")[0]
      .trim()
      .toLowerCase();
    const format =
      mime === "image/png"
        ? "png"
        : mime === "image/jpeg"
          ? "jpeg"
          : mime === "image/webp"
            ? "webp"
            : null;
    if (
      response.status !== 200 ||
      !format ||
      !response.body ||
      Number(response.headers.get("content-length")) > maxBytes
    ) {
      await response.body?.cancel();
      return { state: "temporary" };
    }
    const reader = response.body.getReader(),
      chunks: Uint8Array[] = [];
    let length = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      length += value.byteLength;
      if (length > maxBytes) {
        await reader.cancel();
        return { state: "temporary" };
      }
      chunks.push(value);
    }
    const input = sharp(Buffer.concat(chunks), {
      limitInputPixels: 16_777_216,
      failOn: "error",
    });
    if ((await input.metadata()).format !== format)
      return { state: "temporary" };
    const edge = cfg.kind === "player" ? 256 : 128;
    const bytes = await input
      .rotate()
      .resize(edge, edge, {
        fit: "contain",
        background: { r: 0, g: 0, b: 0, alpha: 0 },
      })
      .webp({ quality: 80 })
      .toBuffer();
    return { state: "ready", bytes };
  } catch {
    return { state: "temporary" };
  }
}

type Services = {
  meta: (q: ImageQuery) => ImageMeta | null | undefined;
  native: (id: string) => Promise<number | null | undefined>;
  blocked?: (id: string) => Promise<boolean>;
  source: (q: ImageQuery, native: number, version: string) => Promise<Source>;
  saved: (q: ImageQuery, version: string) => Promise<Uint8Array>;
  resize: (bytes: Uint8Array, size: number) => Promise<Uint8Array>;
  now: () => number;
};
export const playerShape =
  '<path data-shirt="true" d="M20 9l7-3q5 8 10 0l7 3 15 10-8 12-7-4v30H20V27l-7 4-8-12Z"/>';
export const shieldShape =
  '<path d="M32 4 55 12v18c0 14-10 24-23 31C19 54 9 44 9 30V12z"/>';
function placeholder(q: ImageQuery, ttl: number, label = "") {
  const initials = q.kind === "club" ? clubInitials(label) : "";
  const letters = initials
    ? '<text x="32" y="38" text-anchor="middle" font-family="sans-serif" font-size="17" fill="white">' +
      initials +
      "</text>"
    : "";
  const svg =
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="#9097a1">' +
    (q.kind === "player" ? playerShape : shieldShape + letters) +
    "</svg>";
  return new Response(svg, {
    headers: {
      "content-type": "image/svg+xml",
      "cache-control": "public, max-age=" + Math.min(ttl, 3600),
      "cdn-cache-control": "public, max-age=" + ttl,
      "x-content-type-options": "nosniff",
    },
  });
}
export const notFound = () =>
  new Response(null, { status: 404, headers: { "cache-control": "no-store" } });
export async function imageResponse(
  q: ImageQuery,
  v: string | null,
  svc: Services,
): Promise<Response> {
  try {
    const meta = svc.meta(q);
    if (meta === undefined) return placeholder(q, 0);
    if (meta === null) return notFound();
    if (meta.blocked || (await svc.blocked?.(q.id))) return placeholder(q, 0, meta.label);
    const native = await svc.native(q.id);
    if (native === undefined) return notFound();
    if (native === null) return placeholder(q, 0, meta.label);
    if (
      imageFor(q, meta).placeholder ||
      v !== (meta.saved ? meta.version : "1")
    )
      return notFound();
    let bytes: Uint8Array;
    if (meta.saved) {
      bytes = await svc.saved(q, v!);
    } else {
      const result = await svc.source(q, native, v!);
      if ("retryAt" in result)
        return placeholder(
          q,
          Math.max(0, Math.floor((result.retryAt - svc.now()) / 1000)),
          meta.label,
        );
      bytes = await svc.resize(result.bytes, q.size);
    }
    if (await svc.blocked?.(q.id)) return placeholder(q, 0, meta.label);
    return new Response(new Uint8Array(bytes), {
      headers: {
        "content-type": "image/webp",
        "cache-control": "public, max-age=86400",
        "cdn-cache-control": "public, max-age=31536000",
        "vercel-cache-tag": footballImageTag(q.id),
        "x-content-type-options": "nosniff",
      },
    });
  } catch {
    return placeholder(q, 0);
  }
}
