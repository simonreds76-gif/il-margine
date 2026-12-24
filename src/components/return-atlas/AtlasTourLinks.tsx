import Link from "next/link";
import styles from "./wta-pages.module.css";
import { TOUR_LINKS } from "./tour-links.mjs";

/** Men's and women's records live on separate pages and in separate files. This is the way between them. */
export default function AtlasTourLinks({ current }: { current: "men" | "women" }) {
  return <nav className={styles.tours} aria-label="Men’s or women’s tennis">
    {TOUR_LINKS.map(link => {
      // The logo is decoration: the word is the name of the link.
      const body = <>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <span className={styles.plate} data-tour={link.tour} aria-hidden="true"><img src={link.logo} alt="" width={48} height={20} decoding="async" draggable={false} /></span>
        <span>{link.label}</span>
      </>;
      return current === link.id
        ? <span key={link.id} className={styles.tour} aria-current="page">{body}</span>
        : <Link key={link.id} className={styles.tour} href={link.href} prefetch={false}>{body}</Link>;
    })}
  </nav>;
}
