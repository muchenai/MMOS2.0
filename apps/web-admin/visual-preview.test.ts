// @vitest-environment node
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createServer, type ViteDevServer } from "vite";
import { fileURLToPath } from "node:url";
import previewConfig from "./vite.visual-preview.config";
import { nexerpPreviewResponses } from "../../tests/e2e/fixtures/nexerp-preview";

describe("isolated visual preview HTTP boundary", () => {
  let server: ViteDevServer;
  let origin: string;

  beforeAll(async () => {
    server = await createServer({
      ...previewConfig,
      configFile: false,
      root: fileURLToPath(new URL(".", import.meta.url)),
      // These tests request HTML/JSON, not JS; don't race a dependency scan on close.
      optimizeDeps: { noDiscovery: true, entries: [] },
      server: { ...previewConfig.server, port: 0, strictPort: false },
    });
    await server.listen();
    const address = server.httpServer!.address();
    if (!address || typeof address === "string") throw new Error("Missing HTTP listener");
    origin = `http://127.0.0.1:${address.port}`;
  });

  afterAll(async () => { await server?.close(); });

  it("serves the previously missing trial landing page reads with fixed samples", async () => {
    for (const path of ["/api/v1/annotation-projects/trials", "/api/v1/annotation-projects/trials/summary"]) {
      const response = await fetch(`${origin}${path}?status=FAILED`);
      expect(response.status, path).toBe(200);
      expect(response.headers.get("cache-control")).toBe("no-store");
      expect(response.headers.get("set-cookie")).toBeNull();
    }
  });

  it("reconciles scoped operating totals with the shared daily entries", async () => {
    const base = origin + "/api/v1/annotation-projects/operations/";
    const list = await fetch(base + "projects?offset=1&limit=1").then(r => r.json());
    expect(list.total).toBeGreaterThan(1);
    expect(list.items).toHaveLength(1);
    const id = list.items[0].id;
    const scope = `kind=week&selected_date=2026-11-23&project_ids=${id}`;
    const report = await fetch(base + `dashboard/read?${scope}&trend_project_ids=${id}`).then(r => r.json());
    const { value, cost, profit } = report.summary.totals;
    expect(report.summary.project_count).toBe(1);
    expect(report.comparison.items[0].metrics).toEqual(report.summary.totals);
    expect(Number(value.value) - Number(cost.value)).toBeCloseTo(Number(profit.value), 2);
    const weekly = await fetch(base + `trend?${scope}&granularity=week`).then(r => r.json());
    expect(weekly.points).toHaveLength(1);
    expect(weekly.points[0].metrics).toEqual(report.summary.totals);
    expect(report.trend.points.length).toBeGreaterThan(1);
    expect(report.trend.points.at(-1).end).toBe("2026-11-23");
  });

  it("serves every declared exact read without cookies and ignores all filter queries", async () => {
    for (const [path, body] of Object.entries(nexerpPreviewResponses)) {
      const response = await fetch(`${origin}${path}?search=unmatched&offset=900&status=FAILED`);
      expect(response.status, path).toBe(200);
      expect(response.headers.get("cache-control"), path).toBe("no-store");
      expect(response.headers.get("set-cookie"), path).toBeNull();
      expect(await response.json(), path).toEqual(body);
    }
  });

  it("keeps the standalone listener local and removes environment/proxy configuration", () => {
    expect(previewConfig.envDir).toBe(false);
    expect(previewConfig.server).toMatchObject({ host: "127.0.0.1", port: 4186, strictPort: true });
    expect(server.config.server.proxy).toBeUndefined();
  });

  it("serves a synthetic session and fixed projects regardless of filter query", async () => {
    const session = await fetch(`${origin}/api/v1/iam/session`);
    expect(session.status).toBe(200);
    expect(session.headers.get("content-type")).toContain("application/json");
    expect(session.headers.get("set-cookie")).toBeNull();
    expect(session.headers.get("cache-control")).toBe("no-store");
    expect(await session.json()).toMatchObject({ authenticated: true, user: { employee_no: "SAMPLE001" } });
    const projects = await fetch(`${origin}/api/v1/annotation-projects/projects?search=unmatched`);
    expect(await projects.json()).toMatchObject({ count: 5 });
  });

  it.each(["/api", "/api/", "/api/unknown", "/api/v1/iam/session/", "/api/v1/iam/session/extra", "/api/v1/annotation-projects/projects/999", "/api/v1/annotation-projects/trials/unknown"])(
    "returns JSON 404 for unknown API GET %s even when HTML is accepted", async path => {
      const response = await fetch(`${origin}${path}`, { headers: { Accept: "text/html" } });
      expect(response.status).toBe(404);
      expect(response.headers.get("content-type")).toContain("application/json");
      expect(await response.json()).toMatchObject({ detail: "未配置的合成接口" });
      expect(response.headers.get("set-cookie")).toBeNull();
    },
  );

  it.each(["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])(
    "blocks %s on both known and unknown API paths before SPA fallback", async method => {
      for (const path of ["/api", "/api/", "/api/v1/iam/session", "/api/v1/iam/session/", "/api/unknown", "/api/v1/integrations/files", "/api/v1/annotation-projects/requirements/31"]) {
        const response = await fetch(`${origin}${path}`, { method, headers: { Accept: "text/html" } });
        expect(response.status, `${method} ${path}`).toBe(405);
        expect(response.headers.get("allow")).toBe("GET");
        expect(response.headers.get("set-cookie")).toBeNull();
        expect(response.headers.get("cache-control")).toBe("no-store");
        if (method !== "HEAD") expect(await response.json()).toEqual({ detail: "视觉样板禁止业务写入" });
      }
    },
  );

  it("adds the preview notice and three links to deep-linked HTML", async () => {
    const response = await fetch(`${origin}/todos/6`, { headers: { Accept: "text/html" } });
    expect(response.status).toBe(200);
    const html = await response.text();
    expect(html).toContain("视觉样板 · 合成数据 · 写入禁用");
    for (const path of ["/projects", "/todos/5", "/projects/12/signing"]) expect(html).toContain(`href="${path}"`);
  });
});
