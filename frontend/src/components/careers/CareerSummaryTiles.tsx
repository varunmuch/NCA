import type { ReactNode } from "react";
import { ArrowDown, ArrowUp, GraduationCap, Minus } from "lucide-react";

import type { CareerFacts, WageFigures } from "@/types/cie";

const NO_DATA = "No data yet";

function dollars(value: number) {
  return value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

function day(value: string) {
  return new Date(`${value}T12:00:00`).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
}

function Tile({ label, children, source }: { label: string; children: ReactNode; source: string }) {
  return (
    <section aria-label={label} className="rounded-[var(--radius-card)] border border-line bg-surface p-5">
      <h2 className="text-sm font-semibold text-ink-muted">{label}</h2>
      <div className="mt-2">{children}</div>
      <p className="mt-3 text-xs leading-relaxed text-ink-muted">{source}</p>
    </section>
  );
}

/** One bar from low to high pay, with the median marked. Nothing is drawn unless all three figures exist. */
function PayBar({ place, wages }: { place: string; wages: WageFigures | null }) {
  const low = wages?.annual_p10;
  const mid = wages?.annual_median;
  const high = wages?.annual_p90;

  if (!mid) {
    return (
      <div>
        <p className="text-sm font-semibold text-ink">{place}</p>
        <p className="text-sm text-ink-muted">{NO_DATA}</p>
      </div>
    );
  }

  const canDraw = Boolean(low && high && high > low);
  const spot = canDraw ? Math.min(100, Math.max(0, ((mid - low!) / (high! - low!)) * 100)) : 0;

  return (
    <div>
      <p className="flex justify-between gap-2 text-sm">
        <span className="font-semibold text-ink">{place}</span>
        <span className="font-bold tabular-nums text-ink">{dollars(mid)} median</span>
      </p>
      {canDraw && (
        <>
          <div aria-hidden className="relative mt-2 h-2 rounded-full bg-surface-2">
            <div className="absolute inset-y-0 left-0 right-0 rounded-full bg-primary-soft" />
            <div className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-primary" style={{ left: `${spot}%` }} />
          </div>
          <p className="mt-1 flex justify-between text-xs tabular-nums text-ink-muted">
            <span>Low {dollars(low!)}</span>
            <span>High {dollars(high!)}</span>
          </p>
        </>
      )}
    </div>
  );
}

/** Three quick facts at the top of a career page, all from the data the page already has. */
export function CareerSummaryTiles({ facts }: { facts: CareerFacts | null }) {
  const wages = facts?.wages;
  const growth = facts?.outlook?.growth_percent ?? null;
  const entry = facts?.education?.typical_entry ?? null;
  const asOf = facts ? `as of ${day(facts.retrieved)}` : "";
  const wageSource = facts ? `${facts.sources.wages.name}, ${asOf}` : NO_DATA;
  const outlookSource = facts ? `${facts.sources.outlook.name}, ${asOf}` : NO_DATA;
  const educationSource = facts ? `${facts.sources.education.name}, ${asOf}` : NO_DATA;
  const hasPay = Boolean(wages?.national?.annual_median || wages?.florida?.annual_median);
  const Arrow = growth === null ? null : growth > 0 ? ArrowUp : growth < 0 ? ArrowDown : Minus;
  const direction = growth === null ? "" : growth > 0 ? "Jobs expected to grow" : growth < 0 ? "Jobs expected to shrink" : "Jobs expected to stay flat";

  return (
    <div data-testid="career-tiles" className="grid gap-4 md:grid-cols-3">
      <Tile label="Pay a year" source={hasPay ? wageSource : NO_DATA}>
        <div className="space-y-4">
          <PayBar place="U.S." wages={wages?.national ?? null} />
          <PayBar place="Florida" wages={wages?.florida ?? null} />
        </div>
      </Tile>

      <Tile label={`Job growth${facts?.outlook ? `, ${facts.outlook.period.replace("–", "–20")}` : ""}`} source={growth === null ? NO_DATA : outlookSource}>
        {Arrow && growth !== null ? (
          <p className="flex items-center gap-2">
            <Arrow aria-hidden className={`size-8 text-ink`} />
            <span className="text-3xl font-bold tabular-nums text-ink">{`${growth > 0 ? "+" : ""}${growth}%`}</span>
            <span className="sr-only">{direction}</span>
          </p>
        ) : (
          <p className="text-sm text-ink-muted">{NO_DATA}</p>
        )}
      </Tile>

      <Tile label="Typical education" source={entry ? educationSource : NO_DATA}>
        {entry ? (
          <p className="flex items-center gap-2 text-xl font-bold text-ink">
            <GraduationCap aria-hidden className="size-6 shrink-0 text-ink-muted" />
            {entry}
          </p>
        ) : (
          <p className="text-sm text-ink-muted">{NO_DATA}</p>
        )}
      </Tile>
    </div>
  );
}
