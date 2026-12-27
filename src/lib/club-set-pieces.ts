import record from "../data/club-set-pieces.json";

/** Corners and direct free kicks each club has taken in the league this season. Rebuilt before every deploy. */
export type SetPieceTaker = { id: string; name: string; taken: number; goals?: number; last: string };
/** `now` is there only when the season's leader took none in the club's last three matches. */
export type SetPieceCount = { total: number; takers: SetPieceTaker[]; now?: { name: string; taken: number } };
export type ClubSetPieceRow = { matches: number; through: string; freeKicks: SetPieceCount; corners: SetPieceCount };

export function clubSetPieces(clubUrl: string): ClubSetPieceRow | null {
  return (record.clubs as Record<string, ClubSetPieceRow>)[clubUrl] ?? null;
}

const own = (club: string) => (club.endsWith("s") ? `${club}’` : `${club}’s`);
const listed = (names: string[]) => `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/** One plain answer. "Most of them" is only said of a player with more than half, and at least three. */
function answer(club: string, { total, takers, now }: SetPieceCount, what: string): string {
  const [first, second] = takers;
  if (!first) return `The players who took them earlier this season have left ${club}.`;
  const all = `${own(club)} ${total} ${what} in the league this season.`;
  if (now) return `${first.name} has taken the most, ${first.taken} of ${all.slice(0, -1)}, but none in the last three matches. ${now.name} has taken the most in those, with ${now.taken}.`;
  if (first.taken >= 3 && first.taken * 2 > total) return `${first.name} takes most of them. He has taken ${first.taken} of ${all}`;
  const level = takers.filter(taker => taker.taken === first.taken).map(taker => taker.name);
  if (level.length > 1) {
    return first.taken === 1 ? `No single taker. ${listed(level)} have one each of ${all}` : `${listed(level)} take them most often, with ${first.taken} each of ${all}`;
  }
  return `${first.name} takes them most often, with ${first.taken} of ${all}${second ? ` ${second.name} is next with ${second.taken}.` : ""}`;
}

export function cornerAnswer(club: string, corners: SetPieceCount): string {
  return answer(club, corners, "corners");
}

export function freeKickAnswer(club: string, freeKicks: SetPieceCount): string {
  if (!freeKicks.total) return `${club} have not shot a direct free kick at goal in the league this season.`;
  if (freeKicks.total === 1 && freeKicks.takers[0]) return `${freeKicks.takers[0].name} took ${own(club)} only direct free kick shot at goal in the league this season.`;
  return answer(club, freeKicks, "direct free kicks shot at goal");
}

/** The two questions the section answers, for the page and for its search data. */
export function setPieceQuestions(club: string, row: ClubSetPieceRow) {
  return [
    { question: `Who takes free kicks for ${club}?`, answer: freeKickAnswer(club, row.freeKicks), count: row.freeKicks },
    { question: `Who takes corners for ${club}?`, answer: cornerAnswer(club, row.corners), count: row.corners },
  ];
}
