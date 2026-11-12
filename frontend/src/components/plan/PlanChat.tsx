"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Send } from "lucide-react";

import { CounselorAvatar } from "@/components/counselor/MessageBubble";
import { Button } from "@/components/ui/Button";
import { Markdown } from "@/components/ui/Markdown";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import type { PlanDetail, PlanStep, ProgressStatus } from "@/types/cie";

import { GeneratingPlan } from "./PlanGenerator";
import { composePlanRequest, emptyAnswers, type PlanAnswers } from "./planRequest";
import { SimplePlan } from "./SimplePlan";

type Bubble = { id: number; role: "counselor" | "student"; text: string; tone?: "care" | "error" };

type Question = {
  key: keyof PlanAnswers;
  ask: string;
  label: string;
  taps: string[];
  placeholder: string;
};

const QUESTIONS: Question[] = [
  {
    key: "career",
    ask: "Hi! Do you have a career in mind?",
    label: "Or type a career",
    taps: ["Yes, I have one", "Still figuring it out"],
    placeholder: "Like nurse or game designer",
  },
  {
    key: "focus",
    ask: "What should I focus on?",
    label: "Or type what to focus on",
    taps: ["Free things only", "Stay close to home", "College prep"],
    placeholder: "Anything that matters to you",
  },
  {
    key: "time",
    ask: "How much time can you spend each week?",
    label: "Or type how much time",
    taps: ["1 hour", "2-3 hours", "5+ hours"],
    placeholder: "Like 3 hours",
  },
];

const PICK = "Pick for me";
const SKIP = "Skip";
const YES = "Yes, I have one";
const FIGURING = "Still figuring it out";
const CHANGE_IDEAS = ["Make it cheaper", "Add more free options", "Focus on college prep"];

let nextId = 1;

function bubble(role: Bubble["role"], text: string, tone?: Bubble["tone"]): Bubble {
  return { id: nextId++, role, text, tone };
}

function CounselorBubble({ item }: { item: Bubble }) {
  if (item.role === "student") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-tr-md bg-primary px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-[var(--shadow-raised)]">
          {item.text}
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-2.5">
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-white shadow-[var(--shadow-card)] ring-2 ring-primary/15">
        <CounselorAvatar />
      </span>
      <div
        className={`min-w-0 flex-1 rounded-2xl rounded-tl-md border bg-surface px-4 py-3 shadow-[var(--shadow-card)] ${
          item.tone === "care" ? "border-primary/40" : "border-line"
        }`}
      >
        <Markdown text={item.text} className="text-[16px] leading-[1.7] text-ink" />
      </div>
    </div>
  );
}

const chip =
  "rounded-full border border-primary/25 bg-primary-softer px-3.5 py-2 text-sm font-medium text-primary-ink transition-colors hover:border-primary/50 hover:bg-primary-soft disabled:opacity-60 focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)]";
const chipQuiet =
  "rounded-full border border-line-strong bg-surface px-3.5 py-2 text-sm font-medium text-ink-muted hover:text-ink disabled:opacity-60 focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)]";

/**
 * Build and change My Path by talking with the counselor: up to three short
 * questions with tap answers, then the plan beside the chat. The thread lives
 * in this component's state; the plan's own versions are the record.
 */
export function PlanChat({
  latestPlanId,
  suggestedGoal = "",
  autoStart = false,
}: {
  latestPlanId?: string | null;
  suggestedGoal?: string;
  autoStart?: boolean;
}) {
  const toast = useToast();
  const [thread, setThread] = useState<Bubble[]>(() => {
    if (latestPlanId) {
      return [bubble("counselor", "Here is your plan. Want to change something? Tell me, like “Change it to focus on free options.”")];
    }
    if (suggestedGoal && !autoStart) {
      return [
        bubble("counselor", `Let's build a plan for **${suggestedGoal}**.`),
        bubble("counselor", QUESTIONS[1].ask),
      ];
    }
    return [bubble("counselor", QUESTIONS[0].ask)];
  });
  const [answers, setAnswers] = useState<PlanAnswers>({ ...emptyAnswers, career: !latestPlanId && !autoStart ? suggestedGoal : "" });
  const [step, setStep] = useState(latestPlanId || autoStart ? 3 : suggestedGoal ? 1 : 0);
  const [typingCareer, setTypingCareer] = useState(false);
  const [plan, setPlan] = useState<PlanDetail | null>(null);
  const [planLoading, setPlanLoading] = useState(Boolean(latestPlanId));
  const [busy, setBusy] = useState<"" | "build" | "revise">("");
  const [lines, setLines] = useState<string[]>([]);
  const [clarify, setClarify] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [taskBusy, setTaskBusy] = useState<number | null>(null);
  const lastRequest = useRef<(() => void) | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const tapsRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const started = useRef(false);
  const mounted = useRef(false);

  const asking = step < QUESTIONS.length && !plan && busy === "";
  const question = QUESTIONS[Math.min(step, QUESTIONS.length - 1)];

  const say = useCallback((...items: Bubble[]) => setThread((current) => [...current, ...items]), []);

  // Open the latest plan so a follow-up changes it.
  useEffect(() => {
    if (!latestPlanId) {
      return;
    }
    let live = true;
    api
      .plan(latestPlanId)
      .then((value) => live && setPlan(value))
      .catch(() => live && say(bubble("counselor", "I couldn't open your plan just now. Please reload the page.", "error")))
      .finally(() => live && setPlanLoading(false));
    return () => {
      live = false;
    };
  }, [latestPlanId, say]);

  // Keep the newest message in view, and move focus to what to do next.
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    endRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [thread, busy]);

  useEffect(() => {
    if (!mounted.current || busy) {
      return;
    }
    if (asking) {
      (tapsRef.current?.querySelector("button") as HTMLButtonElement | null)?.focus();
    } else {
      inputRef.current?.focus();
    }
    // Focus follows the step, not every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, busy, typingCareer]);

  async function build(final: PlanAnswers) {
    const request = composePlanRequest(final);
    setBusy("build");
    setRetry(false);
    setLines([]);
    lastRequest.current = () => void build(final);

    try {
      const result = await api.streamPlan(request, (text) => setLines((current) => [...current, text]));

      if ("care" in result) {
        say(bubble("counselor", result.care.reply, "care"), bubble("counselor", "When you're ready, we can try again. " + QUESTIONS[0].ask));
        setAnswers(emptyAnswers);
        setStep(0);
        setTypingCareer(false);
      } else {
        // The stream returns the bare plan; the full detail adds checklist status and date flags.
        setPlan(await api.plan(result.id).catch(() => result));
        setStep(3);
        say(bubble("counselor", "Your plan is ready. Want to change anything? Just tell me."));
      }
    } catch (caught) {
      say(bubble("counselor", caught instanceof Error ? caught.message : "Your plan couldn't be created. Please try again.", "error"));
      setStep(3);
      setRetry(true);
    } finally {
      setBusy("");
    }
  }

  const [retry, setRetry] = useState(false);

  useEffect(() => {
    if (autoStart && !started.current && !latestPlanId) {
      started.current = true;
      void build({ ...emptyAnswers, career: suggestedGoal });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function advance(shown: string, value: string) {
    const next = { ...answers, [question.key]: value };
    say(bubble("student", shown));
    setAnswers(next);
    setTypingCareer(false);

    if (step + 1 >= QUESTIONS.length) {
      setStep(QUESTIONS.length);
      void build(next);
      return;
    }

    say(bubble("counselor", QUESTIONS[step + 1].ask));
    setStep(step + 1);
  }

  function tap(option: string) {
    if (option === YES) {
      say(bubble("student", option), bubble("counselor", "Great. Which career?"));
      setTypingCareer(true);
      return;
    }
    if (option === PICK) {
      // "Pick for me" on every question still builds a plan: leave it empty.
      advance(PICK, "");
      return;
    }
    if (option === SKIP || option === FIGURING) {
      advance(option, "");
      return;
    }
    advance(option, option);
  }

  async function revise(text: string) {
    if (!plan) {
      return;
    }
    say(bubble("student", text));
    setClarify([]);
    setDraft("");
    setBusy("revise");
    setRetry(false);
    lastRequest.current = () => void revise(text);

    try {
      const next = await api.revisePlan(plan.id, { instruction: text.trim() });

      if ("care" in next) {
        say(bubble("counselor", next.care.reply, "care"));
      } else if ("clarify" in next) {
        say(bubble("counselor", next.clarify.question));
        setClarify(next.clarify.options);
      } else {
        setPlan(await api.plan(next.id).catch(() => next));
        say(bubble("counselor", `Done. This is version ${next.version}. You can see what changed at the top of your plan.`));
      }
    } catch (caught) {
      say(bubble("counselor", caught instanceof Error ? caught.message : "I couldn't change your plan just now. Please try again.", "error"));
      setRetry(true);
    } finally {
      setBusy("");
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();

    if (!text || busy) {
      return;
    }
    setDraft("");

    if (asking) {
      advance(text, text);
      return;
    }

    void revise(text);
  }

  async function toggleTask(taskId: number | undefined) {
    if (!taskId || !plan) {
      return;
    }
    const next: ProgressStatus = (plan.task_status ?? {})[String(taskId)] === "done" ? "not_started" : "done";
    setTaskBusy(taskId);

    try {
      await api.updateTask(taskId, { status: next });
      setPlan((value) => (value ? { ...value, task_status: { ...(value.task_status ?? {}), [String(taskId)]: next } } : value));
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't update that step.", "error");
    } finally {
      setTaskBusy(null);
    }
  }

  async function saveSteps(steps: PlanStep[]) {
    if (!plan) {
      return false;
    }
    try {
      setPlan(await api.updatePlan(plan.id, { next_steps: steps }));
      return true;
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't update your steps.", "error");
      return false;
    }
  }

  const taps = typingCareer ? [] : question.taps.map((item) => item);
  const inputLabel = !asking ? "Tell your counselor what to change" : typingCareer ? "Which career?" : question.label;
  const showPlanArea = Boolean(plan) || busy !== "" || planLoading;

  return (
    <div className={showPlanArea ? "grid gap-6 lg:grid-cols-[minmax(0,24rem)_minmax(0,1fr)] lg:items-start" : "mx-auto max-w-2xl"}>
      <section aria-label="Plan chat" className="min-w-0 space-y-4 rounded-[var(--radius-card)] border border-line bg-surface-2/40 p-4 sm:p-5 lg:sticky lg:top-4">
        <div role="log" aria-live="polite" aria-label="Conversation with your counselor" className="space-y-3">
          {thread.map((item) => (
            <CounselorBubble key={item.id} item={item} />
          ))}
          <div ref={endRef} />
        </div>

        {busy === "build" && !plan && (
          <p role="status" className="text-sm text-ink-muted">
            Building your plan. You can watch the steps on the right or below.
          </p>
        )}

        {asking && (
          <div ref={tapsRef} role="group" aria-label={question.ask} className="flex flex-wrap gap-2">
            {taps.map((option) => (
              <button key={option} type="button" className={chip} onClick={() => tap(option)}>
                {option}
              </button>
            ))}
            <button type="button" className={chip} onClick={() => tap(PICK)}>
              {PICK}
            </button>
            <button type="button" className={chipQuiet} onClick={() => tap(SKIP)}>
              {SKIP}
            </button>
          </div>
        )}

        {!asking && !busy && clarify.length > 0 && (
          <div role="group" aria-label="Quick answers" className="flex flex-wrap gap-2">
            {clarify.map((option) => (
              <button key={option} type="button" className={chip} onClick={() => void revise(option)}>
                {option}
              </button>
            ))}
          </div>
        )}

        {!asking && !busy && plan && clarify.length === 0 && (
          <div role="group" aria-label="Ideas for changes" className="flex flex-wrap gap-2">
            {CHANGE_IDEAS.map((idea) => (
              <button key={idea} type="button" className={chip} onClick={() => void revise(`Change it: ${idea.toLowerCase()}`)}>
                {idea}
              </button>
            ))}
          </div>
        )}

        {retry && !busy && (
          <Button size="sm" variant="secondary" onClick={() => lastRequest.current?.()}>
            Try again
          </Button>
        )}

        {(asking || (plan && !busy)) && (
          <form onSubmit={submit} className="space-y-2">
            <label htmlFor="plan-chat-input" className="block text-sm font-semibold text-ink">
              {inputLabel}
            </label>
            <div className="flex items-end gap-2">
              <textarea
                id="plan-chat-input"
                ref={inputRef}
                rows={2}
                value={draft}
                maxLength={asking ? 200 : 1000}
                placeholder={asking ? question.placeholder : "Change it to…"}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    submit(event);
                  }
                }}
                className="min-h-11 w-full rounded-[var(--radius-input)] border border-line-strong bg-surface px-3.5 py-2.5 leading-relaxed text-ink placeholder:text-ink-soft focus:border-primary focus:outline-none focus:shadow-[var(--shadow-focus)]"
              />
              <Button type="submit" size="md" disabled={!draft.trim()} aria-label="Send" icon={<Send aria-hidden className="size-[18px]" />} />
            </div>
          </form>
        )}
      </section>

      {showPlanArea && (
        <section aria-label="Your plan" className="min-w-0">
          {busy === "build" && <GeneratingPlan lines={lines} />}
          {busy === "revise" && <GeneratingPlan label="Changing your plan" />}
          {!busy && planLoading && <p role="status" className="text-ink-muted">Opening your plan…</p>}
          {!busy && plan && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-display text-xl font-semibold text-ink">{plan.title}</h2>
                <Link href={`/plan/${plan.id}`} className="inline-flex items-center gap-1.5 text-sm font-semibold text-primary hover:underline">
                  Open full plan <ArrowRight aria-hidden className="size-4" />
                </Link>
              </div>
              {plan.content.schema === 2 ? (
                <SimplePlan plan={plan} saved={plan.status === "saved"} taskBusy={taskBusy} onToggle={toggleTask} onSaveSteps={saveSteps} />
              ) : (
                <p className="text-ink-muted">{plan.content.career_direction}</p>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
