"use client";

import { RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/Button";
import type { RoadmapUpdate } from "@/types/cie";

/** What changed since the student made the roadmap. One tap updates it and keeps checked steps. */
export function RoadmapUpdates({
  updates,
  refreshing,
  onRefresh,
}: {
  updates: RoadmapUpdate[];
  refreshing: boolean;
  onRefresh: () => void;
}) {
  if (updates.length === 0) {
    return null;
  }

  return (
    <section aria-labelledby="roadmap-updates-title" className="rounded-[var(--radius-card)] border border-line bg-primary-softer p-5">
      <h3 id="roadmap-updates-title" className="font-semibold text-ink">
        Updated since you made this
      </h3>
      <ul className="mt-2 space-y-1.5">
        {updates.map((update) => (
          <li key={`${update.kind}-${update.id}`} className="leading-relaxed text-ink">
            <span className="font-medium">{update.title}</span>
            {update.what && <span className="text-ink-muted">: {update.what}</span>}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-ink-muted">Updating keeps the steps you already checked off.</p>
      <Button className="mt-3" loading={refreshing} onClick={onRefresh} icon={<RefreshCw aria-hidden className="size-4" />}>
        Update my roadmap
      </Button>
    </section>
  );
}
