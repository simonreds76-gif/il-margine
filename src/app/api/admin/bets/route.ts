import { pickSuggestions } from "@/lib/admin-pick-suggestions";
import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { createHmac } from "crypto";
import { revalidatePath, revalidateTag } from "next/cache";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { postPlayerPropTipToTelegram } from "@/lib/player-props-telegram";
import { slugifyTip } from "@/lib/slugify";
import { tipPreviewPath } from "@/lib/tip-seo";
import { correctFootballClubNames } from "@/lib/football-club-names";
import {
  emptyTipIdentity, resolveTipIdentityForWrite, stripTipIdentityFields, tipIdentityColumnMissing,
  TIP_IDENTITY_INPUT_COLUMNS,
} from "@/lib/tip-stored-identity";
import { classifyTipIdentity, type TipIdentityInput } from "@/lib/tip-identity-match";
import { imageFor, siteIdentities } from "@/lib/identity-images";

const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD;
const COOKIE_NAME = "admin_session";
const SHARED_PUBLIC_BET_PATHS = ["/", "/track-record", "/calculator/returns"] as const;

type RevalidationBet = {
  id: number;
  market?: string | null;
  event?: string | null;
  match_date?: string | null;
};

const REVALIDATION_BET_COLUMNS = "id, market, event, match_date";
const POSTED_BET_COLUMNS = "id, market, category, event, player, selection, odds, stake, match_date, notes, bookmaker:bookmakers(name, short_name)";

function revalidatePublicBetSurfaces(
  bets: Array<RevalidationBet | null | undefined>,
  refreshShareImages = true,
) {
  for (const id of new Set(bets.map((bet) => bet?.id).filter(Boolean))) {
    // Expire immediately after a successful write: the next portrait request
    // must resolve the corrected club/player, not serve a stale lookup first.
    revalidateTag(`tip-portrait:${id}`, { expire: 0 });
    revalidatePath(`/api/tip-portrait/${id}`);
  }
  for (const path of SHARED_PUBLIC_BET_PATHS) {
    revalidatePath(path);
  }

  const markets = new Set(bets.map((bet) => bet?.market).filter(Boolean));
  if (markets.size === 0 || markets.has("props")) revalidatePath("/player-props");
  if (markets.size === 0 || markets.has("tennis")) revalidatePath("/tennis-tips");

  // Invalidate only the changed fixtures. Invalidating a route pattern here
  // causes every crawled tip page to regenerate and consume ISR writes.
  const tipPaths = new Set<string>();
  for (const bet of bets) {
    if (!bet?.id || !bet.event) continue;
    tipPaths.add(`/tips/${slugifyTip(bet.event, bet.id)}`);
    if (refreshShareImages) tipPaths.add(`/tips/${slugifyTip(bet.event, bet.id)}/opengraph-image`);
    const previewPath = tipPreviewPath(bet);
    tipPaths.add(previewPath);
    if (refreshShareImages) tipPaths.add(`${previewPath}/opengraph-image`);
  }
  for (const path of tipPaths) {
    revalidatePath(path);
  }
}

function getSignedToken(): string {
  if (!ADMIN_PASSWORD) return "";
  return createHmac("sha256", ADMIN_PASSWORD).update("admin_session").digest("base64url");
}

async function isAdmin(): Promise<boolean> {
  if (!ADMIN_PASSWORD) return false;
  const cookieStore = await cookies();
  const token = cookieStore.get(COOKIE_NAME)?.value;
  return token === getSignedToken();
}

// Read-only. Posting resolves the fields again and never trusts a preview response.
export async function GET(req: Request) {
  const reply = (value: unknown, status = 200) =>
    NextResponse.json(value, { status, headers: { "Cache-Control": "private, no-store" } });
  if (!(await isAdmin())) return reply({ error: "Unauthorized" }, 401);
  const params = new URL(req.url).searchParams;
  const footballSide = ["atg", "betbuilders"].includes(params.get("market") ?? "") &&
    ["home", "away"].includes(params.get("suggest") ?? "");
  if (params.get("market") !== "props" && !footballSide) return reply({ outcome: "skipped" });
  try {
    const map = siteIdentities();
    if (!map) return reply({ outcome: "unavailable" });
    if (params.has("suggest")) return reply({ suggestions: pickSuggestions(map, params) });
    const match = classifyTipIdentity(map, {
      market: "props", category: params.get("category"), match_date: params.get("match_date"),
      event: correctFootballClubNames(params.get("event") ?? ""), player: params.get("player"),
    });
    if (match.outcome !== "linked") return reply({ outcome: match.outcome });
    const clubID = match.player_club_identity_id;
    if (!clubID) return reply({ outcome: "ambiguous" });
    const playerID = match.player_identity_id;
    return reply({
      outcome: "linked", name: match.full_name, club: match.club,
      photo: imageFor({ kind: "player", id: playerID, size: 96 }, map.image("players", playerID)).src,
      badge: imageFor({ kind: "club", id: clubID, size: 64 }, map.image("clubs", clubID)).src,
    });
  } catch {
    return reply({ outcome: "unavailable" });
  }
}

export async function POST(req: Request) {
  if (!(await isAdmin())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  let supabase;
  try {
    supabase = getSupabaseAdmin();
  } catch {
    return NextResponse.json({ error: "Server misconfigured: add SUPABASE_SERVICE_ROLE_KEY in Vercel." }, { status: 500 });
  }
  const body = stripTipIdentityFields(await req.json());
  if (body.market === "props" && typeof body.event === "string") {
    body.event = correctFootballClubNames(body.event);
  }
  const identity = resolveTipIdentityForWrite(body as TipIdentityInput);
  const insert = (bet: typeof body) => supabase.from("bets").insert([bet]).select(POSTED_BET_COLUMNS).single();
  let result = await insert({ ...body, ...identity });
  if (Object.keys(identity).length && tipIdentityColumnMissing(result.error)) {
    console.warn("[tip identity] Saving tip without IDs until the schema is ready");
    result = await insert(body);
  }
  const { data, error } = result;
  if (error) return NextResponse.json({ error: error.message }, { status: 400 });

  revalidatePublicBetSurfaces([data]);

  const telegram = await postPlayerPropTipToTelegram(data);
  if (telegram.status === "failed") {
    console.warn("Player props Telegram post failed:", telegram.reason);
  }

  return NextResponse.json({ id: data.id, telegram });
}

export async function PUT(req: Request) {
  if (!(await isAdmin())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  let supabase;
  try {
    supabase = getSupabaseAdmin();
  } catch {
    return NextResponse.json({ error: "Server misconfigured: add SUPABASE_SERVICE_ROLE_KEY in Vercel." }, { status: 500 });
  }

  const { id, action } = await req.json();
  if (!id || action !== "post_telegram") {
    return NextResponse.json({ error: "id and action=post_telegram required" }, { status: 400 });
  }

  const { data, error } = await supabase
    .from("bets")
    .select("id, market, category, event, player, selection, odds, stake, match_date, notes, bookmaker:bookmakers(name, short_name)")
    .eq("id", Number(id))
    .single();
  if (error || !data) return NextResponse.json({ error: error?.message || "Bet not found" }, { status: 404 });

  const telegram = await postPlayerPropTipToTelegram(data);
  if (telegram.status === "failed") {
    console.warn("Player props Telegram retry failed:", telegram.reason);
    return NextResponse.json({ error: telegram.reason, telegram }, { status: 502 });
  }
  if (telegram.status !== "posted") {
    return NextResponse.json({ error: `Telegram not posted (${telegram.reason})`, telegram }, { status: 400 });
  }

  return NextResponse.json({ ok: true, telegram });
}

export async function PATCH(req: Request) {
  if (!(await isAdmin())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  let supabase;
  try {
    supabase = getSupabaseAdmin();
  } catch {
    return NextResponse.json({ error: "Server misconfigured: add SUPABASE_SERVICE_ROLE_KEY in Vercel." }, { status: 500 });
  }
  const body = stripTipIdentityFields(await req.json());
  const { id, ...updates } = body;
  if (!id) return NextResponse.json({ error: "id required" }, { status: 400 });

  const { data: previousBet, error: previousError } = await supabase
    .from("bets")
    .select(`${REVALIDATION_BET_COLUMNS}, category, player`)
    .eq("id", Number(id))
    .single();
  if (previousError || !previousBet) {
    return NextResponse.json({ error: previousError?.message || "Bet not found" }, { status: 404 });
  }

  if ((updates.market ?? previousBet.market) === "props" && typeof updates.event === "string") {
    updates.event = correctFootballClubNames(updates.event);
  }

  const nextTip = { ...previousBet, ...updates } as TipIdentityInput;
  const changedIdentity = (previousBet.market === "props" || nextTip.market === "props") &&
    TIP_IDENTITY_INPUT_COLUMNS.some(key => Object.hasOwn(updates, key) && updates[key] !== previousBet[key]);
  const identity = changedIdentity ? { ...emptyTipIdentity, ...resolveTipIdentityForWrite(nextTip) } : {};
  const update = (fields: typeof updates) => {
    let query = supabase.from("bets").update(fields).eq("id", Number(id));
    if (changedIdentity) {
      for (const key of TIP_IDENTITY_INPUT_COLUMNS) {
        const value = previousBet[key];
        query = value === null ? query.is(key, null) : query.eq(key, value);
      }
    }
    return query.select(REVALIDATION_BET_COLUMNS).single();
  };
  let result = await update({ ...updates, ...identity });
  if (changedIdentity && tipIdentityColumnMissing(result.error)) result = await update(updates);
  const { data: updatedBet, error } = result;
  if (error) {
    if (changedIdentity && error.code === "PGRST116") {
      return NextResponse.json({ error: "Tip changed while editing. Refresh and try again." }, { status: 409 });
    }
    return NextResponse.json({ error: error.message }, { status: 400 });
  }
  // Share images show the original pick, price and stake, never its result.
  // A settlement still refreshes pages/metadata/portraits, but need not render
  // identical PNGs again. Unknown fields fail safe to image invalidation.
  const settlementFields = new Set(["status", "profit_loss", "settled_at"]);
  const changedFields = Object.keys(updates);
  const settlementOnly = changedFields.length > 0 && changedFields.every((key) => settlementFields.has(key));
  revalidatePublicBetSurfaces([previousBet, updatedBet], !settlementOnly);
  return NextResponse.json({ ok: true });
}

export async function DELETE(req: Request) {
  if (!(await isAdmin())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  let supabase;
  try {
    supabase = getSupabaseAdmin();
  } catch {
    return NextResponse.json({ error: "Server misconfigured: add SUPABASE_SERVICE_ROLE_KEY in Vercel." }, { status: 500 });
  }
  const { searchParams } = new URL(req.url);
  const id = searchParams.get("id");
  if (!id) return NextResponse.json({ error: "id required" }, { status: 400 });

  const { data: previousBet, error: previousError } = await supabase
    .from("bets")
    .select(REVALIDATION_BET_COLUMNS)
    .eq("id", Number(id))
    .single();
  if (previousError || !previousBet) {
    return NextResponse.json({ error: previousError?.message || "Bet not found" }, { status: 404 });
  }

  const { error } = await supabase.from("bets").delete().eq("id", Number(id));
  if (error) return NextResponse.json({ error: error.message }, { status: 400 });
  revalidatePublicBetSurfaces([previousBet]);
  return NextResponse.json({ ok: true });
}
