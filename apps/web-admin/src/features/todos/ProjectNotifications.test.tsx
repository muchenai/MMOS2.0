import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities } from "../../test/fixtures";
import { ProjectNotifications } from "./ProjectNotifications";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });

it("lets the actual PM read and acknowledge a preparation notice without PMO notification permission", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("capabilities")
    ? { ...legacyCapabilities, can_view_projects: true, can_view_own_project_notifications: true }
    : { count: 1, unread_count: 1, items: [{ id: 8, project_id: 12, project_name: "新项目", event: "QUOTE_READY", reason: "请准备两表链接", actor_name: "PMO", created_at: "2026-10-23T02:00:00Z", is_read: false }] }));
  post.mockResolvedValue(ok({ ok: true }));
  render(<AppProviders><ProjectNotifications navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("报价完成，准备启动")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "标记已读" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/project-notifications/{notification_id}/read", { params: { path: { notification_id: 8 } } }));
});
