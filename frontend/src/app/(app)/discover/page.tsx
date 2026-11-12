import { redirect } from "next/navigation";

// The quiz now lives in the Profile tabs. Keep old links and the counselor's retake link working.
export default async function DiscoverPage({ searchParams }: { searchParams: Promise<{ retake?: string }> }) {
  const { retake } = await searchParams;
  redirect(retake === "1" ? "/profile?tab=quiz&retake=1" : "/profile?tab=quiz");
}
