import { ExternalLink } from "lucide-react";

import type { CareerFacts as Facts } from "@/types/cie";

// "2026-10-21" read at local noon, so no time zone shifts it to the day before.
function asOf(day: string) {
  return new Date(`${day}T12:00:00`).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
}

/** How to get started: classes, licenses and free ways to learn. Pay, growth and education live in the summary tiles. */
export function CareerFacts({ facts }: { facts: Facts }) {
  const sources = facts.sources;

  return (
    <section aria-labelledby="facts-title" className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
      <h2 id="facts-title" className="text-lg font-bold">
        How to get started
      </h2>

      {facts.ap_courses.length > 0 && (
        <div className="mt-5">
          <h3 className="font-semibold text-ink">Classes to consider in high school</h3>
          <ul className="mt-3 flex flex-wrap gap-2">
            {facts.ap_courses.map((course) => (
              <li key={course} className="rounded-full border border-line-strong px-3 py-1 text-sm text-ink">
                {course}
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm leading-relaxed text-ink-muted">
            Many high schools also offer dual enrollment, where you take college classes for credit while you&apos;re still in high school. Ask your school counselor what&apos;s available.
          </p>
        </div>
      )}

      {(facts.licenses?.length ?? 0) > 0 && (
        <div className="mt-6">
          <h3 className="font-semibold text-ink">Licenses in Florida</h3>
          <p className="mt-1 text-sm text-ink-muted">Some jobs need a state license. These are the ones Florida lists for this work.</p>
          <ul className="mt-3 space-y-2">
            {facts.licenses.map((item) => (
              <li key={item.title} className="text-sm leading-relaxed">
                <span className="font-medium text-ink">{item.title}</span>
                <span className="text-ink-muted">
                  {" "}from{" "}
                  {item.url ? (
                    <a href={item.url} target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-ink">
                      {item.agency}
                    </a>
                  ) : (
                    item.agency
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {facts.learning.length > 0 && (
        <div className="mt-6">
          <h3 className="font-semibold text-ink">Free ways to start learning</h3>
          <ul className="mt-3 space-y-2">
            {facts.learning.map((item) => (
              <li key={item.url}>
                <a href={item.url} target="_blank" rel="noreferrer" className="group inline-flex items-baseline gap-1.5 text-ink hover:underline">
                  <span className="font-medium">{item.title}</span>
                  <span className="text-sm text-ink-muted">
                    {item.provider} · {item.cost}
                  </span>
                  <ExternalLink aria-hidden className="size-3.5 self-center text-ink-soft" />
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="mt-6 border-t border-line pt-4 text-xs leading-relaxed text-ink-muted">
        Pay:{" "}
        <a href={sources.wages.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
          {sources.wages.name}
        </a>
        . Jobs and education:{" "}
        <a href={sources.outlook.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
          {sources.outlook.name}
        </a>
        .{" "}
        {sources.licenses && (
          <>
            Licenses:{" "}
            <a href={sources.licenses.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
              {sources.licenses.name}
            </a>
            .{" "}
          </>
        )}
        AP classes:{" "}
        <a href={sources.ap_courses.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
          {sources.ap_courses.name}
        </a>
        . Courses chosen by NeoCity Academy. As of {asOf(facts.retrieved)}.
      </p>
    </section>
  );
}
