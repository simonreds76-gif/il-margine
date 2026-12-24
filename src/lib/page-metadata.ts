import type { Metadata } from "next";
import { BASE_URL } from "@/lib/config";

/** One canonical, one description, the same share card everywhere. `title` is shown exactly as written. */
export function pageMetadata({ path, title, description }: { path: string; title: string; description: string }): Metadata {
  const url = `${BASE_URL}${path}`, images = [{ url: "/brand/20260913/social.png", width: 1200, height: 630, alt: "Il Margine" }];
  return {
    title: { absolute: title }, description, alternates: { canonical: url }, robots: { index: true, follow: true },
    openGraph: { type: "website", locale: "en_GB", siteName: "Il Margine", title, description, url, images },
    twitter: { card: "summary_large_image", title, description, images: ["/brand/20260913/social.png"] },
  };
}
