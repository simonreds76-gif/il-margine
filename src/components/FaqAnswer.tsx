import type { ReactNode } from "react";
import Link from "next/link";

/** **bold** and [links](/path) inside an answer. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/).map((part, i) => {
    if (part.startsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    if (!link) return part;
    return link[2].startsWith("/") ? <Link key={i} href={link[2]} prefetch={false}>{link[1]}</Link> : <a key={i} href={link[2]} rel="noopener noreferrer">{link[1]}</a>;
  });
}
export default function FaqAnswer({ text }: { text: string }) {
  return <>{text.split(/\n\n+/).filter(Boolean).map((block, i) => <p key={i}>{inline(block.trim())}</p>)}</>;
}
