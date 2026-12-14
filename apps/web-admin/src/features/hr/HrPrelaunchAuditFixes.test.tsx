import { ConfigProvider } from "antd";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import type { Capabilities, Schema } from "../projects/api";
import { ApprovalDetailPage } from "./ApprovalDetailPage";
import { ApprovalSectionPage } from "./ApprovalSectionPage";
import ContractRenewalsPage from "./ContractRenewalsPage";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { OutingApprovalPage } from "./OutingApprovalPage";
import { PersonAttendanceRecords } from "./PersonAttendanceRecords";
import { ProjectTrainingPanel } from "./ProjectTrainingPanel";
import { approvalCategoryPath, type ApprovalDefinition } from "./approvalSections";
import { formatOnDutyDays } from "./onDutyDays";
import { sourceLabel } from "./peopleDashboardPresentation";
import { ExternalPeoplePage } from "../external-people/ExternalPeople";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post, PUT: vi.fn(), PATCH: vi.fn(), DELETE: vi.fn() },
}));

const ok = (data: unknown) => ({ data, response: new Response() });
const capabilities: Capabilities = {
  ...EMPTY_CAPABILITIES,
  permissions_mode: "GRANULAR",
  operations: {
    "hr.view_people": true,
    "hr.view_assignment_history": true,
    "integration.view_approval_events": true,
    "integration.view_sync": true,
  },
};

function makeDirectoryItem(
  category: ApprovalDefinition["category"],
  name: string,
  queryType: ApprovalDefinition["records_query_type"],
): ApprovalDefinition {
  return {
    category,
    name,
    route: approvalCategoryPath(category),
    definition_status: "VERIFIED",
    records_status: "SUPPORTED",
    records_query_type: queryType,
    can_read_records: true,
    can_create: false,
    can_handle: false,
    verified_at: "2026-12-01T00:00:00+08:00",
    reason_code: "supported",
    reason_text: "",
  };
}

beforeEach(() => {
  clearAllPersistedPageStates();
  get.mockReset();
  post.mockReset();
});

describe("HR pre-launch audit frontend regressions", () => {
  it("#3 resets filters and sync errors when switching approval categories", async () => {
    const leaveItem = makeDirectoryItem("LEAVE_REQUEST", "请假申请", "LEAVE");
    const overtimeItem = makeDirectoryItem("OVERTIME_REQUEST", "加班申请", "OVERTIME");
    const directory = { data: { items: [leaveItem, overtimeItem] }, reload: vi.fn() };
    get.mockResolvedValue(
      ok({
        items: [],
        count: 0,
        can_backfill: false,
        statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 },
      }),
    );
    post.mockResolvedValue({ error: { detail: "请假同步失败" }, response: new Response(null, { status: 503 }) });

    const view = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PilotNavigationProvider path={leaveItem.route} userId={1}>
            <ApprovalSectionPage path={leaveItem.route} directory={directory} navigate={vi.fn()} />
          </PilotNavigationProvider>
        </ConfigProvider>
      </AppProviders>,
    );

    const syncBtn = await screen.findByRole("button", { name: "同步近24小时" });
    expect(screen.queryByRole("button", { name: "补读历史审批" })).not.toBeInTheDocument();
    expect(view.container.querySelector(".erp-sticky-list")).not.toBeNull();
    fireEvent.click(syncBtn);
    expect(await screen.findByText("请假同步失败")).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByRole("combobox", { name: "飞书审批状态" }));
    fireEvent.click(await screen.findByText("已通过", { selector: ".ant-select-item-option-content" }));
    await waitFor(() =>
      expect(get).toHaveBeenLastCalledWith(
        "/api/v1/integrations/feishu/approvals",
        expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: "LEAVE", feishu_status: "APPROVED" }) } }),
      ),
    );

    view.rerender(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PilotNavigationProvider path={overtimeItem.route} userId={1}>
            <ApprovalSectionPage path={overtimeItem.route} directory={directory} navigate={vi.fn()} />
          </PilotNavigationProvider>
        </ConfigProvider>
      </AppProviders>,
    );

    await waitFor(() =>
      expect(get).toHaveBeenLastCalledWith(
        "/api/v1/integrations/feishu/approvals",
        expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: "OVERTIME" }) } }),
      ),
    );
    expect(get.mock.calls.at(-1)?.[1]?.params?.query?.feishu_status).toBeUndefined();
    expect(screen.queryByText("请假同步失败")).not.toBeInTheDocument();
  });

  it("#4 distinguishes read failures from unmatched people and surfaces rematch failure", async () => {
    const failedDetail: Schema["ApprovalDisplayDetail"] = {
      instance_code: "inst-failed-1",
      latest_event_id: 10,
      serial_number: null,
      approval_type: "POSITION_TRANSFER",
      person_id: null,
      employee_no: null,
      person_name: null,
      feishu_status: "PENDING",
      erp_status: "OBSERVED",
      metadata_status: "FAILED",
      metadata_error_code: "approval_read_rejected",
      occurred_at: null,
      received_at: "2026-12-10T00:00:00Z",
      effective_at: null,
      personnel_change_ids: [],
      read_only: true,
      can_retry_execution: false,
      unprocessed_reason: null,
      target: {},
      timeline: [],
    };
    get.mockResolvedValue(ok(failedDetail));
    post.mockResolvedValue({
      error: { detail: "飞书拒绝读取该审批详情，请核对应用权限" },
      response: new Response(null, { status: 503 }),
    });

    render(
      <AppProviders>
        <ApprovalDetailPage instanceCode="inst-failed-1" capabilities={capabilities} navigate={vi.fn()} />
      </AppProviders>,
    );

    expect(await screen.findByText("审批展示资料读取失败")).toBeInTheDocument();
    expect(screen.queryByText("审批记录尚未匹配人员")).not.toBeInTheDocument();
    expect(screen.getAllByText("读取失败").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
    expect(await screen.findByText("飞书拒绝读取该审批详情，请核对应用权限")).toBeInTheDocument();
  });

  it("#5 displays unmatched outing reference info and supports rematch", async () => {
    const unmatchedOuting: Schema["OutingRecord"] = {
      id: 41,
      source: "FEISHU",
      applicant: null,
      subject_ref_name: "王五",
      subject_ref_employee_no: "MCE999",
      unmatched_reason_code: "feishu_mapping_missing",
      unmatched_reason: "系统中尚未同步该员工的飞书账号映射",
      status: "READ",
      can_retry: false,
      can_rematch: true,
      feishu_status: "APPROVED",
      serial_number: "OUT-20261210-001",
      start_at: "2026-12-10T09:00:00+08:00",
      end_at: "2026-12-10T11:00:00+08:00",
      duration_hours: "2",
      updated_at: "2026-12-10T11:30:00+08:00",
    };
    const matchedOuting: Schema["OutingRecord"] = {
      ...unmatchedOuting,
      applicant: "王五",
      subject_ref_name: null,
      subject_ref_employee_no: null,
      unmatched_reason_code: null,
      unmatched_reason: null,
      can_rematch: false,
    };
    let rematched = false;
    get.mockImplementation(async () =>
      ok({
        count: 1,
        items: [rematched ? matchedOuting : unmatchedOuting],
        local_status: "DISABLED",
        feishu_configured: true,
        feishu_readiness: "READY",
        official_submission_enabled: false,
        observation_enabled: true,
        feishu_pending_reads: false,
        can_backfill: false,
        pending_reads: 0,
        read_failures: 0,
      } satisfies Schema["OutingPage"]),
    );
    post.mockImplementation(async () => {
      rematched = true;
      return ok(matchedOuting);
    });

    const { container } = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <OutingApprovalPage />
        </ConfigProvider>
      </AppProviders>,
    );

    expect(await screen.findByText("OUT-20261210-001")).toBeInTheDocument();
    expect(screen.getByText("未匹配（飞书原单：王五 / 工号：MCE999）")).toBeInTheDocument();
    expect(container.querySelector(".erp-sticky-list")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "补读历史审批" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "重新匹配" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/api/v1/integrations/feishu/outing-approvals/{record_id}/rematch", {
        params: { path: { record_id: 41 } },
      }),
    );
    expect(await screen.findByText("王五")).toBeInTheDocument();
  });

  it("#7 shows custom-range read_errors and resets mutation error on mode switch", async () => {
    get.mockImplementation(async (_path: string, init?: { params?: { query?: Record<string, string> } }) => {
      const q = init?.params?.query ?? {};
      if (q.date_from) {
        return ok({
          person_id: 7,
          date_from: q.date_from,
          date_to: q.date_to,
          daily_records: [],
          read_errors: [{ month: "2026-11", error_code: "attendance_read_failed" }],
        });
      }
      return ok({
        person_id: 7,
        month: q.month ?? "2026-12",
        state: "SUCCESS",
        can_refresh: true,
        can_backfill: false,
        daily_records: [],
        history: [],
      });
    });
    post.mockResolvedValue({ error: { detail: "刷新考勤失败" }, response: new Response(null, { status: 503 }) });

    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PersonAttendanceRecords personId={7} />
        </ConfigProvider>
      </AppProviders>,
    );

    const refreshBtn = await screen.findByRole("button", { name: "刷新本月出勤" });
    fireEvent.click(refreshBtn);
    expect(await screen.findByText("刷新考勤失败")).toBeInTheDocument();

    fireEvent.click(screen.getByText("自定义日期"));
    await waitFor(() => expect(screen.queryByText("刷新考勤失败")).not.toBeInTheDocument());
    expect(await screen.findByText("所选日期区间内部分月份考勤读取失败")).toBeInTheDocument();
    expect(screen.getByText(/2026-11：/)).toBeInTheDocument();
  });

  it("#11 formats on-duty days for pending onboarding and future hire dates without mislabeling", () => {
    expect(formatOnDutyDays(null, "PENDING_ONBOARDING", "2026-12-01")).toBe("未入职");
    expect(formatOnDutyDays(null, "EMPLOYED", "2099-01-01")).toBe("尚未到岗");
    expect(formatOnDutyDays(null, "EMPLOYED", null)).toBe("待核实");
    expect(formatOnDutyDays(45, "EMPLOYED", "2025-01-01")).toBe("45 天");
  });

  it("#13 adds erp-sticky-list to ExternalPeoplePage", async () => {
    get.mockResolvedValue(ok({ items: [], count: 0, filter_options: { project_names: [], vendor_names: [] } }));
    const { container } = render(
      <AppProviders>
        <ExternalPeoplePage navigate={vi.fn()} />
      </AppProviders>,
    );
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container.querySelector(".erp-sticky-list")).not.toBeNull();
  });

  it("#18 locks Day 3 select when Day 1 or Day 2 reaches terminal outcome and resets modal error on cancel", async () => {
    const legacyRow = {
      id: 5,
      formal: true,
      can_edit: true,
      day_one_passed: true,
      day_one_outcome: "passed",
      day_two_outcome: "passed",
      day_two_own_outcome: "passed",
      day_three_outcome: null,
      number_verified: true,
      onboarding_id: 99,
      has_onboarding: true,
    };
    const legacyView = render(
      <AppProviders>
        <CandidateTrainingPanel row={legacyRow as never} busy={false} setBusy={vi.fn()} loading={false} saved={vi.fn()} navigate={vi.fn()} />
      </AppProviders>,
    );
    const day3Select = screen.getByRole("combobox", { name: "第三天评定" });
    expect(day3Select).toBeDisabled();
    legacyView.unmount();

    post.mockResolvedValue({ error: { detail: "版本号冲突" }, response: new Response(null, { status: 409 }) });
    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <ProjectTrainingPanel
            row={{
              id: 8,
              project_training: {
                state: "training",
                locked_days: 2,
                started_on: "2026-12-01",
                deadline_on: "2026-12-15",
                schedule_dates: ["2026-12-01", "2026-12-02"],
                overdue: false,
                assessed_day: null,
                subsidy_days: null,
                subsidy_amount: null,
                writeback_state: "pending",
                version: 1,
                can_assess: true,
                can_repair_schedule: false,
                can_retry_writeback: false,
              },
            } as never}
            saved={vi.fn()}
            navigate={vi.fn()}
          />
        </ConfigProvider>
      </AppProviders>,
    );
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "第一天评定" }));
    fireEvent.click(await screen.findByText("培训通过", { selector: ".ant-select-item-option-content" }));
    const confirmDialog = within(await screen.findByRole("dialog"));
    fireEvent.click(confirmDialog.getByRole("button", { name: /确\s*认/ }));
    expect(await confirmDialog.findByText("版本号冲突")).toBeInTheDocument();
    fireEvent.click(confirmDialog.getByRole("button", { name: "再想想" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.mouseDown(screen.getByRole("combobox", { name: "第一天评定" }));
    fireEvent.click(await screen.findByText("培训通过", { selector: ".ant-select-item-option-content" }));
    const reopened = within(await screen.findByRole("dialog"));
    expect(reopened.queryByText("版本号冲突")).not.toBeInTheDocument();
  });

  it("#19 debounces renewal search input and preserves rows during reload", async () => {
    vi.useFakeTimers();
    try {
      get.mockResolvedValue(
        ok({
          count: 1,
          items: [
            {
              id: 1,
              person_name: "续签员工",
              employee_no: "MCE01",
              original_ends_on: "2026-12-31",
              renewal_starts_on: "2027-01-01",
              renewal_ends_on: "2027-06-30",
              stage: "待员工确认",
              assignee_name: "续签员工",
              assignee_kind: "EMPLOYEE",
            },
          ],
          can_discover: false,
          review_count: 0,
          review_items: [],
        }),
      );
      render(
        <AppProviders>
          <PilotNavigationProvider path="/hr/contract-renewals" userId={1}>
            <ContractRenewalsPage canManage canViewOriginal={false} />
          </PilotNavigationProvider>
        </AppProviders>,
      );
      await act(async () => {
        await Promise.resolve();
      });
      const initialCalls = get.mock.calls.length;
      const input = screen.getByLabelText("姓名或员工编号");
      fireEvent.change(input, { target: { value: "续" } });
      fireEvent.change(input, { target: { value: "续签" } });
      expect(get.mock.calls.length).toBe(initialCalls);

      await act(async () => {
        vi.advanceTimersByTime(310);
        await Promise.resolve();
      });
      expect(get.mock.calls.length).toBe(initialCalls + 1);
      expect(get).toHaveBeenLastCalledWith(
        "/api/v1/hr/contract-renewals",
        expect.objectContaining({ params: { query: expect.objectContaining({ search: "续签" }) } }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("#21 maps FEISHU_PERSONNEL_SOURCE to 飞书人员主库", () => {
    expect(sourceLabel("FEISHU_PERSONNEL_SOURCE")).toBe("飞书人员主库");
  });
});
