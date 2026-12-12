import type { TipPortrait } from "@/lib/tip-artwork-types";
import { smallTipPhoto } from "@/lib/small-tip-photo";
import PlayerPortrait from "./PlayerPortrait";
import PickPortrait from "./PickPortrait";
import styles from "./TipPortraits.module.css";

export default function TipPortraits({ playerName, portraits, size = "card", className = "" }: { playerName?: string | null; portraits?: TipPortrait[]; size?: "card" | "compact" | "hero"; className?: string }) {
  const pixels = size === "hero" ? 80 : size === "compact" ? 32 : 48;
  if (playerName?.trim()) {
    const player = portraits?.find(item => item.kind === "player");
    return <span className={styles.portraitGroup + " " + styles[size] + " " + className}>
      <span className={styles.portrait} title={playerName}>
        <PlayerPortrait name={playerName} src={smallTipPhoto(player?.src, pixels)} size={pixels}/>
      </span>
    </span>;
  }
  if (!portraits?.length) return null;
  return <span className={`${styles.portraitGroup} ${styles[size]} ${className}`}>
    {portraits.map((portrait, index) => <PickPortrait key={`${index}:${portrait.name}:${portrait.src}`} portrait={{ ...portrait, small: smallTipPhoto(portrait.src, pixels), smallFallback: smallTipPhoto(portrait.fallbackSrc, pixels) }} />)}
  </span>;
}
