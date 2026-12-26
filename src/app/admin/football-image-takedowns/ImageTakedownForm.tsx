"use client";

import { useState } from "react";
import { imageKindForId } from "@/lib/identity-image-params";

export default function ImageTakedownForm() {
  const [id, setId] = useState("");
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState("");
  const canonical = id.trim().toUpperCase();

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !imageKindForId(canonical)) return;
    setPending(true);
    setStatus("");
    try {
      const response = await fetch("/api/admin/football-image-takedowns", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: canonical }),
        signal: AbortSignal.timeout(25000),
      });
      const result = await response.json();
      if (!response.ok) setStatus(result.error || "Block could not be verified. Retry the same ID.");
      else if (!result.purged || !result.removed)
        setStatus(canonical + " is blocked. Retry the same ID to finish removing cached copies.");
      else setStatus(canonical + " is blocked. The CDN purge and thumbnail removal completed.");
    } catch {
      setStatus("Block could not be verified. Retry the same ID.");
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} aria-busy={pending} className="space-y-4 rounded-xl border border-slate-700 p-5">
      <div>
        <label htmlFor="canonical-image-id" className="block text-sm font-semibold">Canonical ID</label>
        <input id="canonical-image-id" value={id} onChange={(event) => setId(event.target.value)}
          placeholder="IMP-000001" autoComplete="off" spellCheck={false} maxLength={16}
          disabled={pending} required className="mt-2 w-full rounded-lg border border-slate-600 bg-slate-900 px-3 py-2" />
      </div>
      <div className="flex items-start gap-2 text-sm text-slate-300">
        <input id="confirm-image-takedown" type="checkbox" required disabled={pending} className="mt-1" />
        <label htmlFor="confirm-image-takedown">Permanently block this image.</label>
      </div>
      <button type="submit" disabled={pending || !imageKindForId(canonical)}
        className="rounded-lg bg-emerald-300 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50">
        {pending ? "Blocking image…" : "Block image"}
      </button>
      <p role="status" className="min-h-5 text-sm text-slate-300">{status}</p>
    </form>
  );
}
