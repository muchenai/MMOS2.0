import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { SecurityEventsPage } from "./SecurityEventsPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("displays authorized actor and target names with a system fallback", async () => {
  get.mockResolvedValue({ data: { total: 2, items: [
    { id: 1, actor_id: 10001, actor_name: "管理员姓名", target_user_id: 10002,
      target_user_name: "员工姓名", action: "access_provisioned", outcome: "ok",
      request_id: null, created_at: "2026-10-08T01:00:00Z" },
    { id: 2, actor_id: null, actor_name: "系统/未认证", target_user_id: null,
      target_user_name: "—", action: "login_failed", outcome: "invalid",
      request_id: null, created_at: "2026-10-08T01:01:00Z" },
  ] }, response: new Response() });
  render(<AppProviders><SecurityEventsPage /></AppProviders>);
  expect(await screen.findByText("管理员姓名")).toBeInTheDocument();
  expect(screen.getByText("员工姓名")).toBeInTheDocument();
  expect(screen.getByText("系统/未认证")).toBeInTheDocument();
  expect(screen.queryByText("10001")).not.toBeInTheDocument();
  expect(screen.queryByText(/用户 ID|操作人 ID/)).not.toBeInTheDocument();
});
