import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, listingIn, rupees, type Product } from "../../api";
import { useApp } from "../../state";
import { Badge, Button, Card, ErrorBox, PageTitle, Spinner, Thumb, usePolling } from "../../ui";

export default function SellerHome() {
  const { t, user, lang } = useApp();
  const navigate = useNavigate();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [pending, setPending] = useState(0);
  const [error, setError] = useState<unknown>(null);

  usePolling(async () => {
    try {
      const [p, d] = await Promise.all([api.sellerProducts(user!.id), api.pending(user!.id)]);
      setProducts(p);
      setPending(d.length);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, 10000, [user?.id]);

  return (
    <div className="space-y-4">
      <PageTitle>{t("home.title")}</PageTitle>

      {pending > 0 && (
        <Link to="/seller/inbox" data-testid="pending-banner"
          className="flex min-h-14 items-center gap-3 rounded-2xl bg-amber-100 px-4 font-semibold text-amber-900">
          <span className="text-2xl">📥</span>
          {pending === 1 ? t("home.pending_one") : t("home.pending", { n: pending })}
        </Link>
      )}

      <Button onClick={() => navigate("/seller/add")} data-testid="add-product" className="text-xl">
        ＋ {t("home.add")}
      </Button>

      <ErrorBox error={error} />
      {products === null && !error && <Spinner />}
      {products?.length === 0 && <p className="py-6 text-center text-lg text-stone-500">{t("home.empty")}</p>}

      <div className="space-y-3">
        {products?.map((p) => (
          <Link key={p.id} to={`/seller/products/${p.id}`} data-testid="product-row">
            <Card className="mb-3 flex items-center gap-3">
              <Thumb src={p.image_url} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-lg font-semibold">{listingIn(p, lang)?.title ?? "…"}</p>
                <p className="text-stone-600">{rupees(p.list_price)}</p>
              </div>
              <Badge tone={p.status === "published" ? "green" : "grey"}>
                {p.status === "published" ? t("status.published") : t("status.draft")}
              </Badge>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
