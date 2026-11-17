import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { DocumentLibrary } from "@/components/documents/DocumentLibrary";
import { InterestQuiz } from "@/components/discover/InterestQuiz";
import { AcademicRecord } from "@/components/profile/AcademicRecord";
import { EarlierAnswers } from "@/components/profile/EarlierAnswers";
import { MemoryHistory } from "@/components/profile/MemoryHistory";
import { MemoryReview } from "@/components/profile/MemoryReview";
import { ProfileEditor } from "@/components/profile/ProfileEditor";
import { ShareFactsSwitch } from "@/components/profile/ShareFactsSwitch";
import { TrackCorrection } from "@/components/track/TrackCorrection";
import { PageHeader } from "@/components/ui/Card";
import { PageSkeleton } from "@/components/ui/PageSkeleton";

export const metadata: Metadata = { title: "My Profile" };

const TABS = [
  { id: "about", label: "About me" },
  { id: "grades", label: "Grades and tests" },
  { id: "documents", label: "Documents" },
  { id: "quiz", label: "Interest quiz" },
  { id: "memory", label: "What your counselor remembers" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export default async function ProfilePage({ searchParams }: { searchParams: Promise<{ tab?: string; retake?: string }> }) {
  const { tab, retake } = await searchParams;
  const active: TabId = TABS.find((item) => item.id === tab)?.id ?? "about";

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="My Profile"
        title="Your grades, resume and interests"
        description="This is what decides your major, colleges and scholarships. Your counselor, quiz and plan all read it first. Only you can see it."
      />
      <nav aria-label="Profile sections" className="-mx-4 overflow-x-auto px-4">
        <ul className="flex min-w-max gap-2">
          {TABS.map((item) => (
            <li key={item.id}>
              <Link
                href={`/profile?tab=${item.id}`}
                aria-current={item.id === active ? "page" : undefined}
                className={`inline-flex min-h-11 items-center rounded-full border px-4 text-sm font-semibold ${
                  item.id === active ? "border-primary bg-primary text-white" : "border-line bg-surface text-ink hover:border-primary"
                }`}
              >
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <Suspense key={active} fallback={<PageSkeleton />}>
        {active === "about" && (
          <div className="space-y-12">
            <ProfileEditor />
            <TrackCorrection />
            <EarlierAnswers />
          </div>
        )}
        {active === "grades" && <AcademicRecord withDocuments={false} />}
        {active === "documents" && <DocumentLibrary />}
        {active === "quiz" && (
          <div className="space-y-6">
            <p className="text-ink-muted">
              Short on time?{" "}
              <Link href="/quick-quiz" className="inline-flex min-h-11 items-center font-semibold text-primary underline">
                Try the 2-minute quick quiz
              </Link>{" "}
              first. It fills in some answers here.
            </p>
            <InterestQuiz retake={retake === "1"} />
          </div>
        )}
        {active === "memory" && (
          <div className="space-y-12">
            <MemoryReview />
            <ShareFactsSwitch />
            <MemoryHistory />
          </div>
        )}
      </Suspense>
    </div>
  );
}
