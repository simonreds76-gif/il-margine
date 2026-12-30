"use client";
import Link from "next/link";
import Image from "next/image";
import { useSearchParams } from "next/navigation";
import styles from "./board.module.css";
import { CIRCUITS } from "./types";
import type { Circuit } from "./types";
import { boardUrl, playingDayUrl } from "./board-url";

export function TourSwitch({circuit,historyDay,archive,forward}:{circuit:Circuit;historyDay?:string;archive:boolean;forward?:true|string}) {
  const query=useSearchParams();
  const record=query.get("record");
  return <nav className={styles.circuit} aria-label="Tennis tour">
    {CIRCUITS.map(tour=>{
      const showRecord=!archive && !forward && (record==="30d" || record==="sent30");
      const href=forward ? playingDayUrl(tour,forward===true ? undefined : forward) : archive && tour==="ATP" ? "/drop-shot-desk?tour=atp&view=archive"
        : boardUrl(tour, historyDay, showRecord ? record : null);
      return <Link key={tour} prefetch={false} aria-current={circuit===tour?"page":undefined}
        href={href+(showRecord?"#big-drop-returns":"")}>
        <span className={styles.tourBadge} data-tour={tour}>{tour==="ITF" ? "ITF"
          : <Image unoptimized width={58} height={24} src={tour==="ATP"?"/icons/drop-shot-desk/atp-tour.png":"/icons/drop-shot-desk/wta-tour.svg"} alt={tour}/>}</span>
        <small className={styles.tourNote}>{tour==="ATP"?"incl. Challenger":tour==="WTA"?"incl. WTA 125":"men and women"}</small>
      </Link>;
    })}
  </nav>;
}
