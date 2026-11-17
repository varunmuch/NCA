"use client";

import { useState } from "react";

import { Card } from "@/components/ui/Card";

import { TrackChooser } from "./TrackChooser";
import { TrackYearLine } from "./TrackYear";
import { useTrackInfo } from "./useTrackInfo";

/**
 * Home: a one-time "Which NeoCity track are you in?" card for a student who
 * has none, above the Next Step card (it is not a Next Step item). Once they
 * pick, the card gives way to "Year N of 4". Nothing at all until tracks are approved.
 */
export function TrackPrompt({ prompt = true }: { prompt?: boolean } = {}) {
  const { info, reload } = useTrackInfo();
  // Once shown, the card stays so its Undo stays reachable after a pick.
  const [shown, setShown] = useState(false);

  if (!info?.approved) return null;

  if (info.needs_track && !shown && prompt) setShown(true);

  if (shown || info.needs_track) {
    if (!prompt) return null;

    return (
      <div className="space-y-4">
      <Card data-testid="track-prompt" className="p-4 sm:p-6" role="region" aria-labelledby="track-prompt-title">
        <h2 id="track-prompt-title" className="text-lg font-semibold text-ink">
          Which NeoCity track are you in?
        </h2>
        <p className="mb-3 mt-1 text-[15px] text-ink-muted">Tap yours. Your classes will match it. You can fix it later in your profile.</p>
        <TrackChooser info={info} legend="Which NeoCity track are you in?" onChanged={() => void reload()} />
      </Card>
      {!info.needs_track && <TrackYearLine info={info} />}
      </div>
    );
  }

  return <TrackYearLine info={info} />;
}
