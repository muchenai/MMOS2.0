import type { ReactElement } from "react";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { fireEvent, render as renderPage, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../projects/api";
import { FormalCandidatesPage } from "./FormalCandidatesPage";

const api = vi.hoisted(() => ({
  candidatePage: vi.fn(),
  candidateDetail: vi.fn(),
  trainingScopeOptions: vi.fn(),
  assignTrainingScope: vi.fn(),
  recordLocalTrainingAction: vi.fn(),
  issueOnboardingMaterialsLink: vi.fn(),
  requestCandidateSync: vi.fn(),
  candidateSyncJobs: vi.fn(),
  candidateSyncJob: vi.fn(),
}));

vi.mock("./api", () => ({ hrApi: api }));

const candidate = {
  id: 42, formal: true, name: "候选甲", employee_no: "MCE00000042", recruitment_number: "RC-42",
  first_day_status: "培训中", role: "质检工程师", work_location: "线上",
  project: "项目甲", recruiter: "联络员甲", day_two_outcome: null, onboarding_link_issue: null,
  can_edit: false, can_assign_scope: false, can_retry_training_link: false,
  can_issue_material_link: false, number_verified: false, source_record_id: "rec42",
  last_source_read_at: "2026-11-17T01:00:00Z",
  source_issues: ["recruitment_number_incomplete"],
};

beforeEach(() => {
  vi.resetAllMocks();
  api.candidatePage.mockResolvedValue({ items: [candidate], total: 25, page: 1, page_size: 20 });
  api.candidateDetail.mockResolvedValue({
    ...candidate, mapping_version: 1, source: { name: candidate.name, first_day_status: "通过" },
  });
  api.requestCandidateSync.mockResolvedValue({ id: "accepted-job", state: "PENDING" });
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
    "员工编号", "招聘编号", "姓名", "应聘岗位", "工作地点", "需求项目", "招聘联络人", "第一天状态", "培训结果评定", "操作",
  ]);
  expect(screen.getByText(candidate.employee_no)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "同步任务" })).not.toBeInTheDocument();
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

it("opens only the selected row, with its current training actions available immediately", async () => {
  const first = { ...candidate, can_edit: true };
  const second = { ...candidate, id: 43, name: "候选乙", recruitment_number: "RC-43", can_edit: true,
    day_one_passed: true, day_one_outcome: "passed", can_create_onboarding: true, number_verified: true };
  const done = { ...candidate, id: 44, name: "候选丙", can_edit: true, day_two_outcome: "passed",
    has_onboarding: true, onboarding_id: 19, material_intake_id: 7 };
  api.candidatePage.mockResolvedValue({ items: [first, second, done], total: 3, page: 1, page_size: 20 });
  api.candidateDetail.mockImplementation((id: number) => Promise.resolve([first, second, done].find(row => row.id === id)));
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  let dialog = await dialogForTitle("候选甲");
  expect(within(dialog).getByRole("heading", { name: "首日评定" })).toBeVisible();
  expect(within(dialog).getByRole("button", { name: "首日通过" })).toBeEnabled();
  expect(within(dialog).queryByRole("button", { name: "首日淘汰" })).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "次日通过" })).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "办理 候选乙" }));
  dialog = await dialogForTitle("候选乙");
  expect(within(dialog).getByText("招聘编号 RC-43")).toBeVisible();
  for (const action of ["次日通过", "次日淘汰", "培训储备"]) expect(within(dialog).getByRole("button", { name: action })).toBeEnabled();
  expect(within(dialog).queryByRole("button", { name: "首日通过" })).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: /close|关闭/i }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "查看 候选丙" }));
  dialog = await dialogForTitle("候选丙");
  expect(within(dialog).getByText("两天培训已通过")).toBeVisible();
  expect(within(dialog).getByRole("link", { name: "查看入职清单" })).toHaveAttribute("href", "/hr/onboarding/19");
  expect(within(dialog).getByRole("button", { name: "查看入职资料" })).toBeEnabled();
  expect(within(dialog).queryByRole("button", { name: "更正为淘汰" })).not.toBeInTheDocument();
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
});

it.each([
  { label: "首日淘汰", next: false, input: "实际补贴天数", value: "0.8", payload: { action: "day_one_eliminated", subsidy_days: "0.8" } },
  { label: "次日淘汰", next: true, input: "实际补贴天数", value: "1.2", payload: { action: "day_two_eliminated", subsidy_days: "1.2" } },
  { label: "培训储备", next: true, input: "分流要求", value: "继续练习质检", payload: { action: "day_two_reserve", reserve_requirement: "继续练习质检" } },
])("preserves the $label input on failure and refreshes only after an explicit save", async ({ label, next, input, value, payload }) => {
  useRow({ formal: next, can_edit: true, day_one_passed: next, day_one_outcome: next ? "passed" : null });
  api.recordLocalTrainingAction.mockRejectedValueOnce(new ApiError(409, "该记录需重新核对")).mockResolvedValueOnce(true);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.change(screen.getByPlaceholderText("工作地点"), { target: { value: "线上" } });
  fireEvent.click(screen.getByRole("button", { name: "查询候选人" }));
  fireEvent.click(await screen.findByTitle("2"));
  const trigger = await screen.findByRole("button", { name: "办理 候选甲" });
  const calls = api.candidatePage.mock.calls.length;
  fireEvent.click(trigger);
  fireEvent.click(await screen.findByRole("button", { name: label }));
  const form = within(await dialogForTitle(label));
  expect(form.getByRole("button", { name: "保存评定" })).toBeDisabled();
  fireEvent.change(form.getByRole("textbox", { name: input }), { target: { value } });
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
  fireEvent.click(form.getByRole("button", { name: "保存评定" }));
  expect(await form.findByText("该记录需重新核对")).toBeVisible();
  expect(form.getByRole("textbox", { name: input })).toHaveValue(value);
  fireEvent.click(form.getByRole("button", { name: "保存评定" }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(api.recordLocalTrainingAction).toHaveBeenLastCalledWith(42, payload);
  expect(api.candidatePage).toHaveBeenCalledTimes(calls + 1);
  expect(api.candidatePage).toHaveBeenLastCalledWith(expect.objectContaining({ work_location: "线上", page: 2 }), expect.any(AbortSignal));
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
  fireEvent.click(screen.getByRole("button", { name: "更正为淘汰" }));
  const form = within(await dialogForTitle("更正培训结果"));
  expect(form.getByText("保存后，尚未建档的入职清单将终止。")).toBeVisible();
  fireEvent.change(form.getByLabelText("实际补贴天数"), { target: { value: "0.5" } });
  expect(form.getByRole("button", { name: "保存更正" })).toBeDisabled();
  fireEvent.change(form.getByLabelText("更正原因"), { target: { value: "评定录入有误" } });
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
  fireEvent.click(form.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(api.recordLocalTrainingAction).toHaveBeenCalledWith(42, {
    action: "day_two_eliminated", subsidy_days: "0.5", correction_reason: "评定录入有误",
  }));
});

it.each([
  { next: false, button: "首日通过", action: "day_one" },
  { next: true, button: "次日通过", action: "day_two" },
])("submits $button to the existing training service", async ({ next, button, action }) => {
  useRow({ can_edit: true, can_create_onboarding: true, day_one_passed: next, day_one_outcome: next ? "passed" : null });
  api.recordLocalTrainingAction.mockResolvedValue(true);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  const trigger = await screen.findByRole("button", { name: "办理 候选甲" });
  fireEvent.click(trigger);
  const dialog = await dialogForTitle("候选甲");
  expect(api.recordLocalTrainingAction).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: button }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(api.recordLocalTrainingAction).toHaveBeenCalledExactlyOnceWith(42, { action });
});

it("corrects a recorded non-pass to second-day pass with an explicit reason", async () => {
  useRow({ can_correct: true, can_create_onboarding: true, day_one_passed: true,
    day_one_outcome: "passed", day_two_outcome: "reserve" });
  api.recordLocalTrainingAction.mockResolvedValue(true);
  render(<FormalCandidatesPage syncPermissions={closedActions} />);
  fireEvent.click(await screen.findByRole("button", { name: "办理 候选甲" }));
  fireEvent.click(await screen.findByRole("button", { name: "更正为次日通过" }));
  const form = within(await dialogForTitle("更正培训结果"));
  expect(form.getByRole("button", { name: "保存更正" })).toBeDisabled();
  expect(form.queryByLabelText("实际补贴天数")).not.toBeInTheDocument();
  fireEvent.change(form.getByLabelText("更正原因"), { target: { value: "已核对原评定材料" } });
  fireEvent.click(form.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(api.recordLocalTrainingAction).toHaveBeenCalledExactlyOnceWith(42, {
    action: "day_two", correction_reason: "已核对原评定材料",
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
  fireEvent.click(screen.getByRole("button", { name: "同步任务" }));
  fireEvent.change(screen.getByPlaceholderText("完整姓名"), { target: { value: "候选甲" } });
  fireEvent.click(screen.getByRole("button", { name: "提交补采" }));
  expect(await screen.findByText("任务已受理，正在等待处理结果")).toBeInTheDocument();
  expect(api.requestCandidateSync).toHaveBeenCalledWith(expect.objectContaining({
    name: "候选甲", kind: "supplement", request_key: expect.stringMatching(/^[a-f0-9]{32}$/),
  }));
  expect(api.candidateSyncJobs).not.toHaveBeenCalled();
  expect(api.candidateSyncJob).not.toHaveBeenCalled();
});
