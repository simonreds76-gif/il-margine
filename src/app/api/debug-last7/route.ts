import { NextResponse } from "next/server";
import { isAdminSession } from "@/lib/admin-auth";
import { getSupabaseAdmin } from "@/lib/supabase-server";

/** GET /api/debug-last7 - Returns all settled bets from last 7 days for verification. Admin only. */
export async function GET() {
  if (!(await isAdminSession())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  let supabase;
  try {
    supabase = getSupabaseAdmin();
  } catch {
    return NextResponse.json({ error: "Server misconfigured" }, { status: 500 });
  }

  const sevenDaysAgo = new Date();
  sevenDaysAgo.setDate(sevenDaysAgo.getDate() - 7);

  const { data, error } = await supabase
    .from("bets")
    .select("id, event, selection, odds, stake, profit_loss, settled_at, market, category, status")
    .in("status", ["won", "lost"])
    .not("settled_at", "is", null)
    .gte("settled_at", sevenDaysAgo.toISOString())
    .order("settled_at", { ascending: false });

  if (error) return NextResponse.json({ error: error.message }, { status: 500 });

  const sum = (data || []).reduce((s, b) => s + (Number(b.profit_loss) || 0), 0);

  return NextResponse.json({
    sevenDaysAgo: sevenDaysAgo.toISOString(),
    count: (data || []).length,
    totalProfit: sum,
    bets: data || [],
  });
}
