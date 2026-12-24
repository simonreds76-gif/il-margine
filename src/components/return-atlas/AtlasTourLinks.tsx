import Link from "next/link";
import styles from "./wta-pages.module.css";

/** Men's and women's records live on separate pages and in separate files. This is the way between them. */
export default function AtlasTourLinks({ current }: { current: "men" | "women" }) {
  return <nav className={styles.tours} aria-label="Men’s or women’s tennis">
    {current === "men" ? <span aria-current="page">Men</span> : <Link href="/return-atlas" prefetch={false}>Men</Link>}
    {current === "women" ? <span aria-current="page">Women</span> : <Link href="/return-atlas/wta" prefetch={false}>Women</Link>}
  </nav>;
}
