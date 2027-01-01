import "server-only";
import { getPropFixtureCrests, getTipArtwork } from "@/lib/tip-artwork";
import { tipPlayers } from "@/lib/atlas-player-names.mjs";
import { TIP_IDENTITY_ID_COLUMNS, tipIdentityColumnMissing } from "@/lib/tip-stored-identity";
import type { TipIdentityFields } from "@/lib/tip-identity-match";
import type { ListedBet } from "@/lib/listed-record.mjs";
import type { MarketStats } from "@/lib/supabase";
import { buildMonthlyRows, type MonthlyBetRow } from "@/lib/monthly-record";
import { readRecordPages } from "@/lib/read-record-pages";

import { getDisplayBetCategory } from "@/lib/bet-category";
import { getSupabaseAdmin, hasSupabaseAdminConfig } from "@/lib/supabase-server";

const TIMEOUT_MS = 8000;
const MARKET_RECENT_LIMIT = 500;
// Every open tip must show: a busy Saturday has more than 50.
const MARKET_OPEN_LIMIT = 500;

type MonthlyScope = "combined" | "props" | "tennis";

const MARKET_BY_SCOPE: Record<"tennis" | "props", string> = {
  tennis: "tennis",
  props: "props",
};

const MONTHLY_SETTING_BY_SCOPE: Record<MonthlyScope, string> = {
  combined: "monthly_breakdown_combined_public",
  props: "monthly_breakdown_props_public",
  tennis: "monthly_breakdown_tennis_public",
};

function emptyHomePayload() {
  return { stats: [], recent: [], pending: [], last7: null };
}

function emptyMarketPayload() {
  return { pending: [], recent: [], stats: [], progression: [] };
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

/** Every settled bet, football and tennis, with only what the record page needs. */
export async function fetchListedBets(): Promise<ListedBet[] | null> {
  if (!hasSupabaseAdminConfig()) return null;
  type Row = { id: number; market: string; category: string | null; event: string | null; odds: number | string | null; status: string; stake: number | string | null; profit_loss: number | string | null; match_date: string | null; settled_at: string | null; posted_at: string | null };
  // A failed read throws, so the last good page stays up.
  const rows = await readRecordPages<Row>(async (from, to) => {
    const response = await withTimeout(getSupabaseAdmin().from("bets")
      .select("id, market, category, event, odds, status, stake, profit_loss, match_date, settled_at, posted_at")
      .in("market", ["props", "tennis"]).in("status", ["won", "lost"]).not("profit_loss", "is", null)
      .order("id", { ascending: true }).range(from, to), "Listed bets");
    if (response.error) throw new Error("Failed to load the listed bets");
    return (response.data ?? []) as Row[];
  });
  if (!rows.length) throw new Error("The listed record is empty");
  return rows.map(row => ({
    id: row.id, market: row.market, status: row.status, match: row.event ?? "",
    date: (row.match_date || row.settled_at || row.posted_at || "").slice(0, 10) || null,
    category: getDisplayBetCategory({ market: row.market, category: row.category, event: row.event }),
    odds: Number(row.odds) > 1 ? Number(row.odds) : null, stake: Number(row.stake) || 0, profit: Number(row.profit_loss),
  }));
}

export async function fetchRecordMarketStats(): Promise<MarketStats[] | null> {
  if (!hasSupabaseAdminConfig()) return null;
  const response = await withTimeout(getSupabaseAdmin().from("market_stats").select("*"), "Record totals");
  // Throw on refresh failure so ISR retains the last successful HTML.
  if (response.error) throw new Error("Failed to load record totals");
  if (!Array.isArray(response.data) || response.data.length === 0) throw new Error("Record totals are empty");
  return response.data as MarketStats[];
}

export async function fetchHomePayload() {
  if (!hasSupabaseAdminConfig()) return emptyHomePayload();

  const supabase = getSupabaseAdmin();
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date());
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
        // Order before limiting: tomorrow's newly posted tips must not hide today's.
        // Older unsettled picks remain in the full record, not the upcoming preview.
        .or(`match_date.gte.${today},match_date.is.null`)
        .order("match_date", { ascending: true, nullsFirst: false })
        .order("posted_at", { ascending: false })
        .order("id", { ascending: false })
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

export async function fetchMarketPayload(scope: "tennis" | "props") {
  if (!hasSupabaseAdminConfig()) return emptyMarketPayload();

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
        .limit(MARKET_OPEN_LIMIT),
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
    pending: (pendingResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick), tennisPlayers: tipPlayers(pick), fixtureCrests: getPropFixtureCrests(pick) })),
    recent: (recentResponse.data ?? []).map((pick) => ({ ...pick, artwork: getTipArtwork(pick), fixtureCrests: getPropFixtureCrests(pick) })),
    stats: categoryStatsResponse.data ?? [],
    progression: buildProgressionRows((progressionResponse.data ?? []) as ProgressionBetRow[]),
  };
}

export type WorldCupRecordSummary = {
  totalBets: number;
  wins: number;
  losses: number;
  pending: number;
  totalProfit: number;
  totalStake: number;
  roi: number;
  avgOdds: number;
  isFinal: boolean;
};

export async function fetchWorldCupRecordSummary(): Promise<WorldCupRecordSummary | null> {
  if (!hasSupabaseAdminConfig()) return null;

  const supabase = getSupabaseAdmin();
  const [statsResponse, pendingResponse] = await withTimeout(
    Promise.all([
      supabase.from("category_stats").select("*").eq("market", "props"),
      supabase
        .from("bets")
        .select("market, category, event")
        .eq("market", "props")
        .eq("status", "pending")
        .limit(500),
    ]),
    "World Cup public record query",
  );
  const error = statsResponse.error || pendingResponse.error;
  if (error) throw new Error(error.message);

  const rows = (statsResponse.data ?? []).filter(
    (row) => getDisplayBetCategory({ market: row.market, category: row.category, event: null }) === "worldcup",
  );
  if (rows.length === 0) return null;

  const totalBets = rows.reduce((sum, row) => sum + (Number(row.total_bets) || 0), 0);
  const wins = rows.reduce((sum, row) => sum + (Number(row.wins) || 0), 0);
  const losses = rows.reduce((sum, row) => sum + (Number(row.losses) || 0), 0);
  // category_stats can retain a stale pending count; the bets ledger is authoritative.
  const pending = (pendingResponse.data ?? []).filter(
    (row) => getDisplayBetCategory({ market: row.market, category: row.category, event: row.event }) === "worldcup",
  ).length;
  const totalProfit = roundUnits(rows.reduce((sum, row) => sum + (Number(row.total_profit) || 0), 0));
  const totalStake = roundUnits(rows.reduce((sum, row) => sum + (Number(row.total_stake) || 0), 0));
  const oddsWeight = rows.reduce(
    (sum, row) => sum + (Number(row.avg_odds) || 0) * (Number(row.total_bets) || 0),
    0,
  );

  return {
    totalBets,
    wins,
    losses,
    pending,
    totalProfit,
    totalStake,
    roi: totalStake > 0 ? roundUnits((totalProfit / totalStake) * 100) : 0,
    avgOdds: totalBets > 0 ? roundUnits(oddsWeight / totalBets) : 0,
    isFinal: totalBets > 0 && pending === 0,
  };
}

export async function fetchCalculatorPayload() {
  if (!hasSupabaseAdminConfig()) return { stats: [] };

  const supabase = getSupabaseAdmin();
  const response = await withTimeout(supabase.from("category_stats").select("*"), "public calculator stats query");
  if (response.error) throw new Error(response.error.message);
  return { stats: response.data ?? [] };
}

export async function fetchMonthlyPayload(monthlyScope: MonthlyScope) {
  const supabase = getSupabaseAdmin();
  const settingKey = MONTHLY_SETTING_BY_SCOPE[monthlyScope];

  const settingResponse = await withTimeout(
    supabase.from("site_settings").select("value").eq("key", settingKey).single(),
    `monthly ${monthlyScope} setting query`,
  );
  if (settingResponse.error) throw new Error(settingResponse.error.message);

  const show = settingResponse.data?.value === true;
  if (!show) return { show: false, rows: [] };

  const rows = await readRecordPages<MonthlyBetRow>(async (from, to) => {
    let rowsQuery = supabase
      .from("bets")
      .select("match_date, settled_at, status, stake, profit_loss")
      .in("status", ["won", "lost"])
      .not("profit_loss", "is", null)
      .order("id", { ascending: true })
      .range(from, to);

    if (monthlyScope === "props" || monthlyScope === "tennis") {
      rowsQuery = rowsQuery.eq("market", MARKET_BY_SCOPE[monthlyScope]);
    }

    const rowsResponse = await withTimeout(rowsQuery, `monthly ${monthlyScope} raw bets query`);
    if (rowsResponse.error) throw new Error(rowsResponse.error.message);
    return (rowsResponse.data ?? []) as MonthlyBetRow[];
  });

  return {
    show: true,
    rows: buildMonthlyRows(rows),
  };
}
