import { redirect } from "next/navigation";

// Documents now live in the Profile tabs. Keep old links (and ?doc=) working.
export default async function DocumentsPage({ searchParams }: { searchParams: Promise<{ doc?: string }> }) {
  const { doc } = await searchParams;
  redirect(doc ? `/profile?tab=documents&doc=${encodeURIComponent(doc)}` : "/profile?tab=documents");
}
