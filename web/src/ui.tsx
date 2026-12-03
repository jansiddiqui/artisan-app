// Small shared UI pieces: buttons, cards, badges, loading steps, errors, polling.

import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { ApiError, onWakeChange, retryWake, type WakeState } from "./api";
import { useApp } from "./state";

type Variant = "primary" | "secondary" | "danger" | "ghost";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-clay-600 text-white active:bg-clay-700 disabled:bg-clay-300",
  secondary: "bg-white text-clay-700 border-2 border-clay-200 active:bg-clay-50 disabled:text-stone-400",
  danger: "bg-white text-red-700 border-2 border-red-200 active:bg-red-50",
  ghost: "bg-transparent text-clay-700 active:bg-clay-50",
};

export function Button({ variant = "primary", className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      {...props}
      className={`min-h-12 w-full rounded-2xl px-4 py-3 text-lg font-semibold transition disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
    />
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-2xl bg-white p-4 shadow-sm ring-1 ring-stone-200 ${className}`}>{children}</div>;
}

export function Badge({ tone, children }: { tone: "green" | "yellow" | "grey" | "clay" | "blue"; children: ReactNode }) {
  const tones = {
    green: "bg-green-100 text-green-800",
    yellow: "bg-amber-100 text-amber-900",
    grey: "bg-stone-200 text-stone-700",
    clay: "bg-clay-100 text-clay-800",
    blue: "bg-sky-100 text-sky-800",
  };
  return <span className={`inline-block rounded-full px-2.5 py-0.5 text-sm font-semibold ${tones[tone]}`}>{children}</span>;
}

export function PageTitle({ children, back }: { children: ReactNode; back?: boolean }) {
  const navigate = useNavigate();
  const { t } = useApp();
  return (
    <div className="mb-4 flex items-center gap-2">
      {back && (
        <button aria-label={t("common.back")} onClick={() => navigate(-1)}
          className="flex h-12 w-12 items-center justify-center rounded-full text-2xl active:bg-clay-100">←</button>
      )}
      <h1 className="text-2xl font-bold text-stone-900">{children}</h1>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-base font-semibold text-stone-800">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-sm text-stone-500">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "w-full rounded-xl border-2 border-stone-200 bg-white px-3 py-3 text-lg outline-none focus:border-clay-500";

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useApp();
  if (!error) return null;
  return (
    <div role="alert" className="my-3 rounded-xl bg-red-50 p-3 text-base text-red-800 ring-1 ring-red-200">
      <p>{errorText(error, t)}</p>
      {onRetry && <button className="mt-2 font-semibold underline" onClick={onRetry}>{t("common.retry")}</button>}
    </div>
  );
}

export function errorText(error: unknown, t: ReturnType<typeof useApp>["t"]): string {
  if (error instanceof ApiError) {
    if (error.kind === "ai_busy") return t("err.ai_busy");
    if (error.kind === "daily_limit") return t("err.daily_limit");
    if (error.kind === "rate_limited") return t("err.rate_limited");
    if (error.kind === "too_large") return t("add.too_big");
    if (error.kind === "waking_failed") return t("wake.failed");
    if (error.kind === "network") return t("err.network");
    if (error.kind === "not_found") return t("err.not_found");
    return t("err.generic", { detail: error.detail });
  }
  return t("err.generic", { detail: error instanceof Error ? error.message : String(error) });
}

/** Spinner with rotating step messages and elapsed seconds, for 10-60 s AI calls. */
export function LoadingSteps({ steps }: { steps: string[] }) {
  const { t } = useApp();
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);
  const step = steps[Math.min(Math.floor(elapsed / 5), steps.length - 1)];
  return (
    <div data-testid="loading" className="flex flex-col items-center gap-5 py-16 text-center">
      <div className="h-16 w-16 animate-spin rounded-full border-8 border-clay-200 border-t-clay-600" />
      <p className="text-xl font-semibold text-stone-800">{step}</p>
      <p className="text-stone-500">{t("common.seconds", { n: elapsed })}</p>
      <p className="max-w-xs text-sm text-stone-500">{t("common.slow")}</p>
    </div>
  );
}

/** Shown while a sleeping server starts (free-tier cold start), or with a Retry button
 *  if it did not answer within 90 s. */
export function WakeBanner() {
  const { t } = useApp();
  const [state, setState] = useState<WakeState>("unknown");
  useEffect(() => onWakeChange(setState), []);
  if (state === "failed") {
    return (
      <div role="alert" data-testid="wake-failed"
        className="flex items-center gap-3 bg-red-50 px-4 py-3 text-base font-semibold text-red-800 ring-1 ring-red-200">
        <span className="flex-1">{t("wake.failed")}</span>
        <button data-testid="wake-retry" onClick={() => { retryWake().catch(() => { /* banner shows it */ }); }}
          className="min-h-11 shrink-0 rounded-xl bg-red-700 px-4 text-white active:bg-red-800">
          {t("common.retry")}
        </button>
      </div>
    );
  }
  if (state !== "waking") return null;
  return (
    <div role="status" data-testid="wake-banner"
      className="flex items-center gap-3 bg-amber-100 px-4 py-3 text-base font-semibold text-amber-900">
      <span className="h-5 w-5 shrink-0 animate-spin rounded-full border-4 border-amber-300 border-t-amber-700" />
      {t("wake.banner")}
    </div>
  );
}

export function Spinner() {
  return <div className="mx-auto my-10 h-10 w-10 animate-spin rounded-full border-4 border-clay-200 border-t-clay-600" />;
}

/** Calls `fn` now and every `ms` while mounted (skips overlapping calls). */
export function usePolling(fn: () => Promise<void>, ms: number, deps: unknown[]) {
  const busy = useRef(false);
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      if (busy.current || !alive) return;
      busy.current = true;
      try { await fn(); } finally { busy.current = false; }
    };
    void tick();
    const id = setInterval(tick, ms);
    return () => { alive = false; clearInterval(id); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

export function Thumb({ src, className = "h-16 w-16" }: { src: string | null | undefined; className?: string }) {
  return src
    ? <img src={src} alt="" className={`${className} shrink-0 rounded-xl object-cover`} loading="lazy" />
    : <div className={`${className} shrink-0 rounded-xl bg-clay-100`} />;
}
