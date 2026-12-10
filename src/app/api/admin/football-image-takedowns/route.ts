import { dangerouslyDeleteByTag } from "@vercel/functions";
import { isAdminSession } from "@/lib/admin-auth";
import { isAdminSameOrigin } from "@/lib/admin-same-origin";
import { blockFootballImage, removeFootballThumbnails } from "@/lib/football-image-storage";
import { takeDownImage } from "@/lib/football-image-takedown";
import { imageKindForId } from "@/lib/identity-image-params";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const json = (body: object, status: number) =>
  Response.json(body, { status, headers: { "Cache-Control": "private, no-store" } });

export async function POST(request: Request) {
  if (!await isAdminSession()) return json({ error: "Sign in to Admin." }, 401);
  if (!isAdminSameOrigin(request)) return json({ error: "Same-origin Admin request required." }, 403);
  if (process.env.VERCEL_ENV !== "production")
    return json({ error: "Image takedowns are available in production Admin." }, 503);
  let id: unknown;
  try {
    const body = await request.text();
    if (body.length > 256) return json({ error: "Request too large." }, 413);
    id = JSON.parse(body)?.id;
  } catch {
    return json({ error: "Invalid request." }, 400);
  }
  if (typeof id !== "string" || !imageKindForId(id))
    return json({ error: "Enter a canonical football image ID." }, 400);
  try {
    const result = await takeDownImage(id, {
      block: blockFootballImage,
      purge: dangerouslyDeleteByTag,
      remove: removeFootballThumbnails,
    });
    return json(result, result.purged && result.removed ? 200 : 202);
  } catch {
    return json({ error: "Image block could not be verified. Retry the same ID." }, 503);
  }
}
