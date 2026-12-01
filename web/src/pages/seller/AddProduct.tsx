import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api, prepareImage } from "../../api";
import { useApp } from "../../state";
import { Button, ErrorBox, LoadingSteps, PageTitle } from "../../ui";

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

  if (busy) return <LoadingSteps steps={[t("load.photo1"), t("load.photo2"), t("load.photo3")]} />;

  const pick = (e: React.ChangeEvent<HTMLInputElement>) => { setProblem(""); setFile(e.target.files?.[0] ?? null); };

  return (
    <div className="space-y-4">
      <PageTitle back>{t("add.title")}</PageTitle>
      <p className="text-lg text-stone-600">{t("add.photo_hint")}</p>

      {/* Camera on phones; the second input opens the gallery / file picker. */}
      <input ref={camera} type="file" accept="image/*" capture="environment" className="hidden" onChange={pick} />
      <input ref={gallery} type="file" accept="image/*" className="hidden" onChange={pick} data-testid="photo-input" />

      {preview ? (
        <img src={preview} alt="" data-testid="photo-preview"
          className="aspect-square w-full rounded-2xl object-cover ring-1 ring-stone-200" />
      ) : (
        <button onClick={() => camera.current?.click()}
          className="flex aspect-square w-full flex-col items-center justify-center gap-3 rounded-2xl border-4 border-dashed border-clay-300 bg-white text-clay-700">
          <span className="text-7xl">📷</span>
          <span className="text-xl font-semibold">{t("add.camera")}</span>
        </button>
      )}

      <div className="grid grid-cols-2 gap-3">
        <Button variant="secondary" onClick={() => camera.current?.click()}>📷 {preview ? t("add.change") : t("add.camera")}</Button>
        <Button variant="secondary" onClick={() => gallery.current?.click()}>🖼️ {t("add.gallery")}</Button>
      </div>

      {problem && <p role="alert" className="font-semibold text-red-700">{problem}</p>}
      <ErrorBox error={error} onRetry={file ? analyse : undefined} />
      <Button onClick={analyse} disabled={!file} data-testid="analyze">{t("add.analyze")}</Button>
    </div>
  );
}
