import { CALCULATORS } from "@/lib/calculators";
import { SPORT_TOOLS } from "@/lib/sport-tools.mjs";

export type BettingTool = { href: string; title: string; description: string };
const sportTools = (sport: "football" | "tennis"): BettingTool[] => SPORT_TOOLS.filter(tool => tool.sport === sport).map(({ href, title, description }) => ({ href, title, description }));

/** Everything a visitor can use, once each, by what they came for. */
export const BETTING_TOOL_GROUPS: { id: string; title: string; description: string; tools: BettingTool[] }[] = [
  { id: "calculators", title: "Calculators", description: "Type in your odds and get an answer.",
    tools: CALCULATORS.map(({ href, title, description }) => ({ href, title, description })) },
  { id: "football", title: "Football research", description: "Coming matches, line-ups and past returns.", tools: [...sportTools("football"),
    { href: "/free-kick-takers", title: "Free-kick takers", description: "Who shoots the direct free kicks at each club, and who has scored one." },
    { href: "/corner-takers", title: "Corner takers", description: "Who takes the corners at each club, counted from every league match." }] },
  { id: "tennis", title: "Tennis research", description: "Players, head to heads and past returns.", tools: sportTools("tennis") },
  { id: "bookmakers", title: "Bookmakers", description: "Who gives you the better deal.", tools: [
    { href: "/bookmakers", title: "Bookmaker margins", description: "Which UK bookmaker takes the smallest cut on football match odds." },
    { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules", description: "Win, lose or refund? What 16 bookmakers do when a player retires." },
  ] },
];
