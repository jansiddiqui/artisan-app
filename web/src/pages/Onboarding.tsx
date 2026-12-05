import { useState } from "react";
import { ArrowRight, Palette, ShoppingBag } from "lucide-react";
import { useNavigate } from "react-router";
import { api, type Lang, type Role } from "../api";
import { LANG_LABELS } from "../i18n";
import { useApp } from "../state";
import { Button, Chip, ErrorBox, Field, Heading, inputCls } from "../ui";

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
    <div className="rise space-y-7 pt-4">
      <Heading title={`${t("onb.hello")} 🙏`} sub={t("onb.welcome")} className="text-[34px]" />
      <p className="-mt-3 text-base text-muted">{t("app.tagline")}</p>

      <section aria-labelledby="onb-lang">
        <p id="onb-lang" className="mb-2.5 text-[15px] font-medium">{t("onb.lang")}</p>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
            <Chip key={l} active={lang === l} onClick={() => setLang(l)} data-testid={`onb-lang-${l}`} className="px-5 text-base">
              {LANG_LABELS[l]}
            </Chip>
          ))}
        </div>
      </section>

      <Field label={t("onb.name")}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)}
          placeholder={t("onb.name_ph")} data-testid="onb-name" autoComplete="name" />
      </Field>

      <section aria-labelledby="onb-role">
        <p id="onb-role" className="mb-2.5 text-[15px] font-medium">{t("onb.role")}</p>
        <div className="grid grid-cols-2 gap-3">
          <RoleCard icon={<Palette className="h-9 w-9" aria-hidden />} tint="from-clay-100 to-amber-50"
            title={t("onb.seller")} hint={t("onb.seller_hint")}
            selected={role === "seller"} onClick={() => setRole("seller")} testId="onb-role-seller" />
          <RoleCard icon={<ShoppingBag className="h-9 w-9" aria-hidden />} tint="from-stone-200 to-stone-50"
            title={t("onb.buyer")} hint={t("onb.buyer_hint")}
            selected={role === "buyer"} onClick={() => setRole("buyer")} testId="onb-role-buyer" />
        </div>
      </section>

      {problem && <p role="alert" className="text-[15px] font-medium text-bad-700">{problem}</p>}
      <ErrorBox error={error} />
      <Button onClick={start} disabled={busy} data-testid="onb-start" className="text-lg">
        {t("onb.start")} <ArrowRight className="h-5 w-5" aria-hidden />
      </Button>
    </div>
  );
}

function RoleCard({ icon, tint, title, hint, selected, onClick, testId }: {
  icon: React.ReactNode; tint: string; title: string; hint: string;
  selected: boolean; onClick: () => void; testId: string;
}) {
  return (
    <button onClick={onClick} data-testid={testId} aria-pressed={selected}
      className={`flex flex-col items-start gap-3 rounded-card bg-white p-3 text-left shadow-soft transition active:scale-[0.98] ${selected ? "ring-2 ring-ink" : "ring-1 ring-black/[0.04]"}`}>
      <span className={`flex aspect-[4/3] w-full items-center justify-center rounded-[18px] bg-gradient-to-br ${tint} text-ink`}>
        {icon}
      </span>
      <span className="px-1 pb-1">
        <span className="block text-base font-medium leading-snug text-ink">{title}</span>
        <span className="mt-0.5 block text-sm text-muted">{hint}</span>
      </span>
    </button>
  );
}
