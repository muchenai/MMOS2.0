import { afterEach, describe, expect, it, vi } from "vitest";
import { createErpApiClient } from "@mmos/api-client";

import { erpApi } from "./client";

afterEach(() => vi.unstubAllGlobals());

describe("generated ERP API client", () => {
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
    expect(requests[1].headers.get("X-CSRFToken")).toBe("csrf-test");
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
