"use client";

import Image from "next/image";
import Link from "next/link";
import type { CSSProperties } from "react";
import { ClubCrest } from "./ClubCrest";
import { ScorerPriceBadge } from "./ScorerPriceBadge";
import type { ScorerProfile } from "./scorer-comparison";
import { pitchRows } from "./pitch-layout";
import { pitchLabels } from "./pitch-names";
import styles from "./tactical-pitch.module.css";

export type PitchPlayer = ScorerProfile & {
  name: string; image: string | null; number: string | number | null; role: string | null;
  row: number | null; slot: number | null; href?: string | null;
  /** Reported formation line when no row/slot pair exists. Display only. */
  line?: number | null;
  penaltyGuideHref?: string | null;
  penaltyGuideRank?: number | null;
};
export type PitchSide = {
  name: string; formation: string | null; crest: string | null;
  players: PitchPlayer[]; status: string; observedAt: string | null;
};

export function PitchKey() {
  return <ul className={styles.pitchKey} aria-label="How to read the line-ups">
    <li><strong className={styles.bookKey}>UK bookmaker price</strong> above each player</li>
    <li><strong className={styles.fairKey}>Our fair</strong> below the name</li>
    <li><span className={styles.evKey}>+/−%</span> EV, shown only for a current comparison</li>
    <li><i>P</i> first-choice penalty taker · <i>P2</i> highest listed taker starting</li>
  </ul>;
}

/** The label drawn under each shirt. One rule for the whole XI; the full name stays on the control and its tooltip. */
function labelsFor(team: PitchSide) {
  const labels = pitchLabels(team.players.map(p => p.name));
  return new Map(team.players.map((p, i) => [p.name, labels[i]]));
}

function FieldLines() {
  return <svg className={styles.lines} viewBox="0 0 500 540" preserveAspectRatio="none" aria-hidden="true">
    <g fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M10 10h480v520H10zM10 270h480"/>
      <circle cx="250" cy="270" r="51"/><circle cx="250" cy="270" r="2.2" fill="currentColor"/>
      <path d="M109 10v83h282V10M188 10v31h124V10M109 530v-83h282v83M188 530v-31h124v31M210 93q40 32 80 0M210 447q40-32 80 0"/>
      <circle cx="250" cy="67" r="2" fill="currentColor"/><circle cx="250" cy="473" r="2" fill="currentColor"/>
      <path d="M10 20q10 0 10-10m460 0q0 10 10 10m0 500q-10 0-10 10m-460 0q0-10-10-10"/>
    </g></svg>;
}

export function hasPitchPositions(team: PitchSide) {
  const counts = team.formation?.split("-").map(Number);
  if (!counts || counts.length < 2 || counts.some(n => !Number.isInteger(n) || n < 1 || n > 6) ||
      counts.reduce((a,b)=>a+b,0) !== 10 || team.players.length !== 11) return false;
  return [1,...counts].every((n,i) => {
    const group = team.players.filter(p => p.row === i - 1);
    return group.length === n && new Set(group.map(p => p.slot)).size === n && group.every(p => p.slot !== null && Number.isInteger(p.slot) && p.slot >= 0 && p.slot < n);
  });
}

function TeamCaption({team,side}: {team:PitchSide;side:number}) {
  const asOf = team.observedAt && Number.isFinite(Date.parse(team.observedAt)) ? new Intl.DateTimeFormat("en-GB", {day:"numeric",month:"short",hour:"2-digit",minute:"2-digit",timeZone:"Europe/London"}).format(new Date(team.observedAt)) : null;
  return <header className={styles.cap} data-side={side}>
    <ClubCrest src={team.crest} name={team.name} size={40}/>
    <div><span className={styles.xiLabel}>{side===0 ? "Home XI" : "Away XI"}</span><h3>{team.name}</h3></div>
    <div className={styles.scheme}><strong>{team.formation || "XI"}</strong>
      <small>{team.status === "confirmed" ? "Confirmed" : team.status === "expected" ? "Expected" : "Pending"}</small></div>
    {asOf && <time dateTime={team.observedAt!}>{asOf} UK</time>}
  </header>;
}

function PlayerToken({player:p,label}: {player:PitchPlayer;label:string}) {
  return <><span className={styles.token}>{p.image ? <Image unoptimized src={p.image} width={48} height={48} alt=""/> :
    <svg viewBox="0 0 40 40" aria-hidden="true"><path fill="currentColor" d="m13 7 4-2q3 4 6 0l4 2 8 6-5 7-4-3v17H14V17l-4 3-5-7Z"/></svg>}
    {p.number != null && p.number!=="" && <i>{p.number}</i>}</span>
    <span className={styles.name}>{label}</span></>;
}

/** Only an exact identity match against the published guide earns a mark. P = first choice; P2/P3 = highest listed taker starting. */
function PenaltyBadge({ player }: { player: PitchPlayer }) {
  const rank = player.penaltyGuideRank;
  const penalty = rank === 1 ? "First choice in the club penalty guide" :
    rank === 2 || rank === 3 ? `Highest listed taker in this XI · choice ${rank} in the club penalty guide` : null;
  return penalty && player.penaltyGuideHref ? <Link className={styles.penalty} prefetch={false} href={player.penaltyGuideHref}
    title={penalty} aria-label={`${player.name}, ${penalty}. Open penalty guide`}>P{rank !== 1 && <small>{rank}</small>}</Link> : null;
}

type Choose = { selected?: string; onPlayer?: (name: string) => void };

function PitchPlayerCell({ player: p, label: shown, selected, onPlayer }: { player: PitchPlayer; label: string } & Choose) {
  const content = <PlayerToken player={p} label={shown}/>;
  const label = [p.name, p.role].filter(Boolean).join(" · ");
  return <ScorerPriceBadge player={p}>
    <div className={styles.playerActions}>{onPlayer ? <button type="button" className={styles.marker} data-selected={selected===p.name} aria-pressed={selected===p.name}
      aria-label={p.name} title={label} onClick={()=>onPlayer(p.name)}>{content}</button> :
      p.href ? <Link className={styles.marker} prefetch={false} href={p.href} aria-label={p.name} title={label}>{content}</Link> :
      <span className={styles.marker} title={label}>{content}</span>}<PenaltyBadge player={p}/></div>
  </ScorerPriceBadge>;
}

/** Home on the left (top on a phone), away on the right. A shared pitch needs reported positions for both XIs. */
export function FixturePitch({teams,selected,onPlayer}: {teams:PitchSide[]; selected?: {side:number; name:string} | null; onPlayer:(s:number,name:string)=>void}) {
  if (teams.length !== 2 || !teams.every(hasPitchPositions)) return <div className={styles.separate}>
    {teams.map((team,side)=><TacticalPitch key={team.name} {...{team,side}} selected={selected?.side===side ? selected.name : undefined} onPlayer={name=>onPlayer(side,name)}/>)}
  </div>;
  return <div className={styles.pair} aria-label="Tactical line-ups">
    <div className={styles.captions}>{teams.map((team,side)=><TeamCaption key={team.name} {...{team,side}}/>)}</div>
    <div className={styles.sharedField} data-pitch="shared" style={{
      "--depth-steps": Math.max(...teams.map(team => team.formation!.split("-").length)),
      "--widest-rank": Math.max(...teams.flatMap(team => team.formation!.split("-").map(Number))),
    } as CSSProperties}>
      <div aria-hidden="true" className={styles.touchlines}><div/><i/><div/></div>
      {teams.map((team,side)=>{
        const counts=[1,...team.formation!.split("-").map(Number)];
        const labels=labelsFor(team);
        return team.players.map(p=>{
          const line=p.row!+1;
          const depth=5.5 + 38.5*line/(counts.length-1);
          const across=50 + (p.slot! - (counts[line]-1)/2)*Math.min(78/(Math.max(2,counts[line])-1),29);
          // The left flank is near the top when attacking right, and near the bottom when attacking left.
          const w=side===0?across:100-across;
          const phoneCell = Math.min(20, 78 / Math.max(1, counts[line] - 1) - 0.5);
          const style={"--depth":(side===0?depth:100-depth)+"%","--width":w+"%","--phone-width":(100-w)+"%","--phone-cell":phoneCell+"%"} as CSSProperties;
          const chosen=selected?.side===side && selected.name===p.name;
          return <div key={side+p.name} className={styles.placed} data-side={side} style={style} data-selected={chosen}>
            <PitchPlayerCell player={p} label={labels.get(p.name) ?? p.name} selected={chosen ? p.name : undefined} onPlayer={name=>onPlayer(side,name)}/>
          </div>;
        });
      })}
    </div>
  </div>;
}

export function TacticalPitch({team, side, selected, onPlayer, compact = false,unplacedLabel}: {
  team:PitchSide; side:number; compact?:boolean; unplacedLabel?:string;
} & Choose) {
  const { layout, rows, unknown } = pitchRows(team.formation, team.players);
  const labels = labelsFor(team);
  const note = layout === "positioned" ? null : layout === "lines" ? "Formation lines as reported. Side-to-side order is not positional." :
    unplacedLabel ?? "Formation not reported. Players are grouped by their listed position.";
  return <article data-side={side} className={styles.board} data-compact={compact} aria-label={team.name+" lineup"}>
    <TeamCaption {...{team,side}}/>
    {team.players.length === 0 ? <p className={styles.missing}>Starting line-up pending.</p> : <>
      {note && <p className={styles.missing}>{note}</p>}
      {rows.length > 0 && <div className={styles.field} data-pitch={layout} style={{"--pitch-rows":rows.length} as CSSProperties}>
        <FieldLines/>
        {rows.map((row,i) => <ul key={i} className={styles.row} aria-label={row.label || undefined}>
          {row.players.map(p => <li key={p.name} className={styles.pinSingle}>
            <PitchPlayerCell player={p} label={labels.get(p.name) ?? p.name} selected={selected} onPlayer={onPlayer}/>
          </li>)}</ul>)}
      </div>}
      {unknown.length > 0 && <div className={styles.unplaced} data-pitch="unplaced">
        <p className={styles.missing}>Position not reported</p>
        <ul className={styles.list}>{unknown.map(p => <li key={p.name} className={styles.pinSingle}>
          <PitchPlayerCell player={p} label={labels.get(p.name) ?? p.name} selected={selected} onPlayer={onPlayer}/></li>)}</ul>
      </div>}
    </>}
  </article>;
}
