import type { ReactNode } from "react";
import Link from "next/link";
import Footer from "./Footer";
import PageHeading from "./PageHeading";
import type { ToolEmblemName } from "./ToolEmblem";
import "./resource-guides.css";
import "./info-pages.css";

const pages = [["Contact", "/contact"], ["Disclaimer", "/disclaimer"], ["Privacy", "/privacy-policy"], ["Cookies", "/cookies-policy"]];
export default function InfoPage({ title, intro, icon, path, children }: { title: string; intro: string; icon: ToolEmblemName; path: string; children: ReactNode }) {
  return <div className="guide-page info-page"><div className="guide-container"><PageHeading title={title} icon={icon} meta={<time dateTime="2026-09-23">Updated 23 September 2026</time>}><p>{intro}</p></PageHeading></div><main className="guide-container info-layout"><nav aria-label="Help and policies" className="info-nav">{pages.map(([label, href]) => <Link key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</Link>)}<Link href="/faq">Frequently asked questions</Link></nav><div className="guide-copy">{children}</div></main><Footer /></div>;
}
