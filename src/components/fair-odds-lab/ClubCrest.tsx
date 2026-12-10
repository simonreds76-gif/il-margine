"use client";

import { sitePhotoSource } from "@/lib/site-photo-source";
import { useState, type CSSProperties } from "react";
import styles from "./club-crest.module.css";

/** Letters only, so "SC Paderborn 07" reads SP. Drawn by CSS: it never joins the team name in the page text. */
function monogram(name: string) {
  return name.split(/\s+/).filter(word => /^\p{L}/u.test(word)).map(word => word[0]).slice(0, 3).join("").toUpperCase();
}

/**
 * A club crest as the club draws it: full colour, no tile and no frame, fitted to a square box so every
 * crest shares one optical size whatever its shape. `size` is the default box in px; a parent can set
 * --crest-size to resize it responsively. A club with no verified crest gets a plain monogram shield.
 */
export function ClubCrest({ src: image, name, size, eager = false, className }: {
  src: string | null | undefined; name: string; size: number; eager?: boolean; className?: string;
}) {
  const src = sitePhotoSource(image);
  const [failed, setFailed] = useState<string | null>(null);
  const box = { "--crest": size + "px" } as CSSProperties;
  const classes = (base: string) => className ? base + " " + className : base;
  if (!src || failed === src)
    return <span className={classes(styles.monogram)} style={box} data-crest="monogram" data-initials={monogram(name)} aria-hidden="true" />;
  // Thumbnails come in two widths; the browser takes the smaller one unless the screen needs the larger.
  const small = src.startsWith("/team-logos/thumbs-v1/") && src.endsWith(".webp") && !src.endsWith("-64.webp") ? src.replace(/\.webp$/, "-64.webp") : null;
  return <span className={classes(styles.crest)} style={box} data-crest="club">
    {/* eslint-disable-next-line @next/next/no-img-element */}
    <img src={src} srcSet={small ? `${small} 64w, ${src} 144w` : undefined} sizes={small ? size + "px" : undefined}
      alt="" width={size} height={size} decoding="async" loading={eager ? "eager" : "lazy"}
      ref={img => { if (img && img.complete && img.naturalWidth === 0) setFailed(src); }}
      onError={() => setFailed(src)} />
  </span>;
}
