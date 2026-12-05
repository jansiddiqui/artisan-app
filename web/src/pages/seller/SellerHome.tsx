import { ChevronRight, ImagePlus, Inbox, Plus } from "lucide-react";
import { Link, useNavigate } from "react-router";
import { api, listingIn, rupees } from "../../api";
import { POLL, usePolled } from "../../polling";
import { greetingName, useApp } from "../../state";
import {
  Button, EmptyState, ErrorBox, Heading, SectionTitle, SkeletonGrid, StatTile, StatusChip, Thumb, timeAgo,
} from "../../ui";

export default function SellerHome() {
  const { t, user, lang } = useApp();
  const navigate = useNavigate();
  // Shared pollers: the nav badge and the inbox use the same /pending request.
  const productsQ = usePolled(POLL.sellerProducts(user!.id), () => api.sellerProducts(user!.id), POLL.list);
  const pendingQ = usePolled(POLL.pending(user!.id), () => api.pending(user!.id), POLL.list);
  const products = productsQ.loaded ? productsQ.data ?? null : null;
  const pending = pendingQ.data ?? [];
  const error = !productsQ.data ? productsQ.error : null;

  const byId = Object.fromEntries((products ?? []).map((p) => [p.id, p]));
  const published = products?.filter((p) => p.status === "published").length ?? 0;
  const firstName = greetingName(user?.name);

  return (
    <div className="rise">
      <Heading title={t("hello.name", { name: firstName })} sub={t("home.sub")} />

      <div className="mt-6 grid grid-cols-3 gap-2.5">
        <StatTile value={products?.length ?? "–"} label={t("stat.products")} />
        <StatTile value={pending.length} label={t("stat.replies")} accent={pending.length > 0} />
        <StatTile value={published} label={t("stat.published")} />
      </div>

      <ErrorBox error={error} onRetry={() => void productsQ.refresh()} />

      {pending.length > 0 && (
        <>
          <SectionTitle action={
            <Link to="/seller/inbox" className="inline-flex min-h-11 items-center gap-0.5 text-[15px] font-medium text-muted hover:text-ink">
              {t("common.see_all")} <ChevronRight className="h-4 w-4" aria-hidden />
            </Link>}>
            {t("home.replies_title")}
          </SectionTitle>
          <Link to="/seller/inbox" data-testid="pending-banner" className="block space-y-2.5"
            aria-label={pending.length === 1 ? t("home.pending_one") : t("home.pending", { n: pending.length })}>
            {pending.slice(0, 2).map((d) => (
              <div key={d.draft.id} className="flex items-center gap-3 rounded-card bg-white p-3 shadow-soft">
                <Thumb src={byId[d.product_id]?.image_url} className="h-12 w-12" />
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-[15px] leading-snug text-ink">{d.buyer_message?.text}</p>
                  <p className="mt-0.5 text-[13px] text-muted">{timeAgo(d.draft.created_at, lang)}</p>
                </div>
                <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-clay-600" aria-label={t("inbox.unread")} />
              </div>
            ))}
          </Link>
        </>
      )}

      <SectionTitle>{t("home.title")}</SectionTitle>
      {products === null && !error && <SkeletonGrid count={4} />}
      {products?.length === 0 && (
        <EmptyState icon={<ImagePlus className="h-6 w-6" aria-hidden />} text={t("home.empty")}
          action={
            <Button full={false} onClick={() => navigate("/seller/add")} data-testid="empty-add-product">
              <Plus className="h-5 w-5" aria-hidden /> {t("home.add")}
            </Button>} />
      )}
      <div className="grid grid-cols-2 gap-3">
        {products?.map((p) => {
          const title = listingIn(p, lang)?.title;
          return (
            <Link key={p.id} to={`/seller/products/${p.id}`} data-testid="product-row"
              className="group rounded-card bg-white p-2 shadow-soft transition active:scale-[0.98]">
              <div className="relative">
                <Thumb src={p.image_url} alt={title ?? ""} className="aspect-square w-full rounded-[18px]" />
                <StatusChip tone={p.status === "published" ? "green" : "grey"} className="absolute left-2 top-2 bg-white/90">
                  {p.status === "published" ? t("status.published") : t("status.draft")}
                </StatusChip>
              </div>
              <div className="px-1.5 pb-1.5 pt-2.5">
                <p className="line-clamp-2 text-[15px] font-medium leading-snug">{title ?? "…"}</p>
                <p className="mt-1 text-[15px] font-semibold text-clay-600">{rupees(p.list_price)}</p>
              </div>
            </Link>
          );
        })}
      </div>

      {products !== null && pending.length === 0 && products.length > 0 && (
        <p className="mt-6 flex items-center justify-center gap-2 text-sm text-muted">
          <Inbox className="h-4 w-4" aria-hidden /> {t("inbox.empty")}
        </p>
      )}
    </div>
  );
}
