import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthHistory } from "./MonthHistory";
const api = vi.hoisted(() => ({ history: vi.fn() }));
vi.mock("./api", () => ({ monthApi: api }));
const result = (status: string) => ({ total: 80, items: [{ id: 1, actor_name: "操作人", kind: "ONLINE", status, submitted_at: null, valid_count: 1, error_count: 0, late: false, is_replaced: false }] });
beforeEach(() => { vi.useFakeTimers(); vi.clearAllMocks(); window.history.replaceState({}, "", "/attendance"); });
afterEach(() => { cleanup(); vi.useRealTimers(); window.history.replaceState({}, "", "/"); });
async function show() {
 const view = render(<AppProviders><MonthHistory monthId={7} navigate={() => {}} /></AppProviders>);
 await act(async () => { await Promise.resolve(); });
 return view;
}
async function advance(ms: number) { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); }
it("labels migrated effective records separately from manual submissions", async () => {
  const row = result("APPLIED").items[0];
  api.history.mockResolvedValue({ total: 2, items: [{ ...row, kind: "MIGRATION" }, { ...row, id: 2, kind: "ROSTER" }] });
  await show();
  expect(screen.getByRole("row", { name: /历史迁入/ })).toBeVisible();
  expect(screen.getByRole("row", { name: /手工填报/ })).toBeVisible();
});
it("does not poll submissions awaiting review", async () => {
 api.history.mockResolvedValue(result("PENDING_REVIEW")); await show();
 await advance(6000); expect(api.history).toHaveBeenCalledTimes(1);
});
it("polls queued imports and stops after they apply", async () => {
 api.history.mockResolvedValueOnce(result("QUEUED")).mockResolvedValue(result("APPLIED")); await show();
 await advance(2000); expect(api.history).toHaveBeenCalledTimes(2);
 await advance(6000); expect(api.history).toHaveBeenCalledTimes(2);
});
it("clears processing poll on unmount", async () => {
 api.history.mockResolvedValue(result("RUNNING")); const view = await show();
 view.unmount(); await advance(6000); expect(api.history).toHaveBeenCalledTimes(1);
});
it("restores history pagination independently of effective detail pagination", async () => {
 window.history.replaceState({}, "", "/attendance?page=2&history_page=3&month=2026-11&owner=4");
 api.history.mockResolvedValue(result("APPLIED")); await show();
 expect(api.history).toHaveBeenCalledWith(7, 40, expect.any(AbortSignal));
 expect(screen.getByTitle("3")).toHaveClass("ant-pagination-item-active");
});
