import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { ProjectDetail } from "./ProjectDetail";
import type { Project } from "./api";
import { projectFixture, legacyCapabilities } from "../../test/fixtures";
import { acceptance } from "../../test/invoiceWorkflowFixture";
import BusinessPages from "./BusinessPages";

const { get, patch, post } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch, POST: post } }));
const project: Project = {
  ...projectFixture,
  can_view_history: true, can_view_trial: true,
  terminal: "", project_tag: "", pa_name: "", qa_lead_name: "", deputy_pm_name: "", mentor_pm_name: "",
  project_id: 42, project_code: "P-0042", project_name: "真实语音项目", customer_id: 2,
  customer_name: "客户甲", pm_id: 8, pm_name: "李明", requirement_id: 9, requirement_name: "语音需求",
  purpose: "样本验证", business_type: "语音", confidentiality_level: "L2", risk_level: "LOW",
  parent: { project_code: "P-0041", project_name: "只读父项目" }, remarks: "真实备注", key_progress: "等待反馈",
  management_document_url: "https://example.com/project", started_on: "2026-10-01", ended_on: null,
  status: "WAITING_QUOTE", version: 3, created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-02T00:00:00Z",
  can_edit: false, can_reassign: false, can_void: false, can_view_finance: false, commercial_workflow_version: 2,
  acceptance_summary: "尚无验收批次", invoice_status: "HIDDEN", receipt_status: "HIDDEN", overdue_amount: null,
};

it("opens project pricing deep links inside rules and operating without basic-edit permission", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.includes("/operating-sources/") ? { can_manage: false, approved_quote: { id: 3, pricing_method: "包月", unit_price: "2300" }, person_types: [], pricing_methods: [], rates: [], monthly_days: [], logical_source_id: null, source_version: null, present_columns: [] } : path.endsWith("/history") ? { statuses: [], operations: [], application: null } : project, response: new Response() }));
  render(<BusinessPages path="/projects/42/pricing" capabilities={{ ...legacyCapabilities, can_view_projects: true }} userId={1} navigate={vi.fn()} />);
  await screen.findByRole("tab", { name: "规则与经营" });
  expect(screen.getByRole("tab", { name: "规则与经营" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByText("2300")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "客户计价" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新增费率" })).not.toBeInTheDocument();
});

it("opens the external metrics entry with an external personnel scope", async () => {
  const { projectMetricsFixture } = await import("../../test/projectMetricsFixture");
  const navigate = vi.fn();
  get.mockImplementation(async (path: string) => ({ data:
    path.endsWith("/metrics") ? projectMetricsFixture :
    path.endsWith("/output-records") ? { count: 0, items: [] } :
    path.endsWith("/effective") ? { count: 0, items: [] } : project,
    response: new Response(),
  }));
  render(<BusinessPages path="/projects/42/external-metrics" capabilities={{ ...legacyCapabilities, can_view_projects: true }} userId={1} navigate={navigate} />);
  expect(await screen.findByRole("heading", { name: "总产量" }, { timeout: 5000 })).toBeVisible();
  const metrics = get.mock.calls.find(([path]) => path.endsWith("/metrics"));
  expect(metrics?.[1].params.query.person_scope).toBe("external");
  const records = get.mock.calls.find(([path]) => path.endsWith("/output-records"));
  expect(records?.[1].params.query.person_scope).toBe("external");
  expect(screen.getByRole("button", { name: "返回外部人员库" })).toBeVisible();
});

it("keeps the existing operating-only reader on a restricted parameter route", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.includes("/operating-sources/") ? { project_name: "经营可见项目", project_code: "P42", can_manage: false, approved_quote: null, person_types: [], pricing_methods: [], rates: [], monthly_days: [], logical_source_id: null, source_version: null, present_columns: [] } : project, response: new Response() }));
  render(<BusinessPages path="/projects/42/pricing" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", can_view_projects: false, operations: { "annotation.view_operating_reports": true } }} userId={1} navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "经营可见项目 · 项目计费参数" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === "/api/v1/annotation-projects/projects/{project_id}")).toBe(false);
  expect(screen.queryByRole("tab", { name: "基本信息" })).not.toBeInTheDocument();
});

it.each([403, 404, 401])("handles narrower project scope without widening details or bypassing session failure (%s)", async status => {
  get.mockImplementation(async (path: string) => path.includes("/operating-sources/") ? { data: { project_name: "经营范围项目", project_code: "P42", can_manage: false, approved_quote: null, person_types: [], pricing_methods: [], rates: [], monthly_days: [], logical_source_id: null, source_version: null, present_columns: [] }, response: new Response() } : { error: { detail: "拒绝" }, response: new Response(null, { status }) });
  render(<ProjectDetail id={42} section="pricing" manageAll={false} navigate={vi.fn()} capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.view_operating_reports": true } }} />);
  if (status === 401) {
    await screen.findByText("登录已失效，请重新登录。完成登录后再打开此页面。");
    expect(get.mock.calls.some(([path]) => path.includes("/operating-sources/"))).toBe(false);
  } else {
    await screen.findByRole("heading", { name: "经营范围项目 · 项目计费参数" });
    expect(screen.queryByRole("tab", { name: "基本信息" })).not.toBeInTheDocument();
  }
});

it.each([["OPERATING", "PAUSE", "项目暂停"], ["PAUSED", "RESUME", "项目恢复"]])("groups the permitted %s action in the management menu", async (status, action, label) => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? []
    : path.endsWith("/history") ? { application: null, statuses: [], operations: [] }
      : { ...project, can_edit: true, status, lifecycle_actions: [action] }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
  expect(await screen.findByRole("menuitem", { name: label })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "项目流转" })).not.toBeInTheDocument();
});
it("does not display a main-project field for an ordinary root project", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? { application: null, operations: [], statuses: [] } : { ...project, project_type: "ORDINARY", parent: null }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: "真实语音项目" });
  const summary = screen.getByRole("region", { name: "项目摘要" });
  const basic = screen.getByRole("region", { name: "基本信息" });
  expect(within(summary).getByText("主项目")).toHaveClass("ant-tag-default");
  const projectType = within(basic).getByText("项目类型").closest("div")!;
  expect(within(projectType).getByText("主项目")).toHaveClass("ant-tag-default");
  expect(screen.queryByText(/主项目：/)).not.toBeInTheDocument();
  expect(within(basic).queryByText("主项目", { selector: "dt" })).not.toBeInTheDocument();
});

it("displays subproject identity tags in the header and basic information alongside the parent project", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? { application: null, operations: [], statuses: [] } : { ...project, project_type: "SUBPROJECT", parent: { project_id: 41, project_code: "P-0041", project_name: "关联父项目" } }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: "真实语音项目" });
  const summary = screen.getByRole("region", { name: "项目摘要" });
  const basic = screen.getByRole("region", { name: "基本信息" });
  expect(within(summary).getByText("子项目")).toHaveClass("ant-tag-purple");
  const projectType = within(basic).getByText("项目类型").closest("div")!;
  expect(within(projectType).getByText("子项目")).toHaveClass("ant-tag-purple");
  expect(within(basic).getByText("主项目", { selector: "dt" })).toBeInTheDocument();
  expect(within(basic).getByRole("button", { name: "P-0041 · 关联父项目" })).toBeInTheDocument();
});

beforeEach(() => {
  sessionStorage.clear();
  patch.mockReset();
  get.mockReset();
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? {
    application: { id: 1, snapshot: {} }, operations: [], statuses: [{ history_id: 1, changed_at: "2026-10-02T00:00:00Z", from_status: "TRIAL", to_status: "WAITING_QUOTE", changed_by_name: "李明", reason: "样本通过" }],
  } : project, response: new Response() }));
});

it("links an authorized manually closed project to supplementary quotation", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: { ...project, status: "CLOSED", can_supplement_quote: true }, response: new Response() });
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "补充报价" }));
  expect(navigate).toHaveBeenCalledWith("/quotations/42");
});

it("shows the effective supplementary quote and submitter on the closed project", async () => {
  const quotation_summary = { quote_id: 45, is_supplementary: true, submitted_by_name: "报价专员", latest_quote_status: "SUCCEEDED" };
  get.mockResolvedValue({ data: { ...project, status: "CLOSED", quotation_summary }, response: new Response() });
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByText("报价专员")).toBeVisible();
  expect(screen.getByRole("button", { name: "已生效" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "补充报价" })).not.toBeInTheDocument();
});

it("opens the real trial result from an operating project without project history", async () => {
  const navigate = vi.fn();
  const operating = { ...project, project_id: 299, status: "OPERATING", trial_status: "SUCCEEDED", can_view_history: false };
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : operating, response: new Response() }));
  render(<ProjectDetail id={299} manageAll={false} navigate={navigate} />);
  const button = await screen.findByRole("button", { name: "试标：试标成功" });
  expect(button).toHaveTextContent("试标成功");
  fireEvent.click(button);
  expect(navigate).toHaveBeenCalledWith("/trials/299");
  expect(get.mock.calls.some(([path]) => path.endsWith("/history") || path.endsWith("/trial"))).toBe(false);
});

it("shows the latest approved pricing inline in basic information", async () => {
  const navigate = vi.fn();
  const pricedProject = {
    ...project,
    can_view_finance: true,
    quotation_summary: {
      quote_id: 8,
      quote_round: 2,
      latest_quote_status: "SUCCEEDED",
      has_newer_quote: false,
      pricing_method: "计件",
      unit_price: "1.25",
    },
  };
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? { application: null, operations: [], statuses: [] } : pricedProject,
    response: new Response(),
  }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={navigate} /></ConfigProvider>);
  await screen.findByRole("heading", { name: pricedProject.project_name });
  expect(screen.getByText("计价方式 / 单价")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "计件 · 1.25 元" })).toHaveAttribute("href", "/quotations/42");
  expect(screen.queryByRole("button", { name: "查看报价记录" })).not.toBeInTheDocument();
});

it("loads startup documents and lifecycle tools in their categories and discards a cancelled document edit", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/startup") ? {
    project_id: 42, project_version: 3, flow_revision: 7, project_status: "WAITING_START",
    first_started_at: null, links: {}, missing_conditions: ["OUTPUT"],
    progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: false, can_retry: false,
  } : path.endsWith("/maintenance") ? { items: [] }
    : path.endsWith("/history") ? { application: null, operations: [], statuses: [] }
      : { ...project, flow_revision: 7, lifecycle_actions: ["UPDATE_PLAN"] }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: project.project_name });
  expect(get.mock.calls.some(([path]) => /\/(startup|maintenance)$/.test(path))).toBe(false);
  expect(screen.queryByRole("button", { name: "补充执行计划" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "文档与附件" }));
  fireEvent.click(await screen.findByRole("button", { name: "维护文档" }));
  const input = await screen.findByLabelText("项目管理文档链接");
  fireEvent.change(input, { target: { value: "https://example.com/unsaved-management" } });
  await waitFor(() => expect(screen.getByText("启动条件全部满足后自动启动")).toBeVisible());
  expect(get.mock.calls.some(([path]) => path.endsWith("/maintenance"))).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: /Close|关闭/ }));
  fireEvent.click(await screen.findByRole("button", { name: "放弃修改" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("tab", { name: "生命周期与风险" }));
  expect(screen.queryByRole("button", { name: "补充执行计划" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/maintenance"))).toBe(false);
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "文档与附件" }));
  fireEvent.click(screen.getByRole("button", { name: "维护文档" }));
  expect(await screen.findByLabelText("项目管理文档链接")).toHaveValue("");
  expect(screen.queryByRole("button", { name: "补充执行计划" })).not.toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/startup"))).toHaveLength(1);
});

it("consumes startup auto-open once across a successful save and parent reload", async () => {
  const startup = { project_id: 42, project_version: 3, flow_revision: 7, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT"], progression_status: "COMPLETE", can_submit_management: true, can_manage_output: false, can_retry: false };
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/startup") ? startup : path.endsWith("/output-config") ? { project_id: 42, can_edit: false, status: "UNCONFIGURED", missing_columns: [], present_columns: [], field_mapping: {} } : project, response: new Response() }));
  post.mockResolvedValue({ data: startup, response: new Response() });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} section="startup" startupKind="MANAGEMENT" manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith("/startup"))).toHaveLength(2));
  await screen.findByRole("button", { name: "维护文档" });
  expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument();
});
it("opens again only when the startup route intent changes after cancellation", async () => {
  const startup = { project_id: 42, project_version: 3, flow_revision: 7, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT"], progression_status: "COMPLETE", can_submit_management: true, can_view_output: true, can_retry: false };
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/startup") ? startup : path.endsWith("/output-config") ? { project_id: 42, version: 0, can_edit: false, status: "UNCONFIGURED", table_url: "", missing_columns: [], present_columns: [], field_mapping: {} } : project, response: new Response() }));
  const navigate = vi.fn();
  const view = render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} section="startup" startupKind="MANAGEMENT" manageAll={false} navigate={navigate} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "取消" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());
  view.rerender(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} section="startup" startupKind="OUTPUT" manageAll={false} navigate={navigate} /></ConfigProvider>);
  await waitFor(() => expect(screen.getByRole("dialog", { name: "产出来源配置" })).toBeVisible());
  expect(await screen.findByText("保存时校验")).toBeInTheDocument();
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
});

it("lets the responsible PM edit basic fields and select named project roles without a purpose", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/people-options")
    ? { count: 1, items: [{ id: 77, label: "人员甲 · E077" }] }
    : path.endsWith("/history") ? { application: null, operations: [], statuses: [] }
      : { ...project, can_edit: true }, response: new Response() }));
  patch.mockResolvedValue({ data: project, response: new Response() });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "编辑资料" }));
  expect(screen.queryByLabelText("用途")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "修改项目名称" } });
  fireEvent.change(screen.getByLabelText("终端"), { target: { value: "平台A" } });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "PA" }));
  fireEvent.click(await screen.findByText("人员甲 · E077", { selector: ".ant-select-item-option-content" }));
  for (const label of ["QA 负责人", "代理 PM", "带教 PM"])
    expect(screen.getByRole("combobox", { name: label })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存项目" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  const body = patch.mock.calls[0][1].body;
  expect(body).toMatchObject({ project_name: "修改项目名称", terminal: "平台A", pa_ids: [77], version: 3 });
  expect(body).not.toHaveProperty("purpose");
});

it("uses real history milestones for green nodes and a yellow paused execution node", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? {
    application: { id: 1, snapshot: {} }, operations: [], statuses: [
      { history_id: 1, from_status: "TRIAL", to_status: "QUOTING" },
      { history_id: 2, from_status: "QUOTING", to_status: "ESTABLISHED" },
    ],
  } : { ...project, status: "PAUSED" }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  await waitFor(() => expect(within(stages).getByRole("button", { name: "报价：已完成" }).parentElement).toHaveClass("pd-stage--complete"));
  expect(within(stages).getByRole("button", { name: "试标：已完成" }).parentElement).toHaveClass("pd-stage--complete");
  expect(within(stages).getByRole("button", { name: "项目运行：已暂停" }).parentElement).toHaveClass("pd-stage--paused");
});

it("switches field categories, preserves source navigation and never invents metrics", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("tab", { name: "产量" }));
  const fields = screen.getByRole("region", { name: "按分类查看" });
  expect(within(fields).queryByRole("heading", { name: "按分类查看" })).not.toBeInTheDocument();
  expect(await within(fields).findByText("无权查看产出数据")).toBeInTheDocument();
  expect(within(await screen.findByRole("region", { name: "项目产量" })).queryByText("暂未接入")).not.toBeInTheDocument();
  expect(within(fields).queryByText("样本验证")).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "成本与利润" })).not.toBeInTheDocument();
  expect(screen.queryByText("已回款金额")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看需求快照" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/42/history");
});

it("PMO can open the current source requirement rather than a historical snapshot", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll navigate={navigate} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("button", { name: "查看来源需求" }));
  expect(navigate).toHaveBeenLastCalledWith("/requirements/9");
});

it.each(["REQ-2026-001", "7687542852665999370", null])("shows the source requirement business ID %s in basic information without another request", async requirementCode => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : path.endsWith("/history") ? { application: null, operations: [], statuses: [] } : { ...project, requirement_code: requirementCode }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: "真实语音项目" });
  const basic = screen.getByRole("region", { name: "基本信息" });
  const requirement = within(basic).getByText("需求 ID").closest("div")!;
  expect(within(requirement).getByText(requirementCode ?? "—")).toBeVisible();
  expect(get.mock.calls.some(([path]) => path.includes("/requirements/"))).toBe(false);
});

it("places project identity and compact state nodes inside the summary before categories", async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  expect(screen.queryByRole("tab", { name: "概况" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "刷新项目" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "阶段验收" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "变更记录" })).not.toBeInTheDocument();
  expect(screen.getAllByRole("tablist")).toHaveLength(1);
  const summary = screen.getByRole("region", { name: "项目摘要" });
  const categories = screen.getByRole("tablist");
  expect(within(summary).getByRole("heading", { name: "真实语音项目", level: 1 })).toBeInTheDocument();
  expect(within(summary).getByText("P-0042")).toBeInTheDocument();
  expect(summary).toContainElement(stages);
  expect(stages.closest(".pd-title-row")).not.toBeNull();
  expect(screen.queryByRole("heading", { name: "状态节点" })).not.toBeInTheDocument();
  expect(stages.compareDocumentPosition(categories) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("stage navigation opens the real quotation detail without changing business state", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  expect(screen.queryByRole("region", { name: "阶段记录入口" })).not.toBeInTheDocument();
  expect(screen.queryByText("业务记录")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "关联记录" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "关联记录与配置" })).toBeInTheDocument();
  fireEvent.click(within(stages).getByRole("button", { name: /报价/ }));
  expect(navigate).toHaveBeenLastCalledWith("/quotations/42");
  expect(within(stages).queryByRole("button", { name: /开票/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑资料" })).not.toBeInTheDocument();
});

it("uses the status-record button instead of a recent-activity section", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  expect(screen.queryByText("样本通过")).not.toBeInTheDocument();
  expect(screen.queryByText("最近动态")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "加载最近动态" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "状态记录" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/42/history");
});

it("retains existing invoice and receipt status for a financially authorized viewer", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : { ...project, can_view_finance: true, invoice_status: "PARTIAL", receipt_status: "UNPAID" }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("tab", { name: "验收与回款" }));
  const fields = screen.getByRole("region", { name: "按分类查看" });
  expect(within(fields).getByText("部分开票")).toBeInTheDocument();
  expect(within(fields).getByText("未回款")).toBeInTheDocument();
  for (const name of ["验收记录", "开票记录", "回款记录"])
    expect(within(fields).queryByRole("tab", { name })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => /\/settlement(?:\/|-summary)|\/acceptances$/.test(path))).toBe(false);
});

it("switches the current project's records in connected tabs while retaining visited panels", async () => {
  const batch = { ...acceptance, project_id: 42, project_code: project.project_code, title: "首批交付", status: "ACCEPTED", amount: "150.00", can_review: false, can_approve: false, can_return: false };
  const example = { project_id: 42, project_name: project.project_name, amount: "150.00", currency: "CNY", allocations: [] };
  const pages: Record<string, unknown> = {
    "/acceptances": { items: [batch], count: 1 },
    "/settlement/invoices": { items: [{ ...example, id: 11, invoice_no: "INV-42-01", issued_on: "2026-11-14", status: "ISSUED" }], count: 1 },
    "/settlement/receipts": { items: [{ ...example, id: 12, reference: "RCP-42-01", received_on: "2026-11-16", status: "POSTED", unallocated_amount: "0.00" }], count: 1 },
    "/settlement-summary": { project_id: 42, invoice_status: "INVOICED", receipt_status: "PAID", acceptance_summary: "已通过1期", batches: [batch], accepted_amount: "150.00", invoiced_amount: "150.00", received_amount: "150.00", outstanding_amount: "0.00" },
  };
  get.mockImplementation(async (path: string) => {
    const entry = Object.entries(pages).find(([suffix]) => path.endsWith(suffix));
    return { data: entry ? entry[1] : path.endsWith("/children") ? { items: [], count: 0 } : {
      ...project, can_view_acceptance: true, can_view_finance: true, can_view_settlement_summary: true,
      can_view_settlement_invoice: true, can_view_settlement_receipt: true,
    }, response: new Response() };
  });
  const navigate = vi.fn();
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={navigate} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("tab", { name: "验收与回款" }));
  expect(screen.getByRole("tab", { name: "验收记录" })).toHaveAttribute("aria-selected", "true");
  expect(await within(screen.getByRole("tabpanel", { name: "验收记录" })).findByText("首批交付")).toBeVisible();
  expect(screen.queryByRole("tabpanel", { name: "开票记录" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tabpanel", { name: "回款记录" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/settlement/invoices") || path.endsWith("/settlement/receipts"))).toBe(false);
  expect(within(screen.getByRole("tabpanel", { name: "验收记录" })).getByText("阶段验收")).toBeVisible();
  for (const [name, text] of [["验收记录", "首批交付"], ["开票记录", "INV-42-01"], ["回款记录", "RCP-42-01"]]) {
    fireEvent.click(screen.getByRole("tab", { name }));
    expect(await within(screen.getByRole("tabpanel", { name })).findByText(text)).toBeVisible();
    expect(screen.getByRole("region", { name: "验收情况" })).toBeVisible();
    for (const other of ["验收记录", "开票记录", "回款记录"].filter(label => label !== name))
      expect(screen.queryByRole("tabpanel", { name: other })).not.toBeInTheDocument();
  }
  fireEvent.click(screen.getByRole("tab", { name: "开票记录" }));
  const invoicePanel = screen.getByRole("tabpanel", { name: "开票记录" });
  fireEvent.change(within(invoicePanel).getByLabelText("搜索台账"), { target: { value: "INV" } });
  fireEvent.click(screen.getByRole("tab", { name: "回款记录" }));
  fireEvent.click(screen.getByRole("tab", { name: "开票记录" }));
  expect(within(screen.getByRole("tabpanel", { name: "开票记录" })).getByLabelText("搜索台账")).toHaveValue("INV");
  expect(get.mock.calls.filter(([path]) => path.endsWith("/settlement/invoices"))).toHaveLength(1);
  expect(get.mock.calls.find(([path]) => path.endsWith("/acceptances"))?.[1].params.query.project_id).toBe(42);
  for (const suffix of ["/settlement-summary", "/settlement/invoices", "/settlement/receipts"]) {
    expect(get.mock.calls.find(([path]) => path.endsWith(suffix))?.[1].params.path.project_id).toBe(42);
  }
  expect(navigate).not.toHaveBeenCalled();
});

it("selects the first permitted record tab and omits inaccessible records", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/settlement/invoices")
    ? { items: [], count: 0 }
    : { ...project, can_view_finance: true, can_view_settlement_summary: false, can_view_acceptance: false,
      can_create_acceptance: false, member_actions: [], can_view_settlement_invoice: true, can_view_settlement_receipt: false },
    response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("tab", { name: "验收与回款" }));
  expect(screen.getByRole("tab", { name: "开票记录" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("tabpanel", { name: "开票记录" })).toBeVisible();
  expect(screen.queryByRole("tab", { name: "验收记录" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "回款记录" })).not.toBeInTheDocument();
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/settlement/invoices"))).toBe(true));
  expect(get.mock.calls.some(([path]) => path.endsWith("/acceptances") || path.endsWith("/settlement/receipts"))).toBe(false);
});

it("opens recruitment as a peer category and removes the old nested entry", async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: "真实语音项目" });
  expect(screen.getByRole("tab", { name: "招聘" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === "/api/v1/hr/recruitment-requests")).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "关联记录与配置" }));
  expect(screen.queryByRole("button", { name: "执行招聘" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "项目人员配置" })).not.toBeInTheDocument();
});

it("keeps every category and distinguishes unfilled current data from unconnected metrics", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith('/cost-profit') ? { project_id: 42, scope: 'all', date_from: null, date_to: null, totals: {}, components: {}, can_view_details: false, rows: [], row_count: 0, offset: 0, limit: 50, issues: [], missing_week_count: 0, computed_at: null } : path.includes("/operating-sources/") ? { can_manage: false, approved_quote: { pricing_method: "计件", unit_price: "5.00" }, person_types: [], pricing_methods: [], rates: [], monthly_days: [], logical_source_id: null, source_version: null, present_columns: [] } : path.endsWith("/personnel") ? [{ key: "person:8", employee_no: "E008", name: "李明", position: "主管", roles: ["PM", "PA"], sources: ["职责配置"], current_member: false }] : { ...project, can_view_finance: true, quotation_summary: { quote_id: 7, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false, pricing_method: "计件", unit_price: "5.00" }, invoice_status: "UNINVOICED", receipt_status: "UNPAID" }, response: new Response() }));
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll navigate={navigate} />);
  const fields = await screen.findByRole("region", { name: "按分类查看" });
  expect(within(fields).queryByRole("tab", { name: "全部" })).not.toBeInTheDocument();
  expect(within(fields).getByRole("tab", { name: "基本信息" })).toHaveAttribute("aria-selected", "true");
  const titles = ["基本信息", "项目人员", "生命周期与风险", "产量", "出勤", "成本与利润", "验收与回款", "客户标识与签单", "规则与经营", "文档与附件"];
  for (const title of titles) {
    expect(within(fields).getByRole("tab", { name: title })).toBeInTheDocument();
  }
  for (const title of titles) {
    fireEvent.click(within(fields).getByRole("tab", { name: title }));
    for (const inactive of titles.filter(candidate => candidate !== title))
      expect(within(fields).queryByRole("region", { name: inactive })).not.toBeInTheDocument();
    expect(within(fields).getByRole("region", { name: title })).toBeInTheDocument();
    expect(within(fields).queryByRole("heading", { name: title })).not.toBeInTheDocument();
  }
  fireEvent.click(within(fields).getByRole("tab", { name: "项目人员" }));
  const people = within(fields).getByRole("region", { name: "项目人员" });
  expect(within(people).queryByRole("heading", { name: "项目人员" })).not.toBeInTheDocument();
  expect(await within(people).findByText("李明", {}, { timeout: 5000 })).toBeInTheDocument();
  const configuredPeople = within(people).getByRole("group", { name: "项目管理人员" });
  const outputPeople = within(people).getByRole("group", { name: "在项人员" });
  for (const title of ["姓名 / 人员编号", "公司职位", "项目角色", "来源"])
    expect(within(configuredPeople).getByRole("columnheader", { name: title })).toBeInTheDocument();
  for (const title of ["人员身份", "工作类型", "关系状态", "参与日期（首次 / 最近）"])
    expect(within(outputPeople).getByRole("columnheader", { name: title })).toBeInTheDocument();
  expect(within(people).getByText("E008")).toBeInTheDocument();
  expect(within(people).getByText("主管")).toBeInTheDocument();
  fireEvent.click(within(fields).getByRole("tab", { name: "产量" }));
  expect(within(await screen.findByRole("region", { name: "项目产量" })).queryByText("暂未接入")).not.toBeInTheDocument();
  fireEvent.click(within(fields).getByRole("tab", { name: "基本信息" }));
  expect(await within(fields).findByText("计件 · 5.00 元")).toBeVisible();
  expect(within(fields).queryByRole("button", { name: "查看报价记录" })).not.toBeInTheDocument();
  fireEvent.click(within(fields).getByRole("tab", { name: "验收与回款" }));
  expect(within(fields).getByText("未开票")).toBeVisible();
  expect(within(fields).getByText("未回款")).toBeVisible();
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(within(fields).getByRole("tab", { name: "文档与附件" }));
  expect(within(fields).getByRole("link", { name: "打开管理文档" })).toHaveAttribute("href", "https://example.com/project");
}, 30_000); // Nine category transitions include asynchronous roster loads.

it("clears the detail if personnel access is revoked", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/personnel")
    ? { error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) }
    : { data: path.endsWith("/history") ? { application: null, statuses: [], operations: [] } : project, response: new Response() });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("tab", { name: "项目人员" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。", {}, { timeout: 5000 })).toBeVisible();
  expect(screen.queryByRole("heading", { name: project.project_name })).not.toBeInTheDocument();
});

it("clears the whole detail and edit copy if milestone history access is revoked", async () => {
  let revoke!: (value: unknown) => void;
  const pendingHistory = new Promise(resolve => { revoke = resolve; });
  get.mockImplementation(async (path: string) => path.endsWith("/history")
    ? pendingHistory
    : { data: path.endsWith("/personnel") ? [] : { ...project, can_edit: true }, response: new Response() });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "编辑资料" }));
  expect(screen.getByLabelText("备注")).toHaveValue("真实备注");
  revoke({ error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) });
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByDisplayValue("真实备注")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "真实语音项目" })).not.toBeInTheDocument();
});

it("keeps acceptance as the only primary header action", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/personnel") ? [] : { ...project, status: "OPERATING", can_edit: true, can_create_acceptance: true, lifecycle_actions: ["PAUSE"] }, response: new Response() }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  const edit = await screen.findByRole("button", { name: "编辑资料" });
  expect(edit).not.toHaveClass("ant-btn-primary");
  expect(screen.getByRole("button", { name: "发起验收" })).toHaveClass("ant-btn-primary");
  expect(edit.closest(".pd-screen-actions")?.querySelectorAll(".ant-btn-primary")).toHaveLength(1);
});
it("opens the inline output configuration dialog from project metrics without losing the project context", async () => {
  const { projectMetricsFixture } = await import("../../test/projectMetricsFixture");
  get.mockImplementation(async (path: string) => ({ data:
    path.endsWith("/metrics") ? projectMetricsFixture : path.endsWith("/output-config") ? { project_id: 42, kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], can_edit: true, table_url: "", version: 1 } :
    path.endsWith("/startup") ? { project_id: 42, project_version: 1, flow_revision: 7, project_status: "OPERATING", links: {}, management_document_url: "https://example.com/manage", latest_attendance_url: "", missing_conditions: [], progression_status: "COMPLETE", can_submit: false } :
    path.endsWith("/output-records") ? { count: 0, items: [] } : project,
    response: new Response(),
  }));
  const navigate = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={navigate} /></ConfigProvider></AppProviders>);
  await screen.findByRole("heading", { name: project.project_name });
  fireEvent.click(screen.getByRole("tab", { name: "产量" }));
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  expect((await screen.findByText("产出来源配置")).closest('[role="dialog"]')).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it.each([["/quotations", "返回报价列表"], ["/acceptances", "返回验收列表"]])("returns project overview to its committed %s origin", async (origin, label) => {
  const navigate = vi.fn();
  const view = render(<PilotNavigationProvider path={origin}><div>List</div></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/42"><ProjectDetail id={42} manageAll={false} navigate={navigate} /></PilotNavigationProvider>);
  fireEvent.click(await screen.findByRole("button", { name: label }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith(origin);
});
it("uses the project list for a direct project overview entry", async () => {
  const navigate = vi.fn();
  render(<PilotNavigationProvider path="/projects/42"><ProjectDetail id={42} manageAll={false} navigate={navigate} /></PilotNavigationProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "返回项目列表" }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/projects");
});

it("shows the approved customer price directly in basic information", async () => {
  get.mockImplementation(async () => ({ data: { ...project, can_view_finance: true, quotation_summary: { quote_id: 7, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false, pricing_method: "计件", unit_price: "5.00" } }, response: new Response() }));
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  const link = await screen.findByRole("link", { name: "计件 · 5.00 元" });
  expect(link).toHaveAttribute("href", "/quotations/42");
  fireEvent.mouseEnter(link);
  expect(await screen.findByRole("tooltip", { hidden: true })).toHaveTextContent("点击查看详情");
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledWith("/quotations/42");
  expect(screen.queryByRole("button", { name: "查看报价记录" })).not.toBeInTheDocument();
});

it("persists the active overview category across detail return while explicit section routes override it", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.includes("/operating-sources/")
      ? { can_manage: false, approved_quote: null, person_types: [], pricing_methods: [], rates: [], monthly_days: [], logical_source_id: null, source_version: null, present_columns: [] }
      : path.endsWith("/history")
        ? { application: null, operations: [], statuses: [] }
        : { ...project, can_view_finance: true },
    response: new Response(),
  }));
  const navigate = vi.fn();
  const view = render(
    <PilotNavigationProvider path="/projects/42" userId={7}>
      <ProjectDetail id={42} manageAll={false} navigate={navigate} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("tab", { name: "生命周期与风险" }));
  expect(screen.getByRole("tab", { name: "生命周期与风险" })).toHaveAttribute("aria-selected", "true");

  // Drill into quotation detail and return to project overview.
  view.rerender(<PilotNavigationProvider path="/quotations/42" userId={7}><div>Quote</div></PilotNavigationProvider>);
  view.rerender(
    <PilotNavigationProvider path="/projects/42" userId={7}>
      <ProjectDetail id={42} manageAll={false} navigate={navigate} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("heading", { name: "真实语音项目" });
  expect(screen.getByRole("tab", { name: "生命周期与风险" })).toHaveAttribute("aria-selected", "true");

  // Explicit section route still takes priority over persisted category.
  view.rerender(
    <PilotNavigationProvider path="/projects/42/pricing" userId={7}>
      <ProjectDetail id={42} section="pricing" manageAll={false} navigate={navigate} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("tab", { name: "规则与经营" });
  expect(screen.getByRole("tab", { name: "规则与经营" })).toHaveAttribute("aria-selected", "true");
});

it("uses useProjectBackTarget to return to /applications when opened from applications", async () => {
  const navigate = vi.fn();
  const view = render(<PilotNavigationProvider path="/applications" userId={7}><div>Apps</div></PilotNavigationProvider>);
  view.rerender(
    <PilotNavigationProvider path="/projects/42" userId={7}>
      <ProjectDetail id={42} manageAll={false} navigate={navigate} />
    </PilotNavigationProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "返回立项申请" }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/applications");
});

it("shows the outstanding quote without requiring a management document", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/startup")
      ? { project_id: 42, project_status: "WAITING_START", missing_conditions: ["QUOTATION"], links: {}, can_submit_management: true }
      : { ...project, status: "WAITING_START", flow_revision: 7, can_view_history: false },
    response: new Response(),
  }));
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByText("待启动，报价尚未生效")).toBeVisible();
  expect(screen.queryByRole("button", { name: "去维护文档" })).not.toBeInTheDocument();
});

it("offers only output configuration when the startup document has already been submitted", async () => {
  const navigate = vi.fn();
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/startup")
      ? { project_id: 42, project_status: "WAITING_START", missing_conditions: ["OUTPUT"], links: {}, can_submit_management: true, can_view_output: true, can_manage_output: true }
      : { ...project, status: "WAITING_START", flow_revision: 7, can_view_history: false },
    response: new Response(),
  }));
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "去配置产出表" }));
  expect(navigate).toHaveBeenCalledWith("/projects/42/startup/OUTPUT");
  expect(screen.queryByRole("button", { name: "去维护文档" })).not.toBeInTheDocument();
  expect(screen.queryByText(/勾选确认并保存/)).not.toBeInTheDocument();
});

it.each([
  { missing: ["OUTPUT"], canEdit: false },
  { missing: [], canEdit: true },
])("hides non-actionable startup guidance for $missing with canEdit=$canEdit", async ({ missing, canEdit }) => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/startup")
      ? { project_id: 42, project_status: "WAITING_START", missing_conditions: missing, links: {}, can_submit_management: canEdit, can_view_output: true, can_manage_output: canEdit }
      : { ...project, status: "WAITING_START", flow_revision: 7, can_view_history: false },
    response: new Response(),
  }));
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/startup"))).toBe(true));
  expect(screen.queryByRole("button", { name: "去维护文档" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "去配置产出表" })).not.toBeInTheDocument();
  expect(screen.queryByText(/勾选确认并保存/)).not.toBeInTheDocument();
});

it("does not show the startup guidance banner once a project is operating", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/history")
      ? { application: null, operations: [], statuses: [] }
      : { ...project, status: "OPERATING" },
    response: new Response(),
  }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectDetail id={42} manageAll={false} navigate={vi.fn()} /></ConfigProvider>);
  await screen.findByRole("heading", { name: project.project_name });
  expect(screen.queryByText("当前项目处于待启动状态，还需确认管理文档")).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/startup"))).toBe(false);
  expect(screen.queryByRole("button", { name: "去维护文档" })).not.toBeInTheDocument();
});

it("keeps document maintenance optional across tab switches, sub-view returns, and project changes", async () => {
  const startupFor = (projectId: number) => ({
    project_id: projectId,
    project_version: 3,
    flow_revision: 7,
    project_status: "WAITING_START",
    first_started_at: null,
    management_document_url: `https://example.com/project-${projectId}`,
    links: {},
    missing_conditions: [],
    progression_status: "COMPLETE",
    can_submit: true,
    can_submit_management: true,
    can_manage_output: false,
    can_retry: false,
  });
  const projectFor = (projectId: number) => ({
    ...project,
    project_id: projectId,
    project_code: `P-00${projectId}`,
    project_name: projectId === 42 ? "待启动项目甲" : "待启动项目乙",
    management_document_url: `https://example.com/project-${projectId}`,
    status: "WAITING_START",
    flow_revision: 7,
  });
  get.mockImplementation(async (path: string, init?: { params?: { path?: { project_id?: number } } }) => {
    const pid = init?.params?.path?.project_id ?? 42;
    if (path.endsWith("/startup")) return { data: startupFor(pid), response: new Response() };
    if (path.endsWith("/incentive-plans")) return { data: { items: [], total: 0 }, response: new Response() };
    if (path.endsWith("/history")) return { data: { application: null, operations: [], statuses: [] }, response: new Response() };
    return { data: projectFor(pid), response: new Response() };
  });

  const navigate = vi.fn();
  const view = render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectDetail id={42} section="overview" manageAll={false} navigate={navigate} />
    </ConfigProvider>,
  );

  // Management can still be edited before startup from its own tab.
  fireEvent.click(await screen.findByRole("tab", { name: "文档与附件" }));
  fireEvent.click(await screen.findByRole("button", { name: "维护文档" }));
  expect(screen.getByRole("tab", { name: "文档与附件" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("dialog", { name: "维护文档" })).toBeInTheDocument();

  // 2. Close modal
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());

  // 3. Switch to another tab and manually return to "文档与附件": must NOT reopen modal
  fireEvent.click(screen.getByRole("tab", { name: "基本信息" }));
  expect(screen.getByRole("tab", { name: "基本信息" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "文档与附件" }));
  expect(screen.getByRole("tab", { name: "文档与附件" })).toHaveAttribute("aria-selected", "true");
  await screen.findByRole("button", { name: "维护文档" });
  expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument();

  // 4. Navigate to a sub-view (unmounting ProjectDocuments) and return to overview: must NOT reopen modal
  view.rerender(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectDetail id={42} section="history" manageAll={false} navigate={navigate} />
    </ConfigProvider>,
  );
  await waitFor(() => expect(screen.queryByRole("tab", { name: "文档与附件" })).not.toBeInTheDocument());
  view.rerender(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectDetail id={42} section="overview" manageAll={false} navigate={navigate} />
    </ConfigProvider>,
  );
  expect(await screen.findByRole("tab", { name: "文档与附件" })).toHaveAttribute("aria-selected", "true");
  await screen.findByRole("button", { name: "维护文档" });
  expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument();

  // 5. The editor still opens on explicit request.
  fireEvent.click(await screen.findByRole("button", { name: "维护文档" }));
  expect(screen.getByRole("tab", { name: "文档与附件" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("dialog", { name: "维护文档" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());

  // 6. Switching to another project and entering "文档与附件" must NOT pop up the modal
  view.rerender(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ProjectDetail id={43} section="overview" manageAll={false} navigate={navigate} />
    </ConfigProvider>,
  );
  await screen.findByRole("heading", { name: "待启动项目乙" });
  fireEvent.click(screen.getByRole("tab", { name: "文档与附件" }));
  await screen.findByRole("button", { name: "维护文档" });
  expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument();
});
