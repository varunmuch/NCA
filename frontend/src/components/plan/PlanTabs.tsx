"use client";

import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { PlanChat } from "./PlanChat";

type TabKey = "plans" | "chat";

/**
 * My Path tabs: the saved plans and the Plan chat. Both panels stay mounted
 * so the chat keeps its thread when the student looks at their plans.
 */
export function PlanTabs({
  plans,
  latestPlanId,
  suggestedGoal,
  autoStart,
  startOnChat,
}: {
  plans: ReactNode;
  latestPlanId: string | null;
  suggestedGoal: string;
  autoStart: boolean;
  startOnChat: boolean;
}) {
  const tabs: { key: TabKey; label: string }[] = [
    ...(plans ? [{ key: "plans" as const, label: "Your plans" }] : []),
    { key: "chat", label: "Plan chat" },
  ];
  const [tab, setTab] = useState<TabKey>(plans && !startOnChat ? "plans" : "chat");
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function onKeyDown(event: KeyboardEvent, index: number) {
    const move: Record<string, number> = {
      ArrowRight: (index + 1) % tabs.length,
      ArrowLeft: (index - 1 + tabs.length) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    };

    if (event.key in move) {
      event.preventDefault();
      const target = tabs[move[event.key]];
      setTab(target.key);
      refs.current[target.key]?.focus();
    }
  }

  return (
    <div className="space-y-6">
      <div role="tablist" aria-label="My Path" className="flex gap-1 border-b border-line">
        {tabs.map((item, index) => (
          <button
            key={item.key}
            ref={(node) => {
              refs.current[item.key] = node;
            }}
            type="button"
            role="tab"
            id={`path-tab-${item.key}`}
            aria-selected={tab === item.key}
            aria-controls={`path-panel-${item.key}`}
            tabIndex={tab === item.key ? 0 : -1}
            onClick={() => setTab(item.key)}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={`-mb-px border-b-2 px-4 py-2.5 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:shadow-[var(--shadow-focus)] ${
              tab === item.key ? "border-primary text-ink" : "border-transparent text-ink-muted hover:text-ink"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {plans ? (
        <div role="tabpanel" id="path-panel-plans" aria-labelledby="path-tab-plans" hidden={tab !== "plans"}>
          {plans}
        </div>
      ) : null}
      <div role="tabpanel" id="path-panel-chat" aria-labelledby="path-tab-chat" hidden={tab !== "chat"}>
        <PlanChat latestPlanId={latestPlanId} suggestedGoal={suggestedGoal} autoStart={autoStart} />
      </div>
    </div>
  );
}
