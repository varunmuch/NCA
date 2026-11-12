"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Target } from "lucide-react";

import { Button } from "@/components/ui/Button";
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
  const { refresh } = useStudent();
  const [busy, setBusy] = useState(false);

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

  return (
    <Button variant={variant} size={size} loading={busy} onClick={() => void choose()} className={`min-h-11 ${className}`} icon={<Target aria-hidden className="size-4" />}>
      Make this my goal
    </Button>
  );
}
