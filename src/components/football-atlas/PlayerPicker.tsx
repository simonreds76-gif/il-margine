"use client";

import PlayerPortrait from "@/components/PlayerPortrait";
import { ResearchPicker } from "./ResearchPicker";
import styles from "./CompetitionPicker.module.css";

type Option = {value: string; name: string; image?: string | null; detail?: string};

function PlayerFace({name, image}: Pick<Option, "name" | "image">) {
  return <span className={styles.face} aria-hidden="true"><PlayerPortrait name={name} src={image} size={30}/></span>;
}

export function PlayerPicker({options, value, onChange, label, caption}: {
  options: Option[]; value: string; onChange: (value: string) => void; label: string; caption: string;
}) {
  const items = options.map(p => ({...p, icon: p.value ? <PlayerFace name={p.name} image={p.image}/> : null}));
  return <ResearchPicker options={items} value={value} onChange={onChange} label={label} caption={caption}/>;
}
