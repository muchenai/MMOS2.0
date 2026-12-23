import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App as AntApp, ConfigProvider } from "antd";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AssignmentImpact } from "../projects/AssignmentImpact";
import { AttendanceApprovalBackfillModal } from "./AttendanceApprovalBackfillModal";
import { PeopleMaintenanceModal } from "./PeopleMaintenanceModal";
import { ProjectTrainingEliminateModal } from "./ProjectTrainingModals";
import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { hrApi } from "./api";

vi.mock("./api", () => ({
  hrApi: {
    backfillAttendanceApprovals: vi.fn(),
    syncPeopleFeishuEmployment: vi.fn(),
    readPeopleFeishuSource: vi.fn(),
    recordLocalTrainingAction: vi.fn(),
  },
}));

describe("Wave 3 HR UX & Copy Polish", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("ProjectTrainingEliminateModal accepts 1.1/1.15/2.3/2 cleanly and rejects >2 decimals", async () => {
    const onConfirm = vi.fn();
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ProjectTrainingEliminateModal
          day={3}
          lockedDays={3}
          pending={false}
          onCancel={vi.fn()}
          onConfirm={onConfirm}
        />
      </ConfigProvider>,
    );

    const input = screen.getByRole("spinbutton");
    fireEvent.change(input, { target: { value: "1.234" } });
    fireEvent.click(screen.getByRole("button", { name: "确认淘汰" }));
    expect(await screen.findByText("补贴天数最多保留 2 位小数")).toBeInTheDocument();
    expect(onConfirm).not.toHaveBeenCalled();

    for (const validVal of [1.1, 1.15, 2.3, 2]) {
      onConfirm.mockClear();
      fireEvent.change(input, { target: { value: String(validVal) } });
      expect((input as HTMLInputElement).value).not.toMatch(/\.\d{3,}/);
      fireEvent.click(screen.getByRole("button", { name: "确认淘汰" }));
      await waitFor(() => expect(onConfirm).toHaveBeenCalledWith(validVal));
    }
  });

  it("AttendanceApprovalBackfillModal uses two independent DatePickers and removes engineering jargon", () => {
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <AntApp>
          <AttendanceApprovalBackfillModal
            open
            approvalType="LEAVE"
            onClose={vi.fn()}
          />
        </AntApp>
      </ConfigProvider>,
    );

    expect(screen.getByPlaceholderText("选择开始日期")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("选择结束日期")).toBeInTheDocument();
    expect(screen.queryByText(/enabled_from|7 天窗口/)).not.toBeInTheDocument();
  });

  it("AssignmentImpact renders Chinese permission names instead of raw English codes", () => {
    render(
      <AssignmentImpact
        impact={{
          login_ready: false,
          operations_before: [
            { permission_code: "hr.view_people", effective_scope: "none" },
            { permission_code: "payroll.view_social_security", effective_scope: "none" },
          ],
          operations_after: [
            { permission_code: "hr.view_people", effective_scope: "all" },
            { permission_code: "payroll.view_social_security", effective_scope: "restricted" },
          ],
          potential_permissions: [
            { permission_code: "hr.dispatch_contracts", scope: "department" },
          ],
        } as never}
      />,
    );

    expect(screen.getByText("查看人员主库")).toBeInTheDocument();
    expect(screen.getByText("查看社保五险台账")).toBeInTheDocument();
    expect(screen.getByText("批量发起与发送合同")).toBeInTheDocument();
    expect(screen.queryByText("hr.view_people")).not.toBeInTheDocument();
    expect(screen.queryByText("payroll.view_social_security")).not.toBeInTheDocument();
    expect(screen.queryByText("hr.dispatch_contracts")).not.toBeInTheDocument();
  });

  it("TrainingSubsidySummary shows actor_name instead of raw actor_id", () => {
    render(
      <TrainingSubsidySummary
        candidateId={10}
        reload={vi.fn()}
        subsidy={{
          state: "generated",
          basis: "corrected",
          can_retry: false,
          money: {
            days: "2.0",
            unit_rate: 80,
            amount: 160,
            history: [
              {
                actor_id: 42,
                actor_name: "核定人事甲",
                reason: "人工核验补录",
                before: { days: "1.0", amount: 80, basis: "day_one" },
                after: { days: "2.0", amount: 160, basis: "corrected" },
                recorded_at: "2026-12-20T09:00:00Z",
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText(/核定人事甲/)).toBeInTheDocument();
    expect(screen.queryByText(/操作人 42/)).not.toBeInTheDocument();
  });

  it("PeopleMaintenanceModal shows Chinese counts, employee name/no, Chinese reasons, hides app_id, and confirms apply", async () => {
    vi.mocked(hrApi.syncPeopleFeishuEmployment).mockResolvedValue({
      mode: "preview",
      app_id: "cli_secret_app_id",
      digest: "digest-1",
      updated: 0,
      counts: { EMPLOYED: 3, LEFT: 1, REVIEW: 1 },
      issues: [
        {
          person_id: 99,
          person_name: "测试员工甲",
          employee_no: "MCE9001",
          reason: "account_not_visible",
        },
      ],
    } as never);

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <PeopleMaintenanceModal open onClose={vi.fn()} onChanged={vi.fn()} />
      </ConfigProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "预览变更差异" }));

    expect(await screen.findByText("测试员工甲")).toBeInTheDocument();
    expect(screen.getByText("MCE9001")).toBeInTheDocument();
    expect(screen.getByText(/核验为离职/)).toBeInTheDocument();
    expect(screen.getByText(/飞书通讯录未查询到该账号/)).toBeInTheDocument();
    expect(screen.queryByText(/cli_secret_app_id/)).not.toBeInTheDocument();
    expect(screen.queryByText("account_not_visible")).not.toBeInTheDocument();

    // Clicking apply opens Popconfirm instead of immediately executing apply
    fireEvent.click(screen.getByRole("button", { name: "确认应用变更" }));
    expect(await screen.findByText(/确认应用本次飞书任职状态变更/)).toBeInTheDocument();
    expect(hrApi.syncPeopleFeishuEmployment).toHaveBeenCalledTimes(1);
  });
});
