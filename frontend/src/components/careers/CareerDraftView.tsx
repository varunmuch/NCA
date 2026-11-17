"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { CardSkeleton } from "@/components/ui/Feedback";
import { api, ApiError } from "@/lib/api";
import type { CareerDraft, CitedFact } from "@/types/cie";

const linkClass = "inline-flex min-h-11 items-center font-semibold text-primary underline underline-offset-2";

function dateOf(value: string) {
  const day = value.slice(0, 10);

  return day || value;
}

function Cited({ fact }: { fact: CitedFact }) {
  return (
    <p className="mt-1 text-sm text-ink-muted">
      Source:{" "}
      <a href={fact.url} target="_blank" rel="noopener noreferrer" className={linkClass}>
        {fact.source}
      </a>
      , fetched {dateOf(fact.fetched_at)}
    </p>
  );
}

function Fact({ label, fact, missing }: { label: string; fact: CitedFact | null; missing: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <h3 className="text-sm font-semibold text-ink-muted">{label}</h3>
      {fact ? (
        <>
          <p className="mt-1 text-ink">{fact.value}</p>
          <Cited fact={fact} />
        </>
      ) : (
        <p className="mt-1 text-ink-muted">{missing}</p>
      )}
    </div>
  );
}

export function CareerDraftView({ slug }: { slug: string }) {
  const [draft, setDraft] = useState<CareerDraft | null>(null);
  const [state, setState] = useState<"loading" | "gone" | "error" | "ready">("loading");

  useEffect(() => {
    let live = true;

    api
      .careerDraft(slug)
      .then((data) => {
        if (live) {
          setDraft(data);
          setState("ready");
        }
      })
      .catch((error) => {
        if (live) {
          setState(error instanceof ApiError && error.status === 404 ? "gone" : "error");
        }
      });

    return () => {
      live = false;
    };
  }, [slug]);

  if (state === "loading") {
    return <CardSkeleton lines={5} />;
  }

  if (state !== "ready" || !draft) {
    return (
      <div className="rounded-xl border border-line bg-surface p-5">
        <h1 className="text-xl font-semibold text-ink">
          {state === "gone" ? "This page isn't available anymore" : "We couldn't load this page"}
        </h1>
        <p className="mt-2 text-ink-muted">
          {state === "gone" ? "A counselor may have updated it. You can look for the career in Explore." : "Please try again in a moment."}
        </p>
        <Link href="/explore" className={`${linkClass} mt-3`}>
          Go to Explore
        </Link>
      </div>
    );
  }

  const { fields } = draft;
  const askHref = `/counselor?ask=${encodeURIComponent(`I read the draft page about ${draft.title}. Can you tell me what it's really like?`)}`;

  return (
    <article className="mx-auto max-w-3xl space-y-5 break-words">
      <div role="note" className="rounded-xl border-2 border-dashed border-sun bg-sun-soft p-4">
        <p className="text-base font-bold text-sun-ink">{draft.label}</p>
        <p className="mt-1 text-sm leading-relaxed text-sun-ink">
          {draft.note || "A school counselor will check this page. Pages in the official list are reviewed first. Use the links to see where each fact came from."}
        </p>
      </div>

      <h1 className="text-2xl font-semibold text-ink">{draft.title}</h1>

      {fields.summary && (
        <section aria-labelledby="draft-summary">
          <h2 id="draft-summary" className="text-lg font-semibold text-ink">About this career</h2>
          <p className="mt-1 leading-relaxed text-ink">{fields.summary.value}</p>
          <Cited fact={fields.summary} />
        </section>
      )}

      {fields.tasks.length > 0 && (
        <section aria-labelledby="draft-tasks">
          <h2 id="draft-tasks" className="text-lg font-semibold text-ink">What people do</h2>
          <ul className="mt-2 list-disc space-y-2 pl-5 text-ink">
            {fields.tasks.map((task) => (
              <li key={task.value}>
                {task.value}
                <Cited fact={task} />
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="draft-numbers" className="space-y-3">
        <h2 id="draft-numbers" className="text-lg font-semibold text-ink">Pay, growth and school</h2>
        <Fact label="Pay" fact={fields.pay} missing={draft.missing_note} />
        <Fact label="Job growth" fact={fields.growth} missing={draft.missing_note} />
        <Fact label="Education" fact={fields.education} missing={draft.missing_note} />
      </section>

      <section aria-labelledby="draft-sources">
        <h2 id="draft-sources" className="text-lg font-semibold text-ink">Sources</h2>
        <ul className="mt-1">
          {draft.sources.map((source) => (
            <li key={source.url}>
              <a href={source.url} target="_blank" rel="noopener noreferrer" className={linkClass}>
                {source.title}
              </a>
              <span className="text-sm text-ink-muted"> (fetched {dateOf(source.fetched_at)})</span>
            </li>
          ))}
        </ul>
      </section>

      <Link href={askHref} className="inline-flex min-h-11 items-center rounded-full bg-primary px-5 text-sm font-semibold text-on-primary hover:bg-primary-hover">
        Ask my counselor
      </Link>
    </article>
  );
}
