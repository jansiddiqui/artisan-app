import { useEffect, useMemo, useRef, useState } from "react";
import { Heart, Search, Store } from "lucide-react";
import { Link, useLocation } from "react-router";
import { api, listingIn, rupees, type PublicProduct } from "../../api";
import { greetingName, useApp } from "../../state";
import { Chip, EmptyState, ErrorBox, Heading, SkeletonGrid, Thumb, usePolling } from "../../ui";

const FAV_KEY = "kc.favourites";

/** Hearts are a per-device convenience (localStorage), not account data. */
function useFavourites() {
  const [favs, setFavs] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(FAV_KEY) ?? "[]") as string[]; } catch { return []; }
  });
  const toggle = (id: string) => setFavs((prev) => {
    const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
    try { localStorage.setItem(FAV_KEY, JSON.stringify(next)); } catch { /* storage unavailable */ }
    return next;
  });
  return { favs, toggle };
}

export default function Browse() {
  const { t, lang, user } = useApp();
  const location = useLocation();
  const searchRef = useRef<HTMLInputElement>(null);
  const [products, setProducts] = useState<PublicProduct[] | null>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const { favs, toggle } = useFavourites();

  usePolling(async () => {
    try {
      setProducts(await api.products());
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, 30000, []);

  // The floating search button focuses the search field.
  const focusRequest = (location.state as { focusSearch?: number } | null)?.focusSearch;
  useEffect(() => { if (focusRequest) searchRef.current?.focus(); }, [focusRequest]);

  const categoryOf = (p: PublicProduct) => (listingIn(p, lang)?.category || p.listing?.en?.category || "").trim();
  const categories = useMemo(
    () => [...new Set((products ?? []).map(categoryOf).filter(Boolean))].slice(0, 8),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [products, lang]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (products ?? []).filter((p) => {
      if (category && categoryOf(p) !== category) return false;
      if (!q) return true;
      // Search the buyer's language and English (titles + tags).
      const texts = [listingIn(p, lang), p.listing?.en].flatMap((l) => (l ? [l.title, ...l.tags] : []));
      return texts.some((s) => s.toLowerCase().includes(q));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [products, query, category, lang]);

  const firstName = greetingName(user?.name);

  return (
    <div className="rise">
      <Heading title={t("hello.name", { name: firstName })} sub={t("shop.sub")} />

      <label className="glass mt-5 flex min-h-14 items-center gap-3 rounded-full px-5">
        <Search className="h-5 w-5 shrink-0 text-muted" aria-hidden />
        <span className="sr-only">{t("shop.search")}</span>
        <input ref={searchRef} type="search" placeholder={t("shop.search")} value={query}
          onChange={(e) => setQuery(e.target.value)} data-testid="search"
          className="min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-muted outline-none" />
      </label>

      {categories.length > 0 && (
        <div className="no-scrollbar -mx-4 mt-4 flex gap-2 overflow-x-auto px-4 pb-1">
          <Chip active={category === null} onClick={() => setCategory(null)}>{t("shop.all")}</Chip>
          {categories.map((c) => (
            <Chip key={c} active={category === c} onClick={() => setCategory(c)} className="capitalize">{c}</Chip>
          ))}
        </div>
      )}

      <div className="mt-5">
        <ErrorBox error={error} />
        {products === null && !error && <SkeletonGrid count={4} />}
        {products && shown.length === 0 && <EmptyState icon={<Store className="h-6 w-6" aria-hidden />} text={t("shop.empty")} />}
        <div className="grid grid-cols-2 gap-3">
          {shown.map((p) => {
            const l = listingIn(p, lang);
            const fav = favs.includes(p.id);
            return (
              <div key={p.id} className="relative rounded-card bg-white p-2 shadow-soft transition active:scale-[0.98]">
                <Link to={`/shop/${p.id}`} data-testid="shop-card" className="block">
                  <Thumb src={p.image_url} alt={l?.title ?? ""} className="aspect-square w-full rounded-[18px]" />
                  <div className="px-1.5 pb-1.5 pt-2.5">
                    <p className="line-clamp-2 text-[15px] font-medium leading-snug text-ink">{l?.title}</p>
                    <p className="mt-1 text-base font-semibold text-clay-600">{rupees(p.list_price)}</p>
                  </div>
                </Link>
                <button onClick={() => toggle(p.id)} aria-pressed={fav} aria-label={fav ? t("fav.remove") : t("fav.add")}
                  className="glass absolute right-3.5 top-3.5 flex h-12 w-12 items-center justify-center rounded-full">
                  <Heart className={`h-5 w-5 ${fav ? "fill-clay-600 text-clay-600" : "text-ink"}`} aria-hidden />
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
