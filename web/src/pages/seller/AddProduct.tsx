import { useEffect, useRef, useState } from "react";
import { Camera, Images, Sparkles } from "lucide-react";
import { useNavigate } from "react-router";
import { api, prepareImage } from "../../api";
import { useApp } from "../../state";
import { AiProgress, Button, ErrorBox, Heading, StepIndicator, StickyBar } from "../../ui";

/** Step 1: take/choose a photo, then analyse it. Continues on the product page. */
export default function AddProduct() {
  const { t, user } = useApp();
  const navigate = useNavigate();
  const camera = useRef<HTMLInputElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    if (!file) return setPreview(null);
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  async function analyse() {
    if (!file || !user) return;
    setProblem("");
    let upload: File;
    try {
      upload = await prepareImage(file);  // shrinks big phone photos, max 8 MB
    } catch (e) {
      return setProblem(t(e instanceof Error && e.message === "too_big" ? "add.too_big" : "add.bad_type"));
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.analyze(upload, user.id);
      navigate(`/seller/products/${res.product_id}`, { replace: true });
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  if (busy) {
    return (
      <div>
        <StepIndicator current={2} />
        <AiProgress image={preview} steps={[t("load.photo1"), t("load.photo2"), t("load.photo3")]} />
      </div>
    );
  }

  const pick = (e: React.ChangeEvent<HTMLInputElement>) => { setProblem(""); setFile(e.target.files?.[0] ?? null); };

  return (
    <div className="rise">
      <StepIndicator current={1} />
      <Heading title={t("add.title")} sub={t("add.sub")} />

      {/* Camera on phones; the second input opens the gallery / file picker. */}
      <input ref={camera} type="file" accept="image/*" capture="environment" className="hidden" onChange={pick} />
      <input ref={gallery} type="file" accept="image/*" className="hidden" onChange={pick} data-testid="photo-input" />

      <div className="mt-6">
        {preview ? (
          <img src={preview} alt="" data-testid="photo-preview"
            className="aspect-square w-full rounded-card object-cover shadow-soft" />
        ) : (
          <button onClick={() => camera.current?.click()}
            className="flex aspect-square w-full flex-col items-center justify-center gap-4 rounded-card border-2 border-dashed border-clay-200 bg-white/70 text-ink transition hover:bg-white">
            <span className="flex h-20 w-20 items-center justify-center rounded-full bg-clay-50 text-clay-600">
              <Camera className="h-9 w-9" aria-hidden />
            </span>
            <span className="text-lg font-medium">{t("add.camera")}</span>
            <span className="max-w-[16rem] text-center text-[15px] text-muted">{t("add.photo_hint")}</span>
          </button>
        )}
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3">
        <Button variant="secondary" onClick={() => camera.current?.click()}>
          <Camera className="h-5 w-5" aria-hidden /> {preview ? t("add.change") : t("add.camera")}
        </Button>
        <Button variant="secondary" onClick={() => gallery.current?.click()}>
          <Images className="h-5 w-5" aria-hidden /> {t("add.gallery")}
        </Button>
      </div>

      {problem && <p role="alert" className="mt-4 font-medium text-bad-700">{problem}</p>}
      <ErrorBox error={error} onRetry={file ? analyse : undefined} />

      <StickyBar>
        <Button onClick={analyse} disabled={!file} data-testid="analyze">
          <Sparkles className="h-5 w-5" aria-hidden /> {t("add.analyze")}
        </Button>
      </StickyBar>
    </div>
  );
}
