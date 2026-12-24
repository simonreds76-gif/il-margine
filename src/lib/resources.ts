import { GUIDE_REVIEW_DATE, RESOURCE_GUIDES } from "./resource-guides";
import { ODDS_VALUE_GUIDE } from "./odds-value-guide";

export interface Resource { href: string; title: string; question: string; description: string; minRead: number; datePublished: string; dateModified: string }
const guide = (slug: string, question: string): Resource => {
  const { title, description, minutes, published } = RESOURCE_GUIDES[slug];
  return { href: `/resources/${slug}`, title, question, description, minRead: minutes, datePublished: published, dateModified: GUIDE_REVIEW_DATE };
};
/** The guides, in reading order. Tools have their own page. */
export const RESOURCES: Resource[] = [
  guide("fair-odds-lab-explained", "What are fair odds?"),
  { href: "/resources/odds-value-stakes", title: ODDS_VALUE_GUIDE.title, question: "What should I check before a bet?", description: ODDS_VALUE_GUIDE.description, minRead: ODDS_VALUE_GUIDE.minutes, datePublished: ODDS_VALUE_GUIDE.published, dateModified: GUIDE_REVIEW_DATE },
  guide("closing-line-value", "Did I get a good price?"),
  guide("kelly-criterion-sports-betting", "How much should I stake?"),
  guide("how-to-read-a-tipster-track-record", "Can I trust this tipster?"),
  { href: "/resources/tennis-retirement-rules", title: "Tennis retirement rules by bookmaker", question: "What if a tennis player retires?", description: "Win, lose or refund? Compare 16 UK bookmakers’ match winner rules, with the exceptions for each one.", minRead: 7, datePublished: "2026-10-07", dateModified: "2026-12-23" },
  guide("clay-season-tennis-model-caveats", "Does form carry over to clay?"),
];
