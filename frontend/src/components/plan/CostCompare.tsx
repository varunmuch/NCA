"use client";

import { useState } from "react";
import { ExternalLink } from "lucide-react";

import { Button } from "@/components/ui/Button";
import { TermHint } from "@/components/ui/TermHint";
import { api } from "@/lib/api";
import type { CollegeCostCompare, CostFigure } from "@/types/cie";

const MAX = 3;
const dollars = (value: number) => `$${Math.round(value).toLocaleString()}`;
const MISSING = "I don't have that.";

function Source({ name, url, asOf }: { name: string; url?: string | null; asOf: string }) {
  return (
    <span className="block text-xs text-ink-muted">
      Source:{" "}
      {url ? (
        <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline">
          {name} <ExternalLink aria-hidden className="size-3" />
        </a>
      ) : (
        name
      )}
      , as of {asOf}
    </span>
  );
}

function Yearly({ cost }: { cost: CostFigure }) {
  if (cost.missing || (cost.estimate == null && cost.low == null)) {
    return <p className="text-ink-muted">{MISSING}</p>;
  }

  const range = cost.low != null && cost.high != null ? `${dollars(cost.low)} to ${dollars(cost.high)}` : dollars(cost.estimate ?? 0);

  return (
    <div>
      <p className="text-lg font-semibold text-ink">About {range} a year</p>
      {cost.note && <p className="text-sm text-ink-muted">{cost.note}</p>}
      <Source name={cost.source} url={cost.url} asOf={cost.as_of} />
    </div>
  );
}

function Column({ college }: { college: CollegeCostCompare }) {
  const { scholarships: sch, cost_after_scholarships: after, deadlines } = college;
  const changes = Array.isArray(college.what_would_change) ? college.what_would_change : college.what_would_change ? [college.what_would_change] : [];
  const afterText =
    after && !after.missing && (after.estimate != null || after.low != null)
      ? after.low != null && after.high != null
        ? `${dollars(after.low)} to ${dollars(after.high)}`
        : dollars(after.estimate ?? 0)
      : null;

  return (
    <li className="space-y-4 rounded-[var(--radius-card)] border border-line bg-surface p-5">
      <h3 className="text-lg font-bold text-ink">{college.name}</h3>

      <div>
        <h4 className="text-sm font-semibold text-ink-muted">
          <TermHint term="cost of attendance" /> per year
        </h4>
        <Yearly cost={college.yearly_cost} />
        {college.yearly_cost.calculator_url && (
          <a href={college.yearly_cost.calculator_url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-sm font-semibold text-primary underline">
            Try this school&apos;s net price calculator <ExternalLink aria-hidden className="size-3.5" />
          </a>
        )}
      </div>

      <div>
        <h4 className="text-sm font-semibold text-ink-muted">Scholarships you may qualify for</h4>
        {sch.missing || sch.may_qualify.length === 0 ? (
          <p className="text-ink-muted">{MISSING}</p>
        ) : (
          <ul className="mt-1 list-disc space-y-1 pl-5 text-ink">
            {sch.may_qualify.map((item) => (
              <li key={item.name}>{item.wording || `You may qualify for ${item.name}.`}</li>
            ))}
          </ul>
        )}
        {sch.how && <p className="mt-1 text-sm text-ink-muted">{sch.how}</p>}
        {!sch.missing && <Source name={sch.source} url={sch.page} asOf={sch.as_of} />}
      </div>

      <div>
        <h4 className="text-sm font-semibold text-ink-muted">After scholarships</h4>
        {afterText ? (
          <p className="font-semibold text-ink">
            Maybe about {afterText} a year <span className="font-normal text-ink-muted">(an estimate, not a promise)</span>
          </p>
        ) : (
          <p className="text-ink-muted">{MISSING}</p>
        )}
      </div>

      <div>
        <h4 className="text-sm font-semibold text-ink-muted">Deadlines</h4>
        {deadlines.missing || deadlines.items.length === 0 ? (
          <p className="text-ink-muted">{MISSING}</p>
        ) : (
          <ul className="space-y-1 text-ink">
            {deadlines.items.map((item) => (
              <li key={`${item.title}-${item.date}`}>
                <span className="font-semibold">{item.date}</span> {item.title}
                <Source name={item.source} url={item.url} asOf={item.as_of} />
              </li>
            ))}
          </ul>
        )}
      </div>

      {changes.length > 0 && (
        <div className="rounded-lg bg-sunny-soft px-3 py-2 text-sm leading-relaxed text-ink">
          <p className="font-semibold">What would change this</p>
          <ul className="list-disc pl-5">
            {changes.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}

/** Pick up to three colleges and see costs, scholarships and deadlines side by side. */
export function CostCompare({ options }: { options: { id: string; name: string }[] }) {
  const [picked, setPicked] = useState<string[]>([]);
  const [result, setResult] = useState<CollegeCostCompare[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  if (options.length === 0) {
    return null;
  }

  function toggle(id: string) {
    setResult(null);
    setPicked((current) => (current.includes(id) ? current.filter((item) => item !== id) : current.length < MAX ? [...current, id] : current));
  }

  async function compare() {
    setLoading(true);
    setError("");
    try {
      setResult((await api.compareColleges(picked)).colleges);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "We couldn't compare these. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-labelledby="cost-compare-title" className="space-y-4">
      <div>
        <h3 id="cost-compare-title" className="text-lg font-bold text-ink">
          Compare costs
        </h3>
        <p className="text-sm text-ink-muted">Pick up to {MAX} colleges. These are estimates, so check each school&apos;s own page too.</p>
      </div>

      <fieldset>
        <legend className="sr-only">Colleges to compare</legend>
        <ul className="flex flex-wrap gap-2">
          {options.map((option) => {
            const on = picked.includes(option.id);
            const full = !on && picked.length >= MAX;

            return (
              <li key={option.id}>
                <label className={`flex min-h-11 cursor-pointer items-center gap-2 rounded-full border px-4 text-sm font-medium ${on ? "border-primary bg-primary-soft text-primary-ink" : "border-line-strong bg-surface text-ink"} ${full ? "opacity-60" : ""}`}>
                  <input type="checkbox" checked={on} disabled={full} onChange={() => toggle(option.id)} className="size-4 accent-[var(--color-primary)]" />
                  {option.name}
                </label>
              </li>
            );
          })}
        </ul>
      </fieldset>

      <Button loading={loading} disabled={picked.length === 0} onClick={() => void compare()}>
        Compare
      </Button>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}

      {result && (
        <ul className="grid gap-4 lg:grid-cols-3">
          {result.map((college) => (
            <Column key={college.id} college={college} />
          ))}
        </ul>
      )}
    </section>
  );
}
