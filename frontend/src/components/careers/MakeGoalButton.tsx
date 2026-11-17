"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Target } from "lucide-react";

import { Button, ButtonLink } from "@/components/ui/Button";
import { useStudent } from "@/components/layout/StudentContext";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import { goalPathHref } from "@/lib/goal-path";

/**
 * One tap: save this career as the goal (the same field the chat card and
 * profile use), then open My Path for it. Nothing is saved before the tap.
 */
export function MakeGoalButton({
  title,
  variant = "primary",
  size = "lg",
  className = "",
}: {
  title: string;
  variant?: "primary" | "secondary";
  size?: "md" | "lg";
  className?: string;
}) {
  const router = useRouter();
  const toast = useToast();
  const { me, refresh } = useStudent();
  const [busy, setBusy] = useState(false);
  const [pathHref, setPathHref] = useState<string | null>(null);
  const isGoal =
    title.trim() !== "" && (me.profile.career_aspiration ?? "").trim().toLowerCase() === title.trim().toLowerCase();

  useEffect(() => {
    if (!isGoal) return;
    let live = true;
    void goalPathHref(title).then((href) => {
      if (live) setPathHref(href);
    });
    return () => {
      live = false;
    };
  }, [isGoal, title]);

  async function choose() {
    setBusy(true);

    try {
      await api.updateProfile({ career_aspiration: title, career_status: "have_goal" });
      await refresh();
      router.push(await goalPathHref(title));
    } catch (error) {
      toast(error instanceof Error ? error.message : "That didn't save. Please try again.", "error");
      setBusy(false);
    }
  }

  if (isGoal) {
    return (
      <div className={`flex flex-wrap items-center gap-2 ${className}`}>
        <span className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-line bg-surface-2 px-4 text-sm font-semibold text-ink">
          <Check aria-hidden className="size-4" /> Your goal
        </span>
        <ButtonLink href={pathHref ?? `/plan?generate=1&goal=${encodeURIComponent(title)}`} size={size} className="min-h-11">
          Open My Path
        </ButtonLink>
      </div>
    );
  }

  return (
    <Button variant={variant} size={size} loading={busy} onClick={() => void choose()} className={`min-h-11 ${className}`} icon={<Target aria-hidden className="size-4" />}>
      Make this my goal
    </Button>
  );
}
