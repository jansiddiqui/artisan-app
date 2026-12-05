import { Check, LogOut, UserPlus } from "lucide-react";
import { useNavigate } from "react-router";
import type { Lang } from "../api";
import { LANG_LABELS } from "../i18n";
import { useApp } from "../state";
import { Button, Card, Chip, Heading, initialOf, SectionTitle, StatusChip } from "../ui";

export default function Settings() {
  const { t, user, users, lang, setLang, switchUser, signOut } = useApp();
  const navigate = useNavigate();
  const roleLabel = (r: string) => (r === "seller" ? t("set.role_seller") : t("set.role_buyer"));

  return (
    <div className="rise">
      <Heading title={t("set.title")} sub={t("set.sub")} />

      <Card className="mt-6 flex items-center gap-4">
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-ink text-xl font-medium text-white">
          {initialOf(user?.name)}
        </span>
        <div className="min-w-0">
          <p className="text-sm text-muted">{t("set.you")}</p>
          <p className="truncate text-xl font-medium" data-testid="current-user">{user?.name}</p>
          {user && <StatusChip tone="clay" className="mt-1">{roleLabel(user.role)}</StatusChip>}
        </div>
      </Card>

      <SectionTitle>{t("lang.label")}</SectionTitle>
      <div className="flex flex-wrap gap-2">
        {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
          <Chip key={l} active={lang === l} onClick={() => setLang(l)} className="px-5 text-base">{LANG_LABELS[l]}</Chip>
        ))}
      </div>

      <SectionTitle>{t("set.switch")}</SectionTitle>
      <p className="-mt-1.5 mb-3 text-[15px] text-muted">{t("set.switch_hint")}</p>
      <div className="overflow-hidden rounded-card bg-white shadow-soft">
        {users.map((u, i) => (
          <button key={u.id} data-testid={`switch-${u.name}`}
            onClick={() => { switchUser(u.id); navigate(u.role === "seller" ? "/seller" : "/shop"); }}
            className={`flex min-h-16 w-full items-center gap-3 px-4 text-left transition hover:bg-stone-50 ${i ? "border-t border-line" : ""}`}>
            <span className="flex h-10 w-10 items-center justify-center rounded-full bg-stone-100 font-medium">{initialOf(u.name)}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-base font-medium">{u.name}</span>
              <span className="block text-sm text-muted">{roleLabel(u.role)}</span>
            </span>
            {u.id === user?.id && <Check className="h-5 w-5 text-clay-600" aria-label={t("set.current")} />}
          </button>
        ))}
      </div>

      <div className="mt-6 space-y-3">
        <Button variant="secondary" onClick={() => navigate("/welcome")} data-testid="add-user">
          <UserPlus className="h-5 w-5" aria-hidden /> {t("set.add_user")}
        </Button>
        <Button variant="danger" onClick={() => { signOut(); navigate("/"); }}>
          <LogOut className="h-5 w-5" aria-hidden /> {t("set.sign_out")}
        </Button>
      </div>
    </div>
  );
}
