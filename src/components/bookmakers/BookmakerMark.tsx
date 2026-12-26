import Image from "next/image";
import { brandTiles } from "@/lib/bookmaker-tiles";
import { resolveBookmakerLogo } from "@/lib/bookmaker-logos";

const CODES: Record<string, string> = {
  bet365: "b3", williamhill: "wh", unibet: "un", betfred: "fr",
  ladbrokes: "ld", betvictor: "vc", betmgm: "kn", betmgmuk: "kn",
  boylesports: "by", "10bet": "oe", starsports: "s6", pricedup: "pup",
  betgoodwin: "g5", quinnbet: "qn", betway: "wa", coral: "ce",
  betahoy: "bah", bettom: "btt", ivybet: "ivb", skybet: "sk",
  paddypower: "pp", akbets: "akb",
};

// The comparison marks are see-through: brandTiles puts the brand colour behind them.
export default function BookmakerMark({ name }: { name: string }) {
  const key = name.toLowerCase().replace(/[^a-z0-9]/g, "");
  const src = key === "bwin" ? "/bookmakers/bwin.png" : key === "virginbet" ? "/bookmakers/virginbet.png" : ["betfairsportsbook", "betfairexchange"].includes(key) ? "/bookmakers/betfair-icon.png"
    : CODES[key] ? `/bookmakers/comparison/${CODES[key]}.svg` : resolveBookmakerLogo(name)?.paths[0] ?? null;
  const needsLightBackground = ["vc", "oe", "pup"].includes(CODES[key]);
  return <span className={`bookmaker-brand-mark flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/15 shadow-[0_3px_10px_rgba(0,0,0,.18)] ${needsLightBackground ? "p-0.5" : ""}`} style={{backgroundColor: brandTiles[key] ?? "#14212b"}} aria-hidden="true">
    {src ? <Image src={src} alt="" width={40} height={40} unoptimized className="h-10 w-10 object-contain" style={key === "888sport" ? { transform: "translateY(-7px) scale(1.9)" } : undefined} />
      : <span className="text-xs text-slate-300">{name.slice(0, 2)}</span>}
  </span>;
}
