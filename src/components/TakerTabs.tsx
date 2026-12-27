import Link from "next/link";
import styles from "./penalty-pages.module.css";

const PAGES = [{ slug: "penalty-takers", label: "Penalties" }, { slug: "free-kick-takers", label: "Free kicks" }, { slug: "corner-takers", label: "Corners" }];

/** Penalties, free kicks and corners for the same league. */
export default function TakerTabs({ here, league }: { here: string; league?: string }) {
  return <nav className={styles.kinds} aria-label="Who takes them">{PAGES.map(page =>
    <Link key={page.slug} href={`/${page.slug}${league ? `/${league}` : ""}`} prefetch={false} aria-current={page.slug === here ? "page" : undefined}>{page.label}</Link>)}</nav>;
}
