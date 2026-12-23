import "server-only";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import { readClubPenaltyData } from "@/lib/club-penalty-takers";
import { readPenaltyReviewState } from "@/lib/goalscorer-penalty-review-state";
import { readPenaltyEditorial } from "@/lib/penalty-editorial-store";
import { penaltyKey } from "@/lib/penalty-editorial";
import clubAliases from "@/lib/penalty-club-aliases.json";
import { penaltyNews } from "@/lib/penalty-news-data";
import { missingReviewTickets, reportDecision, surpriseTakerNote } from "@/lib/penalty-review-tickets";
import type { PenaltyAdminReport, ReviewTicket } from "@/lib/penalty-admin-types";
const text = (x: unknown) => typeof x === "string" ? x : "";
const normal = (x: string) => penaltyKey("", x);
// Explicit, league-scoped aliases shared with our existing football identities.
// Never change the canonical key used by saved editorial orders and decisions.
const clubAlias: Record<string, string> = clubAliases;
export async function penaltyAdminReport(): Promise<PenaltyAdminReport> {
  const [state, leagues, decisions, snapshot] = await Promise.all([
    readPenaltyEditorial(), readClubPenaltyData(), readPenaltyReviewState(),
    getSupabaseAdmin().from("goalscorer_live_snapshot").select("generated:payload->>generated_at,watchlist:payload->penalty_watchlist,roles:payload->preseason_role_review").eq("snapshot_key", "monitor_state").abortSignal(AbortSignal.timeout(8000)).single(),
  ]);
  if (snapshot.error || !snapshot.data?.watchlist) throw new Error("Penalty ticket snapshot unavailable. Existing decisions are preserved.");
  const clubs = leagues.flatMap(l => l.teams.map(t => ({id: penaltyKey(l.key, t.team), team: t.team, league: l.label, leagueKey: l.key, url: t.relativeUrl, order: {primary: t.primary, secondary: t.secondary, tertiary: t.tertiary}, note: t.conditionNote})));
  const raw = snapshot.data as unknown as {generated: string; watchlist: {rows?: Record<string, unknown>[]}; roles?: {rows?: Record<string, unknown>[]}};
  const rows = [...(raw.watchlist.rows ?? []), ...(raw.roles?.rows ?? [])];
  const tickets: ReviewTicket[] = rows.filter(r => text(r.row_id)).map(r => {
    const league = leagues.find(l => [l.key, l.label, l.short].some(s => normal(s) === normal(text(r.league))));
    const team = text(r.public_team) || text(r.team);
    const names = [text(r.public_team), text(r.team)].filter(Boolean).map(name =>
      normal(clubAlias[penaltyKey(league?.key ?? "", name)] ?? name));
    const matches = clubs.filter(c => c.leagueKey === league?.key && names.includes(normal(c.team)));
    // An unknown display name can fall back to the source name; conflicting
    // identities must still block editing rather than silently pick a club.
    const club = matches.length === 1 ? matches[0] : undefined;
    return {id: text(r.row_id), clubId: club?.id ?? null, team, league: text(r.league), date: text(r.date) || text(r.generated_at), match: text(r.match) || [team, text(r.opponent)].filter(Boolean).join(" vs "),
      incident: r.actual_taker && r.opponent && r.date && r.event_result ? {
        date: text(r.date), opponent: text(r.opponent), player: text(r.actual_taker),
        minute: typeof r.minute === "number" ? String(r.minute) : text(r.minute), outcome: text(r.event_result),
      } : undefined,
      publicNote: surpriseTakerNote(r) || undefined,
      taker: text(r.actual_taker) || text(r.proposed_primary), result: text(r.event_result), reason: text(r.review_type) || text(r.reason), priority: text(r.review_priority), status: decisions[text(r.row_id)]?.status ?? "active",
      evidence: [text(r.editorial_note), ...(["primary", "secondary", "tertiary"] as const).map(slot => {const name = text(r[`${slot}_pre_match`]); return name ? `${slot}: ${name}. At the penalty: ${text(r[`${slot}_on_pitch_at_penalty`]) || "unknown"}` : "";})].filter(Boolean)};
  });
  for (const ticket of tickets) if (!decisions[ticket.id]) ticket.status = reportDecision(ticket, penaltyNews.articles, clubs, decisions) ?? ticket.status;
  // A penalty can be published while its lineup proof is still held back. Queue it anyway.
  tickets.push(...missingReviewTickets({articles: penaltyNews.articles, clubs, tickets, decisions, now: new Date(),
    savedAt: Object.fromEntries(Object.entries(state.payload.clubs).map(([id, saved]) => [id, saved.at]))}));
  return {revision: state.revision, generatedAt: raw.generated, clubs, tickets: [...new Map(tickets.map(t => [t.id, t])).values()], audit: state.payload.audit.slice(-100).reverse()};
}
