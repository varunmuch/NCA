"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Dices, SkipForward } from "lucide-react";

import { Button } from "@/components/ui/Button";
import { MakeGoalButton } from "@/components/careers/MakeGoalButton";
import { Card } from "@/components/ui/Card";
import { CardSkeleton, ErrorNotice } from "@/components/ui/Feedback";
import { api } from "@/lib/api";
import type { QuickQuestion, QuickResult } from "@/types/cie";

const KIND_LABEL = { quick_quiz: "Your quick quiz", profile: "Your profile", fact: "Something you confirmed" } as const;

/**
 * The 2-minute quick quiz: one this-or-that question at a time, tap or keyboard only (no drag,
 * slider or swipe). Every control is at least 44 px tall. Matches and reasons come from the server.
 */
export function QuickQuiz() {
  const [questions, setQuestions] = useState<QuickQuestion[] | null>(null);
  const [result, setResult] = useState<QuickResult | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [auto, setAuto] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let cancelled = false;

    api
      .quickQuiz()
      .then((loaded) => {
        if (cancelled) return;
        setError("");
        setQuestions(loaded.questions);
        setResult(loaded.result);
      })
      .catch((caught) => !cancelled && setError(caught instanceof Error ? caught.message : "Couldn't load the quiz."));

    return () => {
      cancelled = true;
    };
  }, [attempt]);

  if (error) return <ErrorNotice message={error} onRetry={() => setAttempt((value) => value + 1)} />;
  if (!questions) return <CardSkeleton lines={4} />;

  const total = questions.length;

  async function finish(finalAnswers: Record<string, string>, finalAuto: string[]) {
    setSubmitting(true);
    setProblem("");

    try {
      setResult(await api.submitQuickQuiz(finalAnswers, finalAuto));
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : "That didn't save. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  function advance(nextAnswers: Record<string, string>, nextAuto: string[]) {
    if (index + 1 >= total) {
      void finish(nextAnswers, nextAuto);
    } else {
      setIndex(index + 1);
    }
  }

  function choose(question: QuickQuestion, optionId: string, picked = false) {
    const nextAnswers = { ...answers, [question.id]: optionId };
    const nextAuto = picked ? [...auto.filter((id) => id !== question.id), question.id] : auto.filter((id) => id !== question.id);
    setAnswers(nextAnswers);
    setAuto(nextAuto);
    advance(nextAnswers, nextAuto);
  }

  function skip(question: QuickQuestion) {
    const nextAnswers = { ...answers };
    delete nextAnswers[question.id];
    setAnswers(nextAnswers);
    setAuto(auto.filter((id) => id !== question.id));
    advance(nextAnswers, auto.filter((id) => id !== question.id));
  }

  if (result) {
    return (
      <div className="mx-auto max-w-3xl space-y-6 pb-10">
        <div>
          <h1 className="font-display text-[1.75rem] font-semibold leading-tight text-ink sm:text-[2rem]">
            {result.matches.length === 3 ? "3 careers to check out" : result.matches.length === 1 ? "1 career to check out" : `${result.matches.length} careers to check out`}
          </h1>
          <p className="mt-1.5 text-ink-muted">{result.note}</p>
          {result.fewer_matches && (
            <p data-testid="fewer-matches" className="mt-1.5 text-ink-muted">
              Only {result.matches.length === 1 ? "1 career fits" : `${result.matches.length} careers fit`} your answers well, so that is all we are showing.
            </p>
          )}
        </div>
        <ul className="space-y-4">
          {result.matches.map((match) => (
            <li key={match.slug}>
              <Card className="p-4 sm:p-5">
                <h2 className="text-lg font-semibold text-ink">
                  <Link href={`/explore/${match.slug}`} className="inline-flex min-h-11 items-center underline-offset-2 hover:underline">
                    {match.title}
                  </Link>
                </h2>
                {match.reasons.map((reason) => (
                  <div key={reason.text}>
                    <p className="mt-1 text-[15px] leading-relaxed text-ink">{reason.text}</p>
                    <p className="mt-2 text-sm text-ink-muted">From: {Array.from(new Set(reason.signals.map((signal) => KIND_LABEL[signal.kind]))).join(", ")}</p>
                  </div>
                ))}
                {match.bridge && (
                  <p className="mt-2 text-sm leading-relaxed text-ink-muted">
                    {match.bridge.note}{" "}
                    <a href={match.bridge.url} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
                      {match.bridge.source}
                    </a>
                    , as of {match.bridge.as_of}
                  </p>
                )}
                <MakeGoalButton title={match.title} className="mt-3 w-full sm:w-auto" />
              </Card>
            </li>
          ))}
        </ul>
        <div className="flex flex-col gap-3 sm:flex-row">
          <Link
            href="/profile?tab=quiz"
            className="inline-flex h-12 items-center justify-center gap-2 rounded-full bg-primary px-6 font-semibold text-on-primary"
          >
            Take the full interest quiz <ArrowRight aria-hidden className="size-4" />
          </Link>
          <Button
            variant="secondary"
            size="lg"
            onClick={() => {
              setResult(null);
              setIndex(0);
              setAnswers({});
              setAuto([]);
            }}
          >
            Do the quick quiz again
          </Button>
        </div>
      </div>
    );
  }

  const question = questions[index];
  const current = answers[question.id];

  return (
    <div className="mx-auto max-w-xl space-y-6 pb-10">
      <div>
        <h1 className="font-display text-[1.75rem] font-semibold leading-tight text-ink sm:text-[2rem]">Find 3 careers in 2 minutes</h1>
        <p className="mt-1.5 text-ink-muted">Tap the one you like more. You can skip any question.</p>
      </div>

      <p role="status" aria-live="polite" className="text-sm font-semibold text-ink-muted">
        {index + 1} of {total}
      </p>

      <fieldset disabled={submitting} className="space-y-3">
        <legend className="mb-3 text-xl font-semibold text-ink">{question.prompt}</legend>
        {question.options.map((option) => (
          <button
            key={option.id}
            type="button"
            aria-pressed={current === option.id}
            onClick={() => choose(question, option.id)}
            className={`flex min-h-16 w-full items-center rounded-2xl border-2 px-4 py-3 text-left text-base font-semibold text-ink focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)] disabled:opacity-60 ${
              current === option.id ? "border-primary bg-primary-softer" : "border-line bg-surface hover:border-primary"
            }`}
          >
            {option.label}
          </button>
        ))}
      </fieldset>

      {problem && (
        <p role="alert" className="rounded-xl bg-warm-soft px-4 py-3 text-sm text-ink">
          {problem}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" disabled={index === 0 || submitting} onClick={() => setIndex(index - 1)} icon={<ArrowLeft aria-hidden className="size-4" />}>
          Back
        </Button>
        <Button variant="ghost" disabled={submitting} onClick={() => skip(question)} icon={<SkipForward aria-hidden className="size-4" />}>
          Skip
        </Button>
        <Button
          variant="ghost"
          disabled={submitting}
          onClick={() => choose(question, question.options[Math.floor(Math.random() * question.options.length)].id, true)}
          icon={<Dices aria-hidden className="size-4" />}
        >
          Pick for me
        </Button>
      </div>
    </div>
  );
}
