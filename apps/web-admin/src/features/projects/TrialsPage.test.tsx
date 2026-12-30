import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { fillDateInput } from "../../test/dateInput";
import { legacyCapabilities } from "../../test/fixtures";
import { Suspense } from "react";
import { ConfigProvider } from "antd";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppRoutes } from "../../app/AppRoutes";
import type { Capabilities } from "./api";
import { TrialDetail, TrialsList } from "./TrialsPage";
import { loadTrialList } from "./trialListFilters";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

vi.mock("../recruitment/RecruitmentEntry", () => ({ RecruitmentEntry: () => <button>招聘提报</button> }));

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: (path: string, ...args: unknown[]) =>
    path.endsWith("/trials/summary")
      ? Promise.resolve({ data: { in_progress: 1, retrospective: 0, succeeded: 0, failed: 0 }, response: new Response() })
      : get(path, ...args), POST: post, PATCH: patch },
}));

const ok = (data: unknown) => ({ data, response: new Response() });
const trialItem = {
  trial_id: 8,
  project_id: 12,
  project_code: "AC202609240012",
  project_name: "合成试标项目",
  status: "IN_PROGRESS",
  project_status: "TRIAL",
  result: "",
  started_at: "2026-09-24T08:00:00Z",
  updated_at: "2026-09-24T09:00:00Z",
  version: 1,
  can_record_result: true,
  can_record_failure: true,
  can_complete_retrospective: false,
};
const trial = {
  trial_id: 8,
  project_id: 12,
  project_code: "AC202609240012",
  project_name: "合成试标项目",
  status: "FAILED",
  project_status: "ENDED",
  can_record_result: false,
  can_record_failure: false,
  can_correct_failure: false,
  can_start_retrospective: false,
  can_complete_retrospective: false,
  result: "FAILURE",
  started_at: "2026-09-24T08:00:00Z",
  first_result_at: "2026-09-24T09:00:00Z",
  retrospective_completed_at: "2026-09-24T10:00:00Z",
  failure_reason: "准确率不足",
  retrospective_content: "增加样本预检",
  lessons_learned: "先核对样本难度",
  improvement_actions: "扩充训练样本",
  material_url: "https://example.com/trial-report",
  version: 2,
  revisions: [
    {
      revision: 1,
      result: "SUCCESS",
      failure_reason: "",
      lessons_learned: "",
      improvement_actions: "",
      material_url: "",
      is_correction: false,
      reason: "首次登记",
      recorded_by_id: 7,
      recorded_at: "2026-09-24T09:00:00Z",
    },
    {
      revision: 2,
      result: "FAILURE",
      failure_reason: "准确率不足",
      lessons_learned: "先核对样本难度",
      improvement_actions: "扩充训练样本",
      material_url: "https://example.com/trial-report",
      is_correction: true,
      reason: "复核后更正",
      recorded_by_id: 8,
      recorded_at: "2026-09-24T09:30:00Z",
    },
  ],
};
const capabilities: Capabilities = {
  ...legacyCapabilities,
  can_direct_create_project: false,
  can_view_projects: true,
  can_edit_projects: false,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

beforeEach(() => {
  sessionStorage.clear();
  vi.resetAllMocks();
  get.mockResolvedValue(ok({ count: 1, items: [trialItem] }));
});

it("omits the result column while retaining trial status and result actions", async () => {
  render(<TrialsList navigate={vi.fn()} />);

  await screen.findByRole("button", { name: "合成试标项目" });
  expect(screen.queryByRole("heading", { name: "试标管理" })).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "结果" })).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "试标状态" })).toBeInTheDocument();
  expect(within(screen.getByRole("row", { name: /合成试标项目/ })).getByRole("button", { name: "试标成功" })).toBeInTheDocument();
});

it("clears retired trial and project filters from old sessions", async () => {
  sessionStorage.setItem("trial-list-filters", JSON.stringify({
    status: "PENDING_PMO_CONFIRM", filters: { project_status: "TRIAL_FAILURE_REVIEW,ENDED" },
  }));
  render(<TrialsList navigate={vi.fn()} />);
  await screen.findByText("合成试标项目");
  expect(screen.queryByRole("tab", { name: "外因待确认" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20, project_status: "ENDED" } } }));
});

it("ends an external trial failure in one registration without a second decision", async () => {
  const active = { ...trialItem, flow_revision: 7, revisions: [], can_record_failure_review: true };
  const ended = {
    ...active, status: "FAILED", result: "FAILURE", project_status: "ENDED", version: 2,
    can_record_result: false, can_record_failure: false, can_record_failure_review: false,
    failure_flow: "DIRECT", failure_category: "EXTERNAL_NO_REVIEW", failure_reason: "客户取消需求",
    responsibility: "客户侧", confirmation_round: 0, evidence_text: "客户书面通知", evidence_url: "https://example.com/notice",
  };
  get.mockResolvedValueOnce(ok(active)).mockResolvedValue(ok(ended));
  post.mockResolvedValue(ok(ended));
  const navigate = vi.fn();
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <TrialDetail id={12} navigate={navigate} canViewQuotation />
  </ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "试标失败" }));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "试标失败原因" }));
  fireEvent.click(await screen.findByText("客户取消需求"));
  await waitFor(() => expect(screen.getByLabelText("佐证说明")).toBeVisible());
  fireEvent.change(screen.getByLabelText("佐证说明"), { target: { value: "客户书面通知" } });
  fireEvent.change(screen.getByLabelText("佐证链接"), { target: { value: "https://example.com/notice" } });
  expect(screen.queryByLabelText("复盘资料链接")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  expect(await screen.findByText("试标失败已结束")).toBeVisible();
  expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: expect.objectContaining({
      result: "FAILURE", failure_reason_code: "CLIENT_CANCELLED", responsibility_code: "CLIENT",
      evidence_url: "https://example.com/notice", evidence_text: "客户书面通知", material_url: "",
    }) }));
  await waitFor(() => expect(screen.getByText("客户取消需求")).toBeVisible());
  expect(screen.getByText("客户侧")).toBeVisible();
  expect(screen.getByText("客户书面通知")).toBeVisible();
  expect(screen.getByRole("link", { name: "查看佐证" })).toHaveAttribute("href", "https://example.com/notice");
  expect(screen.getByText("外部原因")).toBeVisible();
  expect(screen.getByText("操作留痕")).toBeVisible();
  for (const label of ["外因待确认", "审批进度", "历史审批", "确认外因", "补交复盘", "补证重提", "撤回登记", "招聘提报"])
    expect(screen.queryByText(label)).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it("keeps previous approval rounds accessible as read-only history", async () => {
  get.mockResolvedValueOnce(ok({ ...trial, flow_revision: 7, confirmation_round: 1,
    failure_flow: "FULL", failure_category: "EXTERNAL_NO_REVIEW", failure_reason: "客户取消需求",
    revisions: [{ ...trial.revisions[1], action: "EXTERNAL_CLOSED" }],
  })).mockResolvedValue(ok({ items: [] }));
  render(<TrialDetail id={12} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByText("历史审批"));
  await screen.findByText("暂无审批记录");
  expect(get).toHaveBeenCalledWith("/api/v1/approvals/progress",
    expect.objectContaining({ params: { query: { kind: "TRIAL_FAILURE_CONFIRM", object_id: 8 } } }));
  fireEvent.click(screen.getByRole("tab", { name: /结果历史/ }));
  expect(await screen.findByText("外因流程调整，试标结束")).toBeVisible();
  for (const label of ["确认外因", "驳回外因", "撤回登记", "补证重提"])
    expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("opens the returned project's quotation page after a successful result survives a filter change", async () => {
  const navigate = vi.fn();
  let finish: ((result: ReturnType<typeof ok>) => void) | undefined;
  let committed = false;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  get.mockImplementation((path, config) => Promise.resolve(ok(path.endsWith("/quotation-context") ? { project_id: 15 } : { count: 1, items:
    config.params.query.status === "SUCCEEDED"
      ? committed ? [{ ...trialItem, status: "SUCCEEDED", result: "SUCCESS", can_record_result: false }] : []
      : [trialItem],
  })));
  render(<TrialsList navigate={navigate} canViewQuotation />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("tab", { name: "试标成功" }));
  await screen.findByText("没有符合条件的试标");
  expect(navigate).not.toHaveBeenCalled();
  await act(async () => { committed = true; finish?.(ok({ ...trialItem, project_id: 15, status: "SUCCEEDED", result: "SUCCESS" })); });
  await waitFor(() => expect(navigate).toHaveBeenCalledExactlyOnceWith("/quotations/15"));
});

it("stays on trial management when result submission fails", async () => {
  const navigate = vi.fn();
  post.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  render(<TrialsList navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  expect(post).not.toHaveBeenCalled();
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  expect(await screen.findByText(/版本冲突/)).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it.each([
  ["WAITING_QUOTE", false],
  ["WAITING_START", true],
  ["OPERATING", true],
] as const)("stays on trials for %s without forcing documentation or quotation", async (project_status, canViewQuotation) => {
  const navigate = vi.fn();
  let passed = false;
  const active = { ...trialItem, quotation_timing: project_status === "OPERATING" ? "DEFERRED_BEFORE_ACCEPTANCE" : "BEFORE_START" };
  const success = { ...active, result: "SUCCESS", status: "SUCCEEDED", project_status, can_record_result: false, can_record_failure: false };
  get.mockImplementation(() => Promise.resolve(ok({ count: 1, items: [passed ? success : active] })));
  post.mockImplementation(() => { passed = true; return Promise.resolve(ok(success)); });
  render(<TrialsList navigate={navigate} canViewQuotation={canViewQuotation} />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  const timing = project_status === "OPERATING" ? "报价时点：延迟报价" : "报价时点：正常报价";
  await waitFor(() => expect(screen.getByText(timing)).toBeVisible());
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  expect(await screen.findByRole("cell", { name: "试标成功" }, { timeout: 5000 })).toBeInTheDocument();
  if (project_status === "OPERATING") expect(screen.getByRole("cell", { name: "进行中" })).toBeVisible();
  expect(navigate).not.toHaveBeenCalled();
});

it.each([403, 404])("keeps the passed result when quotation access for the project is denied (%s)", async (status) => {
  const navigate = vi.fn();
  let passed = false;
  const success = { ...trialItem, result: "SUCCESS", status: "SUCCEEDED", project_status: "WAITING_QUOTE", can_record_result: false, can_record_failure: false };
  get.mockImplementation((path) => Promise.resolve(path.endsWith("/quotation-context")
    ? { error: { detail: "无权访问该项目报价" }, response: new Response(null, { status }) }
    : ok({ count: 1, items: [passed ? success : trialItem] })));
  post.mockImplementation(() => { passed = true; return Promise.resolve(ok(success)); });
  render(<TrialsList navigate={navigate} canViewQuotation />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await screen.findByText("已登记试标成功，报价页面暂时无法访问，可稍后从报价管理进入。");
  expect(await screen.findByRole("cell", { name: "试标成功" }, { timeout: 5000 })).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it("does not redirect after leaving while quotation access is being checked", async () => {
  const navigate = vi.fn();
  let finish: ((result: ReturnType<typeof ok>) => void) | undefined;
  let signal: AbortSignal | undefined;
  get.mockImplementation((path, config) => path.endsWith("/quotation-context")
    ? new Promise(resolve => { finish = resolve; signal = config.signal; })
    : Promise.resolve(ok({ count: 1, items: [trialItem] })));
  post.mockResolvedValue(ok({ ...trialItem, result: "SUCCESS", status: "SUCCEEDED" }));
  const view = render(<TrialsList navigate={navigate} canViewQuotation />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await waitFor(() => expect(finish).toBeDefined());
  view.unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => finish?.(ok({ project_id: 12 })));
  expect(navigate).not.toHaveBeenCalled();
});

it("opens the canonical quotation after a successful trial detail result with quotation access", async () => {
  const navigate = vi.fn();
  const active = { ...trial, status: "IN_PROGRESS", project_status: "TRIAL", result: "", can_record_result: true, quotation_timing: "BEFORE_START" };
  get.mockImplementation(() => Promise.resolve(ok(active)));
  post.mockResolvedValue(ok({ ...active, status: "SUCCEEDED", result: "SUCCESS", project_status: "WAITING_QUOTE" }));
  render(<TrialDetail id={12} navigate={navigate} canViewQuotation />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  await waitFor(() => expect(screen.getByText("报价时点：正常报价")).toBeVisible());
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledExactlyOnceWith("/quotations/12"));
});

it("reloads the trial detail when a pending result completes after a permission refresh", async () => {
  let finish: ((result: ReturnType<typeof ok>) => void) | undefined;
  let committed = false;
  const active = { ...trial, status: "IN_PROGRESS", result: "", can_record_result: true };
  get.mockImplementation(() => Promise.resolve(ok(committed
    ? { ...active, status: "SUCCEEDED", result: "SUCCESS", can_record_result: false }
    : active)));
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<TrialDetail id={12} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "试标成功" }));
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await screen.findByRole("button", { name: /试标成功/ });
  await act(async () => { committed = true; finish?.(ok({ ...active, status: "SUCCEEDED" })); });
  // 按钮与结果状态同名，先等按钮消失，再核对结果状态。
  await waitFor(() => expect(screen.queryByRole("button", { name: "试标成功" })).not.toBeInTheDocument());
  expect(screen.getByText("试标成功")).toBeInTheDocument();
});

it("shows a scoped trial row and opens its project trial detail", async () => {
  const navigate = vi.fn();
  render(<TrialsList navigate={navigate} />);

  expect(await screen.findByText("合成试标项目")).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /合成试标项目/ })).toHaveTextContent("试标中");
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  );
  fireEvent.click(screen.getByRole("button", { name: "合成试标项目" }));
  expect(navigate).toHaveBeenCalledWith("/trials/12");
});

const resourceTrial = {
  ...trialItem, can_record_result: false, can_record_failure: false, revisions: [],
};
const resourceState = {
  configured: true, can_query_other: false, recommendation_pending: false,
  records: [], candidates: [],
};
const resourcePath = "/api/v1/annotation-projects/trials/{trial_id}/resources";

function renderResourceTrial() {
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <TrialDetail id={12} navigate={vi.fn()} />
  </ConfigProvider>);
}

it.each([[false, false], [true, false], [false, true], [true, true]])(
  "separates recommendation %s and secondment %s from trial result permissions",
  async (recommend, borrow) => {
    get.mockResolvedValue(ok({
      ...resourceTrial, can_request_recommendation: recommend, can_request_secondment: borrow,
    }));
    renderResourceTrial();
    await screen.findByText("试标详情");
    expect(Boolean(screen.queryByRole("button", { name: "人员推荐" }))).toBe(recommend);
    expect(Boolean(screen.queryByRole("button", { name: "申请借调" }))).toBe(borrow);
    for (const name of ["试标通过", "试标失败", "更正结果"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(get.mock.calls.some(([path]) => path === resourcePath)).toBe(false);
  },
);

it("queries idle people before other projects and refreshes asynchronous results", async () => {
  get.mockResolvedValueOnce(ok({ ...resourceTrial, can_request_recommendation: true }))
    .mockResolvedValueOnce(ok(resourceState))
    .mockResolvedValueOnce(ok({
      ...resourceState, recommendation_pending: true, records: [
        { request_id: 15, subject: "空闲人员池", status_label: "执行中", created_at: trial.started_at },
      ],
    }))
    .mockResolvedValue(ok({
      ...resourceState, can_query_other: true, records: [
        { request_id: 15, subject: "空闲人员池", status_label: "暂无推荐人选", created_at: trial.started_at },
      ],
    }));
  post.mockResolvedValue(ok({ request_id: 15 }));
  renderResourceTrial();
  fireEvent.click(await screen.findByRole("button", { name: "人员推荐" }));
  const idle = await screen.findByRole("button", { name: "查询空闲人员" });
  expect(get).toHaveBeenCalledWith(resourcePath, expect.objectContaining({
    params: { path: { trial_id: 8 }, query: { kind: "recommendation" } },
  }));
  expect(screen.queryByRole("button", { name: "查询其他项目" })).not.toBeInTheDocument();
  fireEvent.click(idle);
  fireEvent.click(idle);
  expect(post).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/annotation-projects/trials/{trial_id}/resource-recommendations", {
      params: { path: { trial_id: 8 } }, body: { pool: "IDLE", idempotency_key: expect.any(String) },
    },
  );
  await waitFor(() => expect(screen.getByText("执行中")).toBeVisible());
  expect(screen.getByRole("button", { name: "查询空闲人员" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: /^刷\s*新$/ }));
  expect(await screen.findByText("暂无推荐人选")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查询其他项目" }));
  expect(post).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({
    body: { pool: "OTHER_PROJECT", idempotency_key: expect.any(String) },
  }));
});

it.each([
  { open: "人员推荐", alert: "人员推荐服务未配置", action: /查询空闲人员/ },
  { open: "申请借调", alert: "借调服务未配置", action: /^借\s*调$/ },
])("prevents writes when $open service is unavailable", async ({ open, alert, action }) => {
  get.mockResolvedValueOnce(ok({ ...resourceTrial, can_request_recommendation: true, can_request_secondment: true }))
    .mockResolvedValue(ok({
      ...resourceState, configured: false,
      candidates: [{ candidate_id: 12, recruitment_person_id: null, display_name: "人员乙", source: "空闲人员池" }],
    }));
  renderResourceTrial();
  fireEvent.click(await screen.findByRole("button", { name: open }));
  await waitFor(() => expect(screen.getByText(alert)).toBeVisible());
  expect(screen.getByRole("button", { name: action })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it("clears the open resource panel and its people when permissions change", async () => {
  get.mockResolvedValueOnce(ok({ ...resourceTrial, can_request_recommendation: true }))
    .mockResolvedValueOnce(ok({
      ...resourceState,
      candidates: [{ candidate_id: 12, recruitment_person_id: null, display_name: "人员乙", source: "空闲人员池" }],
    }))
    .mockResolvedValue(ok({ ...resourceTrial, can_request_secondment: true }));
  renderResourceTrial();
  fireEvent.click(await screen.findByRole("button", { name: "人员推荐" }));
  await waitFor(() => expect(screen.getByText("人员乙")).toBeVisible());
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(await screen.findByRole("button", { name: "申请借调" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "人员推荐" })).not.toBeInTheDocument();
  expect(screen.queryByText("人员乙")).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it.each([
  { candidate_id: 21, recruitment_person_id: null, source: "空闲人员池" },
  { candidate_id: null, recruitment_person_id: 22, source: "招聘到位" },
])("requests secondment from $source without a recommendation grant", async candidate => {
  get.mockResolvedValueOnce(ok({ ...resourceTrial, can_request_secondment: true }))
    .mockResolvedValueOnce(ok({
      ...resourceState, candidates: [{ ...candidate, display_name: "人员甲" }],
    }))
    .mockResolvedValue(ok({
      ...resourceState, records: [
        { request_id: 16, subject: "人员甲", status_label: "待处理", created_at: trial.started_at },
      ],
    }));
  post.mockResolvedValue(ok({ request_id: 16 }));
  renderResourceTrial();
  fireEvent.click(await screen.findByRole("button", { name: "申请借调" }));
  await waitFor(() => expect(screen.getByText(candidate.source)).toBeVisible());
  expect(get).toHaveBeenCalledWith(resourcePath, expect.objectContaining({
    params: { path: { trial_id: 8 }, query: { kind: "secondment" } },
  }));
  fireEvent.click(screen.getByRole("button", { name: /^借\s*调$/ }));
  fireEvent.click(await screen.findByRole("button", { name: "确认借调" }));
  await screen.findByText("暂无可借调人员");
  expect(screen.getByText("待处理")).toBeVisible();
  expect(post).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/annotation-projects/trials/{trial_id}/secondment-requests", {
      params: { path: { trial_id: 8 } },
      body: { candidate_id: candidate.candidate_id, recruitment_person_id: candidate.recruitment_person_id,
        idempotency_key: expect.any(String) },
    },
  );
  expect(screen.queryByRole("button", { name: /^借\s*调$/ })).not.toBeInTheDocument();
});

it.each([
  ["/trials", false], ["/trials/12", false],
  ["/trials", true], ["/trials/12", true],
] as const)("routes %s through the business pages (member only: %s)", async (path, memberOnly) => {
  get.mockImplementation((url: string) =>
    Promise.resolve(ok(url.endsWith("/trial") ? trial : { count: 1, items: [trialItem] })),
  );
  render(
    <Suspense fallback="加载中">
      <AppRoutes
        path={path}
        user={{ id: 7, display_name: "张三", employee_no: "E007", permissions: [] }}
        capabilities={memberOnly ? {
          ...capabilities, permissions_mode: "GRANULAR", operations: {}, can_view_member_trials: true,
        } : capabilities}
        capabilitiesFailed={false}
        canReadAudit={false}
        navigate={vi.fn()}
      />
    </Suspense>,
  );

  if (path === "/trials")
    expect(await screen.findByText("合成试标项目", {}, { timeout: 30_000 })).toBeInTheDocument();
  else
    expect(await screen.findByRole("tab", { name: "失败复盘", selected: true }, { timeout: 30_000 })).toBeInTheDocument();
}, 60_000);

it("requests the next server page", async () => {
  get.mockImplementation((_path, config) =>
    Promise.resolve(ok({
      count: 21,
      items: [{ ...trialItem, project_id: config.params.query.offset === 0 ? 12 : 13,
        project_name: config.params.query.offset === 0 ? "第一页项目" : "第二页项目" }],
    })),
  );
  const navigate = vi.fn();
  render(<TrialsList navigate={navigate} />);

  await screen.findByRole("button", { name: "第一页项目" });
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  fireEvent.click(await screen.findByRole("button", { name: "第二页项目" }));
  expect(navigate).toHaveBeenCalledWith("/trials/13");
});

it("filters trial status on the server and resets pagination when selecting or clearing", async () => {
  get.mockImplementation((_path, config) => {
    const { status, offset } = config.params.query;
    return Promise.resolve(ok({
      count: 21,
      items: [{ ...trialItem, project_name: status ? "筛选后项目" : `全部项目-${offset}`,
        status: status ?? "IN_PROGRESS", can_record_result: !status }],
    }));
  });
  render(<TrialsList navigate={vi.fn()} />);
  await screen.findByText("全部项目-0");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await screen.findByText("全部项目-20");

  fireEvent.click(screen.getByRole("tab", { name: "试标成功" }));
  await screen.findByText("筛选后项目");
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20, status: "SUCCEEDED" } } }),
  );
  expect(screen.queryByText("全部项目-20")).not.toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "试标成功" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20, status: "SUCCEEDED" } } }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await screen.findByText("全部项目-0");
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  );
});

it("clears old rows while a denied page is loading", async () => {
  let rejectPage: ((reason?: unknown) => void) | undefined;
  get.mockImplementation((_path, config) =>
    config.params.query.offset === 0
      ? Promise.resolve(ok({ count: 21, items: [trialItem] }))
      : new Promise((_resolve, reject) => { rejectPage = reject; }),
  );
  render(<TrialsList navigate={vi.fn()} />);

  await screen.findByText("合成试标项目");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  expect(screen.queryByText("合成试标项目")).not.toBeInTheDocument();
  await act(async () => rejectPage?.(new Error("试标列表不可访问")));
  expect(await screen.findByText("试标列表不可访问")).toBeInTheDocument();
  expect(screen.queryByText("合成试标项目")).not.toBeInTheDocument();
});

it("shows only the project trial GET detail and its revision history", async () => {
  get.mockResolvedValue(ok(trial));
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  expect(await screen.findByText("增加样本预检")).toBeInTheDocument();
  expect(screen.getByText("AC202609240012 · 合成试标项目")).toBeInTheDocument();
  expect(screen.queryByText(/项目 #12|试标 #8/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "试标信息" }));
  expect(screen.getByText("AC202609240012")).toBeInTheDocument();
  expect(screen.getByText("合成试标项目")).toBeInTheDocument();
  expect(screen.queryByText("项目 ID")).not.toBeInTheDocument();
  expect(screen.queryByText("试标编号")).not.toBeInTheDocument();
  expect(screen.queryByText("复核后更正")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: /结果历史/ }));
  expect(await screen.findByText("复核后更正")).toBeInTheDocument();
  expect(screen.getByText("扩充训练样本")).toBeInTheDocument();
  expect(screen.getByText("试标失败")).toBeInTheDocument();
  expect(screen.getByText("试标失败").closest(".erp-value-tag")).not.toBeNull();
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/{project_id}/trial",
    expect.objectContaining({ params: { path: { project_id: 12 } } }),
  );
  for (const name of ["登记结果", "更正结果", "提交复盘", "复盘确认"])
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  expect(patch).not.toHaveBeenCalled();
});

it("shows direct outcome actions and a retrospective form in the trial list", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...trialItem, status: "RETROSPECTIVE",
    project_status: "RETROSPECTIVE", result: "FAILURE", can_record_result: false,
    can_complete_retrospective: true }] }));
  render(<TrialsList navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "提交失败复盘" }));
  expect(screen.getByRole("dialog", { name: "提交失败复盘" })).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "试标失败原因" })).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "失败复盘内容" })).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "复盘资料链接" })).toBeInTheDocument();
});

it("submits a retrospective without changing the recorded failure reason from the trial detail", async () => {
  const reviewing = { ...trial, status: "RETROSPECTIVE", project_status: "RETROSPECTIVE",
    retrospective_completed_at: null, can_complete_retrospective: true, version: 3 };
  get.mockResolvedValue(ok(reviewing));
  post.mockResolvedValue(ok({ ...trial, project_status: "ENDED" }));
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <TrialDetail id={12} navigate={vi.fn()} />
  </ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "提交失败复盘" }));
  const dialog = within(screen.getByRole("dialog", { name: "提交失败复盘" }));
  await waitFor(() => expect(dialog.getByText(reviewing.failure_reason)).toBeVisible());
  expect(dialog.queryByRole("textbox", { name: "试标失败原因" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "增加预检" } });
  fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: {
      version: 3, retrospective_content: "增加预检", material_url: reviewing.material_url,
    } }),
  ));
});

it("records a failure and its required retrospective together from the trial detail", async () => {
  const active = { ...trial, status: "IN_PROGRESS", result: "", project_status: "TRIAL",
    first_result_at: null, retrospective_completed_at: null, can_record_result: true,
    can_record_failure: true, failure_reason: "", retrospective_content: "", material_url: "", version: 1 };
  get.mockResolvedValue(ok(active));
  post.mockResolvedValue(ok({ ...active, status: "FAILED", project_status: "ENDED" }));
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "试标失败" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "试标失败原因" }), { target: { value: "样本问题" } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "增加预检" } });
  fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: expect.objectContaining({
      version: 1, result: "FAILURE", failure_reason: "样本问题", retrospective_content: "增加预检",
    }) }),
  ));
  expect(post).toHaveBeenCalledTimes(1);
});

it.each([403, 404, 500])("clears old detail when a newly opened trial returns %s", async (status) => {
  get.mockResolvedValueOnce(ok(trial)).mockResolvedValueOnce({
    error: { detail: "不可访问" },
    response: new Response(null, { status }),
  });
  const { rerender } = render(<TrialDetail id={12} navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("tab", { name: /结果历史/ }));
  expect(await screen.findByText("复核后更正")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "刷新试标" })).not.toBeInTheDocument();
  rerender(<TrialDetail id={13} navigate={vi.fn()} />);
  await waitFor(() => expect(screen.queryByText("复核后更正")).not.toBeInTheDocument());
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.queryByText("复核后更正")).not.toBeInTheDocument();
});

it("searches all trial records and preserves filters when returning", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [trialItem] }));
  const view = render(
    <PilotNavigationProvider path="/trials" userId={7}>
      <TrialsList navigate={vi.fn()} />
    </PilotNavigationProvider>,
  );
  await screen.findByText("合成试标项目");
  const input = screen.getByRole("searchbox", { name: "搜索试标" });
  fireEvent.change(input, { target: { value: "AC2026" } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter", charCode: 13 });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/trials", expect.objectContaining({params: {query: expect.objectContaining({ search: "AC2026", offset: 0 })}})));
  view.unmount();
  render(
    <PilotNavigationProvider path="/trials" userId={7}>
      <TrialsList navigate={vi.fn()} />
    </PilotNavigationProvider>,
  );
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/trials", expect.objectContaining({params: {query: expect.objectContaining({ search: "AC2026" })}})));
  expect(screen.getByRole("searchbox", { name: "搜索试标" })).toHaveValue("AC2026");
  expect(screen.queryByLabelText("试标中数量")).not.toBeInTheDocument();
});

it("opens advanced filters without changing results until confirmed", async () => {
  get.mockImplementation((path) => Promise.resolve(ok(path.includes("filter-options") ? {items: []} : { count: 1, items: [trialItem] })));
  const filters = { started_from: "2026-10-01", updated_to: "2026-11-20" };
  sessionStorage.setItem("trial-list-filters", JSON.stringify({ page: 1, status: "SUCCEEDED", filters }));
  render(<TrialsList navigate={vi.fn()} />);
  await screen.findByText("合成试标项目");
  const trigger = screen.getByRole("button", { name: /^筛\s*选$/ });
  fireEvent.click(trigger);
  const dialog = within(await screen.findByRole("dialog", { name: "试标筛选" }));
  for (const name of ["客户", "项目经理", "项目状态"]) {
    expect(dialog.getByRole("combobox", { name })).toBeInTheDocument();
  }
  expect(dialog.getByLabelText("开始日期起")).toHaveValue(filters.started_from);
  expect(dialog.getByLabelText("更新日期止")).toHaveValue(filters.updated_to);
  fireEvent.click(dialog.getByRole("button", { name: /重\s*置/ }));
  expect(dialog.getByLabelText("开始日期起")).toHaveValue("");
  fireEvent.click(dialog.getByRole("button", { name: /取\s*消/ }));
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("开始日期起：2026-10-01")).toBeInTheDocument();

  fireEvent.click(trigger);
  const reopened = within(await screen.findByRole("dialog", { name: "试标筛选" }));
  expect(reopened.getByLabelText("开始日期起")).toHaveValue(filters.started_from);
  fireEvent.click(reopened.getByRole("button", { name: /重\s*置/ }));
  fireEvent.click(reopened.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20, status: "SUCCEEDED" } } })));
});

it("combines multi-select trial filters before pagination, including later server pages", async () => {
  const customers = new Map([[4, Array.from({ length: 101 }, (_, i) => 151 - i)], [2, [50, 49]]]);
  const managers = new Map([[7, [151, 51, 49, 1]], [8, [143, 50]]]);
  get.mockImplementation((_path, { params: { query } }) => {
    expect(query).toMatchObject({ status: "SUCCEEDED", started_from: "2026-10-01" });
    const ids = (query.pm_id ? managers.get(query.pm_id) : customers.get(query.customer_id)) ?? [];
    return Promise.resolve(ok({ count: ids.length, items: ids.slice(query.offset, query.offset + query.limit)
      .map(id => ({ ...trialItem, trial_id: id, project_status: id === 50 ? "PAUSED" : id === 49 ? "OPERATING" : "TRIAL" })) }));
  });
  const data = await loadTrialList({ customer_id: "4,2", pm_id: "7,8", project_status: "OPERATING,TRIAL",
    status: "SUCCEEDED", started_from: "2026-10-01", offset: 0, limit: 20 }, new AbortController().signal);
  expect(data.count).toBe(4);
  expect(data.items.map(item => item.trial_id)).toEqual([151, 143, 51, 49]);
  expect(get).toHaveBeenCalledTimes(5);
});

it("preserves toolbar search when resetting modal filters and shows filtered empty text", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.includes("filter-options")
      ? { items: [{ value: "4", label: "客户甲" }] }
      : { count: 0, items: [] },
  )));
  const renderList = () => (
    <PilotNavigationProvider path="/trials" userId={7}>
      <TrialsList navigate={vi.fn()} />
    </PilotNavigationProvider>
  );
  const view = render(renderList());
  await screen.findByText("暂无试标");

  const input = screen.getByRole("searchbox", { name: "搜索试标" });
  fireEvent.change(input, { target: { value: "关键词" } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter", keyCode: 13 });
  expect(await screen.findByText("没有符合条件的试标")).toBeInTheDocument();

  // Open modal, set a date filter, apply, then reset modal filters — toolbar search must remain!
  fireEvent.click(screen.getByRole("button", { name: /^筛\s*选$/ }));
  const dialog = within(await screen.findByRole("dialog", { name: "试标筛选" }));
  fillDateInput(dialog.getByLabelText("开始日期起"), "2026-10-01");
  fireEvent.click(dialog.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: "关键词", started_from: "2026-10-01" }) } }),
  ));

  fireEvent.click(screen.getByRole("button", { name: /^筛\s*选$/ }));
  const reopened = within(await screen.findByRole("dialog", { name: "试标筛选" }));
  fireEvent.click(reopened.getByRole("button", { name: /重\s*置/ }));
  fireEvent.click(reopened.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20, search: "关键词" } } }),
  ));
  expect(sessionStorage.getItem("trial-list-filters")).toBeNull();
  view.unmount();
});

it("PRJ-09 & PRJ-18: wraps configure-output inside Space and shows disabled tooltip when output source is missing", async () => {
  const missingOutput = {
    ...trial,
    status: "IN_PROGRESS",
    result: "",
    project_status: "TRIAL",
    first_result_at: null,
    can_record_result: true,
    can_record_failure: true,
    can_configure_output: true,
    output_binding_required: true,
    output_binding_valid: false,
  };
  get.mockResolvedValue(ok(missingOutput));
  render(<TrialDetail id={12} navigate={vi.fn()} />);
  const configBtn = await screen.findByRole("button", { name: "配置产出表" });
  const passBtn = screen.getByRole("button", { name: "试标成功" });
  const failBtn = screen.getByRole("button", { name: "试标失败" });
  expect(configBtn.closest(".ant-space")).toBe(passBtn.closest(".ant-space"));
  expect(passBtn).toBeDisabled();
  expect(failBtn).toBeDisabled();
  fireEvent.mouseEnter(passBtn.parentElement!);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("请先配置有效产出表后再登记试标结果");
});
