"use client";

import Image from "next/image";
import Link from "next/link";
import { ArrowRight, Target, Zap } from "lucide-react";

import { timeAgo } from "@/lib/format";
import type { HomeSummary } from "@/types/cie";

import { CareerJourney } from "./CareerJourney";
import { TrackPrompt } from "@/components/track/TrackPrompt";

import { NextStepCard } from "./NextStepCard";
import { AgentActivity } from "./AgentActivity";
import { ProgressStepper } from "./ProgressStepper";

function greeting() {
  const hour = new Date().getHours();

  if (hour < 12) {
    return "Good morning";
  }

  return hour < 18 ? "Good afternoon" : "Good evening";
}

function ContinueList({ home }: { home: HomeSummary }) {
  const rows: { key: string; label: string; title: string; href: string; meta?: string; tone: string }[] = [];
  const conversation = home.latest_conversation;

  if (conversation) {
    rows.push({
      key: `chat-${conversation.id}`,
      label: "Conversation",
      title: conversation.title,
      href: `/counselor/${conversation.id}`,
      meta: timeAgo(conversation.updated_at),
      tone: "text-primary",
    });
  }

  for (const career of home.careers.filter((item) => item.saved).slice(0, 3)) {
    rows.push({ key: `career-${career.slug}`, label: "Saved career", title: career.title, href: `/explore/${career.slug}`, tone: "text-primary" });
  }

  if (rows.length === 0) {
    return null;
  }

  return (
    <section aria-labelledby="continue-title">
      <h2 id="continue-title" className="font-semibold text-ink">
        Pick up where you left off
      </h2>
      <ul className="mt-3 divide-y divide-line rounded-[var(--radius-card)] border border-line bg-surface">
        {rows.map((row) => (
          <li key={row.key}>
            <Link href={row.href} className="group flex items-center gap-4 px-5 py-3.5 hover:bg-primary-softer">
              <span className={`w-28 shrink-0 text-sm font-medium max-sm:w-24 ${row.tone}`}>{row.label}</span>
              <span className="min-w-0 flex-1 truncate font-medium text-ink">{row.title}</span>
              {row.meta && <span className="hidden text-sm text-ink-soft sm:inline">{row.meta}</span>}
              <ArrowRight aria-hidden className="size-4 shrink-0 text-ink-soft group-hover:text-ink" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The greeting sits on the school photo: a wide, short banner, scaled evenly (never stretched) and trimmed
 * top and bottom. A dark fade at the bottom keeps the white text readable on any part of the photo.
 */
function SchoolBanner({ home }: { home: HomeSummary }) {
  return (
    <header className="relative flex min-h-48 w-full items-end overflow-hidden rounded-[var(--radius-card)] border border-line sm:aspect-[16/5] sm:min-h-0">
      <Image
        src="/brand/neocity-academy-building.jpg"
        alt="The NeoCity Academy building in Kissimmee, Florida"
        fill
        sizes="(min-width: 1024px) 1024px, 100vw"
        loading="eager"
        fetchPriority="high"
        className="object-cover object-[50%_45%]"
      />
      <div aria-hidden className="absolute inset-0 bg-gradient-to-t from-black/75 via-black/35 to-black/0" />
      <div className="relative w-full p-5 sm:p-7">
        <h1 className="font-display text-[1.75rem] font-semibold leading-tight text-white [text-shadow:0_1px_8px_rgb(0_0_0/0.45)] sm:text-[2.25rem]">
          {greeting()}
          {home.name ? `, ${home.name}` : ""}.
        </h1>
        <p className="mt-1 text-white/90 [text-shadow:0_1px_6px_rgb(0_0_0/0.5)]">Every career starts with one small step. Here&apos;s yours.</p>
        {home.journey?.goal && (
          <p data-testid="home-goal" className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3 py-1 text-sm font-semibold text-[#17171c]">
            <Target aria-hidden className="size-4" /> Your goal: {home.journey.goal}
          </p>
        )}
      </div>
    </header>
  );
}

export function HomeDashboard({ home }: { home: HomeSummary }) {
  return (
    <div className="space-y-6">
      {/* In order: the greeting on the school photo, the career path road, then the next step. */}
      <div className="mx-auto max-w-5xl space-y-6">
        <SchoolBanner home={home} />
        {home.journey && <CareerJourney journey={home.journey} />}
        <TrackPrompt />
        <NextStepCard primary={home.next_step} alternatives={home.next_step_alternatives} />
      </div>
      <div className="mx-auto max-w-3xl space-y-6">
        {home.next_step.id !== "setup:quick_quiz" && (
          <Link
            href="/quick-quiz"
            className="flex min-h-11 items-center gap-2 rounded-[var(--radius-card)] border border-line bg-surface px-4 py-3 text-[15px] font-semibold text-ink hover:border-primary/40 hover:bg-primary-softer"
          >
            <Zap aria-hidden className="size-4 text-primary" /> Find 3 careers in 2 minutes
            <ArrowRight aria-hidden className="ml-auto size-4 text-ink-soft" />
          </Link>
        )}
        <ProgressStepper home={home} />
        <AgentActivity />
        <ContinueList home={home} />
      </div>
    </div>
  );
}
