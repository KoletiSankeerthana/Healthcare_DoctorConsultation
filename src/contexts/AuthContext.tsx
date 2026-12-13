"use client";

import React, { createContext, useContext, useState, useEffect, useCallback, useMemo, useRef, ReactNode } from "react";

export interface UserSessionData {
  id: string;
  email: string;
  full_name: string;
  role: string;
  phone?: string;
  patient_id?: string;
  doctor_id?: string;
  session_id?: string;
  session_token?: string;
}

interface AuthContextType {
  user: UserSessionData | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  userRole: string | null;
  login: (userData: UserSessionData, redirectUrl?: string) => void;
  logout: () => Promise<void>;
  refreshAuth: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType>({
  user: null,
  isAuthenticated: false,
  isLoading: true,
  userRole: null,
  login: () => {},
  logout: async () => {},
  refreshAuth: async () => {}
});

const USER_STORAGE_KEY = "mediverse_auth_user";
const TOKEN_STORAGE_KEY = "mediverse_session_token";

/**
 * Normalises a raw user object from the server.
 * - Admin accounts always display as "Admin" in full_name if the stored name
 *   looks like a system/placeholder name, preventing cross-role name leakage.
 */
function normaliseUser(user: UserSessionData): UserSessionData {
  if (!user) return user;
  const normalised = { ...user };

  // Ensure role is lowercase
  if (normalised.role) {
    normalised.role = normalised.role.toLowerCase().trim();
  }

  // For admins, ensure display name is cleanly "Admin"
  if (normalised.role === "admin") {
    if (!normalised.full_name || normalised.full_name.trim() === "" || normalised.full_name.includes("MediVerse")) {
      normalised.full_name = "Admin";
    }
  }

  return normalised;
}

function isSameAuthUser(a: UserSessionData | null, b: UserSessionData | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return (
    a.id === b.id &&
    a.email === b.email &&
    a.full_name === b.full_name &&
    a.role === b.role &&
    (a.doctor_id || "") === (b.doctor_id || "") &&
    (a.patient_id || "") === (b.patient_id || "") &&
    (a.session_token || "") === (b.session_token || "")
  );
}

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserSessionData | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const refreshInFlightRef = useRef<Promise<void> | null>(null);

  // Validate session against the server and update local state (deduplicated)
  const refreshAuth = useCallback(async () => {
    if (refreshInFlightRef.current) {
      return refreshInFlightRef.current;
    }
    const run = (async () => {
      try {
        let token: string | null = null;
        try {
          token = localStorage.getItem(TOKEN_STORAGE_KEY);
        } catch {}
        const headers: Record<string, string> = { "Cache-Control": "no-cache" };
        if (token) {
          headers["Authorization"] = `Bearer ${token}`;
        }
        const res = await fetch("/api/auth/me", {
          credentials: "include",
          cache: "no-store",
          headers
        });
        if (res.ok) {
          const data = await res.json();
          if (data.authenticated && data.user) {
            const normUser = normaliseUser(data.user);
            setUser((prev) => (isSameAuthUser(prev, normUser) ? prev : normUser));
            setIsAuthenticated(true);
            try {
              localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(normUser));
              if (normUser.session_token) {
                localStorage.setItem(TOKEN_STORAGE_KEY, normUser.session_token);
              }
            } catch (e) {}
            return;
          }
        } else if (res.status === 401) {
          // Session expired or invalid — clear everything including session token
          setUser(null);
          setIsAuthenticated(false);
          try {
            localStorage.removeItem(USER_STORAGE_KEY);
            localStorage.removeItem(TOKEN_STORAGE_KEY);
            document.cookie = "mediverse_session=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
            document.cookie = "mediverse_role=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
            document.cookie = "mediverse_auth=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
          } catch (e) {}
          return;
        }
      } catch (e) {
        console.warn("Auth sync check failed; falling back to cached session state:", e);
      } finally {
        setIsLoading(false);
        refreshInFlightRef.current = null;
      }
    })();
    refreshInFlightRef.current = run;
    return run;
  }, []);

  useEffect(() => {
    // 1. Instant synchronous restore from localStorage to eliminate flicker
    try {
      const cached = localStorage.getItem(USER_STORAGE_KEY);
      if (cached) {
        const parsed = JSON.parse(cached);
        if (parsed && parsed.id) {
          setUser(normaliseUser(parsed));
          setIsAuthenticated(true);
        }
      }
    } catch (e) {}

    // 2. Authoritative background validation with server session cookie
    refreshAuth();
  }, [refreshAuth]);

  /**
   * Called immediately after a successful login API response.
   * Updates React state synchronously so the Navbar, dashboard pages, and
   * greeting banners all re-render with the correct user without requiring
   * a manual browser refresh.
   */
  const login = useCallback((userData: UserSessionData, redirectUrl?: string) => {
    const normUser = normaliseUser(userData);

    try {
      localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(normUser));
      if (normUser.session_token) {
        localStorage.setItem(TOKEN_STORAGE_KEY, normUser.session_token);
      } else {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
      }
    } catch (e) {}

    // Synchronously update state — components subscribed via useAuth() re-render immediately
    setUser(normUser);
    setIsAuthenticated(true);
    setIsLoading(false);

    if (redirectUrl) {
      window.location.href = redirectUrl;
    }
  }, []);

  /**
   * Clears all auth state including stale cached identity from the previous
   * account. This prevents cross-account data leakage when switching roles.
   */
  const logout = useCallback(async () => {
    // 1. Invalidate server session
    try {
      await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    } catch (e) {}

    // 2. Clear all client-side auth storage to prevent stale state
    setUser(null);
    setIsAuthenticated(false);
    setIsLoading(false);
    try {
      localStorage.removeItem(USER_STORAGE_KEY);
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      sessionStorage.removeItem("mediverse_pending_booking");
      sessionStorage.clear();
    } catch (e) {}

    // 3. Expire all auth cookies from JS side (belt-and-suspenders; server
    //    already expires them via Set-Cookie in /api/auth/logout)
    try {
      document.cookie = "mediverse_role=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
      document.cookie = "mediverse_session=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
      document.cookie = "mediverse_auth=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT;";
    } catch (e) {}

    // 4. Hard-navigate to /login — this guarantees a fresh React tree so no
    //    previously-logged-in user's data can bleed into the next session
    window.location.href = "/login";
  }, []);

  const contextValue = useMemo(
    () => ({
      user,
      isAuthenticated,
      isLoading,
      userRole: user?.role || null,
      login,
      logout,
      refreshAuth
    }),
    [user, isAuthenticated, isLoading, login, logout, refreshAuth]
  );

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
