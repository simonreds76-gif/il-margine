export const goalkeeperComparisonBooks = [
  "Grosvenor", "Bet365", "Ladbrokes", "Paddy Power", "Kambi",
] as const;
type Book = (typeof goalkeeperComparisonBooks)[number];
export type KeeperModel = "v1" | "fable";
type PriceQuote = {
  bookmaker: Book;
  odds_decimal: number;
  captured_at: string;
  verification: "verified" | "unconfirmed";
};
type SignalQuotes = {
  signal_at: string;
  backfilled: boolean;
  quotes: PriceQuote[];
};
export type GoalkeeperComparison = {
  version: 1;
  model: KeeperModel;
  signals: Record<string, SignalQuotes>;
};

type RoiLine = {
  book: Book | "Best available";
  settled: number;
  stake: number;
  profit: number;
  roi: number | null;
  verified: number;
  unconfirmed: number;
  backfilled: number;
};

function add(line: RoiLine, quote: PriceQuote, stake: number, result: string, backfilled: boolean) {
  line.settled += 1;
  line.stake += stake;
  line.profit += result === "won" ? stake * (quote.odds_decimal - 1) : result === "lost" ? -stake : 0;
  line[quote.verification] += 1;
  if (backfilled) line.backfilled += 1;
}

export function goalkeeperBookRoi(
  model: KeeperModel,
  ledger: Record<string, string>[],
  signals: GoalkeeperComparison["signals"] = {},
) {
  const lines: RoiLine[] = (["Best available", ...goalkeeperComparisonBooks] as const).map((book) => ({
    book, settled: 0, stake: 0, profit: 0, roi: null, verified: 0, unconfirmed: 0, backfilled: 0,
  }));
  const [best, ...byBook] = lines;
  const seen = new Set<string>();
  let eligible = 0;
  for (const row of ledger) {
    const id = model === "v1" ? row.signal_id : row.pick_id;
    const result = String(model === "v1" ? row.status || row.result : row.result).toLowerCase();
    const stake = Number(row.stake_units);
    if (!id || seen.has(id) || row.integrity_status === "quote_quarantined" || row.quarantine_reason
        || !["won", "lost", "push"].includes(result) || !Number.isFinite(stake) || stake <= 0) continue;
    seen.add(id);
    eligible += 1;
    const snapshot = signals[id];
    if (!Array.isArray(snapshot?.quotes)) continue;
    const cutoff = Date.parse(model === "v1" ? row.created_at : row.published_at_utc);
    if (Date.parse(snapshot.signal_at) !== cutoff) continue;
    let top: PriceQuote | undefined;
    for (const line of byBook) {
      const quote = snapshot.quotes.find((q) => q.bookmaker === line.book
        && Number.isFinite(q.odds_decimal) && q.odds_decimal > 1 && Date.parse(q.captured_at) < cutoff
        && (q.verification === "verified" || q.verification === "unconfirmed"));
      if (!quote) continue;
      add(line, quote, stake, result, snapshot.backfilled);
      if (!top || quote.odds_decimal > top.odds_decimal ||
          (quote.odds_decimal === top.odds_decimal && quote.verification === "verified")) top = quote;
    }
    if (top) add(best, top, stake, result, snapshot.backfilled);
  }
  for (const line of lines) {
    if (line.stake > 0) line.roi = line.profit / line.stake;
  }
  return { eligible, lines };
}
