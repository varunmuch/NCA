"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { TrackInfo } from "@/types/cie";

/** The student's track details from /me. `info` stays null until loaded, and on any error (so no track UI shows). */
export function useTrackInfo() {
  const [info, setInfo] = useState<TrackInfo | null>(null);

  const reload = useCallback(async () => {
    try {
      const me = await api.me();
      setInfo(me.track_info ?? { approved: false });
    } catch {
      setInfo(null);
    }
  }, []);

  useEffect(() => {
    // Fetch once on mount; the state update happens after the request answers.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reload();
  }, [reload]);

  return { info, reload };
}
