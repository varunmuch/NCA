"use client";

import { Card } from "@/components/ui/Card";

import { TrackChooser } from "./TrackChooser";
import { useTrackInfo } from "./useTrackInfo";

/** Profile: a plain correction for a track picked by mistake. No advice, no comparing. Hidden until tracks are approved. */
export function TrackCorrection() {
  const { info } = useTrackInfo();

  if (!info?.approved) return null;

  return (
    <Card data-testid="track-correction" className="space-y-3 p-5 sm:p-6" role="region" aria-labelledby="track-correction-title">
      <div>
        <h2 id="track-correction-title" className="text-lg font-semibold text-ink">
          {info.track ? "Picked the wrong one? Change it here" : "Which NeoCity track are you in?"}
        </h2>
        <p className="mt-1 text-[15px] text-ink-muted">
          {info.track ? `You told us you're in ${info.name}. Tap the right one below.` : "Tap yours. Your classes will match it."}
        </p>
      </div>
      <TrackChooser info={info} legend="Your NeoCity track" />
    </Card>
  );
}
