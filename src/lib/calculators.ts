import type { ToolEmblemName } from "@/components/ToolEmblem";

export type CalculatorKey = "football" | "handicap" | "devig" | "kelly" | "closing" | "returns";
/** Every calculator, in the one order used on the hub, the strip above each tool, the tools page and the sitemap. */
export const CALCULATORS: { key: CalculatorKey; href: string; icon: ToolEmblemName; short: string; title: string; question: string; description: string; example: [string, string, string] }[] = [
  { key: "football", href: "/calculator/football", icon: "football-price", short: "1X2", title: "1X2, double chance and draw no bet",
    question: "What should this football bet pay?", description: "Turn home, draw and away odds into fair odds for double chance and draw no bet.",
    example: ["1.95, 3.50 and 4.20", "Home, draw no bet", "1.46"] },
  { key: "handicap", href: "/calculator/asian-handicap", icon: "handicap", short: "Handicap", title: "Asian handicap",
    question: "What does this handicap pay?", description: "See what any line pays for every result, quarter lines included, and get the fair odds from the match odds.",
    example: ["£10 on −0.75 at 1.95", "Returned if they win by one", "£14.75"] },
  { key: "devig", href: "/calculator/no-vig", icon: "price", short: "Devig", title: "Devig (no-vig fair odds)",
    question: "What are the odds without the margin?", description: "Take the bookmaker’s margin out of two or three prices and see the fair odds and chances left.",
    example: ["1.90 and 1.90", "Fair odds", "2.00"] },
  { key: "kelly", href: "/calculator/kelly", icon: "kelly", short: "Kelly", title: "Kelly criterion",
    question: "How much should I stake?", description: "Get a stake from your bank, the odds and your own win chance, then see what happens if that chance is wrong.",
    example: ["£1,000, odds 2.10, chance 50%", "Quarter Kelly stake", "£11.36"] },
  { key: "closing", href: "/calculator/closing-line", icon: "closing", short: "Closing line", title: "Closing line value",
    question: "Did I get a good price?", description: "Compare the odds you took with the last odds before the start, with the margin taken out.",
    example: ["Took 2.10, closed 1.95", "Closing line value", "+5.0%"] },
  { key: "returns", href: "/calculator/returns", icon: "returns", short: "Returns", title: "Betting returns and bankroll",
    question: "How bad could the bad runs get?", description: "Run our settled record 400 times at your stake and see the range of finishes and the deepest falls.",
    example: ["£50 a bet, £2,500 bank", "What you see", "400 runs"] },
];
