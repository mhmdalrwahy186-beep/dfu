"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api";

export type User = { id: string; email: string; role: "admin" | "trader" | "viewer"; mfa_enabled: boolean; language: string; timezone: string };
type Ctx = { user: User | null; loading: boolean; refresh: () => Promise<void>; logout: () => Promise<void>; can: (r: "trader" | "admin") => boolean };
const AuthCtx = createContext<Ctx | null>(null);
const RANK = { viewer: 0, trader: 1, admin: 2 };

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    try { setUser(await api<User>("/auth/me")); } catch { setUser(null); } finally { setLoading(false); }
  }, []);
  useEffect(() => {
    refresh();
    const onUnauth = () => setUser(null);
    window.addEventListener("aegis:unauthorized", onUnauth);
    return () => window.removeEventListener("aegis:unauthorized", onUnauth);
  }, [refresh]);
  const logout = useCallback(async () => { try { await api("/auth/logout", { method: "POST" }); } finally { setUser(null); } }, []);
  const can = (r: "trader" | "admin") => !!user && RANK[user.role] >= RANK[r];
  return <AuthCtx.Provider value={{ user, loading, refresh, logout, can }}>{children}</AuthCtx.Provider>;
}

export function useAuth() {
  const c = useContext(AuthCtx);
  if (!c) throw new Error("AuthProvider missing");
  return c;
}
