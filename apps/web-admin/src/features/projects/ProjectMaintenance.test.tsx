import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMaintenance } from "./ProjectMaintenance";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const failed = { id: 3, kind: "MAINTENANCE_NOTICE", status: "FAILED", error_code: "MAINTENANCE_PROCESSING_FAILED", attempts: 3, created_at: "2026-10-23T10:00:00+08:00", actor_name: "PMO", payload: { reason: "客户调整排期", action: "PAUSE" }, can_retry: true };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ items: [failed] })); post.mockResolvedValue(ok({ items: [] })); });
const mount = () => render(<AppProviders><ProjectMaintenance projectId={7} projectVersion={4} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);

it("shows saved maintenance and retries only its failed followup", async () => {
  mount();
  expect(await screen.findByText("状态维护已保存，暂停通知暂未送达。")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "重试处理" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/maintenance/{event_id}/retry", expect.objectContaining({ params: { path: { project_id: 7, event_id: 3 } } })));
});
it("does not offer retry without current scoped permission", async () => {
  get.mockResolvedValue(ok({ items: [{ ...failed, can_retry: false }] }));
  mount();
  await screen.findByText("状态维护已保存，暂停通知暂未送达。");
  expect(screen.queryByRole("button", { name: "重试处理" })).not.toBeInTheDocument();
});
