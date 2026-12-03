"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, createClient, type ApiClient, type Me, type OrgMembership } from "./api";
import { storage } from "./storage";

interface AuthState {
  api: ApiClient;
  me: Me | null;
  loading: boolean;
  currentOrg: OrgMembership | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<Me | null>;
  selectOrg: (orgId: string) => void;
  can: (permission: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const session = useRef({ token: null as string | null, orgId: null as string | null });
  const [me, setMe] = useState<Me | null>(null);
  const [orgId, setOrgId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const api = useMemo(() => createClient(() => session.current), []);

  const refresh = useCallback(async () => {
    if (!session.current.token) {
      setMe(null);
      return null;
    }
    try {
      const m = await api.me();
      setMe(m);
      const stored = session.current.orgId;
      const valid = m.memberships.find((x) => x.organization_id === stored) ?? m.memberships[0] ?? null;
      session.current.orgId = valid?.organization_id ?? null;
      storage.setOrg(session.current.orgId);
      setOrgId(session.current.orgId);
      return m;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        session.current = { token: null, orgId: null };
        storage.setToken(null);
        setMe(null);
        return null;
      }
      throw e;
    }
  }, [api]);

  useEffect(() => {
    session.current = { token: storage.getToken(), orgId: storage.getOrg() };
    refresh()
      .catch(() => setMe(null))
      .finally(() => setLoading(false));
  }, [refresh]);

  const login = useCallback(
    async (email: string, password: string) => {
      const t = await api.login(email, password);
      session.current.token = t.access_token;
      storage.setToken(t.access_token);
      await refresh();
    },
    [api, refresh],
  );

  const logout = useCallback(() => {
    session.current = { token: null, orgId: null };
    storage.setToken(null);
    storage.setOrg(null);
    setMe(null);
    setOrgId(null);
  }, []);

  const selectOrg = useCallback((id: string) => {
    session.current.orgId = id;
    storage.setOrg(id);
    setOrgId(id);
  }, []);

  const currentOrg = me?.memberships.find((m) => m.organization_id === orgId) ?? null;
  const can = useCallback((p: string) => !!currentOrg?.permissions.includes(p), [currentOrg]);

  return (
    <AuthContext.Provider value={{ api, me, loading, currentOrg, login, logout, refresh, selectOrg, can }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
