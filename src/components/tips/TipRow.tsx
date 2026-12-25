import Link from "next/link";
import BookmakerMark from "@/components/bookmakers/BookmakerMark";
import TipPortraits from "@/components/TipPortraits";
import { resolveBookmakerLogo } from "@/lib/bookmaker-logos";
import { formatMatchDate, formatOdds, formatStake } from "@/lib/format";
import type { TipPortrait } from "@/lib/tip-artwork-types";
import { signedUnits, tipWords, tone } from "@/lib/tip-words";
import styles from "./tips.module.css";

export type RowTip = {
  id: number; event: string; market?: string | null; player?: string | null; selection: string; odds?: number | null; stake: number; status: string;
  profit_loss?: number | null; match_date?: string | null; date?: string | null; artwork?: TipPortrait[];
  bookmaker?: { name?: string | null; short_name?: string | null } | null;
};

const results: Record<string, string> = { won: "Won", lost: "Lost", void: "Void" };
/** One tip on one line: who, the bet, the bookmaker, the odds and the stake. A settled tip ends with its result. */
export default function TipRow({ tip, href, match = false, tennis = tip.market === "tennis" }: { tip: RowTip; href?: string; /** Name the match too, when the row is not already under it. */ match?: boolean; tennis?: boolean }) {
  const { who, bet } = tipWords(tip);
  const result = results[tip.status], profit = tip.status === "void" ? 0 : Number(tip.profit_loss) || 0;
  const logo = resolveBookmakerLogo(tip.bookmaker), book = logo?.displayName ?? tip.bookmaker?.name ?? "";
  const odds = tip.odds && tip.odds > 1 ? formatOdds(tip.odds) : null;
  const content = <>
    {tennis ? <TipPortraits portraits={tip.artwork} size="compact" className={styles.pair} /> : <TipPortraits playerName={who} portraits={tip.artwork} size="card" />}
    <span className={styles.who}><strong>{who}</strong>{bet && <span>{bet}</span>}
      {result && <span className={styles.terms}>{odds ?? "No odds"}{book && ` at ${book}`}, {formatStake(tip.stake)}u</span>}
      {match && <small>{tip.event}, {formatMatchDate((tip.match_date || tip.date || "").slice(0, 10))}</small>}</span>
    {book && <span className={styles.book}><BookmakerMark name={logo?.key ?? book} /><span>{book}</span></span>}
    <span className={styles.price}><b>{odds ?? "No odds"}</b><small>{formatStake(tip.stake)}u stake</small></span>
    {result && <span className={styles.result} data-tone={tone(profit)}><b>{signedUnits(profit)}</b><small>{result}</small></span>}
  </>;
  const props = { className: styles.row, "data-settled": result ? "" : undefined, "data-tennis": tennis ? "" : undefined, "data-book": book ? "" : undefined };
  return href ? <Link href={href} prefetch={false} {...props}>{content}</Link> : <div {...props}>{content}</div>;
}
