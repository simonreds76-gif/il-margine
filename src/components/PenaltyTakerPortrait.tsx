"use client";

import Image from "next/image";
import { useState } from "react";

/** Decorative portrait; the adjacent server-rendered name remains authoritative. */
export default function PenaltyTakerPortrait({ name, src, rank, size = "large" }: {
  name: string; src?: string | null; rank: number; size?: "small" | "medium" | "large" | "hero";
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const pixels = size === "small" ? 36 : size === "medium" ? 48 : size === "hero" ? 92 : 56;
  const valid = src && (/^\/team-logos\/[a-z0-9/-]+\.(?:png|webp)$/.test(src)
    || /^\/players\/football\/[a-z0-9-]+-[a-f0-9]{12}\.webp$/.test(src)
    || /^\/api\/img\/player\/IMP-\d{6}\/96\?v=[a-f0-9]+$/.test(src)
    || /^\/api\/penalty-portrait\/[a-z-]+\/[a-z0-9-]+\/[a-z0-9]+$/.test(src)) && failedSrc !== src;
  const initials = name.trim().split(/\s+/).filter(Boolean).map(word => Array.from(word)[0]).filter(Boolean);
  return <span aria-hidden="true" className={`relative inline-flex shrink-0 rounded-full border ${rank === 1 ? "border-emerald-300/40 bg-emerald-400/10" : "border-slate-600/60 bg-slate-800"}`} style={{ width: pixels, height: pixels }}>
    <span className="flex h-full w-full items-center justify-center overflow-hidden rounded-full">
      {valid ? <Image src={src} alt="" width={pixels} height={pixels} unoptimized loading="lazy" className={`h-full w-full object-contain ${src.startsWith("/team-logos/world-cup/") ? "p-[15%]" : "object-bottom"}`} onError={() => setFailedSrc(src)} />
        : <span className="text-xs font-semibold tracking-wide text-slate-300">{initials.length > 1 ? initials[0] + initials.at(-1) : initials[0] || "—"}</span>}
    </span>
    <span className={`absolute -bottom-1 -right-1 flex h-5 w-5 items-center justify-center rounded-full border-2 border-slate-900 text-[11px] font-bold tabular-nums ${rank === 1 ? "bg-emerald-300 text-slate-950" : "bg-slate-600 text-white"}`}>{rank}</span>
  </span>;
}
