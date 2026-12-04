"use client";

import Image from "next/image";
import { ResearchPicker } from "./ResearchPicker";
import { homeLeagueLogos } from "@/lib/home-competition";
import styles from "./CompetitionPicker.module.css";

const crests: Record<string, string> = {
  ...homeLeagueLogos,
  "Champions League": "/league-logos/champions-league.webp",
  "Europa League": "/league-logos/europa-league.webp",
  "Conference League": "/league-logos/conference-league.webp",
  "UEFA Super Cup": "/league-logos/uefa-super-cup.webp",
  "FA Cup": "/league-logos/fa-cup.webp",
  "Carabao Cup": "/league-logos/carabao-cup.webp",
  "DFB Pokal": "/league-logos/dfb-pokal.webp",
  "Coupe de France": "/league-logos/coupe-de-france.webp",
  "Coppa Italia": "/league-logos/coppa-italia.webp",
  "Copa del Rey": "/league-logos/copa-del-rey.webp",
};

function Crest({ name }: { name: string }) {
  const src = crests[name];
  if (src) return <span className={styles.crest} data-dark={name === "UEFA Super Cup" || undefined}>
    <Image unoptimized loading="eager" src={src} width={24} height={24} alt="" />
  </span>;
  return <span className={styles.collection} aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
    <path d="m3 7 9-4 9 4-9 4-9-4Zm0 5 9 4 9-4M3 17l9 4 9-4" strokeLinejoin="round" />
  </svg></span>;
}

type Props = { league: string; leagueValue: string; cups: string[]; value: string; onChange: (value: string) => void; label: string };

export function CompetitionPicker({ league, leagueValue, cups, value, onChange, label }: Props) {
  const options = [{ value: leagueValue, name: league }, { value: "all", name: "All covered competitions" },
    ...cups.map(name => ({ value: name, name }))];
  return <ResearchPicker label={label} caption="Competition" value={value} onChange={onChange}
    options={options.map(option => ({...option, icon: <Crest name={option.name}/>}))}/>;
}
