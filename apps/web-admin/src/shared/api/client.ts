import { createErpApiClient } from "@mmos/api-client";
import { isUserRecentlyActive } from "./userActivity";

export const AUTH_EXPIRED_EVENT = "erp:auth-expired";

export function csrfCookie() {
  const cookieName = import.meta.env.VITE_CSRF_COOKIE_NAME?.trim() || "erp_csrftoken";
  const prefix = `${cookieName}=`;
  const value = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix))
    ?.slice(prefix.length);
  return value ?? "";
}

export const erpApi = createErpApiClient({
  getCsrfToken: csrfCookie,
  isUserActive: isUserRecentlyActive,
  onUnauthorized: () => window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT)),
});
