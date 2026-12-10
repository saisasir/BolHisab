import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  clearAuthSession,
  createStore as apiCreateStore,
  getActiveStoreId,
  getAuthToken,
  getCurrentUser,
  getStores,
  loginUser as apiLoginUser,
  logoutUser as apiLogoutUser,
  registerUser as apiRegisterUser,
  setAuthHandlers,
  setAuthSession,
  updateMyPreferences as apiUpdatePreferences,
  updateStore as apiUpdateStore,
} from "./api";
import { resolveSupportedLocale } from "./i18n/locales";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const { i18n } = useTranslation();
  const [user, setUser] = useState(null);
  const [stores, setStores] = useState([]);
  const [activeStoreId, setActiveStoreId] = useState(() => getActiveStoreId());
  const [authLoading, setAuthLoading] = useState(() => Boolean(getAuthToken()));

  const syncLanguage = useCallback(
    (displayLanguage) => {
      const resolved = resolveSupportedLocale(displayLanguage);
      setAuthSession({ locale: resolved });
      if (i18n.language !== resolved) {
        i18n.changeLanguage(resolved);
      }
    },
    [i18n]
  );

  const applyAuthenticatedUser = useCallback(
    async (userData, token = undefined) => {
      const preferredStore =
        userData.active_store_id || userData.stores?.[0]?.store_id || null;
      setAuthSession({
        ...(token !== undefined ? { token } : {}),
        storeId: preferredStore,
        locale: userData.display_language || "en-IN",
      });
      setUser(userData);
      setActiveStoreId(preferredStore);
      syncLanguage(userData.display_language || "en-IN");
      try {
        const list = await getStores();
        setStores(Array.isArray(list) ? list : []);
      } catch {
        setStores([]);
      }
    },
    [syncLanguage]
  );

  const logout = useCallback(async () => {
    try {
      if (getAuthToken()) {
        await apiLogoutUser();
      }
    } catch {
      // Clear local session regardless.
    }
    clearAuthSession();
    setUser(null);
    setStores([]);
    setActiveStoreId(null);
  }, []);

  useEffect(() => {
    setAuthHandlers({
      onUnauthorized: () => {
        clearAuthSession();
        setUser(null);
        setStores([]);
        setActiveStoreId(null);
      },
    });
  }, []);

  useEffect(() => {
    const token = getAuthToken();
    if (!token) {
      setAuthLoading(false);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const me = await getCurrentUser();
        if (!cancelled) {
          await applyAuthenticatedUser(me);
        }
      } catch {
        if (!cancelled) {
          clearAuthSession();
          setUser(null);
          setStores([]);
        }
      } finally {
        if (!cancelled) setAuthLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [applyAuthenticatedUser]);

  const login = async (credentials) => {
    const res = await apiLoginUser(credentials);
    await applyAuthenticatedUser(res.user, res.access_token);
    return res;
  };

  const register = async (payload) => {
    const res = await apiRegisterUser(payload);
    await applyAuthenticatedUser(res.user, res.access_token);
    return res;
  };

  const switchStore = async (storeId) => {
    const updatedStore = await apiUpdateStore(storeId, { switch_to: true });
    setAuthSession({ storeId: updatedStore.id });
    setActiveStoreId(updatedStore.id);
    setUser((prev) => (prev ? { ...prev, active_store_id: updatedStore.id } : prev));
    const list = await getStores();
    setStores(Array.isArray(list) ? list : []);
    return updatedStore;
  };

  const createStore = async (payload) => {
    const created = await apiCreateStore(payload);
    setAuthSession({ storeId: created.id });
    setActiveStoreId(created.id);
    const list = await getStores();
    setStores(Array.isArray(list) ? list : []);
    const me = await getCurrentUser();
    setUser(me);
    return created;
  };

  const updateStoreProfile = async (storeId, payload) => {
    const updated = await apiUpdateStore(storeId, payload);
    setStores((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    return updated;
  };

  const updatePreferences = async (prefs) => {
    const updated = await apiUpdatePreferences(prefs);
    setUser(updated);
    if (prefs.display_language) {
      syncLanguage(updated.display_language);
    }
    return updated;
  };

  const activeStore = stores.find((s) => s.id === activeStoreId) || stores[0] || null;

  return (
    <AuthContext.Provider
      value={{
        user,
        stores,
        activeStore,
        activeStoreId: activeStore?.id ?? activeStoreId,
        authLoading,
        isAuthenticated: Boolean(user),
        login,
        register,
        logout,
        switchStore,
        createStore,
        updateStoreProfile,
        updatePreferences,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
