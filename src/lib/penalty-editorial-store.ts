import "server-only";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { unstable_cache } from "next/cache";
import { getSupabaseAdmin, hasSupabaseAdminConfig } from "@/lib/supabase-server";
import type { PenaltyState, PenaltyEditorial, EditorialOverride, PenaltyReview } from "@/lib/penalty-editorial";
export const PENALTY_EDITORIAL_TAG = "penalty-editorial";
export async function readPenaltyEditorial(): Promise<PenaltyState> {
  const {data, error} = await getSupabaseAdmin().from("admin_penalty_state").select("revision,payload").eq("id", "editorial").abortSignal(AbortSignal.timeout(8000)).single();
  if (error || !data || !Number.isInteger(data.revision) || !data.payload?.tickets || !data.payload?.clubs || !Array.isArray(data.payload?.audit)) throw new Error("Private review storage is unavailable. No change was saved.");
  return data as PenaltyState;
}
export async function savePenaltyEditorial(revision: number, payload: PenaltyEditorial) {
  const {data, error} = await getSupabaseAdmin().from("admin_penalty_state").update({revision: revision + 1, payload, updated_at: new Date().toISOString()}).eq("id", "editorial").eq("revision", revision).select("revision").abortSignal(AbortSignal.timeout(8000)).maybeSingle();
  if (error) throw new Error("Save was not confirmed. Reload before retrying.");
  if (!data) throw new Error("CONFLICT: The review changed in another tab. Reload before saving.");
  return data.revision as number;
}
export async function readPenaltyOverrides(): Promise<Record<string, EditorialOverride>> {
  if (process.env.NODE_ENV === "development" && !process.env.VERCEL && !hasSupabaseAdminConfig()) {
    const preview = path.join(process.cwd(), "data", "football-research-preview", "published-penalty-reviews.json");
    try {
      return JSON.parse(await readFile(preview, "utf8")) as Record<string, EditorialOverride>;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
  }
  return (await readStoredEditorial()).clubs;
}
/** Review dates and public lines, from the same cached read as the saved orders. */
export async function readPenaltyReviews(): Promise<Record<string, PenaltyReview>> {
  return (await readStoredEditorial()).reviews;
}
// Shared server cache, invalidated only after an editorial save. Never fetch per visitor.
type StoredEditorial = {clubs: Record<string, EditorialOverride>; reviews: Record<string, PenaltyReview>};
const readStoredEditorial = unstable_cache(async (): Promise<StoredEditorial> => {
  if (!hasSupabaseAdminConfig()) {
    if (process.env.VERCEL) throw new Error("Hosted editorial storage is not configured");
    return {clubs: {}, reviews: {}};
  }
  const {data, error} = await getSupabaseAdmin().from("admin_penalty_state").select("clubs:payload->clubs,reviews:payload->reviews").eq("id", "editorial").abortSignal(AbortSignal.timeout(8000)).single();
  // Throw on outage so ISR retains the last successful page, rather than reverting saved orders.
  if (error || !data?.clubs || typeof data.clubs !== "object") throw new Error("Unable to load saved penalty orders");
  return {clubs: data.clubs, reviews: data.reviews ?? {}} as StoredEditorial;
}, ["penalty-editorial-orders-v2"], {revalidate: 43200, tags: [PENALTY_EDITORIAL_TAG]});
