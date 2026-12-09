import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { CandidateDetailPage } from "./CandidateDetailPage";
import fixture from "../../test/candidateProfileFixture.json";
import { ApiError } from "../projects/api";

const api = vi.hoisted(() => ({ candidateDetail: vi.fn(), issueOnboardingMaterialsLink: vi.fn() }));

vi.mock("./api", () => ({ hrApi: api }));
vi.mock("./LocalCandidateTraining", () => ({
  CandidateTrainingPanel: ({ saved }: { saved: () => void }) => (
    <div>
      <span>培训操作区</span>
      <button type="button" onClick={saved}>
        触发本地保存
      </button>
    </div>
  ),
}));
vi.mock("./TrainingScopeDialog", () => ({ TrainingScopeDialog: () => null }));
vi.mock("./SubmittedMaterialDialog", () => ({ SubmittedMaterialDialog: () => null }));

const candidate = fixture;

beforeEach(() => {
  vi.resetAllMocks();
  clearAllPersistedPageStates();
  api.candidateDetail.mockResolvedValue(candidate);
});

it("renders the seven document groups and returns to the candidate register", async () => {
  const navigate = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CandidateDetailPage id={42} navigate={navigate} />
  </ConfigProvider></AppProviders>);

  expect(await screen.findByRole("heading", { name: "候选甲" })).toBeVisible();
  for (const label of ["基础信息", "应聘与项目", "教育履历", "能力资料", "招聘跟进", "培训记录", "入职摘要"]) {
    expect(screen.getByText(label)).toBeVisible();
  }
  expect(screen.getByText("培训操作区")).toBeVisible();
  expect(screen.getByText("旧版培训通过（历史）")).toBeVisible();
  expect(screen.getByText("合成样本大学")).toBeVisible();
  expect(screen.getByText("日语N1")).toBeVisible();
  expect(screen.getByRole("link", { name: "合成简历.pdf" })).toHaveAttribute("href", expect.stringContaining("/api/v1/hr/candidates/42/attachments/"));
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal), false);
  fireEvent.click(screen.getByRole("button", { name: "触发本地保存" }));
  await waitFor(() =>
    expect(api.candidateDetail).toHaveBeenLastCalledWith(42, expect.any(AbortSignal), false),
  );
  fireEvent.click(screen.getByRole("button", { name: "返回候选人库" }));
  expect(navigate).toHaveBeenCalledWith("/hr/candidates");
});

it.each([
  ["passed", "通过"],
  ["eliminated", "淘汰"],
])("shows the 2.14 final project result: %s", async (state, label) => {
  api.candidateDetail.mockResolvedValue({
    ...candidate,
    training_flow: "project_v1",
    first_day_status: "培训中",
    day_one_outcome: null,
    day_two_outcome: null,
    detail_groups: [],
    project_training: {
      id: 9, version: 1, project_id: 21, state, started_on: "2026-11-30", deadline_on: "2026-12-02",
      locked_days: 3, overdue: false, assessed_at: "2026-11-30T10:00:00+08:00", calendar_issue: "",
      can_assess: false, can_repair_schedule: false, can_retry_writeback: false,
      writeback_state: "complete", writeback_error: "", subsidy_days: null, subsidy_amount: null,
    },
  });
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText(label, { exact: true })).toBeVisible();
});

it("retains the source fields when the live read reports a failure", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockResolvedValueOnce({
    ...candidate, source_read: { state: "failed", error_code: "candidate_source_unavailable" },
  });
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  await waitFor(() => expect(screen.getByRole("button", { name: "刷新来源资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "刷新来源资料" }));
  expect(await screen.findByText("本次来源读取失败，当前展示已保存资料")).toBeVisible();
  expect(screen.getByText("合成样本大学")).toBeVisible();
});

it("clears the previous candidate profile when access is denied on refresh", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockRejectedValueOnce(new ApiError(403, "无权查看候选人"));
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  await waitFor(() => expect(screen.getByRole("button", { name: "刷新来源资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "刷新来源资料" }));
  expect(await screen.findByText("无权查看候选人")).toBeVisible();
  expect(screen.queryByText("合成样本大学")).not.toBeInTheDocument();
});

it("formats raw boolean strings, ISO-8601 timestamps, linked record IDs, and source_record_id cleanly", async () => {
  api.candidateDetail.mockResolvedValue({
    ...candidate,
    detail_groups: [
      {
        key: "basic",
        label: "基础信息",
        fields: [
          { key: "source_record_id", label: "源记录标识", value: "reczz28geGXas7i5", source_value: "reczz28geGXas7i5", redacted: false, source_field: false },
          { key: "source_phone_valid", label: "来源手机号判断", value: "true", source_value: "true", redacted: false, source_field: true },
        ],
      },
      {
        key: "recruitment",
        label: "招聘跟进",
        fields: [
          { key: "interview_registration", label: "面试登记", value: { linked_record_ids: ["reczz28ecyFH1STq"] }, source_value: null, redacted: false, source_field: true },
          { key: "source_created_at", label: "来源创建时间", value: "2026-12-02T18:31:53+08:00", source_value: "2026-12-02T18:31:53+08:00", redacted: false, source_field: true },
        ],
      },
    ],
  });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CandidateDetailPage id={42} navigate={vi.fn()} />
  </ConfigProvider></AppProviders>);
  expect(await screen.findByText("已关联飞书记录")).toBeVisible();
  expect(screen.getByText("是")).toBeVisible();
  expect(screen.getByText("已关联 1 条记录")).toBeVisible();
  expect(screen.getByText("2026-12-02 18:31")).toBeVisible();
  expect(screen.queryByText(/reczz28|2026-12-02T18:31/)).not.toBeInTheDocument();
});

it.each([
  [{ training_result: "通过", day_two_outcome: "passed", onboarding_link_issue: "number_unverified" }, "旧版通过 · 入职待核对（历史）"],
  [{ training_result: null, source_training_result: "培训储备", day_one_outcome: null, day_two_outcome: null }, "培训储备（历史来源） · 来源"],
  [{ training_result: null, source_training_result: null, day_one_outcome: null, day_two_outcome: null }, "待评定"],
])("uses the shared trainingResult priority consistent with FormalCandidatesPage: %#", async (overrides, expectedLabel) => {
  api.candidateDetail.mockResolvedValue({ ...candidate, ...overrides });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CandidateDetailPage id={42} navigate={vi.fn()} />
  </ConfigProvider></AppProviders>);
  expect(await screen.findByText(expectedLabel)).toBeVisible();
});

it("returns to person detail when opened from a person page", async () => {
  const navigate = vi.fn();
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/people/7" userId={1}>
        <CandidateDetailPage id={42} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/hr/candidates/42" userId={1}>
        <CandidateDetailPage id={42} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "返回人员详情" }));
  expect(navigate).toHaveBeenCalledWith("/people/7");
});

it.each([
  [{ training_flow: "project_v1", first_day_status: null, project_training: null }, "待确定"],
  [{ training_flow: "project_v1", first_day_status: "岗前培训中放弃", project_training: null }, "岗前培训中放弃"],
  [{ training_flow: "project_v1", first_day_status: "放弃到岗-未签到/失联", project_training: null }, "放弃到岗-未签到/失联"],
])("displays project_v1 detail states without 待项目签退: %#", async (overrides, expectedLabel) => {
  api.candidateDetail.mockResolvedValue({ ...candidate, ...overrides });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CandidateDetailPage id={42} navigate={vi.fn()} />
  </ConfigProvider></AppProviders>);
  expect((await screen.findAllByText(expectedLabel)).length).toBeGreaterThanOrEqual(1);
  expect(screen.queryByText("待项目签退")).not.toBeInTheDocument();
});

it("renders a Skeleton while loading and keeps content visible during explicit live refresh", async () => {
  let resolveLive!: (value: typeof candidate) => void;
  const pendingLive = new Promise<typeof candidate>((resolve) => {
    resolveLive = resolve;
  });
  let resolveInitial!: (value: typeof candidate) => void;
  api.candidateDetail
    .mockImplementationOnce(
      () =>
        new Promise<typeof candidate>((resolve) => {
          resolveInitial = resolve;
        }),
    )
    .mockImplementationOnce(() => pendingLive);

  const { container } = render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );

  expect(container.querySelector(".ant-skeleton")).toBeInTheDocument();
  expect(screen.queryByText("正在读取候选人详情…")).not.toBeInTheDocument();

  resolveInitial(candidate);
  expect(await screen.findByText("合成样本大学")).toBeVisible();
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal), false);

  const refreshButton = screen.getByRole("button", { name: "刷新来源资料" });
  fireEvent.click(refreshButton);

  expect(api.candidateDetail).toHaveBeenLastCalledWith(42, expect.any(AbortSignal), true);
  expect(screen.getByText("合成样本大学")).toBeVisible();

  resolveLive({
    ...candidate,
    source_read: { state: "live", read_at: "2026-12-08T10:00:00+08:00", error_code: null },
  });
  expect(await screen.findByText("本次读取成功")).toBeVisible();
});
