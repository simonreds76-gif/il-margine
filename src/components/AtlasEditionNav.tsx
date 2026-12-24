import Link from 'next/link';
import styles from './AtlasEditionNav.module.css';

import { researchTools, type ResearchTool } from './research-tools';
import { sportOf, toolRow } from './sport-tools.mjs';

/** The Atlas pages that carry the tool cards: the three Return Atlas editions and Matchup Lab. */
export type AtlasEdition = 'football' | 'managers' | 'tennis' | 'matchup';

// Links, pictures and descriptions always come from research-tools.ts; nothing is restated here.
const tool = (id: ResearchTool) => researchTools.find(item => item.id === id)!;
const titles = { football: 'Football tools', tennis: 'Tennis tools' };

/**
 * The page's own sport as cards, Matchday first with the one button. No other sport's links and no menu to open:
 * the site menu and the Research tools page hold everything else.
 */
export default function AtlasEditionNav({ current }: { current: AtlasEdition }) {
  const cards = toolRow(current) as { id: ResearchTool; label: string; lead?: boolean }[], sport = sportOf(current)!;
  return <div className={styles.shell}>
    <nav className={styles.tools} aria-label={titles[sport]} data-count={cards.length}>
      {cards.map(card => { const item = tool(card.id), here = current === card.id; return <Link key={card.id} href={item.href} prefetch={false}
        aria-current={here ? 'page' : undefined} className={card.lead ? styles.lead : undefined}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img className={styles.cardMark} src={item.image} alt="" width={40} height={40} decoding="async" />
        <span className={styles.cardText}><strong>{card.label}</strong><small>{item.description}</small></span>
        {card.lead && <span className={styles.cta}>See what’s on</span>}
      </Link>; })}
    </nav>
    <p className={styles.allTools}><Link href="/tools" prefetch={false}>All research tools</Link></p>
  </div>;
}
