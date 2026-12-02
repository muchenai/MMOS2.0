import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import dayjs from "dayjs";
import { beforeEach, expect, it, vi } from "vitest";
import { hrApi } from "./api";
import { CandidateListPage } from "./CandidateListPage";
import { LocalCandidateTraining } from "./LocalCandidateTraining";

vi.mock("./api", () => ({
  hrApi: { localTrainingCandidates: vi.fn().mockResolvedValue([]), candidateSampleConfirmations: vi.fn(), confirmCandidateSamples: vi.fn(), supplementCandidateCopy: vi.fn(), recordLocalTrainingAction: vi.fn(), correctLegacyTrainingHistory: vi.fn() },
}));

vi.mock("antd", async importOriginal => {
  const original = await importOriginal<typeof import("antd")>();
  return {
    ...original,
    DatePicker: {
      ...original.DatePicker,
      RangePicker: ({ onChange }: { onChange: (range: [dayjs.Dayjs, dayjs.Dayjs]) => void }) =>
        <button type="button" onClick={() => onChange([dayjs("2026-11-12"), dayjs("2026-11-13")])}>
          选择测试日期
        </button>,
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(hrApi.candidateSampleConfirmations).mockResolvedValue({ confirmed_ids: [] });
});

it("paginates local candidates and previews same-name supplement results", async () => {
  render(<CandidateListPage />);
  expect(screen.getByRole("heading", { name: "候选人库" })).toBeInTheDocument();
  expect(await screen.findByTitle("4")).toBeInTheDocument();
  const header = screen.getByRole("columnheader", { name: "培训进度" });
  expect(header.closest(".ant-table-sticky-holder")).toBeInTheDocument();
  const firstRow = screen.getAllByRole("row").find(row => row.hasAttribute("data-row-key"));
  expect(firstRow && header.compareDocumentPosition(firstRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

  await waitFor(() => expect(screen.getByRole("button", { name: "补录候选人" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "补录候选人" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));
  expect(await dialog.findByText("请至少填写姓名或选择到岗日期区间。")).toBeInTheDocument();

  fireEvent.change(dialog.getByPlaceholderText("请输入完整姓名"), { target: { value: "林小满" } });
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));
  expect(await dialog.findByText("招聘编号缺失")).toBeInTheDocument();
  expect(dialog.getAllByRole("columnheader")[0].closest(".ant-table-sticky-holder")).toBeNull();
  expect(dialog.getByText("兼职分流")).toBeInTheDocument();
  expect(dialog.getByText("岗位待核对")).toBeInTheDocument();
  expect(dialog.getAllByText("林小满")).toHaveLength(4);
});

it("keeps confirmed samples after reopening the page and blocks duplicate confirmation", async () => {
  vi.mocked(hrApi.confirmCandidateSamples).mockResolvedValue({ confirmed_ids: ["sample-1"] });
  const page = render(<CandidateListPage />);
  await waitFor(() => expect(screen.getByRole("button", { name: "补录候选人" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "补录候选人" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByPlaceholderText("请输入完整姓名"), { target: { value: "林小满" } });
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));

  const missingNumber = await dialog.findByText("招聘编号缺失");
  const row = within(missingNumber.closest("tr")!);
  fireEvent.click(row.getByRole("checkbox"));
  fireEvent.click(dialog.getByRole("button", { name: /确认补录/ }));
  expect(await row.findByText("已补录")).toBeInTheDocument();
  expect(row.getByRole("checkbox")).toBeDisabled();
  expect(dialog.getByRole("button", { name: /确认补录/ })).toBeDisabled();

  expect(hrApi.confirmCandidateSamples).toHaveBeenCalledWith(["sample-1"]);
  vi.mocked(hrApi.candidateSampleConfirmations).mockResolvedValue({ confirmed_ids: ["sample-1"] });
  page.unmount();
  render(<CandidateListPage />);
  expect(await screen.findAllByText("已补录")).toHaveLength(1);
});

it("previews a de-identified file and confirms the same batch", async () => {
  const records = [{ record_id: "rec-demo", fields: { fldhDTv78Z: "DEMO-1" } }];
  const row = {
    source_record_id: "rec-demo", source_row: 1, outcome: "internal", recruitment_link: "incomplete", created: false,
  } as const;
  vi.mocked(hrApi.supplementCandidateCopy)
    .mockResolvedValueOnce([row])
    .mockResolvedValueOnce([{ ...row, created: true }]);

  render(<CandidateListPage />);
  fireEvent.click(screen.getByRole("button", { name: "从文件导入" }));
  const dialog = within(await screen.findByRole("dialog"));
  const file = new File([JSON.stringify(records)], "sample.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => JSON.stringify(records) });
  fireEvent.change(dialog.getByLabelText("选择候选人文件（JSON）"), { target: { files: [file] } });
  await waitFor(() => expect(dialog.getByLabelText("文件内容（也可直接粘贴 JSON）")).toHaveValue(JSON.stringify(records)));
  fireEvent.click(dialog.getByRole("button", { name: "选择测试日期" }));
  fireEvent.click(dialog.getByRole("button", { name: /预\s*览/ }));
  expect(await dialog.findByText("可导入")).toBeInTheDocument();
  const payload = { records, arrival_from: "2026-11-12", arrival_through: "2026-11-13" };
  expect(hrApi.supplementCandidateCopy).toHaveBeenNthCalledWith(1, { ...payload, apply: false });

  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValueOnce([{
    id: 79, source_record_id: "rec-demo", name: "文件导入候选人", recruitment_number: "DEMO-1",
    role: "导入岗位", department: "导入部门", project: "导入项目", arrival_date: "2026-11-12",
    first_day_status: "培训中", number_verified: false, day_one_passed: false,
    day_one_outcome: null, day_two_outcome: null, subsidy_days: null, subsidy_amount: null,
    reserve_requirement: null, onboarding_id: null, can_edit: true, can_correct: false,
    can_create_onboarding: true,
  }]);
  fireEvent.click(dialog.getByRole("button", { name: /确认导入/ }));
  expect(await dialog.findByText("已入库")).toBeInTheDocument();
  expect(hrApi.supplementCandidateCopy).toHaveBeenNthCalledWith(2, { ...payload, apply: true });
  expect(dialog.getByRole("button", { name: /确认导入/ })).toBeDisabled();
  fireEvent.click(dialog.getByRole("button", { name: "Close" }));
  const imported = within((await screen.findByText("文件导入候选人")).closest("tr")!);
  for (const value of ["导入岗位", "导入部门", "导入项目", "2026-11-12"]) {
    expect(imported.getByText(value)).toBeInTheDocument();
  }
});


it("shows the candidate search and return link from an onboarding record", async () => {
  const previous = window.location.href;
  window.history.replaceState(null, "", "/hr/candidates?recruitment_number=DEMO-003&onboarding_id=7");
  try {
    render(<CandidateListPage />);
    expect(screen.getByLabelText("搜索候选人")).toHaveValue("DEMO-003");
    expect(await screen.findByRole("cell", { name: "DEMO-003" })).toBeInTheDocument();
    expect(screen.queryByRole("cell", { name: "DEMO-002" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回入职办理" })).toHaveAttribute("href", "/hr/onboarding/7");
  } finally {
    window.history.replaceState(null, "", previous);
  }
});


it("only offers 查看 when the recruitment number appears more than once", async () => {
  render(<CandidateListPage />);
  await waitFor(() => expect(screen.getByRole("button", { name: "补录候选人" })).toBeEnabled());
  // 周以宁的 DEMO-001 与另一条样例重复，只能查看；顾星禾的编号唯一，仍可办理。
  expect(screen.queryByRole("button", { name: "办理 周以宁" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "查看 周以宁" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "办理 顾星禾" })).toBeInTheDocument();
});

it("explains the part-time route and links to the external people list when allowed", async () => {
  render(<CandidateListPage canViewExternalPeople />);
  fireEvent.click(await screen.findByRole("button", { name: "查看 陈予安" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("兼职候选人")).toBeInTheDocument();
  expect(dialog.getByRole("link", { name: "去外部人员库" })).toHaveAttribute("href", "/external-people");
  expect(dialog.queryByRole("button", { name: "去评定" })).not.toBeInTheDocument();
});

it("assesses the third day independently with a three-day subsidy", async () => {
  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValueOnce([{
    id: 76, source_record_id: "76", recruitment_number: "TRAIN-76", number_verified: false,
    day_one_passed: false, day_one_outcome: null, day_two_outcome: null,
    day_three_outcome: null, subsidy_days: null, subsidy_amount: null,
    reserve_requirement: null, onboarding_id: null,
    can_edit: true, can_create_onboarding: true, can_correct: false,
  }]);
  vi.mocked(hrApi.recordLocalTrainingAction).mockResolvedValue(true);
  render(<LocalCandidateTraining candidateId={76} candidateName="第三天人员" close={vi.fn()} />);

  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "第三天评定" }));
  fireEvent.click(await screen.findByText("不通过（淘汰）"));
  const heading = await screen.findByText("第三天不通过 · 核定补贴");
  const dialog = within(heading.closest<HTMLElement>("[role=dialog]")!);
  fireEvent.change(dialog.getByLabelText("实际补贴天数"), { target: { value: "2.5" } });
  fireEvent.click(dialog.getByRole("button", { name: "保存评定" }));
  await waitFor(() => expect(hrApi.recordLocalTrainingAction).toHaveBeenCalledWith(76, {
    action: "day_three_eliminated", subsidy_days: "2.5",
  }));
});

it("asks for confirmation before recording a passed assessment", async () => {
  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValueOnce([{
    id: 78, source_record_id: "78", recruitment_number: "TRAIN-78", number_verified: true,
    day_one_passed: false, day_one_outcome: null, day_two_outcome: null,
    subsidy_days: null, subsidy_amount: null, reserve_requirement: null, onboarding_id: null,
    can_edit: true, can_create_onboarding: true, can_correct: false,
  }]);
  vi.mocked(hrApi.recordLocalTrainingAction).mockResolvedValue(true);
  render(<LocalCandidateTraining candidateId={78} candidateName="确认人员" close={vi.fn()} />);

  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "第一天评定" }));
  fireEvent.click(await screen.findByText("通过"));
  const heading = await screen.findByText("确认第一天评定通过");
  const dialog = within(heading.closest<HTMLElement>("[role=dialog]")!);
  expect(hrApi.recordLocalTrainingAction).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "确认通过" }));
  await waitFor(() => expect(hrApi.recordLocalTrainingAction).toHaveBeenCalledWith(78, { action: "day_one" }));
});

it("requires a reason and warns before correcting a passed assessment", async () => {
  vi.mocked(hrApi.localTrainingCandidates).mockResolvedValueOnce([{
    id: 73,
    source_record_id: "73",
    recruitment_number: "TRAIN-73",
    training_schedule: { day_one: "2026-11-06", day_two: "2026-11-09" },
    last_assessed_at: "2026-11-06T08:00:00+08:00",
    training_passed_date: "2026-11-06",
    number_verified: true,
    day_one_passed: true,
    day_one_outcome: "passed",
    day_two_outcome: "passed",
    subsidy_days: null,
    subsidy_amount: null,
    reserve_requirement: null,
    onboarding_id: 86,
    can_edit: true,
    can_correct: true,
    can_create_onboarding: true,
  }]);
  vi.mocked(hrApi.recordLocalTrainingAction).mockResolvedValue(true);
  render(<LocalCandidateTraining candidateId={73} candidateName="评定人员" close={vi.fn()} />);
  expect((await screen.findAllByText("2026-11-09")).length).toBeGreaterThan(0);
  expect(screen.getByText("最近评定时间")).toBeInTheDocument();
  expect(screen.getByText("培训通过日期")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "更正历史结果为淘汰" }));
  const correction = within((await screen.findByText("更正历史培训结果")).closest<HTMLElement>("[role=dialog]")!);
  expect(correction.getByText("保存后，尚未建档的入职清单将终止。")).toBeInTheDocument();
  fireEvent.change(correction.getByLabelText("实际补贴天数"), { target: { value: "0.8" } });
  expect(correction.getByRole("button", { name: "保存更正" })).toBeDisabled();
  fireEvent.change(correction.getByLabelText("更正原因"), { target: { value: "复核评定" } });
  fireEvent.click(correction.getByRole("button", { name: "保存更正" }));
  await waitFor(() => expect(hrApi.correctLegacyTrainingHistory).toHaveBeenCalledWith(73, {
    action: "day_two_eliminated", subsidy_days: "0.8", correction_reason: "复核评定",
  }));
});

it("keeps legacy first-day results visible in the day-by-day assessment", async () => {
  const initial = {
    id: 74, source_record_id: "74", recruitment_number: null, number_verified: false,
    day_one_passed: true, day_one_outcome: "passed" as const, day_two_outcome: null,
    subsidy_days: null, subsidy_amount: null, reserve_requirement: null, onboarding_id: null,
    can_edit: true, can_create_onboarding: true, can_correct: false,
  };
  vi.mocked(hrApi.localTrainingCandidates)
    .mockResolvedValueOnce([initial]);
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <LocalCandidateTraining candidateId={74} candidateName="评定人员" close={vi.fn()} />
  </ConfigProvider>);

  await waitFor(() => expect(screen.getByText("逐日培训评定")).toBeVisible());
  const dialog = within(screen.getAllByRole("dialog").at(-1)!);
  expect(dialog.getByText("按每天的实际结果选择通过或不通过")).toBeVisible();
  expect(dialog.getByRole("combobox", { name: "第一天评定" })).toBeInTheDocument();
  expect(dialog.getByRole("combobox", { name: "第二天评定" })).toBeInTheDocument();
  expect(dialog.getByText("第一天通过")).toBeVisible();
  expect(dialog.queryByRole("button", { name: /首日通过|次日通过|培训储备$/ })).not.toBeInTheDocument();
  expect(hrApi.recordLocalTrainingAction).not.toHaveBeenCalled();
});
