import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { projectFixture, legacyCapabilities } from "../../test/fixtures";
import { ProjectDetail } from "./ProjectDetail";
import { EMPTY_CAPABILITIES } from "./permissions";
import type { Capabilities, Project } from "./api";

const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps: Capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.edit_project_basics": true } };
const initial: Project = { ...projectFixture, project_id: 25, project_name: "人员配置项目", project_code: "C0003202610190002", can_edit: true, can_edit_basics: true, status: "OPERATING", version: 3, mentor_pm_id: 53, mentor_pm_name: "带教甲" };
let current: Project;
beforeEach(() => {
  vi.resetAllMocks();
  current = { ...initial };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/quotation-amendment-context") ? { capabilities: { can_apply: true } } : path.endsWith("/people-options")
    ? { count: 2, items: [{ id: 77, label: "人员甲 · E077" }, { id: 78, label: "人员乙 · E078" }] }
    : path.endsWith("/personnel") ? [{ key: "pm", employee_no: "E001", name: current.pm_name, position: "经理", roles: ["PM"], sources: ["职责配置"] }, ...(current.pa_people ?? []).map(person => ({ key: String(person.id), employee_no: person.employee_no, name: person.name, position: "助理", sources: ["职责配置"], roles: ["PA", ...((current.qa_lead_ids ?? []).includes(person.id) ? ["QA"] : [])] }))] : current));
  patch.mockImplementation(async (_path: string, options: { body: Record<string, unknown> }) => {
    const people = (ids: unknown) => (Array.isArray(ids) ? ids : []).map(id => ({ id: Number(id), name: id === 77 ? "人员甲" : "人员乙", employee_no: `E0${id}`, status: "ACTIVE", employment_status: "EMPLOYED" }));
    current = { ...current, ...options.body, ...(options.body.pa_ids ? { pa_people: people(options.body.pa_ids) } : {}), ...(options.body.qa_lead_ids ? { qa_lead_people: people(options.body.qa_lead_ids) } : {}), version: current.version + 1 };
    return ok(current);
  });
});
const detail = (capabilities = caps, section: "overview" | "signing" = "overview") => <ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectDetail id={25} manageAll={false} navigate={vi.fn()} capabilities={capabilities} section={section} /></AppProviders></ConfigProvider>;
async function peopleTab() { fireEvent.click(await screen.findByRole("tab", { name: "项目人员" })); }

it("opens member permissions from the project roster only for an authorized manager", async () => {
  current = { ...initial, can_manage_member_permissions: true };
  render(detail());
  await peopleTab();
  expect(await screen.findByRole("button", { name: "权限设置" })).toBeVisible();
});
async function choose(label: string, option: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  fireEvent.click(await screen.findByText(option, { selector: ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content" }));
}

it("configures PA and QA from the personnel tab and refreshes the roster without losing that tab", async () => {
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("管理人员配置", { selector: ".ant-modal-title" })).toBeInTheDocument();
  expect(dialog).toHaveTextContent(initial.project_code);
  expect(within(dialog).queryByLabelText("项目名称")).not.toBeInTheDocument();
  expect(within(dialog).getByRole("combobox", { name: "带教 PM" })).toBeInTheDocument();
  await choose("PA", "人员甲 · E077");
  await choose("PA", "人员乙 · E078");
  await choose("QA 负责人", "人员乙 · E078");
  await choose("QA 负责人", "人员甲 · E077");
  fireEvent.click(within(dialog).getByRole("button", { name: "保存人员配置" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch.mock.calls[0][1]).toMatchObject({ params: { path: { project_id: 25 } }, body: { version: 3, pa_ids: [77, 78], qa_lead_ids: [78, 77] } });
  expect(patch.mock.calls[0][1].body).toEqual({ version: 3, pa_ids: [77, 78], qa_lead_ids: [78, 77] });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "项目人员" })).toHaveAttribute("aria-selected", "true");
  expect(await within(await screen.findByRole("group", { name: "项目管理人员" })).findByText("人员甲")).toBeVisible();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/personnel")).length).toBeGreaterThanOrEqual(2);
  fireEvent.click(screen.getByRole("button", { name: "管理人员配置" }));
  const reopened = screen.getByRole("dialog");
  expect(within(reopened).getAllByText("人员甲 · E077", { selector: ".ant-select-selection-item-content" })).toHaveLength(2);
  expect(within(reopened).getAllByText("人员乙 · E078", { selector: ".ant-select-selection-item-content" })).toHaveLength(2);
  fireEvent.click(within(reopened).getByRole("combobox", { name: "PA" }).closest(".ant-select")!.querySelector(".ant-select-clear")!);
  fireEvent.click(within(reopened).getByRole("combobox", { name: "QA 负责人" }).closest(".ant-select")!.querySelector(".ant-select-clear")!);
  fireEvent.click(within(reopened).getByRole("button", { name: "保存人员配置" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(2));
  expect(patch.mock.calls[1][1].body).toEqual({ version: 4, pa_ids: [], qa_lead_ids: [] });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  expect(screen.getByRole("dialog").querySelectorAll(".ant-select-selection-item-content")).toHaveLength(0);
});

it("lets a delegated QA edit only the project management link", async () => {
  current = { ...initial, can_edit: false, can_edit_basics: false, member_only_read: true,
    member_actions: ["project_read", "management_link"] };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/startup") ? {
    project_id: 25, project_status: "OPERATING", project_version: 3, links: {}, missing_conditions: [],
    can_submit_management: true, can_manage_output: false, can_view_output: false,
  } : current));
  render(detail({ ...caps, operations: { "annotation.view_project": true } }));
  fireEvent.click(await screen.findByRole("tab", { name: "文档与附件" }));
  fireEvent.click(await screen.findByRole("button", { name: "维护文档" }));
  await waitFor(() => expect(screen.getByLabelText("项目管理文档链接")).toBeVisible());
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/incentive-plans"))).toBe(false);
});

it("opens a delegated PA's output configuration without broader startup document access", async () => {
  current = { ...initial, can_edit: false, can_edit_basics: false, member_only_read: true,
    member_actions: ["project_read", "output_config"] };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/output-config") ? {
    project_id: 25, kind: "FEISHU", status: "UNCONFIGURED", can_edit: true,
    version: 1, missing_columns: [], present_columns: [], collection_status: "NOT_CONNECTED",
  } : current));
  render(detail({ ...caps, operations: { "annotation.view_project": true } }));
  fireEvent.click(await screen.findByRole("tab", { name: "文档与附件" }));
  expect(await screen.findByRole("button", { name: "配置产出表" })).toBeVisible();
  expect(get.mock.calls.some(([path]) => path.endsWith("/startup"))).toBe(false);
});

it.each(["object-denied", "operation-denied", "progress-only", "ended"])("hides personnel configuration for %s", async kind => {
  if (kind === "object-denied") current.can_edit_basics = false;
  if (kind === "progress-only") { current.can_edit_basics = false; current.can_update_progress = true; }
  if (kind === "ended") { current.status = "ENDED"; current.can_edit = false; current.can_edit_basics = false; }
  render(detail(kind === "operation-denied" ? { ...caps, operations: { "annotation.view_project": true } } : caps));
  await peopleTab();
  expect(within(await screen.findByRole("group", { name: "项目管理人员" })).getByRole("columnheader", { name: "姓名 / 人员编号" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "管理人员配置" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/people-options"))).toBe(false);
});

it("supports the existing legacy editor permission", async () => {
  current.can_edit_basics = false;
  render(detail(legacyCapabilities));
  await peopleTab();
  expect(await screen.findByRole("button", { name: "管理人员配置" })).toBeVisible();
});

it("retains selected personnel on conflict and offers an explicit project reload", async () => {
  patch.mockResolvedValue({ error: { detail: "项目版本冲突" }, response: new Response(null, { status: 409 }) });
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  await choose("PA", "人员甲 · E077");
  await choose("PA", "人员乙 · E078");
  fireEvent.click(screen.getByRole("button", { name: "保存人员配置" }));
  expect(await screen.findByText(/项目版本冲突/)).toBeVisible();
  expect(screen.getByRole("dialog")).toHaveTextContent("人员甲 · E077");
  expect(screen.getByRole("dialog")).toHaveTextContent("人员乙 · E078");
  expect(screen.getByRole("button", { name: "保存人员配置" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "重新加载项目" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "项目人员" })).toHaveAttribute("aria-selected", "true");
});

it("closes an open personnel form when the current operation is revoked", async () => {
  const view = render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  view.rerender(detail({ ...caps, operations: { "annotation.view_project": true } }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(patch).not.toHaveBeenCalled();
});

it.each(["save", "conflict"])("keeps the selected personnel tab after %s from the signing deep link", async action => {
  if (action === "conflict") patch.mockResolvedValue({ error: { detail: "项目版本冲突" }, response: new Response(null, { status: 409 }) });
  render(detail(caps, "signing"));
  expect(await screen.findByRole("tab", { name: "客户标识与签单" })).toHaveAttribute("aria-selected", "true");
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  await choose("PA", "人员甲 · E077");
  fireEvent.click(screen.getByRole("button", { name: "保存人员配置" }));
  if (action === "conflict") fireEvent.click(await screen.findByRole("button", { name: "重新加载项目" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(await screen.findByRole("tab", { name: "项目人员" })).toHaveAttribute("aria-selected", "true");
});

it("locks repeated saves while a personnel update is pending", async () => {
  let finish!: (value: unknown) => void;
  patch.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "管理人员配置" }));
  await choose("PA", "人员甲 · E077");
  const save = screen.getByRole("button", { name: "保存人员配置" });
  fireEvent.click(save);
  fireEvent.click(save);
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("button", { name: /^取\s*消$/ })).toBeDisabled();
  await act(async () => finish(ok({ ...current, pa_ids: [77], version: 4 })));
});


it.each(["TRIAL", "QUOTING", "OPERATING"] as const)("edits basics in %s without submitting progress or quotation fields", async status => {
  current.status = status;
  current.confidentiality_level = "L2";
  current.pa_ids = [77, 78];
  current.pa_people = [{ id: 77, name: "人员甲", employee_no: "E077" }, { id: 78, name: "人员乙", employee_no: "E078" }];
  current.qa_lead_ids = [78];
  current.qa_lead_people = [{ id: 78, name: "人员乙", employee_no: "E078" }];
  render(detail());
  fireEvent.click(await screen.findByRole("button", { name: "编辑基础信息" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).queryByLabelText("关键进展")).not.toBeInTheDocument();
  expect(within(dialog).queryByLabelText("单价")).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText("终端"), { target: { value: "平台甲" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "保存项目" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch.mock.calls[0][1].body).toEqual({ version: 3, terminal: "平台甲" });
});

it("does not expose the basics editor to progress-only permissions", async () => {
  current.can_edit_basics = false;
  current.can_update_progress = true;
  render(detail({ ...caps, operations: { "annotation.view_project": true, "annotation.update_project_progress": true } }));
  await screen.findByRole("heading", { name: current.project_name });
  expect(screen.queryByRole("button", { name: "编辑基础信息" })).not.toBeInTheDocument();
});

it("keeps the 8 PMO basic fields read-only for a pure PM even when can_edit_basics is true", async () => {
  current = {
    ...initial,
    can_edit: true,
    can_edit_basics: true,
    can_update_progress: true,
    business_type: "文本",
    confidentiality_level: "L2",
    terminal: "端侧",
    project_tag: "标签",
    risk_level: "LOW",
    remarks: "旧备注",
    editable_fields: [
      "remarks",
      "management_document_url",
      "key_progress",
      "pa_ids",
      "qa_lead_ids",
      "deputy_pm_id",
      "mentor_pm_id",
    ],
  };
  render(detail({ ...caps, operations: { ...caps.operations, "annotation.update_project_progress": true } }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑项目资料" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByDisplayValue("人员配置项目")).toHaveAttribute("readonly");
  expect(within(dialog).getByDisplayValue("端侧")).toHaveAttribute("readonly");
  fireEvent.change(within(dialog).getByLabelText("备注"), { target: { value: "新进展备注" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "保存项目" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch.mock.calls[0][1].body).toEqual({ version: 3, remarks: "新进展备注" });
});


it("keeps project detail and personnel tab intact for a member-only reader when reconcile capabilities returns 404", async () => {
  current = {
    ...initial,
    can_edit: false,
    can_edit_basics: false,
    can_update_progress: false,
    can_view_history: false,
    member_only_read: true,
    member_actions: ["project_read", "output_read", "recruitment_read"],
  };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/external-people/reconcile-capabilities")) {
      return { error: { detail: "Not Found" }, response: new Response(null, { status: 404 }) };
    }
    if (path.endsWith("/personnel")) {
      return ok([
        { key: "pm", employee_no: "E001", name: current.pm_name, position: "经理", roles: ["PM"], sources: ["职责配置"] },
        { key: "qa", employee_no: "MCE00000436", name: "成员甲", position: "质检", roles: ["QA"], sources: ["职责配置"] },
      ]);
    }
    if (path.endsWith("/children")) return ok({ count: 0, items: [] });
    if (path.endsWith("/candidates")) return ok({ counts: { all: 0, pending: 0, training: 0, passed: 0, eliminated: 0, abandoned: 0 }, is_terminal: false, total: 0, items: [] });
    if (path.endsWith("/training-policy")) return ok({ days: 3, version: 1, can_configure: false });
    return ok(current);
  });
  render(detail({ ...caps, operations: { "annotation.view_project": true } }));
  await peopleTab();
  expect(await within(await screen.findByRole("group", { name: "项目管理人员" })).findByText("成员甲")).toBeVisible();
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/external-people/reconcile-capabilities"))).toBe(true));
  expect(screen.getByRole("heading", { name: current.project_name })).toBeVisible();
  expect(screen.queryByRole("button", { name: "历史外部人员补齐" })).not.toBeInTheDocument();
  expect(screen.queryByText(/当前无权访问或记录不存在/)).not.toBeInTheDocument();
});

it.each([true, false])("offers quotation maintenance without signing access only with amendment authority (%s)", async permitted => {
  current.quotation_summary = { quote_id: 9, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false, pricing_method: "计件", unit_price: "1.25" };
  const navigate = vi.fn();
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectDetail id={25} manageAll={permitted} navigate={navigate} capabilities={{ ...caps, operations: { ...caps.operations, "annotation.view_quotation": true, "annotation.apply_quotation_amendment": permitted } }} /></AppProviders></ConfigProvider>);
  await screen.findByRole("heading", { name: current.project_name });
  if (permitted) {
    expect(get.mock.calls.some(([path]) => path.endsWith("/quotation-amendment-context"))).toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "修改报价" }));
    expect(get.mock.calls.filter(([path]) => path.endsWith("/quotation-amendment-context"))).toHaveLength(1);
    expect(navigate).toHaveBeenCalledWith("/quotations/25/amend");
  } else {
    expect(get.mock.calls.some(([path]) => path.endsWith("/quotation-amendment-context"))).toBe(false);
    expect(screen.queryByRole("menuitem", { name: "修改报价" })).not.toBeInTheDocument();
  }
});

it("keeps independent attendance and recruitment entry points alongside member reads", async () => {
  current = { ...initial, member_only_read: false,
    member_actions: ["project_read", "recruitment_read", "monthly_attendance_read"] };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/member-progress/{section}")) return ok({
      count: 1, items: [{ id: 4, label: "招聘 #4", status: "PENDING_REVIEW", updated_at: "2026-12-28T00:00:00Z" }],
    });
    if (path.endsWith("/metrics")) return ok({ output: null, attendance: null });
    if (path.endsWith("/options")) return ok({ capabilities: { can_submit: false } });
    if (path.endsWith("/recruitment-requests") || path.endsWith("/children")) return ok({ total: 0, count: 0, items: [] });
    return ok(current);
  });
  render(detail({ ...caps, operations: { "annotation.view_project": true,
    "annotation.view_monthly_attendance": true, "hr.view_recruitment_requests": true } }));
  fireEvent.click(await screen.findByRole("tab", { name: "招聘" }));
  expect(await screen.findByText("招聘 #4")).toBeVisible();
  expect(get.mock.calls.some(([path]) => path.endsWith("/recruitment-requests"))).toBe(true);
  fireEvent.click(screen.getByRole("tab", { name: "出勤" }));
  expect(await screen.findByRole("button", { name: "查看 PM 月度出勤" })).toBeVisible();
  fireEvent.click(screen.getByText("出勤明细"));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/metrics"))).toBe(true));
});

it("opens only member-scoped progress, signing and PM-month attendance", async () => {
  const signing = {
    required: true, state: "PENDING" as const, version: 1, can_manage: false,
    can_view_quotation: false, quote_id: null, quote_round: null, latest_quote_status: null,
    has_newer_quote: false, aidp_project_id: "A-25", aidp_subproject_id: "",
    signing_confirmation_result: "", signing_confirmed_at: null, signing_file_id: null,
    signing_file_name: "", signing_file_content_type: "",
  };
  current = { ...initial, can_edit: false, can_edit_basics: false, member_only_read: true,
    member_actions: ["project_read", "recruitment_read", "signing_read", "monthly_attendance_read", "cost"],
    signing_summary: signing };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/children")) return ok({ count: 0, items: [] });
    if (path.endsWith("/member-progress/{section}")) return ok({ count: 1, items: [{ id: 1, label: "招聘 #1", status: "PENDING_REVIEW", updated_at: "2026-12-28T00:00:00Z" }] });
    if (path.endsWith("/member-attendance")) return ok({ count: 1, total_days: "18", missing_count: 0, items: [{ id: 2, name: "成员甲", attendance_days: "18", role: "ANNOTATOR", effective_at: "2026-12-01T00:00:00Z" }] });
    if (path.endsWith("/signing")) return ok({ ...signing, project_id: 25, evidence_restricted: true, history: [] });
    return ok(current);
  });
  render(detail({ ...caps, operations: { "annotation.view_project": true, "hr.view_recruitment_requests": true } }));
  fireEvent.click(await screen.findByRole("tab", { name: "招聘" }));
  expect(await screen.findByText("招聘 #1")).toBeVisible();
  expect(screen.queryByRole("button", { name: "发起提报" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "成本与利润" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看签单情况" }));
  expect(await screen.findByText("A-25")).toBeVisible();
  expect(screen.getByRole("tab", { name: "签单资料" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByText("签单凭证")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "填写签单" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "出勤" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看 PM 月度出勤" }));
  expect(await screen.findByText("成员甲")).toBeVisible();
  expect(screen.getByText("合计 18 天")).toBeVisible();
  expect(get.mock.calls.some(([path]) => /\/metrics$|\/hr\/recruitment-requests|\/customer-information/.test(path))).toBe(false);
  expect(get.mock.calls.find(([path]) => path.endsWith("/member-attendance"))?.[1].params)
    .toMatchObject({ path: { project_id: 25 }, query: { month: expect.stringMatching(/^\d{4}-\d{2}$/) } });
  const input = screen.getByLabelText("出勤月份");
  const next = input.getAttribute("value") === "2026-09" ? "2026-10" : "2026-09";
  get.mockResolvedValueOnce(ok({ count: 0, total_days: null, missing_count: 0, items: [] }));
  fireEvent.change(input, { target: { value: next } });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.blur(input);
  expect(await screen.findByText("暂无记录")).toBeVisible();
  expect(screen.queryByText("成员甲")).not.toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/member-attendance")).at(-1)?.[1].params)
    .toMatchObject({ path: { project_id: 25 }, query: { month: next } });
});
