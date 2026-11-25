import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { nexerpPreviewResponses } from "../../tests/e2e/fixtures/nexerp-preview";
import { operatingPreview } from "./preview/operations";

function syntheticPreview(): Plugin {
  return {
    name: "nexerp-synthetic-preview",
    apply: "serve",
    configureServer(server) {
      // Register before Vite's file serving, proxy and SPA fallback middleware.
      server.middlewares.use((req, res, next) => {
        const url = new URL(req.url ?? "/", "http://127.0.0.1");
        const { pathname } = url;
        if (pathname !== "/api" && !pathname.startsWith("/api/")) return next();
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.setHeader("Cache-Control", "no-store");
        if (req.method !== "GET") {
          res.statusCode = 405;
          res.setHeader("Allow", "GET");
          res.end(JSON.stringify({ detail: "视觉样板禁止业务写入" }));
          return;
        }
        const body = operatingPreview(url) ?? nexerpPreviewResponses[pathname];
        if (body === undefined) {
          res.statusCode = 404;
          res.end(JSON.stringify({ detail: "未配置的合成接口" }));
          return;
        }
        res.end(JSON.stringify(body));
      });
    },
    transformIndexHtml() {
      return [
        { tag: "style", injectTo: "head", children: `
          .visual-preview-notice { position:relative; display:flex; flex-wrap:wrap;
            align-items:center; gap:6px 20px; padding:8px 16px; box-sizing:border-box;
            background:Canvas; color:CanvasText; border-bottom:1px solid currentColor;
            font:13px/1.5 system-ui,sans-serif; overflow-wrap:anywhere; }
          .visual-preview-notice nav { display:flex; flex-wrap:wrap; gap:6px 16px; }
          .visual-preview-notice a { color:LinkText; text-decoration:underline; }
          .visual-preview-notice a:focus-visible { outline:2px solid currentColor; outline-offset:3px; }
        ` },
        { tag: "aside", attrs: { class: "visual-preview-notice", "aria-label": "视觉样板预览说明" }, injectTo: "body-prepend", children: `
          <strong>视觉样板 · 合成数据 · 写入禁用</strong>
          <span>主导航为固定样本；支持需求 #31、立项 #9、项目/试标/报价 #12 详情及需求编辑。其他深层接口未配置时返回 404。</span>
          <nav aria-label="视觉样板导航">
            <a href="/projects">项目主库</a>
            <a href="/todos/5">报价审核（普通）</a>
            <a href="/projects/12/signing">项目签单</a>
          </nav>
        ` },
      ];
    },
  };
}

// Intentionally standalone: never merge the normal config or load project .env.
export default defineConfig({
  envDir: false,
  plugins: [syntheticPreview(), react()],
  // Vite installs CORS before configureServer; disable its automatic OPTIONS 204.
  server: { host: "127.0.0.1", port: 4186, strictPort: true, cors: false },
});
