import { Check } from "lucide-react";

import type { HomeSummary } from "@/types/cie";

type Stage = { key: string; label: string; done: boolean; detail: string };

/** The five stages of the journey, worked out from what the student has already done. */
function stagesFor(home: HomeSummary): Stage[] {
  const record = home.record;
  const journey = home.journey;

  return [
    { key: "grade", label: "Grade", done: Boolean(home.grade_level), detail: home.grade_level || "Add your grade" },
    { key: "quiz", label: "Quiz", done: Boolean(record?.riasec), detail: record?.riasec ? `Type ${record.riasec}` : "Take the quiz" },
    { key: "goal", label: "Goal", done: Boolean(journey?.goal || record?.major), detail: journey?.goal || record?.major || "Pick a goal" },
    { key: "plan", label: "Plan", done: Boolean(home.plan), detail: home.plan ? "Plan started" : "Build your path" },
    { key: "college", label: "College", done: Boolean(journey?.college), detail: journey?.college?.name || "Find colleges" },
  ];
}

export function ProgressStepper({ home }: { home: HomeSummary }) {
  const stages = stagesFor(home);
  const current = stages.findIndex((stage) => !stage.done);
  const finished = stages.filter((stage) => stage.done).length;

  return (
    <section aria-labelledby="stepper-title" className="rounded-[var(--radius-card)] border border-line bg-surface p-5 sm:p-6">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="stepper-title" className="font-semibold text-ink">
          Your journey
        </h2>
        <span className="text-sm font-semibold tabular-nums text-primary">{finished} of 5 done</span>
      </div>
      <ol className="mt-4 grid grid-cols-5 gap-1">
        {stages.map((stage, index) => (
          <li key={stage.key} aria-current={index === current ? "step" : undefined} className="flex min-w-0 flex-col items-center gap-1.5 text-center">
            <span
              className={`flex size-8 items-center justify-center rounded-full text-sm font-bold ${
                stage.done
                  ? "bg-primary text-white"
                  : index === current
                    ? "border-2 border-primary bg-surface text-primary"
                    : "border border-line-strong bg-surface-2 text-ink-soft"
              }`}
            >
              {stage.done ? <Check aria-hidden className="size-4" /> : index + 1}
            </span>
            <span className="text-xs font-semibold text-ink">{stage.label}</span>
            <span className="w-full truncate text-[11px] text-ink-muted max-sm:hidden">{stage.detail}</span>
            <span className="sr-only">{stage.done ? "Done" : index === current ? "Next" : "Not yet"}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
