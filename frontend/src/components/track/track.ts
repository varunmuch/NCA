import type { TrackCitation } from "@/types/cie";

/** "NeoCity Pathways four-year plan, as of 2026-11-12": the citation shown with every NeoCity class. */
export function citationText(citation?: Partial<TrackCitation> | null) {
  const source = citation?.source || "NeoCity Pathways four-year plan";
  return citation?.as_of ? `${source}, as of ${citation.as_of}` : source;
}
