import { CALCULATORS } from "@/lib/calculators";

export type BettingTool = { href: string; title: string; description: string };
/** Everything a visitor can use, once each, by what they came for. */
export const BETTING_TOOL_GROUPS: { id: string; title: string; description: string; tools: BettingTool[] }[] = [
  { id: "calculators", title: "Calculators", description: "Type in your odds and get an answer.",
    tools: CALCULATORS.map(({ href, title, description }) => ({ href, title, description })) },
  { id: "football", title: "Football research", description: "Coming matches, line-ups and past returns.", tools: [
    { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds, chances and past meetings for every coming match in the top five leagues." },
    { href: "/fair-odds-lab", title: "Fair Odds Lab", description: "Our fair goalscorer odds next to bookmaker odds, with expected and confirmed line-ups." },
    { href: "/fair-odds-lab/aerial", title: "Air Control", description: "Who is most likely to head a shot in each match, with heights and header maps." },
    { href: "/penalty-takers", title: "Penalty takers", description: "First, second and third choice at every club, with the evidence and its date." },
    { href: "/football-atlas", title: "Club returns", description: "What backing any club has paid since 2012/13, by season, venue and odds." },
    { href: "/manager-atlas", title: "Manager returns", description: "The same for managers, at every club they have had, with head to heads." },
  ] },
  { id: "tennis", title: "Tennis research", description: "Players, head to heads and past returns.", tools: [
    { href: "/tennis-matchday", title: "Tennis Matchday", description: "The next matches, with past meetings and what backing each player paid." },
    { href: "/tennis-matchup", title: "Matchup Lab", description: "Two players side by side: head to head, serve, return, aces and double faults." },
    { href: "/return-atlas", title: "Tennis returns, men", description: "What backing any ATP or Challenger player has paid, by surface, season and odds." },
    { href: "/return-atlas/wta", title: "Tennis returns, women", description: "The same for players on the WTA Tour and WTA 125." },
    { href: "/return-atlas/players", title: "Tennis players A to Z", description: "One page for every active ATP player with 30+ matches, and whether variance explains the return." },
  ] },
  { id: "bookmakers", title: "Bookmakers", description: "Who gives you the better deal.", tools: [
    { href: "/bookmakers", title: "Bookmaker margins", description: "How much UK bookmakers take out of the odds, from a dated sample." },
    { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules", description: "Win, lose or refund? What 16 bookmakers do when a player retires." },
  ] },
];
