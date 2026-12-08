import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../../app/AppProviders";
import { ApiError } from "../api";
import { ProjectCandidatesSection } from "./ProjectCandidatesSection";
import type { ProjectCandidateItem, ProjectCandidatePage } from "../../hr/projectTrainingApi";

const { projectCandidates, detail, assess, retryWriteback, repairCalendar } = vi.hoisted(() => ({
  projectCandidates: vi.fn(),
  detail: vi.fn(),
  assess: vi.fn(),
  retryWriteback: vi.fn(),
  repairCalendar: vi.fn(),
}));

vi.mock("../../hr/projectTrainingApi", () => ({
  projectTrainingApi: {
    projectCandidates,
    detail,
    assess,
    retryWriteback,
    repairCalendar,
  },
}));

function makeCandidate(overrides: Partial<ProjectCandidateItem> = {}): ProjectCandidateItem {
  return {
    id: 101,
    candidate_id: 101,
    name: "候选张三",
    recruitment_number: "R-PRJ-01",
    role: "标注员",
    work_location: "成都",
    arrival_date: "2026-11-26",
    actual_arrival_date: "2026-11-26",
    checkout_state: "matched",
    checkout_submitted_at: "2026-11-26T09:30:00+08:00",
    training_location: "成都",
    decline_reason: null,
    candidate_status: "training",
    first_day_status: "培训中",
    training_flow: "project_v1",
    configured_training_days: 3,
    project_training: {
      id: 1,
      version: 1,
      project_id: 9,
      state: "training",
      locked_days: 3,
      started_on: "2026-11-26",
      deadline_on: "2026-11-30",
      calendar_issue: "",
      overdue: true,
      assessed_at: null,
      assessed_day: null,
      schedule_dates: ["2026-11-26", "2026-11-27", "2026-11-30"],
      can_assess: true,
      subsidy_days: null,
      subsidy_amount: null,
      writeback_state: "failed",
      writeback_error: "feishu_timeout",
      can_retry_writeback: true,
      can_repair_schedule: false,
    },
    assessed_outcome: null,
    assessed_at: null,
    writeback_state: "failed",
    writeback_error: "feishu_timeout",
    onboarding_status: null,
    onboarding_id: null,
    onboarding_link_issue: null,
    can_assess: true,
    can_retry_writeback: true,
    can_update_status: true,
    ...overrides,
  };
}

function pagePayload(items: ProjectCandidateItem[]): ProjectCandidatePage {
  return {
    project_id: 9,
    project_status: "OPERATING",
    is_terminal: false,
    total: items.length,
    page: 1,
    page_size: 10,
    counts: {
      all: 2,
      pending: 1,
      training: 1,
      passed: 0,
      eliminated: 0,
      abandoned: 0,
    },
    items,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

it("hides section cleanly without failing on HTTP 403", async () => {
  projectCandidates.mockRejectedValue(new ApiError(403, "无权查看项目候选人"));
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ProjectCandidatesSection projectId={9} />
      </ConfigProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(projectCandidates).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("group", { name: "项目候选人" })).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("filters, searches, opens assessment maintenance dialog, and retries failed writeback", async () => {
  const onTrainingSaved = vi.fn();
  const trainingItem = makeCandidate();
  const pendingItem = makeCandidate({
    id: 102,
    candidate_id: 102,
    name: "候选李四",
    recruitment_number: "R-PRJ-02",
    actual_arrival_date: null,
    checkout_state: "not_checked_out",
    checkout_submitted_at: null,
    training_location: null,
    candidate_status: "pending",
    first_day_status: "待确定",
    project_training: null,
    writeback_state: null,
    writeback_error: "",
    can_assess: false,
    can_retry_writeback: false,
    can_update_status: true,
  });

  projectCandidates.mockImplementation((_pid, query) => {
    if (query.status === "pending") {
      return Promise.resolve(pagePayload([pendingItem]));
    }
    if (query.q === "R-PRJ-02") {
      return Promise.resolve(pagePayload([pendingItem]));
    }
    return Promise.resolve(pagePayload([trainingItem, pendingItem]));
  });
  detail.mockResolvedValue({
    id: 101,
    name: "候选张三",
    first_day_status: "培训中",
    candidate_status: "training",
    configured_training_days: 3,
    project_training: trainingItem.project_training,
    writeback_state: "failed",
    writeback_error: "feishu_timeout",
    can_retry_writeback: true,
    onboarding_id: null,
    onboarding_link_issue: null,
    can_retry_training_link: false,
  });
  assess.mockResolvedValue({
    ...trainingItem.project_training!,
    state: "passed",
    assessed_day: 1,
    can_assess: false,
  });
  retryWriteback.mockResolvedValue({
    ...trainingItem.project_training!,
    writeback_state: "pending",
    writeback_error: "",
    can_retry_writeback: false,
  });

  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ProjectCandidatesSection projectId={9} onTrainingSaved={onTrainingSaved} />
      </ConfigProvider>
    </AppProviders>,
  );

  const section = within(await screen.findByRole("group", { name: "项目候选人" }));
  expect(section.getByText("候选张三")).toBeVisible();
  expect(section.getByText("已逾期")).toBeVisible();
  expect(section.getByText("feishu_timeout")).toBeVisible();

  // Direct writeback retry
  fireEvent.click(section.getByRole("button", { name: "重试回写" }));
  await waitFor(() => expect(retryWriteback).toHaveBeenCalledWith(101));
  expect(onTrainingSaved).toHaveBeenCalledTimes(1);

  // Open assessment dialog & submit pass
  fireEvent.click(section.getByRole("button", { name: "培训评定" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("可在培训周期内提前评定")).toBeInTheDocument();
  const selects = dialog.getAllByRole("combobox");
  fireEvent.mouseDown(selects[0]);
  fireEvent.click(await screen.findByText("培训通过"));
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));
  await waitFor(() =>
    expect(assess).toHaveBeenCalledWith(101, {
      outcome: "passed",
      expected_version: 1,
      day: 1,
    }),
  );

  // Filter by pending status & search by recruitment number
  fireEvent.click(section.getByRole("radio", { name: /待签退\/未到岗/ }));
  await waitFor(() =>
    expect(projectCandidates).toHaveBeenCalledWith(
      9,
      expect.objectContaining({ status: "pending", page: 1 }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.change(section.getByRole("textbox", { name: "搜索项目候选人" }), {
    target: { value: "R-PRJ-02" },
  });
  await waitFor(() =>
    expect(projectCandidates).toHaveBeenCalledWith(
      9,
      expect.objectContaining({ q: "R-PRJ-02", page: 1 }),
      expect.any(AbortSignal),
    ),
  );
});
