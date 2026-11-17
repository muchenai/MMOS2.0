import { legacyCapabilities, projectFixture } from "../test/fixtures";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { AppProviders } from "./AppProviders";

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));
vi.mock("../shared/api/client", () => ({
  erpApi: { GET: get, POST: post, PATCH: patch },
  AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));
const ok = (data: unknown) => ({ data, response: new Response() });
const capabilities = {
  ...legacyCapabilities,
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 1,
};
const project = {
  ...projectFixture,
  can_update_progress: true, can_view_history: true,
  project_id: 1,
  project_code: "AC202609170001",
  project_name: "语音项目",
  requirement_id: 1,
  requirement_name: "语音需求",
  purpose: "试标",
  customer_id: 1,
  customer_name: "客户甲",
  pm_id: 1,
  pm_name: "张三",
  parent: { project_code: "P001", project_name: "父项目" },
  remarks: "内部备注",
  management_document_url: "",
  key_progress: "进行中",
  business_type: "语音",
  confidentiality_level: "L2",
  terminal: "", customer_manager: "", project_tag: "", risk_level: null,
  pa_ids: [], qa_lead_ids: [], pa_people: [], qa_lead_people: [], deputy_pm_id: null, mentor_pm_id: null,
  pa_name: "", qa_lead_name: "", deputy_pm_name: "", mentor_pm_name: "",
  started_on: null,
  ended_on: null,
  status: "WAITING_TRIAL",
  version: 1,
  created_at: "2026-09-17T00:00:00Z",
  updated_at: "2026-09-17T00:00:00Z",
  can_edit: true,
  can_reassign: false,
  can_void: false,
};
const history = {
  statuses: [],
  operations: [],
  application: {
    id: 1,
    actor_id: 1,
    created_at: "2026-09-17T00:00:00Z",
    source: "ERP_WEB",
    snapshot: {
      project_name: "语音项目",
      requirement_id: 1,
      purpose: "试标",
      pm_id: 1,
      parent_id: null,
      remarks: "",
      management_document_url: "",
      key_progress: "",
      started_on: null,
      ended_on: null,
      requirement: {
        id: 1,
        version: 1,
        name: "语音需求",
        customer_id: 1,
        business_type: "语音",
        confidentiality_level: "内部",
        status: "ACTIVE",
      },
    },
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/projects/1");
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("iam/session"))
      return ok({
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "张三",
          employee_no: "E001",
          permissions: [],
        },
      });
    if (path.endsWith("capabilities")) return ok(capabilities);
    if (path.endsWith("/settlement-summary")) return ok({ project_id: 1, project_status: "WAITING_TRIAL", project_version: 1, acceptance_summary: "无验收批次", invoice_status: "HIDDEN", receipt_status: "HIDDEN", accepted_amount: null, invoiced_amount: null, received_amount: null, outstanding_amount: null, overdue_amount: null, unallocated_amount: null, batches: [], can_view_finance: false, can_create_acceptance: false, lifecycle_actions: [] });
    if (path.endsWith("/history")) return ok(history);
    if (path.endsWith("/personnel")) return ok([]);
    if (path.endsWith("{project_id}")) return ok(project);
    return ok({ count: 0, items: [] });
  });
});
function mount() {
  return render(
    <AppProviders>
      <App />
    </AppProviders>,
  );
}

const findPageButton = (name: string | RegExp) =>
  screen.findByRole("button", { name }, { timeout: 10_000 });
const PROJECT_PAGE_TEST_TIMEOUT = 60_000;

it("PM detail exposes editable basics and scoped role options without privileged options", async () => {
  mount();
  expect(
    (await screen.findAllByText("AC202609170001", {}, { timeout: 5_000 }))[0],
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑资料" }));
  expect(screen.getByLabelText("备注")).toBeInTheDocument();
  expect(screen.getByLabelText("管理文档")).toBeInTheDocument();
  expect(screen.getByLabelText("关键进展")).toBeInTheDocument();
  expect(screen.getByLabelText("项目名称")).toBeInTheDocument();
  expect(screen.queryByLabelText("用途")).not.toBeInTheDocument();
  for (const label of ["PA", "QA 负责人", "代理 PM", "带教 PM"])
    expect(screen.getByRole("combobox", { name: label })).toBeInTheDocument();
  expect(
    get.mock.calls.some(([path]) => String(path).includes("options/")),
  ).toBe(false);
}, PROJECT_PAGE_TEST_TIMEOUT);

it("409 preserves current edits and requires explicit refresh without automatic overwrite", async () => {
  patch.mockResolvedValue({
    error: { detail: "版本冲突" },
    response: new Response(null, { status: 409 }),
  });
  mount();
  fireEvent.click(await findPageButton("编辑资料"));
  fireEvent.change(screen.getByLabelText("备注"), {
    target: { value: "我的新备注" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存项目" }));
  expect(
    await screen.findByText(/版本冲突/),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("备注")).toHaveValue("我的新备注");
  expect(patch).toHaveBeenCalledTimes(1);
  expect(patch.mock.calls[0][1].body).toEqual({
    version: 1,
    remarks: "我的新备注",
  });
}, PROJECT_PAGE_TEST_TIMEOUT);

it.each([403, 404])(
  "clears sensitive detail when save returns %s",
  async (status) => {
    patch.mockResolvedValue({
      error: { detail: "不可访问" },
      response: new Response(null, { status }),
    });
    mount();
    fireEvent.click(await findPageButton("编辑资料"));
    fireEvent.change(screen.getByLabelText("备注"), {
      target: { value: "触发真实保存请求的修改" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存项目" }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    expect(patch.mock.calls[0][1].body).toEqual({ version: 1, remarks: "触发真实保存请求的修改" });
    await waitFor(() =>
      expect(screen.queryAllByText("AC202609170001")).toHaveLength(0),
    );
    expect(screen.queryByDisplayValue("内部备注")).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue("触发真实保存请求的修改")).not.toBeInTheDocument();
  },
  PROJECT_PAGE_TEST_TIMEOUT,
);

it("requirements exposes all confirmed optional field groups", async () => {
  window.history.replaceState(null, "", "/requirements/new");
  const base = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) =>
    path.endsWith("capabilities")
      ? Promise.resolve(ok({ ...capabilities, manage_all_projects: true, can_direct_create_project: true }))
      : base(path, ...args),
  );
  mount();
  for (const label of [
    "需求名称",
    "业务标签",
    "领域知识",
    "语言要求",
    "工具能力",
    "需求截止时间",
    "人员画像",
    "需求人数",
    "人员级别",
    "期望城市",
    "资源开始日期",
    "资源结束日期",
    "接受兼职",
    "每日工时要求",
    "规则文档",
    "效率目标",
    "准确率目标",
  ])
    expect((await screen.findAllByText(label, { exact: true })).length).toBeGreaterThan(0);
}, PROJECT_PAGE_TEST_TIMEOUT);

it("separate administrative capabilities expose personnel and linking without PMO options", async () => {
  window.history.replaceState(null, "", "/people");
  const base = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) =>
    path.endsWith("capabilities")
      ? Promise.resolve(
          ok({
            ...capabilities,
            can_view_projects: false,
            manage_people: true,
            manage_person_links: true,
          }),
        )
      : base(path, ...args),
  );
  post.mockResolvedValue(
    ok({
      person_id: 4,
      name: "李四",
      employee_no: "E004",
      status: "ACTIVE",
      person_type: "INTERNAL",
    }),
  );
  mount();
  fireEvent.click(await findPageButton("新建人员"));
  fireEvent.change(screen.getByLabelText("员工编号"), {
    target: { value: "E004" },
  });
  fireEvent.change(screen.getByLabelText("姓名"), {
    target: { value: "李四" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存人员" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith("/api/v1/hr/people", {
      body: { employee_no: "E004", name: "李四", status: "ACTIVE" },
    }),
  );
  expect(
    get.mock.calls.some(([path]) =>
      String(path).includes("annotation-projects/options"),
    ),
  ).toBe(false);
}, PROJECT_PAGE_TEST_TIMEOUT);

it("create retries identical content with the same idempotency key", async () => {
  window.history.replaceState(null, "", "/projects/new");
  const base = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) => {
    if (path.endsWith("capabilities"))
      return Promise.resolve(
        ok({ ...capabilities, manage_all_projects: true, can_direct_create_project: true }),
      );
    if (path.endsWith("/requirements"))
      return Promise.resolve(
        ok({ count: 1, items: [{ id: 7, name: "需求选项" }] }),
      );
    if (path.endsWith("options/people"))
      return Promise.resolve(
        ok({ count: 1, items: [{ id: 8, label: "PM选项" }] }),
      );
    return base(path, ...args);
  });
  post
    .mockRejectedValueOnce(new Error("网络连接中断"))
    .mockResolvedValueOnce(ok(project));
  mount();
  fireEvent.change(await screen.findByLabelText("项目名称", {}, { timeout: 15_000 }), {
    target: { value: "新语音项目" },
  });
  fireEvent.change(screen.getByLabelText("用途"), {
    target: { value: "客户试标" },
  });
  fireEvent.mouseDown(screen.getByLabelText("来源需求"));
  fireEvent.click(await screen.findByText("需求选项"));
  fireEvent.mouseDown(screen.getByLabelText("项目 PM"));
  fireEvent.click(await screen.findByText("PM选项"));
  fireEvent.click(screen.getByRole("button", { name: "创建项目" }));
  expect(await screen.findByText("网络连接中断")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "创建项目" }));
  expect((await screen.findAllByText("AC202609170001"))[0]).toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(2);
  expect(post.mock.calls[0][1].body).toEqual(post.mock.calls[1][1].body);
  expect(post.mock.calls[0][1].body).toMatchObject({
    project_name: "新语音项目",
    purpose: "客户试标",
    requirement_id: 7,
    pm_id: 8,
    idempotency_key: expect.any(String),
  });
}, 60_000);

it("history renders server action names and before/after values as Chinese labels", async () => {
  window.history.replaceState(null, "", "/projects/1/history");
  const base = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) =>
    path.endsWith("/history")
      ? Promise.resolve(
          ok({
            ...history,
            operations: [
              {
                id: 1,
                actor_id: 1,
                action: "project.updated",
                before: { key_progress: "未开始", pa_ids: [1], pa_people: [{ id: 1, name: "同名人员", employee_no: "E001" }] },
                after: { key_progress: "已交付", pa_ids: [2], pa_people: [{ id: 2, name: "同名人员", employee_no: "E002" }] },
                reason: "日常更新",
                created_at: "2026-09-17T00:00:00Z",
              },
            ],
          }),
        )
      : base(path, ...args),
  );
  mount();
  expect(await screen.findByText("修改项目", {}, { timeout: 10_000 })).toBeInTheDocument();
  expect(screen.getByText("关键进展：未开始 → 已交付")).toBeInTheDocument();
  expect(screen.getByText("PA：同名人员 · E001 → 同名人员 · E002")).toBeInTheDocument();
}, PROJECT_PAGE_TEST_TIMEOUT);

it("reassign reloads the detail and clears access if the refreshed request is denied", async () => {
  const base = get.getMockImplementation()!;
  let reassigned = false;
  get.mockImplementation((path: string, ...args: unknown[]) => {
    if (path.endsWith("capabilities"))
      return Promise.resolve(
        ok({ ...capabilities, manage_all_projects: true, can_direct_create_project: true }),
      );
    if (path.endsWith("{project_id}"))
      return Promise.resolve(
        reassigned
          ? {
              error: { detail: "失去访问" },
              response: new Response(null, { status: 404 }),
            }
          : ok({ ...project, can_reassign: true }),
      );
    if (path.endsWith("options/people"))
      return Promise.resolve(
        ok({ count: 1, items: [{ id: 8, label: "新PM选项" }] }),
      );
    return base(path, ...args);
  });
  post.mockImplementation(async () => {
    reassigned = true;
    return ok({ ...project, pm_id: 8, pm_name: "李四", version: 2 });
  });
  mount();
  fireEvent.click(await findPageButton("更多操作"));
  fireEvent.click(await screen.findByRole("menuitem", { name: "改派 PM" }));
  fireEvent.mouseDown(screen.getByLabelText("新 PM"));
  fireEvent.click(await screen.findByText("新PM选项"));
  fireEvent.change(screen.getByLabelText("改派原因"), {
    target: { value: "项目交接" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认改派" }));
  expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
  expect(screen.queryByText("AC202609170001")).not.toBeInTheDocument();
  expect(post.mock.calls[0][1].body).toEqual({
    version: 1,
    pm_id: 8,
    reason: "项目交接",
  });
}, PROJECT_PAGE_TEST_TIMEOUT);

it("a delayed project response cannot restore data after navigation", async () => {
  const base = get.getMockImplementation()!;
  let resolve: (value: ReturnType<typeof ok>) => void = () => undefined;
  get.mockImplementation((path: string, ...args: unknown[]) =>
    path.endsWith("{project_id}")
      ? new Promise((done) => {
          resolve = done;
        })
      : base(path, ...args),
  );
  mount();
  await waitFor(() =>
    expect(
      get.mock.calls.some(([path]) => String(path).endsWith("{project_id}")),
    ).toBe(true),
  );
  act(() => {
    window.history.pushState(null, "", "/account");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await act(async () => resolve(ok(project)));
  expect(screen.queryByText("AC202609170001")).not.toBeInTheDocument();
  expect(screen.queryByText("内部备注")).not.toBeInTheDocument();
}, PROJECT_PAGE_TEST_TIMEOUT);

it("lifecycle permission loss clears the entire parent project detail", async () => {
  const base = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, ...args: unknown[]) => {
    const response = await base(path, ...args);
    return path.endsWith("{project_id}") ? ok({ ...response.data, status: "OPERATING", flow_revision: 7, version: 7, lifecycle_actions: ["PAUSE"] }) : response;
  });
  post.mockResolvedValue({ error: { detail: "失去项目权限" }, response: new Response(null, { status: 403 }) });
  mount();
  await findPageButton("更多操作");
  fireEvent.click(screen.getByRole("tab", { name: /生命周期与风险/ }));
  expect(screen.getByText("内部备注")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "项目暂停" }));
  fireEvent.change(screen.getByLabelText("暂停原因"), { target: { value: "等待客户确认" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await screen.findByText(/已清除页面资料/);
  expect(screen.queryByText("AC202609170001")).not.toBeInTheDocument();
  expect(screen.queryByText("内部备注")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更多操作" })).not.toBeInTheDocument();
  expect(screen.queryByRole("menuitem", { name: "项目暂停" })).not.toBeInTheDocument();
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/delivery-action"), expect.objectContaining({ body: {
    action: "PAUSE", version: 7, reason: "等待客户确认", internal_approval_url: "", customer_confirmation_url: "",
    archive_url: "", scope_complete: false, project_plan: "", idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/),
  } }));
}, PROJECT_PAGE_TEST_TIMEOUT);

it("overview loads stage history but defers settlement data until its section is selected", async () => {
  mount();
  await screen.findAllByText("AC202609170001");
  await waitFor(() => expect(get.mock.calls.some(([path]) => String(path).endsWith("/history"))).toBe(true));
  expect(screen.getByRole("navigation", { name: "项目状态节点" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).endsWith("/settlement-summary"))).toBe(false);
  expect(screen.queryByText("创建申请快照")).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "阶段资料" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "开票与回款" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "状态记录" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => String(path).endsWith("/history"))).toBe(true));
  expect(window.location.pathname).toBe("/projects/1/history");
  expect(await screen.findByText("创建申请快照")).toBeInTheDocument();
  expect(screen.queryByText("原 PM 人员编号")).not.toBeInTheDocument();
}, PROJECT_PAGE_TEST_TIMEOUT);

it("a direct finance URL without object financial permission never loads financial records", async () => {
  window.history.replaceState(null, "", "/projects/1/finance");
  mount();
  await screen.findAllByText("AC202609170001");
  expect(screen.queryByRole("tab", { name: "开票与回款" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).includes("/settlement"))).toBe(false);
}, PROJECT_PAGE_TEST_TIMEOUT);

// Warm the lazy module transform; browser tests cover the real loading boundary.
beforeAll(async () => { await import("../pages/requirement-create"); }, 60000);
