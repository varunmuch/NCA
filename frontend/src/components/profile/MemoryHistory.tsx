"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, History, PauseCircle, PlayCircle, Trash2 } from "lucide-react";

import { Badge, Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { CardSkeleton, EmptyState, ErrorNotice } from "@/components/ui/Feedback";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import type { MemoryItem, MemoryKind } from "@/types/cie";

const KIND_LABEL: Record<MemoryKind, string> = {
  turn: "From a chat",
  summary: "A summary",
  fact: "A fact",
};

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function newestFirst(items: MemoryItem[]) {
  return [...items].sort((a, b) => b.occurred_at.localeCompare(a.occurred_at));
}

/** Memories from chats: review, forget, pause and download. Facts live in MemoryReview above. */
export function MemoryHistory() {
  const toast = useToast();
  const [items, setItems] = useState<MemoryItem[] | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [forgetting, setForgetting] = useState<MemoryItem | null>(null);
  const [forgetAll, setForgetAll] = useState(false);

  const load = useCallback(() => {
    return api
      .memory({ includeSuperseded: true })
      .then((data) => {
        setItems(data.items);
        setEnabled(data.enabled);
        setNextBefore(data.next_before);
        setError("");
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "Couldn't load your memories."));
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function loadMore() {
    if (!nextBefore) {
      return;
    }

    setBusy(true);

    try {
      const data = await api.memory({ includeSuperseded: true, before: nextBefore });
      setItems((current) => [...(current ?? []), ...data.items]);
      setNextBefore(data.next_before);
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't load more.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function forgetOne() {
    if (!forgetting) {
      return;
    }

    setBusy(true);

    try {
      await api.forgetMemory(forgetting.id);
      setForgetting(null);
      await load();
      toast("Forgotten");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't forget that.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function forgetEverything() {
    setBusy(true);

    try {
      await api.forgetAllMemory();
      setForgetAll(false);
      await load();
      toast("Your counselor forgot your chat memories");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't forget everything.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function toggle() {
    setBusy(true);

    try {
      const result = enabled ? await api.pauseMemory() : await api.resumeMemory();
      setEnabled(result.enabled);
      toast(result.enabled ? "Remembering again" : "Memory paused");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't change that.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    setBusy(true);

    try {
      const data = await api.exportMemory();
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "my-counselor-memory.json";
      link.click();
      URL.revokeObjectURL(url);
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Couldn't download that.", "error");
    } finally {
      setBusy(false);
    }
  }

  const active = newestFirst((items ?? []).filter((item) => item.status === "active"));
  const earlier = newestFirst((items ?? []).filter((item) => item.status === "superseded"));

  const row = (item: MemoryItem, canForget: boolean) => (
    <li key={item.id} className="flex flex-wrap items-start justify-between gap-2 px-1 py-3">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
          <Badge>{KIND_LABEL[item.kind] ?? "A memory"}</Badge>
          <span>{formatDate(item.occurred_at)}</span>
        </p>
        <p className="mt-1 break-words text-sm text-ink">{item.text}</p>
      </div>
      {canForget && (
        <button
          type="button"
          onClick={() => setForgetting(item)}
          aria-label={`Forget this memory from ${formatDate(item.occurred_at)}`}
          className="rounded-full p-2 text-ink-soft hover:bg-danger-soft hover:text-danger focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)]"
        >
          <Trash2 aria-hidden className="size-4" />
        </button>
      )}
    </li>
  );

  return (
    <section id="chat-memory" aria-labelledby="chat-memory-title" className="scroll-mt-24 space-y-4">
      <div>
        <h2 id="chat-memory-title" className="font-display text-2xl font-semibold">
          What your counselor remembers from chats
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">
          Your counselor keeps short notes from your chats so it can help you better next time. Only you can see them.
        </p>
      </div>

      {error && <ErrorNotice message={error} onRetry={load} />}
      {items === null && !error && <CardSkeleton lines={4} />}

      {items !== null && (
        <Card className="space-y-3 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-xl text-sm text-ink-muted" id="memory-toggle-help">
              {enabled
                ? "Memory is on. Pause it and your counselor will not save or use notes from chats."
                : "Memory is paused. Your counselor is not saving or using notes from chats."}
            </p>
            <Button
              variant="secondary"
              size="sm"
              loading={busy}
              onClick={toggle}
              aria-describedby="memory-toggle-help"
              icon={enabled ? <PauseCircle aria-hidden className="size-4" /> : <PlayCircle aria-hidden className="size-4" />}
            >
              {enabled ? "Pause memory" : "Resume memory"}
            </Button>
          </div>

          <div className="flex flex-wrap gap-2 border-t border-line/70 pt-3">
            <Button variant="ghost" size="sm" onClick={download} disabled={busy} icon={<Download aria-hidden className="size-4" />}>
              Download my memories
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={() => setForgetAll(true)}
              disabled={busy || items.length === 0}
              icon={<Trash2 aria-hidden className="size-4" />}
            >
              Forget everything
            </Button>
          </div>
        </Card>
      )}

      {items !== null && active.length === 0 && earlier.length === 0 && (
        <EmptyState
          icon={<History aria-hidden className="size-5" />}
          title="Nothing remembered yet"
          description="Nothing remembered yet. As you chat, your counselor will remember what helps."
        />
      )}

      {active.length > 0 && (
        <Card className="p-5">
          <ul className="divide-y divide-line/70">{active.map((item) => row(item, true))}</ul>
        </Card>
      )}

      {earlier.length > 0 && (
        <details className="rounded-[var(--radius-card)] border border-line bg-surface p-4">
          <summary className="cursor-pointer rounded-lg text-sm font-semibold text-ink focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)]">
            Earlier versions ({earlier.length})
          </summary>
          <p className="mt-2 text-sm text-ink-muted">
            These were replaced by newer notes. Your counselor does not use them.
          </p>
          <ul className="mt-1 divide-y divide-line/70">{earlier.map((item) => row(item, false))}</ul>
        </details>
      )}

      {nextBefore && (
        <div className="flex justify-center">
          <Button variant="ghost" size="sm" loading={busy} onClick={loadMore}>
            Show more
          </Button>
        </div>
      )}

      <Dialog open={Boolean(forgetting)} onClose={() => setForgetting(null)} title="Forget this memory?">
        <p className="text-sm text-ink-muted">Your counselor will stop using it. This can&apos;t be undone.</p>
        {forgetting && <p className="mt-3 line-clamp-4 break-words rounded-xl bg-surface-2 p-3 text-sm text-ink">{forgetting.text}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setForgetting(null)}>
            Keep it
          </Button>
          <Button variant="danger" loading={busy} onClick={forgetOne}>
            Forget it
          </Button>
        </div>
      </Dialog>

      <Dialog open={forgetAll} onClose={() => setForgetAll(false)} title="Forget everything?">
        <p className="text-sm text-ink-muted">
          Your counselor will forget all its notes from your chats, including earlier versions. Your chats stay as they
          are. This can&apos;t be undone.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setForgetAll(false)}>
            Keep them
          </Button>
          <Button variant="danger" loading={busy} onClick={forgetEverything}>
            Forget everything
          </Button>
        </div>
      </Dialog>
    </section>
  );
}
