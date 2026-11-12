"use client";

import { useEffect, useId, useState } from "react";
import { ExternalLink, HelpCircle } from "lucide-react";

import { api } from "@/lib/api";
import type { GlossaryTerm } from "@/types/cie";

let cache: Promise<GlossaryTerm[]> | null = null;

function loadGlossary() {
  cache ??= api
    .glossary()
    .then((data) => data.terms)
    .catch(() => {
      cache = null;
      return [] as GlossaryTerm[];
    });
  return cache;
}

type Props = {
  term: string;
  /** Pass these when the reply already carries them; otherwise the glossary is looked up. */
  definition?: string;
  source?: string;
  url?: string;
};

/** An inline "what does this mean?" button. The definition opens right below it. */
export function TermHint({ term, definition, source, url }: Props) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [found, setFound] = useState<GlossaryTerm | null>(null);

  useEffect(() => {
    if (definition || !open || found) {
      return;
    }

    let live = true;
    void loadGlossary().then((terms) => {
      const key = term.toLowerCase();
      const match = terms.find((item) => item.term.toLowerCase() === key || item.aliases?.some((alias) => alias.toLowerCase() === key));
      if (live) setFound(match ?? null);
    });
    return () => {
      live = false;
    };
  }, [open, definition, found, term]);

  const text = definition ?? found?.definition;
  const from = source ?? found?.source;
  const link = url ?? found?.url;

  return (
    <span className="inline">
      {term}
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        aria-label={`What does ${term} mean?`}
        onClick={() => setOpen((value) => !value)}
        className="ml-1 inline-flex size-6 translate-y-1 items-center justify-center rounded-full text-primary hover:bg-primary-soft"
      >
        <HelpCircle aria-hidden className="size-4" />
      </button>
      {open && (
        <span id={id} role="note" className="my-2 block rounded-xl border border-line bg-surface-2 px-4 py-3 text-sm leading-relaxed text-ink">
          {text ?? "I don't have a definition for that yet. Ask your counselor."}
          {text && from && (
            <span className="mt-1 block text-xs text-ink-muted">
              Source:{" "}
              {link ? (
                <a href={link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline">
                  {from} <ExternalLink aria-hidden className="size-3" />
                </a>
              ) : (
                from
              )}
            </span>
          )}
        </span>
      )}
    </span>
  );
}
