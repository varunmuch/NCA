"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Target } from "lucide-react";

import { RecordsInviteCard } from "@/components/documents/RecordsInviteCard";
import { useStudent } from "@/components/layout/StudentContext";
import { api } from "@/lib/api";
import type { NextStep, PlanDetail } from "@/types/cie";

/**
 * The goal, this week's step (the same step Home shows) and, once, the records invite.
 * The step comes with the plan; until the server sends it we read the same next-step Home uses.
 */
export function PlanGuide({ plan }: { plan: PlanDetail }) {
  const { me } = useStudent();
  const goal = me.profile.career_aspiration;
  const [fetched, setFetched] = useState<NextStep | null>(null);
  const given = plan.week_step !== undefined;
  const step = given ? plan.week_step : fetched;
  const invite = plan.records_invite;

  useEffect(() => {
    if (given) return;
    let live = true;
    api
      .nextStep()
      .then((data) => live && setFetched(data.primary))
      .catch(() => undefined);

    return () => {
      live = false;
    };
  }, [given]);

  return (
    <div className="space-y-4">
      {goal && (
        <p data-testid="plan-goal" className="inline-flex items-center gap-1.5 rounded-full bg-accent-softer px-3 py-1 text-sm font-semibold text-accent-ink">
          <Target aria-hidden className="size-4" /> Your goal: {goal}
        </p>
      )}

      {step && (
        <section aria-labelledby="week-step-title" className="rounded-[var(--radius-card)] bg-primary p-5 text-white">
          <h2 id="week-step-title" className="text-sm font-semibold text-white/95">
            This week&apos;s step
          </h2>
          <p className="mt-1 text-lg font-semibold leading-snug">{step.title}</p>
          {step.why && <p className="mt-1 text-[15px] leading-snug text-white/95">{step.why}</p>}
          <Link
            href={step.href}
            className="press mt-3 inline-flex min-h-11 items-center gap-2 rounded-full border-2 border-black/5 bg-sunny px-5 text-[15px] font-semibold text-ink"
          >
            <ArrowRight aria-hidden className="size-4" /> {step.cta}
          </Link>
        </section>
      )}

      {invite?.show && invite.missing.length > 0 && <RecordsInviteCard missing={invite.missing} />}
    </div>
  );
}
