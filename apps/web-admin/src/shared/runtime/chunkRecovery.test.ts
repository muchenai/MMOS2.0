import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearChunkReloadGuard,
  isChunkLoadError,
  PRELOAD_RELOAD_COOLDOWN_MS,
  PRELOAD_RELOAD_STORAGE_KEY,
  registerPreloadErrorHandler,
} from "./chunkRecovery";

describe("chunkRecovery", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("identifies dynamic import and chunk load errors only", () => {
    expect(isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: /assets/Foo.js"))).toBe(true);
    expect(isChunkLoadError(new Error("Importing a module script failed."))).toBe(true);
    expect(isChunkLoadError(new Error("Loading chunk 42 failed."))).toBe(true);
    expect(isChunkLoadError(new Error("Unable to preload CSS for /assets/app.css"))).toBe(true);
    const namedError = new Error("network timeout");
    namedError.name = "ChunkLoadError";
    expect(isChunkLoadError(namedError)).toBe(true);

    expect(isChunkLoadError(new Error("Cannot read properties of undefined"))).toBe(false);
    expect(isChunkLoadError(null)).toBe(false);
  });

  it("reloads once on vite:preloadError and prevents infinite loops within cooldown", () => {
    let currentTime = 1_000_000;
    const reload = vi.fn();
    const unregister = registerPreloadErrorHandler({
      storage: window.sessionStorage,
      locationKey: "/hr/people",
      now: currentTime,
      reload,
    });

    const firstEvent = new Event("vite:preloadError", { cancelable: true });
    window.dispatchEvent(firstEvent);
    expect(firstEvent.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem(PRELOAD_RELOAD_STORAGE_KEY)).toContain("/hr/people");

    // A second preload failure within cooldown must not trigger another reload.
    const secondEvent = new Event("vite:preloadError", { cancelable: true });
    window.dispatchEvent(secondEvent);
    expect(secondEvent.defaultPrevented).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
    unregister();

    // Clearing guard after a healthy render allows recovery on a future deploy.
    clearChunkReloadGuard(window.sessionStorage);
    currentTime += 1000;
    const reRegistered = registerPreloadErrorHandler({
      storage: window.sessionStorage,
      locationKey: "/hr/people",
      now: currentTime,
      reload,
    });
    const thirdEvent = new Event("vite:preloadError", { cancelable: true });
    window.dispatchEvent(thirdEvent);
    expect(thirdEvent.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
    reRegistered();

    // Once cooldown expires, auto-reload becomes eligible again even without manual cleanup.
    const expiredCleanup = registerPreloadErrorHandler({
      storage: window.sessionStorage,
      locationKey: "/hr/people",
      now: currentTime + PRELOAD_RELOAD_COOLDOWN_MS + 1,
      reload,
    });
    const fourthEvent = new Event("vite:preloadError", { cancelable: true });
    window.dispatchEvent(fourthEvent);
    expect(fourthEvent.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledTimes(3);
    expiredCleanup();
  });
});
