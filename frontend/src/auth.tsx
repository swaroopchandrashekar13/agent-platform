import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, refreshAccessToken, tokenStore } from "./api/client";
import type { User } from "./api/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(() => {
    // Ends this sign-in on the server (revokes the refresh cookie) as well as locally.
    api.logout().catch(() => undefined);
    tokenStore.clear();
    setUser(null);
  }, []);

  useEffect(() => {
    const onLogout = () => setUser(null);
    window.addEventListener("traceforge:logout", onLogout);
    // Restore the session from the HttpOnly refresh cookie, if there is one.
    refreshAccessToken()
      .then((ok) => (ok ? api.me().then(setUser) : undefined))
      .catch(() => tokenStore.clear())
      .finally(() => setLoading(false));
    return () => window.removeEventListener("traceforge:logout", onLogout);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const { access_token } = await api.login(email, password);
    tokenStore.set(access_token);
    setUser(await api.me());
  }, []);

  const register = useCallback(
    async (email: string, password: string, fullName: string) => {
      await api.register(email, password, fullName);
      await login(email, password);
    },
    [login],
  );

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
