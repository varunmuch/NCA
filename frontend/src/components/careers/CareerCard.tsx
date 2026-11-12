"use client";

import Link from "next/link";
import { useState } from "react";
import {
  Bookmark,
  BookmarkCheck,
  Briefcase,
  ChefHat,
  Cpu,
  DraftingCompass,
  FlaskConical,
  GraduationCap,
  HeartPulse,
  Leaf,
  Palette,
  Scale,
  TrendingDown,
  TrendingUp,
  Wrench,
  type LucideIcon,
} from "lucide-react";

import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import type { CareerFit, CareerSummary, SavedNextAction } from "@/types/cie";

// Each career family has its own color: a soft tile, a solid stripe, a text color.
type FamilyStyle = { icon: LucideIcon; tile: string; band: string; text: string; chip: string };

const COLORS = {
  sky: { tile: "bg-sky-soft text-sky", band: "bg-sky", text: "text-sky", chip: "bg-sky-soft text-sky" },
  orange: { tile: "bg-violet-soft text-violet", band: "bg-violet", text: "text-violet", chip: "bg-violet-soft text-violet" },
  teal: { tile: "bg-teal-soft text-teal", band: "bg-teal", text: "text-teal", chip: "bg-teal-soft text-teal" },
  green: { tile: "bg-accent-soft text-accent", band: "bg-accent", text: "text-accent-ink", chip: "bg-accent-soft text-accent-ink" },
  red: { tile: "bg-pink-soft text-pink", band: "bg-pink", text: "text-pink", chip: "bg-pink-soft text-pink" },
  yellow: { tile: "bg-sunny-soft text-sun-ink", band: "bg-sunny", text: "text-sun-ink", chip: "bg-sunny-soft text-sun-ink" },
  navy: { tile: "bg-primary-soft text-primary", band: "bg-primary", text: "text-primary", chip: "bg-primary-soft text-primary" },
};

const FAMILY_STYLES: Record<string, FamilyStyle> = {
  technology: { icon: Cpu, ...COLORS.sky },
  engineering: { icon: DraftingCompass, ...COLORS.orange },
  science: { icon: FlaskConical, ...COLORS.teal },
  environment: { icon: Leaf, ...COLORS.green },
  health: { icon: HeartPulse, ...COLORS.red },
  arts: { icon: Palette, ...COLORS.yellow },
  education: { icon: GraduationCap, ...COLORS.navy },
  hospitality: { icon: ChefHat, ...COLORS.orange },
  business: { icon: Briefcase, ...COLORS.yellow },
  law: { icon: Scale, ...COLORS.navy },
  trades: { icon: Wrench, ...COLORS.red },
};

export function familyStyle(family: string): FamilyStyle {
  return FAMILY_STYLES[family] ?? { icon: Briefcase, ...COLORS.navy };
}

export function FamilyIcon({ family, size = "md" }: { family: string; size?: "sm" | "md" | "lg" }) {
  const { icon: Icon } = familyStyle(family);
  const tile = "bg-primary-soft text-primary";
  const box = size === "lg" ? "size-14 rounded-2xl" : size === "sm" ? "size-8 rounded-lg" : "size-10 rounded-xl";
  const glyph = size === "lg" ? "size-7" : size === "sm" ? "size-4" : "size-5";

  return (
    <span aria-hidden className={`flex shrink-0 items-center justify-center ${box} ${tile}`}>
      <Icon className={glyph} />
    </span>
  );
}

export function SaveCareerButton({
  slug,
  title,
  saved: initialSaved,
  onChange,
  variant = "icon",
}: {
  slug: string;
  title: string;
  saved: boolean;
  onChange?: (saved: boolean) => void;
  variant?: "icon" | "button";
}) {
  const [saved, setSaved] = useState(initialSaved);
  const [busy, setBusy] = useState(false);
  const [action, setAction] = useState<SavedNextAction | null>(null);
  const toast = useToast();

  async function toggle() {
    const next = !saved;
    setBusy(true);
    setSaved(next);

    try {
      const result = await api.setCareerSaved(slug, next);
      onChange?.(next);
      toast(next ? `Saved ${title}` : `Removed ${title} from saved careers`);
      if (next && result.next_action) {
        setAction(result.next_action);
      }
    } catch (error) {
      setSaved(!next);
      toast(error instanceof Error ? error.message : "Couldn't update saved careers.", "error");
    } finally {
      setBusy(false);
    }
  }

  const Icon = saved ? BookmarkCheck : Bookmark;

  if (variant === "button") {
    return (
      <>
        <button
          type="button"
          onClick={toggle}
          disabled={busy}
          aria-pressed={saved}
          className={`inline-flex h-11 items-center gap-2 rounded-full border px-5 text-[15px] font-semibold transition-colors disabled:opacity-60 ${
            saved
              ? "border-accent/30 bg-accent-softer text-accent-ink"
              : "border-line-strong bg-surface text-ink hover:bg-surface-2"
          }`}
        >
          <Icon aria-hidden className="size-4" />
          {saved ? "Saved" : "Save career"}
        </button>
        {action && (
          <div role="status" className="mt-3 max-w-sm rounded-xl bg-accent-softer px-4 py-3 text-sm leading-relaxed text-ink">
            <p className="font-semibold">A good next move: {action.title}</p>
            <p className="text-ink-muted">{action.why} About {action.minutes} min.</p>
            {action.link && (
              <Link href={action.link} className="font-semibold text-primary underline">
                Go there
              </Link>
            )}
          </div>
        )}
      </>
    );
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={busy}
      aria-pressed={saved}
      aria-label={saved ? `Remove ${title} from saved careers` : `Save ${title}`}
      title={saved ? "Saved" : "Save"}
      className={`relative z-10 flex size-9 shrink-0 items-center justify-center rounded-full transition-colors disabled:opacity-60 ${
        saved ? "bg-accent-soft text-accent-ink" : "text-ink-soft hover:bg-surface-2 hover:text-ink"
      }`}
    >
      <Icon aria-hidden className="size-[18px]" />
    </button>
  );
}

// Bold the words of `text` that start with any of the query's words.
function Highlight({ text, query }: { text: string; query?: string }) {
  const terms = (query ?? "")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((term) => term.length >= 3)
    .map((term) => (term.length > 4 && term.endsWith("s") ? term.slice(0, -1) : term));

  if (!terms.length) {
    return <>{text}</>;
  }

  return (
    <>
      {text.split(/(\s+)/).map((word, index) => {
        const bare = word.toLowerCase().replace(/[^a-z0-9]/g, "");
        return bare && terms.some((term) => bare.startsWith(term)) ? (
          <mark key={index} className="rounded-sm bg-sun-soft px-0.5 text-ink">
            {word}
          </mark>
        ) : (
          word
        );
      })}
    </>
  );
}

export function money(value: number): string {
  return `$${Math.round(value).toLocaleString("en-US")}`;
}

/** Pay, growth and education facts for a career. Missing values stay null; nothing is guessed. */
export function careerFacts(career: CareerSummary) {
  const fl = career.median_pay_fl ?? null;
  const us = career.median_pay_us ?? null;
  const pay = fl != null ? { label: "Florida median pay", value: money(fl) } : us != null ? { label: "US median pay", value: money(us) } : null;
  return { pay, growth: career.growth_pct ?? null, education: career.education || null, usPay: us, flPay: fl };
}

export function GrowthText({ value }: { value: number }) {
  const Icon = value < 0 ? TrendingDown : TrendingUp;
  return (
    <span className="inline-flex items-center gap-1">
      <Icon aria-hidden className="size-3.5" />
      {value > 0 ? "+" : ""}
      {value}% growth
      <span className="sr-only"> over 10 years</span>
    </span>
  );
}

function CareerFacts({ career }: { career: CareerSummary }) {
  const { pay, growth, education } = careerFacts(career);
  if (!pay && growth == null && !education) return null;
  return (
    <p data-testid="career-facts" className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-medium text-ink-muted">
      {pay && (
        <span>
          {pay.label} {pay.value}
        </span>
      )}
      {growth != null && <GrowthText value={growth} />}
      {education && <span>{education}</span>}
    </p>
  );
}

export function CareerCard({
  career,
  fit,
  query,
  compareSelected,
  onCompareToggle,
}: {
  career: CareerSummary;
  fit?: CareerFit | null;
  query?: string;
  compareSelected?: boolean;
  onCompareToggle?: () => void;
}) {
  const hint = query ? career.match_hint : null;
  const style = familyStyle(career.family);
  const topReason = fit && !fit.little_to_go_on ? fit.reasons[0] : null;
  const moreReasons = fit && !fit.little_to_go_on ? Math.max(0, fit.reasons.length - 1) : 0;
  const fallbackReason = !topReason ? career.match_reasons?.[0] : null;

  return (
    <article className="group relative flex flex-col rounded-[var(--radius-card)] border border-line bg-surface p-4 transition-[box-shadow,border-color] duration-200 hover:border-primary/40 hover:shadow-[var(--shadow-card)]">
      <div className="flex items-start gap-3">
        <FamilyIcon family={career.family} />
        <div className="min-w-0 flex-1">
          <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${style.chip}`}>{career.family_label}</span>
          <h3 className="mt-1 text-[17px] font-bold leading-snug text-ink">
            <Link
              href={`/explore/${career.slug}`}
              className="after:absolute after:inset-0 after:rounded-[var(--radius-card)] focus-visible:outline-none focus-visible:after:shadow-[var(--shadow-focus)]"
            >
              <Highlight text={career.title} query={query} />
            </Link>
          </h3>
        </div>
        <SaveCareerButton slug={career.slug} title={career.title} saved={Boolean(career.saved)} />
      </div>

      {topReason ? (
        <p className="mt-2 text-sm leading-relaxed text-ink-muted">
          <span className="font-semibold text-accent-ink">Why it might fit: </span>
          {topReason.text}
          <span className="block text-xs text-ink-soft">From: {topReason.source}</span>
          {moreReasons > 0 && <span className="mt-0.5 block text-xs font-semibold text-primary-ink">+{moreReasons} more on the career page</span>}
        </p>
      ) : fallbackReason ? (
        <p className="mt-2 line-clamp-3 text-sm leading-relaxed text-ink-muted">
          <span className="font-semibold text-accent-ink">Why it might fit: </span>
          {fallbackReason}
        </p>
      ) : (
        <p className="mt-2 line-clamp-2 text-sm leading-relaxed text-ink-muted">{career.description}</p>
      )}

      <CareerFacts career={career} />

      {hint && (
        <p className="mt-2 line-clamp-2 border-l-2 border-line-strong pl-3 text-sm leading-relaxed text-ink-muted">
          <span className="font-semibold text-ink">{hint.field}: </span>
          <Highlight text={hint.text} query={query} />
        </p>
      )}

      {onCompareToggle && (
        <div className="mt-3 flex items-center justify-between gap-2">
          <p className="truncate text-xs text-ink-soft">{career.subjects.slice(0, 2).join(" · ")}</p>
          <label className="relative z-10 -my-1.5 flex min-h-11 min-w-11 cursor-pointer items-center gap-2 text-xs font-semibold text-ink-muted">
            <input
              type="checkbox"
              checked={Boolean(compareSelected)}
              onChange={onCompareToggle}
              className="size-4 accent-[var(--color-primary)]"
            />
            Compare
          </label>
        </div>
      )}
    </article>
  );
}
