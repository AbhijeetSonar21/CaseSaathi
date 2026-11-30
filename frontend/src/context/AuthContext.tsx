"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, getApiBaseUrl, TOKEN_STORAGE_KEY } from "@/lib/api";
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
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  demoLogin: (email: string) => Promise<void>;
  logout: () => void;
  refreshStatus: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

interface LoginApiResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
  demo_mode: boolean;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState(true);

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

  useEffect(() => {
    let active = true;
    const init = async () => {
      await refreshStatus();
      const savedToken =
        typeof window !== "undefined" ? localStorage.getItem(TOKEN_STORAGE_KEY) : null;
      if (savedToken) {
        try {
          const me = await apiFetch<UserProfile & SystemStatus>("/api/auth/me");
          if (active) {
            setToken(savedToken);
            setUser({
              id: me.id,
              email: me.email,
              full_name: me.full_name,
              role: me.role,
              preferred_language: me.preferred_language,
            });
          }
        } catch {
          if (typeof window !== "undefined") {
            localStorage.removeItem(TOKEN_STORAGE_KEY);
          }
        }
      }
      if (active) setLoading(false);
    };
    init();
    return () => {
      active = false;
    };
  }, [refreshStatus]);

  const persistAuth = (data: LoginApiResponse) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    setToken(data.access_token);
    setUser(data.user);
  };

  const login = async (email: string, password: string) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    persistAuth(data);
    await refreshStatus();
  };

  const register = async (payload: RegisterPayload) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    persistAuth(data);
    await refreshStatus();
  };

  const demoLogin = async (email: string) => {
    const data = await apiFetch<LoginApiResponse>("/api/auth/demo-login", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
    persistAuth(data);
    await refreshStatus();
  };

  const logout = () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        systemStatus,
        loading,
        login,
        register,
        demoLogin,
        logout,
        refreshStatus,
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
