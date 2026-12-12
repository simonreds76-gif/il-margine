"use client";

import { useState } from "react";
import { sitePhotoSource } from "@/lib/site-photo-source";

type Props = { name: string; src?: string | null; size: number };

export default function PlayerPortrait({name, src, size}: Props) {
  const [failed, setFailed] = useState<string | null>(null);
  const url = sitePhotoSource(src);
  if (url && url !== failed && url !== "/images/placeholder-player.svg") {
    // The identity endpoint already resizes the image. A failed request must never
    // try a second provider or an older portrait around a takedown.
    // eslint-disable-next-line @next/next/no-img-element
    return <img key={url} src={url} alt="" width={size} height={size}
      loading="lazy" decoding="async" onError={() => setFailed(url)} />;
  }
  const words = name.trim().split(/\s+/).filter(Boolean);
  const initials = [words[0], words.length > 1 && words.at(-1)]
    .map(word => word ? Array.from(word)[0] : "").join("").toUpperCase();
  if (!initials) return <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
    <path fill="currentColor" d="m13 7 4-2q3 4 6 0l4 2 8 6-5 7-4-3v17H14V17l-4 3-5-7Z"/>
  </svg>;
  return <span aria-hidden="true" className="inline-flex shrink-0 items-center justify-center rounded-full bg-slate-800 font-semibold text-slate-200"
    style={{width:size,height:size,maxWidth:"100%",maxHeight:"100%",fontSize:Math.round(size*.34)}}>{initials}</span>;
}
