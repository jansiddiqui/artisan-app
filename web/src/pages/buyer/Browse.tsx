import { useMemo, useState } from "react";
import { Link } from "react-router";
import { api, listingIn, rupees, type PublicProduct } from "../../api";
import { useApp } from "../../state";
import { ErrorBox, inputCls, PageTitle, Spinner, Thumb, usePolling } from "../../ui";

export default function Browse() {
  const { t, lang } = useApp();
  const [products, setProducts] = useState<PublicProduct[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState<unknown>(null);

  usePolling(async () => {
    try {
      setProducts(await api.products());
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, 30000, []);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return products ?? [];
    return (products ?? []).filter((p) => {
      // Search the buyer's language and English (titles + tags).
      const texts = [listingIn(p, lang), p.listing?.en].flatMap((l) => (l ? [l.title, ...l.tags] : []));
      return texts.some((s) => s.toLowerCase().includes(q));
    });
  }, [products, query, lang]);

  return (
    <div className="space-y-4">
      <PageTitle>{t("shop.title")}</PageTitle>
      <input className={inputCls} type="search" placeholder={`🔍 ${t("shop.search")}`} value={query}
        onChange={(e) => setQuery(e.target.value)} data-testid="search" />
      <ErrorBox error={error} />
      {products === null && !error && <Spinner />}
      {products && shown.length === 0 && <p className="py-8 text-center text-lg text-stone-500">{t("shop.empty")}</p>}
      <div className="grid grid-cols-2 gap-3">
        {shown.map((p) => (
          <Link key={p.id} to={`/shop/${p.id}`} data-testid="shop-card"
            className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-stone-200 active:scale-[0.98]">
            <Thumb src={p.image_url} className="aspect-square w-full rounded-none" />
            <div className="p-2.5">
              <p className="line-clamp-2 text-base font-semibold leading-snug">{listingIn(p, lang)?.title}</p>
              <p className="mt-1 text-lg font-bold text-clay-700">{rupees(p.list_price)}</p>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
