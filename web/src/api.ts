// One typed client for every backend endpoint. Base URL from VITE_API_URL.

export const API_URL: string = (import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

// ------------------------------------------------------------------ types

export type Role = "seller" | "buyer";
export type Lang = "en" | "hi" | "pa";
export type Provenance = "visible" | "inferred" | "unknown";

export interface User { id: string; name: string; role: Role; preferred_lang: string; created_at: string }

export interface Attribute { name: string; value: string; provenance: Provenance; confidence: number }
export interface BulkTier { min_qty: number; discount_pct: number }

export interface Listing {
  title: string; description: string; specifications: string[]; features: string[];
  tags: string[]; seo_keywords: string[]; category: string; claims: string[];
}
export interface ClaimCheck { claim: string; supported: boolean; source: string; reason: string }
export interface Verification {
  checks: ClaimCheck[]; unsupported_count: number; retries_used: number;
  removed_sentences: string[]; mode: "enforce" | "report_only"; variant: string;
}

export interface PublicProduct {
  id: string; seller_id: string; status: "draft" | "published"; image_url: string | null;
  listing: Record<string, Listing> | null; list_price: number | null; bulk_tiers: BulkTier[];
  allow_customization: boolean; delivery_days: string | null; created_at: string;
}
export interface Product extends PublicProduct {
  attributes: { variant?: string; attributes?: Attribute[]; questions_for_artisan?: string[] } | null;
  artisan_facts: Record<string, string | number | boolean> | null;
  verification: Verification | null;
  floor_price: number | null; max_discount_pct: number;
}

export interface ArtisanFacts {
  artisan_facts: Record<string, string>;
  list_price: number; floor_price: number; max_discount_pct: number;
  bulk_tiers: BulkTier[]; allow_customization: boolean; delivery_days: string | null;
}
export interface AnalyzeResponse {
  product_id: string; image_url: string; variant: string;
  attributes: Attribute[]; questions_for_artisan: string[];
}
export interface GenerateResponse { product_id: string; listing: Record<string, Listing>; verification: Verification }

export interface DraftOption { buyer_lang_text: string; seller_lang_text: string }
export interface PolicyDecision {
  decision: string; allowed_amounts: number[]; min_allowed: number; unit_ask: number;
  counter_price: number | null; accepted_price: number | null; total: number | null; qty: number;
}
export interface DraftMeta {
  variant: string; policy: PolicyDecision; policy_source: string;
  guard: { ok: boolean; violations: string[]; amounts_found: number[] };
  guard_mode: string; regenerated: boolean; template_used: boolean;
  buyer_lang: string; seller_lang: string;
}
export interface MessageView {
  id: string; conversation_id: string; sender: Role; status: "received" | "draft_pending" | "sent" | "rejected";
  text: string | null; lang: string | null; original_text: string | null; original_lang: string | null;
  intent: string | null; slots: { offered_price?: number | null; qty?: number | null; color?: string | null } | null;
  draft_options: DraftOption[] | null; policy_decision: DraftMeta | null;
  created_at: string;
}
export interface Conversation { id: string; product_id: string; buyer_id: string; seller_id: string; created_at: string }
export interface ConversationSummary extends Conversation {
  role: Role; product_title: string | null; image_url: string | null; other_name: string | null;
  last_message: MessageView | null; pending_drafts: number;
}
export interface PendingDraft { product_id: string; draft: MessageView; buyer_message: MessageView | null }
export interface SendMessageResponse { buyer_message: MessageView; draft_id: string; draft_status: string }
export interface ApproveResponse { message: MessageView; warnings: string[]; conversation_state: Record<string, unknown> }
export interface Order { id: string; product_id: string; buyer_id: string; qty: number; unit_price: number; status: string; created_at: string }

// ------------------------------------------------------------------ errors

export type ErrorKind =
  | "ai_busy" | "ai_credits" | "ai_quota" | "daily_limit" | "rate_limited" | "too_large" | "waking_failed"
  | "network" | "not_found" | "invalid" | "conflict" | "server";

export class ApiError extends Error {
  constructor(public kind: ErrorKind, public detail: string, public status?: number) {
    super(detail);
  }
}

function detailText(body: unknown): string {
  const d = (body as { detail?: unknown })?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => (e as { msg?: string }).msg ?? String(e)).join("; ");
  return "";
}

// ------------------------------------------------------------------ cold start
// Free hosting (Voroa, Render) puts the backend to sleep after a while without requests.
// While it starts, the host answers with its own HTML page ("Starting your app...") or
// with no usable response at all (that page has no CORS headers, so fetch just fails).
// Our API always answers JSON, so:
//   - the server is "awake" ONLY when GET /health returns JSON {"status": "ok"};
//   - HTML, a non-200 status, or a network/CORS error all mean "still waking":
//     show the banner and try /health again every 3 s, for up to 90 s;
//   - after 90 s the banner shows an error with a Retry button (state "failed").
// Any API call that gets HTML (or no response) sends the app through the same wake-up
// flow and is then retried once, instead of crashing on the HTML.

export type WakeState = "unknown" | "waking" | "awake" | "failed";
const SLEEP_AFTER_MS = 14 * 60_000;   // idle this long -> the server may be asleep again
const WAKE_TIMEOUT_MS = 90_000;
const WAKE_RETRY_MS = 3_000;
const HEALTH_TIMEOUT_MS = 15_000;     // one /health attempt
const BANNER_DELAY_MS = 2_500;        // a fast server never shows the banner
let wakeState: WakeState = "unknown";
let lastOk = 0;
let wakePromise: Promise<boolean> | null = null;
const wakeListeners = new Set<(s: WakeState) => void>();

export function onWakeChange(fn: (s: WakeState) => void): () => void {
  wakeListeners.add(fn);
  fn(wakeState);
  return () => { wakeListeners.delete(fn); };
}

function setWake(s: WakeState) {
  if (s === wakeState) return;
  wakeState = s;
  wakeListeners.forEach((fn) => fn(s));
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** True only for a real JSON response (our API), never for a host's HTML page. */
function isJson(res: Response): boolean {
  return (res.headers.get("content-type") ?? "").toLowerCase().includes("application/json");
}

/** One /health attempt: awake only if it is JSON with status "ok". */
async function healthOk(): Promise<boolean> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), HEALTH_TIMEOUT_MS);
  try {
    const res = await fetch(API_URL + "/health", { signal: ctrl.signal, cache: "no-store" });
    if (!res.ok || !isJson(res)) return false;            // e.g. "Starting your app..." HTML
    const body = (await res.json().catch(() => null)) as { status?: unknown } | null;
    return body?.status === "ok";
  } catch {
    return false;                                          // network/CORS error, timeout
  } finally {
    clearTimeout(timer);
  }
}

/** Polls /health until awake. Resolves to true if the server had to be woken up. */
async function wakeServer(): Promise<boolean> {
  const deadline = Date.now() + WAKE_TIMEOUT_MS;
  const slow = setTimeout(() => setWake("waking"), BANNER_DELAY_MS);
  let failedTries = 0;
  try {
    for (;;) {
      if (await healthOk()) {
        lastOk = Date.now();
        setWake("awake");
        return failedTries > 0;
      }
      failedTries += 1;
      setWake("waking");
      if (Date.now() + WAKE_RETRY_MS > deadline) {
        setWake("failed");
        throw new ApiError("waking_failed", "server did not wake up");
      }
      await sleep(WAKE_RETRY_MS);
    }
  } finally {
    clearTimeout(slow);
  }
}

/** Resolves once GET /health answers {"status":"ok"} (one shared wake-up for all callers).
 *  Resolves to true if the server was asleep. After a failed wake-up it rejects at once
 *  until the user taps Retry (so polling screens don't restart the 90 s wait forever). */
export function ensureAwake(): Promise<boolean> {
  if (wakeState === "awake" && Date.now() - lastOk < SLEEP_AFTER_MS) return Promise.resolve(false);
  if (wakeState === "failed") return Promise.reject(new ApiError("waking_failed", "server did not wake up"));
  if (wakeState === "awake") wakeState = "unknown";  // idle long enough to have fallen asleep
  wakePromise ??= wakeServer().finally(() => { wakePromise = null; });
  return wakePromise;
}

/** The banner's Retry button: start a new 90 s wake-up. */
export function retryWake(): Promise<boolean> {
  if (wakeState === "failed") setWake("waking");
  if (wakeState !== "awake") wakeState = "unknown";
  return ensureAwake();
}

/** A request got HTML or no response: the server may have gone back to sleep. */
function suspectAsleep() {
  if (wakeState === "awake") wakeState = "unknown";
  lastOk = 0;
}

// ------------------------------------------------------------------ request

async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
  await ensureAwake();
  let res: Response;
  try {
    res = await fetch(API_URL + path, {
      method,
      headers: body instanceof FormData || body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    // Possibly the host's start page (no CORS headers). Retry only if the server really was
    // asleep; if it was awake, the request may have been processed, so don't send it twice.
    if (!retried) {
      suspectAsleep();
      if (await ensureAwake()) return request<T>(method, path, body, true);
    }
    throw new ApiError("network", "network error");
  }
  if (!isJson(res)) {
    // HTML instead of our JSON: the host answered, our app did not see the request.
    if (!retried) {
      suspectAsleep();
      await ensureAwake();
      return request<T>(method, path, body, true);
    }
    throw new ApiError("waking_failed", `unexpected ${res.status} response (not JSON)`, res.status);
  }
  lastOk = Date.now();
  const data = await res.json().catch(() => null);
  if (res.ok) return data as T;
  const detail = detailText(data) || res.statusText;
  // The backend sends {code, message, detail}; the code decides what the user is told.
  const code = (data as { code?: unknown } | null)?.code;
  const byCode: Record<string, ErrorKind> = {
    ai_credits_exhausted: "ai_credits", ai_quota: "ai_quota", ai_busy: "ai_busy", ai_error: "ai_busy",
    daily_limit: "daily_limit",
  };
  const kind: ErrorKind =
    typeof code === "string" && byCode[code] ? byCode[code]
      : res.status === 503 && detail.includes("Daily AI limit") ? "daily_limit"
      : res.status === 429 ? "rate_limited"
      : res.status === 413 ? "too_large"
      : res.status === 502 || res.status === 503 || res.status === 504 ? "ai_busy"
      : res.status === 404 ? "not_found"
      : res.status === 409 ? "conflict"
      : res.status === 422 ? "invalid"
      : "server";
  throw new ApiError(kind, detail, res.status);
}

// ------------------------------------------------------------------ endpoints

export const api = {
  health: () => request<{ status: string }>("GET", "/health"),
  createUser: (b: { name: string; role: Role; preferred_lang: string }) => request<User>("POST", "/users", b),

  // catalog (seller)
  analyze: (image: File, sellerId: string) => {
    const form = new FormData();
    form.append("image", image);
    form.append("seller_id", sellerId);
    return request<AnalyzeResponse>("POST", "/catalog/analyze", form);
  },
  generate: (productId: string, facts: ArtisanFacts) =>
    request<GenerateResponse>("POST", `/catalog/${productId}/generate`, facts),
  sellerProducts: (sellerId: string) => request<Product[]>("GET", `/sellers/${sellerId}/products`),
  sellerProduct: (sellerId: string, productId: string) =>
    request<Product>("GET", `/sellers/${sellerId}/products/${productId}`),
  updateProduct: (productId: string, b: Partial<Pick<Product, "list_price" | "floor_price" | "max_discount_pct" | "bulk_tiers" | "allow_customization" | "delivery_days">> & { listing?: Record<string, Listing> }) =>
    request<Product>("PUT", `/products/${productId}`, b),
  publish: (productId: string) => request<Product>("POST", `/products/${productId}/publish`),

  // browse (buyer)
  products: () => request<PublicProduct[]>("GET", "/products"),
  product: (productId: string) => request<PublicProduct>("GET", `/products/${productId}`),

  // chat
  startConversation: (productId: string, buyerId: string) =>
    request<Conversation>("POST", "/conversations", { product_id: productId, buyer_id: buyerId }),
  sendMessage: (conversationId: string, text: string) =>
    request<SendMessageResponse>("POST", `/conversations/${conversationId}/messages`, { sender: "buyer", text }),
  messages: (conversationId: string, viewer: Role) =>
    request<MessageView[]>("GET", `/conversations/${conversationId}/messages?viewer=${viewer}`),
  conversations: (userId: string) => request<ConversationSummary[]>("GET", `/users/${userId}/conversations`),

  // seller inbox
  pending: (sellerId: string) => request<PendingDraft[]>("GET", `/sellers/${sellerId}/pending`),
  checkEdit: (messageId: string, editedText: string) =>
    request<{ warnings: string[] }>("POST", `/messages/${messageId}/check-edit`, { edited_text: editedText }),
  approve: (messageId: string, chosenOption: number, editedText?: string) =>
    request<ApproveResponse>("POST", `/messages/${messageId}/approve`,
      { chosen_option: chosenOption, ...(editedText ? { edited_text: editedText } : {}) }),
  reject: (messageId: string) => request<MessageView>("POST", `/messages/${messageId}/reject`),

  // orders (mock)
  placeOrder: (b: { product_id: string; buyer_id: string; qty: number; unit_price: number }) =>
    request<Order>("POST", "/orders", b),
};

// ------------------------------------------------------------------ helpers

export const MAX_UPLOAD_BYTES = 8 * 1024 * 1024;
const UPLOAD_TYPES = ["image/jpeg", "image/png", "image/webp"];
const RESIZE_ABOVE_BYTES = 2 * 1024 * 1024;
const MAX_SIDE = 2048;

/** Make a photo safe to upload: big or unusual images are re-encoded in the browser as a
 *  JPEG of at most 2048 px (faster on mobile data, always under the 8 MB server limit).
 *  Throws "bad_type" if the browser cannot read the image, "too_big" if it stays too large. */
export async function prepareImage(file: File): Promise<File> {
  if (file.size <= RESIZE_ABOVE_BYTES && UPLOAD_TYPES.includes(file.type)) return file;
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error("bad_type");
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, "image/jpeg", 0.85));
  if (!blob) throw new Error("bad_type");
  if (blob.size > MAX_UPLOAD_BYTES) throw new Error("too_big");
  return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
}

/** Listing in the wanted language, falling back to English. */
export function listingIn(p: { listing: Record<string, Listing> | null }, lang: string): Listing | null {
  return p.listing?.[lang] ?? p.listing?.en ?? null;
}

/** Bulk unit price shown to buyers (same rule as the backend, rounded up to a rupee). */
export function unitPriceFor(listPrice: number, tiers: BulkTier[], qty: number): number {
  const pct = Math.max(0, ...tiers.filter((t) => qty >= t.min_qty).map((t) => t.discount_pct));
  return Math.ceil(listPrice * (1 - pct / 100) - 1e-9);
}

export const rupees = (n: number | null | undefined) =>
  n == null ? "" : "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
