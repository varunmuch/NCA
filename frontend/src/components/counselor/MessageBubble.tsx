"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  CircleHelp,
  Compass,
  FileUp,
  Layers,
  Map,
  Loader2,
  MessageCircle,
  RefreshCw,
  RotateCcw,
  Route,
  Target,
  UserRoundPen,
  X,
  Zap,
} from "lucide-react";

import { RecordsInviteCard } from "@/components/documents/RecordsInviteCard";
import { SetGoalButton } from "@/components/careers/SetGoalButton";
import { CollegeList } from "@/components/college/CollegeList";

import { FamilyIcon } from "@/components/careers/CareerCard";
import { Markdown } from "@/components/ui/Markdown";
import { TermHint } from "@/components/ui/TermHint";
import { api } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { AgentAction, CareerSuggestion, ConfirmCard, InfoRequest, ChatMessage, CounselorAction, MessageMetadata, RecordUpdate, StudentFact } from "@/types/cie";

import { ModuleResult } from "./ModuleResult";

export const ACTION_META: Record<CounselorAction, { label: string; icon: typeof Target; prompt?: string }> = {
  build_plan: { label: "Build my career plan", icon: Map },
  explore_careers: { label: "Explore careers", icon: Compass },
  upload_document: { label: "Upload resume or transcript", icon: FileUp },
  update_profile: { label: "Update my profile", icon: UserRoundPen },
  skill_check: { label: "Skill check", icon: Target, prompt: "Can you do a skill check for the career we're talking about?" },
  project_ideas: { label: "Project ideas", icon: Layers, prompt: "Can you suggest a project I could build for this career?" },
  certificates: { label: "Certificates & courses", icon: BookOpen, prompt: "Which certificates or courses could help me with this career?" },
  interview_practice: { label: "Interview practice", icon: MessageCircle, prompt: "Help me practice for an interview related to this career." },
  career_roadmap: { label: "Build My Path", icon: Route },
};

/** The school's own mark: who is talking, without AI sparkle. */
export function CounselorAvatar({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  const box = size === "lg" ? "size-12" : size === "sm" ? "size-6" : "size-7";

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src="/brand/neocity-knight-mark.png" alt="" aria-hidden className={`${box} shrink-0 object-contain`} />
  );
}

/** The page the counselor opened for the career the student named. */
function OpenCareer({ page, onSend }: { page: NonNullable<MessageMetadata["open_career"]>; onSend?: (text: string) => void }) {
  if (page.draft) {
    // A web-sourced draft: a plain link chip, no goal or save buttons.
    return (
      <Link
        href={page.href ?? `/explore/draft/${page.slug}`}
        className="mt-4 inline-flex min-h-11 items-center rounded-full border-2 border-dashed border-line-strong bg-surface-2 px-4 text-sm font-semibold text-ink hover:bg-surface"
      >
        Open the draft page (not yet checked)
      </Link>
    );
  }

  return (
    <div className="mt-4 rounded-xl border border-line bg-surface p-4">
      <p className="text-sm text-ink-muted">{page.created ? "New career page" : "Career page"}</p>
      <p className="mt-0.5 text-lg font-semibold text-ink">{page.title}</p>
      {page.note && <p className="mt-1 text-sm leading-relaxed text-ink-muted">{page.note}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => onSend?.(`Make ${page.title} my goal and build My Path for it`)}
          className="inline-flex min-h-11 items-center rounded-full bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover"
        >
          Build My Path
        </button>
        <Link
          href={`/explore/${page.slug}`}
          className="inline-flex min-h-11 items-center rounded-full border border-line-strong px-4 text-sm font-semibold text-ink hover:bg-surface-2"
        >
          Open {page.title}
        </Link>
        <SetGoalButton title={page.title} size="sm" />
      </div>
    </div>
  );
}

function CareerSuggestions({ items }: { items: CareerSuggestion[] }) {
  return (
    <div className="mt-4 grid gap-2.5 sm:grid-cols-2">
      {items.map((item) => {
        const body = (
          <>
            <div className="flex items-start gap-3">
              <FamilyIcon family={item.family} size="sm" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold leading-snug text-ink">{item.title}</p>
                {item.family_label && <p className="text-xs text-ink-muted">{item.family_label}</p>}
              </div>
              {item.slug && <ArrowUpRight aria-hidden className="size-4 shrink-0 text-ink-soft group-hover:text-primary" />}
            </div>
            {item.why && <p className="mt-2 text-sm leading-relaxed text-ink-muted">{item.why}</p>}
          </>
        );

        return item.slug ? (
          <Link
            key={item.title}
            href={`/explore/${item.slug}`}
            className="group rounded-2xl border border-line bg-surface p-3.5 transition-[border-color,box-shadow] hover:border-primary/30 hover:shadow-[var(--shadow-card)]"
          >
            {body}
          </Link>
        ) : (
          <div key={item.title} className="rounded-2xl border border-line bg-surface p-3.5">
            {body}
          </div>
        );
      })}
    </div>
  );
}

/** The counselor asks for what it needs: a quick form, or a link to add it. */
function InfoRequestCard({ request, onSend, disabled }: { request: InfoRequest; onSend: (text: string) => void; disabled: boolean }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [sent, setSent] = useState(false);
  const parts = [
    values.sat && `I got ${values.sat} on the SAT`,
    values.act && `I got ${values.act} on the ACT`,
    values.service_hours && `I have ${values.service_hours} volunteer hours`,
  ].filter(Boolean);

  if (sent) {
    return null;
  }

  return (
    <div className="mt-4 rounded-xl border border-sun/30 bg-sun-soft/50 p-3.5">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-sun-ink">
        <CircleHelp aria-hidden className="size-3.5" /> I need a little more from you
      </p>
      {request.fields.length > 0 && (
        <form
          className="mt-2.5 flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();

            if (parts.length) {
              setSent(true);
              onSend(parts.join(" and ") + ".");
            }
          }}
        >
          {request.fields.map((field) => (
            <label key={field.id} className="text-xs font-medium text-ink">
              {field.label}
              <input
                inputMode="numeric"
                value={values[field.id] ?? ""}
                onChange={(event) => setValues({ ...values, [field.id]: event.target.value.replace(/\D/g, "").slice(0, 4) })}
                placeholder={field.placeholder}
                className="mt-1 block w-28 rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink focus:border-primary focus:outline-none"
              />
            </label>
          ))}
          <button
            type="submit"
            disabled={disabled || parts.length === 0}
            className="min-h-11 rounded-full bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover disabled:opacity-50"
          >
            Send
          </button>
          {request.keys.includes("tests") && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                setSent(true);
                onSend("I haven't taken the SAT or ACT yet.");
              }}
              className="min-h-11 rounded-full border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink-muted hover:text-ink disabled:opacity-50"
            >
              Haven&apos;t taken one yet
            </button>
          )}
        </form>
      )}
      {request.links.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-2">
          {request.links.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-sun/40 bg-surface px-3.5 text-sm font-semibold text-sun-ink hover:bg-sun-soft"
            >
              {link.label} <ArrowUpRight aria-hidden className="size-3.5" />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

/** What the counselor did or started for the student this turn. */
function AgentActions({ actions }: { actions: AgentAction[] }) {
  const [finished, setFinished] = useState<{ title: string; href: string } | null>(null);
  const running = actions.some((action) => action.running);

  // Follow a background job right here, so nobody has to leave the chat.
  useEffect(() => {
    if (!running) {
      return;
    }

    let cancelled = false;
    let timer: number | undefined;

    const check = () =>
      api
        .agentActivity()
        .then((data) => {
          if (cancelled) {
            return;
          }

          if (data.running) {
            timer = window.setTimeout(check, 4000);
          } else {
            const latest = data.items.find((item) => item.kind === "refresh_plan" || item.kind === "refresh_majors");

            if (latest) {
              setFinished({ title: latest.title, href: latest.href });
            }
          }
        })
        .catch(() => undefined);

    void check();

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [running]);

  return (
    <div className="mt-4 rounded-xl border border-primary/20 bg-primary-softer p-3.5">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-primary">
        <Zap aria-hidden className="size-3.5" /> What I did
      </p>
      <ul className="mt-2 space-y-1.5 text-sm">
        {actions.map((action) => (
          <li key={action.text} className="flex items-start gap-2 text-ink">
            {action.running && !finished ? (
              <Loader2 aria-hidden className="mt-0.5 size-4 shrink-0 animate-spin text-primary" />
            ) : (
              <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
            )}
            <span>
              {action.text.charAt(0).toUpperCase() + action.text.slice(1)}
              {action.href && (
                <>
                  {" "}
                  <Link href={action.href} className="font-semibold text-primary hover:underline">
                    Open
                  </Link>
                </>
              )}
            </span>
          </li>
        ))}
        {finished && (
          <li className="flex items-start gap-2 font-semibold text-accent-ink" role="status">
            <Check aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>
              {finished.title}.{" "}
              {finished.href && (
                <Link href={finished.href} className="text-primary hover:underline">
                  Open
                </Link>
              )}
            </span>
          </li>
        )}
      </ul>
    </div>
  );
}

/** What the counselor changed in the student's record this turn, with an undo. */
function RecordUpdates({ updates }: { updates: RecordUpdate[] }) {
  const [undone, setUndone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function undo() {
    setBusy(true);

    try {
      await api.updateAcademicProfile(Object.fromEntries(updates.map((update) => [update.field, update.old ?? ""])));
      setUndone(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-4 rounded-xl border border-teal/30 bg-teal-soft/60 p-3.5" role="status">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-teal">
        <RefreshCw aria-hidden className="size-3.5" />
        {undone ? "Change undone" : "I updated your profile"}
      </p>
      <ul className="mt-2 space-y-1 text-sm">
        {updates.map((update) => (
          <li key={update.field} className={`text-ink ${undone ? "line-through opacity-60" : ""}`}>
            <span className="text-ink-muted">{update.label}: </span>
            {update.old != null && update.old !== "" ? <span className="text-ink-muted">{update.old} → </span> : null}
            <span className="font-semibold">{update.new}</span>
          </li>
        ))}
      </ul>
      {!undone && (
        <p className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          Your colleges, Bright Futures check and plan now use this.
          <button type="button" onClick={undo} disabled={busy} className="font-semibold text-primary hover:underline disabled:opacity-60">
            Undo
          </button>
          <Link href="/profile" className="font-semibold text-primary hover:underline">
            See my profile
          </Link>
        </p>
      )}
    </div>
  );
}

function ProposedFacts({ facts }: { facts: StudentFact[] }) {
  const [states, setStates] = useState<Record<number, StudentFact["status"]>>(() =>
    Object.fromEntries(facts.map((fact) => [fact.id, fact.status]))
  );
  const [busy, setBusy] = useState<number | null>(null);

  async function set(fact: StudentFact, status: "confirmed" | "dismissed") {
    setBusy(fact.id);

    try {
      await api.updateFact(fact.id, { status });
      setStates((current) => ({ ...current, [fact.id]: status }));
    } catch {
      // Leave it unchanged; the student can manage it on their profile.
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="mt-4 rounded-xl border border-line bg-surface p-3.5">
      <p className="text-xs font-semibold text-accent-ink">Remember this about you?</p>
      <ul className="mt-2 space-y-2">
        {facts.map((fact) => {
          const status = states[fact.id];

          return (
            <li key={fact.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="text-ink">
                <span className="text-ink-muted">{fact.category_label}: </span>
                <span className="font-semibold">{fact.value}</span>
              </span>
              {status === "suggested" ? (
                <span className="flex gap-1.5">
                  <button
                    type="button"
                    disabled={busy === fact.id}
                    onClick={() => set(fact, "confirmed")}
                    className="inline-flex items-center gap-1 rounded-full bg-accent px-3 py-1 text-xs font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-60"
                  >
                    <Check aria-hidden className="size-3.5" /> Save
                  </button>
                  <button
                    type="button"
                    disabled={busy === fact.id}
                    onClick={() => set(fact, "dismissed")}
                    aria-label={`Don't save ${fact.value}`}
                    className="inline-flex items-center rounded-full border border-line-strong bg-surface px-2 py-1 text-xs font-semibold text-ink-muted hover:text-ink disabled:opacity-60"
                  >
                    <X aria-hidden className="size-3.5" />
                  </button>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-accent-ink">
                  {status === "confirmed" ? (
                    <>
                      <Check aria-hidden className="size-3.5" /> Saved to your profile
                    </>
                  ) : (
                    "Not saved"
                  )}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** One tap to make a stated goal or a chosen step official. Nothing changes until the tap; Undo puts it back. */
function ConfirmCardView({ card, messageId, chosen }: { card: ConfirmCard; messageId: number | null; chosen: boolean }) {
  const [done, setDone] = useState(chosen);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const label = card.kind === "goal" ? `Make ${card.title} my goal` : "Make this my next step";

  async function change(accept: boolean) {
    setBusy(true);
    setProblem("");

    try {
      if (card.kind === "goal") {
        await api.updateProfile({ career_aspiration: accept ? card.title : (card.previous ?? "") });
      } else if (accept) {
        if (messageId == null) {
          return;
        }

        await api.chooseNextStep(messageId);
      } else {
        await api.unchooseNextStep();
      }

      setDone(accept);
    } catch {
      setProblem("That didn't save. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-4 rounded-xl border border-primary/25 bg-primary-softer p-3.5" data-testid="confirm-card">
      {card.kind === "next_step" && <p className="mb-2 text-sm text-ink">{card.title}</p>}
      <div className="flex flex-wrap items-center gap-2" aria-live="polite">
        {done ? (
          <>
            <span className="text-sm font-semibold text-primary-ink">
              {card.kind === "goal" ? `${card.title} is now your goal.` : "Saved as your next step."}
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={() => void change(false)}
              className="min-h-11 rounded-full border border-line-strong bg-surface px-4 text-sm font-medium text-ink disabled:opacity-50"
            >
              Undo
            </button>
          </>
        ) : (
          <button
            type="button"
            disabled={busy || (card.kind === "next_step" && messageId == null)}
            onClick={() => void change(true)}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-full bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover disabled:opacity-50"
          >
            <Check aria-hidden className="size-4" /> {label}
          </button>
        )}
      </div>
      {problem && <p role="alert" className="mt-2 text-sm text-ink">{problem}</p>}
    </div>
  );
}

export function MessageBubble({
  message,
  isLast,
  onQuickReply,
  onAction,
  onRetry,
  onRegenerate,
  disabled,
  compact = false,
}: {
  message: ChatMessage;
  isLast: boolean;
  onQuickReply: (text: string) => void;
  onAction: (action: CounselorAction) => void;
  onRetry: () => void;
  onRegenerate?: () => void;
  disabled: boolean;
  // The floating counselor: no avatar column, tighter padding.
  compact?: boolean;
}) {
  const { metadata } = message;

  if (message.role === "user") {
    return (
      <div className="flex justify-end animate-[var(--animate-fade-up)]">
        <div className="max-w-[85%] sm:max-w-[75%]">
          <div className="whitespace-pre-wrap rounded-2xl rounded-tr-md bg-primary px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-[var(--shadow-raised)]">
            {message.content}
          </div>
          {message.created_at && (
            <p className="mt-1 pr-1 text-right text-[11px] text-ink-soft">{formatTime(message.created_at)}</p>
          )}
        </div>
      </div>
    );
  }

  if (metadata.error) {
    return (
      <div>
        <div role="alert" className="rounded-xl border border-line bg-surface px-4 py-3 text-sm">
          <p className="text-ink">I couldn&apos;t answer just now. Your message is saved.</p>
          <button
            type="button"
            onClick={onRetry}
            disabled={disabled}
            className="mt-2 inline-flex items-center gap-1.5 font-semibold text-primary hover:underline disabled:opacity-60"
          >
            <RotateCcw aria-hidden className="size-3.5" /> Try again
          </button>
        </div>
      </div>
    );
  }

  // At most one card and three chips per reply, however many arrive.
  const suggestions = (metadata.career_suggestions ?? []).slice(0, 1);
  const actions = metadata.suggested_actions ?? [];
  const facts = metadata.proposed_facts ?? [];
  const quickReplies = isLast ? (metadata.quick_replies ?? []).slice(0, 3) : [];

  // No entrance animation: the reply streams in, and the saved message that
  // replaces the streamed one must not flash.
  return (
    <div className="flex items-start gap-2.5 sm:gap-3">
      {!compact && (
        <span className="mt-0.5 hidden size-9 shrink-0 items-center justify-center rounded-full bg-white shadow-[var(--shadow-card)] ring-2 ring-primary/15 sm:flex">
          <CounselorAvatar />
        </span>
      )}
      <div className={`min-w-0 flex-1 rounded-2xl rounded-tl-md border border-line bg-surface shadow-[var(--shadow-card)] ${compact ? "px-3.5 py-3 text-[15px]" : "px-4 py-3.5 sm:px-5"}`}>
        {metadata.streaming && (
          <span className="sr-only" aria-live="polite">
            Your counselor is writing
          </span>
        )}
        {message.content && (
          <Markdown
            text={message.content}
            className={`text-[16px] leading-[1.75] text-ink ${metadata.streaming ? "[&>*:last-child]:after:ml-0.5 [&>*:last-child]:after:inline-block [&>*:last-child]:after:h-[1.05em] [&>*:last-child]:after:w-[2px] [&>*:last-child]:after:translate-y-[0.2em] [&>*:last-child]:after:animate-pulse [&>*:last-child]:after:bg-ink-muted [&>*:last-child]:after:content-['']" : ""}`}
          />
        )}

        {!metadata.streaming && (metadata.glossary?.length ?? 0) > 0 && (
          <p className="mt-2 text-sm leading-relaxed text-ink-muted">
            Words in this reply:{" "}
            {metadata.glossary!.map((item, index) => (
              <span key={item.term}>
                {index > 0 && ", "}
                <TermHint term={item.term} definition={item.definition} source={item.source} url={item.url} />
              </span>
            ))}
          </p>
        )}

        {metadata.module && (
          <div className="mt-4">
            <ModuleResult type={metadata.module.type} result={metadata.module.result} />
          </div>
        )}

        {!metadata.streaming && metadata.open_career && <OpenCareer page={metadata.open_career} onSend={onQuickReply} />}

        {suggestions.filter((item) => item.slug !== metadata.open_career?.slug).length > 0 && (
          <CareerSuggestions items={suggestions.filter((item) => item.slug !== metadata.open_career?.slug)} />
        )}

        {metadata.follow_up_question && (
          <div className="mt-4 rounded-2xl bg-primary-softer px-4 py-3">
            <p className="font-semibold leading-relaxed text-primary-ink">{metadata.follow_up_question}</p>
            {quickReplies.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2">
                {quickReplies.map((reply) => (
                  <button
                    key={reply}
                    type="button"
                    disabled={disabled}
                    onClick={() => onQuickReply(reply)}
                    className="min-h-11 rounded-full border border-primary/20 bg-surface px-4 py-2 text-sm font-medium text-primary-ink transition-colors hover:border-primary/50 hover:bg-primary-soft disabled:opacity-60"
                  >
                    {reply}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {!metadata.streaming && (metadata.sources?.length ?? 0) > 0 && (
          <p className="mt-3 text-xs leading-relaxed text-ink-muted">
            <span className="font-semibold">Sources: </span>
            {metadata.sources!.map((source, index) => (
              <span key={source.id}>
                {index > 0 && " · "}
                {source.url ? (
                  <a href={source.url} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
                    {source.title}
                  </a>
                ) : (
                  source.title
                )}
                {/* Rule 11: a live result shows when it was fetched; a cached one when it was last checked. */}
                {(source.fetched_at || source.as_of) && (
                  <span className="text-ink-soft">
                    {" "}
                    ({source.fetched_at ? "checked" : "as of"} {(source.fetched_at || source.as_of || "").slice(0, 10)})
                  </span>
                )}
              </span>
            ))}
          </p>
        )}

        {/* Newer replies ask their question in the text; the taps sit under it. */}
        {!metadata.follow_up_question && quickReplies.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2">
            {quickReplies.map((reply) => (
              <button
                key={reply}
                type="button"
                disabled={disabled}
                onClick={() => onQuickReply(reply)}
                className="min-h-11 rounded-full border border-primary/25 bg-primary-softer px-4 py-2 text-sm font-medium text-primary-ink transition-colors hover:border-primary/50 hover:bg-primary-soft disabled:opacity-60"
              >
                {reply}
              </button>
            ))}
          </div>
        )}

        {!metadata.streaming && (metadata.record_updates?.length ?? 0) > 0 && <RecordUpdates updates={metadata.record_updates!} />}

        {!metadata.streaming && (metadata.agent_actions?.length ?? 0) > 0 && <AgentActions actions={metadata.agent_actions!} />}

        {!metadata.streaming && (metadata.colleges?.length ?? 0) > 0 && (
          <div className="mt-4 rounded-xl border border-line bg-surface px-4 pb-2 pt-3">
            <p className="text-sm font-semibold text-ink">Colleges for you, with your estimated chances</p>
            <CollegeList colleges={metadata.colleges!} note={false} />
          </div>
        )}

        {!metadata.streaming && isLast && metadata.proposed_change && (
          <div className="mt-4 rounded-xl border border-primary/25 bg-primary-softer p-3.5">
            <p className="text-xs font-semibold text-primary">Want me to change My Path?</p>
            <p className="mt-1 text-sm text-ink">{metadata.proposed_change}</p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={disabled}
                onClick={() => onQuickReply(`Yes, update My Path: ${metadata.proposed_change}`)}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-full bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover disabled:opacity-50"
              >
                <Check aria-hidden className="size-4" /> Yes, make a new version
              </button>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onQuickReply("Not yet, let's keep talking about it.")}
                className="inline-flex min-h-11 items-center rounded-full border border-line-strong bg-surface px-4 text-sm font-medium text-ink-muted hover:text-ink disabled:opacity-50"
              >
                Not yet
              </button>
            </div>
          </div>
        )}

        {!metadata.streaming && isLast && metadata.info_request && (
          <InfoRequestCard request={metadata.info_request} onSend={onQuickReply} disabled={disabled} />
        )}

        {facts.length > 0 && <ProposedFacts facts={facts} />}

        {isLast && actions.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-2">
            {actions.map((action) => {
              const meta = ACTION_META[action];

              if (!meta) {
                return null;
              }

              const Icon = meta.icon;

              return (
                <button
                  key={action}
                  type="button"
                  disabled={disabled}
                  onClick={() => onAction(action)}
                  className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line-strong bg-surface px-3.5 py-2 text-sm font-semibold text-ink transition-colors hover:border-pink/40 hover:bg-pink-soft disabled:opacity-60"
                >
                  <Icon aria-hidden className="size-4 text-pink" />
                  {meta.label}
                </button>
              );
            })}
          </div>
        )}

        {/* Counts against the one-card cap: only when no other card is shown. */}
        {!metadata.streaming && metadata.records_invite && suggestions.length === 0 && !metadata.confirm_card && (
          <RecordsInviteCard {...metadata.records_invite} compact />
        )}

        {!metadata.streaming && metadata.confirm_card && (
          <ConfirmCardView card={metadata.confirm_card} messageId={message.id} chosen={Boolean(metadata.chosen)} />
        )}

        {!metadata.streaming && isLast && onRegenerate && message.id != null && !metadata.care_help && !/\b(988|741741)\b/.test(message.content) && (
          <button
            type="button"
            disabled={disabled}
            onClick={onRegenerate}
            className="mt-3 inline-flex min-h-11 items-center gap-1.5 rounded-full border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink-muted hover:text-ink disabled:opacity-50"
          >
            <RefreshCw aria-hidden className="size-4" /> Regenerate
          </button>
        )}

        {message.created_at && <p className="mt-2 text-[11px] text-ink-soft">{formatTime(message.created_at)}</p>}
      </div>
    </div>
  );
}
