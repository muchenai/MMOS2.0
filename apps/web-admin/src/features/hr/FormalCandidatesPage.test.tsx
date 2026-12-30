import type { ReactElement } from "react";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { act, fireEvent, render as renderPage, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { FormalCandidatesPage } from "./FormalCandidatesPage";

const api = vi.hoisted(() => ({
  candidatePage: vi.fn(),
  candidateDetail: vi.fn(),
  trainingScopeOptions: vi.fn(),
  assignTrainingScope: vi.fn(),
  recordLocalTrainingAction: vi.fn(),
  correctLegacyTrainingHistory: vi.fn(),
  issueOnboardingMaterialsLink: vi.fn(),
  requestCandidateSync: vi.fn(),
  previewCandidateSync: vi.fn(),
  candidateSyncJobs: vi.fn(),
  candidateSyncJob: vi.fn(),
}));

const trainingApi = vi.hoisted(() => ({
  arrivals: vi.fn(),
  checkouts: vi.fn(),
  resolve: vi.fn(),
  retryWriteback: vi.fn(),
}));

vi.mock("./api", () => ({ hrApi: api }));
vi.mock("./projectTrainingApi", () => ({ projectTrainingApi: trainingApi }));

const candidate = {
  id: 42, formal: true, name: "候选甲", employee_no: "MCE00000042", recruitment_number: "RC-42",
  first_day_status: "培训中", role: "质检工程师", work_location: "线上",
  project: "项目甲", recruiter: "联络员甲", day_two_outcome: null, onboarding_link_issue: null,
  can_edit: false, can_assign_scope: false, can_retry_training_link: false,
  can_issue_material_link: false, number_verified: false, source_record_id: "rec42",
  last_source_read_at: "2026-11-17T01:00:00Z",
  source_issues: ["recruitment_number_incomplete"],
};
const projectTraining = {
  id: 7, version: 1, project_id: 9, state: "training" as const, locked_days: 3,
  started_on: "2026-11-30", deadline_on: "2026-12-02", calendar_issue: "", overdue: false,
  assessed_at: null, can_assess: true, subsidy_days: null, subsidy_amount: null,
  writeback_state: "pending", writeback_error: "", can_retry_writeback: false,
  can_repair_schedule: false,
};

beforeEach(() => {
  vi.resetAllMocks();
  clearAllPersistedPageStates();
  window.history.replaceState(null, "", "/hr/candidates");
  api.candidatePage.mockResolvedValue({ items: [candidate], total: 25, page: 1, page_size: 20 });
  api.candidateDetail.mockResolvedValue({
    ...candidate, mapping_version: 1, source: { name: candidate.name, first_day_status: "通过" },
  });
  api.requestCandidateSync.mockResolvedValue({ id: "accepted-job", state: "PENDING" });
  api.previewCandidateSync.mockResolvedValue({ items: [], total: 0, has_more: false });
  api.candidateSyncJob.mockResolvedValue({
    id: "accepted-job", kind: "supplement", business_date: "2026-12-05", state: "PENDING",
    read_complete: false, mapping_version: 1, total: 0, results: [], counts: {}, can_retry: false,
  });
  trainingApi.arrivals.mockResolvedValue({ items: [], total: 0, filter_options: {} });
  trainingApi.checkouts.mockResolvedValue({ items: [], total: 0, can_resolve: false, filter_options: {} });
  trainingApi.resolve.mockResolvedValue(true);
});

function useRow(overrides: Record<string, unknown>) {
  const row = { ...candidate, ...overrides };
  api.candidatePage.mockResolvedValue({ items: [row], total: 25, page: 1, page_size: 20 });
  api.candidateDetail.mockResolvedValue({ ...row, source: {}, mapping_version: 1 });
}
const closedActions = { view: false, sync: false, supplement: false };

// Ant Design uses the same generated ID for selects and modal titles in its test build.
async function dialogForTitle(title: string) {
  const heading = await screen.findByText(title, { selector: ".ant-modal-title, .ant-modal-title span" });
  const dialog = heading.closest<HTMLElement>('[role="dialog"]')!;
  await waitFor(() => expect(dialog).toBeVisible());
  return dialog;
}

function render(page: ReactElement) {
  return renderPage(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>{page}</ConfigProvider></AppProviders>);
}

it("sends combined filters and paging to the API and shows source values separately", async () => {
  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />);
  await screen.findByRole("button", { name: "查看 候选甲" });
  expect(screen.queryByRole("button", { name: candidate.name })).not.toBeInTheDocument();
  expect(screen.getAllByRole("columnheader").map(column => column.textContent)).toEqual([
    "员工编号", "招聘编号", "姓名", "应聘岗位", "工作地点", "需求项目", "招聘联络人", "到岗日期", "培训进度与结果", "操作",
  ]);
  expect(screen.getByText(candidate.employee_no)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "从飞书同步" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByPlaceholderText("姓名、员工编号或招聘编号"), { target: { value: "RC-42" } });
  fireEvent.change(screen.getByPlaceholderText("工作地点"), { target: { value: "线上" } });
  fireEvent.click(screen.getByRole("button", { name: "查询候选人" }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "RC-42", work_location: "线上", page: 1, page_size: 20 }),
    expect.any(AbortSignal),
  ));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "RC-42", work_location: "线上", page: 2, page_size: 20 }),
    expect.any(AbortSignal),
  ));
  const trigger = screen.getByRole("button", { name: "查看 候选甲" });
  expect(trigger).toHaveStyle({ cursor: "pointer" });
  expect(trigger.closest("td")?.className).toMatch(/cell-fix-(right|end)/);
  fireEvent.click(trigger);
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("招聘编号 RC-42")).toBeVisible();
  expect(dialog.closest(".ant-modal-centered")).not.toBeNull();
  expect(document.querySelector(".ant-drawer")).toBeNull();
  expect(within(dialog).queryByRole("button", { name: "首日通过" })).not.toBeInTheDocument();
  fireEvent.click(await screen.findByText("最近一次成功读取的来源资料"));
  expect(screen.getByText("招聘编号待完整范围核验")).toBeInTheDocument();
  expect(screen.getByText("通过")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "核验招聘编号" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看入职资料" })).not.toBeInTheDocument();
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal));
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(screen.getByPlaceholderText("工作地点")).toHaveValue("线上");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
});

it("opens the full candidate detail route from the name column", async () => {
  const navigate = vi.fn();
  render(<FormalCandidatesPage syncPermissions={closedActions} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看候选人详情 候选甲" }));
  expect(navigate).toHaveBeenCalledWith("/hr/candidates/42");
});

it("submits the source scope version shown when HR opened the confirmation", async () => {
  const version = "a".repeat(64);
  useRow({ can_assign_scope: true });
  api.candidateDetail.mockResolvedValue({
    ...candidate, can_assign_scope: true, training_scope_version: version,
    source: { project: "项目乙" },
  });
  api.trainingScopeOptions.mockResolvedValue([{ id: 21, label: "项目乙（已核实）" }]);
  api.assignTrainingScope.mockResolvedValue(true);

  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />);
  const trigger = await screen.findByRole("button", { name: "办理 候选甲" });
  fireEvent.click(trigger);
  fireEvent.click(await screen.findByRole("button", { name: "核对培训归属" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "培训归属" }));
  fireEvent.click(await screen.findByText("项目乙（已核实）"));
  fireEvent.change(screen.getByRole("textbox", { name: "核对依据" }), { target: { value: "已核对来源项目" } });
  fireEvent.click(screen.getByRole("button", { name: "保存归属" }));

  await waitFor(() => expect(api.assignTrainingScope).toHaveBeenCalledWith(42, {
    kind: "project", target_id: 21, reason: "已核对来源项目", expected_version: version,
  }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(api.candidatePage).toHaveBeenCalledTimes(2);
});

it("opens only the selected row and uses the 2.14 project assessment for new training", async () => {
  const first = { ...candidate, training_flow: "project_v1", project_training: projectTraining, can_edit: true };
  const second = { ...candidate, id: 43, name: "候选乙", recruitment_number: "RC-43", can_edit: true,
    training_flow: "project_v1", project_training: projectTraining,
    day_one_passed: true, day_one_outcome: "passed", can_create_onboarding: true, number_verified: true };
  const done = { ...candidate, id: 44, name: "候选丙", can_edit: true, day_two_outcome: "passed",
    has_onboarding: true, onboarding_id: 19, material_intake_id: 7 };
  api.candidatePage.mockResolvedValue({ items: [first, second, done], total: 3, page: 1, page_size: 20 });
  api.candidateDetail.mockImplementation((id: number) => Promise.resolve([first, second, done].find(row => row.id === id)));
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  let dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("3 个工作日")).toBeVisible();
  expect(within(dialog).getByText("可在培训周期内提前评定")).toBeVisible();
  for (const label of ["第一天评定", "第二天评定", "第三天评定"]) {
    expect(within(dialog).getByRole("combobox", { name: label })).toBeEnabled();
  }
  expect(within(dialog).queryByRole("button", { name: /首日|次日|培训储备/ })).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "办理 候选乙" }));
  dialog = await dialogForTitle("候选乙");
  expect(within(dialog).getByText("招聘编号 RC-43")).toBeVisible();
  for (const label of ["第一天评定", "第二天评定", "第三天评定"]) {
    expect(within(dialog).getByRole("combobox", { name: label })).toBeEnabled();
  }
  expect(within(dialog).queryByRole("button", { name: /首日|次日|培训储备/ })).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "查看 候选丙" }));
  dialog = await dialogForTitle("候选丙");
  expect(within(dialog).getByText("逐日培训评定")).toBeVisible();
  expect(within(dialog).getByRole("combobox", { name: "第二天评定" })).toBeInTheDocument();
  expect(within(dialog).getByText("第二天通过")).toBeVisible();
  expect(within(dialog).getByRole("link", { name: "查看入职清单" })).toHaveAttribute("href", "/hr/onboarding/19");
  expect(within(dialog).getByRole("button", { name: "查看入职资料" })).toBeEnabled();
  expect(within(dialog).queryByRole("button", { name: /首日|次日|培训储备/ })).not.toBeInTheDocument();
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
});

it("shows the day-by-day assessment panel for a legacy candidate", async () => {
  useRow({ training_flow: "legacy", can_edit: true, day_one_passed: true, day_one_outcome: "passed" });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByRole("button", { name: "查看 候选甲" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("逐日培训评定")).toBeVisible();
  expect(within(dialog).getByRole("combobox", { name: "第一天评定" })).toBeInTheDocument();
  expect(within(dialog).getByRole("combobox", { name: "第二天评定" })).toBeInTheDocument();
  expect(within(dialog).getByText("第一天通过")).toBeVisible();
  expect(within(dialog).queryByRole("button", { name: /首日通过|次日通过|培训储备$/ })).not.toBeInTheDocument();
});

it("keeps correction reasons, downstream consequences and the recovery controls in the same workflow", async () => {
  useRow({ can_correct: true, day_two_outcome: "passed", has_onboarding: true,
    number_verified: false, can_retry_training_link: true, onboarding_link_issue: "number_unverified" });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("请在招聘来源核对编号，并等待重新读取。")).toBeVisible();
  expect(screen.getByRole("button", { name: "重试入职关联" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "核验招聘编号" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "更正历史结果为淘汰" }));
  const form = within(await dialogForTitle("更正历史培训结果"));
  expect(form.getByText("保存后，尚未建档的入职清单将终止。")).toBeVisible();
  fireEvent.change(form.getByLabelText("实际补贴天数"), { target: { value: "0.5" } });
  expect(form.getByRole("button", { name: "保存更正" })).toBeDisabled();
  fireEvent.change(form.getByLabelText("更正原因"), { target: { value: "评定录入有误" } });
  expect(api.correctLegacyTrainingHistory).not.toHaveBeenCalled();
  fireEvent.click(form.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(api.correctLegacyTrainingHistory).toHaveBeenCalledWith(42, {
    action: "day_two_eliminated", subsidy_days: "0.5", correction_reason: "评定录入有误",
  }));
});

it("corrects a recorded legacy non-pass to pass with an explicit reason", async () => {
  useRow({ can_correct: true, can_create_onboarding: true, day_one_passed: true,
    day_one_outcome: "passed", day_two_outcome: "reserve" });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  fireEvent.click(await screen.findByRole("button", { name: "更正历史结果为通过" }));
  const form = within(await dialogForTitle("更正历史培训结果"));
  expect(form.getByRole("button", { name: "保存更正" })).toBeDisabled();
  expect(form.queryByLabelText("实际补贴天数")).not.toBeInTheDocument();
  fireEvent.change(form.getByLabelText("更正原因"), { target: { value: "已核对原评定材料" } });
  fireEvent.click(form.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(api.correctLegacyTrainingHistory).toHaveBeenCalledExactlyOnceWith(42, {
    action: "day_two_passed", correction_reason: "已核对原评定材料",
  }));
});

it("allows a separate material-link grant without showing training actions", async () => {
  useRow({ can_issue_material_link: true, number_verified: true });
  api.issueOnboardingMaterialsLink.mockResolvedValue({ path: "/public/onboarding/qa-receipt" });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const trigger = await screen.findByRole("button", { name: "办理 候选甲" });
  fireEvent.click(trigger);
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).queryByRole("button", { name: "首日通过" })).not.toBeInTheDocument();
  expect(api.issueOnboardingMaterialsLink).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "生成入职资料链接" }));
  expect(await within(dialog).findByText(new URL("/public/onboarding/qa-receipt", window.location.origin).href)).toBeVisible();
  expect(api.issueOnboardingMaterialsLink).toHaveBeenCalledExactlyOnceWith(42);
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(trigger).toHaveFocus());
});

it("retries a pending onboarding link independently of assessment permission", async () => {
  useRow({ day_two_outcome: "passed", onboarding_link_issue: "onboarding_conflict", number_verified: true, can_retry_training_link: true });
  api.recordLocalTrainingAction.mockResolvedValue(true);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const trigger = await screen.findByRole("button", { name: "办理 候选甲" });
  fireEvent.click(trigger);
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("入职清单关联异常，请核对已有记录。")).toBeVisible();
  fireEvent.click(within(dialog).getByRole("button", { name: "重试入职关联" }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(api.recordLocalTrainingAction).toHaveBeenCalledExactlyOnceWith(42, { action: "retry_link" });
});

it("directly accepts a name-only supplement and shows a pending receipt", async () => {
  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: true }} />);
  fireEvent.click(screen.getByRole("button", { name: "从飞书同步" }));
  fireEvent.change(screen.getByPlaceholderText("姓名或关键字"), { target: { value: "候选甲" } });
  fireEvent.click(screen.getByRole("button", { name: "按条件同步" }));
  expect(await screen.findByText("已提交同步，正在从飞书读取并更新候选人...")).toBeInTheDocument();
  expect(api.requestCandidateSync).toHaveBeenCalledWith(expect.objectContaining({
    name: "候选甲", kind: "supplement", request_key: expect.stringMatching(/^[a-f0-9]{32}$/),
  }));
  expect(api.candidateSyncJobs).not.toHaveBeenCalled();
  expect(api.candidateSyncJob).not.toHaveBeenCalled();
});

it("unifies date and name inputs into one sync/supplement form when both permissions exist", async () => {
  api.candidateSyncJobs.mockResolvedValue({ last_complete_read_at: null, total: 0, items: [] });
  api.candidateSyncJob.mockResolvedValue({
    id: "accepted-job", kind: "supplement", business_date: "2026-12-05", state: "PENDING",
    read_complete: false, mapping_version: 1, total: 0, results: [], counts: {}, can_retry: false,
  });
  render(<FormalCandidatesPage syncPermissions={{ view: true, sync: true, supplement: true }} />);
  fireEvent.click(screen.getByRole("button", { name: "从飞书同步" }));
  const dialog = await dialogForTitle("从飞书同步候选人");
  expect(within(dialog).getAllByPlaceholderText("开始日期")).toHaveLength(1);
  expect(within(dialog).queryByText("报到日期区间")).not.toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "开始同步" })).toBeVisible();

  fireEvent.change(within(dialog).getByPlaceholderText("姓名或关键字"), { target: { value: "MMOS测试" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "开始同步" }));
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenLastCalledWith(
    expect.objectContaining({ kind: "supplement", name: "MMOS测试" }),
  ));

  fireEvent.change(within(dialog).getByPlaceholderText("姓名或关键字"), { target: { value: "" } });
  const startInput = within(dialog).getByPlaceholderText("开始日期");
  const endInput = within(dialog).getByPlaceholderText("结束日期");
  fireEvent.mouseDown(startInput);
  fireEvent.change(startInput, { target: { value: "2026-12-04" } });
  fireEvent.keyDown(startInput, { key: "Enter", code: "Enter" });
  fireEvent.change(endInput, { target: { value: "2026-12-05" } });
  fireEvent.keyDown(endInput, { key: "Enter", code: "Enter" });
  fireEvent.click(within(dialog).getByRole("button", { name: "开始同步" }));
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenLastCalledWith(
    expect.objectContaining({ kind: "arrival", arrival_from: "2026-12-04", arrival_through: "2026-12-05" }),
  ));
});

it("displays candidate name, recruitment number, and arrival_date instead of raw record_id in sync results and avoids redundant candidate reloads on viewing completed history", async () => {
  api.candidateSyncJobs.mockResolvedValue({
    last_complete_read_at: null,
    total: 1,
    items: [{
      id: "job-done", kind: "supplement", conditions: { name: "林初一" },
      requester_name: "卢唯", candidate_names: ["【测试】林初一"], total_items: 1,
      business_date: "2026-12-05", state: "PARTIAL", created_at: "2026-12-05T08:00:00Z",
    }],
  });
  api.candidateSyncJob.mockResolvedValue({
    id: "job-done", kind: "supplement", conditions: { name: "林初一" },
    requester_name: "卢唯", candidate_names: ["【测试】林初一"], total_items: 1,
    business_date: "2026-12-05", state: "PARTIAL",
    read_complete: true, mapping_version: 2, total: 1, counts: { updated: 1 }, can_retry: true,
    results: [{
      record_id: "reczz28gWK8AJMqM",
      name: "【测试】林初一",
      recruitment_number: "ZPL20261202001",
      arrival_date: "2026-12-06",
      outcome: "updated",
      issue: "recruitment_number_incomplete",
      state: "COMPLETE",
    }],
  });
  render(<FormalCandidatesPage syncPermissions={{ view: true, sync: true, supplement: true }} />);
  await screen.findByRole("button", { name: "从飞书同步" });
  expect(api.candidatePage).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "从飞书同步" }));
  const dialog = await dialogForTitle("从飞书同步候选人");
  expect(await within(dialog).findByText("姓名含「林初一」")).toBeVisible();
  expect(within(dialog).getByText("卢唯")).toBeVisible();
  expect(within(dialog).getByText("【测试】林初一")).toBeVisible();
  fireEvent.click(await screen.findByRole("button", { name: "查看结果" }));
  expect(await within(dialog).findByText("【测试】林初一")).toBeVisible();
  expect(within(dialog).getByText("ZPL20261202001 · 2026-12-06")).toBeVisible();
  expect(within(dialog).queryByText("reczz28gWK8AJMqM")).not.toBeInTheDocument();
  expect(api.candidatePage).toHaveBeenCalledTimes(1);
});

it("formats source timestamps in YYYY-MM-DD HH:mm and hides raw Feishu record IDs", async () => {
  useRow({
    source_record_id: "reczz28geGXas7i5",
    last_source_read_at: "2026-12-03T02:19:00Z",
    number_verified_at: "2026-12-03T02:27:00Z",
  });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  fireEvent.click(await within(dialog).findByText("最近一次成功读取的来源资料"));
  expect(await within(dialog).findByText("2026-12-03 10:19")).toBeInTheDocument();
  expect(within(dialog).getByText("2026-12-03 10:27")).toBeInTheDocument();
  expect(within(dialog).getByText("已关联飞书记录")).toBeInTheDocument();
  expect(within(dialog).queryByText("reczz28geGXas7i5")).not.toBeInTheDocument();
});

it("displays Chinese label for disabled Day-1 eliminated select and unified YYYY-MM-DD HH:mm times", async () => {
  useRow({
    day_one_passed: false,
    day_one_outcome: "eliminated",
    can_eliminate_first_day: false,
    last_assessed_at: "2026-11-23T08:51:00Z",
    local_training: { schedule: { day_one: "2026-11-23", day_two: "2026-11-24", issue: null } },
  });
  api.candidateSyncJobs.mockResolvedValue({
    last_complete_read_at: "2026-12-03T07:44:00Z",
    total: 1,
    items: [{ id: "job-1", kind: "supplement", business_date: "2026-12-03", state: "SUCCEEDED", created_at: "2026-12-03T07:44:00Z" }],
  });
  render(<FormalCandidatesPage syncPermissions={{ view: true, sync: true, supplement: true }} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(await within(dialog).findByText("不通过（淘汰）")).toBeInTheDocument();
  expect(within(dialog).queryByText("eliminated")).not.toBeInTheDocument();
  expect(within(dialog).getByText("2026-11-23 16:51")).toBeInTheDocument();

  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  fireEvent.click(await screen.findByRole("button", { name: "从飞书同步" }));
  const syncDialog = await dialogForTitle("从飞书同步候选人");
  expect(await within(syncDialog).findAllByText("2026-12-03 15:44")).toHaveLength(2);
  expect(within(syncDialog).queryByText(/2026\/12\/3/)).not.toBeInTheDocument();
});

it("shows day two as 未评定 when day three is eliminated with null day_two_own_outcome and locks earlier days", async () => {
  useRow({
    can_edit: true,
    can_correct: true,
    day_one_outcome: null,
    day_two_outcome: "eliminated",
    day_two_own_outcome: null,
    day_three_outcome: "eliminated",
  });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByText("第三天淘汰")).toBeVisible();
  const dayOne = within(dialog).getByRole("combobox", { name: "第一天评定" });
  const dayTwo = within(dialog).getByRole("combobox", { name: "第二天评定" });
  const dayThree = within(dialog).getByRole("combobox", { name: "第三天评定" });
  expect(dayOne).toBeDisabled();
  expect(dayTwo).toBeDisabled();
  expect(dayOne.closest(".ant-select")).toHaveTextContent("未评定");
  expect(dayTwo.closest(".ant-select")).toHaveTextContent("未评定");
  expect(dayThree.closest(".ant-select")).toHaveTextContent("不通过（淘汰）");
  expect(within(dialog).getByRole("button", { name: "更正历史补贴天数" })).toBeEnabled();
});

it.each([
  [{ training_result: "通过", day_two_outcome: "passed", onboarding_link_issue: "number_unverified" }, "旧版通过 · 入职待核对（历史）"],
  [{ training_result: null, source_training_result: "培训储备" }, "培训储备（历史来源） · 来源"],
  [{ training_result: null, source_training_result: null, day_one_outcome: null, day_two_outcome: null }, "待评定"],
])("matches CandidateDetailPage trainingResult label across list and dialog: %#", async (overrides, expectedLabel) => {
  useRow(overrides);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByRole("cell", { name: expectedLabel })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getAllByText(expectedLabel).length).toBeGreaterThanOrEqual(1);
});

it.each([
  [{ training_flow: "project_v1", first_day_status: null, project_training: null }, "待确定"],
  [{ training_flow: "project_v1", first_day_status: "待确定", project_training: null }, "待确定"],
  [{ training_flow: "project_v1", first_day_status: "培训中", project_training: null }, "培训中"],
  [{ training_flow: "project_v1", first_day_status: "岗前培训中放弃", project_training: null }, "岗前培训中放弃"],
  [{ training_flow: "project_v1", first_day_status: "放弃到岗-未签到/失联", project_training: null }, "放弃到岗-未签到/失联"],
  [{ training_flow: "project_v1", first_day_status: "放弃到岗-个人原因", project_training: null }, "放弃到岗-个人原因"],
  [{ training_flow: "project_v1", first_day_status: "通过", project_training: { ...projectTraining, state: "passed" } }, "通过"],
  [{ training_flow: "project_v1", first_day_status: "淘汰", project_training: { ...projectTraining, state: "eliminated" } }, "淘汰"],
])("displays project_v1 first_day_status and assessment states accurately without 待项目签退: %#", async (overrides, expectedLabel) => {
  useRow(overrides);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByRole("cell", { name: expectedLabel })).toBeVisible();
  expect(screen.queryByText("待项目签退")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(within(dialog).queryByText("待项目签退")).not.toBeInTheDocument();
  expect(within(dialog).getAllByText(expectedLabel).length).toBeGreaterThanOrEqual(1);
});

it("displays 培训中 as main text with a standalone orange 逾期未评定 tag when overdue", async () => {
  useRow({ training_flow: "project_v1", first_day_status: "培训中", project_training: { ...projectTraining, overdue: true } });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const row = (await screen.findByText("候选甲")).closest("tr")!;
  expect(screen.queryByText("培训中（逾期未评定）")).not.toBeInTheDocument();
  expect(within(row).getByText("培训中")).toBeVisible();
  const overdueTag = within(row).getByText("逾期未评定");
  expect(overdueTag).toBeVisible();
  expect(overdueTag.closest(".ant-tag-orange")).not.toBeNull();
});

it("unifies the top filter with 培训进度与结果 and submits pre_abandoned and abandoned queries", async () => {
  useRow({ training_flow: "project_v1", first_day_status: "待确定", project_training: null });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  await screen.findByRole("cell", { name: "待确定" });
  expect(screen.queryByRole("combobox", { name: "第一天状态" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "培训结果评定" })).not.toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "培训进度与结果" }));
  fireEvent.click(await screen.findByText("岗前培训中放弃"));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ first_day: "pre_abandoned", page: 1 }),
    expect.any(AbortSignal),
  ));

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "培训进度与结果" }));
  fireEvent.click(await screen.findByText("放弃到岗-未签到/失联"));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ first_day: "abandoned", page: 1 }),
    expect.any(AbortSignal),
  ));
});

it("displays arrival_date column and submits/resets arrival_from and arrival_to filters", async () => {
  useRow({ arrival_date: "2026-12-03" });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByRole("cell", { name: "2026-12-03" })).toBeVisible();
  const startInput = screen.getByPlaceholderText("到岗日期起");
  const endInput = screen.getByPlaceholderText("到岗日期止");
  fireEvent.mouseDown(startInput);
  fireEvent.change(startInput, { target: { value: "2026-12-02" } });
  fireEvent.keyDown(startInput, { key: "Enter", code: "Enter" });
  fireEvent.change(endInput, { target: { value: "2026-12-05" } });
  fireEvent.keyDown(endInput, { key: "Enter", code: "Enter" });
  fireEvent.click(screen.getByRole("button", { name: "查询候选人" }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ arrival_from: "2026-12-02", arrival_to: "2026-12-05", page: 1 }),
    expect.any(AbortSignal),
  ));
  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    { page: 1, page_size: 20 },
    expect.any(AbortSignal),
  ));
});

it("R52-UI-04: keeps mobile tab nav-wrap and operations on one row with compact spacing and badge padding", () => {
  const cssPath = resolve(dirname(fileURLToPath(import.meta.url)), "./formal-candidates.css");
  const formalCandidatesCss = readFileSync(cssPath, "utf8");
  const mobileBlock = formalCandidatesCss.slice(formalCandidatesCss.indexOf("@media (max-width: 767px)"));
  expect(mobileBlock).toContain("flex: 1 1 0%;");
  expect(mobileBlock).toContain(".ant-tabs-nav-operations");
  expect(mobileBlock).toContain("flex: 0 0 auto;");
  expect(mobileBlock).toContain("flex: 1 0 100%;");
  expect(mobileBlock).toContain("font-size: 13px;");
  expect(mobileBlock).toContain("margin-inline-start: 12px;");
  expect(mobileBlock).toContain("padding-inline-end: 6px;");
});

it("explains material-intake differences in both the list and top of the candidate modal", async () => {
  const passedSubmitted = {
    ...candidate,
    id: 426,
    name: "【测试】郑初四",
    recruitment_number: "ZPL20261202004",
    training_flow: "project_v1",
    training_result: "通过",
    day_two_outcome: "passed",
    can_issue_material_link: true,
    material_intake_id: 50,
    project_training: { ...projectTraining, state: "passed" as const, can_assess: false },
  };
  const passedMissing = {
    ...candidate,
    id: 425,
    name: "【测试】吴初三",
    recruitment_number: "ZPL20261202003",
    training_flow: "project_v1",
    training_result: "通过",
    day_two_outcome: "passed",
    can_issue_material_link: true,
    material_intake_id: null,
    project_training: { ...projectTraining, state: "passed" as const, can_assess: false },
  };
  api.candidatePage.mockResolvedValue({ items: [passedSubmitted, passedMissing], total: 2, page: 1, page_size: 20 });
  api.candidateDetail.mockResolvedValue({ ...passedMissing, source: {}, mapping_version: 1 });
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByText("已交入职资料")).toBeVisible();
  expect(screen.getByText("未交入职资料")).toBeVisible();
  expect(screen.getByRole("button", { name: "查看 【测试】郑初四" })).toBeVisible();
  const handleBtn = screen.getByRole("button", { name: "办理 【测试】吴初三" });
  expect(handleBtn.closest("td")).toHaveTextContent("待发资料链接");
  fireEvent.click(handleBtn);
  const dialog = await dialogForTitle("【测试】吴初三");
  expect(within(dialog).getByText("待办理事项：待发资料链接")).toBeVisible();
  expect(within(dialog).getByText("候选人尚未提交入职资料，可生成链接发送给候选人填写")).toBeVisible();
  expect(within(dialog).getByRole("button", { name: "生成入职资料链接" })).toBeVisible();
});

it("auto-previews matching Feishu candidates on typing name and confirms sync", async () => {
  api.candidateSyncJobs.mockResolvedValue({ last_complete_read_at: null, total: 0, items: [] });
  api.previewCandidateSync.mockResolvedValue({
    total: 1,
    has_more: false,
    items: [{
      record_id: "reczz28hNqObFHKm",
      name: "蛋小黄",
      recruitment_number: "ZPL20261204001",
      role: "AI应用工程师",
      project: "测试项目",
      personnel_type: "全职",
      arrival_date: "2026-12-04",
      first_day_status: "培训中",
      sync_status: "new_internal",
    }],
  });
  render(<FormalCandidatesPage syncPermissions={{ view: true, sync: true, supplement: true }} />);
  fireEvent.click(await screen.findByRole("button", { name: "从飞书同步" }));
  const dialog = await dialogForTitle("从飞书同步候选人");
  fireEvent.change(within(dialog).getByPlaceholderText("姓名或关键字"), { target: { value: "蛋小黄" } });
  await waitFor(() => expect(api.previewCandidateSync).toHaveBeenCalledWith(
    { name: "蛋小黄" },
    expect.any(AbortSignal),
  ), { timeout: 1500 });
  expect(await within(dialog).findByText("共匹配 1 人")).toBeVisible();
  expect(within(dialog).getByText("蛋小黄")).toBeVisible();
  expect(within(dialog).getByText("未同步·将新增")).toBeVisible();
  fireEvent.click(within(dialog).getByRole("button", { name: "确认同步进系统" }));
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenCalledWith(
    expect.objectContaining({ kind: "supplement", name: "蛋小黄" }),
  ));
});

it("invalidates the last preview immediately and ignores a late response even after returning to the same name", async () => {
  const page = (name: string) => ({
    total: 1, has_more: false, items: [{ record_id: name, name, sync_status: "new_internal" }],
  });
  let finishSecond!: (result: ReturnType<typeof page>) => void;
  const second = new Promise<ReturnType<typeof page>>(resolve => { finishSecond = resolve; });
  api.previewCandidateSync
    .mockResolvedValueOnce(page("甲原记录"))
    .mockReturnValueOnce(second)
    .mockResolvedValueOnce(page("甲新记录"));
  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: true, supplement: true }} />);
  fireEvent.click(await screen.findByRole("button", { name: "从飞书同步" }));
  const dialog = within(await dialogForTitle("从飞书同步候选人"));
  const name = dialog.getByPlaceholderText("姓名或关键字");
  const submit = dialog.getByRole("button", { name: "开始同步" });
  fireEvent.change(name, { target: { value: "甲" } });
  expect(await dialog.findByText("甲原记录", {}, { timeout: 3000 })).toBeVisible();
  fireEvent.change(name, { target: { value: "乙" } });
  expect(dialog.queryByText("甲原记录")).not.toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: "确认同步进系统" })).not.toBeInTheDocument();
  expect(submit).toBeDisabled();
  await waitFor(() => expect(api.previewCandidateSync).toHaveBeenLastCalledWith(
    { name: "乙" }, expect.any(AbortSignal),
  ), { timeout: 3000 });
  fireEvent.click(submit);
  expect(api.requestCandidateSync).not.toHaveBeenCalled();
  fireEvent.change(name, { target: { value: "丙" } });
  fireEvent.change(name, { target: { value: " 甲 " } });
  expect(dialog.queryByText("甲原记录")).not.toBeInTheDocument();
  expect(submit).toBeDisabled();
  expect(await dialog.findByText("甲新记录", {}, { timeout: 3000 })).toBeVisible();
  await act(async () => { finishSecond(page("乙迟到记录")); });
  expect(dialog.queryByText("乙迟到记录")).not.toBeInTheDocument();
  expect(dialog.getByText("甲新记录")).toBeVisible();
  fireEvent.click(dialog.getByRole("button", { name: "确认同步进系统" }));
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenCalledExactlyOnceWith({
    kind: "supplement", name: "甲", request_key: expect.any(String),
  }));
});

it("retries a failed preview with the same conditions and blocks sync until it succeeds", async () => {
  const result = { total: 1, has_more: false, items: [{ record_id: "one", name: "甲同事", sync_status: "existing" }] };
  let finish!: (value: typeof result) => void;
  api.previewCandidateSync.mockRejectedValueOnce(new Error("预览失败"))
    .mockReturnValueOnce(new Promise<typeof result>(resolve => { finish = resolve; }));
  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: true, supplement: true }} />);
  fireEvent.click(await screen.findByRole("button", { name: "从飞书同步" }));
  const dialog = within(await dialogForTitle("从飞书同步候选人"));
  fireEvent.change(dialog.getByPlaceholderText("姓名或关键字"), { target: { value: " 甲 " } });
  await dialog.findByText("预览失败");
  const submit = dialog.getByRole("button", { name: "开始同步" });
  expect(submit).toBeDisabled();
  expect(dialog.queryByRole("button", { name: "确认同步进系统" })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole("button", { name: "重新预览" }));
  await waitFor(() => expect(api.previewCandidateSync).toHaveBeenCalledTimes(2));
  expect(api.previewCandidateSync).toHaveBeenLastCalledWith({ name: "甲" }, expect.any(AbortSignal));
  expect(submit).toBeDisabled();
  expect(dialog.queryByText("预览失败")).not.toBeInTheDocument();
  fireEvent.click(submit);
  expect(api.requestCandidateSync).not.toHaveBeenCalled();
  await act(async () => { finish(result); });
  expect(dialog.getByText("甲同事")).toBeVisible();
  expect(submit).toBeEnabled();
  fireEvent.click(dialog.getByRole("button", { name: "确认同步进系统" }));
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenCalledExactlyOnceWith({
    kind: "supplement", name: "甲", request_key: expect.any(String),
  }));
});

it("requires a fresh preview after changing the arrival range and submits its exact conditions", async () => {
  api.previewCandidateSync.mockResolvedValue({
    total: 1, has_more: false, items: [{ record_id: "one", name: "新同事", sync_status: "existing" }],
  });
  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: true, supplement: true }} />);
  fireEvent.click(await screen.findByRole("button", { name: "从飞书同步" }));
  const dialog = within(await dialogForTitle("从飞书同步候选人"));
  fireEvent.change(dialog.getByPlaceholderText("姓名或关键字"), { target: { value: "同事" } });
  expect(await dialog.findByText("新同事", {}, { timeout: 3000 })).toBeVisible();
  const start = dialog.getByPlaceholderText("开始日期");
  const end = dialog.getByPlaceholderText("结束日期");
  fireEvent.mouseDown(start);
  fireEvent.change(start, { target: { value: "2026-12-04" } });
  fireEvent.keyDown(start, { key: "Enter", code: "Enter" });
  fireEvent.change(end, { target: { value: "2026-12-05" } });
  fireEvent.keyDown(end, { key: "Enter", code: "Enter" });
  expect(dialog.queryByText("新同事")).not.toBeInTheDocument();
  expect(dialog.getByRole("button", { name: "开始同步" })).toBeDisabled();
  const query = { name: "同事", arrival_from: "2026-12-04", arrival_through: "2026-12-05" };
  const confirm = await dialog.findByRole("button", { name: "确认同步进系统" }, { timeout: 3000 });
  expect(api.previewCandidateSync).toHaveBeenLastCalledWith(query, expect.any(AbortSignal));
  fireEvent.click(confirm);
  await waitFor(() => expect(api.requestCandidateSync).toHaveBeenCalledExactlyOnceWith({
    ...query, kind: "supplement", request_key: expect.any(String),
  }));
});

it("persists candidate filters, arrival range, tab and page per account and honors URL recruitment_number", async () => {
  const first = render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={closedActions} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("button", { name: "查看 候选甲" });
  fireEvent.change(screen.getByPlaceholderText("姓名、员工编号或招聘编号"), { target: { value: "RC-42" } });
  fireEvent.change(screen.getByPlaceholderText("工作地点"), { target: { value: "线上" } });
  const startInput = screen.getByPlaceholderText("到岗日期起");
  const endInput = screen.getByPlaceholderText("到岗日期止");
  fireEvent.mouseDown(startInput);
  fireEvent.change(startInput, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(startInput, { key: "Enter", code: "Enter" });
  fireEvent.change(endInput, { target: { value: "2026-12-05" } });
  fireEvent.keyDown(endInput, { key: "Enter", code: "Enter" });
  fireEvent.click(screen.getByRole("button", { name: "查询候选人" }));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "RC-42", work_location: "线上", arrival_from: "2026-12-01", arrival_to: "2026-12-05", page: 2 }),
    expect.any(AbortSignal),
  ));
  first.unmount();

  const restored = render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={closedActions} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("button", { name: "查看 候选甲" });
  expect(screen.getByPlaceholderText("姓名、员工编号或招聘编号")).toHaveValue("RC-42");
  expect(screen.getByPlaceholderText("工作地点")).toHaveValue("线上");
  expect(screen.getByPlaceholderText("到岗日期起")).toHaveValue("2026-12-01");
  expect(screen.getByPlaceholderText("到岗日期止")).toHaveValue("2026-12-05");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  restored.unmount();

  // Explicit URL query overrides cached filter and reset clears URL params.
  window.history.replaceState(null, "", "/hr/candidates?recruitment_number=RC-99&onboarding_id=5");
  const fromUrl = render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={closedActions} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("button", { name: "查看 候选甲" });
  expect(screen.getByPlaceholderText("姓名、员工编号或招聘编号")).toHaveValue("RC-99");
  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  await waitFor(() => expect(window.location.search).toBe(""));
  fromUrl.unmount();

  // Another user does not inherit previous account's candidate filters.
  const other = render(
    <PilotNavigationProvider path="/hr/candidates" userId={2}>
      <FormalCandidatesPage syncPermissions={closedActions} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("button", { name: "查看 候选甲" });
  expect(screen.getByPlaceholderText("姓名、员工编号或招聘编号")).toHaveValue("");
  expect(screen.getByPlaceholderText("工作地点")).toHaveValue("");
  other.unmount();
});

it("omits the redundant page header bar and places sync actions on the tabs row", async () => {
  const { container } = render(<FormalCandidatesPage syncPermissions={{ view: true, sync: true, supplement: false }} />);
  await screen.findByRole("button", { name: "查看 候选甲" });
  expect(container.querySelector(".erp-page-header")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "候选人库" })).not.toBeInTheDocument();
  expect(container.querySelector("#page-title")).toHaveAttribute("aria-label", "候选人库");
  const tabsExtra = container.querySelector<HTMLElement>(".formal-candidates-tabs .ant-tabs-extra-content");
  expect(tabsExtra).toBeInTheDocument();
  expect(within(tabsExtra!).getByRole("button", { name: /培训签退二维码/ })).toBeVisible();
  expect(within(tabsExtra!).getByRole("button", { name: "从飞书同步" })).toBeVisible();
});

it("persists candidate filters and active tab across unmount, respects URL override, and clears on reset", async () => {
  const view = render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />
    </PilotNavigationProvider>,
  );
  await screen.findByRole("button", { name: "查看 候选甲" });
  fireEvent.change(screen.getByPlaceholderText("姓名、员工编号或招聘编号"), { target: { value: "保留关键字" } });
  fireEvent.click(screen.getByRole("button", { name: "查询候选人" }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "保留关键字", page: 1 }),
    expect.any(AbortSignal),
  ));
  fireEvent.click(screen.getByRole("tab", { name: "应到名单" }));
  view.unmount();

  vi.mocked(api.candidatePage).mockClear();
  const remounted = render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />
    </PilotNavigationProvider>,
  );
  expect(screen.getByRole("tab", { name: "应到名单" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "候选人" }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "保留关键字" }),
    expect.any(AbortSignal),
  ));
  expect(screen.getByPlaceholderText("姓名、员工编号或招聘编号")).toHaveValue("保留关键字");

  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ page: 1 }),
    expect.any(AbortSignal),
  ));
  remounted.unmount();

  window.history.replaceState(null, "", "/hr/candidates?recruitment_number=EXT-999");
  vi.mocked(api.candidatePage).mockClear();
  render(
    <PilotNavigationProvider path="/hr/candidates" userId={1}>
      <FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />
    </PilotNavigationProvider>,
  );
  await waitFor(() => expect(api.candidatePage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "EXT-999" }),
    expect.any(AbortSignal),
  ));
  window.history.replaceState(null, "", "/");
});

it("shows 待核对归属 only when training scope is unverified or missing, and switches button to 修改培训归属 once bound", async () => {
  const unboundRow = {
    ...candidate,
    id: 42,
    name: "未绑归属甲",
    can_assign_scope: true,
    training_project_id: null,
    training_department_id: null,
    source_issues: ["training_scope_unverified"],
  };
  const boundRow = {
    ...candidate,
    id: 43,
    name: "已绑部门乙",
    can_assign_scope: true,
    training_project_id: null,
    training_department_id: 18,
    training_department_name: "产研职能部",
    source_issues: [],
  };
  api.candidatePage.mockResolvedValue({ total: 2, page: 1, page_size: 20, items: [unboundRow, boundRow] });
  api.candidateDetail.mockImplementation((id: number) =>
    Promise.resolve(
      id === 42
        ? { ...unboundRow, training_scope_version: "a".repeat(64) }
        : { ...boundRow, training_scope_version: "b".repeat(64) },
    ),
  );

  render(<FormalCandidatesPage syncPermissions={{ view: false, sync: false, supplement: false }} />);

  const unboundAction = await screen.findByRole("button", { name: "办理 未绑归属甲" });
  const boundAction = screen.getByRole("button", { name: "查看 已绑部门乙" });
  expect(unboundAction.closest("td")).toHaveTextContent("待核对归属");
  expect(boundAction.closest("td")).not.toHaveTextContent("待核对归属");

  // Unbound detail shows warning and 「核对培训归属」
  fireEvent.click(unboundAction);
  expect(await screen.findByText(/待办理事项：待核对归属/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "核对培训归属" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Close|关闭/ }));

  // Bound detail hides warning and shows 「修改培训归属」
  fireEvent.click(boundAction);
  expect(await screen.findByRole("button", { name: "修改培训归属" })).toBeInTheDocument();
  expect(screen.queryByText(/待办理事项：.*待核对归属/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "核对培训归属" })).not.toBeInTheDocument();
});

it("shows 签退记录与核对 tab with pending badge, jumps from candidate modal, and ignores badge errors", async () => {
  let pendingTotal = 3;
  trainingApi.checkouts.mockImplementation((query: { match_state?: string }) => {
    if (query.match_state === "pending") {
      return Promise.resolve({ items: [], total: pendingTotal, can_resolve: true, filter_options: {} });
    }
    return Promise.resolve({
      items: [
        {
          id: "chk-1",
          version: 1,
          name: "候选甲",
          phone: "13800001111",
          submitted_at: "2026-12-28T18:00:00+08:00",
          intention: "participate",
          training_location: "线上培训",
          work_location: "线上",
          project: "项目甲",
          group_link: "",
          decline_reason: "",
          match_state: "pending",
          candidate_id: null,
          writeback_state: null,
          can_retry_writeback: false,
        },
      ],
      total: 1,
      can_resolve: true,
      filter_options: {},
    });
  });
  useRow({ training_flow: "project_v1", project_training: null, can_edit: true, configured_training_days: 3 });

  const view = render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const checkoutsTab = await screen.findByRole("tab", { name: /签退记录与核对/ });
  await waitFor(() => expect(within(checkoutsTab).getByText("3")).toBeInTheDocument());

  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  const dialog = await dialogForTitle("候选甲");
  expect(
    within(dialog).getByText(/若新人已扫码仍显示待签退，请前往「签退记录与核对」手动关联/),
  ).toBeVisible();
  const jumpBtn = within(dialog).getByRole("button", { name: "前往核对签退" });
  fireEvent.click(jumpBtn);

  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: /签退记录与核对/ })).toHaveAttribute("aria-selected", "true");
  expect(
    await screen.findByText(/新人到岗当天扫码且姓名、手机号与招聘登记一致会自动关联/),
  ).toBeVisible();

  // Resolving a checkout record refreshes the pending badge count
  pendingTotal = 2;
  fireEvent.click(await screen.findByRole("button", { name: /^核\s*对$/ }));
  const resolveDialog = within(await screen.findByRole("dialog"));
  fireEvent.mouseDown(resolveDialog.getByRole("combobox"));
  fireEvent.click(await screen.findByText(/候选甲 · RC-42/, { selector: ".ant-select-item-option-content" }));
  fireEvent.change(resolveDialog.getByRole("textbox"), { target: { value: "补签退核对" } });
  fireEvent.click(resolveDialog.getByRole("button", { name: "确认关联" }));
  await waitFor(() => expect(within(screen.getByRole("tab", { name: /签退记录与核对/ })).getByText("2")).toBeInTheDocument());
  view.unmount();

  // Silent fallback when user has no permission / checkouts request fails
  trainingApi.checkouts.mockRejectedValue(new Error("403 forbidden"));
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  expect(await screen.findByRole("button", { name: "办理 候选甲" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "签退记录与核对" })).toBeVisible();
});

it("uses @mmos/ui DateRangePicker with mobile calendar popup classes and keeps candidate tabs structure intact (MOB-02 & MOB-04)", async () => {
  api.candidatePage.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
  const { container } = render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const startInput = await screen.findByPlaceholderText("到岗日期起");
  expect(startInput.closest(".mmos-date-range-picker")).not.toBeNull();
  expect(container.querySelector(".formal-candidates-tabs .ant-tabs-nav-wrap")).not.toBeNull();
  expect(screen.getByRole("tab", { name: "候选人" })).toBeInTheDocument();
  fireEvent.mouseDown(startInput);
  fireEvent.click(startInput);
  await waitFor(() => {
    expect(document.querySelector(".mmos-calendar-popup.mmos-date-range-popup")).not.toBeNull();
  });
});
