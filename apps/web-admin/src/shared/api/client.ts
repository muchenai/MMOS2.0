import { createErpApiClient } from "@enterprise-erp/api-client";

export const AUTH_EXPIRED_EVENT = "erp:auth-expired";

export function csrfCookie() {
  const value = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("erp_csrftoken="))
    ?.slice("erp_csrftoken=".length);
  return value ?? "";
}

export const erpApi = createErpApiClient({
  getCsrfToken: csrfCookie,
  onUnauthorized: () => window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT)),
});
