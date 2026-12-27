"use client";

import { useEffect, useRef, type FocusEvent, type KeyboardEvent } from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { BRAND } from "@/lib/brand";
import { ATLAS_TOOLS, MATCHDAY_TOOLS } from "@/lib/sport-tools.mjs";
import ToolEmblem, { type ToolEmblemName } from "./ToolEmblem";

type MenuLink = { href: string; label: string; mark?: ToolEmblemName; description?: string; heading?: string };
// Names, lines and marks come from src/lib/sport-tools.mjs. Matchday is what is on now, so it is not in the Return Atlas menu.
const MATCHDAY_LINKS = MATCHDAY_TOOLS.map(tool => ({ href: tool.href, label: tool.title, description: tool.line, image: tool.image! }));
const ATLAS_LINKS: MenuLink[] = ATLAS_TOOLS.map((tool, i) => ({ href: tool.href, label: tool.short, description: tool.line, mark: tool.mark as ToolEmblemName, heading: tool.sport !== ATLAS_TOOLS[i - 1]?.sport ? (tool.sport === "football" ? "Football" : "Tennis") : "" }));

// Every link inside a menu has its page's own mark. Links on the desktop bar itself are words only, apart from Matchday.
const TIP_LINKS: MenuLink[] = [
  { href: "/tennis-tips", label: "Tennis tips", mark: "tennis", description: "ATP and Challenger, with results" },
  { href: "/player-props", label: "Player props", mark: "football", description: "Football player bets, with results" },
];
const PRIMARY_LINKS: MenuLink[] = [
  { href: "/penalty-takers", mark: "penalty", label: "Penalty takers" },
  { href: "/fair-odds-lab", mark: "lab", label: "Fair Odds Lab" },
  { href: "/track-record", mark: "record", label: "Track record" },
];
const RESOURCE_LINKS: MenuLink[] = [
  { href: "/tools", mark: "tools", label: "All betting tools" },
  { href: "/calculator", mark: "football-price", label: "Betting calculators" },
  { href: "/free-kick-takers", mark: "free-kick", label: "Free-kick takers" },
  { href: "/corner-takers", mark: "corner", label: "Corner takers" },
  { href: "/bookmakers", mark: "margin", label: "Mind the Margin" },
  { href: "/penalty-news", mark: "penalty", label: "Penalty News" },
  { href: "/the-edge", mark: "method", label: "Methodology" },
  { href: "/resources", mark: "guide", label: "Guides & insights" },
];

function closeWhenFocusLeaves(event: FocusEvent<HTMLDetailsElement>) {
  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false;
}

function Chevron() {
  return <svg aria-hidden="true" className="h-4 w-4 transition-transform group-open:rotate-180" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="m6 9 6 6 6-6" /></svg>;
}

// Matchday covers two sports, so its menu button shows both tickets and each link shows its own.
function MatchdayMarks() {
  return <span className="flex shrink-0 items-center" aria-hidden="true">{MATCHDAY_LINKS.map((link, index) =>
    <Image key={link.href} src={link.image} width={24} height={24} alt="" className={`h-6 w-6 ${index ? "-ml-2" : ""}`} unoptimized />)}</span>;
}
function MatchdayLinks({ onPick, current, compact }: { onPick: () => void; current: (href: string) => "page" | "location" | undefined; compact?: boolean }) {
  return <>{MATCHDAY_LINKS.map((link) => <Link prefetch={false} key={link.href} href={link.href} onClick={onPick} aria-current={current(link.href)}
    className={`flex items-center gap-3 rounded-xl border px-3 py-2.5 transition-colors ${current(link.href) ? "border-emerald-300/40 bg-emerald-300/15 text-emerald-100" : "border-emerald-300/20 bg-emerald-300/5 text-slate-100 hover:border-emerald-300/40 hover:bg-emerald-300/10"} ${compact ? "min-h-14" : "min-h-16"}`}>
    <Image src={link.image} width={36} height={36} alt="" className="h-9 w-9 shrink-0" unoptimized />
    <span className="min-w-0 text-sm font-semibold">{link.label}<small className="block text-[13px] font-normal text-slate-300">{link.description}</small></span>
  </Link>)}</>;
}

export default function GlobalNav() {
  const pathname = usePathname();
  const nav = useRef<HTMLElement>(null);
  const showMonitorLink = process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_ENABLE_MODEL_MONITOR === "1";
  const resources = showMonitorLink ? [...RESOURCE_LINKS, { href: "/model-monitor", label: "Model monitor" }] : RESOURCE_LINKS;
  const closeMenus = () => nav.current?.querySelectorAll<HTMLDetailsElement>("details[open]").forEach((menu) => { menu.open = false; });
  const activeHref = [...MATCHDAY_LINKS, ...TIP_LINKS, ...PRIMARY_LINKS, ...ATLAS_LINKS, ...resources]
    .reduce<string | undefined>((best, { href }) =>
      (pathname === href || pathname.startsWith(href + "/")) && href.length > (best?.length ?? 0) ? href : best,
    undefined);
  const active = (href: string) => href === activeHref;
  const linkClass = (href: string) => `inline-flex min-h-11 items-center whitespace-nowrap rounded-xl border border-transparent px-3 text-sm font-semibold transition-colors ${active(href) ? "border-emerald-300/25 bg-emerald-300/10 text-emerald-200" : "text-slate-300 hover:border-emerald-300/20 hover:bg-emerald-300/10 hover:text-emerald-100"}`;
  const current = (href: string) => pathname === href ? "page" as const : active(href) ? "location" as const : undefined;

  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !nav.current?.contains(event.target)) {
        nav.current?.querySelectorAll<HTMLDetailsElement>("details[open]").forEach((menu) => { menu.open = false; });
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, []);

  useEffect(() => {
    nav.current?.querySelectorAll<HTMLDetailsElement>("details[open]").forEach((menu) => { menu.open = false; });
  }, [pathname]);

  const escapeMenu = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Escape") return;
    const menu = event.target instanceof HTMLElement ? event.target.closest<HTMLDetailsElement>("details[open]") : null;
    if (menu) { event.preventDefault(); closeMenus(); menu.querySelector("summary")?.focus(); }
  };

  return <nav ref={nav} aria-label="Main navigation" onKeyDown={escapeMenu} className="public-navigation sticky top-0 z-50 border-b border-slate-800 bg-[#0f1117]/95 backdrop-blur-sm">
    <div className="mx-auto flex h-[72px] max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8 xl:h-20">
      <Link prefetch={false} href="/" aria-label="Il Margine home" onClick={closeMenus} className="flex min-h-11 shrink-0 items-center rounded-lg"><Image src={BRAND.compact} alt="Il Margine" width={700} height={168} className="h-auto w-[166px] min-[360px]:w-[196px] max-w-full object-contain lg:w-[210px] xl:w-[240px]" priority unoptimized /></Link>
      <div className="hidden items-center gap-1 xl:flex">
        <details name="desktop-site-navigation" onBlur={closeWhenFocusLeaves} className="group relative">
          <summary className={`flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-lg px-2.5 text-sm font-medium hover:bg-slate-800/60 [&::-webkit-details-marker]:hidden ${MATCHDAY_LINKS.some((link) => active(link.href)) ? "text-emerald-300" : "text-slate-300"}`}><MatchdayMarks />Matchday <Chevron /></summary>
          <div className="absolute left-0 top-full mt-2 grid w-80 gap-2 rounded-xl border border-slate-700 bg-slate-950 p-2 shadow-xl shadow-black/30"><MatchdayLinks onPick={closeMenus} current={current} compact /></div>
        </details>
        <details name="desktop-site-navigation" onBlur={closeWhenFocusLeaves} className="group relative">
          <summary className={`flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-lg px-2.5 text-sm font-medium hover:bg-slate-800/60 [&::-webkit-details-marker]:hidden ${TIP_LINKS.some((link) => active(link.href)) ? "text-emerald-300" : "text-slate-300"}`}>Tips <Chevron /></summary>
          <div className="absolute left-0 top-full mt-2 w-72 rounded-xl border border-slate-700 bg-slate-950 p-2 shadow-xl shadow-black/30">{TIP_LINKS.map((link) => <Link prefetch={false} key={link.href} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={`flex w-full gap-3 py-2 ${linkClass(link.href)}`}><ToolEmblem small name={link.mark!} className="nav-emblem" /><span>{link.label}<small className="block whitespace-nowrap text-[13px] font-normal text-slate-400">{link.description}</small></span></Link>)}</div>
        </details>
        {PRIMARY_LINKS.slice(0, 2).map((link) => <Link prefetch={false} key={link.href} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={linkClass(link.href)}>{link.label}</Link>)}
        <details name="desktop-site-navigation" onBlur={closeWhenFocusLeaves} className="group relative">
          <summary className={`flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-lg px-2.5 text-sm font-medium hover:bg-slate-800/60 [&::-webkit-details-marker]:hidden ${ATLAS_LINKS.some((link) => active(link.href)) ? "text-emerald-300" : "text-slate-300"}`}>Return Atlas <Chevron /></summary>
          <div className="absolute right-0 top-full mt-2 w-72 rounded-xl border border-slate-700 bg-slate-950 p-2 shadow-xl shadow-black/30">{ATLAS_LINKS.map((link) => <div key={link.href}>
            {link.heading && <p className="nav-group-label">{link.heading}</p>}
            <Link prefetch={false} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={`flex w-full gap-3 py-2 ${linkClass(link.href)}`}><ToolEmblem small name={link.mark!} className="nav-emblem" /><span>{link.label}<small className="block whitespace-nowrap text-[13px] font-normal text-slate-400">{link.description}</small></span></Link>
          </div>)}</div>
        </details>
        {PRIMARY_LINKS.slice(2).map((link) => <Link prefetch={false} key={link.href} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={linkClass(link.href)}>{link.label}</Link>)}
        <details name="desktop-site-navigation" onBlur={closeWhenFocusLeaves} className="group relative">
          <summary className={`flex min-h-11 cursor-pointer list-none items-center gap-1.5 rounded-lg px-2.5 text-sm font-medium hover:bg-slate-800/60 [&::-webkit-details-marker]:hidden ${resources.some((link) => active(link.href)) ? "text-emerald-300" : "text-slate-300"}`}>Tools &amp; guides <Chevron /></summary>
          <div className="absolute right-0 top-full mt-2 w-64 rounded-xl border border-slate-700 bg-slate-950 p-2 shadow-xl shadow-black/30">{resources.map((link) => <div key={link.href}>{link.href === "/calculator" && <p className="nav-group-label">Compare and calculate</p>}{link.href === "/penalty-news" && <p className="nav-group-label">News and guides</p>}<Link prefetch={false} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={`flex w-full gap-3 ${linkClass(link.href)}`}>{link.mark && <ToolEmblem small name={link.mark} className="nav-emblem" />}{link.label}</Link></div>)}</div>
        </details>
      </div>
      <details onBlur={closeWhenFocusLeaves} className="group xl:hidden">
        <summary className="flex min-h-11 min-w-11 cursor-pointer list-none items-center justify-center gap-2 rounded-xl border border-slate-700 px-3 text-sm font-medium text-slate-200 hover:bg-slate-800 [&::-webkit-details-marker]:hidden">
          <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path strokeLinecap="round" d="M4 6h16M4 12h16M4 18h16" /></svg>Menu
        </summary>
        <div className="absolute inset-x-0 top-full max-h-[calc(100dvh-72px)] overflow-y-auto border-b border-slate-700 bg-[#0f1117] shadow-xl shadow-black/30">
          <div className="mx-auto max-w-7xl px-4 pt-4 sm:px-6">
            <p className="mb-2 px-3 text-base font-bold text-slate-100">Matchday</p>
            <div className="grid gap-2 sm:grid-cols-2"><MatchdayLinks onPick={closeMenus} current={current} /></div>
          </div>
          <div className="mx-auto grid max-w-7xl gap-5 px-4 py-5 sm:grid-cols-2 sm:px-6 lg:grid-cols-4">
            {[{ label: "Tips", links: TIP_LINKS }, { label: "Explore", links: PRIMARY_LINKS }, { label: "Return Atlas", links: ATLAS_LINKS }, { label: "Tools & guides", links: resources }].map((group) => <div key={group.label}>
              <p className="mb-2 px-3 text-base font-bold text-slate-100">{group.label}</p>
              <ul className="space-y-1">{group.links.map((link) => <li key={link.href}>{link.heading && <p className="nav-group-label">{link.heading}</p>}{group.label === "Tools & guides" && link.href === "/calculator" && <p className="nav-group-label">Compare and calculate</p>}{group.label === "Tools & guides" && link.href === "/penalty-news" && <p className="nav-group-label">News and guides</p>}<Link prefetch={false} href={link.href} onClick={closeMenus} aria-current={current(link.href)} className={`flex w-full min-h-11 items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium ${active(link.href) ? "bg-emerald-400/10 text-emerald-200" : "text-slate-200 hover:bg-slate-800"}`}>{link.mark && <ToolEmblem small name={link.mark} className="nav-emblem" />}<span>{link.label}{link.description && <small className="block text-[13px] font-normal text-slate-400">{link.description}</small>}</span></Link></li>)}</ul>
            </div>)}
          </div>
        </div>
      </details>
    </div>
  </nav>;
}
