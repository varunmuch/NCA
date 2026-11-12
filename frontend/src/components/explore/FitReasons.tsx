import Link from "next/link";

import type { CareerFit } from "@/types/cie";

/** Why a career fits, each reason with where it came from, plus one honest note. */
export function FitReasons({ fit, compact = false }: { fit: CareerFit; compact?: boolean }) {
  if (fit.little_to_go_on) {
    return (
      <div className="rounded-xl bg-surface-2 px-4 py-3 text-sm leading-relaxed text-ink">
        <p>{fit.message || "I don't know you well enough yet to say why this fits."}</p>
        <Link href="/profile?tab=quiz" className="mt-1 inline-block font-semibold text-primary underline">
          Take the quick quiz
        </Link>
      </div>
    );
  }

  const reasons = fit.reasons.slice(0, 3);

  if (reasons.length === 0) {
    return null;
  }

  return (
    <section aria-label="Why this fits you" className={compact ? "" : "rounded-[var(--radius-card)] border border-line bg-surface p-6 shadow-[var(--shadow-card)]"}>
      <h3 className={compact ? "text-sm font-semibold text-ink" : "text-lg font-bold"}>Why this fits you</h3>
      <ul className="mt-2 space-y-2">
        {reasons.map((reason) => (
          <li key={reason.text} className="leading-relaxed text-ink">
            <span>{reason.text}</span>
            <span className="block text-xs text-ink-muted">From: {reason.source}</span>
          </li>
        ))}
      </ul>
      {fit.check_this && (
        <p className="mt-3 rounded-lg bg-sunny-soft px-3 py-2 text-sm leading-relaxed text-ink">
          <span className="font-semibold">Check this: </span>
          {fit.check_this}
        </p>
      )}
    </section>
  );
}
