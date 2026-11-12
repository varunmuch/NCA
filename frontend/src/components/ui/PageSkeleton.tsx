/** One calm placeholder shown while any page loads. No motion beyond a soft fade. */
export function PageSkeleton() {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="space-y-6">
      <span className="sr-only">Loading your page…</span>
      <div aria-hidden className="h-28 rounded-[var(--radius-hero)] bg-line/60" />
      <div aria-hidden className="grid gap-4 md:grid-cols-2">
        <div className="h-40 rounded-[var(--radius-card)] bg-line/40" />
        <div className="h-40 rounded-[var(--radius-card)] bg-line/40" />
      </div>
      <div aria-hidden className="h-56 rounded-[var(--radius-card)] bg-line/40" />
    </div>
  );
}
