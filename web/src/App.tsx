import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, Check, Home, Inbox as InboxIcon, Languages, MessageCircle, Plus, Search, Settings as SettingsIcon, Store } from "lucide-react";
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router";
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
import InboxDetail from "./pages/seller/InboxDetail";
import ProductPage from "./pages/seller/ProductPage";
import SellerHome from "./pages/seller/SellerHome";
import Settings from "./pages/Settings";
import { POLL, usePolled } from "./polling";
import { useApp } from "./state";
import { IconButton, initialOf, WakeBanner } from "./ui";

export default function App() {
  const { user } = useApp();
  const home = !user ? "/welcome" : user.role === "seller" ? "/seller" : "/shop";
  return (
    <Routes>
      <Route path="/" element={<Navigate to={home} replace />} />
      <Route path="/welcome" element={<Shell welcome><Onboarding /></Shell>} />
      <Route path="/settings" element={<Need><Shell nav back><Settings /></Shell></Need>} />

      <Route path="/seller" element={<Need role="seller"><Shell nav><SellerHome /></Shell></Need>} />
      <Route path="/seller/add" element={<Need role="seller"><Shell back><AddProduct /></Shell></Need>} />
      <Route path="/seller/products/:id" element={<Need role="seller"><Shell back><ProductPage /></Shell></Need>} />
      <Route path="/seller/inbox" element={<Need role="seller"><Shell nav><Inbox /></Shell></Need>} />
      <Route path="/seller/inbox/:id" element={<Need role="seller"><Shell back><InboxDetail /></Shell></Need>} />

      <Route path="/chats" element={<Need><Shell nav><ChatList /></Shell></Need>} />
      <Route path="/chats/:id" element={<Need><Shell back><ChatPage /></Shell></Need>} />

      <Route path="/shop" element={<Need role="buyer"><Shell nav><Browse /></Shell></Need>} />
      <Route path="/shop/:id" element={<Need role="buyer"><Shell bare><ProductDetail /></Shell></Need>} />
      <Route path="/buy/:id" element={<Need role="buyer"><Shell back><Buy /></Shell></Need>} />
      <Route path="/order-done" element={<Need role="buyer"><Shell><OrderDone /></Shell></Need>} />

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

/** Phone-width column. `nav` = floating nav + action button; `back` = back button in the
 *  header; `bare` = no header (the page draws its own buttons over a hero image). */
function Shell({ children, nav = false, back = false, bare = false, welcome = false }:
  { children: ReactNode; nav?: boolean; back?: boolean; bare?: boolean; welcome?: boolean }) {
  return (
    <div className="relative mx-auto flex min-h-dvh max-w-[480px] flex-col">
      {!bare && <Header back={back} welcome={welcome} />}
      <WakeBanner />
      {/* Room for the nav pill / action bar + safe area + 24 px (see --bottom-clear). */}
      <main className={`flex-1 pb-[var(--bottom-clear)] ${bare ? "" : "px-4 pt-2"}`}>{children}</main>
      {nav && <BottomNav />}
    </div>
  );
}

function Header({ back, welcome }: { back: boolean; welcome: boolean }) {
  const { user, t } = useApp();
  const navigate = useNavigate();
  const scrolled = useScrolled();
  return (
    // Transparent at the top of the page; frosted glass once content scrolls underneath.
    <header data-testid="app-header" data-scrolled={scrolled}
      className={`sticky top-0 z-30 flex items-center justify-between gap-2 px-4 pb-3 pt-[max(0.75rem,env(safe-area-inset-top))] transition-[background-color,box-shadow] duration-200 ${scrolled ? "glass-bar" : "bg-transparent"}`}>
      <div className="flex items-center gap-2">
        {back ? (
          <IconButton label={t("common.back")} onClick={() => navigate(-1)} data-testid="header-back">
            <ArrowLeft className="h-5 w-5" aria-hidden />
          </IconButton>
        ) : welcome || !user ? (
          <img src="/favicon.svg" alt={t("app.name")} className="h-12 w-12 rounded-2xl shadow-soft" />
        ) : (
          <button onClick={() => navigate("/settings")} aria-label={t("header.profile")}
            className="glass flex h-12 w-12 items-center justify-center rounded-full text-lg font-medium text-ink">
            {initialOf(user.name)}
          </button>
        )}
      </div>
      <div className="flex items-center gap-2">
        <LangMenu />
        {user && !welcome && (
          <IconButton label={t("nav.settings")} onClick={() => navigate("/settings")} data-testid="header-settings">
            <SettingsIcon className="h-5 w-5" aria-hidden />
          </IconButton>
        )}
      </div>
    </header>
  );
}

function useScrolled(threshold = 4): boolean {
  const [scrolled, setScrolled] = useState(() => typeof window !== "undefined" && window.scrollY > threshold);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > threshold);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [threshold]);
  return scrolled;
}

function LangMenu() {
  const { lang, setLang, t } = useApp();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  return (
    <div ref={box} className="relative">
      <IconButton label={`${t("lang.label")}: ${LANG_LABELS[lang]}`} aria-haspopup="menu" aria-expanded={open}
        onClick={() => setOpen((o) => !o)} data-testid="lang-switch">
        <Languages className="h-5 w-5" aria-hidden />
      </IconButton>
      {open && (
        <div role="menu" className="glass pop absolute right-0 top-14 z-40 w-44 rounded-3xl p-1.5">
          {(Object.keys(LANG_LABELS) as Lang[]).map((l) => (
            <button key={l} role="menuitemradio" aria-checked={lang === l}
              onClick={() => { setLang(l); setOpen(false); }}
              className="flex min-h-12 w-full items-center justify-between rounded-full px-4 text-left text-base text-ink hover:bg-white/70">
              {LANG_LABELS[l]}
              {lang === l && <Check className="h-4 w-4 text-clay-600" aria-hidden />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function BottomNav() {
  const { user, t } = useApp();
  const navigate = useNavigate();
  // Same shared poller as seller home and the inbox: no extra /pending requests.
  const pendingQ = usePolled(user?.role === "seller" ? POLL.pending(user.id) : null, () => api.pending(user!.id), POLL.list);
  const pending = pendingQ.data?.length ?? 0;

  const seller = user?.role === "seller";
  const items: { to: string; icon: ReactNode; label: Key; badge?: number }[] = seller
    ? [
        { to: "/seller", icon: <Home className="h-5 w-5" aria-hidden />, label: "nav.home" },
        { to: "/seller/inbox", icon: <InboxIcon className="h-5 w-5" aria-hidden />, label: "nav.inbox", badge: pending },
        { to: "/chats", icon: <MessageCircle className="h-5 w-5" aria-hidden />, label: "nav.chats" },
      ]
    : [
        { to: "/shop", icon: <Store className="h-5 w-5" aria-hidden />, label: "nav.shop" },
        { to: "/chats", icon: <MessageCircle className="h-5 w-5" aria-hidden />, label: "nav.chats" },
      ];

  return (
    <div className="fixed inset-x-0 bottom-0 z-30 mx-auto flex max-w-[480px] items-center gap-3 px-4 pb-[var(--bar-offset)]" data-testid="bottom-nav">
      <nav aria-label="Main" className="glass flex flex-1 items-center gap-1 rounded-full p-1.5">
        {items.map((it) => (
          <NavLink key={it.to} to={it.to} end={it.to === "/seller" || it.to === "/shop"} data-testid={`nav-${it.label}`}
            className={({ isActive }) =>
              `relative flex min-h-12 flex-1 items-center justify-center gap-1.5 rounded-full px-2 text-[14px] font-medium transition ${isActive ? "bg-ink text-white" : "text-ink hover:bg-white/60"}`}>
            {it.icon}
            <span className="truncate">{t(it.label)}</span>
            {!!it.badge && (
              <span className="absolute -top-1 right-1 min-w-5 rounded-full bg-clay-600 px-1.5 text-center text-[12px] font-semibold leading-5 text-white ring-2 ring-white">
                {it.badge}
              </span>
            )}
          </NavLink>
        ))}
      </nav>
      {seller ? (
        <button aria-label={t("home.add")} onClick={() => navigate("/seller/add")} data-testid="fab-add"
          className="flex h-16 w-16 shrink-0 items-center justify-center rounded-full bg-ink text-white shadow-float transition active:scale-95">
          <Plus className="h-7 w-7" aria-hidden />
        </button>
      ) : (
        <button aria-label={t("shop.search")} onClick={() => navigate("/shop", { state: { focusSearch: Date.now() } })} data-testid="fab-search"
          className="flex h-16 w-16 shrink-0 items-center justify-center rounded-full bg-ink text-white shadow-float transition active:scale-95">
          <Search className="h-6 w-6" aria-hidden />
        </button>
      )}
    </div>
  );
}
