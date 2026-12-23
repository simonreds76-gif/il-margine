/** UK online match-winner rules, reviewed against the linked primary sources. */
export const RETIREMENT_PUBLISHED_DATE = "2026-10-07";
export const RETIREMENT_REVIEW_DATE = "2026-12-23";
export type RetirementRuleFamily = "match" | "set" | "protection" | "advance";
type Result = "Refund" | "Loses" | "Paid";
type Outcome = { own: Result; opponent: Result };
export type RetirementRule = {
  name: string; slug: string; family: RetirementRuleFamily;
  /** The exceptions a bettor would get wrong from the table alone. */
  note: string;
  /** Set betting, total games and handicaps. Left out where we could not re-read the rule. */
  other?: string;
  /** Day we last read this bookmaker's own page. Never move it without reading the page. */
  checked: string;
  source: string; sourceLabel?: string; extraSource?: string; extraSourceLabel?: string;
};
const REFUND: Outcome = { own: "Refund", opponent: "Refund" };
export const RETIREMENT_FAMILIES: Record<RetirementRuleFamily, { label: string; early: Outcome; late: Outcome }> = {
  match: { label: "Match must finish", early: REFUND, late: REFUND },
  set: { label: "First set must finish", early: REFUND, late: { own: "Loses", opponent: "Paid" } },
  protection: { label: "First set, then a refund for the retiring player", early: REFUND, late: { own: "Refund", opponent: "Paid" } },
  advance: { label: "Player who advances", early: { own: "Loses", opponent: "Paid" }, late: { own: "Loses", opponent: "Paid" } },
};
export function retirementAnswer({ name, family }: Pick<RetirementRule, "name" | "family">): string {
  return {
    match: `${name} refunds match winner bets if either player retires before the match is finished, even after a completed set.`,
    set: `${name} settles match winner bets once the first set is finished: the player who advances is paid and the player who retires loses. If the first set is not finished, both bets are refunded.`,
    protection: `${name} pays the player who advances once the first set is finished, and refunds bets on the player who retires. If the first set is not finished, both bets are refunded.`,
    advance: `${name} pays match winner bets on the player who advances. No completed set is needed, and bets on the player who retires lose.`,
  }[family];
}

const PROTECTED = "ITF, UTR and exhibition matches are different: every match bet is refunded after a retirement, whatever the score.";
const UNDECIDED = "Set betting, total games and handicaps are refunded unless the result was already certain when play stopped.";
const TODAY = RETIREMENT_REVIEW_DATE;
const OCTOBER = RETIREMENT_PUBLISHED_DATE;
export const TENNIS_RETIREMENT_RULES: RetirementRule[] = [
  { name: "bet365", slug: "bet365", family: "match", checked: OCTOBER, note: "A separate promotion can award Bet Credits when your opponent retires. It covers singles match winner bets placed before play on ATP, WTA and Grand Slam matches, not Challenger, World Tennis Tour or UTR. Bet Credits are not cash. In a multiple, the leg counts as a winner. After a disqualification, the player awarded the match wins the bet.", source: "https://help.bet365.com/s/en-gb/sportsrules/tennis", extraSource: "https://help.bet365.com/s/en-gb/sports/tennis-retirement", extraSourceLabel: "Retirement promotion" },
  { name: "William Hill", slug: "william-hill", family: "match", checked: TODAY, note: "A disqualification is treated the same way: match bets are refunded.", other: "Set winner bets stand if that set was already finished. Total games and handicaps are paid only if the winning side was already certain; otherwise they are refunded.", source: "https://help.williamhill.com/hc/en-gb/articles/28998213514397--Tennis" },
  { name: "Betfred", slug: "betfred", family: "match", checked: OCTOBER, note: "A disqualification is different: the disqualified player loses the bet and the opponent wins it.", source: "https://www.betfred.com/help/bet-rules/tennis" },
  { name: "Betway", slug: "betway", family: "match", checked: OCTOBER, note: "A disqualification is different: the player awarded the match wins the bet.", source: "https://betway.com/gb/en/dyn/tennis" },
  { name: "Sky Bet", slug: "sky-bet", family: "protection", checked: TODAY, note: `${PROTECTED} The first set rule covers ATP, WTA, Grand Slam, Challenger, Davis Cup and Billie Jean King Cup matches.`, other: UNDECIDED, source: "https://support.skybet.com/app/answers/detail/tennis-rules/" },
  { name: "Paddy Power", slug: "paddy-power", family: "protection", checked: TODAY, note: `${PROTECTED} A disqualification follows the same rule as a retirement.`, other: UNDECIDED, source: "https://helpcenter.paddypower.com/app/answers/detail/tennis-rules/" },
  { name: "Betfair Sportsbook", slug: "betfair-sportsbook", family: "protection", checked: TODAY, note: `${PROTECTED} A disqualification follows the same rule. The Betfair Exchange has its own rule, listed separately.`, other: UNDECIDED, source: "https://support.betfair.com/app/answers/detail/tennis-rules/" },
  { name: "Betfair Exchange", slug: "betfair-exchange", family: "set", checked: TODAY, note: "The first set counts whoever wins it. A disqualification follows the same rule. If the number of sets or games needed to win the match is changed, bets are void unless the result was already certain. The Betfair Sportsbook rule is different: it refunds you if your own player retires.", source: "https://support.betfair.com/app/answers/detail/exchange-tennis-rules/", sourceLabel: "Official Exchange tennis rules" },
  { name: "Ladbrokes", slug: "ladbrokes", family: "set", checked: TODAY, note: "The first set counts whoever wins it. A disqualification follows the same rule.", other: "Set betting is refunded if the match stops early. Total games and handicaps are refunded unless the result was already certain. At 6-4 4-4, for example, over or under 19.5 games is settled, because the match had to reach at least 20.", source: "https://help.ladbrokes.com/en/sports-help/rules/tennis" },
  { name: "Coral", slug: "coral", family: "set", checked: TODAY, note: "The first set counts whoever wins it. A disqualification follows the same rule.", other: "Set betting is refunded if the match stops early. Total games and handicaps are refunded unless the result was already certain.", source: "https://help.coral.co.uk/en/sports-help/rules/tennis" },
  { name: "Unibet", slug: "unibet", family: "advance", checked: TODAY, note: "This makes Unibet the only bookmaker here that can settle a match winner bet when a player retires in the first set. These are the UK rules, version 1.2a, section 27. Unibet’s international rules can differ.", other: "Set betting needs the relevant set or match to be finished. Total games and handicaps are refunded unless the result was already certain.", source: "https://www.unibet.co.uk/polopoly_fs/1.2812502.1790259752!/menu/standard/file/Unibet%20UK%20KSP%20v1.2a.pdf", sourceLabel: "UK rules PDF, section 27", extraSource: "https://www.unibet.co.uk/general-info/terms", extraSourceLabel: "UK terms" },
  { name: "BetVictor", slug: "betvictor", family: "match", checked: TODAY, note: "The same applies to bets placed during play. A disqualification after the match has started is different: the player who progresses wins the bet.", other: "Total games bets are refunded unless the result was already certain.", source: "https://betvictorhelp.zendesk.com/hc/en-gb/articles/360005154017-Tennis" },
  { name: "BetMGM UK", slug: "betmgm-uk", family: "match", checked: TODAY, note: "ITF events are different: the player who advances is paid once at least one set is finished. A default or walkover refunds undecided bets under the general rule.", other: "Undecided set, total games and handicap bets are refunded under the general rule.", source: "https://www.betmgm.co.uk/sport-rules", sourceLabel: "UK rules, section 19" },
  { name: "BoyleSports", slug: "boylesports", family: "match", checked: TODAY, note: "The number of finished sets makes no difference to a match bet.", other: UNDECIDED, source: "https://www.boylesports.com/home/rulebook", sourceLabel: "Rulebook, Tennis" },
  { name: "10bet", slug: "10bet", family: "match", checked: OCTOBER, note: "Undecided bets are also refunded after a disqualification or walkover. The rule covers bets placed before and during play.", source: "https://www.10bet.co.uk/tennis" },
  { name: "QuinnBet", slug: "quinnbet", family: "match", checked: OCTOBER, note: "Undecided bets are also refunded after a default or walkover. The rules before the match and during play say the same.", source: "https://www.quinnbet.com/uk/betting-rules", sourceLabel: "UK rules, sections 6 and 7" },
];
