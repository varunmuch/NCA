"use client";

import { useId, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

import { Card } from "@/components/ui/Card";

/**
 * A career page section. On phones (640 px or less) it is an accordion:
 * a button toggles the content. On larger screens it is always open.
 * Both layouts come from CSS, so there is no flash and no resize code.
 */
export function CareerSection({
  title,
  icon,
  defaultOpen = false,
  children,
}: {
  title: string;
  icon?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panelId = useId();
  const headingClass = "text-lg font-bold";

  return (
    <Card>
      <h2 className={`${headingClass} flex items-center gap-3 p-6 pb-0 max-[640px]:hidden`}>
        {icon && <span className="flex shrink-0 items-center text-ink-muted">{icon}</span>}
        {title}
      </h2>
      <h2 className={`${headingClass} min-[641px]:hidden`}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((value) => !value)}
          className="flex min-h-12 w-full items-center gap-3 rounded-[var(--radius-card)] px-5 py-3 text-left"
        >
          {icon && <span aria-hidden className="flex shrink-0 items-center text-ink-muted">{icon}</span>}
          <span className="flex-1">{title}</span>
          <ChevronDown aria-hidden className={`size-5 shrink-0 text-ink-muted ${open ? "rotate-180" : ""}`} />
        </button>
      </h2>
      <div id={panelId} hidden={!open} className="px-5 pb-5 min-[641px]:!block min-[641px]:p-6 min-[641px]:pt-4">
        {children}
      </div>
    </Card>
  );
}
