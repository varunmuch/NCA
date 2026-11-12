"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CardSkeleton } from "@/components/ui/Feedback";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api";
import type { CareerRoadmap } from "@/types/cie";

import { RoadmapPath } from "./RoadmapPath";
import { RoadmapUpdates } from "./RoadmapUpdates";

/** The living roadmap on a career page: where you are, checkable steps, and what changed. */
export function CareerRoadmapView({ slug }: { slug: string }) {
  const [data, setData] = useState<CareerRoadmap | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const toast = useToast();

  useEffect(() => {
    let live = true;
    api
      .careerRoadmap(slug)
      .then((result) => live && setData(result))
      .catch(() => live && setData(null))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [slug]);

  async function toggle(key: string, done: boolean) {
    setBusyKey(key);
    try {
      setData(await api.setRoadmapStep(slug, key, done));
    } catch (error) {
      toast(error instanceof Error ? error.message : "That didn't save. Please try again.", "error");
    } finally {
      setBusyKey(null);
    }
  }

  async function refresh() {
    setRefreshing(true);
    try {
      setData(await api.refreshRoadmap(slug));
      toast("Your roadmap is up to date. Your checked steps are kept.");
    } catch (error) {
      toast(error instanceof Error ? error.message : "That didn't work. Please try again.", "error");
    } finally {
      setRefreshing(false);
    }
  }

  async function create() {
    setRefreshing(true);
    try {
      setData(await api.generateRoadmap(slug));
    } catch (error) {
      toast(error instanceof Error ? error.message : "That didn't work. Please try again.", "error");
    } finally {
      setRefreshing(false);
    }
  }

  if (loading) {
    return <CardSkeleton lines={4} />;
  }

  if (!data?.path || data.path.length === 0) {
    return (
      <Card className="p-6">
        <h2 className="text-lg font-bold">Your roadmap</h2>
        <p className="mt-2 text-ink-muted">A roadmap shows what to do now and what comes next for this career.</p>
        <Button className="mt-3" loading={refreshing} onClick={() => void create()}>
          Make my roadmap
        </Button>
      </Card>
    );
  }

  return (
    <section aria-labelledby="roadmap-title" className="space-y-4">
      <h2 id="roadmap-title" className="text-lg font-bold">
        Your roadmap
      </h2>
      <RoadmapUpdates updates={data.updates ?? []} refreshing={refreshing} onRefresh={() => void refresh()} />
      <RoadmapPath path={data.path} youAreHere={data.you_are_here} costNotes={data.cost_notes} busyKey={busyKey} onToggle={(k, d) => void toggle(k, d)} />
    </section>
  );
}
