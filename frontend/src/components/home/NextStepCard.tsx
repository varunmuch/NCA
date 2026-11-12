"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, Check, Clock } from "lucide-react";

import { Button } from "@/components/ui/Button";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import type { NextStep } from "@/types/cie";

function dueLabel(date: string) {
  const parsed = new Date(`${date}T12:00:00`);
  return Number.isNaN(parsed.getTime()) ? date : parsed.toLocaleDateString(undefined, { month: "long", day: "numeric" });
}

/** The one thing to do next, from the next-step engine. A date shows only with its source. */
export function NextStepCard({ primary, alternatives = [] }: { primary: NextStep; alternatives?: NextStep[] }) {
  const [step, setStep] = useState<NextStep | null>(primary);
  const [others, setOthers] = useState<NextStep[]>(alternatives.slice(0, 2));
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function act(action: "done" | "snooze") {
    if (!step) return;
    setBusy(true);
    try {
      const next = await api.actOnNextStep(step.id, action);
      setStep(next.primary);
      setOthers((next.alternatives ?? []).slice(0, 2));
      toast(action === "done" ? "Nice work. Here is what's next." : "Okay. We'll bring it back later.");
    } catch (error) {
      toast(error instanceof Error ? error.message : "That didn't save. Please try again.", "error");
    } finally {
      setBusy(false);
    }
  }

  if (!step) {
    return (
      <section aria-labelledby="next-step-title" className="rounded-[var(--radius-card)] bg-primary p-6 text-white sm:p-7">
        <h2 id="next-step-title" className="text-xl font-semibold">You&apos;re all caught up</h2>
        <p className="mt-2 text-white/95">Ask your counselor what to explore next.</p>
      </section>
    );
  }

  const how = step.how.slice(0, 3);

  return (
    <section aria-labelledby="next-step-title" className="rounded-[var(--radius-card)] bg-primary p-4 text-white sm:p-7">
      <p className="text-sm font-semibold text-white/95">{step.id === "setup:quick_quiz" ? "Start here" : "Your next step"}</p>
      <h2 id="next-step-title" className="mt-1 text-lg font-semibold leading-snug sm:text-2xl">
        {step.title}
      </h2>
      <p className="mt-1.5 max-w-xl text-[15px] leading-snug text-white/95 sm:mt-2 sm:text-base sm:leading-relaxed">{step.why}</p>

      {how.length > 0 && (
        <ol className="mt-2 hidden max-w-xl list-decimal space-y-1 pl-5 leading-relaxed text-white/95 sm:mt-3 sm:block">
          {how.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ol>
      )}

      <p className="mt-2 flex flex-wrap sm:mt-3 items-center gap-x-4 gap-y-1 text-sm text-white/95">
        <span className="inline-flex items-center gap-1.5">
          <Clock aria-hidden className="size-4" />
          About {step.minutes} min
        </span>
        {step.due_date && step.source && (
          <span>
            Due {dueLabel(step.due_date)} (
            <a href={step.source.url} target="_blank" rel="noreferrer" className="underline">
              {step.source.name}
            </a>
            , checked {step.source.as_of})
          </span>
        )}
      </p>
      {step.done_when && (
        <p className="mt-2 hidden max-w-xl text-sm text-white/95 sm:block">
          <span className="font-semibold">You&apos;re done when:</span> {step.done_when}
        </p>
      )}

      {/* Phones: the same how-to and done-when, folded so the card stays short. */}
      {(how.length > 0 || step.done_when) && (
        <details className="mt-2 text-sm text-white/95 sm:hidden">
          <summary className="cursor-pointer font-semibold underline underline-offset-2">How to do it</summary>
          {how.length > 0 && (
            <ol className="mt-2 list-decimal space-y-1 pl-5 leading-relaxed">
              {how.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ol>
          )}
          {step.done_when && (
            <p className="mt-2">
              <span className="font-semibold">You&apos;re done when:</span> {step.done_when}
            </p>
          )}
        </details>
      )}

      <div className="mt-4 grid grid-cols-2 gap-2 sm:mt-5 sm:flex sm:flex-wrap sm:items-center sm:gap-3">
        <Link
          href={step.href}
          className="press col-span-2 inline-flex h-11 items-center justify-center gap-2 rounded-full border-2 border-black/5 bg-sunny px-5 text-[15px] font-semibold text-ink shadow-[var(--shadow-raised)]"
        >
          <ArrowRight aria-hidden className="size-4" />
          {step.cta}
        </Link>
        <Button variant="secondary" size="sm" loading={busy} icon={<Check aria-hidden className="size-4" />} onClick={() => void act("done")}>
          Done
        </Button>
        <Button variant="secondary" size="sm" disabled={busy} onClick={() => void act("snooze")}>
          Not now
        </Button>
      </div>

      {others.length > 0 && (
        <details className="mt-5 border-t border-white/30 pt-3">
          <summary className="cursor-pointer text-sm font-semibold text-white">Other things you could do</summary>
          <ul className="mt-2 space-y-2">
            {others.map((item) => (
              <li key={item.id}>
                <Link href={item.href} className="font-medium underline">
                  {item.title}
                </Link>
                <span className="text-sm text-white/90"> · about {item.minutes} min</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
