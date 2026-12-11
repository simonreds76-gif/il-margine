import { readRecordPages } from "@/lib/read-record-pages";
import { getTipArtwork } from "@/lib/tip-artwork";
import { TIP_IDENTITY_ID_COLUMNS, tipIdentityColumnMissing } from "@/lib/tip-stored-identity";
import type { TipIdentityFields } from "@/lib/tip-identity-match";
import { fetchMonthlyPayload } from "@/lib/public-record";
import { NextResponse } from "next/server";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { createBoundedAsyncCache } from "@/lib/bounded-async-cache";
import { getDisplayBetCategory } from "@/lib/bet-category";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const CACHE_HEADER = "public, s-maxage=90, stale-while-revalidate=900";
// A shared 30-second response avoids repeating four database queries per
// visitor/focus event. No stale-while-revalidate for current pending records.
const LIVE_RECORD_CACHE_HEADER = "public, max-age=0, s-maxage=30, must-revalidate";
const TIMEOUT_MS = 8000;
const MARKET_RECENT_LIMIT = 500;

type PublicScope = "home" | "tennis" | "props" | "calculator" | "monthly";
type MonthlyScope = "combined" | "props" | "tennis";

const MARKET_BY_SCOPE: Record<"tennis" | "props", string> = {
  tennis: "tennis",
  props: "props",
};

function cachedJson(payload: unknown, cacheHeader = CACHE_HEADER) {
  const res = NextResponse.json({
    ...((payload && typeof payload === "object") ? payload : { data: payload }),
    cachedAt: new Date().toISOString(),
  });
  res.headers.set("Cache-Control", cacheHeader);
  return res;
}

function errorJson(message: string, status = 500) {
  const res = NextResponse.json({ error: message, cachedAt: new Date().toISOString() }, { status });
  res.headers.set("Cache-Control", "no-store");
  return res;
}

type ProgressionBetRow = TipIdentityFields & {
  odds: number | string | null;
  id: number;
  market: string | null;
  category: string | null;
  event: string | null;
  player: string | null;
  selection: string | null;
  status: string | null;
  stake: number | string | null;
  profit_loss: number | string | null;
  match_date: string | null;
  settled_at: string | null;
  posted_at: string | null;
};

function roundUnits(value: number): number {
  return Math.round((value + Number.EPSILON) * 10000) / 10000;
}

function buildProgressionRows(rows: ProgressionBetRow[]) {
  return rows
    .filter((row) => {
      const status = (row.status || "").toLowerCase();
      const profit = Number(row.profit_loss);
      return (status === "won" || status === "lost") && Number.isFinite(profit);
    })
    .sort((a, b) => {
      const aDate = a.match_date || a.settled_at || a.posted_at || "";
      const bDate = b.match_date || b.settled_at || b.posted_at || "";
      const dateCompare = aDate.localeCompare(bDate);
      if (dateCompare !== 0) return dateCompare;
      return (a.id || 0) - (b.id || 0);
    })
    .map((row) => ({
      id: row.id,
      date: row.match_date || row.settled_at || row.posted_at || null,
      category: getDisplayBetCategory({ market: row.market, category: row.category, event: row.event }),
      event: row.event || "Unknown event",
      player: row.player || "",
      selection: row.selection || "Selection",
      artwork: row.market === "props" ? getTipArtwork({
        id: row.id, market: "props", category: row.category || "", event: row.event || "",
        match_date: row.match_date,
        player_identity_id: row.player_identity_id,
        home_club_identity_id: row.home_club_identity_id,
        away_club_identity_id: row.away_club_identity_id,
        player: /^(over|under) \d/i.test(row.player || "") && !/^(over|under) \d/i.test(row.selection || "") ? row.selection : row.player,
      }) : undefined,
      odds: row.odds != null && Number(row.odds) > 1 ? Number(row.odds) : null,
      status: row.status || "settled",
      stake: roundUnits(Number(row.stake) || 0),
      profit_loss: roundUnits(Number(row.profit_loss) || 0),
    }));
}

async function withTimeout<T>(promise: PromiseLike<T>, label: string): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | null = null;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${label} timed out after ${TIMEOUT_MS}ms`)), TIMEOUT_MS);
  });

  try {
    return await Promise.race([promise, timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function fetchHomePayload() {
  const supabase = getSupabaseAdmin();
  const sevenDaysAgo = new Date();
  sevenDaysAgo.setDate(sevenDaysAgo.getDate() - 7);
  const cutoff = sevenDaysAgo.toISOString();

  const [statsResponse, recentResponse, pendingResponse, last7Response] = await withTimeout(
    Promise.all([
      supabase.from("market_stats").select("*"),
      supabase
        .from("bets")
        .select("*, bookmaker:bookmakers(*)")
        .in("status", ["won", "lost", "void"])
        .order("match_date", { ascending: false, nullsFirst: false })
        .order("settled_at", { ascending: false, nullsFirst: false })
        .order("posted_at", { ascending: false, nullsFirst: false })
        .order("id", { ascending: false })
        .limit(5),
      supabase
        .from("bets")
        .select("*, bookmaker:bookmakers(*)")
        .eq("status", "pending")
        .order("posted_at", { ascending: false })
        .limit(20),
      supabase
        .from("bets")
        .select("profit_loss")
        .in("status", ["won", "lost"])
        .not("settled_at", "is", null)
        .gte("settled_at", cutoff),
    ]),
    "public home record query",
  );

  const error = statsResponse.error || recentResponse.error || pendingResponse.error || last7Response.error;
  if (error) throw new Error(error.message);

  const last7Rows = last7Response.data ?? [];
  const last7Total = last7Rows.reduce((sum, row) => sum + (Number(row.profit_loss) || 0), 0);

  return {
    stats: statsResponse.data ?? [],
    recent: (recentResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick) })),
    pending: (pendingResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick) })),
    last7: {
      total: last7Total,
      count: last7Rows.length,
    },
  };
}

async function fetchMarketPayload(scope: "tennis" | "props") {
  const supabase = getSupabaseAdmin();
  const market = MARKET_BY_SCOPE[scope];
  let readIdentity = market === "props";

  const [pendingResponse, recentResponse, categoryStatsResponse, progressionResponse] = await withTimeout(
    Promise.all([
      supabase
        .from("bets")
        .select("*, bookmaker:bookmakers(*)")
        .eq("market", market)
        .eq("status", "pending")
        .order("posted_at", { ascending: false })
        .limit(50),
      supabase
        .from("bets")
        .select("*, bookmaker:bookmakers(*)")
        .eq("market", market)
        .in("status", ["won", "lost", "void"])
        .order("match_date", { ascending: false, nullsFirst: false })
        .order("settled_at", { ascending: false, nullsFirst: false })
        .order("posted_at", { ascending: false, nullsFirst: false })
        .order("id", { ascending: false })
        .limit(MARKET_RECENT_LIMIT),
      supabase.from("category_stats").select("*").eq("market", market),
      readRecordPages<ProgressionBetRow>(async (from, to) => {
        const columns = "id, market, category, event, player, selection, odds, status, stake, profit_loss, match_date, settled_at, posted_at";
        const read = (select: string) => supabase.from("bets").select(select)
          .eq("market", market).in("status", ["won", "lost"])
          .not("profit_loss", "is", null).order("id", { ascending: true }).range(from, to);
        let result = await read(readIdentity ? `${columns}, ${TIP_IDENTITY_ID_COLUMNS}` : columns);
        if (readIdentity && tipIdentityColumnMissing(result.error)) {
          readIdentity = false;
          result = await read(columns);
        }
        if (result.error) throw new Error("Could not read the complete settled record");
        return (result.data ?? []) as unknown as ProgressionBetRow[];
      }).then(data => ({ data, error: null })),
    ]),
    `public ${scope} record query`,
  );

  const error = pendingResponse.error || recentResponse.error || categoryStatsResponse.error || progressionResponse.error;
  if (error) throw new Error(error.message);

  return {
    pending: (pendingResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick) })),
    recent: (recentResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick) })),
    stats: categoryStatsResponse.data ?? [],
    progression: buildProgressionRows((progressionResponse.data ?? []) as ProgressionBetRow[]),
  };
}

async function fetchCalculatorPayload() {
  const supabase = getSupabaseAdmin();
  const response = await withTimeout(supabase.from("category_stats").select("*"), "public calculator stats query");
  if (response.error) throw new Error(response.error.message);
  return { stats: response.data ?? [] };
}

function parseScope(value: string | null): PublicScope {
  if (value === "home" || value === "tennis" || value === "props" || value === "calculator" || value === "monthly") {
    return value;
  }
  return "home";
}

function parseMonthlyScope(value: string | null): MonthlyScope {
  if (value === "combined" || value === "props" || value === "tennis") return value;
  return "combined";
}

// Canonical scope keys also coalesce simultaneous CDN misses/query variants.
// Seven valid keys maximum; failures are never cached.
const payloadCache = createBoundedAsyncCache<unknown>(7);

export async function GET(request: Request) {
  const url = new URL(request.url);
  const scope = parseScope(url.searchParams.get("scope"));

  try {
    if (scope === "home") return cachedJson(await payloadCache.get(scope, 15_000, fetchHomePayload), LIVE_RECORD_CACHE_HEADER);
    if (scope === "tennis" || scope === "props") {
      return cachedJson(await payloadCache.get(scope, 15_000, () => fetchMarketPayload(scope)), LIVE_RECORD_CACHE_HEADER);
    }
    if (scope === "calculator") return cachedJson(await payloadCache.get(scope, 30_000, fetchCalculatorPayload));
    const monthlyScope = parseMonthlyScope(url.searchParams.get("monthlyScope"));
    return cachedJson(await payloadCache.get(`monthly:${monthlyScope}`, 30_000, () => fetchMonthlyPayload(monthlyScope)));
  } catch (error) {
    const message = error instanceof Error ? error.message : "Unknown public record query error";
    return errorJson(message);
  }
}
