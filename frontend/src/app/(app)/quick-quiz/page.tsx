import type { Metadata } from "next";

import { QuickQuiz } from "@/components/discover/QuickQuiz";

export const metadata: Metadata = { title: "Quick quiz" };

export default function QuickQuizPage() {
  return <QuickQuiz />;
}
