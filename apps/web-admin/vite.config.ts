import { fileURLToPath } from 'node:url';
import { runtimeMetadata } from "./build/runtimeMetadata";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// 保留浏览器 Host，使 Django 的同源 CSRF 检查与真实入口一致。
const backendProxy = {
  target: process.env.ERP_API_PROXY ?? "http://127.0.0.1:8080",
  changeOrigin: false,
};

const buildMetadata = runtimeMetadata({ cwd: process.cwd(), releaseRevision: process.env.MMOS_RELEASE_REVISION });

export default defineConfig({
  define: { __MMOS_BUILD__: JSON.stringify(buildMetadata) },
  plugins: [react(), {
    name: "mmos-runtime-version",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "runtime-version.json", source: JSON.stringify(buildMetadata) + "\n" });
    },
  }],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id))
            return "react-runtime";
          if (id.includes("/node_modules/@ant-design/"))
            return "design-runtime";
        },
      },
    },
  },
  server: {
    host: "localhost",
    port: 4175,
    strictPort: true,
    proxy: {
      "/api": backendProxy,
      "/admin": backendProxy,
      "/static": backendProxy,
      "/health": backendProxy,
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    reporters: ["default"],
    maxWorkers: 2,
    testTimeout: 15_000,
  },

  resolve: {
    alias: {
      '@hi-ui/schema-types': fileURLToPath(new URL('./.local-context/hiui-design/examples/host-integration/src/shims/schema-types-empty.js', import.meta.url)),
    }
  }
});
