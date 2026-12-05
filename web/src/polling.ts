// One shared poller per endpoint.
//
// Every component that needs the same data (e.g. /sellers/{id}/pending for the nav badge,
// seller home and the inbox) calls usePolled() with the same key. There is ONE timer and
// ONE request per key, no matter how many components are mounted, and React StrictMode's
// double mount does not cause a second request (a fresh or in-flight result is reused).
// Polling pauses while the tab is hidden and catches up when it becomes visible again.

import { useEffect, useReducer, useRef } from "react";

interface Entry {
  data?: unknown;
  error?: unknown;
  updatedAt: number;            // 0 = never loaded
  inflight?: Promise<void>;
  fetcher: () => Promise<unknown>;
  intervals: number[];          // one per subscriber; the shortest wins
  listeners: Set<() => void>;
  timer?: ReturnType<typeof setInterval>;
}

const store = new Map<string, Entry>();

const hidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";
const intervalOf = (e: Entry) => Math.min(...e.intervals);

/** mode: "mount" = only if stale (a new screen reuses fresh data); "tick" = timer, always
 *  (unless hidden); "force" = user action, always. */
function run(key: string, mode: "mount" | "tick" | "force" = "mount"): Promise<void> {
  const e = store.get(key);
  if (!e) return Promise.resolve();
  if (e.inflight) return e.inflight;                  // never two requests for one key
  if (mode !== "force" && hidden()) return Promise.resolve();
  if (mode === "mount" && Date.now() - e.updatedAt < intervalOf(e)) return Promise.resolve();
  e.inflight = (async () => {
    try {
      e.data = await e.fetcher();
      e.error = undefined;
    } catch (err) {
      e.error = err;                                   // keep the last good data
    } finally {
      e.updatedAt = Date.now();
      e.inflight = undefined;
      e.listeners.forEach((fn) => fn());
    }
  })();
  return e.inflight;
}

function schedule(key: string) {
  const e = store.get(key);
  if (!e) return;
  if (e.timer) clearInterval(e.timer);
  e.timer = undefined;
  if (e.intervals.length && !hidden()) e.timer = setInterval(() => void run(key, "tick"), intervalOf(e));
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    for (const [key, e] of store) {
      if (!e.intervals.length) continue;
      if (!hidden()) void run(key);  // catch up if stale
      schedule(key);                 // hidden: stops the timer; visible: restarts it
    }
  });
}

/** Re-fetch now (e.g. after sending a reply), for every key that starts with `prefix`. */
export function refreshPolled(prefix: string): Promise<void> {
  return Promise.all([...store.keys()].filter((k) => k.startsWith(prefix)).map((k) => run(k, "force"))).then(() => {});
}

/** Shared, visibility-aware polling. `key` = null disables it (e.g. no user yet). */
export function usePolled<T>(key: string | null, fetcher: () => Promise<T>, intervalMs: number) {
  const [, rerender] = useReducer((x: number) => x + 1, 0);
  const latest = useRef(fetcher);
  latest.current = fetcher;

  useEffect(() => {
    if (!key) return;
    let e = store.get(key);
    if (!e) {
      e = { updatedAt: 0, fetcher: () => latest.current(), intervals: [], listeners: new Set() };
      store.set(key, e);
    }
    const entry = e;
    entry.fetcher = () => latest.current();
    entry.intervals.push(intervalMs);
    entry.listeners.add(rerender);
    void run(key);   // only fetches if stale and nothing is in flight
    schedule(key);
    rerender();      // show cached data immediately
    return () => {
      entry.intervals.splice(entry.intervals.indexOf(intervalMs), 1);
      entry.listeners.delete(rerender);
      schedule(key); // stops the timer when the last subscriber leaves
    };
  }, [key, intervalMs]);

  const e = key ? store.get(key) : undefined;
  return {
    data: e?.data as T | undefined,
    error: e?.error,
    loaded: !!e && e.updatedAt > 0,
    refresh: () => (key ? run(key, "force") : Promise.resolve()),
  };
}

/** Shared keys and intervals, so every screen uses the same poller. */
export const POLL = {
  list: 10_000,  // /pending, /products, conversations
  chat: 3_000,   // messages inside an open chat
  pending: (sellerId: string) => `pending:${sellerId}`,
  sellerProducts: (sellerId: string) => `sellerProducts:${sellerId}`,
  products: "products",
  conversations: (userId: string) => `conversations:${userId}`,
  messages: (conversationId: string, viewer: string) => `messages:${conversationId}:${viewer}`,
};

/** For tests. */
export const _pollStore = store;
