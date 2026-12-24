import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { SecurityEventsPage } from "./SecurityEventsPage";
import { SECURITY_ACTION_LABELS } from "./securityActions";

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

it("maps all 19 security actions and classifies approved / CLI plan / command outcomes as success vs denied / login_failed as error", async () => {
  expect(Object.keys(SECURITY_ACTION_LABELS)).toHaveLength(19);
  const allActions = Object.keys(SECURITY_ACTION_LABELS);
  const items = allActions.map((action, index) => ({
    id: index + 1,
    actor_id: 1,
    actor_name: `actor-${action}`,
    target_user_id: null,
    target_user_name: "—",
    action,
    outcome:
      action === "cli_consent"
        ? "approved"
        : action === "cli_plan_created" || action === "cli_plan_confirmed"
          ? "550e8400-e29b-41d4-a716-446655440000"
          : action === "cli_command"
            ? "file.download"
            : action === "login_failed"
              ? "invalid_state"
              : "ok",
    request_id: "12345678-1234-1234-1234-1234567890ab",
    created_at: "2026-10-08T01:00:00Z",
  }));
  items.push({
    id: 99,
    actor_id: 2,
    actor_name: "拒绝用户",
    target_user_id: null,
    target_user_name: "—",
    action: "cli_consent",
    outcome: "denied",
    request_id: "99999999-1234-1234-1234-1234567890ab",
    created_at: "2026-10-08T01:05:00Z",
  });
  get.mockResolvedValue({ data: { total: items.length, items }, response: new Response() });
  render(<AppProviders><SecurityEventsPage /></AppProviders>);
  await screen.findByText("actor-login_started");
  for (const label of Object.values(SECURITY_ACTION_LABELS)) {
    expect(screen.getAllByText(label).length).toBeGreaterThanOrEqual(1);
  }
  const approvedRow = screen.getByText("actor-cli_consent").closest("tr")!;
  expect(within(approvedRow).getByText("已批准").closest(".ant-tag")).toHaveClass("ant-tag-success");
  const planRow = screen.getByText("actor-cli_plan_created").closest("tr")!;
  expect(within(planRow).getByText("成功").closest(".ant-tag")).toHaveClass("ant-tag-success");
  const commandRow = screen.getByText("actor-cli_command").closest("tr")!;
  expect(within(commandRow).getByText("成功").closest(".ant-tag")).toHaveClass("ant-tag-success");
  const loginFailedRow = screen.getByText("actor-login_failed").closest("tr")!;
  expect(within(loginFailedRow).getByText("未完成").closest(".ant-tag")).toHaveClass("ant-tag-error");
  const deniedRow = screen.getByText("拒绝用户").closest("tr")!;
  expect(within(deniedRow).getByText("已拒绝").closest(".ant-tag")).toHaveClass("ant-tag-error");
});

it("supports actor, action, outcome filters, refresh button, and copyable full request UUID", async () => {
  const fullUuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
  get.mockResolvedValue({
    data: {
      total: 1,
      items: [{
        id: 1,
        actor_id: 1,
        actor_name: "张三",
        target_user_id: null,
        target_user_name: "—",
        action: "cli_consent",
        outcome: "approved",
        request_id: fullUuid,
        created_at: "2026-10-08T01:00:00Z",
      }],
    },
    response: new Response(),
  });
  render(<AppProviders><SecurityEventsPage /></AppProviders>);
  expect(await screen.findByText("张三")).toBeInTheDocument();
  expect(screen.getByText(fullUuid)).toBeInTheDocument();
  expect(screen.getByLabelText(`复制追踪编号 ${fullUuid}`)).toBeInTheDocument();

  // Refresh reloads without clearing filters
  const callsBeforeRefresh = get.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(callsBeforeRefresh));

  // Filter by actor via Enter
  const actorInput = screen.getByRole("searchbox", { name: "搜索操作人" });
  fireEvent.change(actorInput, { target: { value: "张三" } });
  fireEvent.keyDown(actorInput, { key: "Enter" });
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/audit/security-events",
      expect.objectContaining({ params: { query: { page: 1, actor: "张三" } } }),
    ),
  );

  // Filter by action (search within virtualized Ant Design Select dropdown)
  const actionCombo = screen.getByRole("combobox", { name: "筛选操作类型" });
  fireEvent.mouseDown(actionCombo);
  fireEvent.change(actionCombo, { target: { value: "CLI 设备授权确认" } });
  fireEvent.click(await screen.findByText("CLI 设备授权确认", { selector: ".ant-select-item-option-content" }));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/audit/security-events",
      expect.objectContaining({ params: { query: { page: 1, actor: "张三", action: "cli_consent" } } }),
    ),
  );

  // Filter by outcome
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选操作结果" }));
  fireEvent.click(await screen.findByText("成功", { selector: ".ant-select-item-option-content" }));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/audit/security-events",
      expect.objectContaining({
        params: { query: { page: 1, actor: "张三", action: "cli_consent", outcome: "success" } },
      }),
    ),
  );
});


it("separates delegated and CLI audit queries and shows only permitted changes",async()=>{
  get.mockImplementation(async (path:string)=>({response:new Response(),data:path.endsWith("security-events")?{total:0,items:[]}:
    {total:1,can_export:false,items:[{id:8,actor_name:"操作助理",owner_name:"项目负责人",acting_mode:"PA_DELEGATED",channel:"CLI",action:"登记试标失败",label:"试标项目",
      created_at:"2026-12-19T00:01:00Z",basis:{permission:"trial_fail"},changes:[{field:"status",before:"进行中",after:"复盘中"}],deliveries:[]}]}}));
  render(<AppProviders><SecurityEventsPage/></AppProviders>);
  fireEvent.click(screen.getByRole("tab",{name:"业务操作与代操作审计"}));
  expect(await screen.findByText("操作助理")).toBeVisible();
  expect(screen.queryByRole("button",{name:/导出 CSV/})).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab",{name:"CLI 委托执行追踪"}));
  await waitFor(()=>expect(get).toHaveBeenLastCalledWith("/api/v1/audit/operations",expect.objectContaining({params:{query:expect.objectContaining({source:"CLI"})}})));
  expect(await screen.findByText("项目负责人")).toBeVisible();
});

it("AUTH-05: translates client_source to Chinese and excludes routine notifications by default with toggle", async () => {
  get.mockImplementation(async (path: string) => ({
    response: new Response(),
    data: path.endsWith("security-events")
      ? {
          total: 2,
          items: [
            { id: 10, actor_id: 1, actor_name: "网页用户", target_user_id: null, target_user_name: "—", action: "login_succeeded", outcome: "ok", client_source: "web", request_id: "r-web", created_at: "2026-12-24T01:00:00Z" },
            { id: 11, actor_id: 2, actor_name: "终端用户", target_user_id: null, target_user_name: "—", action: "cli_command", outcome: "ok", client_source: "cli", request_id: "r-cli", created_at: "2026-12-24T01:01:00Z" },
          ],
        }
      : {
          total: 1,
          can_export: false,
          items: [{
            id: 9,
            actor_name: "系统",
            owner_name: "系统",
            acting_mode: "SELF",
            channel: "SYSTEM",
            action: "project_training.notification",
            label: "training_notification #7",
            created_at: "2026-12-24T01:00:00Z",
            basis: {},
            changes: [],
            deliveries: [],
          }],
        },
  }));
  render(<AppProviders><SecurityEventsPage /></AppProviders>);
  expect(await screen.findByText("网页端")).toBeInTheDocument();
  expect(screen.getByText("命令行")).toBeInTheDocument();
  expect(screen.queryByText(/^web$/i)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "业务操作与代操作审计" }));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/audit/operations",
      expect.objectContaining({
        params: { query: expect.objectContaining({ source: "AUDIT", exclude_routine_notifications: true }) },
      }),
    ),
  );
  // Client-side fallback also translates any raw legacy strings
  expect(await screen.findByText("发送培训定时通知")).toBeInTheDocument();
  expect(screen.getByText("培训通知 #7")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("switch", { name: "显示定时通知" }));
  await waitFor(() => {
    const lastCall = get.mock.calls.at(-1);
    expect(lastCall?.[0]).toBe("/api/v1/audit/operations");
    expect(lastCall?.[1]?.params?.query?.exclude_routine_notifications).toBeUndefined();
  });
});
