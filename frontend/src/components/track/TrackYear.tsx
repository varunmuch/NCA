import type { TrackCitation, TrackInfo, TrackNote, TrackSheet, TrackYear as TrackYearData } from "@/types/cie";

import { citationText } from "./track";

/** The citation line shown with every NeoCity class. A repo path is shown as text, a web address as a link. */
export function TrackCitationLine({ citation, className = "" }: { citation?: Partial<TrackCitation> | null; className?: string }) {
  const text = citationText(citation);
  const url = citation?.url ?? "";

  return (
    <p className={`text-xs leading-relaxed text-ink-muted ${className}`}>
      {/^https?:\/\//.test(url) ? (
        <a href={url} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
          {text}
        </a>
      ) : (
        <span>{text}</span>
      )}
    </p>
  );
}

/** "Year 2 of 4: Human Body Systems", the sheet notes that apply, and the citation. Nothing for a student with no track or no year. */
export function TrackYearLine({
  info,
  notes = "all",
  className = "",
}: {
  info?: Pick<TrackInfo, "approved" | "track" | "name" | "track_year" | "sheet_notes" | "citation"> | null;
  notes?: "all" | "none";
  className?: string;
}) {
  if (!info?.approved || !info.track) return null;

  const year: TrackYearData | null | undefined = info.track_year;
  const shown: TrackNote[] =
    notes === "none"
      ? []
      : (info.sheet_notes ?? []);

  if (!year && shown.length === 0) return null;

  return (
    <section aria-label="Your NeoCity track" data-testid="track-year" className={`rounded-2xl border border-line bg-surface-2 p-4 ${className}`}>
      {year && (
        <p className="text-[15px] font-semibold text-ink">
          Year {year.n} of {year.of}: {year.pathway_course}
        </p>
      )}
      {info.name && <p className="text-sm text-ink-muted">{info.name} track</p>}
      {shown.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {shown.map((note) => (
            <li key={note.id} className="text-sm leading-relaxed text-ink">
              {note.text}
            </li>
          ))}
        </ul>
      )}
      <TrackCitationLine citation={info.citation} className="mt-2" />
    </section>
  );
}

/** A student with no track sees the three sheets side by side (stacked on a phone), never mixed. */
export function TrackSheets({ sheets, citation }: { sheets: TrackSheet[]; citation?: Partial<TrackCitation> | null }) {
  if (sheets.length === 0) return null;

  return (
    <section aria-labelledby="track-sheets-title" data-testid="track-sheets" className="space-y-3">
      <h2 id="track-sheets-title" className="text-lg font-bold text-ink">
        NeoCity classes, year by year
      </h2>
      <p className="text-sm text-ink-muted">Each track has its own classes. Pick yours on the Home page to see just those.</p>
      <div className="grid gap-4 lg:grid-cols-3">
        {sheets.map((sheet) => (
          <article key={sheet.track} aria-label={`${sheet.name} classes`} className="min-w-0 rounded-[var(--radius-card)] border border-line bg-surface p-4">
            <h3 className="text-base font-bold text-ink">{sheet.name}</h3>
            <div className="mt-3 space-y-3">
              {sheet.years.map((year) => (
                <div key={year.year}>
                  <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Year {year.year} · {year.grade}
                  </h4>
                  <ul className="mt-1 space-y-0.5">
                    {year.classes.map((item) => (
                      <li key={`${item.row}-${item.course}`} className="break-words text-sm text-ink">
                        {item.course}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            <TrackCitationLine citation={sheet.years[0]?.classes[0]?.citation ?? citation} className="mt-3" />
          </article>
        ))}
      </div>
    </section>
  );
}
