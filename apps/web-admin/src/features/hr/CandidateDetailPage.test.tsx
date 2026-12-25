import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import {
  clearAllPersistedPageStates,
  createAccountPageStore,
} from "../../shared/navigation/pageStateStore";
import { CandidateDetailPage } from "./CandidateDetailPage";
import fixture from "../../test/candidateProfileFixture.json";
import { ApiError } from "../projects/api";

const api = vi.hoisted(() => ({
  candidateDetail: vi.fn(),
  issueOnboardingMaterialsLink: vi.fn(),
  recordLocalTrainingAction: vi.fn(),
}));
const projectApi = vi.hoisted(() => ({
  assess: vi.fn(),
}));

vi.mock("./api", () => ({ hrApi: api }));
vi.mock("./projectTrainingApi", () => ({ projectTrainingApi: projectApi }));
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

it("renders core highlights, switches all 6 tabs with attachments/redacted fields, and returns to register", async () => {
  const navigate = vi.fn();
  const detailWithRedacted = {
    ...candidate,
    onboarding_id: 77,
    can_assign_scope: true,
    detail_groups: [
      ...candidate.detail_groups.map((group) =>
        group.key === "onboarding"
          ? {
              ...group,
              fields: group.fields.map((field) =>
                field.key === "source_salary"
                  ? { ...field, value: null, source_value: null, redacted: true }
                  : field,
              ),
            }
          : group,
      ),
      {
        key: "custom_extra",
        label: "附加背景",
        fields: [
          {
            key: "extra_note",
            label: "附加备注",
            value: "自定义扩展页签字段",
            source_value: "自定义扩展页签字段",
            redacted: false,
            source_field: false,
          },
        ],
      },
    ],
  };
  api.candidateDetail.mockResolvedValue(detailWithRedacted);

  const { container } = render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={navigate} />
      </ConfigProvider>
    </AppProviders>,
  );

  expect(await screen.findByRole("heading", { name: "候选甲" })).toBeVisible();

  // Header includes quick actions and compact timestamp without verbose snapshot tip.
  expect(screen.queryByText(/当前展示本地已保存快照/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "核对培训归属" })).toBeVisible();
  expect(screen.getByRole("button", { name: "查看入职清单" })).toBeVisible();
  expect(screen.getByText("更新于 11-27 16:00")).toBeVisible();

  // Compact 5-item horizontal summary card renders core summary fields without redundant sync/employee card.
  const highlights = screen.getByRole("region", { name: "核心重点概览" });
  expect(highlights).toHaveClass("cd-summary-strip");
  for (const label of ["需求项目", "应聘岗位", "到岗日期", "培训阶段与截止日", "入职与主库衔接"]) {
    expect(within(highlights).getByText(label)).toBeVisible();
  }
  expect(within(highlights).getByText("合成培训项目")).toBeVisible();
  expect(within(highlights).getByText(/旧版培训通过（历史）/)).toBeVisible();

  // All 6 tabs render and default active tab is 基础信息.
  for (const tabLabel of ["基础信息", "应聘与项目", "培训与评定", "入职与建档", "教育与能力", "招聘跟进"]) {
    expect(screen.getByRole("tab", { name: tabLabel })).toBeVisible();
  }
  expect(screen.getByRole("tab", { name: "基础信息" })).toHaveAttribute("aria-selected", "true");
  const basicSection = screen.getByRole("region", { name: "基础信息" });
  const basicTermNodes = within(basicSection).getAllByRole("term");
  const basicTerms = basicTermNodes.map(
    (node) => node.querySelector(".cd-field-label")?.textContent,
  );
  expect(basicTerms.slice(0, 4)).toEqual(["姓名", "联系方式", "招聘入职编号", "员工编号"]);
  expect(basicTerms.slice(-2)).toEqual(["来源系统", "源记录标识"]);
  // Feishu-synced fields carry a subtle 来源于飞书 badge; MMOS local fields do not.
  expect(within(basicTermNodes[0]).getByText("来源于飞书")).toBeVisible();
  expect(within(basicTermNodes[3]).queryByText("来源于飞书")).not.toBeInTheDocument();
  expect(within(basicTermNodes[basicTermNodes.length - 1]).queryByText("来源于飞书")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "应聘与项目" })).not.toBeInTheDocument();
  expect(container.querySelector(".cd-value-highlight")).toBeInTheDocument();
  expect(container.querySelector(".cd-field--highlight")).not.toBeInTheDocument();
  expect(container.querySelector(".cd-value-pill")).not.toBeInTheDocument();

  // Tab 2: 应聘与项目
  fireEvent.click(screen.getByRole("tab", { name: "应聘与项目" }));
  expect(screen.getByRole("tab", { name: "应聘与项目" })).toHaveAttribute("aria-selected", "true");
  const applicationSection = await screen.findByRole("region", { name: "应聘与项目" });
  expect(within(applicationSection).getByRole("heading", { name: "应聘与项目" })).toBeVisible();
  expect(within(applicationSection).getByText("质检工程师")).toBeVisible();
  expect(within(applicationSection).getByText("晨星计划第三期")).toBeVisible();
  expect(within(applicationSection).getByText("合成负责人")).toBeVisible();
  expect(within(applicationSection).getByText("线上")).toBeVisible();
  expect(screen.queryByRole("region", { name: "基础信息" })).not.toBeInTheDocument();

  // Tab 3: 培训与评定
  fireEvent.click(screen.getByRole("tab", { name: "培训与评定" }));
  expect(await screen.findByText("培训操作区")).toBeVisible();
  expect(screen.getByText("培训记录")).toBeVisible();
  const subsidyTerm = screen.getByText("培训补贴发放天数（项目经理填写）").closest("dt");
  expect(subsidyTerm).not.toBeNull();
  expect(within(subsidyTerm as HTMLElement).getByText("来源于飞书")).toBeVisible();
  const localStageTerm = screen.getByText("培训阶段").closest("dt");
  expect(within(localStageTerm as HTMLElement).queryByText("来源于飞书")).not.toBeInTheDocument();

  // Saving inside a non-default tab preserves the active tab on snapshot reload.
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal), false);
  fireEvent.click(screen.getByRole("button", { name: "触发本地保存" }));
  await waitFor(() =>
    expect(api.candidateDetail).toHaveBeenLastCalledWith(42, expect.any(AbortSignal), false),
  );
  expect(screen.getByRole("tab", { name: "培训与评定" })).toHaveAttribute("aria-selected", "true");

  // Tab 4: 入职与建档 (preserves redacted field mask and distinguishes local vs Feishu fields)
  fireEvent.click(screen.getByRole("tab", { name: "入职与建档" }));
  expect(await screen.findByText("入职摘要")).toBeVisible();
  expect(screen.getAllByText("无查看权限").length).toBeGreaterThanOrEqual(1);
  const onboardingSection = screen.getByRole("region", { name: "入职摘要" });
  const localOnboardingTerm = within(onboardingSection).getByText("入职清单状态").closest("dt");
  expect(within(localOnboardingTerm as HTMLElement).queryByText("来源于飞书")).not.toBeInTheDocument();
  const feishuOnboardingTerm = within(onboardingSection).getByText("进入入职清单").closest("dt");
  expect(within(feishuOnboardingTerm as HTMLElement).getByText("来源于飞书")).toBeVisible();
  const feishuPersonTerm = within(onboardingSection).getByText("人员").closest("dt");
  expect(within(feishuPersonTerm as HTMLElement).getByText("来源于飞书")).toBeVisible();

  // Tab 5: 教育与能力 (renders education, ability, and safe attachment link)
  fireEvent.click(screen.getByRole("tab", { name: "教育与能力" }));
  expect(await screen.findByText("教育履历")).toBeVisible();
  expect(screen.getByText("能力资料")).toBeVisible();
  expect(screen.getByText("合成样本大学")).toBeVisible();
  expect(screen.getByText("日语N1")).toBeVisible();
  const resumeLink = screen.getByRole("link", { name: "合成简历.pdf" });
  expect(resumeLink).toHaveAttribute(
    "href",
    expect.stringContaining("/api/v1/hr/candidates/42/attachments/"),
  );
  expect(resumeLink.closest(".cd-field--wide")).not.toBeNull();

  // Tab 6: 招聘跟进 + unknown group fallback tab
  fireEvent.click(screen.getByRole("tab", { name: "招聘跟进" }));
  const recruitmentSection = screen.getByRole("region", { name: "招聘跟进" });
  expect(within(recruitmentSection).getByRole("heading", { name: "招聘跟进" })).toBeVisible();
  expect(within(recruitmentSection).getByText("招聘渠道")).toBeVisible();
  const feishuStatusTerm = within(recruitmentSection).getByText("状态").closest("dt");
  expect(within(feishuStatusTerm as HTMLElement).getByText("来源于飞书")).toBeVisible();

  fireEvent.click(screen.getByRole("tab", { name: "附加背景" }));
  expect(await screen.findByText("自定义扩展页签字段")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "返回候选人库" }));
  expect(navigate).toHaveBeenCalledWith("/hr/candidates");
});

it("supports top-right project_v1 assessment select to open pass and eliminate subsidy modals and disables when read-only", async () => {
  const activeProjectCandidate = {
    ...candidate,
    training_flow: "project_v1",
    first_day_status: "培训中",
    day_one_outcome: null,
    day_two_outcome: null,
    project_training: {
      id: 9,
      version: 5,
      project_id: 21,
      state: "training",
      started_on: "2026-11-30",
      deadline_on: "2026-12-03",
      schedule_dates: ["2026-11-30", "2026-12-01", "2026-12-03"],
      locked_days: 3,
      overdue: false,
      assessed_at: null,
      assessed_day: null,
      calendar_issue: "",
      can_assess: true,
      can_repair_schedule: false,
      can_retry_writeback: false,
      writeback_state: "pending",
      writeback_error: "",
      subsidy_days: null,
      subsidy_amount: null,
    },
  };
  api.candidateDetail.mockResolvedValue(activeProjectCandidate);
  projectApi.assess.mockResolvedValue({ ...activeProjectCandidate.project_training, state: "passed", version: 6 });

  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );

  const select = await screen.findByRole("combobox", { name: "培训结果判定" });
  expect(select).toBeEnabled();

  // Select 通过 -> opens confirm modal
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("通过", { selector: ".ant-select-item-option-content" }));
  const confirmDialog = await screen.findByRole("dialog");
  expect(within(confirmDialog).getByText(/确认.*评定通过/)).toBeInTheDocument();
  fireEvent.click(within(confirmDialog).getByRole("button", { name: /确认通过|确\s*定/ }));
  await waitFor(() =>
    expect(projectApi.assess).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ outcome: "passed", expected_version: 5 }),
    ),
  );

  // Select 不通过（淘汰） -> opens subsidy modal
  projectApi.assess.mockClear();
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("不通过（淘汰）", { selector: ".ant-select-item-option-content" }));
  const eliminateDialog = await screen.findByRole("dialog");
  fireEvent.change(within(eliminateDialog).getByRole("spinbutton", { name: "实际培训补贴天数" }), {
    target: { value: "2" },
  });
  fireEvent.click(within(eliminateDialog).getByRole("button", { name: "确认淘汰" }));
  await waitFor(() =>
    expect(projectApi.assess).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ outcome: "eliminated", expected_version: 5, subsidy_days: "2" }),
    ),
  );
});

it.each([
  ["passed", "通过"],
  ["eliminated", "淘汰"],
])("shows the 2.14 final project result and disables header assessment select: %s", async (state, label) => {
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
  expect(screen.getByRole("combobox", { name: "培训结果判定" })).toBeDisabled();
});

it("retains the source fields and stays on the active tab when live refresh fails", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockResolvedValueOnce({
    ...candidate, source_read: { state: "failed", error_code: "candidate_source_unavailable" },
  });
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  fireEvent.click(screen.getByRole("tab", { name: "教育与能力" }));
  expect(await screen.findByText("合成样本大学")).toBeVisible();

  await waitFor(() => expect(screen.getByRole("button", { name: "刷新来源资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "刷新来源资料" }));
  expect(await screen.findByText("本次来源读取失败，当前展示已保存资料")).toBeVisible();
  expect(screen.getByRole("tab", { name: "教育与能力" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText("合成样本大学")).toBeVisible();
});

it("clears the previous candidate profile when access is denied on refresh", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockRejectedValueOnce(new ApiError(403, "无权查看候选人"));
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  fireEvent.click(screen.getByRole("tab", { name: "教育与能力" }));
  expect(await screen.findByText("合成样本大学")).toBeVisible();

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
          { key: "source_phone_valid", label: "手机号判断", value: "true", source_value: "true", redacted: false, source_field: true },
          { key: "training_result", label: "培训结果", value: null, source_value: "通过", redacted: false, source_field: true },
        ],
      },
      {
        key: "recruitment",
        label: "招聘跟进",
        fields: [
          { key: "interview_registration", label: "面试登记", value: { linked_record_ids: ["reczz28ecyFH1STq"] }, source_value: null, redacted: false, source_field: true },
          { key: "source_created_at", label: "创建时间", value: "2026-12-02T18:31:53+08:00", source_value: "2026-12-02T18:31:53+08:00", redacted: false, source_field: true },
        ],
      },
    ],
  });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("已关联飞书记录")).toBeVisible();
  expect(screen.getByText("是")).toBeVisible();
  const feishuSourceTag = screen.getByText("飞书原表：通过").closest(".cd-field-source-original");
  expect(feishuSourceTag).not.toBeNull();
  const valueRow = feishuSourceTag?.closest(".cd-field-value-row");
  expect(valueRow).not.toBeNull();
  expect(within(valueRow as HTMLElement).getByText("—")).toBeVisible();
  expect(screen.queryByText(/来源原值/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "招聘跟进" }));
  expect(await screen.findByText("已关联 1 条记录")).toBeVisible();
  expect(screen.getByText("飞书原表：—")).toBeVisible();
  expect(screen.getByText("2026-12-02 18:31")).toBeVisible();
  expect(screen.queryByText(/reczz28|2026-12-02T18:31/)).not.toBeInTheDocument();
});

it.each([
  [{ training_result: "通过", day_two_outcome: "passed", onboarding_link_issue: "number_unverified" }, "旧版通过 · 入职待核对（历史）"],
  [{ training_result: null, source_training_result: "培训储备", day_one_outcome: null, day_two_outcome: null }, "培训储备（历史来源） · 来源"],
  [{ training_result: null, source_training_result: null, day_one_outcome: null, day_two_outcome: null }, "待评定"],
])("uses the shared trainingResult priority consistent with FormalCandidatesPage: %#", async (overrides, expectedLabel) => {
  api.candidateDetail.mockResolvedValue({ ...candidate, ...overrides });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );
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
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );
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
  expect(await screen.findByRole("region", { name: "基础信息" })).toBeVisible();
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal), false);

  const refreshButton = screen.getByRole("button", { name: "刷新来源资料" });
  fireEvent.click(refreshButton);

  expect(api.candidateDetail).toHaveBeenLastCalledWith(42, expect.any(AbortSignal), true);
  expect(screen.getByRole("region", { name: "基础信息" })).toBeVisible();

  resolveLive({
    ...candidate,
    source_read: { state: "live", read_at: "2026-12-08T10:00:00+08:00", error_code: null },
  });
  expect(await screen.findByText("更新于 12-08 10:00")).toBeVisible();
});

it("supports top-right legacy assessment select for pass and elimination subsidy modals", async () => {
  const activeLegacyCandidate = {
    ...candidate,
    training_flow: "legacy",
    can_edit: true,
    day_one_passed: false,
    day_one_outcome: null,
    day_two_outcome: null,
    day_two_own_outcome: null,
    day_three_outcome: null,
    can_eliminate_first_day: true,
    has_onboarding: false,
    onboarding_id: null,
  };
  api.candidateDetail.mockResolvedValue(activeLegacyCandidate);
  api.recordLocalTrainingAction.mockResolvedValue({ ok: true });

  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );

  const select = await screen.findByRole("combobox", { name: "培训结果判定" });
  expect(select).toBeEnabled();

  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("通过", { selector: ".ant-select-item-option-content" }));
  const passModal = await screen.findByRole("dialog");
  expect(within(passModal).getByText("确认第一天评定通过")).toBeInTheDocument();
  fireEvent.click(within(passModal).getByRole("button", { name: /确认通过/ }));
  await waitFor(() =>
    expect(api.recordLocalTrainingAction).toHaveBeenCalledWith(42, { action: "day_one" }),
  );

  api.recordLocalTrainingAction.mockClear();
  fireEvent.mouseDown(select);
  fireEvent.click(
    await screen.findByText("不通过（淘汰）", { selector: ".ant-select-item-option-content" }),
  );
  const eliminateModal = await screen.findByRole("dialog");
  expect(within(eliminateModal).getByText("第一天不通过 · 核定补贴")).toBeInTheDocument();
  fireEvent.change(within(eliminateModal).getByRole("textbox", { name: "实际补贴天数" }), {
    target: { value: "1.5" },
  });
  fireEvent.click(within(eliminateModal).getByRole("button", { name: /保存评定/ }));
  await waitFor(() =>
    expect(api.recordLocalTrainingAction).toHaveBeenCalledWith(42, {
      action: "day_one_eliminated",
      subsidy_days: "1.5",
    }),
  );
});

it("normalizes legacy persisted overview tab key to 基础信息 and persists 应聘与项目", async () => {
  createAccountPageStore("user:1").writeLru("detail.candidate.tab", "42", "overview");

  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/candidates/42" userId={1}>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <CandidateDetailPage id={42} navigate={vi.fn()} />
        </ConfigProvider>
      </PilotNavigationProvider>
    </AppProviders>,
  );

  expect(await screen.findByRole("region", { name: "基础信息" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "基础信息" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("region", { name: "应聘与项目" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "应聘与项目" }));
  expect(await screen.findByRole("region", { name: "应聘与项目" })).toBeVisible();

  view.unmount();
  render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/candidates/42" userId={1}>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <CandidateDetailPage id={42} navigate={vi.fn()} />
        </ConfigProvider>
      </PilotNavigationProvider>
    </AppProviders>,
  );

  expect(await screen.findByRole("region", { name: "应聘与项目" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "应聘与项目" })).toHaveAttribute("aria-selected", "true");
});

it("Wave 1 #8: renders onboarding material status without duplicated 资料 prefix", async () => {
  for (const [materialsState, expectedLabel] of [
    ["COMPLETE", "资料完整"],
    ["INCOMPLETE", "资料不全"],
    ["SUBMITTED", "已提交"],
    [null, "待本人提交"],
  ] as const) {
    api.candidateDetail.mockResolvedValueOnce({
      ...candidate,
      can_issue_material_link: materialsState === null,
      material_intake_id: null,
      detail_groups: candidate.detail_groups.map((group) =>
        group.key === "onboarding"
          ? {
              ...group,
              fields: [
                ...group.fields.filter((f) => f.key !== "onboarding_summary"),
                {
                  key: "onboarding_summary",
                  label: "入职摘要",
                  value: materialsState ? { materials: materialsState } : {},
                  source_value: null,
                  redacted: false,
                  source_field: false,
                },
              ],
            }
          : group,
      ),
    });
    const { unmount } = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <CandidateDetailPage id={42} navigate={vi.fn()} />
        </ConfigProvider>
      </AppProviders>,
    );
    expect(await screen.findByText(new RegExp(expectedLabel))).toBeVisible();
    expect(screen.queryByText(/资料资料/)).not.toBeInTheDocument();
    unmount();
  }
});

it("switches scope button to 修改培训归属 when department scope is already confirmed", async () => {
  api.candidateDetail.mockResolvedValueOnce({
    ...candidate,
    can_assign_scope: true,
    training_project_id: null,
    training_department_id: 18,
    training_department_name: "产研职能部",
    source_issues: [],
  });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CandidateDetailPage id={42} navigate={vi.fn()} />
      </ConfigProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("button", { name: "修改培训归属" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "核对培训归属" })).not.toBeInTheDocument();
});
