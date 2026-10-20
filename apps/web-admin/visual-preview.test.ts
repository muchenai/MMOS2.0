// @vitest-environment node
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createServer, type ViteDevServer } from "vite";
import { fileURLToPath } from "node:url";
import previewConfig from "./vite.visual-preview.config";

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

  it.each(["/api", "/api/", "/api/unknown", "/api/v1/iam/session/", "/api/v1/iam/session/extra"])(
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
      for (const path of ["/api", "/api/", "/api/v1/iam/session", "/api/v1/iam/session/", "/api/unknown"]) {
        const response = await fetch(`${origin}${path}`, { method, headers: { Accept: "text/html" } });
        expect(response.status, `${method} ${path}`).toBe(405);
        expect(response.headers.get("allow")).toBe("GET");
        expect(response.headers.get("set-cookie")).toBeNull();
        if (method !== "HEAD") expect(await response.json()).toEqual({ detail: "视觉样板禁止业务写入" });
      }
    },
  );

  it("adds the preview notice and three links to deep-linked HTML", async () => {
    const response = await fetch(`${origin}/todos/6`, { headers: { Accept: "text/html" } });
    expect(response.status).toBe(200);
    const html = await response.text();
    expect(html).toContain("视觉样板 · 合成数据 · 写入禁用");
    for (const path of ["/projects", "/todos/5", "/todos/6"]) expect(html).toContain(`href="${path}"`);
  });
});
