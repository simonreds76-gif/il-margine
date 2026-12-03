"use client";

import Image from "next/image";
import Link from "next/link";
import type { CSSProperties } from "react";
import { ScorerPriceBadge } from "./ScorerPriceBadge";
import { reviewEvPercent, type ScorerProfile } from "./scorer-comparison";
import styles from "./tactical-pitch.module.css";

export type PitchPlayer = ScorerProfile & {
  name: string; image: string | null; number: string | number | null; role: string | null;
  row: number | null; slot: number | null; href?: string | null;
  penaltyGuideHref?: string | null;
  penaltyGuideRank?: number | null;
};
export type PitchSide = {
  name: string; formation: string | null; crest: string | null;
  players: PitchPlayer[]; status: string; observedAt: string | null;
};

export function PitchKey() {
  return <div className={styles.pitchKey} aria-label="Lineup symbols">
    <span>Anytime goalscorer · <strong className={styles.bookKey}>Bookmaker odds</strong> / <strong className={styles.fairKey}>Our fair odds</strong>. ⚠ marks estimated EV of +{reviewEvPercent}% or more.</span>
    <span className={styles.flagKey}>Check the odds or player history. Tap the price for details.</span>
    <span><i>P</i> Penalty taker in this XI</span>
  </div>;
}

function shortName(name: string) {
  const parts = name.trim().split(/\s+/);
  return parts.length < 2 ? name : parts.slice(parts.length > 2 && /^(?:de|van|di|von|da|le|del)$/i.test(parts.at(-2)!) ? -2 : -1).join(" ");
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
    {team.crest && <Image unoptimized width={32} height={32} src={team.crest} alt=""/>}
    <div><span className={styles.xiLabel}>{side===0 ? "Home XI" : "Away XI"}</span><h3>{team.name}</h3></div>
    <div className={styles.scheme}><strong>{team.formation || "XI"}</strong>
      <small>{team.status === "confirmed" ? "Confirmed" : team.status === "expected" ? "Expected" : "Pending"}</small></div>
    {asOf && <time dateTime={team.observedAt!}>{asOf} UK</time>}
  </header>;
}

function PlayerToken({player:p,short}: {player:PitchPlayer;short:boolean}) {
  return <><span className={styles.token}>{p.image ? <Image unoptimized src={p.image} width={48} height={48} alt=""/> :
    <svg viewBox="0 0 40 40" aria-hidden="true"><path fill="currentColor" d="m13 7 4-2q3 4 6 0l4 2 8 6-5 7-4-3v17H14V17l-4 3-5-7Z"/></svg>}
    {p.number != null && p.number!=="" && <i>{p.number}</i>}</span>
    <span className={styles.name}>{short ? shortName(p.name) : p.name}</span></>;
}

function PenaltyBadge({ player }: { player: PitchPlayer }) {
  const rank = player.penaltyGuideRank;
  const penalty = rank === 1 ? "First choice in the club penalty guide" :
    rank === 2 || rank === 3 ? `Deputy leading this XI · choice ${rank} in the club penalty guide` : null;
  return penalty && player.penaltyGuideHref ? <Link className={styles.penalty} prefetch={false} href={player.penaltyGuideHref}
    title={penalty} aria-label={`${player.name}, ${penalty}. Open penalty guide`}>P</Link> : null;
}

export function FixturePitch({teams,selected,onPlayer}: {teams:PitchSide[]; selected?:string; onPlayer:(s:number,name:string)=>void}) {
  if (teams.length !== 2 || !teams.every(hasPitchPositions)) return <div className={styles.separate}>
    {teams.map((team,side)=><TacticalPitch key={team.name} {...{team,side,selected}} onPlayer={name=>onPlayer(side,name)}/>)}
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
        return team.players.map(p=>{
          const line=p.row!+1;
          const depth=5.5 + 38.5*line/(counts.length-1);
          const across=50 + (p.slot! - (counts[line]-1)/2)*Math.min(78/(Math.max(2,counts[line])-1),29);
          // The left flank is near the top when attacking right, and near the bottom when attacking left.
          const w=side===0?across:100-across;
          const style={"--depth":(side===0?depth:100-depth)+"%","--width":w+"%","--phone-width":(100-w)+"%"} as CSSProperties;
          return <div key={side+p.name} className={styles.placed} data-side={side} style={style} data-selected={selected===p.name}>
            <ScorerPriceBadge player={p}/>
            <div className={styles.playerActions}><button type="button" className={styles.marker} aria-label={p.name} title={[p.name,p.role].filter(Boolean).join(" · ")}
              aria-pressed={selected===p.name} onClick={()=>onPlayer(side,p.name)}><PlayerToken player={p} short/></button>
            <PenaltyBadge player={p}/></div>
          </div>;
        });
      })}
    </div>
  </div>;
}

export function TacticalPitch({team, side, selected, onPlayer, compact = false,unplacedLabel}: {
  team:PitchSide; side:number; selected?:string; onPlayer?:(name:string)=>void; compact?:boolean; unplacedLabel?:string;
}) {
  const placed = hasPitchPositions(team);
  const rows = placed ? [...new Set(team.players.map(p => p.row!))].sort((a,b)=>b-a) : [0];
  return <article data-side={side} className={styles.board} data-compact={compact} aria-label={team.name+" lineup"}>
    <TeamCaption {...{team,side}}/>
    {team.players.length === 0 ? <p className={styles.missing}>Starting lineup pending.</p> : <div className={placed ? styles.field : styles.unplaced} data-pitch={placed ? "tactical" : "unplaced"} style={{"--pitch-rows":rows.length} as CSSProperties}>
      {placed && <FieldLines/>}
      {!placed && <p className={styles.missing}>{unplacedLabel ?? (team.formation ? "Formation reported. Individual positions pending." : "Player positions pending.")}</p>}
      {rows.map(row => <ul key={row} className={placed ? styles.row : styles.list}>
        {(placed ? team.players.filter(p=>p.row===row).sort((a,b)=>a.slot!-b.slot!) : team.players).map(p=>{
          const content=<><PlayerToken player={p} short={placed}/>
            {placed && p.role && <span className={styles.role}>{p.role}</span>}</>;
          return <li key={p.name} className={styles.pinSingle}><ScorerPriceBadge player={p}/>
            <div className={styles.playerActions}>{onPlayer ? <button type="button" className={styles.marker} data-selected={selected===p.name} aria-pressed={selected===p.name}
            aria-label={p.name} title={p.name} onClick={()=>onPlayer(p.name)}>{content}</button> :
            p.href ? <Link className={styles.marker} prefetch={false} href={p.href} aria-label={p.name} title={p.name}>{content}</Link> :
            <span className={styles.marker} title={p.name}>{content}</span>}<PenaltyBadge player={p}/></div></li>;
        })}</ul>)}
    </div>}
  </article>;
}
