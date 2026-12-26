import type { AdminFootballIdentity } from "@/lib/admin-football-identity";

export default function AdminFootballBadge({ identity }: { identity: AdminFootballIdentity }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-2">
      {/* eslint-disable-next-line @next/next/no-img-element -- Versioned badge or local SVG. */}
      <img src={identity.badge} alt="" width={24} height={24} loading="lazy" className="shrink-0 object-contain" />
      {identity.review && (
        <span className="rounded border border-amber-500/50 px-1.5 py-0.5 text-xs font-medium text-amber-200">
          Review
        </span>
      )}
    </span>
  );
}
