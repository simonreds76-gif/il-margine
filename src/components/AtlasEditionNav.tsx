'use client';

import Link from 'next/link';
import { useId, useRef, useState, type KeyboardEvent } from 'react';
import ResearchIcon from './ResearchIcon';
import styles from './AtlasEditionNav.module.css';

import { researchTools, type ResearchTool } from './research-tools';
import { toolRow } from './sport-tools.mjs';

/** The three Return Atlas editions, and Matchup Lab with its own tennis neighbours. */
export type AtlasEdition = 'football' | 'managers' | 'tennis' | 'matchup';

// Labels, descriptions and URLs always come from research-tools.ts; nothing is restated here.
const tool = (id: ResearchTool) => researchTools.find(item => item.id === id)!;

type Tab = { id: ResearchTool; label: string; extra?: string };
const editions: Tab[] = [
  { id: 'football', label: 'Clubs' },
  { id: 'managers', label: 'Managers' },
  { id: 'tennis', label: 'Tennis', extra: ' players' },
];
const tennisTools: Tab[] = [
  { id: 'matchup', label: 'Matchup Lab' },
  { id: 'tennis', label: 'Players', extra: ' and returns' },
  { id: 'tennis-matchday', label: 'Matchday' },
];
const matchdayFor: Partial<Record<AtlasEdition, ResearchTool>> = { football: 'matchday', managers: 'matchday', tennis: 'tennis-matchday' };
const sports: { title: string; ids: ResearchTool[] }[] = [
  { title: 'Football', ids: ['matchday', 'football', 'managers', 'aerial'] },
  { title: 'Tennis', ids: ['tennis-matchday', 'tennis', 'matchup'] },
];
// A tool added to research-tools.ts later still appears, under "More", until it is given a sport.
const placed = new Set<ResearchTool>(sports.flatMap(sport => sport.ids));
const unplaced = researchTools.filter(item => !placed.has(item.id)).map(item => item.id);
const groups = unplaced.length ? [...sports, { title: 'More', ids: unplaced }] : sports;

export default function AtlasEditionNav({ current }: { current: AtlasEdition }) {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const panelId = useId();
  const nextTo = matchdayFor[current], matchday = nextTo && tool(nextTo), tabs = current === 'matchup' ? tennisTools : editions;

  // Escape closes the panel from anywhere in this navigation. Focus returns to the button only when
  // it would otherwise be lost inside the panel that is closing.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape' || !open) return;
    event.stopPropagation();
    const focusInPanel = panel.current?.contains(document.activeElement) ?? false;
    setOpen(false);
    if (focusInPanel) toggle.current?.focus();
  };

  // Tennis pages: the three tennis tools as cards, Matchday first. No football links and no menu to open.
  const cards = toolRow(current) as { id: ResearchTool; label: string; lead?: boolean; image?: string }[] | null;
  if (cards) return <div className={styles.shell}>
    <nav className={styles.tools} aria-label="Tennis tools">
      {cards.map(card => { const item = tool(card.id), here = current === card.id; return <Link key={card.id} href={item.href} prefetch={false}
        aria-current={here ? 'page' : undefined} className={card.lead ? styles.lead : undefined}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img className={styles.cardMark} src={card.image ?? item.image} alt="" width={40} height={40} decoding="async" />
        <span className={styles.cardText}><strong>{card.label}</strong><small>{item.description}</small></span>
        {card.lead && <span className={styles.cta}>See <span className={styles.ctaLong}>today’s </span>matches</span>}
      </Link>; })}
    </nav>
    <p className={styles.allTools}><Link href="/tools" prefetch={false}>All research tools</Link></p>
  </div>;

  return <div className={styles.shell} onKeyDown={onKeyDown}>
    <div className={styles.row}>
      <nav className={styles.editions} aria-label={current === 'matchup' ? 'Tennis tools' : 'Return Atlas editions'}>
        {tabs.map(edition => <Link key={edition.id} href={tool(edition.id).href} prefetch={false} aria-current={current === edition.id ? 'page' : undefined}>
          <ResearchIcon name={edition.id} className={styles.editionIcon}/>
          <span>{edition.label}{edition.extra && <span className={styles.extra}>{edition.extra}</span>}</span>
        </Link>)}
      </nav>
      <div className={styles.aside}>
        {matchday && <Link className={styles.matchday} href={matchday.href} prefetch={false}>
          <ResearchIcon name={matchday.id} className={styles.matchdayIcon}/>
          <span>{matchday.label}</span>
          <span className={styles.arrow} aria-hidden="true">→</span>
        </Link>}
        <button ref={toggle} type="button" className={styles.toggle} aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(value => !value)}>
          <span>All {researchTools.length} tools</span>
          <svg className={styles.chevron} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
        </button>
      </div>
    </div>
    {/* In the HTML at all times; the hidden attribute keeps closed links out of the tab order and the accessibility tree. */}
    <div ref={panel} id={panelId} className={styles.panel} hidden={!open}>
      <nav className={styles.groups} aria-label="All research tools">
        {groups.map((group, index) => <div key={group.title} className={styles.group}>
          <p id={`${panelId}-group-${index}`} className={styles.groupTitle}>{group.title}</p>
          <ul aria-labelledby={`${panelId}-group-${index}`}>
            {group.ids.map(id => { const item = tool(id); return <li key={id}>
              <Link href={item.href} prefetch={false} aria-current={current === id ? 'page' : undefined} onClick={() => setOpen(false)}>
                <ResearchIcon name={id} className={styles.toolIcon}/>
                <span><strong>{item.label}</strong><small>{item.description}</small></span>
              </Link>
            </li>; })}
          </ul>
        </div>)}
      </nav>
    </div>
  </div>;
}
