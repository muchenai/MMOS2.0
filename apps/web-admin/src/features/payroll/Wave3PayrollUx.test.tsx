import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import dayjs from "dayjs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PayrollProfileDetailDrawer } from "./PayrollProfileDetailDrawer";
import { SENSITIVE_AUDIT_ACTION_LABELS } from "./presentation";
import SocialSecurityWorkbenchPage from "./SocialSecurityWorkbenchPage";

const payrollApiMock = vi.hoisted(() => ({
  profileDetail: vi.fn(),
  sensitiveAuditLogs: vi.fn(),
  createProfileVersion: vi.fn(),
  updateRetentionSubsidy: vi.fn(),
  revealSensitive: vi.fn(),
}));

const socialSecurityApiMock = vi.hoisted(() => ({
  overview: vi.fn(),
  profiles: vi.fn(),
  personOptions: vi.fn(),
  saveProfile: vi.fn(),
  personSummary: vi.fn(),
  tasks: vi.fn(),
  syncTasks: vi.fn(),
  mergeNextMonth: vi.fn(),
  submitTask: vi.fn(),
  completeTask: vi.fn(),
  failTask: vi.fn(),
  exportTasksCsv: vi.fn(),
  stopReminders: vi.fn(),
  pushStopReminders: vi.fn(),
  previewPaymentsImport: vi.fn(),
  confirmPaymentsImport: vi.fn(),
  paymentsLedger: vi.fn(),
  reconcile: vi.fn(),
  resolveAlert: vi.fn(),
  pushAlerts: vi.fn(),
  exportLedgerCsv: vi.fn(),
  exportOverdueCsv: vi.fn(),
}));

vi.mock("./api", () => ({ payrollApi: payrollApiMock }));
vi.mock("./socialSecurityApi", () => ({
  socialSecurityApi: socialSecurityApiMock,
  triggerSocialCsvDownload: vi.fn(),
}));

describe("Wave 3 Payroll P2 Cleanup", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("maps all Phase 1 & Phase 2 sensitive audit actions to Chinese labels", () => {
    const requiredActions = [
      "payroll_retention.month_synced",
      "payroll_retention.qualified_exported",
      "payroll_attendance_cycle.sealed",
      "payroll_attendance_cycle.resigned_imported",
      "payroll_social.profile_saved",
      "payroll_social.payments_imported",
      "payroll_commission.batch_imported",
      "payroll_commission.pm_loss_entry_saved",
      "salary_close.snapshot_materialized",
      "funding.estimate_generated",
      "coverage.roster_exported",
    ];
    for (const action of requiredActions) {
      expect(SENSITIVE_AUDIT_ACTION_LABELS[action]).toBeTruthy();
      expect(SENSITIVE_AUDIT_ACTION_LABELS[action]).not.toMatch(/^[a-z0-9_.]+$/);
    }
  });

  it("PayrollProfileDetailDrawer supports editing retention subsidy directly", async () => {
    const today = dayjs();
    const current = {
      id: 1,
      version_no: 1,
      status: "EFFECTIVE",
      effective_from: today.startOf("month").format("YYYY-MM-DD"),
      effective_to: null,
      payroll_entity_id: 1,
      payroll_entity_name: "沐晨测试主体",
      salary_line: "PROJECT",
      tax_type: "WAGES_SALARIES",
      p_amount: "5000.00",
      p_unit: "MONTHLY",
      a_amount: "0.00",
      a_unit: "MONTHLY",
      m_amount: "0.00",
      m_unit: "MONTHLY",
    };
    const detail = {
      ...current,
      as_of: today.format("YYYY-MM-DD"),
      as_of_version: current,
      versions: [current],
      conflict_dates: [],
      line_segments: [],
      cost_grade: { source_mode: "AUTO_STANDARD" },
      bank_cards: [],
      person_name: "稳岗测试员",
      person_id: 201,
      employee_no: "MCE201",
      version: 3,
      can_manage: true,
      payroll_entity_enabled: true,
      retention_subsidy_enabled: false,
      retention_subsidy_amount: "0.00",
    };
    payrollApiMock.profileDetail.mockResolvedValue(detail);
    payrollApiMock.sensitiveAuditLogs.mockResolvedValue({ items: [] });
    payrollApiMock.updateRetentionSubsidy.mockResolvedValue({
      ...detail,
      retention_subsidy_enabled: true,
      retention_subsidy_amount: "200.00",
      version: 4,
    });

    const onChanged = vi.fn();
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <PayrollProfileDetailDrawer
          personId={201}
          entities={[{ id: 1, name: "沐晨测试主体", code: "MC", is_enabled: true, region_note: "", taxpayer_id: "x" }]}
          onClose={vi.fn()}
          onChanged={onChanged}
        />
      </ConfigProvider>,
    );

    const editBtn = await screen.findByRole("button", { name: "编辑" });
    fireEvent.click(editBtn);

    const modalTitle = await screen.findByText("维护稳岗补贴");
    const dialog = within(modalTitle.closest('[role="dialog"]')!);
    fireEvent.change(dialog.getByPlaceholderText("请填写本次调整原因或依据"), {
      target: { value: "满50天启用稳岗" },
    });
    fireEvent.click(dialog.getByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(payrollApiMock.updateRetentionSubsidy).toHaveBeenCalledWith(
        201,
        expect.objectContaining({
          expected_version: 3,
          note: "满50天启用稳岗",
        }),
      ),
    );
    expect(onChanged).toHaveBeenCalled();
  });

  it("SocialSecurityWorkbenchPage initializes search from ?search= and supports single-person controlled ID reveal", async () => {
    socialSecurityApiMock.overview.mockResolvedValue({
      month: "2026-11",
      entity_id: null,
      capabilities: { can_view: true, can_manage: true, can_export_sensitive: true },
      entities: [{ id: 1, code: "MC_CQ", name: "重庆沐晨", region_note: "重庆", is_enabled: true }],
      total_profiles: 1,
      insured_count: 1,
      pending_add_count: 0,
      pending_remove_count: 0,
      deferred_count: 0,
      stopped_count: 0,
      exception_count: 0,
      first_half_pending_count: 0,
      second_half_pending_count: 0,
      remove_pending_count: 0,
      completed_task_count: 0,
      failed_task_count: 0,
      stop_reminder_working_day: "2026-11-26",
      stop_reminder_due_count: 0,
      calendar_ready: true,
      calendar_error: "",
      summary_person_count: 0,
      personal_total: "0.00",
      company_total: "0.00",
      combined_total: "0.00",
      open_alert_count: 0,
      overdue_pending_count: 0,
    });
    socialSecurityApiMock.profiles.mockResolvedValue({
      items: [
        {
          id: 11,
          person_id: 301,
          person_name: "张三",
          employee_no: "MCE301",
          employment_status: "EMPLOYED",
          department_name: "标注部",
          payroll_entity_id: 1,
          payroll_entity_name: "重庆沐晨",
          city: "重庆",
          agency: "渝北社保",
          start_month: "2026-01",
          stop_month: null,
          contribution_base: "4500.00",
          status: "INSURED",
          id_number_masked: "5001**********1234",
          has_id_number: true,
          note: "",
          version: 1,
          updated_at: "2026-11-01T10:00:00Z",
        },
      ],
      total: 1,
      offset: 0,
      limit: 20,
    });
    payrollApiMock.revealSensitive.mockResolvedValue({
      person_id: 301,
      bank_name: null,
      bank_card_plain: null,
      id_number_plain: "500101199501011234",
      audit_log_id: 88,
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <SocialSecurityWorkbenchPage search="?search=%E5%BC%A0%E4%B8%89" />
      </ConfigProvider>,
    );

    await waitFor(() =>
      expect(socialSecurityApiMock.profiles).toHaveBeenCalledWith(
        expect.objectContaining({ search: "张三" }),
        expect.anything(),
      ),
    );

    const revealBtn = await screen.findByRole("button", { name: "查看完整号" });
    fireEvent.click(revealBtn);

    const dialogTitle = await screen.findByText(/受控查看完整身份证号 · 张三/);
    const dialog = within(dialogTitle.closest('[role="dialog"]')!);
    fireEvent.change(dialog.getByPlaceholderText(/请输入查看完整身份证号的业务原因/), {
      target: { value: "核对增员证件号" },
    });
    fireEvent.click(dialog.getByRole("button", { name: "确认查看明文" }));

    expect(await dialog.findByText("500101199501011234")).toBeInTheDocument();
    expect(payrollApiMock.revealSensitive).toHaveBeenCalledWith(
      301,
      {
        fields: ["id_number"],
        reason: "核对增员证件号",
      },
      expect.any(AbortSignal),
    );
    const passedSignal = payrollApiMock.revealSensitive.mock.calls[0]?.[2] as AbortSignal;
    expect(passedSignal.aborted).toBe(false);

    // Closing aborts signal and clears revealed plaintext immediately
    fireEvent.click(dialog.getByRole("button", { name: "隐藏并关闭" }));
    expect(passedSignal.aborted).toBe(true);
    await waitFor(() => expect(screen.queryByText("500101199501011234")).not.toBeInTheDocument());
  });
});
