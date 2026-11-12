import Link from "next/link";
import { FileUp } from "lucide-react";

import type { RecordsInvite } from "@/types/cie";

/** The one gentle ask for a transcript and resume. Optional, and it links to the existing upload page. */
export function RecordsInviteCard({ missing, href = "/profile?tab=documents", compact = false }: RecordsInvite & { compact?: boolean }) {
  const both = missing.length !== 1;
  const what = both ? "your transcript and resume" : `your ${missing[0]}`;

  return (
    <aside
      aria-label="Add your records"
      data-testid="records-invite"
      className={`rounded-xl border border-primary/25 bg-primary-softer ${compact ? "mt-4 p-3.5" : "p-4 sm:p-5"}`}
    >
      <p className="font-semibold text-ink">Add {what} so suggestions fit you</p>
      <p className="mt-1 text-sm leading-relaxed text-ink-muted">
        It stays private to you. You can skip this and come back any time.
      </p>
      <Link
        href={href}
        className="mt-3 inline-flex min-h-11 items-center gap-2 rounded-full bg-primary px-5 text-[15px] font-semibold text-on-primary focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)]"
      >
        <FileUp aria-hidden className="size-4" /> Upload {both ? "my records" : `my ${missing[0]}`}
      </Link>
    </aside>
  );
}
