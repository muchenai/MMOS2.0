import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { SecurityEventsPage } from "./SecurityEventsPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  get.mockReset();
  sessionStorage.clear();
});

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

it("persists audit page across remounts, keeps table mounted while loading, and clamps shrunken totals", async () => {
  let releasePage2!: (value: unknown) => void;
  const page2Pending = new Promise((resolve) => { releasePage2 = resolve; });
  const row1 = { id: 1, actor_id: 1, actor_name: "第一页事件", target_user_id: null, target_user_name: "—", action: "login_succeeded", outcome: "ok", request_id: "r1", created_at: "2026-10-08T01:00:00Z" };
  const row2 = { id: 2, actor_id: 1, actor_name: "第二页事件", target_user_id: null, target_user_name: "—", action: "logout", outcome: "ok", request_id: "r2", created_at: "2026-10-08T02:00:00Z" };
  get.mockResolvedValueOnce({ data: { total: 40, items: [row1] }, response: new Response() })
    .mockImplementationOnce(() => page2Pending);
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/audit">
        <SecurityEventsPage />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("第一页事件")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  // Table remains mounted while page 2 is loading instead of unmounting into PageState.
  expect(screen.getByText("第一页事件")).toBeInTheDocument();
  releasePage2({ data: { total: 40, items: [row2] }, response: new Response() });
  expect(await screen.findByText("第二页事件")).toBeInTheDocument();
  view.unmount();

  // Remount restores persisted page 2, and shrinks back to page 1 when total drops to 5.
  get.mockResolvedValueOnce({ data: { total: 5, items: [] }, response: new Response() })
    .mockResolvedValueOnce({ data: { total: 5, items: [row1] }, response: new Response() });
  render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/audit">
        <SecurityEventsPage />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/audit/security-events", expect.objectContaining({ params: { query: { page: 2 } } })));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/audit/security-events", expect.objectContaining({ params: { query: { page: 1 } } })));
  expect(await screen.findByText("第一页事件")).toBeInTheDocument();
});
