import { afterEach, expect, it } from "vitest";
import { clearMonthDetailFilters, monthQueryId } from "./navigation";

afterEach(() => window.history.replaceState({}, "", "/"));

it("resets both list pages when changing owner or month", () => {
  window.history.replaceState({}, "", "/attendance?owner=3&month=2026-11&history_page=9&page=3&search=test&target_type=PROJECT&target_id=5");
  clearMonthDetailFilters();
  expect(new URLSearchParams(window.location.search).has("history_page")).toBe(false);
  expect(new URLSearchParams(window.location.search).has("page")).toBe(false);
  expect(new URLSearchParams(window.location.search).get("owner")).toBe("3");
});

it.each(["-1", "Infinity", "1.5", "1e3", "9007199254740992"])("rejects malformed numeric parameter %s", value => {
  window.history.replaceState({}, "", `/attendance?page=${value}`);
  expect(monthQueryId("page")).toBeUndefined();
});
