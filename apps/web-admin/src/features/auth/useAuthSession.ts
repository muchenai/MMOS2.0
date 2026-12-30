import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "@mmos/api-client";
import { AUTH_EXPIRED_EVENT, erpApi } from "../../shared/api/client";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { clearApprovalReturnPath } from "../hr/approvalSections";

export type Session = components["schemas"]["SessionInfo"];

const SESSION_CACHE_KEY = "erp.session";

function readCachedSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(SESSION_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Session;
    if (
      parsed?.authenticated !== true ||
      !parsed.user ||
      typeof parsed.user.id !== "number" ||
      typeof parsed.user.display_name !== "string" ||
      typeof parsed.user.employee_no !== "string" ||
      !Array.isArray(parsed.user.permissions)
    ) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function writeCachedSession(session: Session | null) {
  try {
    if (session?.authenticated && session.user) {
      sessionStorage.setItem(SESSION_CACHE_KEY, JSON.stringify(session));
      return;
    }
    sessionStorage.removeItem(SESSION_CACHE_KEY);
  } catch {
    // 浏览器禁止存储时仍以服务端会话为准，不把缓存失败当成登录失败。
  }
}

export function useAuthSession() {
  const [session, setSession] = useState<Session | null>(readCachedSession);
  const [loading, setLoading] = useState(() => !readCachedSession()?.user);
  const [error, setError] = useState("");
  const [loggingOut, setLoggingOut] = useState(false);
  const generation = useRef(0);
  const sessionRef = useRef(session);

  useEffect(() => {
    sessionRef.current = session;
  }, [session]);

  const readSession = useCallback(() => {
    const current = ++generation.current;
    return erpApi
      .GET("/api/v1/iam/session")
      .then(({ data, response }) => {
        if (!response.ok || !data) throw new Error("session");
        if (current !== generation.current) return;
        const prevUserId = sessionRef.current?.user?.id;
        const nextUserId = data.authenticated ? data.user?.id : undefined;
        if (prevUserId != null && prevUserId !== nextUserId) {
          clearAllPersistedPageStates();
          clearApprovalReturnPath();
        }
        setSession(data);
        writeCachedSession(data);
        setError("");
      })
      .catch(() => {
        if (current !== generation.current) return;
        const currentSession = sessionRef.current;
        if (!currentSession?.authenticated || !currentSession.user) {
          setError("当前网络连接异常，请直接点击飞书登录或刷新页面重试。");
        }
      })
      .finally(() => {
        if (current === generation.current) setLoading(false);
      });
  }, []);

  useEffect(() => {
    void readSession();
    const expire = () => {
      generation.current += 1;
      writeCachedSession(null);
      clearAllPersistedPageStates();
      clearApprovalReturnPath();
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

  // A login can finish before the avatar is saved. Only re-read the local session.
  const pendingAvatar = session?.user?.avatar_refresh_pending ? session.user.id : null;
  useEffect(() => {
    if (!pendingAvatar || loggingOut) return;
    const timers = [3000, 20000].map(delay => window.setTimeout(() => void readSession(), delay));
    return () => timers.forEach(timer => window.clearTimeout(timer));
  }, [pendingAvatar, loggingOut, readSession]);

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
      writeCachedSession(null);
      clearAllPersistedPageStates();
      clearApprovalReturnPath();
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

  return { session, loading, error, loggingOut, login, logout };
}
