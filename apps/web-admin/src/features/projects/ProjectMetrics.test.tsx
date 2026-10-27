import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "./ProjectMetrics";
import { projectMetricsFixture } from "../../test/projectMetricsFixture";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { get.mockReset(); get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture : { count: 0, items: [] })); });
const mount = () => render(<AppProviders><ProjectMetrics projectId={7} navigate={vi.fn()} onDocuments={vi.fn()} /></AppProviders>);
it("shows zero and explains missing values while records use the same current source", async () => {
  mount();
  expect(await screen.findByText("内部产量")).toBeVisible();
  expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  expect(screen.getAllByText("源表字段缺失或数值不完整").length).toBeGreaterThan(0);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/output-records", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ logical_source_id: "source-1", date_from: "2026-10-01", date_to: "2026-10-31" }) } })));
  expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "月度出勤" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(true));
});
it("does not request denied output or attendance details", async () => {
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  mount();
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
  expect(screen.getByText("无权查看出勤数据")).toBeVisible();
  expect(screen.queryByRole("button", { name: "手动同步产出" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});
it("clears loaded metrics when authority is revoked", async () => {
  mount(); await screen.findByText("内部产量");
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("无权查看产出数据");
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
});
