type Item = { id: string; label: string };

/** Beside the guide on a computer, folded above it on a phone. */
export default function ResourceContentsNav({ items }: { items: Item[] }) {
  const links = <ol>{items.map(item => <li key={item.id}><a href={`#${item.id}`}>{item.label}</a></li>)}</ol>;
  return <aside className="guide-contents">
    <details><summary>In this guide</summary>{links}</details>
    <nav aria-label="In this guide"><h2>In this guide</h2>{links}</nav>
  </aside>;
}
