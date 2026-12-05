import { useState } from "react";
import { Check, Info, Pencil, Send, X } from "lucide-react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { api, listingIn, rupees, type PendingDraft, type Product } from "../../api";
import { POLL, refreshPolled, usePolled } from "../../polling";
import { useApp } from "../../state";
import {
  Button, Card, EmptyState, ErrorBox, errorText, inputCls, SkeletonList, StatusChip, StickyBar, Thumb, timeAgo,
  useToast, WarningCard,
} from "../../ui";

/** One pending draft: pick a suggested reply, edit it, send or reject. */
export default function InboxDetail() {
  const { id } = useParams();
  const { t, user, lang } = useApp();
  const toast = useToast();
  const navigate = useNavigate();
  // Opened from the list: show its data at once. The shared /pending poller (already warm
  // from the list) keeps it current without an extra request.
  const passed = useLocation().state as { item?: PendingDraft; product?: Product } | null;
  const fromList = passed?.item?.draft.id === id ? passed : null;
  const pendingQ = usePolled(POLL.pending(user!.id), () => api.pending(user!.id), POLL.list);
  const productsQ = usePolled(POLL.sellerProducts(user!.id), () => api.sellerProducts(user!.id), POLL.list);
  const [chosen, setChosen] = useState(0);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [warnings, setWarnings] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  // undefined = still loading, null = no longer pending (sent/rejected elsewhere)
  const item: PendingDraft | null | undefined = pendingQ.data
    ? pendingQ.data.find((p) => p.draft.id === id) ?? (busy ? fromList?.item : null)
    : fromList?.item;
  const product = productsQ.data?.find((p) => p.id === item?.product_id) ?? fromList?.product;

  if (item === undefined) {
    return pendingQ.error
      ? <ErrorBox error={pendingQ.error} onRetry={() => void pendingQ.refresh()} />
      : <div className="pt-4"><SkeletonList rows={3} /></div>;
  }
  if (item === null) {
    return (
      <div className="pt-6">
        <EmptyState icon={<Check className="h-6 w-6" aria-hidden />} text={t("inbox.sub_none")} />
        <Link to="/seller/inbox" className="mt-4 block text-center font-medium underline underline-offset-4">{t("inbox.title")}</Link>
      </div>
    );
  }

  const { draft, buyer_message: buyer } = item;
  const meta = draft.policy_decision;
  const options = draft.draft_options ?? [];
  const offer = buyer?.slots?.offered_price ?? null;

  async function act(fn: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      toast(message);
      navigate("/seller/inbox", { replace: true });
      void refreshPolled(POLL.pending(user!.id));  // badge + lists update at once
    } catch (e) {
      setError(e);
      toast(errorText(e, t), "error");
      setBusy(false);
    }
  }

  async function sendEdited(force: boolean) {
    if (!force) {
      setBusy(true);
      setError(null);
      try {
        const check = await api.checkEdit(draft.id, text);
        setBusy(false);
        if (check.warnings.length) return setWarnings(check.warnings);  // ask to confirm
      } catch (e) {
        setBusy(false);
        return setError(e);
      }
    }
    await act(() => api.approve(draft.id, chosen, text), t("inbox.sent"));
  }

  return (
    <div className="rise" data-testid="draft-card">
      <div className="flex items-center gap-3">
        <Thumb src={product?.image_url} alt="" className="h-12 w-12" />
        <div className="min-w-0">
          <p className="truncate text-base font-medium">{product ? listingIn(product, lang)?.title : "…"}</p>
          <p className="text-[13px] text-muted">{timeAgo(draft.created_at, lang)}</p>
        </div>
      </div>

      <Card className="mt-4">
        <p className="text-[13px] font-medium text-muted">{t("inbox.buyer_said")}</p>
        <p className="mt-1 text-xl font-light leading-snug text-ink" data-testid="buyer-text">{buyer?.text}</p>
        {buyer?.original_text && buyer.original_text !== buyer.text && (
          <p className="mt-2 text-sm text-muted">{t("inbox.original")}: {buyer.original_text}</p>
        )}
        {meta && (offer != null || meta.policy.counter_price != null) && (
          <div className="mt-3 flex flex-wrap gap-2">
            {offer != null && <StatusChip tone="grey">{t("inbox.offer", { price: rupees(offer) })}</StatusChip>}
            {meta.policy.counter_price != null && <StatusChip tone="clay">{t("inbox.counter", { price: rupees(meta.policy.counter_price) })}</StatusChip>}
          </div>
        )}
      </Card>

      {meta?.template_used && (
        <p className="mt-3 flex items-start gap-2 rounded-card bg-white/70 p-3 text-sm text-muted ring-1 ring-line">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> {t("inbox.template")}
        </p>
      )}

      {!editing ? (
        <>
          <h2 className="mb-2.5 mt-6 text-lg font-medium">{t("inbox.choose")}</h2>
          <div role="radiogroup" aria-label={t("inbox.choose")} className="space-y-2.5">
            {options.map((o, i) => (
              <button key={i} role="radio" aria-checked={chosen === i} onClick={() => setChosen(i)}
                data-testid={`option-${i}`}
                className={`flex w-full items-start gap-3 rounded-card bg-white p-4 text-left shadow-soft transition ${chosen === i ? "ring-2 ring-ink" : "ring-1 ring-black/[0.04]"}`}>
                <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${chosen === i ? "bg-ink text-white" : "ring-2 ring-line"}`}>
                  {chosen === i && <Check className="h-3.5 w-3.5" aria-hidden />}
                </span>
                <span className="min-w-0">
                  <span className="block text-[13px] font-medium text-muted">{t("inbox.option", { n: i + 1 })}</span>
                  <span className="mt-0.5 block text-base leading-relaxed text-ink">{o.seller_lang_text}</span>
                </span>
              </button>
            ))}
          </div>
        </>
      ) : (
        <div className="mt-6 space-y-3">
          <textarea className={`${inputCls} min-h-36`} value={text} data-testid="edit-text" aria-label={t("inbox.edit")}
            onChange={(e) => { setText(e.target.value); setWarnings(null); }} />
          {warnings && (
            <WarningCard title={t("inbox.warn_title")} testId="edit-warning">
              <ul className="list-disc space-y-0.5 pl-5">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            </WarningCard>
          )}
        </div>
      )}

      <ErrorBox error={error} />

      <StickyBar>
        {!editing ? (
          <>
            <Button variant="danger" full={false} className="shrink-0 px-4" disabled={busy}
              onClick={() => act(() => api.reject(draft.id), t("inbox.rejected"))}>
              <X className="h-5 w-5" aria-hidden /> {t("inbox.reject_short")}
            </Button>
            <Button variant="secondary" full={false} className="shrink-0 px-4" disabled={busy}
              onClick={() => { setText(options[chosen]?.seller_lang_text ?? ""); setWarnings(null); setEditing(true); }}>
              <Pencil className="h-4 w-4" aria-hidden /> {t("inbox.edit_short")}
            </Button>
            <Button full={false} className="flex-1" disabled={busy || !options.length} data-testid="send-reply"
              onClick={() => act(() => api.approve(draft.id, chosen), t("inbox.sent"))}>
              <Send className="h-4 w-4" aria-hidden /> {t("inbox.send")}
            </Button>
          </>
        ) : (
          <>
            <Button variant="secondary" full={false} className="shrink-0 px-5" disabled={busy}
              onClick={() => { setEditing(false); setWarnings(null); }}>
              {t("common.cancel")}
            </Button>
            {warnings
              ? <Button variant="danger" full={false} className="flex-1" disabled={busy} onClick={() => sendEdited(true)}>{t("inbox.send_anyway")}</Button>
              : <Button full={false} className="flex-1" disabled={busy || !text.trim()} onClick={() => sendEdited(false)}>
                  <Send className="h-4 w-4" aria-hidden /> {t("inbox.send_edit")}
                </Button>}
          </>
        )}
      </StickyBar>
    </div>
  );
}
