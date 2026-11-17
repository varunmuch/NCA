"use client";

import { useRef, useState, type KeyboardEvent } from "react";

import { api } from "@/lib/api";
import type { TrackId, TrackInfo } from "@/types/cie";

const NONE = "none";

/**
 * One tap per NeoCity track, as a radio group, plus "Not chosen yet" as a
 * fallback. A tap saves right away and offers Undo. Never compares tracks.
 */
export function TrackChooser({
  info,
  legend,
  onChanged,
}: {
  info: TrackInfo;
  legend: string;
  onChanged?: (track: TrackId | null) => void;
}) {
  const [current, setCurrent] = useState<TrackId | null>(info.track ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmed, setConfirmed] = useState("");
  const [undoToken, setUndoToken] = useState("");
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const options: { value: string; label: string }[] = [
    ...(info.options ?? []).map((option) => ({ value: option.id, label: option.name })),
    { value: NONE, label: "Not chosen yet" },
  ];
  const selected = current ?? NONE;

  async function choose(value: string) {
    const wanted = value === NONE ? null : (value as TrackId);

    if (busy || wanted === current) return;
    setBusy(true);
    setError("");
    const before = current;

    try {
      const result = await api.setTrack(wanted);
      setCurrent(result.data.track);
      onChanged?.(result.data.track);
      const message = result.data.track ? `You're in ${result.data.name}.` : "Okay. You can pick your track later.";
      setConfirmed(message);
      setUndoToken(result.undo_token ?? "");
    } catch (caught) {
      setCurrent(before);
      setError(caught instanceof Error ? caught.message : "That didn't save. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function undo() {
    if (busy || !undoToken) return;
    setBusy(true);
    setError("");

    try {
      const undone = await api.undoTrack(undoToken);
      setCurrent(undone.data.track);
      onChanged?.(undone.data.track);
      setUndoToken("");
      setConfirmed("Undone.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't undo that. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent, index: number) {
    const move: Record<string, number> = {
      ArrowDown: (index + 1) % options.length,
      ArrowRight: (index + 1) % options.length,
      ArrowUp: (index - 1 + options.length) % options.length,
      ArrowLeft: (index - 1 + options.length) % options.length,
    };

    if (event.key in move) {
      // Arrows only move focus; Space or Enter picks, so nothing saves by accident.
      event.preventDefault();
      refs.current[move[event.key]]?.focus();
    }
  }

  return (
    <div>
      <div role="radiogroup" aria-label={legend} className="grid gap-2.5 sm:grid-cols-2">
        {options.map((option, index) => {
          const on = option.value === selected;

          return (
            <button
              key={option.value}
              ref={(node) => {
                refs.current[index] = node;
              }}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              disabled={busy}
              onClick={() => choose(option.value)}
              onKeyDown={(event) => onKeyDown(event, index)}
              className={`min-h-11 rounded-2xl border px-4 py-2.5 text-left text-[15px] font-semibold transition-colors focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)] disabled:opacity-70 ${
                on
                  ? "border-primary bg-primary text-on-primary"
                  : "border-line-strong bg-surface text-ink hover:border-primary/40 hover:bg-primary-softer"
              }`}
            >
              {option.label}
            </button>
          );
        })}
      </div>
      <div className="mt-2 flex min-h-11 flex-wrap items-center gap-x-3">
        <p role="status" aria-live="polite" className="text-sm text-ink-muted">
          {confirmed}
        </p>
        {undoToken && (
          <button
            type="button"
            onClick={undo}
            disabled={busy}
            className="inline-flex min-h-11 items-center rounded-full px-3 text-sm font-semibold text-primary underline underline-offset-2 hover:bg-primary-softer focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)] disabled:opacity-70"
          >
            Undo
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-sm font-semibold text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
