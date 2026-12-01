import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, listingIn, rupees, unitPriceFor, type PublicProduct } from "../../api";
import { useApp } from "../../state";
import { Button, Card, ErrorBox, PageTitle, Spinner, Thumb } from "../../ui";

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
  if (!product) return error ? <ErrorBox error={error} /> : <Spinner />;

  const unit = unitPriceFor(product.list_price ?? 0, product.bulk_tiers, qty);
  const total = unit * qty;

  async function place() {
    setBusy(true);
    setError(null);
    try {
      const order = await api.placeOrder({ product_id: product!.id, buyer_id: user!.id, qty, unit_price: unit });
      navigate("/order-done", { state: { order, title: listingIn(product!, lang)?.title } });
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  const step = "flex h-14 w-14 items-center justify-center rounded-2xl bg-white text-3xl font-bold ring-2 ring-clay-200 active:bg-clay-50";
  return (
    <div className="space-y-4">
      <PageTitle back>{t("buy.title")}</PageTitle>
      <Card className="flex items-center gap-3">
        <Thumb src={product.image_url} />
        <p className="text-lg font-semibold">{listingIn(product, lang)?.title}</p>
      </Card>

      <Card className="space-y-4">
        <p className="text-lg font-semibold">{t("buy.qty")}</p>
        <div className="flex items-center justify-center gap-6">
          <button className={step} aria-label="-" onClick={() => setQty(Math.max(1, qty - 1))}>−</button>
          <span className="w-16 text-center text-4xl font-bold" data-testid="qty">{qty}</span>
          <button className={step} aria-label="+" onClick={() => setQty(qty + 1)} data-testid="qty-plus">＋</button>
        </div>
        <div className="flex justify-between text-lg"><span>{t("buy.unit")}</span><span>{rupees(unit)}</span></div>
        <div className="flex justify-between text-2xl font-bold"><span>{t("buy.total")}</span><span data-testid="total">{rupees(total)}</span></div>
      </Card>

      <p className="text-center text-stone-500">{t("buy.demo")}</p>
      <ErrorBox error={error} />
      <Button onClick={place} disabled={busy} data-testid="place-order">{t("buy.place")}</Button>
    </div>
  );
}
