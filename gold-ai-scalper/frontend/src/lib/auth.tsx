import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { onAuthStateChanged, signInWithEmailAndPassword, signOut, GoogleAuthProvider, signInWithPopup, type User } from "firebase/auth";
import { api, configureApi } from "./api";
import { firebaseAuth, firebaseEnabled } from "./firebase";

export type Role = "admin" | "viewer";
interface Me {
  subject: string;
  email: string | null;
  role: Role;
  method: string;
}
interface AuthState {
  me: Me | null;
  loading: boolean;
  error: string | null;
  firebaseEnabled: boolean;
  loginWithToken: (token: string) => Promise<void>;
  loginWithEmail: (email: string, password: string) => Promise<void>;
  loginWithGoogle: () => Promise<void>;
  logout: () => Promise<void>;
  isAdmin: boolean;
}

const Ctx = createContext<AuthState | null>(null);
const LOCAL_KEY = "gas.localToken";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [fbUser, setFbUser] = useState<User | null>(null);

  const tokenProvider = useCallback(async () => {
    if (fbUser) return fbUser.getIdToken();
    return sessionStorage.getItem(LOCAL_KEY);
  }, [fbUser]);

  const loadMe = useCallback(async () => {
    try {
      setMe(await api<Me>("/api/auth/me"));
      setError(null);
    } catch (e) {
      setMe(null);
      setError(e instanceof Error ? e.message : "login failed");
    }
  }, []);

  useEffect(() => {
    configureApi(tokenProvider, () => setMe(null));
  }, [tokenProvider]);

  useEffect(() => {
    const a = firebaseAuth();
    if (!a) {
      if (sessionStorage.getItem(LOCAL_KEY)) loadMe().finally(() => setLoading(false));
      else setLoading(false);
      return;
    }
    return onAuthStateChanged(a, async (u) => {
      setFbUser(u);
      if (u) {
        configureApi(() => u.getIdToken(), () => setMe(null));
        await loadMe();
      } else if (sessionStorage.getItem(LOCAL_KEY)) {
        await loadMe();
      } else setMe(null);
      setLoading(false);
    });
  }, [loadMe]);

  const value = useMemo<AuthState>(() => ({
    me, loading, error, firebaseEnabled,
    isAdmin: me?.role === "admin",
    loginWithToken: async (token: string) => {
      sessionStorage.setItem(LOCAL_KEY, token.trim());
      configureApi(async () => sessionStorage.getItem(LOCAL_KEY), () => setMe(null));
      await loadMe();
    },
    loginWithEmail: async (email: string, password: string) => {
      const a = firebaseAuth();
      if (!a) throw new Error("Firebase is not configured");
      await signInWithEmailAndPassword(a, email, password);
    },
    loginWithGoogle: async () => {
      const a = firebaseAuth();
      if (!a) throw new Error("Firebase is not configured");
      await signInWithPopup(a, new GoogleAuthProvider());
    },
    logout: async () => {
      sessionStorage.removeItem(LOCAL_KEY);
      const a = firebaseAuth();
      if (a) await signOut(a);
      setMe(null);
    },
  }), [me, loading, error, loadMe]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
