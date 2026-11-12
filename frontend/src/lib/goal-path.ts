import { api } from "@/lib/api";

/** Where My Path for a goal lives: the student's newest plan for it, or a new build. */
export async function goalPathHref(title: string): Promise<string> {
  const build = `/plan?generate=1&goal=${encodeURIComponent(title)}`;

  try {
    const { plans } = await api.plans();
    const wanted = title.trim().toLowerCase();
    const matches = plans
      .filter((plan) => (plan.career_goal ?? "").trim().toLowerCase() === wanted)
      .sort((a, b) => b.version - a.version || (b.updated_at ?? "").localeCompare(a.updated_at ?? ""));

    return matches.length > 0 ? `/plan/${matches[0].id}` : build;
  } catch {
    return build;
  }
}
