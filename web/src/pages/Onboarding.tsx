import { useState } from "react";
import { useNavigate } from "react-router";
import { api, type Lang, type Role } from "../api";
import { LANG_LABELS } from "../i18n";
import { useApp } from "../state";
import { Button, ErrorBox, Field, inputCls } from "../ui";

export default function Onboarding() {
  const { t, lang, setLang, signIn } = useApp();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState("");

  async function start() {
    if (!name.trim()) return setProblem(t("onb.need_name"));
    if (!role) return setProblem(t("onb.need_role"));
    setProblem("");
    setBusy(true);
    setError(null);
    try {
      const user = await api.createUser({ name: name.trim(), role, preferred_lang: lang });
      signIn(user);
      navigate(role === "seller" ? "/seller" : "/shop", { replace: true });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">{t("onb.title")}</h1>
        <p className="mt-1 text-lg text-stone-600">{t("onb.subtitle")}</p>
      </div>

      <div>
        <p className="mb-2 text-base font-semibold">{t("onb.lang")}</p>
        <div className="grid grid-cols-3 gap-2">
          {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
            <button key={l} onClick={() => setLang(l)} data-testid={`onb-lang-${l}`}
              className={`min-h-12 rounded-xl border-2 text-lg font-semibold ${lang === l ? "border-clay-600 bg-clay-50 text-clay-800" : "border-stone-200 bg-white"}`}>
              {LANG_LABELS[l]}
            </button>
          ))}
        </div>
      </div>

      <Field label={t("onb.name")}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)}
          placeholder={t("onb.name_ph")} data-testid="onb-name" autoComplete="name" />
      </Field>

      <div>
        <p className="mb-2 text-base font-semibold">{t("onb.role")}</p>
        <div className="grid grid-cols-2 gap-3">
          <RoleCard icon="🧑‍🎨" title={t("onb.seller")} hint={t("onb.seller_hint")}
            selected={role === "seller"} onClick={() => setRole("seller")} testId="onb-role-seller" />
          <RoleCard icon="🛍️" title={t("onb.buyer")} hint={t("onb.buyer_hint")}
            selected={role === "buyer"} onClick={() => setRole("buyer")} testId="onb-role-buyer" />
        </div>
      </div>

      {problem && <p role="alert" className="text-base font-semibold text-red-700">{problem}</p>}
      <ErrorBox error={error} />
      <Button onClick={start} disabled={busy} data-testid="onb-start">{t("onb.start")}</Button>
    </div>
  );
}

function RoleCard({ icon, title, hint, selected, onClick, testId }:
  { icon: string; title: string; hint: string; selected: boolean; onClick: () => void; testId: string }) {
  return (
    <button onClick={onClick} data-testid={testId} aria-pressed={selected}
      className={`flex flex-col items-center gap-2 rounded-2xl border-4 bg-white p-4 text-center ${selected ? "border-clay-600" : "border-transparent ring-1 ring-stone-200"}`}>
      <span className="text-6xl" aria-hidden>{icon}</span>
      <span className="text-lg font-bold leading-tight">{title}</span>
      <span className="text-sm text-stone-500">{hint}</span>
    </button>
  );
}
