"use client";

import Image from "next/image";
import { useState } from "react";
import { ResearchPicker } from "./ResearchPicker";
import styles from "./CompetitionPicker.module.css";

type Option = {value: string; name: string; image?: string | null; detail?: string};

function PlayerFace({name, image}: Pick<Option, "name" | "image">) {
  const [failed, setFailed] = useState<string | null>(null);
  const words = name.trim().split(/\s+/);
  return <span className={styles.face} aria-hidden="true">{image && image !== failed
    ? <Image unoptimized src={image} width={30} height={30} alt="" onError={() => setFailed(image)}/>
    : words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")}</span>;
}

export function PlayerPicker({options, value, onChange, label, caption}: {
  options: Option[]; value: string; onChange: (value: string) => void; label: string; caption: string;
}) {
  const items = options.map(p => ({...p, icon: p.value ? <PlayerFace name={p.name} image={p.image}/> : null}));
  return <ResearchPicker options={items} value={value} onChange={onChange} label={label} caption={caption}/>;
}
