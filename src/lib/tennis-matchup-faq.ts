import { VARIANCE_RANGE } from "./variance-range.mjs";

export const MATCHUP_FAQS = [
  {
    question: "What does “won vs expected” mean?",
    answer: "The odds before each match imply a chance of winning. We take the bookmaker margin out, add those chances up, and compare them with the matches actually won. 8 wins when the odds expected 6 is +2. It is the same number as on the Tennis Return Atlas.",
  },
  {
    question: "What is the variance range on ROI?",
    answer: `${VARIANCE_RANGE} A return inside it is no stronger than variance alone would explain. We give no verdict under 30 bets.`,
  },
  {
    question: "Is this the full head to head record?",
    answer: "It holds every completed singles meeting we have on record: ATP, Challenger, ITF, qualifying and team events. Exhibitions, juniors, retirements and unfinished matches are left out, so the score can differ from the official one. Meetings without odds count in the score but not in the returns.",
  },
  {
    question: "Which matches count when I compare all their matches?",
    answer: "Completed ATP main-draw singles since 2021 with odds for both players, within the period, surface and place you choose. The 2021 matches use Pinnacle opening odds, later ones the last recorded odds before the match.",
  },
  {
    question: "Are aces and double faults per match?",
    answer: "Yes, the average for each match with recorded statistics. Longer matches give more chances to serve aces. Open a meeting to see the exact count for both players. A dash means the number was not recorded, not zero.",
  },
  {
    question: "How do I compare players in one country or region?",
    answer: "Open the filters and choose where the tournament was played. For a hard-court match in China, start with Hard and China, then widen to Asia if there are too few matches.",
  },
  {
    question: "Does a better record mean I should back that player?",
    answer: "No. Opponents, match length and small samples all change the picture. This is what happened, not a price or a tip.",
  },
];
