import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { setImmediate } from "node:timers/promises";
import { afterAll, afterEach } from "vitest";

configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
  if (typeof window !== "undefined") {
    window.sessionStorage?.clear();
  }
});

// React schedules passive effects via setImmediate. Let queued callbacks finish
// after the final cleanup, while the jsdom window still exists.
afterAll(async () => {
  await setImmediate();
});

// jsdom 没有布局引擎；实际尺寸与窄屏溢出由 Playwright 验证。
class TestResizeObserver implements ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver = TestResizeObserver;
if (typeof window !== "undefined") {
  const computedStyle = window.getComputedStyle.bind(window);
  window.getComputedStyle = (element) => computedStyle(element);

  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}
