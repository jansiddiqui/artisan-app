// App-wide state: current user, saved users (for "switch user" in demos) and UI language.
// Stored in localStorage; every access is wrapped because storage can be unavailable.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Lang, User } from "./api";
import { translate, type Key } from "./i18n";

const K_USERS = "kc.users";
const K_CURRENT = "kc.currentUser";
const K_LANG = "kc.lang";

function load<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function save(key: string, value: unknown): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable: state still works for this session */
  }
}

/** First word of the name (split on whitespace only, so "E2E-Asha" stays whole);
 *  falls back to the full name. */
export function greetingName(name: string | undefined | null): string {
  const full = (name ?? "").trim();
  return full.split(/\s+/)[0] || full;
}

export const toUiLang =(code: string | undefined): Lang => (code === "hi" || code === "pa" ? code : "en");

interface AppState {
  user: User | null;
  users: User[];
  lang: Lang;
  t: (key: Key, vars?: Record<string, string | number>) => string;
  setLang: (lang: Lang) => void;
  signIn: (user: User) => void;
  switchUser: (id: string) => void;
  signOut: () => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [users, setUsers] = useState<User[]>(() => load<User[]>(K_USERS, []));
  const [currentId, setCurrentId] = useState<string | null>(() => load<string | null>(K_CURRENT, null));
  const [lang, setLangState] = useState<Lang>(() => load<Lang>(K_LANG, "en"));

  const user = users.find((u) => u.id === currentId) ?? null;

  // <html lang> drives Indic line-height and screen-reader pronunciation.
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    save(K_LANG, l);
    document.documentElement.lang = l;
  }, []);

  const signIn = useCallback((u: User) => {
    setUsers((prev) => {
      const next = [...prev.filter((x) => x.id !== u.id), u];
      save(K_USERS, next);
      return next;
    });
    setCurrentId(u.id);
    save(K_CURRENT, u.id);
    setLang(toUiLang(u.preferred_lang));
  }, [setLang]);

  const switchUser = useCallback((id: string) => {
    const u = users.find((x) => x.id === id);
    if (!u) return;
    setCurrentId(id);
    save(K_CURRENT, id);
    setLang(toUiLang(u.preferred_lang));
  }, [users, setLang]);

  const signOut = useCallback(() => {
    setUsers((prev) => {
      const next = prev.filter((x) => x.id !== currentId);
      save(K_USERS, next);
      return next;
    });
    setCurrentId(null);
    save(K_CURRENT, null);
  }, [currentId]);

  const value = useMemo<AppState>(() => ({
    user, users, lang, setLang, signIn, switchUser, signOut,
    t: (key, vars) => translate(lang, key, vars),
  }), [user, users, lang, setLang, signIn, switchUser, signOut]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside AppProvider");
  return v;
}
