import { useCallback, useEffect, useState } from "react";
import { ChevronDown, CircleSlash, Eye, Lock, Plus, Scissors, ShieldCheck, Sparkles, Trash2, Wand2 } from "lucide-react";
import { useNavigate, useParams } from "react-router";
import { api, rupees, type ArtisanFacts, type Attribute, type Listing, type Product } from "../../api";
import type { Key } from "../../i18n";
import { useApp } from "../../state";
import {
  AiProgress, Button, Card, ErrorBox, errorText, Field, Heading, inputCls, Segmented, SkeletonList, StatTile,
  StatusChip, StepIndicator, StickyBar, Thumb, useToast, type Tone,
} from "../../ui";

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
      clearDraft(id!);  // only after success: on error the answers stay for the retry
      await load();
    } catch (e) {
      setError(e);
      setStage("details");  // the form comes back with every answer (saved draft)
    }
  }

  if (!product) return error ? <ErrorBox error={error} onRetry={load} /> : <div className="pt-4"><SkeletonList rows={3} /></div>;
  const attrs = product.attributes?.attributes ?? [];

  if (product.listing?.en) return <Review product={product} onChange={setProduct} />;
  if (stage === "generating") {
    return (
      <div>
        <StepIndicator current={4} />
        <AiProgress image={product.image_url} steps={[t("load.gen1"), t("load.gen2"), t("load.gen3")]} />
      </div>
    );
  }

  if (stage === "saw") {
    return (
      <div className="rise">
        <StepIndicator current={2} />
        <Heading title={t("saw.title")} sub={t("saw.sub")} />
        <Thumb src={product.image_url} className="mt-5 aspect-[4/3] w-full rounded-card shadow-soft" />
        <AttributesView attributes={attrs} />
        <StickyBar>
          <Button onClick={() => setStage("details")} data-testid="saw-continue">{t("common.continue")}</Button>
        </StickyBar>
      </div>
    );
  }

  return (
    <div className="rise">
      <StepIndicator current={3} />
      <Heading title={t("facts.title")} sub={t("facts.sub")} />
      <ErrorBox error={error} />
      <DetailsForm productId={product.id} questions={product.attributes?.questions_for_artisan ?? []} onSubmit={generate} />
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

const PROV: Record<Attribute["provenance"], { tone: Tone; label: Key; icon: React.ReactNode }> = {
  visible: { tone: "green", label: "saw.visible", icon: <Eye className="h-3.5 w-3.5" aria-hidden /> },
  inferred: { tone: "amber", label: "saw.inferred", icon: <Sparkles className="h-3.5 w-3.5" aria-hidden /> },
  unknown: { tone: "grey", label: "saw.unknown", icon: <CircleSlash className="h-3.5 w-3.5" aria-hidden /> },
};

const CHIP_TONES: Record<Attribute["provenance"], string> = {
  visible: "bg-ok-50 ring-green-200",
  inferred: "bg-warn-50 ring-warn-200",
  unknown: "bg-stone-100 ring-stone-200",
};

function AttributesView({ attributes }: { attributes: Attribute[] }) {
  const { t, lang } = useApp();
  return (
    <div data-testid="attributes" className="mt-5">
      <div className="flex flex-wrap items-center gap-2" aria-label={t("saw.legend")}>
        {(["visible", "inferred", "unknown"] as const).map((p) => (
          <StatusChip key={p} tone={PROV[p].tone} icon={PROV[p].icon}>{t(PROV[p].label)}</StatusChip>
        ))}
      </div>
      <p className="mt-2.5 text-[15px] text-muted">{t("saw.intro")}</p>
      <ul className="mt-4 flex flex-wrap gap-2">
        {attributes.map((a) => (
          <li key={a.name} className={`rounded-[18px] px-3.5 py-2 ring-1 ${CHIP_TONES[a.provenance]}`}>
            <span className="flex items-center gap-1 text-[12px] font-medium text-muted">
              {PROV[a.provenance].icon}
              {ATTR_LABELS[a.name]?.[lang] ?? a.name.replace(/_/g, " ")}
              <span className="sr-only">({t(PROV[a.provenance].label)})</span>
            </span>
            <span className={`block text-[15px] ${a.provenance === "unknown" ? "text-muted" : "font-medium text-ink"}`}>{a.value}</span>
          </li>
        ))}
      </ul>
    </div>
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

/** In-progress answers + pricing, kept per product in sessionStorage so nothing is lost
 *  when "Create my listing" fails or the page is refreshed. Cleared after success. */
interface Draft { answers: string[]; price: string; floor: string; discount: string; tiers: Tier[]; custom: boolean; delivery: string }
const draftKey = (productId: string) => `kc.form.${productId}`;

function loadDraft(productId: string): Partial<Draft> {
  try { return JSON.parse(sessionStorage.getItem(draftKey(productId)) ?? "{}") as Partial<Draft>; } catch { return {}; }
}
function saveDraft(productId: string, draft: Draft) {
  try { sessionStorage.setItem(draftKey(productId), JSON.stringify(draft)); } catch { /* storage unavailable */ }
}
function clearDraft(productId: string) {
  try { sessionStorage.removeItem(draftKey(productId)); } catch { /* storage unavailable */ }
}

function DetailsForm({ productId, questions, onSubmit }:
  { productId: string; questions: string[]; onSubmit: (f: ArtisanFacts) => void }) {
  const { t } = useApp();
  const [saved] = useState(() => loadDraft(productId));
  const [answers, setAnswers] = useState<string[]>(() =>
    questions.map((_, i) => saved.answers?.[i] ?? ""));
  const [price, setPrice] = useState(saved.price ?? "");
  const [floor, setFloor] = useState(saved.floor ?? "");
  const [discount, setDiscount] = useState(saved.discount ?? "0");
  const [tiers, setTiers] = useState<Tier[]>(saved.tiers ?? []);
  const [custom, setCustom] = useState(saved.custom ?? false);
  const [delivery, setDelivery] = useState(saved.delivery ?? "");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    saveDraft(productId, { answers, price, floor, discount, tiers, custom, delivery });
  }, [productId, answers, price, floor, discount, tiers, custom, delivery]);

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
    <div className="mt-5 space-y-4">
      {questions.length > 0 && (
        <Card className="space-y-4">
          <p className="text-[15px] text-muted">{t("facts.intro")}</p>
          {questions.map((q, i) => (
            <Field key={i} label={q} hint={t("common.optional")}>
              <input className={inputCls} value={answers[i]} data-testid={`answer-${i}`}
                onChange={(e) => setAnswers(answers.map((a, j) => (j === i ? e.target.value : a)))} />
            </Field>
          ))}
        </Card>
      )}

      <Card>
        <h2 className="mb-3 text-lg font-medium">{t("facts.pricing")}</h2>
        <Field label={t("facts.price")}>
          <input className={inputCls} {...num} value={price} onChange={(e) => setPrice(e.target.value)} data-testid="price" />
        </Field>
      </Card>

      <Card className="bg-stone-50 ring-stone-200">
        <div className="mb-3 flex items-center gap-3">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-ink text-white"><Lock className="h-5 w-5" aria-hidden /></span>
          <div className="min-w-0">
            <h2 className="text-lg font-medium leading-snug">{t("facts.floor_title")}</h2>
            <p className="text-sm font-medium text-muted">{t("facts.private")}</p>
          </div>
        </div>
        <Field label={t("facts.floor")} hint={t("facts.floor_hint")}>
          <input className={inputCls} {...num} value={floor} onChange={(e) => setFloor(e.target.value)} data-testid="floor" />
        </Field>
      </Card>

      <Card className="space-y-4">
        <h2 className="text-lg font-medium">{t("facts.discounts")}</h2>
        <Field label={t("facts.discount")}>
          <input className={inputCls} {...num} max={100} value={discount} onChange={(e) => setDiscount(e.target.value)} data-testid="discount" />
        </Field>
        <div>
          <p className="mb-2 text-[15px] font-medium">{t("facts.bulk")}</p>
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
              <button aria-label={t("common.close")} onClick={() => setTiers(tiers.filter((_, j) => j !== i))}
                className="mb-0.5 flex h-12 w-12 shrink-0 items-center justify-center rounded-full text-bad-700 hover:bg-bad-50">
                <Trash2 className="h-5 w-5" aria-hidden />
              </button>
            </div>
          ))}
          <Button variant="secondary" onClick={() => setTiers([...tiers, { min_qty: "10", discount_pct: "10" }])} data-testid="add-tier">
            <Plus className="h-5 w-5" aria-hidden /> {t("facts.bulk_add")}
          </Button>
        </div>
      </Card>

      <Card className="space-y-4">
        <h2 className="text-lg font-medium">{t("facts.delivery_title")}</h2>
        <Field label={t("facts.delivery")}>
          <input className={inputCls} value={delivery} placeholder={t("facts.delivery_ph")}
            onChange={(e) => setDelivery(e.target.value)} data-testid="delivery" />
        </Field>
        <label className="flex min-h-12 cursor-pointer items-center justify-between gap-3 text-base">
          <span>{t("facts.custom")}</span>
          <input type="checkbox" role="switch" checked={custom} onChange={(e) => setCustom(e.target.checked)}
            className="peer sr-only" />
          <span aria-hidden className="relative h-7 w-12 shrink-0 rounded-full bg-stone-300 transition peer-checked:bg-ink peer-focus-visible:outline peer-focus-visible:outline-3 peer-focus-visible:outline-clay-600 after:absolute after:left-1 after:top-1 after:h-5 after:w-5 after:rounded-full after:bg-white after:transition peer-checked:after:translate-x-5" />
        </label>
      </Card>

      {problem && <p role="alert" className="font-medium text-bad-700">{problem}</p>}
      <StickyBar>
        <Button onClick={submit} data-testid="generate">
          <Wand2 className="h-5 w-5" aria-hidden /> {t("facts.generate")}
        </Button>
      </StickyBar>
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
  const toast = useToast();
  const navigate = useNavigate();
  const langs = (["en", "hi", "pa"] as const).filter((l) => product.listing?.[l]);
  const [tab, setTab] = useState<"en" | "hi" | "pa">(langs.includes(uiLang) ? uiLang : "en");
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
      const msg = action === "publish" ? t("rev.published") : t("rev.saved");
      setNote(msg);
      toast(msg);
    } catch (err) {
      setError(err);
      toast(errorText(err, t), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rise">
      {product.status !== "published" && <StepIndicator current={4} />}
      <Heading title={t("rev.title")} sub={t("rev.sub")} />

      <div className="mt-5 flex items-center gap-3">
        <Thumb src={product.image_url} alt={product.listing?.en?.title ?? ""} className="h-20 w-20" />
        <div className="min-w-0">
          <StatusChip tone={product.status === "published" ? "green" : "grey"}>
            {product.status === "published" ? t("status.published") : t("status.draft")}
          </StatusChip>
          <p className="mt-1.5 text-[15px] text-muted">
            {t("rev.price_line", { price: rupees(product.list_price), floor: rupees(product.floor_price) })}
          </p>
        </div>
      </div>

      {v && (
        <div className="mt-4 grid grid-cols-2 gap-2.5">
          <StatTile testId="verified" value={<span className="inline-flex items-center gap-2"><ShieldCheck className="h-6 w-6 text-ok-700" aria-hidden />{ok}/{v.checks.length}</span>}
            label={t("rev.checked")} />
          <StatTile value={v.removed_sentences.length} label={t("rev.removed")} accent={v.removed_sentences.length > 0} />
        </div>
      )}

      {!!v?.removed_sentences.length && (
        <details data-testid="removed" className="group mt-3 rounded-card bg-warn-50 p-4 ring-1 ring-warn-200">
          <summary className="flex min-h-10 cursor-pointer list-none items-center justify-between gap-2 font-medium text-warn-800">
            <span className="flex items-center gap-2"><Scissors className="h-5 w-5" aria-hidden />{t("rev.removed")}</span>
            <ChevronDown className="h-5 w-5 transition group-open:rotate-180" aria-hidden />
          </summary>
          <p className="mt-1 text-sm text-warn-800">{t("rev.removed_hint")}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[15px] text-warn-800 line-through decoration-warn-800/50">
            {v.removed_sentences.map((s, i) => <li key={i}>{s}</li>)}
          </ul>
        </details>
      )}

      <div className="mt-5">
        <Segmented value={tab} onChange={setTab} testIdPrefix="tab-"
          options={langs.map((l) => ({ value: l, label: l.toUpperCase() }))} />
      </div>

      <Card className="mt-3 space-y-4">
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
        <details className="group mt-3 rounded-card bg-white p-4 shadow-soft" data-testid="saw-details">
          <summary className="flex min-h-10 cursor-pointer list-none items-center justify-between text-base font-medium">
            {t("saw.title")}
            <ChevronDown className="h-5 w-5 transition group-open:rotate-180" aria-hidden />
          </summary>
          <AttributesView attributes={product.attributes.attributes} />
        </details>
      )}

      <ErrorBox error={error} />
      {note && (
        <p className="mt-4 text-center text-[15px] font-medium text-ok-700" data-testid="review-note">
          {note}
          {product.status === "published" && (
            <button onClick={() => navigate("/seller")} className="ml-2 underline underline-offset-4">{t("nav.home")}</button>
          )}
        </p>
      )}

      <StickyBar>
        <Button variant="secondary" disabled={busy || !dirty} onClick={() => run("save")}>{t("common.save")}</Button>
        <Button disabled={busy || (product.status === "published" && !dirty)} onClick={() => run("publish")} data-testid="publish">
          {t("rev.publish")}
        </Button>
      </StickyBar>
    </div>
  );
}
