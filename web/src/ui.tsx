// Shared UI kit. Visual tokens live in index.css (@theme); components here only combine them.

import {
  createContext, useCallback, useContext, useEffect, useRef, useState,
  type ButtonHTMLAttributes, type ReactNode,
} from "react";
import { AlertTriangle, Check, CheckCircle2, CloudOff, Loader2, RotateCw } from "lucide-react";
import { ApiError, onWakeChange, retryWake, type WakeState } from "./api";
import { useApp } from "./state";

type T = ReturnType<typeof useApp>["t"];

// ================================================================ buttons

type Variant = "primary" | "secondary" | "ghost" | "danger";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-ink text-white hover:bg-ink-soft active:scale-[0.98] disabled:bg-stone-300 disabled:text-stone-600",
  secondary: "bg-white text-ink ring-1 ring-line hover:bg-stone-50 active:scale-[0.98] disabled:text-stone-400",
  ghost: "bg-transparent text-ink hover:bg-black/5 disabled:text-stone-400",
  danger: "bg-white text-bad-700 ring-1 ring-red-200 hover:bg-bad-50 active:scale-[0.98]",
};

/** Pill button. `full` (default) stretches to the container; use full={false} in action bars. */
export function Button({ variant = "primary", full = true, className = "", children, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; full?: boolean }) {
  return (
    <button {...props}
      className={`inline-flex min-h-12 items-center justify-center gap-2 rounded-full px-5 py-3 text-base font-medium transition disabled:cursor-not-allowed ${full ? "w-full" : ""} ${VARIANTS[variant]} ${className}`}>
      {children}
    </button>
  );
}

/** Round 48 px button. `glass` for buttons that sit over content or images. */
export function IconButton({ label, children, className = "", glass = true, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { label: string; glass?: boolean }) {
  return (
    <button {...props} aria-label={label} title={label}
      className={`inline-flex h-12 w-12 shrink-0 items-center justify-center rounded-full text-ink transition active:scale-95 ${glass ? "glass" : "bg-white ring-1 ring-line"} ${className}`}>
      {children}
    </button>
  );
}

// ================================================================ surfaces + type

export function Card({ children, className = "", ...rest }: { children: ReactNode; className?: string } & React.HTMLAttributes<HTMLDivElement>) {
  return <div {...rest} className={`rounded-card bg-surface p-4 shadow-soft ring-1 ring-black/[0.03] ${className}`}>{children}</div>;
}

/** Two-line light heading: dark first line, muted second line. */
export function Heading({ title, sub, className = "" }: { title: ReactNode; sub?: ReactNode; className?: string }) {
  return (
    <h1 className={`heading text-[30px] font-light leading-[1.15] tracking-tight text-ink ${className}`}>
      <span className="block">{title}</span>
      {sub && <span className="block text-muted">{sub}</span>}
    </h1>
  );
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-3 mt-7 flex items-center justify-between gap-3">
      <h2 className="text-lg font-medium text-ink">{children}</h2>
      {action}
    </div>
  );
}

export function StatTile({ value, label, accent = false, testId, className = "" }:
  { value: ReactNode; label: string; accent?: boolean; testId?: string; className?: string }) {
  return (
    <div data-testid={testId} className={`rounded-card bg-surface px-4 py-3.5 shadow-soft ring-1 ring-black/[0.03] ${className}`}>
      <p className={`text-[30px] font-light leading-none tracking-tight ${accent ? "text-clay-600" : "text-ink"}`}>{value}</p>
      <p className="mt-1.5 text-sm text-muted">{label}</p>
    </div>
  );
}

// ================================================================ chips

export function Chip({ active = false, children, icon, className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean; icon?: ReactNode }) {
  return (
    <button {...props} aria-pressed={active}
      className={`inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-full px-4 text-[15px] font-medium transition ${active
        ? "bg-ink text-white"
        : "bg-white/80 text-ink ring-1 ring-line hover:bg-white"} ${className}`}>
      {icon}{children}
    </button>
  );
}

export type Tone = "green" | "amber" | "grey" | "clay" | "dark";
const TONES: Record<Tone, string> = {
  green: "bg-ok-50 text-ok-700 ring-green-200",
  amber: "bg-warn-50 text-warn-800 ring-warn-200",
  grey: "bg-stone-100 text-stone-700 ring-stone-200",
  clay: "bg-clay-50 text-clay-700 ring-clay-200",
  dark: "bg-ink/80 text-white ring-white/20",
};

export function StatusChip({ tone, children, icon, className = "" }:
  { tone: Tone; children: ReactNode; icon?: ReactNode; className?: string }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[13px] font-medium ring-1 ${TONES[tone]} ${className}`}>
      {icon}{children}
    </span>
  );
}

// ================================================================ forms

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[15px] font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1.5 block text-sm text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "w-full rounded-2xl border border-line bg-white px-4 py-3 text-base text-ink placeholder:text-muted outline-none transition focus:border-ink focus:ring-2 focus:ring-ink/10";

/** Segmented control (EN / HI / PA tabs). */
export function Segmented<V extends string>({ options, value, onChange, testIdPrefix }:
  { options: { value: V; label: string }[]; value: V; onChange: (v: V) => void; testIdPrefix?: string }) {
  return (
    <div role="tablist" className="glass flex rounded-full p-1">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={value === o.value} onClick={() => onChange(o.value)}
          data-testid={testIdPrefix ? `${testIdPrefix}${o.value}` : undefined}
          className={`min-h-11 flex-1 rounded-full text-[15px] font-medium transition ${value === o.value ? "bg-ink text-white" : "text-ink hover:bg-white/60"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Photo -> AI check -> Your details -> Review */
export function StepIndicator({ current }: { current: 1 | 2 | 3 | 4 }) {
  const { t } = useApp();
  const steps = [t("steps.photo"), t("steps.ai"), t("steps.details"), t("steps.review")];
  return (
    <nav aria-label={t("steps.label", { n: current })} className="mb-5">
      <ol className="flex items-center gap-1.5">
        {steps.map((s, i) => {
          const n = i + 1;
          const state = n < current ? "done" : n === current ? "now" : "next";
          return (
            <li key={s} className="flex min-w-0 flex-1 flex-col gap-1.5" aria-current={state === "now" ? "step" : undefined}>
              <span className={`h-1.5 rounded-full ${state === "next" ? "bg-line" : state === "now" ? "bg-clay-600" : "bg-ink"}`} />
              <span className={`truncate text-[12px] ${state === "now" ? "font-semibold text-ink" : "text-muted"}`}>{s}</span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

// ================================================================ feedback

export function errorText(error: unknown, t: T): string {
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

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useApp();
  if (!error) return null;
  return (
    <div role="alert" className="my-3 flex items-start gap-3 rounded-card bg-bad-50 p-4 text-[15px] text-bad-700 ring-1 ring-red-200">
      <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">
        <p>{errorText(error, t)}</p>
        {onRetry && (
          <button className="mt-2 inline-flex min-h-11 items-center gap-1.5 font-semibold underline underline-offset-4" onClick={onRetry}>
            <RotateCw className="h-4 w-4" aria-hidden /> {t("common.retry")}
          </button>
        )}
      </div>
    </div>
  );
}

export function WarningCard({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <div role="alert" data-testid={testId} className="rounded-card bg-warn-50 p-4 text-warn-800 ring-1 ring-warn-200">
      <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="h-5 w-5" aria-hidden />{title}</p>
      <div className="mt-1.5 text-[15px]">{children}</div>
    </div>
  );
}

export function EmptyState({ icon, text }: { icon: ReactNode; text: string }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-card bg-white/60 px-6 py-10 text-center ring-1 ring-line">
      <span className="flex h-14 w-14 items-center justify-center rounded-full bg-clay-50 text-clay-600">{icon}</span>
      <p className="max-w-xs text-[15px] text-muted">{text}</p>
    </div>
  );
}

// ---- skeletons

export function SkeletonList({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-hidden>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-card bg-white p-3 shadow-soft">
          <div className="skeleton h-14 w-14 shrink-0" />
          <div className="flex-1 space-y-2">
            <div className="skeleton h-4 w-3/4" />
            <div className="skeleton h-3.5 w-1/2" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function SkeletonGrid({ count = 4 }: { count?: number }) {
  return (
    <div className="grid grid-cols-2 gap-3" aria-hidden>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="rounded-card bg-white p-2 shadow-soft">
          <div className="skeleton aspect-square w-full rounded-[18px]" />
          <div className="skeleton mx-1 mt-3 h-4 w-4/5" />
          <div className="skeleton mx-1 mb-1 mt-2 h-4 w-2/5" />
        </div>
      ))}
    </div>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return <Loader2 className={`h-6 w-6 animate-spin text-muted ${className}`} aria-hidden />;
}

/** Full-screen progress for the slow AI steps (analyse / generate): the photo plus an
 *  animated step list. Steps advance every ~6 s; the last one stays until done. */
export function AiProgress({ steps, image }: { steps: string[]; image?: string | null }) {
  const { t } = useApp();
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);
  const active = Math.min(Math.floor(elapsed / 6), steps.length - 1);
  return (
    <div data-testid="loading" className="rise flex flex-col items-center pt-2">
      <div className="relative w-full overflow-hidden rounded-card shadow-soft">
        {image
          ? <img src={image} alt="" className="aspect-[4/3] w-full object-cover" />
          : <div className="aspect-[4/3] w-full bg-clay-50" />}
        <div className="absolute inset-0 bg-gradient-to-t from-black/45 via-transparent to-transparent" />
        <span className="glass absolute bottom-3 left-3 inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-sm font-medium text-ink">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> {t("common.seconds", { n: elapsed })}
        </span>
      </div>
      <ol className="mt-5 w-full space-y-1" aria-live="polite">
        {steps.map((s, i) => {
          const state = i < active ? "done" : i === active ? "now" : "next";
          return (
            <li key={s} className={`flex min-h-12 items-center gap-3 rounded-2xl px-3 transition ${state === "now" ? "bg-white shadow-soft" : ""}`}>
              <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${state === "done" ? "bg-ink text-white" : state === "now" ? "bg-clay-50 text-clay-600" : "bg-stone-100 text-faint"}`}>
                {state === "done" ? <Check className="h-4 w-4" aria-hidden />
                  : state === "now" ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                  : <span className="h-2 w-2 rounded-full bg-current" />}
              </span>
              <span className={`text-base ${state === "next" ? "text-muted" : "text-ink"} ${state === "now" ? "font-medium" : ""}`}>{s}</span>
            </li>
          );
        })}
      </ol>
      <p className="mt-5 max-w-xs text-center text-[15px] text-muted">{t("common.slow")}</p>
    </div>
  );
}

// ---- toasts

type ToastTone = "ok" | "error";
interface ToastItem { id: number; text: string; tone: ToastTone }
const ToastCtx = createContext<(text: string, tone?: ToastTone) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);
  const show = useCallback((text: string, tone: ToastTone = "ok") => {
    const id = next.current++;
    setItems((prev) => [...prev, { id, text, tone }]);
    setTimeout(() => setItems((prev) => prev.filter((x) => x.id !== id)), 3000);
  }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      {/* Bottom of the screen, just above the nav pill / action bar: never over headings. */}
      <div className="pointer-events-none fixed inset-x-0 bottom-[var(--toast-bottom)] z-50 mx-auto flex max-w-[480px] flex-col items-center gap-2 px-4">
        {items.map((it) => (
          <div key={it.id} data-testid="toast" role={it.tone === "error" ? "alert" : "status"}
            className={`glass pop pointer-events-auto flex items-center gap-2 rounded-full px-4 py-2.5 text-[15px] font-medium ${it.tone === "error" ? "text-bad-700" : "text-ink"}`}>
            {it.tone === "error"
              ? <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden />
              : <CheckCircle2 className="h-5 w-5 shrink-0 text-ok-700" aria-hidden />}
            {it.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

/** Glass pill while a sleeping server starts, or with a Retry button after 90 s. */
export function WakeBanner() {
  const { t } = useApp();
  const [state, setState] = useState<WakeState>("unknown");
  useEffect(() => onWakeChange(setState), []);
  if (state !== "waking" && state !== "failed") return null;
  return (
    <div className="pointer-events-none fixed inset-x-0 top-16 z-40 mx-auto flex max-w-[480px] justify-center px-4">
      {state === "failed" ? (
        <div role="alert" data-testid="wake-failed"
          className="glass pop pointer-events-auto flex items-center gap-3 rounded-full py-1.5 pl-4 pr-1.5 text-[15px] font-medium text-bad-700">
          <CloudOff className="h-5 w-5 shrink-0" aria-hidden />
          <span className="flex-1">{t("wake.failed")}</span>
          <button data-testid="wake-retry" onClick={() => { retryWake().catch(() => { /* the pill shows it */ }); }}
            className="min-h-11 shrink-0 rounded-full bg-ink px-4 text-white">
            {t("common.retry")}
          </button>
        </div>
      ) : (
        <div role="status" data-testid="wake-banner"
          className="glass pop pointer-events-auto flex items-center gap-2.5 rounded-full px-4 py-2.5 text-[15px] font-medium text-ink">
          <Loader2 className="h-5 w-5 shrink-0 animate-spin text-clay-600" aria-hidden />
          {t("wake.banner")}
        </div>
      )}
    </div>
  );
}

/** Glass action bar fixed to the bottom of the phone-width column. */
export function StickyBar({ children }: { children: ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-20 mx-auto max-w-[480px] px-4 pb-[var(--bar-offset)]" data-testid="action-bar">
      <div className="glass flex h-[var(--bar-height)] items-center gap-2 rounded-full p-2">{children}</div>
    </div>
  );
}

// ================================================================ misc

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

export function Thumb({ src, alt = "", className = "h-14 w-14" }: { src: string | null | undefined; alt?: string; className?: string }) {
  return src
    ? <img src={src} alt={alt} className={`${className} shrink-0 rounded-2xl object-cover`} loading="lazy" />
    : <div className={`${className} shrink-0 rounded-2xl bg-clay-50`} aria-hidden />;
}

/** "5 min ago" in the UI language. */
export function timeAgo(iso: string, lang: string): string {
  const diff = (new Date(iso).getTime() - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto", style: "short" });
  const abs = Math.abs(diff);
  if (abs < 60) return rtf.format(Math.round(diff), "second");
  if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
  return rtf.format(Math.round(diff / 86400), "day");
}

export const initialOf = (name?: string | null) => (name?.trim()?.[0] ?? "?").toUpperCase();
