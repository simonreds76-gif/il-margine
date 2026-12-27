import Image from "next/image";
import { useId } from "react";
import { smallMarks } from "./small-marks";
import "./tool-emblem.css";

export type ToolEmblemName = "aerial" | "matchday" | "tennis-matchday" | "managers" | "rules" | "matchup" | "price" | "football-price" | "handicap" | "corner" | "free-kick" | "margin" | "tennis" | "football" | "lab" | "penalty" | "kelly" | "returns" | "guide" | "record" | "closing" | "tools" | "players" | "faq" | "contact" | "method" | "safer" | "cookies";

const artwork: Partial<Record<ToolEmblemName, string>> = {
  matchday: "/football-atlas/matchday/mark-v1.svg",
  "tennis-matchday": "/tennis-matchday/mark-v2.svg",
  managers: "/manager-atlas/mark-v2.svg",
  aerial: "/aerial/mark.webp",
  matchup: "/tennis-matchup/court-v1.webp",
  margin: "/brand/mind-the-margin-roundel-v1.webp",
  tennis: "/images/tools/tennis-v1.webp",
  football: "/images/tools/football-v1.webp",
  penalty: "/images/tools/penalty-v1.webp",
};

export function emblemForHref(href: string): ToolEmblemName {
  if (href.includes("tennis-matchday")) return "tennis-matchday";
  if (href.includes("football-atlas/fixtures")) return "matchday";
  if (href.includes("manager-atlas")) return "managers";
  if (href.includes("tennis-retirement")) return "rules";
  if (href === "/faq") return "faq";
  if (href === "/contact") return "contact";
  if (href === "/the-edge" || href.includes("odds-value")) return "method";
  if (href.includes("fair-odds-lab-explained") || href.includes("calculator/no-vig")) return "price";
  if (href.includes("tennis-tips")) return "tennis";
  if (href.includes("player-props")) return "football";
  if (href.includes("fair-odds-lab/aerial")) return "aerial";
  if (href.includes("tennis-matchup")) return "matchup";
  if (href.includes("corner-takers")) return "corner";
  if (href.includes("free-kick")) return "free-kick";
  if (href.includes("penalty")) return "penalty";
  if (href.includes("football-atlas")) return "football";
  if (href.includes("return-atlas/players")) return "players";
  if (href.includes("return-atlas") || href.includes("clay-season") || href.includes("tennis-retirement")) return "tennis";
  if (href.includes("bookmakers")) return "margin";
  if (href.includes("calculator/football")) return "football-price";
  if (href.includes("asian-handicap")) return "handicap";
  if (href.includes("kelly")) return "kelly";
  if (href.includes("closing")) return "closing";
  if (href.includes("track-record")) return "record";
  if (href.includes("fair-odds-lab")) return "lab";
  if (href.includes("calculator/returns")) return "returns";
  if (href === "/calculator" || href === "/tools") return "tools";
  return "guide";
}

const compactArtwork: Partial<Record<ToolEmblemName, string>> = {
  aerial: "/images/tools/compact/aerial-v1.webp",
  football: "/images/tools/compact/football-v1.webp",
  tennis: "/images/tools/compact/tennis-v1.webp",
};

/** Decorative artwork: the adjacent live heading supplies the link's accessible name. */
export default function ToolEmblem({ name, className = "", compact = false, small = false }: { name: ToolEmblemName; className?: string; compact?: boolean; /** Shown at about 50px or less: use the bold mark, not the illustration. */ small?: boolean }) {
  const id = `tool-${useId().replaceAll(":", "")}`;
  const mint = `url(#${id}-mint)`;
  const white = `url(#${id}-white)`;
  const ink = "#102b32";
  const mark = small ? smallMarks[name] : undefined;
  const src = mark ? undefined : (compact ? compactArtwork[name] : undefined) ?? artwork[name];
  return <span className={`tool-emblem tool-emblem--${name} ${className}`} aria-hidden="true">
    {src ? <Image src={src} width={320} height={320} alt="" unoptimized /> : <svg viewBox="0 0 120 120" fill="none" focusable="false">
      <defs><linearGradient id={`${id}-mint`} x1="22" y1="10" x2="96" y2="110" gradientUnits="userSpaceOnUse"><stop stopColor="#c3ffe7" /><stop offset=".5" stopColor="#63d8af" /><stop offset="1" stopColor="#218466" /></linearGradient><linearGradient id={`${id}-white`} x1="20" y1="12" x2="105" y2="108" gradientUnits="userSpaceOnUse"><stop stopColor="#fff" /><stop offset="1" stopColor="#a7c3ce" /></linearGradient></defs>
      <g strokeLinecap="round" strokeLinejoin="round">{mark?.(mint)}
        {name === "rules" && <><path d="M16 17h60l20 20v66H16Z" fill={white}/><path d="M76 17v20h20" fill={mint}/><path d="M30 36h28M30 50h42M30 64h23" stroke={ink} strokeWidth="5"/><circle cx="82" cy="82" r="25" fill={mint} stroke={ink} strokeWidth="3"/><path d="M67 62c16 9 16 31 0 40M97 62c-16 9-16 31 0 40" stroke={white} strokeWidth="4"/></>}
        {name === "players" && <><rect x="38" y="9" width="66" height="88" rx="12" fill={mint} transform="rotate(8 71 53)" /><rect x="16" y="15" width="70" height="94" rx="12" fill={white} /><rect x="23" y="22" width="56" height="54" rx="7" fill={ink} /><circle cx="51" cy="44" r="12" fill={white} /><path d="M39.500 41q11.500-5 23 0" stroke="#3fbf92" strokeWidth="5" strokeLinecap="butt" /><path d="M29 76c1-20 43-20 44 0Z" fill={mint} /><path d="M27 92h48" stroke="#8aa3a8" strokeWidth="4" /><path d="M37 92h24" stroke={ink} strokeWidth="8" /><circle cx="68" cy="92" r="6.500" fill="#2fae80" stroke="#fff" strokeWidth="2.500" /></>}
        {name === "price" && <><path d="M56 64L94.0 48.6A41 41 0 1 1 64.5 23.9Z" fill={white} /><path d="M56 64L94.0 48.6A41 41 0 0 1 36.8 100.2Z" fill={mint} /><path d="M66 52L74.5 11.9A41 41 0 0 1 104.0 36.6Z" fill="#eac77b" /></>}
        {name === "football-price" && <><rect x="8" y="26" width="32" height="50" rx="9" fill={white} /><rect x="44" y="26" width="32" height="50" rx="9" fill={mint} /><rect x="80" y="26" width="32" height="50" rx="9" fill={white} /><path d="m19 43 6-5v26M53 41l14 20m0-20L53 61M89 45c1-10 15-9 14 1-1 6-8 10-14 17h15" stroke={ink} strokeWidth="5.500" /><path d="M12 88v7h60v-7" stroke="#eac77b" strokeWidth="5" /></>}
        {name === "corner" && <><path d="M12 106h96" stroke="#76939f" strokeWidth="5" /><path d="M36 106a40 40 0 0 1 40-40" stroke="#76939f" strokeWidth="5" fill="none" transform="matrix(-1 0 0 1 112 0)" /><path d="M36 106V16" stroke={white} strokeWidth="8" strokeLinecap="round" /><path d="M40 18 88 34 40 52Z" fill={mint} /><circle cx="82" cy="90" r="16" fill="#eac77b" /><path d="m82 81 8 6-3 9H77l-3-9Z" fill={ink} /></>}
        {name === "free-kick" && <><path d="M10 106h100" stroke="#76939f" strokeWidth="5" />{[62, 80, 98].map(x => <g key={x}><circle cx={x} cy="48" r="8" fill={mint} /><rect x={x - 8} y="59" width="16" height="44" rx="6" fill={mint} /></g>)}<path d="M26 74C34 34 60 14 100 18" stroke={white} strokeWidth="6" strokeLinecap="round" strokeDasharray="3 12" fill="none" /><circle cx="26" cy="88" r="16" fill="#eac77b" /><path d="m26 79 8 6-3 9H21l-3-9Z" fill={ink} /></>}
        {name === "handicap" && <><path d="M10 104h100" stroke="#76939f" strokeWidth="5" /><rect x="16" y="58" width="38" height="44" rx="8" fill={white} /><rect x="66" y="28" width="38" height="74" rx="8" fill={mint} /><path d="M26 80h18" stroke={ink} strokeWidth="7" /><path d="M76 65h18m-9-9v18" stroke={ink} strokeWidth="7" /><circle cx="35" cy="34" r="17" fill="#eac77b" /><path d="m35 25 8 6-3 9H30l-3-9Z" fill={ink} /></>}
        {name === "lab" && <><path d="M47 13h28m-22 0v34L24 91c-5 8 0 16 9 16h54c9 0 14-8 9-16L69 47V13" stroke={white} strokeWidth="7" /><path d="m43 72-13 22c-2 4 0 7 5 7h49c5 0 7-3 5-7L76 72c-13-8-20 9-33 0Z" fill={mint} /><circle cx="55" cy="89" r="5" fill={ink} /><circle cx="69" cy="81" r="3" fill={ink} /><circle cx="60" cy="60" r="4" fill={mint} /><circle cx="86" cy="33" r="5" fill={mint} /></>}
        {name === "kelly" && <><g stroke={ink} strokeWidth="3"><path d="M20 88v11c0 8 17 14 38 14s38-6 38-14V88Z" fill={white} /><ellipse cx="58" cy="88" rx="38" ry="14" fill={white} /><path d="M20 72v11c0 8 17 14 38 14s38-6 38-14V72Z" fill={white} /><ellipse cx="58" cy="72" rx="38" ry="14" fill={white} /><path d="M32 23v11c0 8 17 14 38 14s38-6 38-14V23Z" fill={mint} /><ellipse cx="70" cy="23" rx="38" ry="14" fill={mint} /></g><path d="M36 89v10m22-6v11m22-15v10" stroke={ink} strokeWidth="4" /><ellipse cx="70" cy="23" rx="20" ry="6" stroke={ink} strokeWidth="3" /></>}
        {name === "returns" && <><path d="M12 80 108 14v84Z" fill={mint} opacity=".28" /><path d="M12 80 108 32v46Z" fill={mint} opacity=".55" /><path d="M12 106h96" stroke="#76939f" strokeWidth="4" strokeDasharray="2 9" /><path d="m12 80 17-12 13 5 16-17 14 6 15-16 19-2" stroke={white} strokeWidth="6" /><circle cx="106" cy="44" r="8" fill="#fff" stroke={ink} strokeWidth="3" /></>}
        {name === "guide" && <><path d="M60 30C46 18 26 16 8 20v72c18-4 38-2 52 10 14-12 34-14 52-10V20c-18-4-38-2-52 10Z" fill={white} /><path d="M60 30v72" stroke={ink} strokeWidth="4" /><path d="M20 40c10-1 19 0 28 4M20 56c10-1 19 0 28 4M72 60c9-4 18-5 28-4" stroke={ink} strokeWidth="5" /><path d="M78 18v32l9-8 9 7V17c-6-1-12-1-18 1Z" fill={mint} /></>}
        {name === "record" && <><rect x="18" y="14" width="84" height="98" rx="12" fill={white} /><rect x="42" y="6" width="36" height="18" rx="7" fill={mint} stroke={ink} strokeWidth="3" /><path d="M58 45h30M58 68h30M58 91h30" stroke={ink} strokeWidth="6" /><path d="m30 45 6 6 11-13M30 68l6 6 11-13" stroke="#2f9c78" strokeWidth="6" /><path d="m32 85 12 12m0-12L32 97" stroke="#d58a3a" strokeWidth="6" /></>}
        {name === "closing" && <><path d="M48 10h20v10H48ZM92 25l8 8" stroke={white} strokeWidth="8" /><circle cx="58" cy="66" r="44" fill={white} /><circle cx="58" cy="66" r="33" fill={ink} /><path d="M58 66V33a33 33 0 0 1 28 50Z" fill={mint} /><path d="M58 42v24l18 11" stroke="#fff" strokeWidth="6" /></>}
        {name === "tools" && <><rect x="20" y="8" width="80" height="104" rx="15" fill={white} /><rect x="30" y="19" width="60" height="24" rx="6" fill={ink} /><path d="M62 31h18" stroke="#a4f3d6" strokeWidth="6" /><g fill="#5d7f88"><rect x="30" y="52" width="16" height="14" rx="4" /><rect x="52" y="52" width="16" height="14" rx="4" /><rect x="30" y="70" width="16" height="14" rx="4" /><rect x="52" y="70" width="16" height="14" rx="4" /><rect x="30" y="88" width="38" height="14" rx="4" /></g><rect x="74" y="52" width="16" height="50" rx="5" fill={mint} /></>}
        {name === "faq" && <><path d="M62 44h40a10 10 0 0 1 10 10v30a10 10 0 0 1-10 10h-2v14L84 94H62Z" fill={white} /><path d="M18 10h58a12 12 0 0 1 12 12v42a12 12 0 0 1-12 12H40L22 92V76h-4A12 12 0 0 1 6 64V22a12 12 0 0 1 12-12Z" fill={mint} stroke={ink} strokeWidth="3" /><path d="M36 34c0-15 23-14 23 0 0 9-12 9-12 17" stroke={ink} strokeWidth="7" /><circle cx="47" cy="62" r="4.500" fill={ink} /></>}
        {name === "contact" && <><rect x="8" y="24" width="104" height="76" rx="12" fill={white} /><path d="M12 30 60 68l48-38" fill={mint} stroke={ink} strokeWidth="4" /><path d="m12 94 32-30m64 30L76 64" stroke={ink} strokeWidth="4" /></>}
        {name === "method" && <><path d="M60 18v82M36 104h48" stroke={white} strokeWidth="9" /><path d="M20 36h80" stroke={white} strokeWidth="8" /><path d="m22 38-14 34h28ZM98 38 84 72h28Z" stroke="#76939f" strokeWidth="3" /><path d="M4 72h36c-2 20-34 20-36 0Z" fill={mint} /><path d="M80 72h36c-2 20-34 20-36 0Z" fill="#eac77b" /><circle cx="60" cy="18" r="9" fill={mint} stroke={ink} strokeWidth="3" /></>}
        {name === "cookies" && <><path d="M62 10a50 50 0 1 0 48 56c-10 3-19-3-21-12-13 2-22-8-19-20-8-4-11-14-8-24Z" fill="#eac77b" /><g fill={ink}><circle cx="42" cy="44" r="7" /><circle cx="36" cy="74" r="6" /><circle cx="62" cy="66" r="7" /><circle cx="62" cy="92" r="6" /><circle cx="86" cy="80" r="6" /></g><circle cx="90" cy="24" r="7" fill={mint} /><circle cx="106" cy="42" r="5" fill={mint} /></>}
        {name === "safer" && <><path d="M60 8 104 24v36c0 26-19 42-44 52C35 102 16 86 16 60V24Z" fill={white} /><path d="M60 21 92 33v27c0 19-13 30-32 39Z" fill={mint} /><path d="m40 60 14 15 27-31" stroke={ink} strokeWidth="9" /></>}
      </g>
    </svg>}
  </span>;
}

