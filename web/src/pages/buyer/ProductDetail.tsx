import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, listingIn, rupees, type PublicProduct } from "../../api";
import { useApp } from "../../state";
import { Badge, Button, Card, ErrorBox, PageTitle, Spinner, Thumb } from "../../ui";

export default function ProductDetail() {
  const { id } = useParams();
  const { t, lang, user } = useApp();
  const navigate = useNavigate();
  const [product, setProduct] = useState<PublicProduct | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.product(id!).then(setProduct).catch(setError); }, [id]);

  async function chat() {
    setBusy(true);
    setError(null);
    try {
      const conv = await api.startConversation(id!, user!.id);
      navigate(`/chats/${conv.id}`);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  if (!product) return error ? <ErrorBox error={error} /> : <Spinner />;
  const l = listingIn(product, lang);

  return (
    <div className="space-y-4">
      <PageTitle back>{t("nav.shop")}</PageTitle>
      <Thumb src={product.image_url} className="aspect-square w-full" />
      <div>
        <h1 className="text-2xl font-bold" data-testid="product-title">{l?.title}</h1>
        <p className="mt-1 text-3xl font-bold text-clay-700">
          {rupees(product.list_price)} <span className="text-base font-normal text-stone-500">{t("prod.per_piece")}</span>
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          {product.bulk_tiers.map((b) => (
            <Badge key={b.min_qty} tone="green">{t("prod.bulk", { min: b.min_qty, pct: b.discount_pct })}</Badge>
          ))}
          {product.delivery_days && <Badge tone="blue">🚚 {t("prod.delivery", { days: product.delivery_days })}</Badge>}
          {product.allow_customization && <Badge tone="clay">{t("prod.custom")}</Badge>}
        </div>
      </div>

      <p className="whitespace-pre-line text-lg leading-relaxed">{l?.description}</p>

      {!!l?.specifications.length && (
        <Card>
          <h2 className="mb-2 text-lg font-bold">{t("prod.specs")}</h2>
          <ul className="space-y-1">{l.specifications.map((s, i) => <li key={i}>• {s}</li>)}</ul>
        </Card>
      )}
      {!!l?.features.length && (
        <Card>
          <h2 className="mb-2 text-lg font-bold">{t("prod.features")}</h2>
          <ul className="space-y-1">{l.features.map((s, i) => <li key={i}>• {s}</li>)}</ul>
        </Card>
      )}

      <ErrorBox error={error} />
      <div className="grid grid-cols-2 gap-3">
        <Button onClick={() => navigate(`/buy/${product.id}`)} data-testid="buy-now">{t("prod.buy")}</Button>
        <Button variant="secondary" onClick={chat} disabled={busy} data-testid="chat-offer">💬 {t("prod.chat")}</Button>
      </div>
    </div>
  );
}
