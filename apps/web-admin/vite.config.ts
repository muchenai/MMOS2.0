import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// 保留浏览器 Host，使 Django 的同源 CSRF 检查与真实入口一致。
const backendProxy = {
  target: process.env.ERP_API_PROXY ?? "http://127.0.0.1:8080",
  changeOrigin: false,
};

export default defineConfig({
  plugins: [react()],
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
    port: 5173,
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
    // Ant Design/jsdom 集成测试限制本机资源并发，保留文件并行和默认超时。
    maxWorkers: 2,
  },
});
