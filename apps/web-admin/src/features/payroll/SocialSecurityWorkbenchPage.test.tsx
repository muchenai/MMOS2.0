import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import SocialSecurityWorkbenchPage from './SocialSecurityWorkbenchPage';
import { PersonBenefitsPanel } from '../hr/PersonBenefitsPanel';
import { socialSecurityApi } from './socialSecurityApi';

vi.mock('./socialSecurityApi', () => ({
  socialSecurityApi: {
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
  },
  triggerSocialCsvDownload: vi.fn(),
}));

const baseOverview = {
  month: '2026-11',
  entity_id: null,
  capabilities: { can_view: true, can_manage: true, can_export_sensitive: false },
  entities: [
    { id: 1, code: 'MC_CQ', name: '重庆沐晨人工智能科技有限公司', region_note: '重庆/成都', is_enabled: true },
  ],
  total_profiles: 2,
  insured_count: 1,
  pending_add_count: 1,
  pending_remove_count: 0,
  deferred_count: 0,
  stopped_count: 0,
  exception_count: 0,
  first_half_pending_count: 1,
  second_half_pending_count: 0,
  remove_pending_count: 0,
  completed_task_count: 0,
  failed_task_count: 0,
  stop_reminder_working_day: '2026-11-26',
  stop_reminder_due_count: 1,
  calendar_ready: true,
  calendar_error: '',
  summary_person_count: 1,
  personal_total: '530.00',
  company_total: '1165.00',
  backpay_row_count: 1,
  tax_receipt_count: 1,
  tax_receipt_total: '1695.00',
  detail_total: '1695.00',
  tax_receipt_diff: '0.00',
  open_alert_count: 1,
  overdue_company_expense_count: 1,
  overdue_company_expense_total: '1200.00',
};

describe('SocialSecurityWorkbenchPage & PersonBenefitsPanel social linkage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(socialSecurityApi.overview).mockResolvedValue(baseOverview);
    vi.mocked(socialSecurityApi.profiles).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 11,
          person_id: 101,
          employee_no: 'MCE40001',
          person_name: '张早入',
          employment_type: 'FULL_TIME',
          employment_status: 'EMPLOYED',
          hire_date: '2026-11-10',
          last_working_date: null,
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          city: '重庆',
          agency: '两江社保局',
          start_month: '2026-11',
          stop_month: null,
          contribution_base: '5000.00',
          status: 'INSURED',
          status_label: '在保',
          manual_enrolled: false,
          defer_or_proxy_note: '',
          id_number_masked: '500103********1235',
          version: 1,
          updated_by_name: '经办人',
          updated_at: '2026-11-10T10:00:00+08:00',
          base_histories: [],
        },
      ],
    });
    vi.mocked(socialSecurityApi.tasks).mockResolvedValue({
      month: '2026-11',
      total: 1,
      first_half_count: 1,
      second_half_count: 0,
      remove_count: 0,
      items: [
        {
          id: 21,
          person_id: 101,
          profile_id: 11,
          employee_no: 'MCE40001',
          person_name: '张早入',
          employment_status: 'EMPLOYED',
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          city: '重庆',
          month: '2026-11',
          task_type: 'ADD',
          task_type_label: '增员',
          batch_round: 'FIRST_HALF',
          batch_round_label: '上半月批次（当月15~20日）',
          status: 'PENDING',
          status_label: '待办理',
          trigger_source: 'ONBOARDING',
          trigger_source_label: '入职触发',
          trigger_date: '2026-11-10',
          effective_month: '2026-11',
          merged_into_month: null,
          id_number_masked: '500103********1235',
          contribution_base: '5000.00',
          receipt_file_id: null,
          receipt_file_name: '',
          receipt_download_url: '',
          receipt_uploaded_at: null,
          failure_reason: '',
          note: '',
          version: 1,
          handled_by_name: '',
          handled_at: null,
          updated_at: '2026-11-10T10:00:00+08:00',
        },
      ],
    });
    vi.mocked(socialSecurityApi.stopReminders).mockResolvedValue({
      month: '2026-11',
      third_last_working_day: '2026-11-26',
      month_working_days: 21,
      is_due_or_past: true,
      pending_count: 1,
      items: [
        {
          person_id: 103,
          employee_no: 'MCE40003',
          person_name: '王当月离',
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          profile_status: 'PENDING_REMOVE',
          profile_status_label: '待减员',
          last_working_date: '2026-11-18',
          has_remove_task: true,
          remove_task_status: 'PENDING',
          remove_task_status_label: '待办理',
        },
      ],
    });
    vi.mocked(socialSecurityApi.paymentsLedger).mockResolvedValue({
      fee_month: '2026-11',
      entity_id: null,
      summary_count: 1,
      personal_pension_total: '400.00',
      personal_medical_total: '105.00',
      personal_unemployment_total: '25.00',
      personal_total: '530.00',
      company_total: '1165.00',
      detail_grand_total: '1695.00',
      tax_receipt_count: 1,
      tax_receipt_total: '1695.00',
      tax_receipt_diff: '0.00',
      open_alert_count: 1,
      alert_counts_by_kind: {
        INSURED_MISSING_PAYMENT: 1,
        STOPPED_OR_UNENROLLED_OVERPAID: 0,
        NAME_MISMATCH: 0,
        IDENTITY_OR_DUPLICATE: 0,
        AMOUNT_FLUCTUATION: 0,
      },
      overdue_expense_count: 1,
      overdue_expense_total: '1200.00',
      summaries: [
        {
          id: 31,
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          fee_month: '2026-11',
          person_id: 101,
          employee_no: 'MCE40001',
          person_name: '张早入',
          id_number_masked: '500103********1235',
          personal_pension: '400.00',
          personal_medical: '105.00',
          personal_unemployment: '25.00',
          personal_total: '530.00',
          company_total: '1165.00',
          has_backpay: false,
          is_company_borne_overdue: false,
          reconciliation_status: 'MATCHED',
          reconciliation_status_label: '核对正常',
          detail_row_count: 6,
          updated_at: '2026-11-25T10:00:00+08:00',
        },
      ],
      tax_receipts: [],
      alerts: [
        {
          id: 41,
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          fee_month: '2026-11',
          alert_kind: 'INSURED_MISSING_PAYMENT',
          alert_kind_label: '在保漏缴',
          person_id: 102,
          employee_no: 'MCE40002',
          person_name: '李晚入',
          id_number_masked: '510104********2344',
          summary: '在保员工「李晚入」在 2026-11 未查到实缴明细',
          detail_json: {},
          is_resolved: false,
          resolve_note: '',
          resolved_by_name: '',
          resolved_at: null,
          updated_at: '2026-11-25T10:00:00+08:00',
        },
      ],
      overdue_expenses: [
        {
          id: 51,
          payroll_entity_id: 1,
          payroll_entity_name: '重庆沐晨人工智能科技有限公司',
          fee_month: '2026-11',
          person_id: 104,
          employee_no: 'MCE40004',
          person_name: '赵前月离',
          resignation_last_working_date: '2026-10-20',
          personal_amount: '400.00',
          company_amount: '800.00',
          total_amount: '1200.00',
          reason_note: '依法由公司承担逾期费用，严禁向离职员工追缴',
          updated_at: '2026-11-25T10:00:00+08:00',
        },
      ],
      batches: [],
    });
  });

  it('renders 3 tabs, displays profiles/tasks/payments ledger and hides mutating controls in readonly mode', async () => {
    render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=profiles" />);

    expect(await screen.findByText('社保（五险）独立台账')).toBeInTheDocument();
    expect(await screen.findByText('张早入')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /新建五险档案/ })).toBeInTheDocument();

    fireEvent.click(screen.getByText(/两轮增减员与回执/));
    expect(await screen.findByText(/2026-11-26/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /回执办结/ })).toBeInTheDocument();

    fireEvent.click(screen.getByText(/实缴导入与对账台账/));
    expect(await screen.findByText(/1695.00/)).toBeInTheDocument();
  });

  it('hides mutating actions when can_manage is false', async () => {
    vi.mocked(socialSecurityApi.overview).mockResolvedValue({
      ...baseOverview,
      capabilities: { can_view: true, can_manage: false, can_export_sensitive: false },
    });
    render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=profiles" />);

    expect(await screen.findByText('只读模式')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /新建五险档案/ })).not.toBeInTheDocument();
  });

  it('PersonBenefitsPanel fetches and renders five-insurance card ONLY when canViewSocialSecurity is true', async () => {
    vi.mocked(socialSecurityApi.personSummary).mockResolvedValue({
      person_id: 101,
      has_profile: true,
      profile: {
        id: 11,
        person_id: 101,
        employee_no: 'MCE40001',
        person_name: '张早入',
        employment_type: 'FULL_TIME',
        employment_status: 'EMPLOYED',
        hire_date: '2026-11-10',
        last_working_date: null,
        payroll_entity_id: 1,
        payroll_entity_name: '重庆沐晨人工智能科技有限公司',
        city: '重庆',
        agency: '两江社保局',
        start_month: '2026-11',
        stop_month: null,
        contribution_base: '5000.00',
        status: 'INSURED',
        status_label: '在保',
        manual_enrolled: false,
        defer_or_proxy_note: '',
        id_number_masked: '500103********1235',
        version: 1,
        updated_by_name: '经办人',
        updated_at: '2026-11-10T10:00:00+08:00',
        base_histories: [],
      },
      recent_summaries: [],
    });

    const { rerender } = render(
      <PersonBenefitsPanel personId={101} canViewPayrollProfile={false} canViewSocialSecurity={false} />,
    );
    expect(socialSecurityApi.personSummary).not.toHaveBeenCalled();
    expect(screen.queryByText('社保（五险）')).not.toBeInTheDocument();

    rerender(
      <PersonBenefitsPanel personId={101} canViewPayrollProfile={false} canViewSocialSecurity={true} />,
    );
    await waitFor(() => expect(socialSecurityApi.personSummary).toHaveBeenCalledWith(101, expect.any(AbortSignal)));
    expect(await screen.findByText('社保（五险）')).toBeInTheDocument();
    expect(screen.getByText('¥5000.00')).toBeInTheDocument();
  });
});
