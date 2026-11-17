"use client";

import Link from "next/link";
import { useState } from "react";
import { Check, ExternalLink, MessageCircle, Minus, Pencil, Plus, Sparkles, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { TextInput } from "@/components/ui/Field";
import { askCounselor } from "@/lib/counselor-events";
import { surveyNote } from "@/lib/education";
import type { PlanDetail, PlanResource, PlanRevision, PlanStep } from "@/types/cie";

import { BrightFuturesCard } from "@/components/college/BrightFuturesCard";

import { CommunityHours } from "./CommunityHours";
import { CostCompare } from "./CostCompare";
import { TrackSheets, TrackYearLine } from "@/components/track/TrackYear";

import { PlanPathway } from "./PlanPathway";

export type TabKey = "month" | "school" | "college" | "certs" | "careers" | "hours";

const TABS: { key: TabKey; label: string }[] = [
  { key: "month", label: "This month" },
  { key: "school", label: "Classes" },
  { key: "college", label: "Major, colleges & scholarships" },
  { key: "certs", label: "Certifications & skills" },
  { key: "careers", label: "Careers" },
  { key: "hours", label: "Community hours" },
];

const STAGE_WORDS: Record<string, string> = {
  explore: "try new things",
  "narrow down": "narrow your choices",
  prepare: "get ready",
  "decide and apply": "decide and apply",
};

/** "Grade 10" + "Narrow down" -> "10th grade: narrow your choices". */
function stageLabel(grade: number | string, name: string) {
  const n = Number(grade);
  const ordinal = n === 9 ? "9th" : n === 10 ? "10th" : n === 11 ? "11th" : n === 12 ? "12th" : `Grade ${grade}`;
  const words = STAGE_WORDS[name.toLowerCase()] ?? name.toLowerCase();

  return Number.isNaN(n) ? `${ordinal}: ${words}` : `${ordinal} grade: ${words}`;
}

function dollars(value: number) {
  return value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

/** Hands a question to the floating counselor, right on this page. */
export function AskButton({ question, children }: { question: string; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={() => askCounselor(question)}
      className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-primary/25 bg-white px-3 py-1 text-xs font-semibold text-primary-ink hover:border-primary/50 hover:bg-primary-softer"
    >
      <MessageCircle aria-hidden className="size-3.5" />
      {children}
    </button>
  );
}

/** A real program, competition or site a step points to, with its official link. */
function ResourceChip({ resource }: { resource: PlanResource }) {
  return (
    <a
      href={resource.url}
      target="_blank"
      rel="noreferrer"
      title={resource.description}
      className="mt-2 inline-flex max-w-full items-center gap-1.5 rounded-full border border-teal/30 bg-teal-soft px-3 py-1 text-xs font-semibold text-teal hover:border-teal"
    >
      <span className="truncate">{resource.title}</span>
      <span className="font-normal text-teal">· {resource.kind}</span>
      <ExternalLink aria-hidden className="size-3 shrink-0" />
    </a>
  );
}

/** How this version differs from the last one, listed by code. */
function WhatChanged({ revision }: { revision: PlanRevision }) {
  const extras = [
    ...revision.record_updates.map((update) => `Updated your profile: ${update.label.toLowerCase()} ${update.old != null ? `${update.old} → ` : ""}${update.new}`),
    ...revision.actions.map((action) => action.charAt(0).toUpperCase() + action.slice(1)),
  ];

  return (
    <section aria-labelledby="what-changed" className="rounded-[var(--radius-card)] border border-primary/20 bg-primary-softer p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="what-changed" className="flex items-center gap-2 font-semibold text-ink">
          <Sparkles aria-hidden className="size-4 text-primary" /> What changed in this version
        </h2>
        <span className="text-xs text-ink-muted">Compared with version {revision.previous_version}</span>
      </div>
      {revision.request && (
        <p className="mt-1 text-sm text-ink-muted">
          {revision.by === "agent" ? (
            <>Updated automatically: {revision.request.replace(/^Update the plan because /, "").replace(/\. Keep what still fits.*$/, "")}</>
          ) : (
            <>You asked: &ldquo;{revision.request}&rdquo;</>
          )}
        </p>
      )}
      {revision.summary && <p className="mt-2 text-sm text-ink">{revision.summary}</p>}

      {revision.changes.length > 0 ? (
        <ul className="mt-4 grid gap-3 md:grid-cols-2">
          {revision.changes.map((change) => (
            <li key={change.part} className="rounded-xl border border-line bg-white/80 p-3.5 text-sm">
              <p className="font-semibold text-ink">{change.part}</p>
              {change.added.map((item) => (
                <p key={`+${item}`} className="mt-1 flex gap-1.5 text-accent-ink">
                  <Plus aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                  {item}
                </p>
              ))}
              {change.removed.map((item) => (
                <p key={`-${item}`} className="mt-1 flex gap-1.5 text-ink-muted line-through decoration-ink-soft/60">
                  <Minus aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                  {item}
                </p>
              ))}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-ink-muted">Nothing in the lists changed. Try asking for something more specific, like cheaper colleges or more AP classes.</p>
      )}

      {(revision.applied.length > 0 || extras.length > 0) && (
        <ul className="mt-3 space-y-1 text-xs text-ink-muted">
          {revision.applied.length > 0 && <li>Applied: {revision.applied.join("; ")}.</li>}
          {extras.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

/**
 * Plans written since Phase 5: the next 3 steps this month first, up to 3
 * careers with official pay and education, and the rest folded away.
 */
export function SimplePlan({
  plan,
  saved,
  taskBusy,
  onToggle,
  onSaveSteps,
  initialTab,
}: {
  initialTab?: string;
  plan: PlanDetail;
  saved: boolean;
  taskBusy: number | null;
  onToggle: (taskId: number | undefined) => void;
  onSaveSteps: (steps: PlanStep[]) => Promise<boolean>;
}) {
  const content = plan.content;
  const steps = content.next_steps ?? [];
  const taskIds = content.next_action_task_ids ?? [];
  const careers = content.careers ?? [];
  const [editing, setEditing] = useState<PlanStep[] | null>(null);
  const [busy, setBusy] = useState(false);
  const done = steps.filter((step, index) => !step.past && (plan.task_status ?? {})[String(taskIds[index])] === "done").length;
  const currentCount = steps.filter((step) => !step.past).length;
  const sources = [...new Set(careers.flatMap((career) => [career.pay_source, career.outlook_source]).filter(Boolean))];

  const pathway = content.pathway;
  const [tab, setTab] = useState<TabKey>(TABS.some((item) => item.key === initialTab) ? (initialTab as TabKey) : "month");
  return (
    <div className="space-y-8">
      {content.revision && <WhatChanged revision={content.revision} />}
      <div role="tablist" aria-label="Your path" className="-mx-1 flex gap-1 overflow-x-auto border-b border-line px-1">
        {TABS.filter((item) => item.key !== "careers" || careers.length > 0).map((item) => (
          <button
            key={item.key}
            type="button"
            role="tab"
            id={`tab-${item.key}`}
            aria-selected={tab === item.key}
            aria-controls={`panel-${item.key}`}
            onClick={() => setTab(item.key)}
            className={`-mb-px shrink-0 border-b-2 px-3.5 py-2.5 text-sm font-semibold transition-colors ${
              tab === item.key ? "border-primary text-ink" : "border-transparent text-ink-muted hover:text-ink"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "month" && (
        <div role="tabpanel" id="panel-month" aria-labelledby="tab-month" className="space-y-6">
          <section aria-labelledby="next-steps" className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="next-steps" className="text-xl font-bold text-ink">
                  Your next 3 steps this month
                </h2>
                <p className="mt-1 text-sm text-ink-muted">
                  {saved
                    ? `${done} of ${currentCount} done.`
                    : "Save the plan to check these off as you go."}
                  {content.stage ? ` ${stageLabel(content.stage.grade, content.stage.name)}.` : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditing(steps.map((step) => ({ ...step })))}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-semibold text-ink-muted hover:bg-surface-2 hover:text-ink"
              >
                <Pencil aria-hidden className="size-3.5" /> Edit
              </button>
            </div>

            <ol className="mt-5 space-y-4">
              {[...steps.map((step, index) => ({ step, index })).filter((entry) => !entry.step.past), ...steps.map((step, index) => ({ step, index })).filter((entry) => entry.step.past)].map(({ step, index }) => {
                const taskId = taskIds[index];
                const isDone = Boolean(taskId) && (plan.task_status ?? {})[String(taskId)] === "done";

                return (
                  <li key={`${step.title}-${index}`} className={`flex gap-4 ${step.past ? "opacity-80" : ""}`}>
                    {saved && taskId ? (
                      <button
                        type="button"
                        role="checkbox"
                        aria-checked={isDone}
                        aria-label={`Mark "${step.title}" ${isDone ? "not done" : "done"}`}
                        disabled={taskBusy === taskId}
                        onClick={() => onToggle(taskId)}
                        className={`mt-0.5 relative flex size-7 shrink-0 items-center justify-center rounded-full border-2 after:absolute after:-inset-2 after:content-[''] transition-colors disabled:opacity-50 ${
                          isDone ? "border-accent bg-accent text-on-accent" : "border-line-strong hover:border-accent"
                        }`}
                      >
                        {isDone && <Check aria-hidden className="size-4" />}
                      </button>
                    ) : (
                      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-sm font-bold text-ink-muted">
                        {index + 1}
                      </span>
                    )}
                    <div>
                      {step.past && (
                        <p className="mb-0.5 inline-block rounded-full bg-surface-2 px-2 py-0.5 text-xs font-semibold text-ink-muted">This date has passed</p>
                      )}
                      <p className={`font-semibold leading-snug ${isDone || step.past ? "text-ink-muted" : "text-ink"} ${isDone ? "line-through" : ""}`}>{step.title}</p>
                      {step.why && <p className="mt-0.5 text-sm leading-relaxed text-ink-muted">{step.why}</p>}
                      {step.how && (
                        <p className="mt-1.5 rounded-lg bg-surface-2 px-3 py-2 text-sm leading-relaxed text-ink">
                          <span className="font-semibold">How: </span>
                          {step.how}
                        </p>
                      )}
                      {step.resource && <ResourceChip resource={step.resource} />}
                    </div>
                  </li>
                );
              })}
            </ol>
          </section>

          {(content.this_year ?? []).length > 0 && (
            <section className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
              <h2 className="text-lg font-bold text-ink">The rest of this year</h2>
              <div className="mt-4 space-y-5">
                {(content.this_year ?? []).map((period) => (
                  <div key={period.period}>
                    <h3 className="font-semibold text-ink">{period.period}</h3>
                    <ul className="mt-2 space-y-1.5 text-ink">
                      {period.steps.map((item, index) => {
                        const step = typeof item === "string" ? { text: item } : item;

                        return (
                          <li key={`${step.text}-${index}`} className={`flex gap-2.5 ${"past" in step && step.past ? "opacity-80" : ""}`}>
                            <span aria-hidden className="mt-2 size-2 shrink-0 rounded-full bg-primary" />
                            <div>
                              {"past" in step && step.past && (
                                <p className="mb-0.5 inline-block rounded-full bg-surface-2 px-2 py-0.5 text-xs font-semibold text-ink-muted">This date has passed</p>
                              )}
                              <p className={"past" in step && step.past ? "text-ink-muted" : "text-ink"}>{step.text}</p>
                              {"how" in step && step.how && <p className="mt-0.5 text-sm leading-relaxed text-ink-muted">{step.how}</p>}
                              {"resource" in step && step.resource && <ResourceChip resource={step.resource} />}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {tab === "school" && (
        <div role="tabpanel" id="panel-school" aria-labelledby="tab-school" className="space-y-6">
          <TrackYearLine info={plan.track ?? (pathway?.track ? { approved: true, track: pathway.track, track_year: pathway.track_year, sheet_notes: pathway.sheet_notes, citation: pathway.citation } : null)} />
          {pathway?.sheets && pathway.sheets.length > 0 && <TrackSheets sheets={pathway.sheets} citation={pathway.citation} />}
          {!pathway?.sheets?.length && plan.track?.sheets && plan.track.sheets.length > 0 && <TrackSheets sheets={plan.track.sheets} citation={plan.track.citation} />}
          {pathway && <PlanPathway pathway={pathway} only={["courses"]} bare />}
          {(content.high_school ?? []).length > 0 && (
            <section className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
              <h2 className="text-lg font-bold text-ink">Your focus each year</h2>
              <dl className="mt-4 space-y-3">
                {content.high_school!.map((item) => (
                  <div key={item.grade} className="grid gap-1 sm:grid-cols-[8rem_1fr]">
                    <dt className="text-sm font-semibold text-ink-muted">{item.grade}</dt>
                    <dd className="text-ink">{item.focus}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
        </div>
      )}

      {tab === "college" && (
        <div role="tabpanel" id="panel-college" aria-labelledby="tab-college" className="space-y-6">
          {pathway?.summary && <p className="leading-relaxed text-ink-muted">{pathway.summary}</p>}
          {pathway?.major_minor && (
            <section className="grid gap-3 rounded-[var(--radius-card)] border border-line bg-primary-softer p-5 sm:grid-cols-2 sm:p-6">
              <div>
                <p className="text-xs font-semibold text-primary">Your major</p>
                <p className="font-display text-xl font-semibold text-ink">{pathway.major_minor.major.title}</p>
                <p className="mt-1 text-sm leading-relaxed text-ink-muted">{pathway.major_minor.why_major}</p>
                <AskButton question={`Why is ${pathway.major_minor.major.title} my major? What else could fit?`}>Ask about my major</AskButton>
              </div>
              <div>
                <p className="text-xs font-semibold text-pink">Your minor</p>
                <p className="font-display text-xl font-semibold text-ink">{pathway.major_minor.minor.title}</p>
                <p className="mt-1 text-sm leading-relaxed text-ink-muted">{pathway.major_minor.why_minor}</p>
                <AskButton question={`I'm not sure about ${pathway.major_minor.minor.title} as my minor. What would fit me better?`}>Change my minor</AskButton>
              </div>
              <Link href="/profile?tab=quiz" className="text-sm font-semibold text-primary hover:underline sm:col-span-2">
                See all three major and minor options
              </Link>
            </section>
          )}
          {pathway && <PlanPathway pathway={pathway} only={["majors", "colleges"]} bare />}
          {pathway && pathway.colleges.length > 0 && (
            <CostCompare options={pathway.colleges.map((college) => ({ id: college.id, name: college.name }))} />
          )}
          {pathway?.bright_futures && <BrightFuturesCard data={pathway.bright_futures} />}
          {(content.after_high_school ?? []).length > 0 && (
            <section className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
              <h2 className="text-lg font-bold text-ink">Other routes after high school</h2>
              <ul className="mt-4 space-y-2.5">
                {content.after_high_school!.map((item) => (
                  <li key={item.route}>
                    <span className="font-medium text-ink">{item.route}: </span>
                    <span className="text-ink-muted">{item.description}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {tab === "certs" && (
        <div role="tabpanel" id="panel-certs" aria-labelledby="tab-certs" className="space-y-6">
          {pathway && <PlanPathway pathway={pathway} only={["certifications"]} bare />}
          {(content.skills ?? []).length > 0 && (
            <section className="rounded-[var(--radius-card)] border border-line bg-surface p-6 sm:p-7">
              <h2 className="text-lg font-bold text-ink">Skills to build</h2>
              <ul className="mt-4 space-y-2.5">
                {content.skills!.map((item) => (
                  <li key={item.skill}>
                    <span className="font-medium text-ink">{item.skill}: </span>
                    <span className="text-ink-muted">{item.how}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {tab === "hours" && (
        <div role="tabpanel" id="panel-hours" aria-labelledby="tab-hours">
          <CommunityHours />
        </div>
      )}

      {tab === "careers" && (
        <div role="tabpanel" id="panel-careers" aria-labelledby="tab-careers">
          {careers.length > 0 && (
            <section aria-labelledby="plan-careers">
              <h2 id="plan-careers" className="text-lg font-bold">
                Careers you&apos;re exploring
              </h2>
              <ul className="mt-3 grid gap-3 md:grid-cols-3">
                {careers.map((career) => (
                  <li key={career.slug} className="flex flex-col rounded-[var(--radius-card)] border border-line bg-surface p-5">
                    <p className="text-xs font-semibold text-ink-muted">{career.family_label}</p>
                    <Link href={`/explore/${career.slug}`} className="mt-1 font-bold leading-snug text-ink hover:underline">
                      {career.title}
                    </Link>
                    {career.why && <p className="mt-2 text-sm leading-relaxed text-ink-muted">{career.why}</p>}
                    <dl className="mt-auto space-y-1 border-t border-line pt-3 text-sm">
                      {career.pay_median ? (
                        <div>
                          <dt className="sr-only">Pay</dt>
                          <dd className="text-ink">
                            <span className="font-semibold">{dollars(career.pay_median)}</span> typical pay a year
                            {career.pay_median_florida ? ` (${dollars(career.pay_median_florida)} in Florida)` : ""}
                          </dd>
                        </div>
                      ) : null}
                      {career.education && (
                        <div>
                          <dt className="sr-only">Education</dt>
                          <dd className="text-ink-muted">Typical start: {career.education}</dd>
                        </div>
                      )}
                      {surveyNote(career.education, career.education_survey?.levels, career.education_survey?.small_sample) && (
                        <div>
                          <dt className="sr-only">What workers report</dt>
                          <dd className="text-ink">{surveyNote(career.education, career.education_survey?.levels, career.education_survey?.small_sample)}</dd>
                        </div>
                      )}
                    </dl>
                  </li>
                ))}
              </ul>
              {sources.length > 0 && (
                <p className="mt-2 text-xs text-ink-muted">
                  Typical pay is the median: half earn more, half earn less. From {sources.join(" and ")}.
                </p>
              )}
            </section>
          )}
        </div>
      )}

      {(content.based_on || (content.grounding?.removed.length ?? 0) > 0) && (
        <div className="space-y-1 text-sm text-ink-muted">
          {content.based_on && <p>How this plan was made: {content.based_on}</p>}
          {(content.grounding?.removed.length ?? 0) > 0 && (
            <p>We left out a figure we couldn&apos;t verify. Your school counselor can help with current numbers.</p>
          )}
        </div>
      )}


      <Dialog open={editing !== null} onClose={() => setEditing(null)} title="Edit your next steps">
        <div className="space-y-3">
          {(editing ?? []).map((step, index) => (
            <div key={index} className="flex gap-2">
              <TextInput
                aria-label={`Step ${index + 1}`}
                value={step.title}
                maxLength={90}
                onChange={(event) =>
                  setEditing((items) => items!.map((item, itemIndex) => (itemIndex === index ? { ...item, title: event.target.value } : item)))
                }
              />
              <button
                type="button"
                aria-label={`Remove step ${index + 1}`}
                onClick={() => setEditing((items) => items!.filter((_, itemIndex) => itemIndex !== index))}
                className="flex size-11 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-danger-soft hover:text-danger"
              >
                <Trash2 aria-hidden className="size-4" />
              </button>
            </div>
          ))}
          {(editing?.length ?? 0) < 5 && (
            <Button
              variant="secondary"
              size="sm"
              icon={<Plus aria-hidden className="size-4" />}
              onClick={() => setEditing((items) => [...(items ?? []), { title: "", why: "" }])}
            >
              Add a step
            </Button>
          )}
          <div className="flex justify-end gap-2 border-t border-line pt-4">
            <Button variant="ghost" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button
              loading={busy}
              onClick={async () => {
                setBusy(true);
                const ok = await onSaveSteps((editing ?? []).filter((step) => step.title.trim()));
                setBusy(false);

                if (ok) {
                  setEditing(null);
                }
              }}
            >
              Save steps
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
