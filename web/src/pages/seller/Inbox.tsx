import { useState } from "react";
import { api, listingIn, rupees, type PendingDraft, type Product } from "../../api";
import { useApp } from "../../state";
import { Badge, Button, Card, ErrorBox, inputCls, PageTitle, Spinner, Thumb, usePolling } from "../../ui";

/** Pending reply drafts, polled every 5 s. Nothing reaches a buyer without a tap here. */
export default function Inbox() {
  const { t, user } = useApp();
  const [items, setItems] = useState<PendingDraft[] | null>(null);
  const [products, setProducts] = useState<Record<string, Product>>({});
  const [error, setError] = useState<unknown>(null);
  const [flash, setFlash] = useState("");

  const refresh = async () => {
    try {
      // Fetched together so a draft never shows up without its product photo/title.
      const [pending, all] = await Promise.all([api.pending(user!.id), api.sellerProducts(user!.id)]);
      setProducts(Object.fromEntries(all.map((p) => [p.id, p])));
      setItems(pending);
      setError(null);
    } catch (e) {
      setError(e);
    }
  };
  usePolling(refresh, 5000, [user?.id]);

  const done = (id: string, message: string) => {
    setItems((prev) => prev?.filter((p) => p.draft.id !== id) ?? null);
    setFlash(message);
    setTimeout(() => setFlash(""), 3000);
  };

  return (
    <div className="space-y-4">
      <PageTitle>{t("inbox.title")}</PageTitle>
      {flash && <p role="status" className="rounded-xl bg-green-100 p-3 text-center font-semibold text-green-800">{flash}</p>}
      <ErrorBox error={error} />
      {items === null && !error && <Spinner />}
      {items?.length === 0 && <p className="py-8 text-center text-lg text-stone-500">{t("inbox.empty")}</p>}
      {items?.map((item) => (
        <DraftCard key={item.draft.id} item={item} product={products[item.product_id]} onDone={done} />
      ))}
    </div>
  );
}

function DraftCard({ item, product, onDone }:
  { item: PendingDraft; product?: Product; onDone: (id: string, msg: string) => void }) {
  const { t, lang } = useApp();
  const { draft, buyer_message: buyer } = item;
  const meta = draft.policy_decision;
  const options = draft.draft_options ?? [];
  const [editing, setEditing] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [warnings, setWarnings] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function act(fn: () => Promise<unknown>, message = t("inbox.sent")) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onDone(draft.id, message);
    } catch (e) {
      setError(e);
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
    await act(() => api.approve(draft.id, editing ?? 0, text));
  }

  const offer = buyer?.slots?.offered_price ?? null;
  return (
    <Card className="space-y-3">
      <div data-testid="draft-card" className="space-y-3">
        <div className="flex items-center gap-3">
          <Thumb src={product?.image_url} className="h-14 w-14" />
          <p className="min-w-0 flex-1 truncate font-semibold">{product ? listingIn(product, lang)?.title : "…"}</p>
        </div>

        <div className="rounded-xl bg-stone-100 p-3">
          <p className="text-sm font-semibold text-stone-500">{t("inbox.buyer_said")}</p>
          <p className="text-lg" data-testid="buyer-text">{buyer?.text}</p>
          {buyer?.original_text && buyer.original_text !== buyer.text && (
            <p className="mt-1 text-sm text-stone-500">{t("inbox.original")}: {buyer.original_text}</p>
          )}
          {meta && (
            <div className="mt-2 flex flex-wrap gap-2">
              {offer != null && <Badge tone="blue">{t("inbox.offer", { price: rupees(offer) })}</Badge>}
              {meta.policy.counter_price != null && <Badge tone="clay">{t("inbox.counter", { price: rupees(meta.policy.counter_price) })}</Badge>}
            </div>
          )}
        </div>

        {meta?.template_used && (
          <p className="rounded-xl bg-sky-50 p-2 text-sm text-sky-900 ring-1 ring-sky-200">ℹ️ {t("inbox.template")}</p>
        )}

        {editing === null ? (
          options.map((o, i) => (
            <div key={i} className="rounded-xl border-2 border-clay-100 p-3">
              <p className="text-sm font-semibold text-clay-700">{t("inbox.option", { n: i + 1 })}</p>
              <p className="mb-3 text-lg" data-testid={`option-${i}`}>{o.seller_lang_text}</p>
              <div className="grid grid-cols-2 gap-2">
                <Button disabled={busy} onClick={() => act(() => api.approve(draft.id, i))} data-testid={`approve-${i}`}>
                  ✓ {t("inbox.approve")}
                </Button>
                <Button variant="secondary" disabled={busy}
                  onClick={() => { setEditing(i); setText(o.seller_lang_text); setWarnings(null); }}>
                  ✎ {t("inbox.edit")}
                </Button>
              </div>
            </div>
          ))
        ) : (
          <div className="space-y-2">
            <textarea className={`${inputCls} min-h-28`} value={text} data-testid="edit-text"
              onChange={(e) => { setText(e.target.value); setWarnings(null); }} />
            {warnings && (
              <div role="alert" className="rounded-xl bg-red-50 p-3 ring-2 ring-red-300">
                <p className="font-bold text-red-800">⚠️ {t("inbox.warn_title")}</p>
                <ul className="list-disc pl-5 text-red-800">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
              </div>
            )}
            <div className="grid grid-cols-2 gap-2">
              <Button variant="secondary" disabled={busy} onClick={() => { setEditing(null); setWarnings(null); }}>{t("common.cancel")}</Button>
              {warnings
                ? <Button variant="danger" disabled={busy} onClick={() => sendEdited(true)}>{t("inbox.send_anyway")}</Button>
                : <Button disabled={busy || !text.trim()} onClick={() => sendEdited(false)}>{t("inbox.send_edit")}</Button>}
            </div>
          </div>
        )}

        <ErrorBox error={error} />
        {editing === null && (
          <Button variant="danger" disabled={busy} onClick={() => act(() => api.reject(draft.id), t("inbox.rejected"))}>✕ {t("inbox.reject")}</Button>
        )}
      </div>
    </Card>
  );
}
