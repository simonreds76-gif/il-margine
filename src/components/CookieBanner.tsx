"use client";

import { useSyncExternalStore } from "react";
import { usePathname } from "next/navigation";
import Script from "next/script";
import GoogleAnalyticsRouteTracker from "./GoogleAnalyticsRouteTracker";
import AiReferralTracker from "./AiReferralTracker";
import { readConsentSnapshot, readServerConsentSnapshot, saveConsent, subscribeToConsent } from "@/lib/cookie-consent";

declare global {
  interface Window {
    dataLayer?: unknown[];
    gtag?: (command: string, a?: string, b?: Record<string, unknown>) => void;
  }
}

interface Props {
  measurementId: string;
}

const POLICY_PATHS = ["/cookies-policy", "/privacy-policy"];
// Our own pages: never ask, never count our own visits.
const PRIVATE_PATHS = /^\/(model-monitor|admin|dev|ops)(\/|$)/;
// One style for both. UK rules: saying no must be as easy and as visible as saying yes.
const CHOICE = "min-h-11 flex-1 rounded-lg border border-emerald-400/60 bg-[#173b2f] px-4 py-2 text-sm font-semibold text-white hover:border-emerald-300 hover:bg-[#1d4a3b] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#111a20]";

export default function CookieBanner({ measurementId }: Props) {
  const pathname = usePathname();
  const consent = useSyncExternalStore(subscribeToConsent, readConsentSnapshot, readServerConsentSnapshot);

  const isPolicyPage = pathname && POLICY_PATHS.some((p) => pathname.startsWith(p));

  const accept = () => saveConsent("accepted");
  const reject = () => saveConsent("rejected");

  if (!measurementId || (pathname && PRIVATE_PATHS.test(pathname))) return null;

  if (consent === "accepted") {
    return (
      <>
        {measurementId && (
          <>
            <Script
              src={`https://www.googletagmanager.com/gtag/js?id=${measurementId}`}
              strategy="afterInteractive"
            />
            <Script id="ga-config" strategy="afterInteractive">
              {`window.dataLayer = window.dataLayer || []; function gtag(){dataLayer.push(arguments);} gtag('js', new Date()); gtag('config', '${measurementId}', { allow_google_signals: false, allow_ad_personalization_signals: false });`}
            </Script>
            <GoogleAnalyticsRouteTracker measurementId={measurementId} />
            <AiReferralTracker />
          </>
        )}
      </>
    );
  }

  if (consent === "rejected") {
    // Remember either choice. Analytics load only after an explicit acceptance.
    return null;
  }

  // On policy pages, never block — let the user read the policy before deciding.
  if (isPolicyPage) return null;

  // Both choices persist; only Accept loads analytics.
  return (
    <div
      data-consent-banner
      className="pointer-events-none fixed inset-x-0 bottom-0 z-[100] flex justify-center px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:justify-end sm:px-5 sm:pb-5"
      role="region"
      aria-labelledby="cookie-consent-title"
    >
      <div className="pointer-events-auto w-full max-w-[420px] rounded-2xl border border-[#3a5560] bg-[#111a20] p-4 shadow-2xl">
        <h2 id="cookie-consent-title" className="text-base font-semibold leading-snug text-white">Help us improve Il Margine?</h2>
        <p className="mt-1 text-sm leading-snug text-slate-300">
          We use Google Analytics cookies to see which pages people use, never for ads.{" "}
          <a href="/cookies-policy" target="_blank" rel="noopener noreferrer" className="text-emerald-400 underline hover:text-emerald-300">
            Details
          </a>
        </p>
        <div className="mt-3 flex gap-3">
          <button type="button" onClick={accept} aria-label="Yes, allow Google Analytics cookies" className={CHOICE}>Yes, allow</button>
          <button type="button" onClick={reject} aria-label="No, thanks. Decline Google Analytics cookies" className={CHOICE}>No, thanks</button>
        </div>
      </div>
    </div>
  );
}
