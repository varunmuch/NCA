"use client";

import { Check, Map } from "lucide-react";

/**
 * While a plan is built, show what the counselor is actually doing, line by
 * line, as the server reports it ("Found 14 Florida colleges..."), so the
 * wait shows the work instead of a spinner.
 */
export function GeneratingPlan({ label = "Building your plan", lines = [] }: { label?: string; lines?: string[] }) {
  const shown = lines.length ? lines : ["Reading your plan and what you asked for"];

  return (
    <div role="status" aria-live="polite" className="rounded-[var(--radius-hero)] border border-line bg-surface p-8 shadow-[var(--shadow-card)]">
      <div className="text-center">
        <span className="mx-auto flex size-14 items-center justify-center rounded-2xl bg-primary-soft text-primary">
          <Map aria-hidden className="size-7 motion-safe:animate-pulse" />
        </span>
        <h2 className="font-display mt-4 text-2xl font-semibold">{label}…</h2>
        <p className="mt-2 text-sm text-ink-muted">Usually under a minute. Here&apos;s what your counselor is doing:</p>
      </div>
      <ol className="mx-auto mt-6 max-w-lg space-y-3 text-left">
        {shown.map((item, index) => {
          const current = index === shown.length - 1;

          return (
            <li key={`${item}-${index}`} className={`flex items-start gap-3 text-[15px] animate-[var(--animate-fade-up)] ${current ? "text-ink" : "text-ink-muted"}`}>
              <span
                className={`mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full ${current ? "bg-primary-soft text-primary" : "bg-accent text-on-accent"}`}
              >
                {current ? <span className="size-2 rounded-full bg-current motion-safe:animate-pulse" /> : <Check aria-hidden className="size-3.5" />}
              </span>
              {item}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
