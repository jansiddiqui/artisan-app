import { useState } from "react";
import { ChevronRight, Inbox as InboxIcon } from "lucide-react";
import { Link } from "react-router";
import { api, listingIn, type PendingDraft, type Product } from "../../api";
import { useApp } from "../../state";
import { EmptyState, ErrorBox, Heading, SkeletonList, Thumb, timeAgo, usePolling } from "../../ui";

/** Pending reply drafts, polled every 5 s. Nothing reaches a buyer without a tap here. */
export default function Inbox() {
  const { t, user, lang } = useApp();
  const [items, setItems] = useState<PendingDraft[] | null>(null);
  const [products, setProducts] = useState<Record<string, Product>>({});
  const [error, setError] = useState<unknown>(null);

  usePolling(async () => {
    try {
      // Fetched together so a draft never shows up without its product photo/title.
      const [pending, all] = await Promise.all([api.pending(user!.id), api.sellerProducts(user!.id)]);
      setProducts(Object.fromEntries(all.map((p) => [p.id, p])));
      setItems(pending);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, 5000, [user?.id]);

  return (
    <div className="rise">
      <Heading title={t("inbox.title")}
        sub={items === null ? " " : items.length ? t("inbox.sub", { n: items.length }) : t("inbox.sub_none")} />

      <div className="mt-6">
        <ErrorBox error={error} />
        {items === null && !error && <SkeletonList rows={3} />}
        {items?.length === 0 && <EmptyState icon={<InboxIcon className="h-6 w-6" aria-hidden />} text={t("inbox.empty")} />}
        {!!items?.length && (
          <ul className="overflow-hidden rounded-card bg-white shadow-soft">
            {items.map((item, i) => {
              const product = products[item.product_id];
              return (
                <li key={item.draft.id} className={i ? "border-t border-line" : ""}>
                  <Link to={`/seller/inbox/${item.draft.id}`} data-testid="inbox-item" state={{ item, product }}
                    className="flex items-start gap-3 px-4 py-3.5 transition hover:bg-stone-50">
                    <Thumb src={product?.image_url} className="h-12 w-12" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[13px] font-medium text-muted">
                        {product ? listingIn(product, lang)?.title : "…"}
                      </p>
                      <p className="line-clamp-2 text-[15px] leading-snug text-ink">{item.buyer_message?.text}</p>
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-2 pt-0.5">
                      <span className="text-[12px] text-muted">{timeAgo(item.draft.created_at, lang)}</span>
                      <span className="h-2.5 w-2.5 rounded-full bg-clay-600" aria-label={t("inbox.unread")} />
                    </div>
                    <ChevronRight className="mt-3 h-4 w-4 shrink-0 text-faint" aria-hidden />
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
