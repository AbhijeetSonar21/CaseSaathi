"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, apiFetch, getApiBaseUrl, TOKEN_STORAGE_KEY, UNAUTHORIZED_EVENT } from "@/lib/api";
import { SystemStatus, UserProfile, UserRole } from "@/lib/types";

interface RegisterPayload {
  full_name: string;
  email: string;
  phone: string;
  password: string;
  role: UserRole;
  preferred_language: string;
}

interface AuthContextValue {
  user: UserProfile | null;
  token: string | null;
  systemStatus: SystemStatus | null;
  loading: boolean;
  /** Set when the session ended on its own (expired / revoked), so /login can explain why. */
  sessionEnded: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  demoLogin: (email: string) => Promise<void>;
  logout: () => void;
  refreshStatus: () => Promise<void>;
  /** Re-read the signed-in profile and workspace status (e.g. after switching where the assistant runs). */
  refreshUser: () => Promise<void>;
  updateProfile: (patch: Partial<Pick<UserProfile, "full_name" | "phone" | "preferred_language">> & { reading_language?: string }) => Promise<void>;
  /** Whether this person's role may do something right now (see Team & roles). The server enforces it too. */
  can: (capability: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

interface LoginApiResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
  demo_mode: boolean;
}

function toProfile(me: Partial<UserProfile> & Record<string, unknown>): UserProfile {
  return {
    id: String(me.id),
    email: String(me.email ?? ""),
    phone: (me.phone as string | null | undefined) ?? null,
    full_name: String(me.full_name ?? ""),
    role: me.role as UserRole,
    preferred_language: String(me.preferred_language ?? "en"),
    ...(me.reading_language ? { reading_language: String(me.reading_language) } : {}),
    ...(typeof me.speech_provider === "string" ? { speech_provider: me.speech_provider } : {}),
    ...(typeof me.llm_provider === "string" ? { llm_provider: me.llm_provider } : {}),
    ...(typeof me.demo_mode === "boolean" ? { demo_mode: me.demo_mode } : {}),
    ...(typeof me.on_device === "boolean" ? { on_device: me.on_device } : {}),
    ...(typeof me.on_device_backup === "boolean" ? { on_device_backup: me.on_device_backup } : {}),
    ...(Array.isArray(me.capabilities) ? { capabilities: (me.capabilities as unknown[]).map(String) } : {}),
  } as UserProfile;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionEnded, setSessionEnded] = useState(false);

  const refreshStatus = useCallback(async () => {
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/status`);
      if (res.ok) {
        const data = (await res.json()) as SystemStatus;
        setSystemStatus(data);
      }
    } catch {
      // Backend might still be booting
    }
  }, []);

  const clearSession = useCallback(() => {
    if (typeof window !== "undefined") localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    let active = true;
    const init = async () => {
      await refreshStatus();
      const savedToken = typeof window !== "undefined" ? localStorage.getItem(TOKEN_STORAGE_KEY) : null;
      if (savedToken) {
        // Retry transient failures; only a real 401 ends the session.
        for (let attempt = 0; attempt < 3; attempt++) {
          try {
            const me = await apiFetch<UserProfile & SystemStatus>("/api/auth/me", { skipAuthRedirect: true, timeoutMs: 15_000 });
            if (active) {
              setToken(savedToken);
              setUser(toProfile(me as unknown as Record<string, unknown>));
            }
            break;
          } catch (err) {
            if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
              clearSession();
              if (active) setSessionEnded(true);
              break;
            }
            if (attempt === 2) {
              // Backend unreachable: keep the token so a reload recovers; pages show their own error states.
              if (active) setToken(savedToken);
              break;
            }
            await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
          }
        }
      }
      if (active) setLoading(false);
    };
    init();
    return () => {
      active = false;
    };
  }, [refreshStatus, clearSession]);

  // Any API call that gets a 401 ends the session.
  useEffect(() => {
    const onUnauthorized = () => {
      clearSession();
      setSessionEnded(true);
      if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.assign(`/login?reason=expired&next=${next}`);
      }
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [clearSession]);

  const persistAuth = (data: LoginApiResponse) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    setToken(data.access_token);
    setUser(toProfile(data.user as unknown as Record<string, unknown>));
    setSessionEnded(false);
  };

  const login = async (email: string, password: string) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      skipAuthRedirect: true,
    });
    persistAuth(data);
    await refreshStatus();
  };

  const register = async (payload: RegisterPayload) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuthRedirect: true,
    });
    persistAuth(data);
    await refreshStatus();
  };

  const demoLogin = async (email: string) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/demo-login", {
      method: "POST",
      body: JSON.stringify({ email }),
      skipAuthRedirect: true,
    });
    persistAuth(data);
    await refreshStatus();
  };

  const logout = () => {
    clearSession();
    setSessionEnded(false);
  };

  const refreshUser = useCallback(async () => {
    await refreshStatus();
    try {
      const me = await apiFetch<Record<string, unknown>>("/api/auth/me");
      if (me && me.id) setUser(toProfile(me));
    } catch {
      // keep the current profile; the next page load reads it again
    }
  }, [refreshStatus]);

  const updateProfile: AuthContextValue["updateProfile"] = async (patch) => {
    const me = await apiFetch<Record<string, unknown>>("/api/auth/me", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    setUser((prev) => (me && me.id ? toProfile(me) : prev ? ({ ...prev, ...patch } as UserProfile) : prev));
  };

  const can = useCallback(
    (capability: string) => {
      const held = user?.capabilities;
      return held ? held.includes(capability) : true; // an older backend sends none: leave actions on, the server decides
    },
    [user?.capabilities],
  );

  // What a role may do can change while someone is signed in: read it again when they come back to the tab.
  useEffect(() => {
    if (!user) return;
    let last = Date.now();
    const onFocus = () => {
      if (Date.now() - last < 30_000) return;
      last = Date.now();
      void refreshUser();
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [user?.id, refreshUser]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        systemStatus,
        loading,
        sessionEnded,
        login,
        register,
        demoLogin,
        logout,
        refreshStatus,
        refreshUser,
        updateProfile,
        can,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
