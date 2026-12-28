"use client";

import { Analytics } from "@vercel/analytics/next";
import { isMoroccoBot } from "@/lib/visit-filter.mjs";

/** Visitor statistics, without the bot that opens one page every ten minutes. */
export default function AnalyticsClient() {
  return <Analytics beforeSend={event => isMoroccoBot({
    url: event.url, landing: performance.getEntriesByType("navigation")[0]?.name, referrer: document.referrer,
  }) ? null : event} />;
}
