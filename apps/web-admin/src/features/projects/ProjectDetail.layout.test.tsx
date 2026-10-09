import { fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectDetail } from "./ProjectDetail";
import type { Project } from "./api";

const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch } }));
const project: Project = {
  terminal: "", customer_manager: "", project_tag: "", pa_name: "", qa_lead_name: "", deputy_pm_name: "", mentor_pm_name: "",
  project_id: 42, project_code: "P-0042", project_name: "真实语音项目", customer_id: 2,
  customer_name: "客户甲", pm_id: 8, pm_name: "李明", requirement_id: 9, requirement_name: "语音需求",
  purpose: "样本验证", business_type: "语音", confidentiality_level: "L2", risk_level: "LOW",
  parent: { project_code: "P-0041", project_name: "只读父项目" }, remarks: "真实备注", key_progress: "等待反馈",
  management_document_url: "https://example.com/project", started_on: "2026-10-01", ended_on: null,
  status: "WAITING_QUOTE", version: 3, created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-02T00:00:00Z",
  can_edit: false, can_reassign: false, can_void: false, can_view_finance: false, commercial_workflow_version: 2,
  acceptance_summary: "尚无验收批次", invoice_status: "HIDDEN", receipt_status: "HIDDEN", overdue_amount: null,
};

it.each([["OPERATING", "PAUSE", "项目暂停"], ["PAUSED", "RESUME", "项目恢复"]])("shows the permitted %s action once in the detail header", async (status, action, label) => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/settlement-summary")
    ? { project_version: 3, lifecycle_actions: [action] }
    : path.endsWith("/history") ? { application: null, statuses: [], operations: [] }
      : { ...project, can_edit: true, status }, response: new Response() }));
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  const button = await screen.findByRole("button", { name: label });
  expect(button.closest(".pd-screen-actions")).not.toBeNull();
  expect(screen.getAllByRole("button", { name: label })).toHaveLength(1);
  expect(screen.queryByRole("button", { name: "项目流转" })).not.toBeInTheDocument();
});
beforeEach(() => {
  patch.mockReset();
  get.mockReset();
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/history") ? {
    application: { id: 1, snapshot: {} }, operations: [], statuses: [{ history_id: 1, changed_at: "2026-10-02T00:00:00Z", from_status: "TRIAL", to_status: "WAITING_QUOTE", changed_by_name: "李明", reason: "样本通过" }],
  } : project, response: new Response() }));
});

it("lets the responsible PM edit basic fields and select named project roles without a purpose", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/people-options")
    ? { count: 1, items: [{ id: 77, label: "人员甲 · E077" }] }
    : path.endsWith("/history") ? { application: null, operations: [], statuses: [] }
      : { ...project, can_edit: true }, response: new Response() }));
  patch.mockResolvedValue({ data: project, response: new Response() });
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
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
  expect(body).toMatchObject({ project_name: "修改项目名称", terminal: "平台A", pa_id: 77, version: 3 });
  expect(body).not.toHaveProperty("purpose");
});

it("uses real history milestones for green nodes and a yellow paused execution node", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/history") ? {
    application: { id: 1, snapshot: {} }, operations: [], statuses: [
      { history_id: 1, from_status: "TRIAL", to_status: "QUOTING" },
      { history_id: 2, from_status: "QUOTING", to_status: "ESTABLISHED" },
    ],
  } : { ...project, status: "PAUSED" }, response: new Response() }));
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  await waitFor(() => expect(within(stages).getByRole("button", { name: "报价：已完成" }).parentElement).toHaveClass("pd-stage--complete"));
  expect(within(stages).getByRole("button", { name: "试标：已完成" }).parentElement).toHaveClass("pd-stage--complete");
  expect(within(stages).getByRole("button", { name: "项目运行：已暂停" }).parentElement).toHaveClass("pd-stage--paused");
});

it("switches field categories, preserves source navigation and never invents metrics", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("tab", { name: "产量与出勤" }));
  const fields = screen.getByRole("region", { name: "按分类查看" });
  expect(within(fields).getByText("内部产量")).toBeInTheDocument();
  expect(within(fields).getAllByText("暂未接入").length).toBeGreaterThan(0);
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

it("shows a single category tab row after the summary and state nodes", async () => {
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  expect(screen.queryByRole("tab", { name: "概况" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "刷新项目" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "分期验收" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "变更记录" })).not.toBeInTheDocument();
  expect(screen.getAllByRole("tablist")).toHaveLength(1);
  const summary = screen.getByRole("region", { name: "项目摘要" });
  const categories = screen.getByRole("tablist");
  expect(summary.compareDocumentPosition(stages) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(stages.compareDocumentPosition(categories) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("stage navigation opens the real quotation detail without changing business state", async () => {
  const navigate = vi.fn();
  render(<ProjectDetail id={42} manageAll={false} navigate={navigate} />);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  expect(screen.queryByRole("region", { name: "阶段记录入口" })).not.toBeInTheDocument();
  expect(screen.queryByText("业务记录")).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "关联记录" })).toBeInTheDocument();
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
  fireEvent.click(screen.getByRole("button", { name: "状态记录" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/42/history");
});

it("retains existing invoice and receipt status for a financially authorized viewer", async () => {
  get.mockResolvedValue({ data: { ...project, can_view_finance: true, invoice_status: "PARTIAL", receipt_status: "UNPAID" }, response: new Response() });
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  fireEvent.click(screen.getByRole("tab", { name: "验收与回款" }));
  const fields = screen.getByRole("region", { name: "按分类查看" });
  expect(within(fields).getByText("部分完成")).toBeInTheDocument();
  expect(within(fields).getByText("未回款")).toBeInTheDocument();
});

it("configuration panels open and close independently", async () => {
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  await screen.findByRole("heading", { name: "真实语音项目" });
  const recruitment = screen.getByRole("button", { name: "执行招聘" });
  const output = screen.getByRole("button", { name: "产出数据配置" });
  fireEvent.click(recruitment);
  expect(recruitment).toHaveAttribute("aria-expanded", "true");
  expect(output).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(recruitment);
  expect(recruitment).toHaveAttribute("aria-expanded", "false");
});

it("clears the whole detail and edit copy if milestone history access is revoked", async () => {
  let revoke!: (value: unknown) => void;
  const pendingHistory = new Promise(resolve => { revoke = resolve; });
  get.mockImplementation(async (path: string) => path.endsWith("/history")
    ? pendingHistory
    : { data: { ...project, can_edit: true }, response: new Response() });
  render(<ProjectDetail id={42} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "编辑资料" }));
  expect(screen.getByLabelText("备注")).toHaveValue("真实备注");
  revoke({ error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) });
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByDisplayValue("真实备注")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "真实语音项目" })).not.toBeInTheDocument();
});
