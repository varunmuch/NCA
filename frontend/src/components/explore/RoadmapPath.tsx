"use client";

import { ExternalLink, MapPin } from "lucide-react";

import { TermHint } from "@/components/ui/TermHint";
import type { RoadmapHorizon } from "@/types/cie";

/** Six horizons, with a clear "you are here" and checkable steps. */
export function RoadmapPath({
  path,
  youAreHere,
  costNotes = [],
  busyKey,
  onToggle,
}: {
  path: RoadmapHorizon[];
  youAreHere?: string | null;
  costNotes?: string[];
  busyKey?: string | null;
  onToggle: (key: string, done: boolean) => void;
}) {
  return (
    <div>
      <ol className="space-y-4">
        {path.map((horizon) => {
          const here = horizon.current || horizon.key === youAreHere;

          return (
            <li
              key={horizon.key}
              aria-current={here ? "step" : undefined}
              className={`rounded-[var(--radius-card)] border p-5 ${here ? "border-primary bg-primary-softer" : "border-line bg-surface"}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-lg font-bold text-ink">{horizon.horizon}</h3>
                {here && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-primary px-3 py-0.5 text-sm font-semibold text-on-primary">
                    <MapPin aria-hidden className="size-3.5" /> You are here
                  </span>
                )}
              </div>
              <p className="mt-1 text-ink-muted">{horizon.goal}</p>

              {horizon.dates.length > 0 && (
                <ul className="mt-3 space-y-1 text-sm text-ink">
                  {horizon.dates.map((date) => (
                    <li key={`${date.title}-${date.date}`}>
                      <span className="font-semibold">{date.date}</span> {date.title}{" "}
                      <a href={date.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-xs text-ink-muted underline">
                        {date.source}, checked {date.as_of} <ExternalLink aria-hidden className="size-3" />
                      </a>
                    </li>
                  ))}
                </ul>
              )}

              {horizon.steps.length > 0 && (
                <ul className="mt-3 space-y-3">
                  {[...horizon.steps.filter((step) => !step.past), ...horizon.steps.filter((step) => step.past)].map((step) => {
                    const id = `step-${step.key}`;

                    return (
                      <li key={step.key} className={`flex gap-3 ${step.past ? "opacity-80" : ""}`}>
                        <label htmlFor={id} className="-m-2 flex size-11 shrink-0 cursor-pointer items-center justify-center">
                        <input
                          id={id}
                          type="checkbox"
                          checked={step.done}
                          disabled={busyKey === step.key}
                          onChange={(event) => onToggle(step.key, event.target.checked)}
                          className="size-5 shrink-0 accent-[var(--color-primary)]"
                        />
                        </label>
                        <div className="min-w-0">
                          {step.past && (
                            <p className="mb-0.5 inline-block rounded-full bg-surface-2 px-2 py-0.5 text-xs font-semibold text-ink-muted">This date has passed</p>
                          )}
                          <label htmlFor={id} className={`block font-medium ${step.done ? "text-ink-muted line-through" : step.past ? "text-ink-muted" : "text-ink"}`}>
                            {step.title}
                          </label>
                          <p className="text-sm leading-relaxed text-ink-muted">
                            {step.why} About {step.minutes} min.
                          </p>
                          {step.done_when && <p className="text-sm text-ink-muted">Done when: {step.done_when}</p>}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          );
        })}
      </ol>

      {costNotes.length > 0 && (
        <div className="mt-4 rounded-xl bg-surface-2 px-4 py-3 text-sm leading-relaxed text-ink">
          <p className="font-semibold">
            About <TermHint term="cost of attendance" />
          </p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {costNotes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
