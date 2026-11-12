"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";

import { timeAgo } from "@/lib/format";
import type { HomeSummary } from "@/types/cie";

import { AgentActivity } from "./AgentActivity";
import { ProgressStepper } from "./ProgressStepper";

function greeting() {
  const hour = new Date().getHours();

  if (hour < 12) {
    return "Good morning";
  }

  return hour < 18 ? "Good afternoon" : "Good evening";
}

/** The one thing to do next, chosen by the backend from the student's records. */
function NextStep({ home }: { home: HomeSummary }) {
  const step = home.next_step;

  return (
    <section
      aria-labelledby="next-step-title"
      className="relative overflow-hidden rounded-[var(--radius-card)] bg-primary p-6 text-white sm:p-7"
    >
      <p className="relative text-sm font-semibold text-white/95">Your next step</p>
      <h2 id="next-step-title" className="relative mt-1 text-xl font-semibold leading-snug sm:text-2xl">
        {step.title}
      </h2>
      <p className="relative mt-2 max-w-xl leading-relaxed text-white/95">{step.description}</p>
      <Link
        href={step.href}
        className="press relative mt-5 inline-flex h-11 items-center gap-2 rounded-full border-2 border-black/5 bg-sunny px-5 text-[15px] font-semibold text-ink shadow-[var(--shadow-raised)]"
      >
        <ArrowRight aria-hidden className="size-4" />
        {step.cta}
      </Link>
    </section>
  );
}

function Greeting({ home }: { home: HomeSummary }) {
  return (
    <header>
      <h1 className="font-display text-[1.75rem] font-semibold leading-tight text-ink sm:text-[2.25rem]">
        {greeting()}
        {home.name ? `, ${home.name}` : ""}.
      </h1>
      <p className="mt-1 text-ink-muted">Every career starts with one small step. Here&apos;s yours.</p>
    </header>
  );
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
    rows.push({ key: `career-${career.slug}`, label: "Saved career", title: career.title, href: `/explore/${career.slug}`, tone: "text-pink" });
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

export function HomeDashboard({ home }: { home: HomeSummary }) {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Greeting home={home} />
      <NextStep home={home} />
      <ProgressStepper home={home} />
      <AgentActivity />
      <ContinueList home={home} />
    </div>
  );
}
