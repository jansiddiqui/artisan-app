import { useEffect, useState } from "react";
import { ArrowLeft, MessageCircle, Palette, Share2, ShoppingBag } from "lucide-react";
import { useNavigate, useParams } from "react-router";
import { api, listingIn, rupees, type PublicProduct } from "../../api";
import { useApp } from "../../state";
import { Button, Card, ErrorBox, IconButton, SkeletonList, StatTile, StatusChip, StickyBar, useToast } from "../../ui";

export default function ProductDetail() {
  const { id } = useParams();
  const { t, lang, user } = useApp();
  const toast = useToast();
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

  async function share() {
    const url = window.location.href;
    try {
      if (navigator.share) await navigator.share({ title: listingIn(product!, lang)?.title, url });
      else {
        await navigator.clipboard.writeText(url);
        toast(t("prod.link_copied"));
      }
    } catch { /* the user closed the share sheet */ }
  }

  if (!product) return <div className="px-4 pt-6">{error ? <ErrorBox error={error} /> : <SkeletonList rows={2} />}</div>;
  const l = listingIn(product, lang);
  const best = product.bulk_tiers.reduce<{ min_qty: number; discount_pct: number } | null>(
    (b, x) => (!b || x.discount_pct > b.discount_pct ? x : b), null);

  return (
    <div className="rise">
      <div className="relative">
        {product.image_url
          ? <img src={product.image_url} alt={l?.title ?? ""} className="aspect-[4/5] w-full object-cover" />
          : <div className="aspect-[4/5] w-full bg-clay-50" />}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/75 via-black/10 to-black/20" />
        <div className="absolute inset-x-0 top-0 flex justify-between px-4 pt-[max(0.75rem,env(safe-area-inset-top))]">
          <IconButton label={t("common.back")} onClick={() => navigate(-1)}><ArrowLeft className="h-5 w-5" aria-hidden /></IconButton>
          <IconButton label={t("prod.share")} onClick={share}><Share2 className="h-5 w-5" aria-hidden /></IconButton>
        </div>
        <div className="absolute inset-x-0 bottom-0 px-5 pb-6">
          {l?.category && <StatusChip tone="dark" className="mb-2 capitalize">{l.category}</StatusChip>}
          <h1 className="heading text-[30px] font-light leading-tight text-white" data-testid="product-title">{l?.title}</h1>
        </div>
      </div>

      <div className="px-4 pt-5">
        <div className="grid grid-cols-3 gap-2.5">
          <StatTile value={rupees(product.list_price)} label={t("prod.per_piece")} accent className="px-3" />
          <StatTile value={<span className="block text-[19px] leading-tight">{product.delivery_days || "–"}</span>} label={t("prod.delivery_tile")} className="px-3" />
          <StatTile className="px-3"
            value={<span className="block text-[19px] leading-tight">{best ? t("prod.bulk_value", { pct: best.discount_pct }) : "–"}</span>}
            label={best ? t("prod.bulk_min", { min: best.min_qty }) : t("prod.bulk_tile")} />
        </div>

        {product.allow_customization && (
          <p className="mt-3"><StatusChip tone="clay" icon={<Palette className="h-3.5 w-3.5" aria-hidden />}>{t("prod.custom")}</StatusChip></p>
        )}

        <p className="mt-5 whitespace-pre-line text-base leading-relaxed text-ink">{l?.description}</p>

        {!!l?.specifications.length && (
          <Card className="mt-5">
            <h2 className="mb-2 text-lg font-medium">{t("prod.specs")}</h2>
            <dl className="divide-y divide-line">
              {l.specifications.map((s, i) => {
                const [k, ...rest] = s.split(":");
                return rest.length
                  ? <div key={i} className="flex justify-between gap-4 py-2.5 text-[15px]"><dt className="text-muted">{k}</dt><dd className="text-right font-medium">{rest.join(":").trim()}</dd></div>
                  : <div key={i} className="py-2.5 text-[15px]">{s}</div>;
              })}
            </dl>
          </Card>
        )}
        {!!l?.features.length && (
          <Card className="mt-3">
            <h2 className="mb-2 text-lg font-medium">{t("prod.features")}</h2>
            <ul className="space-y-1.5 text-[15px]">{l.features.map((s, i) => <li key={i} className="flex gap-2"><span className="text-clay-600">•</span>{s}</li>)}</ul>
          </Card>
        )}
        <ErrorBox error={error} />
      </div>

      <StickyBar>
        <Button variant="secondary" onClick={chat} disabled={busy} data-testid="chat-offer" full={false} className="flex-1 px-3">
          <MessageCircle className="h-5 w-5" aria-hidden /> {t("prod.chat")}
        </Button>
        <Button onClick={() => navigate(`/buy/${product.id}`)} data-testid="buy-now" full={false} className="flex-1 px-3">
          <ShoppingBag className="h-5 w-5" aria-hidden /> {t("prod.buy")}
        </Button>
      </StickyBar>
    </div>
  );
}
