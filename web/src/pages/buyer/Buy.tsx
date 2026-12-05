import { useEffect, useState } from "react";
import { Info, Minus, Plus } from "lucide-react";
import { useNavigate, useParams } from "react-router";
import { api, listingIn, rupees, unitPriceFor, type PublicProduct } from "../../api";
import { useApp } from "../../state";
import { Button, Card, ErrorBox, Heading, SkeletonList, StatTile, StickyBar, Thumb } from "../../ui";

/** Mock checkout: quantity -> POST /orders -> confirmation. No payment. */
export default function Buy() {
  const { id } = useParams();
  const { t, lang, user } = useApp();
  const navigate = useNavigate();
  const [product, setProduct] = useState<PublicProduct | null>(null);
  const [qty, setQty] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => { api.product(id!).then(setProduct).catch(setError); }, [id]);
  if (!product) return error ? <ErrorBox error={error} /> : <div className="pt-4"><SkeletonList rows={2} /></div>;

  const unit = unitPriceFor(product.list_price ?? 0, product.bulk_tiers, qty);
  const total = unit * qty;
  const title = listingIn(product, lang)?.title;

  async function place() {
    setBusy(true);
    setError(null);
    try {
      const order = await api.placeOrder({ product_id: product!.id, buyer_id: user!.id, qty, unit_price: unit });
      navigate("/order-done", { state: { order, title } });
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  const step = "flex h-14 w-14 items-center justify-center rounded-full bg-white text-ink shadow-soft ring-1 ring-line transition active:scale-95 disabled:opacity-40";
  return (
    <div className="rise">
      <Heading title={t("buy.title")} sub={t("buy.sub")} />
      <Card className="mt-5 flex items-center gap-3">
        <Thumb src={product.image_url} alt={title ?? ""} className="h-16 w-16" />
        <p className="text-base font-medium leading-snug">{title}</p>
      </Card>

      <Card className="mt-3">
        <p className="text-center text-[15px] font-medium text-muted">{t("buy.qty")}</p>
        <div className="mt-3 flex items-center justify-center gap-8">
          <button className={step} aria-label="−" onClick={() => setQty(Math.max(1, qty - 1))} disabled={qty <= 1}>
            <Minus className="h-6 w-6" aria-hidden />
          </button>
          <span className="w-16 text-center text-[44px] font-light leading-none" data-testid="qty" aria-live="polite">{qty}</span>
          <button className={step} aria-label="+" onClick={() => setQty(qty + 1)} data-testid="qty-plus">
            <Plus className="h-6 w-6" aria-hidden />
          </button>
        </div>
      </Card>

      <div className="mt-3 grid grid-cols-2 gap-2.5">
        <StatTile value={rupees(unit)} label={t("buy.unit")} />
        <StatTile value={<span data-testid="total">{rupees(total)}</span>} label={t("buy.total")} accent />
      </div>

      <p className="mt-4 flex items-center justify-center gap-2 text-[15px] text-muted">
        <Info className="h-4 w-4" aria-hidden /> {t("buy.demo")}
      </p>
      <ErrorBox error={error} />
      <StickyBar>
        <Button onClick={place} disabled={busy} data-testid="place-order">{t("buy.place")} · {rupees(total)}</Button>
      </StickyBar>
    </div>
  );
}
