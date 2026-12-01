import { useNavigate } from "react-router";
import type { Lang } from "../api";
import { LANG_LABELS } from "../i18n";
import { useApp } from "../state";
import { Badge, Button, Card, PageTitle } from "../ui";

export default function Settings() {
  const { t, user, users, lang, setLang, switchUser, signOut } = useApp();
  const navigate = useNavigate();
  const roleLabel = (r: string) => (r === "seller" ? t("set.role_seller") : t("set.role_buyer"));

  return (
    <div className="space-y-5">
      <PageTitle>{t("set.title")}</PageTitle>

      <Card>
        <p className="text-sm text-stone-500">{t("set.you")}</p>
        <p className="text-xl font-bold" data-testid="current-user">{user?.name}</p>
        <Badge tone="clay">{user && roleLabel(user.role)}</Badge>
      </Card>

      <div>
        <p className="mb-2 font-semibold">{t("lang.label")}</p>
        <div className="grid grid-cols-3 gap-2">
          {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
            <button key={l} onClick={() => setLang(l)}
              className={`min-h-12 rounded-xl border-2 text-lg font-semibold ${lang === l ? "border-clay-600 bg-clay-50" : "border-stone-200 bg-white"}`}>
              {LANG_LABELS[l]}
            </button>
          ))}
        </div>
      </div>

      <div>
        <p className="font-semibold">{t("set.switch")}</p>
        <p className="mb-2 text-sm text-stone-500">{t("set.switch_hint")}</p>
        <div className="space-y-2">
          {users.map((u) => (
            <button key={u.id} data-testid={`switch-${u.name}`}
              onClick={() => { switchUser(u.id); navigate(u.role === "seller" ? "/seller" : "/shop"); }}
              className={`flex min-h-14 w-full items-center justify-between rounded-xl border-2 bg-white px-4 text-left ${u.id === user?.id ? "border-clay-600" : "border-stone-200"}`}>
              <span className="text-lg font-semibold">{u.name}</span>
              <span className="flex gap-2">
                <Badge tone="grey">{roleLabel(u.role)}</Badge>
                {u.id === user?.id && <Badge tone="clay">{t("set.current")}</Badge>}
              </span>
            </button>
          ))}
        </div>
      </div>

      <Button variant="secondary" onClick={() => navigate("/welcome")} data-testid="add-user">{t("set.add_user")}</Button>
      <Button variant="danger" onClick={() => { signOut(); navigate("/"); }}>{t("set.sign_out")}</Button>
    </div>
  );
}
