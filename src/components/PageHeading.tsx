import { Fragment, type ReactNode } from "react";
import Link from "next/link";
import ToolEmblem, { type ToolEmblemName } from "./ToolEmblem";
import styles from "./PublicPageHeading.module.css";

export default function PageHeading({ eyebrow, title, children, icon = "guide", parent, meta, actions, titleId, introClassName = "", mark, trail = parent ? [parent] : [], crumb = title }: {
  eyebrow?: string; title: string; children: ReactNode; icon?: ToolEmblemName;
  parent?: { href: string; label: string }; meta?: ReactNode; actions?: ReactNode; titleId?: string; introClassName?: string;
  /** A crest or league logo in place of the tool icon. */ mark?: ReactNode;
  /** Pages above this one, when there is more than one. */ trail?: { href: string; label: string }[]; crumb?: string;
}) {
  return <header className={styles.header}>
    <nav className={styles.breadcrumb} aria-label="Breadcrumb">
      <Link href="/" prefetch={false}>Home</Link><span aria-hidden="true">/</span>
      {trail.map(step => <Fragment key={step.href}><Link href={step.href} prefetch={false}>{step.label}</Link><span aria-hidden="true">/</span></Fragment>)}
      <span aria-current="page">{crumb}</span>
    </nav>
    <div className={styles.identity} data-plain={!eyebrow || undefined}>{mark ?? <ToolEmblem name={icon} className={styles.mark} />}<div>
      <h1 id={titleId}>{title}</h1>{eyebrow && <p className={styles.category}>{eyebrow}</p>}
    </div></div>
    <div className={`${styles.intro} ${introClassName}`}>{children}</div>
    {meta && <div className={styles.meta}>{meta}</div>}
    {actions && <div className={styles.actions}>{actions}</div>}
  </header>;
}
