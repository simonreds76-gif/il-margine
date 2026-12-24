import Link from 'next/link';
import { toolStrip } from '@/lib/sport-tools.mjs';
import ToolEmblem, { type ToolEmblemName } from './ToolEmblem';
import styles from './AtlasEditionNav.module.css';

export type AtlasEdition = 'football' | 'managers' | 'tennis' | 'wta' | 'matchup';

/** The page's own sport in one strip, Matchday first. Same tiles as the calculators. Names, links and marks: src/lib/sport-tools.mjs. */
export default function AtlasEditionNav({ current }: { current: AtlasEdition }) {
  const items = toolStrip(current);
  return <nav className={styles.strip} aria-label={items[0].tool.sport === 'football' ? 'Football tools' : 'Tennis tools'} data-count={items.length}>
    {items.map(({ tool, label, href, here, lead }) => <Link key={tool.id} href={href} prefetch={false} aria-current={here ? 'page' : undefined} className={lead ? styles.lead : undefined}>
      <ToolEmblem small compact name={tool.mark as ToolEmblemName} className={styles.mark} />
      <span className={styles.name}>{label}{lead && <small>{tool.line}</small>}</span>
      {lead && <span className={styles.go} aria-hidden="true">See what’s on</span>}
    </Link>)}
  </nav>;
}
