import type { PenaltyArticle } from "./penalty-news";
import type { ReviewClub, ReviewTicket } from "./penalty-admin-types";
import type { PenaltyReview, TicketDecision } from "./penalty-editorial";
import { foldNameText } from "./player-name-matching";

const HOUR = 3_600_000;
// The match scan normally files its own ticket within hours. Wait for it first.
const WAIT_FOR_SCAN = 6 * HOUR;
const MAX_AGE = 21 * 24 * HOUR;
const REPORT_TICKET = "news|";

const folded = (name: string) => foldNameText(name).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const surname = (name: string) => folded(name).split(" ").at(-1) ?? "";
// Saved ticket ids drop accented letters ("alavs", "kessi"). Rebuild that form to compare.
const idWords = (name: string) => name.toLowerCase().replace(/[^\x00-\x7f]/g, "").replace(/[^a-z0-9]+/g, " ").trim().split(" ");

/** The same word, allowing up to two letters lost from the shorter spelling. */
function sameWord(a: string, b: string) {
  const [short, long] = a.length <= b.length ? [a, b] : [b, a];
  if (short === long) return true;
  if (short.length < 4 || long.length - short.length > 2) return false;
  let at = 0;
  for (const letter of long) if (letter === short[at]) at++;
  return at === short.length;
}

function decided(article: PenaltyArticle, team: string, decisions: Record<string, unknown>) {
  const player = idWords(article.player).at(-1);
  const teamWords = [...idWords(team), ...idWords(article.club)].filter(word => word.length > 3);
  return Object.keys(decisions).some(id => {
    const [date, league, club, , taker] = id.split("|");
    return date === article.date && league === article.league && taker === player
      && club.split(" ").some(word => teamWords.some(other => sameWord(word, other)));
  });
}

type TicketIdentity = Pick<ReviewTicket, "clubId" | "date" | "taker">;
const samePenalty = (ticket: TicketIdentity, article: PenaltyArticle, clubId: string) =>
  ticket.clubId === clubId && ticket.date.slice(0, 10) === article.date && surname(ticket.taker) === surname(article.player);

/** The scan can catch up after the owner has already decided on the report ticket. */
export function reportDecision(ticket: TicketIdentity, articles: PenaltyArticle[], clubs: ReviewClub[], decisions: Record<string, { status: TicketDecision["status"] }>) {
  const url = clubs.find(c => c.id === ticket.clubId)?.url;
  return articles.filter(a => url && a.clubUrl === url && samePenalty(ticket, a, ticket.clubId as string))
    .map(a => decisions[REPORT_TICKET + a.slug]?.status).find(Boolean);
}

/** Open tickets for penalties we published but the match scan never queued. */
export function missingReviewTickets({ articles, clubs, tickets, decisions, savedAt, now }: {
  articles: PenaltyArticle[]; clubs: ReviewClub[];
  tickets: TicketIdentity[];
  decisions: Record<string, { status: TicketDecision["status"] }>;
  savedAt: Record<string, string>; now: Date;
}): ReviewTicket[] {
  const made = new Set<string>();
  return articles.flatMap(article => {
    const club = clubs.find(c => c.url === article.clubUrl);
    const age = now.getTime() - Date.parse(article.publishedAt);
    // Written so an undated report fails the test instead of passing it.
    if (!club || !(age >= WAIT_FOR_SCAN) || now.getTime() - Date.parse(article.date) > MAX_AGE) return [];
    const key = [article.date, club.id, surname(article.player)].join("|");
    if (made.has(key) || tickets.some(t => samePenalty(t, article, club.id))) return [];
    const id = REPORT_TICKET + article.slug;
    const own = decisions[id];
    if (!own && (decided(article, club.team, decisions) || Date.parse(savedAt[club.id] ?? "") >= Date.parse(article.publishedAt))) return [];
    made.add(key);
    return [{
      id, clubId: club.id, team: club.team, league: club.league, date: article.date, match: `${article.home} vs ${article.away}`,
      taker: article.player, result: article.outcome, reason: "check_who_was_on_the_pitch", priority: "medium",
      status: own?.status ?? "active",
      incident: { date: article.date, opponent: article.opponent, player: article.player, minute: article.minute, outcome: article.outcome },
      evidence: [`Minute ${article.minute}, against ${article.opponent}. We published this penalty, but the match scan could not confirm who was on the pitch. Check the lineups before changing the order.`],
    }];
  });
}

const list = (names: string[]) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}T12:00:00Z`));

/** One factual line for a taker who was not first choice. Empty unless every status is known. */
export function surpriseTakerNote(row: Record<string, unknown>): string {
  const text = (key: string) => typeof row[key] === "string" ? (row[key] as string).trim() : "";
  const slots = ["primary", "secondary", "tertiary"];
  const role = text("actual_role_pre_match").toLowerCase();
  const rank = role === "none" ? slots.length : slots.indexOf(role);
  if (rank < 1 || !text("actual_taker") || !text("opponent") || !/^\d{4}-\d{2}-\d{2}$/.test(text("date"))) return "";
  const above = slots.slice(0, rank).filter(slot => text(`${slot}_pre_match`))
    .map(slot => ({ name: text(`${slot}_pre_match`), pitch: /^(yes|no)\b/i.exec(text(`${slot}_on_pitch_at_penalty`))?.[1].toLowerCase() }));
  if (!above.length || above.some(player => !player.pitch)) return "";
  const on = list(above.filter(p => p.pitch === "yes").map(p => p.name));
  const off = list(above.filter(p => p.pitch === "no").map(p => p.name));
  const context = on && off ? `${on} on the pitch, and ${off} off it` : on ? `${on} on the pitch` : `${off} off the pitch`;
  return `${text("actual_taker")} took the penalty against ${text("opponent")} on ${day(text("date"))} with ${context}.`;
}

/** Stop showing the line as soon as a later penalty is on record. */
export function publicTakerNote(review: PenaltyReview | undefined, latest: { date: string; player: string } | undefined): string {
  if (!review?.note || !latest || review.date !== latest.date) return "";
  return surname(review.player ?? "") === surname(latest.player) ? review.note : "";
}
