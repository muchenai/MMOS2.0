import { afterEach, describe, expect, it, vi } from "vitest";
import {
  USER_ACTIVITY_WINDOW_MS,
  isUserRecentlyActive,
  markUserActive,
  resetUserActivityForTest,
} from "./userActivity";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  resetUserActivityForTest(Date.now());
});

describe("userActivity", () => {
  it("stays active within the 5-minute window and becomes idle afterwards", () => {
    const start = 1_700_000_000_000;
    resetUserActivityForTest(start);

    expect(isUserRecentlyActive(start)).toBe(true);
    expect(isUserRecentlyActive(start + USER_ACTIVITY_WINDOW_MS)).toBe(true);
    expect(isUserRecentlyActive(start + USER_ACTIVITY_WINDOW_MS + 1)).toBe(false);
  });

  it("refreshes activity on genuine visible user interactions", () => {
    vi.useFakeTimers();
    const start = new Date("2026-12-04T09:00:00Z").getTime();
    vi.setSystemTime(start);
    resetUserActivityForTest(start);

    vi.advanceTimersByTime(USER_ACTIVITY_WINDOW_MS + 1000);
    expect(isUserRecentlyActive()).toBe(false);

    // Non-interactive events must not mark an idle tab as active.
    window.dispatchEvent(new Event("focus"));
    window.dispatchEvent(new Event("mousemove"));
    expect(isUserRecentlyActive()).toBe(false);

    // Genuine interactions reactivate the window.
    for (const eventName of ["pointerdown", "keydown", "wheel", "touchstart", "input", "submit"]) {
      vi.advanceTimersByTime(USER_ACTIVITY_WINDOW_MS + 1000);
      expect(isUserRecentlyActive()).toBe(false);
      window.dispatchEvent(new Event(eventName));
      expect(isUserRecentlyActive()).toBe(true);
    }
  });

  it("ignores interaction events while the document is hidden", () => {
    vi.useFakeTimers();
    const start = new Date("2026-12-04T09:00:00Z").getTime();
    vi.setSystemTime(start);
    resetUserActivityForTest(start);

    vi.advanceTimersByTime(USER_ACTIVITY_WINDOW_MS + 1000);
    expect(isUserRecentlyActive()).toBe(false);

    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    window.dispatchEvent(new Event("keydown"));
    expect(isUserRecentlyActive()).toBe(false);
  });

  it("handles minor backward clock adjustments without false idle state", () => {
    const start = 1_700_000_000_000;
    markUserActive(start);
    expect(isUserRecentlyActive(start - 2000)).toBe(true);
  });
});
