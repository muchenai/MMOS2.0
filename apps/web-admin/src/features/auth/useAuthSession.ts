import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "@enterprise-erp/api-client";
import { AUTH_EXPIRED_EVENT, erpApi } from "../../shared/api/client";

export type Session = components["schemas"]["SessionInfo"];

export function useAuthSession() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [loggingOut, setLoggingOut] = useState(false);
  const generation = useRef(0);

  const readSession = useCallback(() => {
    const current = ++generation.current;
    return erpApi
      .GET("/api/v1/iam/session")
      .then(({ data, response }) => {
        if (!response.ok || !data) throw new Error("session");
        if (current === generation.current) setSession(data);
      })
      .catch(() => {
        if (current === generation.current)
          setError("无法读取登录状态，请检查网络后重试。");
      })
      .finally(() => {
        if (current === generation.current) setLoading(false);
      });
  }, []);

  const refresh = useCallback(() => {
    setLoading(true);
    setError("");
    return readSession();
  }, [readSession]);

  useEffect(() => {
    void readSession();
    const expire = () => {
      generation.current += 1;
      setSession((value) =>
        value ? { ...value, authenticated: false, user: null } : null,
      );
      setLoading(false);
      setError("登录已失效，请重新使用飞书登录。");
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, expire);
    return () => {
      generation.current += 1;
      window.removeEventListener(AUTH_EXPIRED_EVENT, expire);
    };
  }, [readSession]);

  const login = () => {
    const destination =
      window.location.pathname === "/login"
        ? (new URLSearchParams(window.location.search).get("return_to") ?? "/")
        : `${window.location.pathname}${window.location.search}${window.location.hash}`;
    window.location.assign(
      `/api/v1/iam/feishu/login?return_to=${encodeURIComponent(destination)}`,
    );
  };

  const logout = async () => {
    setLoggingOut(true);
    try {
      const { response } = await erpApi.POST("/api/v1/iam/logout");
      if (!response.ok && response.status !== 401) throw new Error("logout");
      generation.current += 1;
      setSession((value) =>
        value ? { ...value, authenticated: false, user: null } : null,
      );
      setError("");
      window.history.replaceState(null, "", "/login");
    } catch {
      setError("退出未完成，请重试。");
    } finally {
      setLoggingOut(false);
    }
  };

  return { session, loading, error, loggingOut, refresh, login, logout };
}
