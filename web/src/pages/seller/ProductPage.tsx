import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router";
import { api, rupees, type ArtisanFacts, type Attribute, type Listing, type Product } from "../../api";
import type { Key } from "../../i18n";
import { useApp } from "../../state";
import { Badge, Button, Card, ErrorBox, Field, inputCls, LoadingSteps, PageTitle, Spinner, Thumb } from "../../ui";

/** A seller's product: "what the AI saw" -> questions + pricing -> generate -> review/edit/publish. */
export default function ProductPage() {
  const { id } = useParams();
  const { t, user } = useApp();
  const [product, setProduct] = useState<Product | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [stage, setStage] = useState<"saw" | "details" | "generating">("saw");

  const load = useCallback(async () => {
    try {
      setProduct(await api.sellerProduct(user!.id, id!));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [user, id]);
  useEffect(() => { void load(); }, [load]);

  async function generate(facts: ArtisanFacts) {
    setStage("generating");
    setError(null);
    try {
      await api.generate(id!, facts);
      await load();
    } catch (e) {
      setError(e);
      setStage("details");
    }
  }

  if (!product) return error ? <ErrorBox error={error} onRetry={load} /> : <Spinner />;
  const attrs = product.attributes?.attributes ?? [];

  if (product.listing?.en) return <Review product={product} onChange={setProduct} />;
  if (stage === "generating") return <LoadingSteps steps={[t("load.gen1"), t("load.gen2"), t("load.gen3")]} />;

  return (
    <div className="space-y-4">
      <PageTitle back>{stage === "saw" ? t("saw.title") : t("facts.title")}</PageTitle>
      {stage === "saw" ? (
        <>
          <Thumb src={product.image_url} className="aspect-square w-full" />
          <AttributesView attributes={attrs} />
          <Button onClick={() => setStage("details")} data-testid="saw-continue">{t("common.continue")}</Button>
        </>
      ) : (
        <>
          <ErrorBox error={error} />
          <DetailsForm questions={product.attributes?.questions_for_artisan ?? []} onSubmit={generate} />
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------ what the AI saw

const ATTR_LABELS: Record<string, Record<"en" | "hi" | "pa", string>> = {
  category: { en: "Category", hi: "श्रेणी", pa: "ਸ਼੍ਰੇਣੀ" },
  product_type: { en: "Product type", hi: "उत्पाद का प्रकार", pa: "ਉਤਪਾਦ ਦੀ ਕਿਸਮ" },
  colors: { en: "Colours", hi: "रंग", pa: "ਰੰਗ" },
  shape: { en: "Shape", hi: "आकार", pa: "ਆਕਾਰ" },
  pattern: { en: "Pattern", hi: "डिज़ाइन", pa: "ਡਿਜ਼ਾਈਨ" },
  visible_materials: { en: "Material", hi: "सामग्री", pa: "ਸਮੱਗਰੀ" },
  design_features: { en: "Design details", hi: "बनावट की खूबियाँ", pa: "ਬਣਤਰ ਦੀਆਂ ਖੂਬੀਆਂ" },
  possible_uses: { en: "Possible uses", hi: "संभावित उपयोग", pa: "ਸੰਭਾਵੀ ਵਰਤੋਂ" },
};

function AttributesView({ attributes }: { attributes: Attribute[] }) {
  const { t, lang } = useApp();
  const tone = { visible: "green", inferred: "yellow", unknown: "grey" } as const;
  const label: Record<string, Key> = { visible: "saw.visible", inferred: "saw.inferred", unknown: "saw.unknown" };
  return (
    <Card>
      <p className="mb-3 text-base text-stone-600">{t("saw.intro")}</p>
      <ul className="divide-y divide-stone-100" data-testid="attributes">
        {attributes.map((a) => (
          <li key={a.name} className="flex items-start justify-between gap-3 py-2.5">
            <div className="min-w-0">
              <p className="text-sm text-stone-500">{ATTR_LABELS[a.name]?.[lang] ?? a.name.replace(/_/g, " ")}</p>
              <p className={`text-lg ${a.provenance === "unknown" ? "text-stone-400" : "font-semibold"}`}>{a.value}</p>
            </div>
            <Badge tone={tone[a.provenance]}>{t(label[a.provenance])}</Badge>
          </li>
        ))}
      </ul>
    </Card>
  );
}

// ------------------------------------------------------------ questions + pricing

/** Map a question to a short fact key the listing generator understands. */
function factKey(question: string, i: number): string {
  const q = question.toLowerCase();
  for (const [key, words] of Object.entries({
    material: ["material", "made of"], size: ["size", "dimension", "height", "tall", "weight"],
    technique: ["technique", "how did you make", "how was it made", "process"],
    region: ["region", "town", "origin", "where"], care: ["care", "clean", "wash"],
  })) if (words.some((w) => q.includes(w))) return key;
  return `answer_${i + 1}: ${question}`;
}

interface Tier { min_qty: string; discount_pct: string }

function DetailsForm({ questions, onSubmit }: { questions: string[]; onSubmit: (f: ArtisanFacts) => void }) {
  const { t } = useApp();
  const [answers, setAnswers] = useState<string[]>(() => questions.map(() => ""));
  const [price, setPrice] = useState("");
  const [floor, setFloor] = useState("");
  const [discount, setDiscount] = useState("0");
  const [tiers, setTiers] = useState<Tier[]>([]);
  const [custom, setCustom] = useState(false);
  const [delivery, setDelivery] = useState("");
  const [problem, setProblem] = useState("");

  function submit() {
    const lp = Number(price), fp = floor === "" ? lp : Number(floor), md = Number(discount || 0);
    if (!(lp > 0)) return setProblem(t("facts.err_price"));
    if (!(fp >= 0) || fp > lp) return setProblem(t("facts.err_floor"));
    if (!(md >= 0 && md <= 100)) return setProblem(t("facts.err_pct"));
    const bulk = tiers.map((r) => ({ min_qty: Number(r.min_qty), discount_pct: Number(r.discount_pct) }));
    if (bulk.some((b) => !(Number.isInteger(b.min_qty) && b.min_qty >= 1 && b.discount_pct >= 0 && b.discount_pct <= 100)))
      return setProblem(t("facts.err_tier"));
    setProblem("");
    const facts: Record<string, string> = {};
    questions.forEach((q, i) => { if (answers[i]?.trim()) facts[factKey(q, i)] = answers[i].trim(); });
    onSubmit({
      artisan_facts: facts, list_price: lp, floor_price: fp, max_discount_pct: md, bulk_tiers: bulk,
      allow_customization: custom, delivery_days: delivery.trim() || null,
    });
  }

  const num = { inputMode: "decimal" as const, type: "number", min: 0 };
  return (
    <div className="space-y-5">
      {questions.length > 0 && (
        <Card className="space-y-4">
          <p className="text-stone-600">{t("facts.intro")}</p>
          {questions.map((q, i) => (
            <Field key={i} label={q} hint={t("common.optional")}>
              <input className={inputCls} value={answers[i]} data-testid={`answer-${i}`}
                onChange={(e) => setAnswers(answers.map((a, j) => (j === i ? e.target.value : a)))} />
            </Field>
          ))}
        </Card>
      )}

      <Card className="space-y-4">
        <h2 className="text-xl font-bold">{t("facts.pricing")}</h2>
        <Field label={t("facts.price")}>
          <input className={inputCls} {...num} value={price} onChange={(e) => setPrice(e.target.value)} data-testid="price" />
        </Field>
        <Field label={t("facts.floor")} hint={`🔒 ${t("facts.floor_hint")}`}>
          <input className={inputCls} {...num} value={floor} onChange={(e) => setFloor(e.target.value)} data-testid="floor" />
        </Field>
        <Field label={t("facts.discount")}>
          <input className={inputCls} {...num} max={100} value={discount} onChange={(e) => setDiscount(e.target.value)} data-testid="discount" />
        </Field>

        <div>
          <p className="mb-2 font-semibold">{t("facts.bulk")}</p>
          {tiers.map((row, i) => (
            <div key={i} className="mb-2 flex items-end gap-2">
              <Field label={t("facts.bulk_min")}>
                <input className={inputCls} {...num} min={1} value={row.min_qty} data-testid={`tier-min-${i}`}
                  onChange={(e) => setTiers(tiers.map((r, j) => (j === i ? { ...r, min_qty: e.target.value } : r)))} />
              </Field>
              <Field label={t("facts.bulk_pct")}>
                <input className={inputCls} {...num} max={100} value={row.discount_pct} data-testid={`tier-pct-${i}`}
                  onChange={(e) => setTiers(tiers.map((r, j) => (j === i ? { ...r, discount_pct: e.target.value } : r)))} />
              </Field>
              <button aria-label="remove" onClick={() => setTiers(tiers.filter((_, j) => j !== i))}
                className="mb-1 h-12 w-12 shrink-0 rounded-xl text-2xl text-red-700 active:bg-red-50">✕</button>
            </div>
          ))}
          <Button variant="ghost" onClick={() => setTiers([...tiers, { min_qty: "10", discount_pct: "10" }])} data-testid="add-tier">
            ＋ {t("facts.bulk_add")}
          </Button>
        </div>

        <label className="flex min-h-12 items-center gap-3 text-lg">
          <input type="checkbox" checked={custom} onChange={(e) => setCustom(e.target.checked)} className="h-6 w-6 accent-clay-600" />
          {t("facts.custom")}
        </label>
        <Field label={t("facts.delivery")}>
          <input className={inputCls} value={delivery} placeholder={t("facts.delivery_ph")}
            onChange={(e) => setDelivery(e.target.value)} data-testid="delivery" />
        </Field>
      </Card>

      {problem && <p role="alert" className="font-semibold text-red-700">{problem}</p>}
      <Button onClick={submit} data-testid="generate">{t("facts.generate")}</Button>
    </div>
  );
}

// ------------------------------------------------------------ review + edit

interface EditState { title: string; description: string; specs: string; features: string; tags: string }
const toEdit = (l: Listing): EditState => ({
  title: l.title, description: l.description, specs: l.specifications.join("\n"),
  features: l.features.join("\n"), tags: l.tags.join("\n"),
});
const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function Review({ product, onChange }: { product: Product; onChange: (p: Product) => void }) {
  const { t, lang: uiLang } = useApp();
  const langs = (["en", "hi", "pa"] as const).filter((l) => product.listing?.[l]);
  const [tab, setTab] = useState<string>(langs.includes(uiLang) ? uiLang : "en");
  const [edits, setEdits] = useState<Record<string, EditState>>(() =>
    Object.fromEntries(langs.map((l) => [l, toEdit(product.listing![l])])));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);

  const v = product.verification;
  const ok = v?.checks.filter((c) => c.supported).length ?? 0;
  const e = edits[tab];
  const set = (field: keyof EditState) => (ev: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    setEdits({ ...edits, [tab]: { ...e, [field]: ev.target.value } });
    setDirty(true);
    setNote("");
  };

  async function saveEdits(): Promise<Product> {
    const listing = Object.fromEntries(langs.map((l) => [l, {
      ...product.listing![l], title: edits[l].title, description: edits[l].description,
      specifications: lines(edits[l].specs), features: lines(edits[l].features), tags: lines(edits[l].tags),
    }]));
    const saved = await api.updateProduct(product.id, { listing });
    setDirty(false);
    return saved;
  }

  async function run(action: "save" | "publish") {
    setBusy(true);
    setError(null);
    try {
      let p = dirty ? await saveEdits() : product;
      if (action === "publish") p = await api.publish(product.id);
      onChange(p);
      setNote(action === "publish" ? t("rev.published") : t("rev.saved"));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <PageTitle back>{t("rev.title")}</PageTitle>
      <div className="flex items-center gap-3">
        <Thumb src={product.image_url} className="h-20 w-20" />
        <div>
          <Badge tone={product.status === "published" ? "green" : "grey"}>
            {product.status === "published" ? t("status.published") : t("status.draft")}
          </Badge>
          <p className="mt-1 text-stone-600">
            {t("rev.price_line", { price: rupees(product.list_price), floor: rupees(product.floor_price) })}
          </p>
        </div>
      </div>

      {v && (
        <div className="rounded-2xl bg-green-50 p-3 text-green-900 ring-1 ring-green-200" data-testid="verified">
          ✅ {t("rev.verified", { ok, all: v.checks.length })}
        </div>
      )}
      {!!v?.removed_sentences.length && (
        <div className="rounded-2xl bg-amber-50 p-3 ring-1 ring-amber-200" data-testid="removed">
          <p className="font-semibold text-amber-900">✂️ {t("rev.removed")}</p>
          <p className="mb-1 text-sm text-amber-800">{t("rev.removed_hint")}</p>
          <ul className="list-disc pl-5 text-amber-900 line-through decoration-amber-500">
            {v.removed_sentences.map((s, i) => <li key={i}>{s}</li>)}
          </ul>
        </div>
      )}

      <div className="flex gap-2" role="tablist">
        {langs.map((l) => (
          <button key={l} role="tab" aria-selected={tab === l} onClick={() => setTab(l)} data-testid={`tab-${l}`}
            className={`min-h-12 flex-1 rounded-xl text-lg font-bold ${tab === l ? "bg-clay-600 text-white" : "bg-white ring-1 ring-stone-200"}`}>
            {l.toUpperCase()}
          </button>
        ))}
      </div>

      <Card className="space-y-4">
        <Field label={t("rev.listing_title")}>
          <input className={inputCls} value={e.title} onChange={set("title")} data-testid="edit-title" />
        </Field>
        <Field label={t("rev.description")}>
          <textarea className={`${inputCls} min-h-36`} value={e.description} onChange={set("description")} />
        </Field>
        <Field label={t("rev.specs")}>
          <textarea className={`${inputCls} min-h-24`} value={e.specs} onChange={set("specs")} />
        </Field>
        <Field label={t("rev.features")}>
          <textarea className={`${inputCls} min-h-20`} value={e.features} onChange={set("features")} />
        </Field>
        <Field label={t("rev.tags")}>
          <textarea className={`${inputCls} min-h-20`} value={e.tags} onChange={set("tags")} />
        </Field>
      </Card>

      {product.attributes?.attributes && (
        <details className="rounded-2xl bg-white p-3 ring-1 ring-stone-200">
          <summary className="min-h-10 cursor-pointer text-lg font-semibold">{t("saw.title")}</summary>
          <AttributesView attributes={product.attributes.attributes} />
        </details>
      )}

      <ErrorBox error={error} />
      {note && <p role="status" className="text-center text-lg font-semibold text-green-700" data-testid="review-note">{note}</p>}
      <div className="grid grid-cols-2 gap-3">
        <Button variant="secondary" disabled={busy || !dirty} onClick={() => run("save")}>{t("common.save")}</Button>
        <Button disabled={busy || product.status === "published" && !dirty} onClick={() => run("publish")} data-testid="publish">
          {t("rev.publish")}
        </Button>
      </div>
    </div>
  );
}
