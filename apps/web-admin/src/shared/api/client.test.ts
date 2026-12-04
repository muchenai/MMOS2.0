import { afterEach, describe, expect, it, vi } from "vitest";
import { createErpApiClient } from "@mmos/api-client";

import { csrfCookie, erpApi } from "./client";
import { USER_ACTIVITY_WINDOW_MS, resetUserActivityForTest } from "./userActivity";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("generated ERP API client", () => {
  it("uses the default CSRF cookie when no override is configured", () => {
    vi.stubEnv("VITE_CSRF_COOKIE_NAME", "");
    vi.spyOn(document, "cookie", "get").mockReturnValue("erp_csrftoken_backup=wrong; erp_csrftoken=standard");
    expect(csrfCookie()).toBe("standard");
  });

  it("sends only the configured environment's CSRF cookie and reads rotations", async () => {
    vi.stubEnv("VITE_CSRF_COOKIE_NAME", "mmos_isolated_csrftoken");
    const cookies = vi.spyOn(document, "cookie", "get").mockReturnValue("erp_csrftoken=other-environment; mmos_isolated_csrftoken=isolated");
    const fetch = vi.fn<(request: Request) => Promise<Response>>().mockImplementation(async () => new Response("{}", { headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetch);
    const client = createErpApiClient({ baseUrl: "https://erp.test", getCsrfToken: csrfCookie });
    await client.POST("/api/v1/iam/logout");
    expect(fetch.mock.calls[0][0].headers.get("X-CSRFToken")).toBe("isolated");
    cookies.mockReturnValue("erp_csrftoken=other-environment; mmos_isolated_csrftoken=rotated");
    await client.POST("/api/v1/iam/logout");
    expect(fetch.mock.calls[1][0].headers.get("X-CSRFToken")).toBe("rotated");
  });

  it("does not fall back to another environment when the configured cookie is absent", () => {
    vi.stubEnv("VITE_CSRF_COOKIE_NAME", "mmos_isolated_csrftoken");
    vi.spyOn(document, "cookie", "get").mockReturnValue("erp_csrftoken=other-environment; mmos_isolated_csrftoken_backup=wrong");
    expect(csrfCookie()).toBe("");
  });

  it("is available to the web application", () => {
    expect(erpApi.GET).toBeTypeOf("function");
  });

  it("sends session credentials and CSRF only for unsafe methods", async () => {
    const fetch = vi
      .fn<(request: Request) => Promise<Response>>()
      .mockImplementation(
        async () =>
          new Response("{}", {
            headers: { "Content-Type": "application/json" },
          }),
      );
    vi.stubGlobal("fetch", fetch);
    const client = createErpApiClient({
      baseUrl: "https://erp.test",
      getCsrfToken: () => "csrf-test",
    });
    await client.GET("/api/v1/iam/session");
    await client.POST("/api/v1/iam/logout");
    const requests = fetch.mock.calls.map(([request]) => request);
    expect(requests[0].credentials).toBe("include");
    expect(requests[0].headers.has("X-CSRFToken")).toBe(false);
    expect(requests[0].headers.has("X-MMOS-User-Active")).toBe(false);
    expect(requests[1].headers.get("X-CSRFToken")).toBe("csrf-test");
  });

  it("attaches X-MMOS-User-Active based on recent user interaction", async () => {
    vi.useFakeTimers();
    const start = new Date("2026-12-04T09:00:00Z").getTime();
    vi.setSystemTime(start);
    resetUserActivityForTest(start);

    const fetch = vi
      .fn<(request: Request) => Promise<Response>>()
      .mockImplementation(async () => new Response("{}", { headers: { "Content-Type": "application/json" } }));
    try {
      await erpApi.GET("/api/v1/iam/session", { baseUrl: "https://erp.test", fetch });
      vi.advanceTimersByTime(USER_ACTIVITY_WINDOW_MS + 1000);
      await erpApi.GET("/api/v1/iam/session", { baseUrl: "https://erp.test", fetch });
      expect(fetch.mock.calls[0][0].headers.get("X-MMOS-User-Active")).toBe("1");
      expect(fetch.mock.calls[1][0].headers.get("X-MMOS-User-Active")).toBe("0");
    } finally {
      vi.useRealTimers();
      resetUserActivityForTest(Date.now());
    }
  });

  it("notifies the app on 401 rather than silently ignoring session expiration", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 401 })),
    );
    const expired = vi.fn();
    const client = createErpApiClient({
      baseUrl: "https://erp.test",
      onUnauthorized: expired,
    });
    await client.GET("/api/v1/iam/session");
    expect(expired).toHaveBeenCalledOnce();
  });

  it("sends CSRF for CLI cleanup and revokes frontend identity on an expired Session", async () => {
    document.cookie = 'erp_csrftoken=cleanup-csrf; path=/';
    const fetch = vi.fn(async () => new Response('{}', { status: 401 }));
    vi.stubGlobal('fetch', fetch);
    const expired = vi.fn();
    window.addEventListener('erp:auth-expired', expired);
    try {
      await erpApi.POST('/api/v1/integrations/cli-files/{file_id}/confirm', { baseUrl: 'https://erp.test', fetch, params: { path: { file_id: 42 } } });
      const request = (fetch.mock.calls[0] as unknown as [Request])[0];
      expect(request.headers.get('X-CSRFToken')).toBe('cleanup-csrf');
      expect(request.credentials).toBe('include');
      expect(request.headers.has('Authorization')).toBe(false);
      expect(expired).toHaveBeenCalledOnce();
    } finally {
      window.removeEventListener('erp:auth-expired', expired);
      document.cookie = 'erp_csrftoken=; max-age=0; path=/';
    }
  });
});
