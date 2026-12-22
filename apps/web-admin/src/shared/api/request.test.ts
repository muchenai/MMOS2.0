// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

const { fetchMock, unauthorized } = vi.hoisted(() => ({
  fetchMock: vi.fn<(request: Request) => Promise<Response>>(),
  unauthorized: vi.fn(),
}));

vi.mock("./client", async () => {
  const { createErpApiClient } = await import("@mmos/api-client");
  // openapi-fetch captures fetch when the client is created; route it through a per-test mock.
  const original = globalThis.fetch;
  globalThis.fetch = ((request: Request) => fetchMock(request)) as typeof fetch;
  const erpApi = createErpApiClient({
    baseUrl: "http://127.0.0.1",
    getCsrfToken: () => "synthetic-csrf",
    isUserActive: () => true,
    onUnauthorized: unauthorized,
  });
  globalThis.fetch = original;
  return { AUTH_EXPIRED_EVENT: "erp:auth-expired", csrfCookie: () => "synthetic-csrf", erpApi };
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  unauthorized.mockReset();
});

function stubWindow() {
  const dispatchEvent = vi.fn();
  vi.stubGlobal("window", {
    setTimeout: (callback: () => void) => {
      callback();
      return 0;
    },
    dispatchEvent,
  });
  return dispatchEvent;
}

describe("shared request helpers", () => {
  it("uploads FormData through the generated client with CSRF and activity headers", async () => {
    const key = "c07e594a-6bfe-4b41-9246-6ee55c1a07ab";
    const expected = { batch_id: 2, month: "2026-12", row_count: 1, source_sha256: "f".repeat(64) };
    fetchMock.mockImplementation(async (request) => {
      expect(new URL(request.url).pathname).toBe("/api/v1/payroll/arrears/import");
      expect(request.headers.get("X-CSRFToken")).toBe("synthetic-csrf");
      expect(request.headers.get("X-MMOS-User-Active")).toBe("1");
      expect(request.headers.get("content-type")).toMatch(/^multipart\/form-data; boundary=/);
      const form = await request.formData();
      expect([...form.keys()]).toEqual(["file", "note"]);
      expect((form.get("file") as File).name).toBe("工资补发.xlsx");
      expect(form.get("note")).toBe("3");
      return Response.json(expected);
    });
    const { erpApi } = await import("./client");
    const { result } = await import("../../features/projects/api");
    const { multipartBody, toFormData } = await import("./request");
    const file = new File(["bytes"], "工资补发.xlsx");
    const saved = await result(
      erpApi.POST("/api/v1/payroll/arrears/import", {
        params: { query: { month: "2026-12", idempotency_key: key } },
        ...multipartBody({ file: file.name }, toFormData({ file, note: 3, skipped: undefined })),
      }),
    );
    expect(saved).toEqual(expected);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("returns blob, custom response headers and a decoded file name", async () => {
    fetchMock.mockImplementation(async (request) => {
      expect(request.method).toBe("POST");
      expect(await request.json()).toEqual({ person_id: 7 });
      return new Response(new Uint8Array([37, 80, 68, 70]), {
        headers: {
          "Content-Type": "application/pdf",
          "Content-Disposition":
            "attachment; filename=\"contract.pdf\"; filename*=UTF-8''%E5%8A%B3%E5%8A%A8%E5%90%88%E5%90%8C.pdf",
          "X-MMOS-Pdf-Pages": "3",
          "X-MMOS-Preview-Token": "preview-token",
        },
      });
    });
    const { erpApi } = await import("./client");
    const { blobResult } = await import("./request");
    const file = await blobResult(
      erpApi.POST("/api/v1/hr/contract-templates/{template_id}/versions/{version_id}/preview-pdf", {
        params: { path: { template_id: 1, version_id: 2 } },
        body: { person_id: 7 },
        parseAs: "blob",
      }),
    );
    expect(Array.from(new Uint8Array(await file.blob.arrayBuffer()))).toEqual([37, 80, 68, 70]);
    expect(file.headers.get("X-MMOS-Pdf-Pages")).toBe("3");
    expect(file.headers.get("X-MMOS-Preview-Token")).toBe("preview-token");
    expect(file.filename).toBe("劳动合同.pdf");
  });

  it("keeps 422 field names and refreshes permissions on 403", async () => {
    const dispatchEvent = stubWindow();
    const responses = [
      Response.json({ detail: [{ loc: ["body", "file"], type: "missing", msg: "Field required" }] }, { status: 422 }),
      Response.json({ detail: "无此操作权限" }, { status: 403 }),
    ];
    fetchMock.mockImplementation(async () => responses.shift()!);
    const { erpApi } = await import("./client");
    const { ApiError } = await import("../../features/projects/api");
    const { blobResult } = await import("./request");
    const request = () =>
      blobResult(erpApi.POST("/api/v1/hr/certificate-batches/preview-pdf", { body: {} as never, parseAs: "blob" }));

    const invalid = await request().catch((error: unknown) => error);
    expect(invalid).toBeInstanceOf(ApiError);
    expect((invalid as InstanceType<typeof ApiError>).status).toBe(422);
    expect((invalid as InstanceType<typeof ApiError>).validationFields).toEqual([{ name: "file", type: "missing" }]);
    expect(dispatchEvent).not.toHaveBeenCalled();

    const denied = await request().catch((error: unknown) => error);
    expect((denied as InstanceType<typeof ApiError>).status).toBe(403);
    expect(dispatchEvent).toHaveBeenCalledTimes(1);
    expect(dispatchEvent.mock.calls[0][0].type).toBe("erp:permissions-changed");
  });

  it("signals expired login on 401", async () => {
    stubWindow();
    fetchMock.mockImplementation(async () => Response.json({ detail: "未登录" }, { status: 401 }));
    const { erpApi } = await import("./client");
    const { resultWithHeaders } = await import("./request");
    await expect(resultWithHeaders(erpApi.GET("/api/v1/iam/session"))).rejects.toMatchObject({ status: 401 });
    expect(unauthorized).toHaveBeenCalledTimes(1);
  });

  it("passes AbortSignal through and stays silent when aborted", async () => {
    const dispatchEvent = stubWindow();
    fetchMock.mockImplementation(async (request) => {
      if (request.signal.aborted) throw new DOMException("The operation was aborted.", "AbortError");
      return Response.json({});
    });
    const { erpApi } = await import("./client");
    const { blobResult } = await import("./request");
    const controller = new AbortController();
    controller.abort();
    await expect(
      blobResult(
        erpApi.POST("/api/v1/hr/certificate-batches/preview-pdf", {
          body: {} as never,
          parseAs: "blob",
          signal: controller.signal,
        }),
      ),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(dispatchEvent).not.toHaveBeenCalled();
  });

  it("parses Content-Disposition variants", async () => {
    const { contentDispositionFilename } = await import("./request");
    expect(contentDispositionFilename(null)).toBeNull();
    expect(contentDispositionFilename("inline")).toBeNull();
    expect(contentDispositionFilename('attachment; filename="report 2026.xlsx"')).toBe("report 2026.xlsx");
    expect(contentDispositionFilename("attachment; filename=plain.csv")).toBe("plain.csv");
    expect(contentDispositionFilename("attachment; filename*=utf-8''%E5%B7%A5%E8%B5%84.csv")).toBe("工资.csv");
    expect(contentDispositionFilename("attachment; filename*=UTF-8''%E0%A4%A; filename=\"fallback.csv\"")).toBe(
      "fallback.csv",
    );
  });

  it("builds FormData from mixed fields", async () => {
    const { toFormData } = await import("./request");
    const form = toFormData({
      ids: [1, 2],
      flag: false,
      empty: null,
      blob: new Blob(["x"]),
      file: new File(["y"], "名单.csv"),
    });
    expect(form.getAll("ids")).toEqual(["1", "2"]);
    expect(form.get("flag")).toBe("false");
    expect(form.has("empty")).toBe(false);
    expect((form.get("file") as File).name).toBe("名单.csv");
    expect(form.get("blob")).toBeInstanceOf(Blob);
  });
});
