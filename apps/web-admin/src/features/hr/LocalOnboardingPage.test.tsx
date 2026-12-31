import { readFileSync } from "node:fs";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../projects/api";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { hrApi, type LocalOnboardingAccountPage, type LocalOnboardingRow, type LocalTrainingRow, type OnboardingPreparation } from "./api";
import { LocalOnboardingPage } from "./LocalOnboardingPage";

beforeEach(() => {
  clearAllPersistedPageStates();
});

vi.mock("./api", () => ({ hrApi: { localOnboardingAccount: vi.fn(), localOnboardingAccounts: vi.fn(), localOnboardingAccountsPage: vi.fn(), simulateLocalContractLaunch: vi.fn(),
  localTrainingCandidates: vi.fn(), simulateLocalOnboardingAccount: vi.fn(), localRegistrationOptions: vi.fn(),
  retryFormalRegistration: vi.fn(), requestCompanyAccount: vi.fn(), onboardingPreparation: vi.fn(), saveOnboardingPreparation: vi.fn(), onboardingPreparationOptions: vi.fn(),
  recheckOnboardingAnomaly: vi.fn(), resolveOnboardingAnomaly: vi.fn() } }));

function pageOf(rows: LocalOnboardingRow[], total = rows.length): LocalOnboardingAccountPage {
  const projects = Array.from(new Set(rows.flatMap(row => row.project ? [row.project] : [])));
  return { items: rows, total, page: 1, page_size: 20, filter_options: { projects } };
}

beforeEach(() => {
  vi.mocked(hrApi.localOnboardingAccounts).mockReset().mockResolvedValue([]);
});

it.each([
  ["review", "created", "激活待核对"],
  ["waiting", "created", "已创建、待激活"],
  ["activated", "activated", "已激活"],
] as const)("shows the %s activation result consistently to a read-only user", async (state, status, label) => {
  const row: LocalOnboardingRow = {
    id: 23, recruitment_number: "REC-23", person_name: "核验样例", employee_no: "MCE00000023",
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status, activation_state: state, evidence_source: "existing_binding" },
    contract_status: "unknown", contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: false, can_simulate: false, can_request_account: false,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.requestCompanyAccount).mockClear();
  vi.mocked(hrApi.simulateLocalOnboardingAccount).mockClear();
  render(<LocalOnboardingPage initialId={row.id} />);
  const table = within(await screen.findByRole("region", { name: "入职清单表格区" }));
  expect(await table.findByRole("cell", { name: label })).toBeInTheDocument();
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText("展开详情").closest("summary")).toHaveTextContent(label);
  expect(dialog.queryByRole("button", { name: "办理企业账号" })).not.toBeInTheDocument();
  expect(hrApi.requestCompanyAccount).not.toHaveBeenCalled();
  expect(hrApi.simulateLocalOnboardingAccount).not.toHaveBeenCalled();
});

it("shows all onboarding anomalies with handoff and review reasons", async () => {
  const row: LocalOnboardingRow = {
    id: 29, recruitment_number: "QA-29", person_name: "异常提醒人员", employee_no: "MCE00000029",
    project: "已结束项目", training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "pending" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] }, registration_blockers: [],
    recruitment_link_verified: true, training_account_followup_required: false, can_manage: false, can_simulate: false,
    anomalies: [
      { id: 1, kind: "ACCOUNT_UNACTIVATED", state: "OPEN", recipient_role: "HR", recipient_user_id: null,
        recipient_name: null, reminder_date: "2026-11-10", priority: false, reason: "企业账号尚未激活", handoff_basis: "project_ended", resolved_at: null },
      { id: 2, kind: "CONTRACT_UNSIGNED", state: "NEEDS_REVIEW", recipient_role: "HR", recipient_user_id: null,
        recipient_name: null, reminder_date: "2026-11-10", priority: true, reason: "合同签署结果待核对", handoff_basis: "project_ended", resolved_at: null },
      { id: 3, kind: "MATERIAL_INCOMPLETE", state: "RESOLVED", recipient_role: "HR", recipient_user_id: null,
        recipient_name: null, reminder_date: "2026-11-10", priority: true, reason: null, handoff_basis: "project_ended", resolved_at: "2026-11-11T00:00:00Z",
        dispatches: [{ id: 301, channel: "INTERNAL_TODO", recipient_key: "hr:1", recipient_user_id: null, state: "NOT_REQUIRED", attempt_count: 0, queued_at: "2026-11-10T00:00:00Z", last_attempt_at: null, sent_at: null, provider_reference: null, failure_reason: "异常已解决，无需发送提醒" }] },
    ],
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={row.id} />);
  const dialog = within(await screen.findByRole("dialog"));
  const panel = within(dialog.getByRole("region", { name: "入职异常提醒" }));
  fireEvent.click(panel.getByRole("button", { name: "展开全部 2 类待处理" }));
  expect(panel.getByText("企业账号未激活")).toBeInTheDocument();
  expect(panel.getByText("合同未签")).toBeInTheDocument();
  expect(panel.getByText(/合同签署结果待核对/)).toBeInTheDocument();
  // 已解决的历史记录默认折叠在底部「已解决历史（1 条）」
  expect(panel.queryByText("入职资料不全")).not.toBeInTheDocument();
  fireEvent.click(panel.getByRole("button", { name: "已解决历史（1 条）" }));
  expect(panel.getByText("入职资料不全")).toBeInTheDocument();
  expect(panel.getAllByText(/项目已结束，转交人事/)).toHaveLength(3);
  expect(panel.getAllByText("重点提醒")).toHaveLength(2);
  expect(panel.getByText(/无需发送/)).toBeInTheDocument();
});

it("groups same-kind anomalies across multiple recipients into one card and collapses resolved history", async () => {
  const row: LocalOnboardingRow = {
    id: 32, recruitment_number: "QA-32", person_name: "分组提醒人员", employee_no: "MCE00000032",
    project: "项目A", training_passed_date: "2026-12-20", hiring_confirmed: true, registration_completed: false,
    account: { status: "pending" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["account_activation"],
    recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_simulate: false, can_prepare: true, can_request_account: true,
    anomalies: [
      {
        id: 501, kind: "ACCOUNT_UNACTIVATED", state: "OPEN", recipient_role: "HR", recipient_user_id: 10,
        recipient_name: "肖顺", reminder_date: "2026-12-29", priority: false, reason: "企业飞书账号尚未激活",
        handoff_basis: null, resolved_at: null,
        dispatches: [{ id: 1, channel: "INTERNAL_TODO", recipient_key: "hr:10", recipient_user_id: 10, state: "SENT", attempt_count: 1, queued_at: "2026-12-29T01:00:00Z", last_attempt_at: null, sent_at: "2026-12-29T01:00:05Z", provider_reference: null, failure_reason: null }],
      },
      {
        id: 502, kind: "ACCOUNT_UNACTIVATED", state: "OPEN", recipient_role: "DEPARTMENT_MANAGER", recipient_user_id: null,
        recipient_name: null, reminder_date: "2026-12-30", priority: true, reason: "企业飞书账号尚未激活",
        handoff_basis: null, resolved_at: null,
        dispatches: [{ id: 2, channel: "INTERNAL_TODO", recipient_key: "dm:0", recipient_user_id: null, state: "BLOCKED", attempt_count: 0, queued_at: "2026-12-30T01:00:00Z", last_attempt_at: null, sent_at: null, provider_reference: null, failure_reason: "未配置部门经理" }],
      },
      {
        id: 503, kind: "INTENT_UNCONFIRMED", state: "RESOLVED", recipient_role: "HR", recipient_user_id: 10,
        recipient_name: "肖顺", reminder_date: "2026-12-28", priority: false, reason: null,
        handoff_basis: null, resolved_at: "2026-12-28T05:00:00Z",
      },
    ],
  };
  const navigate = vi.fn();
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.resolveOnboardingAnomaly).mockReset().mockResolvedValue({ ...row.anomalies![0], state: "RESOLVED", reason: null });
  render(<LocalOnboardingPage initialId={row.id} navigate={navigate} canDispatchContracts />);
  const dialog = within(await screen.findByRole("dialog"));

  // 维护按钮收拢在入职概要区块内
  const summarySection = within(dialog.getByRole("region", { name: "入职概要" }));
  expect(summarySection.getByRole("button", { name: "维护入职意愿和任职信息" })).toBeInTheDocument();

  // 同一类型的 2 条待处理通知合并为 1 张卡片，展示最新日期与各对象送达状态
  const panel = within(dialog.getByRole("region", { name: "入职异常提醒" }));
  expect(panel.getByText("待处理 1 类（2 条通知）")).toBeInTheDocument();
  expect(panel.getAllByText("企业账号未激活")).toHaveLength(1);
  expect(panel.getByText("提醒日期：2026-12-30")).toBeInTheDocument();
  expect(panel.getByText("人事（肖顺） · 提醒已发送")).toBeInTheDocument();
  expect(panel.getByText("部门经理 · 接收人待配置")).toBeInTheDocument();

  // 已解决历史默认折叠，点击后展开
  expect(panel.queryByText("入职意愿待确认")).not.toBeInTheDocument();
  fireEvent.click(panel.getByRole("button", { name: "已解决历史（1 条）" }));
  expect(panel.getByText("入职意愿待确认")).toBeInTheDocument();

  // 合并卡片确认已解决会依次处理该组全部待处理记录
  fireEvent.click(panel.getByRole("button", { name: /确认已解决/ }));
  const confirmPop = await screen.findByText("确认已解决该入职异常？");
  const popEl = confirmPop.closest(".ant-popover") as HTMLElement;
  fireEvent.click(within(popEl).getByRole("button", { name: /确认已解决/ }));
  await waitFor(() => {
    expect(hrApi.resolveOnboardingAnomaly).toHaveBeenCalledWith(501);
    expect(hrApi.resolveOnboardingAnomaly).toHaveBeenCalledWith(502);
  });

  // 建档条件与合同区提供快捷引导入口，且不再跳转飞书同步中心
  const checksSection = within(dialog.getByRole("region", { name: "建档条件" }));
  expect(checksSection.getByRole("button", { name: "办理/核对账号" })).toBeInTheDocument();
  expect(checksSection.queryByRole("link", { name: /飞书同步中心/ })).not.toBeInTheDocument();
  expect(checksSection.getByText("请联系管理员核对飞书账号映射")).toBeInTheDocument();
  expect(checksSection.getByRole("button", { name: "去发起电子合同" })).toBeInTheDocument();
  const contractSection = within(dialog.getByRole("region", { name: "合同" }));
  expect(contractSection.getByRole("button", { name: "发起电子合同" })).toBeInTheDocument();
});

it("keeps an empty anomaly section for rows from older API responses", async () => {
  const row: LocalOnboardingRow = {
    id: 30, recruitment_number: "QA-30", person_name: "旧数据人员", employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: false, registration_completed: false,
    account: { status: "pending" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] }, registration_blockers: [],
    recruitment_link_verified: false, training_account_followup_required: false, can_manage: false, can_simulate: false,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={row.id} />);
  const dialog = within(await screen.findByRole("dialog"));
  expect(within(dialog.getByRole("region", { name: "入职异常提醒" })).getByText("暂无异常提醒")).toBeInTheDocument();
});

it("rechecks anomalies and only offers resolve to a user who can process onboarding", async () => {
  const row: LocalOnboardingRow = {
    id: 31, recruitment_number: "QA-31", person_name: "异常办理人员", employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "activated" }, contract_status: "signed",
    contract_launch: { status: "pending", task_id: null, missing: [] }, registration_blockers: [],
    recruitment_link_verified: true, training_account_followup_required: false, can_manage: true, can_simulate: false,
    anomalies: [{ id: 31, kind: "CONTRACT_UNSIGNED", state: "OPEN", recipient_role: "HR", recipient_user_id: 1,
      recipient_name: "人事", reminder_date: "2026-11-20", priority: false, reason: "合同尚未取得有效签署结果",
      handoff_basis: null, resolved_at: null }],
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.recheckOnboardingAnomaly).mockResolvedValue({ ...row.anomalies![0], state: "RESOLVED", reason: null });
  vi.mocked(hrApi.resolveOnboardingAnomaly).mockResolvedValue({ ...row.anomalies![0], state: "RESOLVED", reason: null });
  render(<LocalOnboardingPage initialId={row.id} />);
  const panel = within(await screen.findByRole("region", { name: "入职异常提醒" }));
  fireEvent.click(panel.getByRole("button", { name: "重新核对" }));
  await waitFor(() => expect(hrApi.recheckOnboardingAnomaly).toHaveBeenCalledWith(31));
  const resolve = await panel.findByRole("button", { name: /确认已解决/ });
  await waitFor(() => expect(resolve).not.toBeDisabled());
  fireEvent.click(resolve);
  const confirmPop = await screen.findByText("确认已解决该入职异常？");
  const popEl = confirmPop.closest(".ant-popover") as HTMLElement;
  fireEvent.click(within(popEl).getByRole("button", { name: /确认已解决/ }));
  await waitFor(() => expect(hrApi.resolveOnboardingAnomaly).toHaveBeenCalledWith(31));
});

it("puts account handling on the top step when simulation is unavailable", async () => {
  const row: LocalOnboardingRow = {
    id: 81, recruitment_number: "QA-81", person_name: "账号办理人员", employee_no: "MCE00000081",
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "pending" }, contract_status: "unknown", contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["account_activation"], recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_simulate: false, can_request_account: true,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  let resolveRequest!: (value: { state: "queued"; reference: string }) => void;
  vi.mocked(hrApi.requestCompanyAccount).mockReturnValue(new Promise(resolve => { resolveRequest = resolve; }));
  render(<LocalOnboardingPage initialId={row.id} />);
  const dialog = await screen.findByRole("dialog");
  const primary = within(dialog).getAllByRole("button", { name: "办理企业飞书账号" })[0];
  expect(primary).toBeInTheDocument();
  fireEvent.click(primary);
  expect(primary).toBeDisabled();
  expect(within(dialog).getByText("展开详情").closest("details")).toHaveAttribute("open");
  expect(hrApi.requestCompanyAccount).toHaveBeenCalledWith(row.id);
  resolveRequest({ state: "queued", reference: "request-81" });
  await waitFor(() => expect(primary).not.toBeDisabled());
});

it("shows unknown creation separately, retries the original request and lets a reader see the evidence", async () => {
  const row: LocalOnboardingRow = {
    id: 82, recruitment_number: "QA-82", person_name: "验证人员", employee_no: "MCE00000082",
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "pending" }, contract_status: "unknown", contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_simulate: false, can_request_account: true,
    account_request: { state: "unknown", reference: "original-request", reason: "原请求结果尚未查明" },
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.requestCompanyAccount).mockResolvedValue({ state: "queued", reference: "original-request" });
  render(<LocalOnboardingPage initialId={82} />);
  const dialog = await screen.findByRole("dialog");
  const details = within(dialog).getByText("展开详情").closest("details");
  fireEvent.click(within(dialog).getAllByRole("button", { name: "核对原创建请求" })[0]);
  expect(details).toHaveAttribute("open");
  expect(await within(dialog).findByText("已受理，请刷新查看办理结果。")).toBeInTheDocument();
  expect(hrApi.requestCompanyAccount).toHaveBeenCalledWith(82);
  vi.mocked(hrApi.localOnboardingAccountsPage).mockResolvedValue(pageOf([{ ...row, can_request_account: false,
    account_request: { state: "bound", reference: "original-request" },
    account: { status: "created", evidence_source: "original_request", activation_state: "review",
      last_confirmed_activation_state: "waiting", last_confirmed_activation_at: "2026-11-10T05:00:00Z" },
  }]));
  const refreshAccount = within(dialog).getByRole("button", { name: "刷新账号结果" });
  await waitFor(() => expect(refreshAccount).toBeEnabled());
  fireEvent.click(refreshAccount);
  expect(await within(dialog).findByText("查回原创建请求")).toBeInTheDocument();
  expect(within(dialog).getByText("待核实原创建时间")).toBeInTheDocument();
  expect(within(dialog).getByText("上次能确认的结果")).toBeInTheDocument();
  expect(within(dialog).getByText(/^已核实未激活（/)).toBeInTheDocument();
  expect(within(dialog).queryByText("已受理，请刷新查看办理结果。")).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "办理企业账号" })).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "重新核对激活" })).not.toBeInTheDocument();
});

it("retries the original formal case and opens the same waiting employee", async () => {
  const row: LocalOnboardingRow = {
    id: 62, recruitment_number: "QA-62", person_name: "验证人员", employee_no: "MCE00000062",
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "activated" }, contract_status: "unknown", contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["save_failed"], recruitment_link_verified: true, training_account_followup_required: false, can_manage: true, can_simulate: false,
    formal_registration: { state: "failed", version: "case-version", can_retry: true },
  };
  vi.mocked(hrApi.retryFormalRegistration).mockResolvedValue({ state: "registered", person_id: 84, blockers: [] });
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValueOnce(pageOf([row])).mockResolvedValue(pageOf([{
    ...row, registration_completed: true, registration_blockers: [],
    formal_registration: {state: "registered", version: "new-version", can_retry: false, person_id: 84},
  }]));
  render(<LocalOnboardingPage initialId={row.id} />);
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(await dialog.findByRole("button", {name: "重新建档"}));
  await waitFor(() => expect(hrApi.retryFormalRegistration).toHaveBeenCalledWith(62, "case-version"));
  expect(await dialog.findByRole("link", {name: "查看人员档案"})).toHaveAttribute("href", "/people/84");
  expect(dialog.getByText("待签合同")).toBeInTheDocument();
  expect(dialog.queryByRole("button", {name: "重新建档"})).not.toBeInTheDocument();
});

it("shows a verified company task on the completed case and identifies missing signing-table lookup", async () => {
  const row: LocalOnboardingRow = {
    id: 27, recruitment_number: "QA-27", person_name: "签署验证人员", employee_no: "MCE00000027",
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: true,
    account: { status: "activated" }, contract_status: "signed", signing_table_lookup_missing: true,
    contract_launch: {status: "launched", task_id: "QA-company-task", missing: []},
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false, can_manage: false, can_simulate: false,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={27} />);
  const dialog = within(await screen.findByRole("dialog"));
  expect(within(dialog.getByRole("region", { name: "建档条件" })).getByText("已完成", { exact: true })).toBeInTheDocument();
  expect(dialog.getByText("QA-company-task")).toBeInTheDocument();
  expect(dialog.getByText(/已按原员工编号和本次签署任务核对/)).toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: /模拟.*签署/ })).not.toBeInTheDocument();
});

it("combines a specific missing item with search and signing status without treating unverified records as complete", async () => {
  const base: LocalOnboardingRow = {
    id: 1, recruitment_number: "DEMO-101", person_name: null, employee_no: null,
    project: "测试项目", training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "pending" }, contract_status: "signed",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["personal_data", "account_activation"],
    recruitment_link_verified: true, training_account_followup_required: false, can_manage: false, can_simulate: false,
  };
  const allRows = [
    base,
    { ...base, id: 2, recruitment_number: "DEMO-102", contract_status: "unsigned" as const },
    { ...base, id: 3, recruitment_number: "DEMO-103", recruitment_link_verified: false },
    { ...base, id: 4, recruitment_number: "OTHER-104", registration_blockers: ["account_activation"] },
  ];
  const load = vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockImplementation(async (query) => {
    const q = (query.q ?? "").trim().toLowerCase();
    const filtered = allRows.filter(item =>
      (!q || (item.recruitment_number ?? "").toLowerCase().includes(q)) &&
      (!query.contract_status || item.contract_status === query.contract_status) &&
      (!query.materials_status ||
        ((item.material_check || item.recruitment_link_verified) &&
          item.registration_blockers.includes(query.materials_status))),
    );
    return pageOf(filtered);
  });
  render(<LocalOnboardingPage />);
  const table = within(screen.getByRole("region", { name: "入职清单表格区" }));
  expect(await table.findByText("关联待核对")).toBeInTheDocument();
  expect(table.getByText("齐全")).toBeInTheDocument();

  function select(filter: string, label: string) {
    fireEvent.mouseDown(screen.getByRole("combobox", { name: filter }));
    const option = document.querySelector<HTMLElement>(`.ant-select-dropdown .ant-select-item-option[title="${label}"]`);
    expect(option).not.toBeNull();
    fireEvent.click(option!);
  }

  fireEvent.change(screen.getByRole("textbox", { name: "搜索姓名或编号" }), { target: { value: "demo" } });
  select("资料完整情况", "入职资料待核验");
  select("合同签署情况", "已签署");
  await waitFor(() => expect(load).toHaveBeenLastCalledWith(
    { page: 1, page_size: 20, q: "demo", materials_status: "personal_data", contract_status: "signed" },
    expect.any(AbortSignal),
  ));
  await waitFor(() => expect(table.queryByText("DEMO-103")).not.toBeInTheDocument());
  expect(table.getByText("DEMO-101")).toBeInTheDocument();
  expect(table.queryByText("DEMO-102")).not.toBeInTheDocument();
  expect(table.queryByText("OTHER-104")).not.toBeInTheDocument();
  expect(screen.getByText("共 1 条")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith({ page: 1, page_size: 20 }, expect.any(AbortSignal)));
  expect(await screen.findByText("共 4 条")).toBeInTheDocument();
});

it("keeps the dialog and list visible while reloading after a contract launch", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: false, training_account_followup_required: false, can_manage: true, can_simulate: true,
  };
  let resolveRefresh!: (rows: LocalOnboardingAccountPage) => void;
  const refresh = new Promise<LocalOnboardingAccountPage>(resolve => { resolveRefresh = resolve; });
  const load = vi.mocked(hrApi.localOnboardingAccountsPage).mockReset()
    .mockResolvedValueOnce(pageOf([row])).mockReturnValueOnce(refresh);
  const launch = { status: "launched", task_id: "demo-contract-7", missing: [] } as const;
  vi.mocked(hrApi.simulateLocalContractLaunch).mockResolvedValue({ ...launch, missing: [] });
  render(<LocalOnboardingPage />);
  fireEvent.click(await screen.findByRole("button", { name: "办理入职清单 7" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).queryByRole("link", { name: "去候选人库" })).not.toBeInTheDocument();
  const account = within(dialog).getByText("展开详情").closest("details");
  account?.setAttribute("open", "");
  fireEvent.click(within(dialog).getByRole("button", { name: "模拟发起签约" }));

  await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
  expect(screen.getByRole("dialog")).toBe(dialog);
  expect(within(dialog).getByText("可以发起")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "DEMO-107" })).toBeInTheDocument();
  expect(dialog).toContainElement(account);
  expect(account).toHaveAttribute("open");
  await act(async () => resolveRefresh(pageOf([{ ...row, contract_launch: { ...launch, missing: [] } }])));
  expect(within(dialog).getByText("demo-contract-7")).toBeInTheDocument();
  expect(within(dialog).getByText("等待签署结果。")).toBeInTheDocument();
});


it("shows both recruitment numbers before confirming the onboarding link", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: false, training_account_followup_required: false, can_manage: true, can_simulate: false,
  };
  const candidate: LocalTrainingRow = {
    id: 8, source_record_id: "test-candidate", recruitment_number: "DEMO-107", number_verified: true,
    day_one_passed: true, day_one_outcome: "passed", day_two_outcome: null,
    onboarding_id: null, reserve_requirement: null, subsidy_amount: null, subsidy_days: null,
    can_edit: true, can_correct: false, can_create_onboarding: true,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValue([candidate]);
  const confirm = vi.mocked(hrApi.simulateLocalOnboardingAccount).mockResolvedValue(row.account);
  render(<LocalOnboardingPage initialId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "核对招聘编号关联" }));
  const review = within(screen.getByRole("region", { name: "招聘编号核对" }));
  expect(await review.findByText("候选人库已核验该编号。请确认是同一位候选人。")).toBeInTheDocument();
  expect(hrApi.localTrainingCandidates).toHaveBeenCalledWith(expect.any(AbortSignal), "DEMO-107");
  expect(review.getAllByText("DEMO-107")).toHaveLength(2);
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(review.getByRole("button", { name: "确认关联" }));
  await waitFor(() => expect(confirm).toHaveBeenCalledWith(7, "verify_materials"));
});


it("searches registration options and loads positions and managers for the selected department", async () => {
  const row: LocalOnboardingRow = {
    id: 7, recruitment_number: "DEMO-107", person_name: null, employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true,
    registration_completed: false, account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false, can_manage: true, can_simulate: true,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  const list = vi.mocked(hrApi.localRegistrationOptions).mockImplementation(async (_, kind) =>
    kind === "departments" ? [{ id: 12, label: "交付部 · 沐晨" }] : []);
  render(<LocalOnboardingPage initialId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "补充入职资料" }));

  const department = screen.getByRole("combobox", { name: "部门" });
  fireEvent.mouseDown(department);
  await waitFor(() => {
    expect(document.querySelector('.ant-select-item-option[title="交付部 · 沐晨"]')).not.toBeNull();
  });
  fireEvent.click(document.querySelector('.ant-select-item-option[title="交付部 · 沐晨"]')!);
  await waitFor(() => {
    expect(list).toHaveBeenCalledWith(7, "positions", 12, "", expect.any(AbortSignal));
    expect(list).toHaveBeenCalledWith(7, "managers", 12, "", expect.any(AbortSignal));
  });
});


it("shows applicant and HR gaps and saves a formal intention using the latest case version", async () => {
  const row: LocalOnboardingRow = {
    id: 19, recruitment_number: "FORMAL-19", person_name: "测试候选", employee_no: "MCE00000190",
    project: null, training_passed_date: "2026-11-18", hiring_confirmed: false, hiring_intent: "PENDING",
    registration_completed: false, account: { status: "pending" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["personal_data", "department", "account_activation"],
    material_check: { state: "INCOMPLETE", missing_fields: ["银行卡附件（正反面 PDF）"] },
    recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_prepare: true, can_simulate: false,
  };
  const current: OnboardingPreparation = {
    hiring_intent: "PENDING", version: "2026-11-18T07:30:00Z",
    department: null, position: null, manager: null, work_location: null, fields_to_review: [],
  };
  const updated = { ...current, version: "2026-11-18T07:30:01Z" };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.onboardingPreparation).mockReset().mockResolvedValueOnce(current).mockResolvedValue(updated);
  vi.mocked(hrApi.onboardingPreparationOptions).mockResolvedValue([]);
  const simulate = vi.mocked(hrApi.simulateLocalOnboardingAccount).mockClear();
  const save = vi.mocked(hrApi.saveOnboardingPreparation).mockReset()
    .mockRejectedValueOnce(new ApiError(409, "办理记录已变化，请重新读取核对"))
    .mockResolvedValue({ ...updated, hiring_intent: "CONFIRMED" });
  render(<LocalOnboardingPage initialId={19} />);

  const materials = within(await screen.findByRole("region", { name: "本人资料" }));
  expect(materials.getByText("待本人补齐")).toBeInTheDocument();
  expect(materials.getByText("本人须补齐 银行卡附件（正反面 PDF）")).toBeInTheDocument();
  expect(screen.getByText("待补齐：银行卡附件（正反面 PDF）")).toBeInTheDocument();
  expect(screen.getByText("部门待确认")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认入职意愿" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "维护入职意愿和任职信息" }));

  const panel = within(await screen.findByRole("region", { name: "人事维护" }));
  async function submit() {
    fireEvent.mouseDown(await panel.findByRole("combobox", { name: "入职意愿" }));
    const option = await waitFor(() => {
      const match = document.querySelector('.ant-select-item-option[title="确认入职"]');
      expect(match).not.toBeNull();
      return match!;
    });
    fireEvent.click(option);
    fireEvent.change(panel.getByRole("textbox", { name: "保存原因" }), { target: { value: "本人已确认" } });
    fireEvent.click(panel.getByRole("button", { name: "保存人事办理信息" }));
  }
  await submit();
  expect(await panel.findByText("办理记录已变化，请重新读取核对")).toBeInTheDocument();
  expect(panel.getByRole("button", { name: "保存人事办理信息" })).toBeDisabled();
  fireEvent.click(panel.getByRole("button", { name: "重新读取" }));
  await submit();
  expect(await panel.findByText("人事办理信息已保存")).toBeInTheDocument();
  expect(save).toHaveBeenLastCalledWith(19, {
    hiring_intent: "CONFIRMED", expected_version: updated.version, reason: "本人已确认",
    department_id: null, position_id: null, manager_id: null, work_location_id: null,
  });
  expect(simulate).not.toHaveBeenCalled();
});



it("shows a terminated checklist, pending account exit and the separate payroll result", async () => {
  const row: LocalOnboardingRow = {
    id: 89, candidate_id: 44, recruitment_number: "QA-89", person_name: "隔离培训样例", employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "activated" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: ["training_terminated"], recruitment_link_verified: true,
    training_terminated_at: "2026-11-19T06:00:00Z", training_account_followup_required: true,
    exit: { state: "requires_approval", account_cleanup: "awaiting_approval", subsidy_amount: null },
    can_manage: false, can_simulate: false, can_request_account: false,
    training_account_exit: {
      id: 73, state: "awaiting_approval", created_at: "2026-11-19T06:00:00Z",
      updated_at: "2026-11-19T06:00:00Z",
    },
    training_subsidy: {
      state: "generated", basis: "corrected", can_retry: false,
      money: { days: "1.8", unit_rate: 80, amount: 144, history: [] },
    },
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={row.id} />);
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("已终止")).toBeInTheDocument();
  expect(dialog.getByText("账号退出待办 #73")).toBeInTheDocument();
  expect(dialog.getByText("账号已激活，待飞书离职审批及实际移除。")).toBeInTheDocument();
  expect(dialog.queryByText(/补贴待核对状态/)).not.toBeInTheDocument();
  expect(dialog.getByText("144 元")).toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: "办理企业账号" })).not.toBeInTheDocument();
});

it("keeps verified recruitment link and complete materials in 已完成 when number_owner/identity block registration", async () => {
  const row: LocalOnboardingRow = {
    id: 80,
    candidate_id: 223,
    recruitment_number: "ZPL20261204001",
    person_name: "蛋小黄",
    employee_no: null,
    project: null,
    training_passed_date: "2026-12-04",
    hiring_confirmed: true,
    hiring_intent: "CONFIRMED",
    registration_completed: false,
    account: { status: "pending" },
    account_request: { state: "review", reference: "ref-80", reason: "候选人、工号或企业账号的归属待核对" },
    contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: ["尚未取得真实签署任务"] },
    recruitment_link_verified: true,
    material_check: { state: "COMPLETE", missing_fields: [] },
    registration_blockers: ["number_owner", "identity", "account_activation"],
    training_account_followup_required: false,
    can_manage: true,
    can_simulate: false,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={80} />);
  const dialog = within(await screen.findByRole("dialog"));
  const panel = within(dialog.getByRole("region", { name: "建档条件" }));
  const pendingHeading = panel.getByText("待处理", { exact: true });
  const doneRecruitment = panel.getByText("招聘编号关联").closest<HTMLElement>(".onboarding-dialog__check")!;
  const doneMaterials = panel.getByText("入职材料").closest<HTMLElement>(".onboarding-dialog__check")!;
  expect(within(doneRecruitment).getByText("已核对")).toBeInTheDocument();
  expect(within(doneMaterials).getByText("齐全")).toBeInTheDocument();
  expect(doneRecruitment.compareDocumentPosition(pendingHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(doneMaterials.compareDocumentPosition(pendingHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(panel.getByText("其他前置条件")).toBeInTheDocument();
  expect(panel.getByText(/原员工编号的预留归属待核对/)).toBeInTheDocument();
  expect(panel.getByText(/正式候选身份或归属待核对/)).toBeInTheDocument();
});

it("persists onboarding filters and pagination per account, syncs initialId, and returns to external origin on modal close", async () => {
  const rows: LocalOnboardingRow[] = Array.from({ length: 22 }, (_, index) => ({
    id: 100 + index,
    recruitment_number: `ONB-${100 + index}`,
    person_name: `新人${index}`,
    employee_no: null,
    project: index === 0 ? "项目甲" : "项目乙",
    training_passed_date: null,
    hiring_confirmed: true,
    registration_completed: index === 0,
    account: { status: "activated" },
    contract_status: index === 0 ? "signed" : "unsigned",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [],
    recruitment_link_verified: true,
    training_account_followup_required: false,
    can_manage: false,
    can_simulate: false,
    formal_registration: index === 0 ? { state: "registered", version: "v1", can_retry: false, person_id: 84 } : undefined,
  }));
  vi.mocked(hrApi.localOnboardingAccounts).mockReset().mockResolvedValue(rows);
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockImplementation(async (query) => {
    const q = (query.q ?? "").trim().toLowerCase();
    const filtered = q
      ? rows.filter(r => (r.recruitment_number ?? "").toLowerCase().includes(q) || (r.person_name ?? "").toLowerCase().includes(q))
      : rows;
    const page = query.page ?? 1;
    const pageSize = query.page_size ?? 20;
    const start = (page - 1) * pageSize;
    return {
      items: filtered.slice(start, start + pageSize),
      total: filtered.length,
      page,
      page_size: pageSize,
      filter_options: { projects: ["项目甲", "项目乙"] },
    };
  });

  const first = render(
    <PilotNavigationProvider path="/hr/onboarding" userId={1}>
      <LocalOnboardingPage />
    </PilotNavigationProvider>,
  );
  await screen.findByText("ONB-100");
  fireEvent.click(screen.getByTitle("2"));
  expect(await screen.findByText("ONB-120")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "搜索姓名或编号" }), { target: { value: "ONB-100" } });
  expect(await screen.findByText("共 1 条")).toBeInTheDocument();
  first.unmount();

  const restored = render(
    <PilotNavigationProvider path="/hr/onboarding" userId={1}>
      <LocalOnboardingPage />
    </PilotNavigationProvider>,
  );
  await screen.findByText("ONB-100");
  expect(screen.getByRole("textbox", { name: "搜索姓名或编号" })).toHaveValue("ONB-100");
  expect(await screen.findByText("共 1 条")).toBeInTheDocument();
  restored.unmount();

  // Different user starts with clean filters.
  const other = render(
    <PilotNavigationProvider path="/hr/onboarding" userId={2}>
      <LocalOnboardingPage />
    </PilotNavigationProvider>,
  );
  await screen.findByText("ONB-100");
  expect(screen.getByRole("textbox", { name: "搜索姓名或编号" })).toHaveValue("");
  expect(await screen.findByText("共 22 条")).toBeInTheDocument();
  other.unmount();

  // External origin navigation + stable prop sync + SPA person link.
  const navigate = vi.fn();
  const onCloseInitial = vi.fn();
  const routed = render(
    <PilotNavigationProvider path="/people/7" userId={1}>
      <LocalOnboardingPage navigate={navigate} onCloseInitial={onCloseInitial} />
    </PilotNavigationProvider>,
  );
  routed.rerender(
    <PilotNavigationProvider path="/hr/onboarding/100" userId={1}>
      <LocalOnboardingPage initialId={100} navigate={navigate} onCloseInitial={onCloseInitial} />
    </PilotNavigationProvider>,
  );
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("link", { name: "查看人员档案" }));
  expect(navigate).toHaveBeenCalledWith("/people/84");
  fireEvent.click(dialog.getByRole("button", { name: /close|关闭/i }));
  expect(navigate).toHaveBeenLastCalledWith("/people/7");
  expect(onCloseInitial).not.toHaveBeenCalled();
});

it("surfaces historical_name, material_identity, and account_directory instead of hiding them under green-style labels", async () => {
  const row: LocalOnboardingRow = {
    id: 81,
    person_name: "卡点王",
    recruitment_number: "R-81",
    employee_no: "MCE00000081",
    project: "项目81",
    training_passed_date: "2026-12-01",
    hiring_confirmed: true,
    registration_completed: false,
    account: { status: "activated" },
    contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    recruitment_link_verified: true,
    material_check: { state: "COMPLETE", missing_fields: [] },
    registration_blockers: ["historical_name", "material_identity", "account_directory"],
    training_account_followup_required: false,
    can_manage: true,
    can_simulate: false,
    can_request_account: false,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  render(<LocalOnboardingPage initialId={81} />);
  const dialog = within(await screen.findByRole("dialog"));
  const panel = within(dialog.getByRole("region", { name: "建档条件" }));
  expect(panel.getByText("主库已有同名人员，请核对历史档案")).toBeInTheDocument();
  expect(panel.getByText("本人资料与候选身份信息不一致")).toBeInTheDocument();
  expect(panel.getByText("企业通讯录与候选来源的对应关系待核对")).toBeInTheDocument();
  expect(panel.queryByText("已核对")).not.toBeInTheDocument();
  expect(panel.queryByText("齐全")).not.toBeInTheDocument();
  expect(panel.queryByText("已激活")).not.toBeInTheDocument();
});

it("lets HR choose employment_type with live contract type preview in preparation and surfaces contract template blockers", async () => {
  const row: LocalOnboardingRow = {
    id: 82,
    person_name: "分模板人员",
    recruitment_number: "R-82",
    employee_no: "MCE00000082",
    project: "项目82",
    training_passed_date: "2026-12-01",
    hiring_confirmed: false,
    hiring_intent: "PENDING",
    registration_completed: false,
    account: { status: "activated" },
    contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: ["请先区分「在校实习生」或「往届实习生」后再发起合同"] },
    recruitment_link_verified: true,
    material_check: { state: "COMPLETE", missing_fields: [] },
    registration_blockers: ["hiring_intent"],
    training_account_followup_required: false,
    can_manage: true,
    can_prepare: true,
    can_simulate: false,
    can_request_account: false,
  };
  const current: OnboardingPreparation = {
    hiring_intent: "CONFIRMED",
    employment_type: null,
    contract_type: null,
    version: "2026-12-08T01:00:00Z",
    department: null,
    position: null,
    manager: null,
    work_location: null,
    fields_to_review: [],
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([row]));
  vi.mocked(hrApi.onboardingPreparation).mockReset().mockResolvedValue(current);
  vi.mocked(hrApi.onboardingPreparationOptions).mockResolvedValue([]);
  const save = vi.mocked(hrApi.saveOnboardingPreparation).mockReset().mockResolvedValue({
    ...current,
    employment_type: "STUDENT_INTERN",
    contract_type: "实习生协议",
  });

  render(<LocalOnboardingPage initialId={82} />);
  expect(await screen.findByText(/发起前待处理：请先区分「在校实习生」或「往届实习生」后再发起合同/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "维护入职意愿和任职信息" }));
  const panel = within(await screen.findByRole("region", { name: "人事维护" }));
  expect(panel.getByText(/对应合同类型：未确认/)).toBeInTheDocument();

  fireEvent.mouseDown(await panel.findByRole("combobox", { name: "用工类型" }));
  fireEvent.click(await screen.findByText("在校实习生", { selector: ".ant-select-item-option-content" }));
  expect(await panel.findByText("对应合同类型：实习生协议")).toBeInTheDocument();

  fireEvent.change(panel.getByRole("textbox", { name: "保存原因" }), { target: { value: "确认实习生分类" } });
  fireEvent.click(panel.getByRole("button", { name: "保存人事办理信息" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(82, expect.objectContaining({
    employment_type: "STUDENT_INTERN",
    reason: "确认实习生分类",
  })));
});

it("persists onboarding filters and page across unmount and clears on reset", async () => {
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue({
    items: [],
    total: 35,
    page: 1,
    page_size: 20,
    filter_options: { projects: ["项目甲"] },
  });
  const first = render(
    <PilotNavigationProvider path="/hr/onboarding" userId={1}>
      <LocalOnboardingPage />
    </PilotNavigationProvider>,
  );
  fireEvent.change(await screen.findByPlaceholderText("姓名或编号"), { target: { value: "入职检索" } });
  await waitFor(() => expect(hrApi.localOnboardingAccountsPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "入职检索", page: 1 }),
    expect.any(AbortSignal),
  ));
  first.unmount();

  vi.mocked(hrApi.localOnboardingAccountsPage).mockClear();
  render(
    <PilotNavigationProvider path="/hr/onboarding" userId={1}>
      <LocalOnboardingPage />
    </PilotNavigationProvider>,
  );
  expect(await screen.findByPlaceholderText("姓名或编号")).toHaveValue("入职检索");
  await waitFor(() => expect(hrApi.localOnboardingAccountsPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "入职检索" }),
    expect.any(AbortSignal),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(hrApi.localOnboardingAccountsPage).toHaveBeenLastCalledWith(
    { page: 1, page_size: 20 },
    expect.any(AbortSignal),
  ));
});

it("keeps sticky right-fixed 操作 header stacked above scrolling headers in local onboarding list", async () => {
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([{
    id: 91,
    candidate_id: 910,
    person_name: "入职固定列测试员",
    recruitment_number: "RC-STICKY-91",
    employee_no: "MCE00000091",
    project: "固定表头项目",
    training_passed_date: "2026-12-08",
    hiring_confirmed: true,
    hiring_intent: "CONFIRMED",
    account: { status: "activated", activation_state: "activated", account: "u91", created_at: null, activated_at: null, abandoned_at: null, activation_check: "continue" },
    materials_complete: true,
    material_check: { state: "complete", missing_items: [] },
    recruitment_link_verified: true,
    contract_status: "unsigned",
    contract_launch: { status: "ready", missing: [] },
    registration_completed: false,
    registration_blockers: [],
    anomalies: [],
    can_manage: true,
    can_simulate: false,
    can_request_account: false,
    can_prepare: false,
  } as unknown as LocalOnboardingRow]));

  const uiCss = readFileSync("../../packages/ui/src/styles.css", "utf8");
  const theadRules = uiCss.match(/\.erp-table-region \.ant-table-thead > tr > th[\s\S]*?\}/g) ?? [];
  const style = document.createElement("style");
  style.textContent = theadRules.join("\n");
  document.head.appendChild(style);
  try {
    const { container } = render(
      <PilotNavigationProvider path="/hr/onboarding" userId={1}>
        <LocalOnboardingPage />
      </PilotNavigationProvider>,
    );
    await screen.findByText("入职固定列测试员");
    const tableRegion = container.querySelector(".erp-table-region");
    expect(tableRegion?.querySelector(".ant-table-sticky-holder")).not.toBeNull();

    const actionHeader = screen.getByRole("columnheader", { name: "操作" });
    const nameHeader = screen.getByRole("columnheader", { name: "姓名" });

    expect(actionHeader).toHaveClass("ant-table-cell-fix", "ant-table-cell-fix-end");
    expect(nameHeader).not.toHaveClass("ant-table-cell-fix");
    expect(Number(getComputedStyle(actionHeader).zIndex)).toBe(4);
    expect(Number(getComputedStyle(nameHeader).zIndex)).toBe(3);
    expect(Number(getComputedStyle(actionHeader).zIndex)).toBeGreaterThan(Number(getComputedStyle(nameHeader).zIndex));
    expect(container.querySelector(".erp-sticky-list")).not.toBeNull();
  } finally {
    style.remove();
  }
});

it("blocks a second contract launch until the off-page onboarding record has refreshed", async () => {
  const pageRow: LocalOnboardingRow = {
    id: 1, recruitment_number: "PAGE1-1", person_name: "首页新人", employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: false,
    registration_completed: false, account: { status: "pending" }, contract_status: "unknown",
    contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_simulate: false,
  };
  const offPageInitial: LocalOnboardingRow = {
    ...pageRow,
    id: 999,
    recruitment_number: "OFFPAGE-999",
    person_name: "跨页直达新人",
    hiring_confirmed: true,
    account: { status: "activated" },
    contract_launch: { status: "pending", task_id: null, missing: [] },
    can_simulate: true,
  };
  const offPageUpdated: LocalOnboardingRow = {
    ...offPageInitial,
    contract_launch: { status: "launched", task_id: "offpage-task-999", missing: [] },
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([pageRow]));
  let finishDetail!: (rows: LocalOnboardingRow[]) => void;
  const loadOne = vi.mocked(hrApi.localOnboardingAccounts).mockReset()
    .mockResolvedValueOnce([offPageInitial])
    .mockReturnValueOnce(new Promise<LocalOnboardingRow[]>(resolve => { finishDetail = resolve; }));
  const launch = vi.mocked(hrApi.simulateLocalContractLaunch).mockReset().mockResolvedValue(offPageUpdated.contract_launch);

  render(<LocalOnboardingPage initialId={999} />);
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("入职办理 · 跨页直达新人（OFFPAGE-999）")).toBeInTheDocument();
  fireEvent.click(dialog.getByRole("button", { name: "模拟发起签约" }));

  await waitFor(() => expect(loadOne).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(hrApi.localOnboardingAccountsPage).toHaveBeenCalledTimes(2));
  await act(async () => {});
  const button = dialog.getByRole("button", { name: "模拟发起签约" });
  fireEvent.click(button);
  expect(launch).toHaveBeenCalledOnce();
  expect(button).toBeDisabled();
  await act(async () => { finishDetail([offPageUpdated]); });
  expect(await dialog.findByText("offpage-task-999")).toBeInTheDocument();
  expect(dialog.getByRole("button", { name: "模拟签署中" })).toBeEnabled();
});

it("waits for the current account detail before reporting refresh success and retries a failed read", async () => {
  const row: LocalOnboardingRow = {
    id: 999, recruitment_number: "OFFPAGE-999", person_name: "跨页新人", employee_no: null,
    project: null, training_passed_date: null, hiring_confirmed: true, registration_completed: false,
    account: { status: "pending" }, account_request: { state: "unknown", reference: "original" },
    contract_status: "unknown", contract_launch: { status: "pending", task_id: null, missing: [] },
    registration_blockers: [], recruitment_link_verified: true, training_account_followup_required: false,
    can_manage: true, can_simulate: false, can_request_account: true,
  };
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([]));
  let failRead!: (error: Error) => void;
  let finishRead!: (rows: LocalOnboardingRow[]) => void;
  const loadOne = vi.mocked(hrApi.localOnboardingAccounts).mockResolvedValueOnce([row])
    .mockReturnValueOnce(new Promise<LocalOnboardingRow[]>((_, reject) => { failRead = reject; }))
    .mockResolvedValueOnce([row])
    .mockReturnValueOnce(new Promise<LocalOnboardingRow[]>(resolve => { finishRead = resolve; }));
  render(<AppProviders><LocalOnboardingPage initialId={row.id} /></AppProviders>);
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(await dialog.findByText("展开详情"));
  fireEvent.click(dialog.getByRole("button", { name: "刷新账号结果" }));
  await waitFor(() => expect(loadOne).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("账号结果已刷新")).not.toBeInTheDocument();
  await act(async () => { failRead(new Error("详情请求失败")); });
  expect(screen.queryByText("账号结果已刷新")).not.toBeInTheDocument();
  expect(dialog.getAllByRole("button", { name: "核对原创建请求" }).every(button => button.hasAttribute("disabled"))).toBe(true);
  fireEvent.click(dialog.getByRole("button", { name: /重试/ }));
  const refresh = await dialog.findByRole("button", { name: "刷新账号结果" });
  await waitFor(() => expect(refresh).toBeEnabled());
  fireEvent.click(refresh);
  await waitFor(() => expect(loadOne).toHaveBeenCalledTimes(4));
  expect(screen.queryByText("账号结果已刷新")).not.toBeInTheDocument();
  await act(async () => { finishRead([{ ...row, account: { status: "activated" } }]); });
  expect(await screen.findByText("账号结果已刷新")).toBeInTheDocument();
});

it("does not announce a successful list refresh before a failed response", async () => {
  let failRead!: (error: Error) => void;
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValueOnce(pageOf([]))
    .mockReturnValueOnce(new Promise<LocalOnboardingAccountPage>((_, reject) => { failRead = reject; }));
  render(<AppProviders><LocalOnboardingPage /></AppProviders>);
  await screen.findByText("共 0 条");
  const refresh = screen.getByRole("button", { name: /刷\s*新/ });
  await waitFor(() => expect(refresh).not.toHaveClass("ant-btn-loading"));
  fireEvent.click(refresh);
  await waitFor(() => expect(hrApi.localOnboardingAccountsPage).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("入职清单已刷新")).not.toBeInTheDocument();
  await act(async () => { failRead(new Error("清单请求失败")); });
  expect(await screen.findByText("无法读取入职清单")).toBeInTheDocument();
  expect(screen.queryByText("入职清单已刷新")).not.toBeInTheDocument();
});

it("renders flat material filter options without group headers and still filters normally", async () => {
  const load = vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf([]));
  render(<LocalOnboardingPage />);
  await screen.findByText("共 0 条");

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "资料完整情况" }));
  const dropdown = document.querySelector<HTMLElement>(".ant-select-dropdown:not(.ant-select-dropdown-hidden)");
  expect(dropdown).not.toBeNull();
  expect(dropdown!.querySelectorAll(".ant-select-item-group")).toHaveLength(0);
  expect(within(dropdown!).queryByText("资料状态")).not.toBeInTheDocument();
  expect(within(dropdown!).queryByText("本人资料与身份")).not.toBeInTheDocument();
  expect(within(dropdown!).queryByText("任职信息（人事维护）")).not.toBeInTheDocument();

  const option = dropdown!.querySelector<HTMLElement>('.ant-select-item-option[title="入职资料待核验"]');
  expect(option).not.toBeNull();
  fireEvent.click(option!);

  await waitFor(() => expect(load).toHaveBeenLastCalledWith(
    { page: 1, page_size: 20, materials_status: "personal_data" },
    expect.any(AbortSignal),
  ));
});

it("lists all pending onboarding rows read-only when an HR specialist only has view permission", async () => {
  const rows: LocalOnboardingRow[] = [
    {
      id: 201, recruitment_number: "HR005-1", person_name: "项目待入职", employee_no: "MCE00000201",
      project: "跨项目甲", training_passed_date: "2026-11-12", hiring_confirmed: false, registration_completed: false,
      account: { status: "pending" }, contract_status: "unsigned",
      contract_launch: { status: "pending", task_id: null, missing: [] }, registration_blockers: [],
      recruitment_link_verified: true, training_account_followup_required: false,
      can_manage: false, can_prepare: false, can_simulate: false, can_request_account: false, can_request_exit: false,
    },
    {
      id: 202, recruitment_number: "HR005-2", person_name: "部门待入职", employee_no: "MCE00000202",
      project: null, department: "交付一部", training_passed_date: "2026-11-13", hiring_confirmed: true, registration_completed: false,
      account: { status: "pending" }, contract_status: "unsigned",
      contract_launch: { status: "pending", task_id: null, missing: [] }, registration_blockers: [],
      recruitment_link_verified: true, training_account_followup_required: false,
      can_manage: false, can_prepare: false, can_simulate: false, can_request_account: false, can_request_exit: false,
    },
  ];
  vi.mocked(hrApi.localOnboardingAccountsPage).mockReset().mockResolvedValue(pageOf(rows));
  render(<AppProviders><LocalOnboardingPage /></AppProviders>);
  const table = within(await screen.findByRole("region", { name: "入职清单表格区" }));
  expect(await table.findByText("项目待入职")).toBeInTheDocument();
  expect(table.getByText("部门待入职")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /新增候选人/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /修改培训归属/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /办理企业/ })).not.toBeInTheDocument();
});
