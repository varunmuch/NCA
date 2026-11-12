/**
 * Turns the Plan chat answers into the same request the old form sent.
 * No model is involved: "Pick for me", "Still figuring it out" and Skip
 * all leave their part empty, and the plan service chooses for the student.
 */
export type PlanAnswers = {
  career: string;
  focus: string;
  time: string;
};

export const emptyAnswers: PlanAnswers = { career: "", focus: "", time: "" };

export function composePlanRequest(answers: PlanAnswers): { career_goal: string; instruction: string } {
  const parts: string[] = [];
  const focus = answers.focus.trim();
  const time = answers.time.trim();

  if (focus) {
    parts.push(`Focus on: ${focus}.`);
  }

  if (time) {
    parts.push(`Time each week: ${time}.`);
  }

  return { career_goal: answers.career.trim().slice(0, 200), instruction: parts.join(" ").slice(0, 1000) };
}
