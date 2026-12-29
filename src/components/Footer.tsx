import Link from "next/link";
import Image from "next/image";
import { BRAND } from "@/lib/brand";
import ComplianceBar from "@/components/ComplianceBar";
import styles from "./Footer.module.css";

interface FooterProps { className?: string; }

const groups = [
  { title: "Football & tennis", links: [
    { label: "Football Matchday", href: "/football-atlas/fixtures" },
    { label: "Football club returns", href: "/football-atlas" },
    { label: "Most profitable teams", href: "/football-atlas/most-profitable-teams" },
    { label: "Football manager returns", href: "/manager-atlas" },
    { label: "Tennis Matchday", href: "/tennis-matchday" },
    { label: "Tennis returns, men", href: "/return-atlas" },
    { label: "Tennis returns, women", href: "/return-atlas/wta" },
    { label: "Most profitable tennis players", href: "/return-atlas/players" },
    { label: "Tennis Matchup Lab", href: "/tennis-matchup" },
  ] },
  { title: "Betting tools", links: [
    { label: "Fair Odds Lab", href: "/fair-odds-lab" },
    { label: "Air Control", href: "/fair-odds-lab/aerial", detail: "Headers and crosses" },
    { label: "Penalty takers", href: "/penalty-takers" },
    { label: "Free-kick takers", href: "/free-kick-takers" },
    { label: "Corner takers", href: "/corner-takers" },
    { label: "Mind the Margin", href: "/bookmakers", detail: "Bookmaker margins" },
    { label: "Betting calculators", href: "/calculator" },
    { label: "All betting tools", href: "/tools" },
  ] },
  { title: "Tips, news & guides", links: [
    { label: "Football player props", href: "/player-props" },
    { label: "Tennis tips", href: "/tennis-tips" },
    { label: "Track record", href: "/track-record" },
    { label: "Penalty News", href: "/penalty-news" },
    { label: "Tennis retirement rules", href: "/resources/tennis-retirement-rules" },
    { label: "Guides", href: "/resources" },
  ] },
  { title: "About", links: [
    { label: "Methodology", href: "/the-edge" },
    { label: "FAQ", href: "/faq" },
    { label: "Contact", href: "/contact" },
  ] },
];

export default function Footer({ className = "" }: FooterProps) {
  return (
    <footer id="site-footer" className={`${styles.footer} ${className}`.trim()}>
      <div className={styles.container}>
        <div className={styles.main}>
          <div className={styles.brand}>
            <Link prefetch={false} href="/" aria-label="Il Margine home" className={styles.logo}>
              <Image src={BRAND.compact} alt="Il Margine" width={700} height={168} unoptimized sizes="(min-width: 700px) 224px, 200px" />
              <span className={styles.tagline}>Independent betting analysis</span>
            </Link>
            <nav aria-label="Social media" className={styles.socials}>
              <a href="https://x.com/ilmarginebet" target="_blank" rel="noopener noreferrer"
                aria-label="Follow Il Margine on X, @ilmarginebet (opens in a new tab)"
                title="Follow @ilmarginebet on X" className={styles.social}>
                <svg viewBox="0 0 24 24" fill="currentColor" width="19" height="19" aria-hidden="true" focusable="false">
                  <path d="M18.901 1.153h3.68l-8.04 9.19L24 22.846h-7.406l-5.8-7.584-6.64 7.584H.47l8.6-9.835L0 1.154h7.594l5.243 6.932 6.064-6.933Zm-1.29 19.49h2.039L6.486 3.24H4.298l13.313 17.403Z" />
                </svg>
              </a>
              <a href="/go/telegram?source=footer" target="_blank" rel="noopener noreferrer"
                aria-label="Il Margine alerts on Telegram (opens in a new tab)"
                title="Il Margine alerts on Telegram" className={styles.social}>
                <svg viewBox="0 0 24 24" fill="currentColor" width="21" height="21" aria-hidden="true" focusable="false">
                  <path d="M21.8 3.6 18.6 20c-.2 1.2-.9 1.5-1.9.9l-4.9-3.6-2.4 2.3c-.3.3-.5.5-1 .5l.4-5 9-8.1c.4-.4-.1-.6-.6-.2L6.1 13.8l-4.8-1.5c-1-.3-1-1 .2-1.5L20.3 3.5c.9-.3 1.7.2 1.5 1.1Z" />
                </svg>
              </a>
            </nav>
            <a href="https://www.google.com/preferences/favorites?q=ilmargine.bet" target="_blank" rel="noopener noreferrer" className={styles.favourite}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" width="19" height="19" aria-hidden="true" focusable="false">
                <path d="m12 3.2 2.7 5.6 6.1.8-4.5 4.3 1.1 6.1-5.4-3-5.4 3 1.1-6.1-4.5-4.3 6.1-.8L12 3.2Z" />
              </svg>
              <span>Add us to your Google favourites<span className="sr-only"> (opens in a new tab)</span></span>
            </a>
          </div>
          <nav aria-label="Footer" className={styles.groups}>
            {groups.map((group) => (
              <div className={styles.group} key={group.title}>
                <h2>{group.title}</h2>
                <ul>{group.links.map((link) => (
                  <li key={link.href}>
                    <Link prefetch={false} href={link.href} className={styles.link}>
                      <span>{link.label}</span>
                      {"detail" in link && <span className={styles.detail}>{link.detail}</span>}
                    </Link>
                  </li>
                ))}</ul>
              </div>
            ))}
          </nav>
        </div>
        <div className={styles.bottom}>
          <div className={styles.legal}>
            <span className={styles.copyright}>© {new Date().getUTCFullYear()} Il Margine</span>
            <nav aria-label="Legal" className={styles.legalLinks}>
              <Link prefetch={false} href="/disclaimer">Disclaimer</Link>
              <Link prefetch={false} href="/privacy-policy">Privacy</Link>
              <Link prefetch={false} href="/cookies-policy">Cookies</Link>
            </nav>
          </div>
          <div className={styles.support}><ComplianceBar /></div>
        </div>
      </div>
    </footer>
  );
}
