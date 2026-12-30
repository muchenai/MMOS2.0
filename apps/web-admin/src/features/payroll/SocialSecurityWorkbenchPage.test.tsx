import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
  const taskList: Awaited<ReturnType<typeof socialSecurityApi.tasks>> = {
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
  };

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
    vi.mocked(socialSecurityApi.tasks).mockResolvedValue(taskList);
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
          source_type: 'RECONCILIATION',
          source_type_label: '对账识别',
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

    expect(await screen.findByText('社保五险管理')).toBeInTheDocument();
    expect(await screen.findByText('张早入')).toBeInTheDocument();
    expect(screen.getByText('¥5,000.00')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /新建五险档案/ })).toBeInTheDocument();

    fireEvent.click(screen.getByText(/两轮增减员与回执/));
    expect(await screen.findByText(/2026-11-26/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /标记已提交/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /回执办结/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByText(/实缴导入与对账台账/));
    expect(await screen.findByText(/1,695\.00/)).toBeInTheDocument();
  });

  it('hides mutating actions across all 3 tabs when can_manage is false and gates sensitive export', async () => {
    vi.mocked(socialSecurityApi.overview).mockResolvedValue({
      ...baseOverview,
      capabilities: { can_view: true, can_manage: false, can_export_sensitive: false },
    });
    render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=profiles" />);

    expect(await screen.findByText('只读模式')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /新建五险档案/ })).not.toBeInTheDocument();

    // Tab 2: 隐藏同步/合并/回执办结/明文导出
    fireEvent.click(screen.getByText(/两轮增减员与回执/));
    expect(await screen.findByText(/2026-11-26/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /同步本月待办/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /下半月合并至次月/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /回执办结/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /明文证件/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /脱敏/ })).toBeInTheDocument();

    // Tab 3: 隐藏上传导入与重跑对账
    fireEvent.click(screen.getByText(/实缴导入与对账台账/));
    expect(await screen.findByText(/1,695\.00/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /校验并预览/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /重跑智能对账/ })).not.toBeInTheDocument();
  });

  it('syncs month & tab on notification deep-link search change and requires confirmation for plaintext export', async () => {
    vi.mocked(socialSecurityApi.overview).mockResolvedValue({
      ...baseOverview,
      capabilities: { can_view: true, can_manage: true, can_export_sensitive: true },
    });
    vi.mocked(socialSecurityApi.exportTasksCsv).mockResolvedValue({
      filename: 'social-security-declaration-2026-10.csv',
      content_csv: '\ufeffa,b',
      row_count: 1,
      export_sha256: 'abc',
      audit_log_id: 99,
    });

    const { rerender } = render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=profiles" />);
    expect(await screen.findByText('张早入')).toBeInTheDocument();

    // P1-9: 通知深链在同一页面路由内切换 month 与 tab
    rerender(<SocialSecurityWorkbenchPage search="?month=2026-10&tab=tasks" />);
    await waitFor(() =>
      expect(socialSecurityApi.tasks).toHaveBeenCalledWith(
        expect.objectContaining({ month: '2026-10' }),
        expect.any(AbortSignal),
      ),
    );

    // 点击明文导出弹出带用途说明的确认弹窗
    fireEvent.click(await screen.findByRole('button', { name: /导出申报 CSV（明文证件）/ }));
    expect(await screen.findByText('敏感数据导出提示')).toBeInTheDocument();
    const reasonInput = screen.getByPlaceholderText(/社保网报系统增减员批量导入/);
    fireEvent.change(reasonInput, { target: { value: '10月社保网报' } });
    fireEvent.click(screen.getByRole('button', { name: /确认导出明文/ }));

    await waitFor(() =>
      expect(socialSecurityApi.exportTasksCsv).toHaveBeenCalledWith(
        expect.objectContaining({
          month: '2026-10',
          include_plaintext_id: true,
          reason: '10月社保网报',
        }),
      ),
    );
  });

  const preview = {
    payroll_entity_id: 1,
    payroll_entity_name: '重庆沐晨人工智能科技有限公司',
    default_month: '2026-11',
    file_count: 1,
    total_detail_rows: 1,
    new_detail_rows: 1,
    skipped_duplicate_rows: 0,
    backpay_row_count: 0,
    tax_receipt_count: 0,
    error_count: 0,
    can_confirm: true,
    personal_total: '400.00',
    company_total: '0.00',
    tax_receipt_total: '0.00',
    files: [
      {
        filename: '2026-11——养老（个人）.xlsx',
        template_type: 'CD_7',
        template_label: '成都7列单险种明细',
        detected_month: '2026-11',
        detected_insurance_type: 'PENSION',
        detected_payer_side: 'PERSONAL',
        needs_label_confirmation: false,
        row_count: 1,
        valid_count: 1,
        duplicate_count: 0,
        backpay_count: 0,
        tax_receipt_count: 0,
        error_count: 0,
        personal_total: '400.00',
        company_total: '0.00',
        tax_receipt_total: '0.00',
        warnings: [],
      },
    ],
    errors: [],
  };

  it('marks previewDirty and disables confirm when Chengdu file override changes until re-previewed', async () => {
    vi.mocked(socialSecurityApi.previewPaymentsImport).mockResolvedValue(preview);

    const { container } = render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=payments" />);
    expect(await screen.findByText(/1,695\.00/)).toBeInTheDocument();

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const dummyFile = new File(['dummy'], '2026-11——养老（个人）.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    fireEvent.change(fileInput, { target: { files: [dummyFile] } });
    // 等待 AntD Upload.Dragger 内部 microtask 完成 fileList 更新
    expect(await screen.findByText('2026-11——养老（个人）.xlsx')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /校验并预览/ }));
    expect(await screen.findByText('成都7列单险种明细')).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: /确认导入并智能对账/ });
    expect(confirmBtn).not.toBeDisabled();

    // 修改成都文件月份覆盖 -> 必须置 previewDirty 禁用确认按钮并提示重检
    const overrideMonthInput = screen.getByPlaceholderText('YYYY-MM');
    fireEvent.change(overrideMonthInput, { target: { value: '2026-10' } });

    expect(
      await screen.findByText(/成都文件标签已修改，请重新点击「校验并预览」后再确认导入/),
    ).toBeInTheDocument();
    expect(confirmBtn).toBeDisabled();

    // 重新校验并预览后恢复可确认
    fireEvent.click(screen.getByRole('button', { name: /校验并预览/ }));
    await waitFor(() => expect(confirmBtn).not.toBeDisabled());
  });

  it('PersonBenefitsPanel displays error alert on failure instead of false no-profile message', async () => {
    vi.mocked(socialSecurityApi.personSummary).mockRejectedValue(new Error('五险服务暂不可用'));

    render(
      <PersonBenefitsPanel personId={101} canViewPayrollProfile={false} canViewSocialSecurity={true} />,
    );

    expect(await screen.findByText('加载社保（五险）档案失败')).toBeInTheDocument();
    expect(screen.getByText('五险服务暂不可用')).toBeInTheDocument();
    expect(screen.queryByText(/尚未建立五险参保档案/)).not.toBeInTheDocument();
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

  it('social files added while previewing must be checked before posting', async () => {
    const answer = preview;
    const staged = vi.mocked(socialSecurityApi.previewPaymentsImport);
    const send = vi.mocked(socialSecurityApi.confirmPaymentsImport);
    type Preview = Awaited<ReturnType<typeof socialSecurityApi.previewPaymentsImport>>;
    let finish!: (preview: Preview) => void;
    staged.mockImplementationOnce(
      () =>
        new Promise<Preview>(resolve => {
          finish = resolve;
        }),
    );
    send.mockImplementationOnce(() => new Promise(() => {}));
    const { container } = render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=payments" />);
    await screen.findByText(/1,695\.00/);
    const addFile = async (name: string) => {
      const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;
      fireEvent.change(input, {
        target: {
          files: [
            new File(['synthetic'], name, {
              type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            }),
          ],
        },
      });
      await screen.findByText(name);
    };
    await addFile(answer.files[0].filename);
    fireEvent.click(screen.getByRole('button', { name: /校验并预览/ }));
    await waitFor(() => expect(staged).toHaveBeenCalledTimes(1));
    await addFile('新增文件B.xlsx');
    await act(async () => {
      finish(answer);
    });
    const submit = screen.getByRole('button', { name: /确认导入并智能对账/ });
    fireEvent.click(submit);
    expect(submit).toBeDisabled();
    const checked = staged.mock.calls[0][2].map(f => f.name);
    expect(checked).toEqual([answer.files[0].filename]);
    expect(send).not.toHaveBeenCalled();
    staged.mockResolvedValueOnce({
      ...answer,
      file_count: 2,
      files: [...answer.files, { ...answer.files[0], filename: '新增文件B.xlsx' }],
    });
    fireEvent.click(screen.getByRole('button', { name: /校验并预览/ }));
    await waitFor(() => expect(submit).toBeEnabled());
    fireEvent.click(submit);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][2].map(f => f.name)).toEqual([answer.files[0].filename, '新增文件B.xlsx']);
  });

  it('failed task navigation must not leave the prior months task actionable', async () => {
    const { rerender } = render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=tasks" />);
    await screen.findByRole('button', { name: /标记已提交/ });
    expect(socialSecurityApi.tasks).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('button', { name: /回执办结/ })).not.toBeInTheDocument();
    vi.mocked(socialSecurityApi.tasks).mockRejectedValueOnce(new Error('模拟十二月待办读取失败'));
    vi.mocked(socialSecurityApi.overview).mockResolvedValueOnce({ ...baseOverview, month: '2026-12' });
    vi.mocked(socialSecurityApi.submitTask).mockImplementationOnce(() => new Promise(() => {}));
    rerender(<SocialSecurityWorkbenchPage search="?month=2026-12&tab=tasks" />);
    await screen.findByText(/模拟十二月待办读取失败/);
    expect(socialSecurityApi.tasks).toHaveBeenLastCalledWith(
      expect.objectContaining({ month: '2026-12' }),
      expect.any(AbortSignal),
    );
    expect(screen.getByLabelText('归属月份')).toHaveValue('2026-12');
    const action = screen.queryByRole('button', { name: /标记已提交/ });
    expect(action).not.toBeInTheDocument();
    expect(socialSecurityApi.submitTask).not.toHaveBeenCalled();
  });
  it('shows receipt actions for submitted tasks only', async () => {
    vi.mocked(socialSecurityApi.tasks).mockResolvedValueOnce({
      ...taskList,
      items: [{ ...taskList.items[0], status: 'SUBMITTED', status_label: '已提交' }],
    });
    render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=tasks" />);
    expect(await screen.findByRole('button', { name: /回执办结/ })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /标记已提交/ })).not.toBeInTheDocument();
  });

  it('uses @mmos/ui DatePicker with mmos-calendar-popup and YYYY-MM format for month selector (MOB-03)', async () => {
    render(<SocialSecurityWorkbenchPage search="?month=2026-11&tab=profiles" />);
    const monthInput = await screen.findByLabelText('归属月份');
    expect(monthInput).toHaveValue('2026-11');
    expect(monthInput.closest('.mmos-date-picker')).not.toBeNull();
    fireEvent.mouseDown(monthInput);
    fireEvent.click(monthInput);
    await waitFor(() => {
      expect(document.querySelector('.mmos-calendar-popup')).not.toBeNull();
    });
  });
});
