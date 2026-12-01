import { useState, type ReactNode } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router";
import { api, type Lang, type Role } from "./api";
import { LANG_LABELS, type Key } from "./i18n";
import Browse from "./pages/buyer/Browse";
import Buy from "./pages/buyer/Buy";
import OrderDone from "./pages/buyer/OrderDone";
import ProductDetail from "./pages/buyer/ProductDetail";
import ChatList from "./pages/ChatList";
import ChatPage from "./pages/ChatPage";
import Onboarding from "./pages/Onboarding";
import AddProduct from "./pages/seller/AddProduct";
import Inbox from "./pages/seller/Inbox";
import ProductPage from "./pages/seller/ProductPage";
import SellerHome from "./pages/seller/SellerHome";
import Settings from "./pages/Settings";
import { useApp } from "./state";
import { usePolling, WakeBanner } from "./ui";

export default function App() {
  const { user } = useApp();
  const home = !user ? "/welcome" : user.role === "seller" ? "/seller" : "/shop";
  return (
    <Routes>
      <Route path="/" element={<Navigate to={home} replace />} />
      <Route path="/welcome" element={<Shell><Onboarding /></Shell>} />
      <Route path="/settings" element={<Need><Shell nav><Settings /></Shell></Need>} />

      <Route path="/seller" element={<Need role="seller"><Shell nav><SellerHome /></Shell></Need>} />
      <Route path="/seller/add" element={<Need role="seller"><Shell nav><AddProduct /></Shell></Need>} />
      <Route path="/seller/products/:id" element={<Need role="seller"><Shell nav><ProductPage /></Shell></Need>} />
      <Route path="/seller/inbox" element={<Need role="seller"><Shell nav><Inbox /></Shell></Need>} />

      <Route path="/chats" element={<Need><Shell nav><ChatList /></Shell></Need>} />
      <Route path="/chats/:id" element={<Need><Shell nav><ChatPage /></Shell></Need>} />

      <Route path="/shop" element={<Need role="buyer"><Shell nav><Browse /></Shell></Need>} />
      <Route path="/shop/:id" element={<Need role="buyer"><Shell nav><ProductDetail /></Shell></Need>} />
      <Route path="/buy/:id" element={<Need role="buyer"><Shell nav><Buy /></Shell></Need>} />
      <Route path="/order-done" element={<Need role="buyer"><Shell nav><OrderDone /></Shell></Need>} />

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

/** Redirects to onboarding (no user) or to the user's home (wrong role). */
function Need({ role, children }: { role?: Role; children: ReactNode }) {
  const { user } = useApp();
  if (!user) return <Navigate to="/welcome" replace />;
  if (role && user.role !== role) return <Navigate to={user.role === "seller" ? "/seller" : "/shop"} replace />;
  return <>{children}</>;
}

function Shell({ children, nav = false }: { children: ReactNode; nav?: boolean }) {
  const { t } = useApp();
  return (
    <div className="mx-auto flex min-h-dvh max-w-[480px] flex-col bg-cream shadow-[0_0_40px_rgba(0,0,0,0.06)]">
      <header className="sticky top-0 z-10 flex items-center justify-between bg-clay-600 px-4 py-3 text-white">
        <div className="flex items-center gap-2">
          <img src="/favicon.svg" alt="" className="h-8 w-8 rounded-lg ring-2 ring-white/40" />
          <span className="text-lg font-bold">{t("app.name")}</span>
        </div>
        <LangSwitch />
      </header>
      <WakeBanner />
      <main className={`flex-1 px-4 pt-4 ${nav ? "pb-28" : "pb-8"}`}>{children}</main>
      {nav && <BottomNav />}
    </div>
  );
}

function LangSwitch() {
  const { lang, setLang, t } = useApp();
  return (
    <select aria-label={t("lang.label")} value={lang} data-testid="lang-switch"
      onChange={(e) => setLang(e.target.value as Lang)}
      className="rounded-lg bg-white/15 px-2 py-2 text-base font-semibold text-white outline-none">
      {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
        <option key={l} value={l} className="text-stone-900">{LANG_LABELS[l]}</option>
      ))}
    </select>
  );
}

function BottomNav() {
  const { user, t } = useApp();
  const [pending, setPending] = useState(0);
  usePolling(async () => {
    if (user?.role !== "seller") return;
    try { setPending((await api.pending(user.id)).length); } catch { /* badge is best-effort */ }
  }, 5000, [user?.id]);

  const items: { to: string; icon: string; label: Key; badge?: number }[] =
    user?.role === "seller"
      ? [
          { to: "/seller", icon: "🏠", label: "nav.home" },
          { to: "/seller/inbox", icon: "📥", label: "nav.inbox", badge: pending },
          { to: "/chats", icon: "💬", label: "nav.chats" },
          { to: "/settings", icon: "⚙️", label: "nav.settings" },
        ]
      : [
          { to: "/shop", icon: "🛍️", label: "nav.shop" },
          { to: "/chats", icon: "💬", label: "nav.chats" },
          { to: "/settings", icon: "⚙️", label: "nav.settings" },
        ];

  return (
    <nav className="fixed bottom-0 left-1/2 z-10 flex w-full max-w-[480px] -translate-x-1/2 border-t border-stone-200 bg-white pb-[env(safe-area-inset-bottom)]">
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.to === "/seller" || it.to === "/shop"} data-testid={`nav-${it.label}`}
          className={({ isActive }) =>
            `relative flex min-h-16 flex-1 flex-col items-center justify-center text-sm font-semibold ${isActive ? "text-clay-700" : "text-stone-500"}`}>
          <span className="text-2xl leading-none">{it.icon}</span>
          <span>{t(it.label)}</span>
          {!!it.badge && (
            <span className="absolute right-[22%] top-1.5 min-w-6 rounded-full bg-red-600 px-1.5 text-center text-sm text-white">
              {it.badge}
            </span>
          )}
        </NavLink>
      ))}
    </nav>
  );
}
