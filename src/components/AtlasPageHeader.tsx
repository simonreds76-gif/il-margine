import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";
import styles from "./ResearchPage.module.css";
import "@/app/research-mobile.css";

import { sportTool } from "@/lib/sport-tools.mjs";
import AtlasEditionNav, { type AtlasEdition } from "./AtlasEditionNav";

// The words after "Return Atlas". Four pages share that name, so the title says which one this is.
const RECORDS: Partial<Record<AtlasEdition, string>> = { football: "Clubs", managers: "Managers", tennis: "Men’s tennis", wta: "Women’s tennis" };

/** Title, tool strip and description of the four Return Atlas pages and Matchup Lab. */
export default function AtlasPageHeader({ edition, description, children }: { edition: AtlasEdition; description: string; children?: ReactNode }) {
  const tool = sportTool(edition), record = RECORDS[edition];
  return <header className={styles.header}>
    <nav className={styles.breadcrumb} aria-label="Breadcrumb">
      <Link href="/" prefetch={false}>Home</Link><span aria-hidden="true">/</span>
      <Link href="/tools" prefetch={false}>Betting tools</Link><span aria-hidden="true">/</span>
      <span aria-current="page">{tool.title}</span>
    </nav>
    <div className={styles.identity}>
      <Image className={styles.mark} src={tool.image!} alt="" width={72} height={72} priority unoptimized />
      <h1 className={styles.title}>{record ? <>Return <span>Atlas</span> <em>{record}</em></> : <>Matchup <span>Lab</span></>}</h1>
    </div>
    <AtlasEditionNav current={edition} />
    <p className={styles.description}>{description}</p>
    {children}
  </header>;
}
