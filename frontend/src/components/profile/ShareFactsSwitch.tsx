"use client";

import { useEffect, useId, useState } from "react";

import { Card } from "@/components/ui/Card";
import { ErrorNotice } from "@/components/ui/Feedback";
import { api } from "@/lib/api";

/** Lets a student choose whether staff can see their confirmed career facts. The server's answer is the truth. */
export function ShareFactsSwitch() {
  const id = useId();
  const [shared, setShared] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .memorySettings()
      .then((data) => setShared(data.share_facts_with_staff))
      .catch((caught) => setError(caught instanceof Error ? caught.message : "Couldn't load this setting."));
  }, []);

  async function change(next: boolean) {
    setSaving(true);
    setError("");
    try {
      const data = await api.setShareFactsWithStaff(next);
      setShared(data.share_facts_with_staff);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't save that. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="p-4 sm:p-5">
      <div className="flex items-start gap-3">
        <input
          id={id}
          type="checkbox"
          role="switch"
          checked={shared === true}
          disabled={shared === null || saving}
          aria-describedby={`${id}-help`}
          onChange={(event) => void change(event.target.checked)}
          className="mt-0.5 size-6 shrink-0 accent-[var(--color-primary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]"
        />
        <div className="min-w-0">
          <label htmlFor={id} className="block cursor-pointer font-semibold text-ink">
            Share my confirmed career facts with school staff
          </label>
          <p id={`${id}-help`} className="mt-1 text-sm text-ink-muted">
            If you turn this on, school staff can see the career facts you confirmed, like your interests and
            goals. Staff can already see your interests from your profile. Facts that look personal, like health,
            family, money or beliefs, are hidden. Staff do not see your chats.
          </p>
          <p role="status" aria-live="polite" className="mt-1 text-sm text-ink-muted">
            {saving ? "Saving..." : shared === null && !error ? "Loading..." : ""}
          </p>
        </div>
      </div>
      {error ? <ErrorNotice className="mt-3" message={error} /> : null}
    </Card>
  );
}
