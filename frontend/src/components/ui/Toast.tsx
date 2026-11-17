"use client";

import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";

type ToastTone = "success" | "error";

type ToastItem = {
  id: number;
  tone: ToastTone;
  message: string;
  action?: ToastAction;
};

export type ToastAction = { label: string; onClick: () => void };

const ToastContext = createContext<(message: string, tone?: ToastTone, action?: ToastAction) => void>(() => {});

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((current) => current.filter((item) => item.id !== id));
  }, []);

  const show = useCallback(
    (message: string, tone: ToastTone = "success", action?: ToastAction) => {
      const id = Date.now() + Math.random();
      setItems((current) => [...current.slice(-2), { id, tone, message, action }]);
      window.setTimeout(() => dismiss(id), action ? 10000 : tone === "error" ? 6000 : 3500);
    },
    [dismiss]
  );

  return (
    <ToastContext.Provider value={show}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-[calc(5.5rem+env(safe-area-inset-bottom))] z-[60] flex flex-col items-center gap-2 px-4 lg:bottom-6"
      >
        {items.map((item) => {
          const Icon = item.tone === "success" ? CheckCircle2 : AlertCircle;

          return (
            <div
              key={item.id}
              role={item.tone === "error" ? "alert" : "status"}
              className="pointer-events-auto flex w-full max-w-sm animate-[var(--animate-fade-up)] items-start gap-3 rounded-2xl bg-ink px-4 py-3 text-sm text-canvas shadow-[var(--shadow-raised)]"
            >
              <Icon
                aria-hidden
                className={`mt-0.5 size-4 shrink-0 ${item.tone === "success" ? "text-accent-soft" : "text-warm"}`}
              />
              <p className="flex-1">{item.message}</p>
              {item.action && (
                <button
                  type="button"
                  onClick={() => {
                    item.action!.onClick();
                    dismiss(item.id);
                  }}
                  className="-my-2 inline-flex min-h-11 items-center rounded-full px-3 font-semibold text-accent-soft underline underline-offset-2 hover:text-canvas"
                >
                  {item.action.label}
                </button>
              )}
              <button
                type="button"
                onClick={() => dismiss(item.id)}
                aria-label="Dismiss"
                className="-mr-1 rounded-full p-0.5 text-canvas/70 hover:text-canvas"
              >
                <X aria-hidden className="size-4" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
