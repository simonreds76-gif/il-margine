import aliases from "./penalty-club-aliases.json";
import { foldNameText } from "./player-name-matching";
import type { PenaltyArticle } from "./penalty-news";

export type PenaltyIncident = {
  date: string; opponent: string; player: string; minute: string; outcome: string;
};

const origin = "https://ilmargine.bet";
const fold = (name: string) => foldNameText(name).toLowerCase().replace(/[^a-z0-9]/g, "");
const clubAliases: Record<string, string> = aliases;
const opponentKey = (league: string, name: string) => fold(clubAliases[league + "|" + fold(name)] || name);
const minuteKey = (minute: string) => minute.replace(/[′'\s]/g, "");
const articleUrl = (article: PenaltyArticle) => origin + "/penalty-news/" + article.slug;

export function matchPenaltyIncident(articles: PenaltyArticle[], clubUrl: string, incident: PenaltyIncident) {
  const {date, opponent, player, minute, outcome} = incident;
  if (!date || !fold(opponent) || !fold(player) || !outcome) return undefined;
  const matches = articles.filter(a => a.clubUrl === clubUrl && a.date === date &&
    opponentKey(a.league, a.opponent) === opponentKey(a.league, opponent) && fold(a.player) === fold(player) &&
    (!minute || minuteKey(a.minute) === minuteKey(minute)) &&
    (a.outcome === outcome || (outcome === "missed" && ["saved", "woodwork"].includes(a.outcome))));
  return matches.length === 1 ? matches[0] : undefined;
}

export function reviewArticle(articles: PenaltyArticle[], clubUrl: string, source: string, incident?: PenaltyIncident) {
  if (incident) return matchPenaltyIncident(articles, clubUrl, incident);
  return source ? articles.find(a => a.clubUrl === clubUrl && articleUrl(a) === source) : undefined;
}

export function resolveReviewSource(articles: PenaltyArticle[], clubUrl: string, requested: string, incident?: PenaltyIncident) {
  const matched = reviewArticle(articles, clubUrl, requested, incident);
  const url = matched ? articleUrl(matched) : "";
  if (requested && requested !== url) throw new Error("The evidence must be the matching Il Margine Penalty News report for this review.");
  return url;
}
