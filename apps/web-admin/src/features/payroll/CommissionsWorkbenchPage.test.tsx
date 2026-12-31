import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Grid } from 'antd';
import CommissionsWorkbenchPage from './CommissionsWorkbenchPage';
import { commissionsApi, triggerCommissionCsvDownload, type CommissionResultsListOut } from './commissionsApi';

vi.mock('./commissionsApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./commissionsApi')>();
  return {
    ...actual,
    commissionsApi: {
      overview: vi.fn(),
      batches: vi.fn(),
      results: vi.fn(),
      previewImport: vi.fn(),
      confirmImport: vi.fn(),
      updateRowRemarks: vi.fn(),
      acknowledgeLossAlert: vi.fn(),
      calculate: vi.fn(),
      pmLosses: vi.fn(),
      pmLossPersonOptions: vi.fn(),
      importPmLossOpening: vi.fn(),
      savePmLossEntry: vi.fn(),
      positiveManagerPool: vi.fn(),
      exportFinalCsv: vi.fn(),
      exportPositiveManagerPoolCsv: vi.fn(),
    },
    triggerCommissionCsvDownload: vi.fn(),
  };
});

function mockHappyResponses(canManage = true) {
  const batch = {
    id: 11,
    month: '2026-11',
    batch_version: 1,
    status: 'ACTIVE',
    source_filename: '2026年11月项目提成核算表.xlsx',
    source_sha256: 'abc123',
    row_count: 2,
    total_commission: '5200.00',
    loss_alert_count: 1,
    note: '',
    imported_by_name: '财务专员',
    created_at: '2026-11-28T08:00:00Z',
  };

  vi.mocked(commissionsApi.overview).mockResolvedValue({
    month: '2026-11',
    capabilities: { can_view: true, can_manage: canManage },
    active_batch: batch,
    batches: [batch],
    has_final_results: true,
    last_calculated_at: '2026-11-28T08:30:00Z',
    total_finance_commission: '5200.00',
    total_final_commission: '8200.00',
    guarantee_hit_count: 1,
    guarantee_no_project_count: 1,
    unsettled_loss_alert_count: 1,
    unacknowledged_loss_alert_count: 1,
    positive_manager_pool_count: 1,
  });

  const results: CommissionResultsListOut = {
    month: '2026-11',
    batch_id: 11,
    has_final_results: true,
    total: 3,
    items: [
      {
        id: 101,
        month: '2026-11',
        batch_id: 11,
        person_id: 1,
        employee_no: 'MCE00010001',
        person_name: '张经理',
        person_category: 'MANAGER',
        person_category_label: '经理（PM）',
        finance_commission: '4000.00',
        offer_monthly_guarantee: '3000.00',
        offer_guarantee_until: '2026-12-31',
        month_working_days: 22,
        guarantee_working_days: 22,
        prorated_guarantee: '3000.00',
        hit_source: 'FINANCE_COMMISSION',
        hit_source_label: '财务实得提成',
        final_commission: '4000.00',
        has_unsettled_loss_alert: true,
        unsettled_loss_balance: '1500.00',
        loss_alert_acknowledged: false,
        loss_alert_ack_note: '',
        import_row_id: 201,
        remarks: '双PM按6:4拆分',
        calculated_at: '2026-11-28T08:30:00Z',
      },
      {
        id: 102,
        month: '2026-11',
        batch_id: 11,
        person_id: 2,
        employee_no: 'MCE00010002',
        person_name: '李助理',
        person_category: 'ASSISTANT',
        person_category_label: '助理（PA）',
        finance_commission: '1200.00',
        offer_monthly_guarantee: null,
        offer_guarantee_until: null,
        month_working_days: 22,
        guarantee_working_days: null,
        prorated_guarantee: '0.00',
        hit_source: 'FINANCE_COMMISSION',
        hit_source_label: '财务实得提成',
        final_commission: '1200.00',
        has_unsettled_loss_alert: false,
        unsettled_loss_balance: '0.00',
        loss_alert_acknowledged: false,
        loss_alert_ack_note: '',
        import_row_id: 202,
        remarks: '',
        calculated_at: '2026-11-28T08:30:00Z',
      },
      {
        id: 103,
        month: '2026-11',
        batch_id: 11,
        person_id: 3,
        employee_no: 'MCE00010003',
        person_name: '王保底',
        person_category: 'MANAGER',
        person_category_label: '经理（PM）',
        finance_commission: '0.00',
        offer_monthly_guarantee: '3000.00',
        offer_guarantee_until: '2026-12-31',
        month_working_days: 22,
        guarantee_working_days: 22,
        prorated_guarantee: '3000.00',
        hit_source: 'GUARANTEE_NO_PROJECT',
        hit_source_label: '未带项目保底',
        final_commission: '3000.00',
        has_unsettled_loss_alert: false,
        unsettled_loss_balance: '0.00',
        loss_alert_acknowledged: false,
        loss_alert_ack_note: '',
        import_row_id: null,
        remarks: '',
        calculated_at: '2026-11-28T08:30:00Z',
      },
    ],
    import_rows: [],
  };
  vi.mocked(commissionsApi.results).mockResolvedValue(results);

  vi.mocked(commissionsApi.pmLosses).mockResolvedValue({
    month: '2026-11',
    total: 1,
    unsettled_count: 1,
    total_ending_balance: '1500.00',
    opening_batches: [],
    items: [
      {
        id: 301,
        person_id: 1,
        employee_no: 'MCE00010001',
        person_name: '张经理',
        month: '2026-11',
        opening_balance: '2000.00',
        new_loss_amount: '0.00',
        offset_amount: '500.00',
        ending_balance: '1500.00',
        basis_note: '11月财务提成表线下抵扣500元',
        source_type: 'MANUAL',
        source_type_label: '手工维护',
        opening_batch_id: null,
        version: 2,
        updated_by_name: '财务专员',
        updated_at: '2026-11-28T08:10:00Z',
      },
    ],
  });

  vi.mocked(commissionsApi.positiveManagerPool).mockResolvedValue({
    month: '2026-11',
    batch_id: 11,
    total: 1,
    total_finance_commission: '4000.00',
    items: [
      {
        rank: 1,
        person_id: 1,
        employee_no: 'MCE00010001',
        person_name: '张经理',
        finance_commission: '4000.00',
        final_commission: '4000.00',
        hit_source: 'FINANCE_COMMISSION',
        hit_source_label: '财务实得提成',
        has_unsettled_loss_alert: true,
        unsettled_loss_balance: '1500.00',
        remarks: '双PM按6:4拆分',
      },
    ],
  });
  return results;
}

describe('CommissionsWorkbenchPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders 3 tabs, KPI summary, and enforces read-only view when can_manage is false', async () => {
    mockHappyResponses(false);
    render(<CommissionsWorkbenchPage search="?month=2026-11" />);

    await waitFor(() => {
      expect(screen.getByText('张经理')).toBeInTheDocument();
    });
    expect(screen.getByText('李助理')).toBeInTheDocument();
    expect(screen.getByText('王保底')).toBeInTheDocument();
    expect(screen.getAllByText('¥4,000.00')).toHaveLength(2);
    expect(screen.getByText(/待抵扣 ¥1,500\.00/)).toBeInTheDocument();
    expect(screen.queryByText('导入财务提成表')).not.toBeInTheDocument();
    expect(screen.queryByText('执行保底就高核算')).not.toBeInTheDocument();
    expect(screen.getByText('导出最终项目提成表')).toBeInTheDocument();
  });

  it('keeps remarks beside actions on wide screens and marks generated guarantees read-only', async () => {
    mockHappyResponses();
    const screens = vi.spyOn(Grid, 'useBreakpoint').mockReturnValue({ md: true, lg: true, xxl: true });
    try {
      render(<CommissionsWorkbenchPage search="?month=2026-11" />);
      const guarantee = within(await screen.findByRole('row', { name: /王保底/ }));
      expect(guarantee.getAllByRole('cell').at(-1)).toHaveTextContent(/^—$/);
      expect(guarantee.queryByRole('button')).not.toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: '调整/备注说明' })).toHaveClass('ant-table-cell-fix-end');
      expect(screen.getByRole('columnheader', { name: '操作' })).toHaveClass('ant-table-cell-fix-end');
      expect(screen.getAllByText('备注')).toHaveLength(2);
      const note = screen.getByText('双PM按6:4拆分').parentElement!;
      expect(note).toHaveAttribute('tabindex', '0');
      fireEvent.focus(note);
      expect(await screen.findByRole('tooltip')).toHaveTextContent('双PM按6:4拆分');
    } finally {
      screens.mockRestore();
    }
  });

  it('pages results outside the scrolling table and resets to the first page after filtering', async () => {
    const results = mockHappyResponses(false);
    const items = Array.from({ length: 21 }, (_, i) => ({
      ...results.items[0], id: i + 1, person_id: i + 1, person_name: `合成人员${i + 1}`,
    }));
    vi.mocked(commissionsApi.results).mockResolvedValue({ ...results, total: items.length, items });
    render(<CommissionsWorkbenchPage search="?month=2026-11" />);
    const total = await screen.findByText('共 21 条核算结果');
    expect(total.closest('.erp-scroll-list-pager')).toBeInTheDocument();
    expect(screen.queryByText('合成人员21')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTitle('2'));
    expect(screen.getByText('合成人员21')).toBeInTheDocument();
    expect(screen.queryByText('合成人员1')).not.toBeInTheDocument();
    expect(commissionsApi.results).toHaveBeenCalledTimes(1);
    let finish!: (data: CommissionResultsListOut) => void;
    vi.mocked(commissionsApi.results).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    fireEvent.click(screen.getByRole('switch'));
    fireEvent.click(screen.getByTitle('2'));
    await act(async () => finish({ ...results, total: items.length, items }));
    expect(await screen.findByText('合成人员1')).toBeInTheDocument();
    expect(screen.queryByText('合成人员21')).not.toBeInTheDocument();
  });

  it('triggers higher-of calculation and CSV exports for authorized manager', async () => {
    mockHappyResponses(true);
    vi.mocked(commissionsApi.calculate).mockResolvedValue({
      month: '2026-11',
      batch_id: 11,
      month_working_days: 22,
      result_count: 3,
      guarantee_hit_count: 1,
      guarantee_no_project_count: 1,
      total_finance_commission: '5200.00',
      total_final_commission: '8200.00',
      positive_manager_pool_count: 1,
      audit_log_id: 501,
    });
    vi.mocked(commissionsApi.exportFinalCsv).mockResolvedValue({
      filename: 'PM保底就高后最终项目提成表_2026-11.csv',
      content_csv: '\ufeff员工编号,姓名\nMCE00010001,张经理\n',
      row_count: 3,
      export_sha256: 'hash1',
      audit_log_id: 502,
    });
    vi.mocked(commissionsApi.exportPositiveManagerPoolCsv).mockResolvedValue({
      filename: '有正提成经理合计样本池_2026-11.csv',
      content_csv: '\ufeff排名,员工编号,项目经理姓名\n1,MCE00010001,张经理\n',
      row_count: 1,
      export_sha256: 'hash2',
      audit_log_id: 503,
    });

    render(<CommissionsWorkbenchPage search="?month=2026-11" />);

    await waitFor(() => {
      expect(screen.getByText('执行保底就高核算')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('执行保底就高核算'));
    await waitFor(() => {
      expect(commissionsApi.calculate).toHaveBeenCalledWith('2026-11');
    });

    fireEvent.click(screen.getByText('导出最终项目提成表'));
    await waitFor(() => {
      expect(commissionsApi.exportFinalCsv).toHaveBeenCalledWith('2026-11');
      expect(triggerCommissionCsvDownload).toHaveBeenCalledWith(
        'PM保底就高后最终项目提成表_2026-11.csv',
        expect.stringContaining('张经理'),
      );
    });

    // Switch to PM historical loss tab
    fireEvent.click(screen.getByRole('tab', { name: /PM历史亏损台账/ }));
    await waitFor(() => {
      expect(screen.getByText('11月财务提成表线下抵扣500元')).toBeInTheDocument();
      expect(screen.getByText('新增/维护月度亏损')).toBeInTheDocument();
    });

    // Switch to positive manager pool tab and export
    fireEvent.click(screen.getByRole('tab', { name: /正提成经理名单/ }));
    await waitFor(() => {
      expect(screen.getByText('导出正提成经理名单')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('导出正提成经理名单'));
    await waitFor(() => {
      expect(commissionsApi.exportPositiveManagerPoolCsv).toHaveBeenCalledWith('2026-11');
    });
  });

  it('displays explicit error banner when initial load fails instead of swallowing errors', async () => {
    vi.mocked(commissionsApi.overview).mockRejectedValue(new Error('权限不足或服务不可用'));
    vi.mocked(commissionsApi.results).mockRejectedValue(new Error('权限不足或服务不可用'));
    vi.mocked(commissionsApi.pmLosses).mockRejectedValue(new Error('权限不足或服务不可用'));
    vi.mocked(commissionsApi.positiveManagerPool).mockRejectedValue(new Error('权限不足或服务不可用'));

    render(<CommissionsWorkbenchPage search="?month=2026-11" />);

    await waitFor(() => {
      expect(screen.getByText('操作或加载失败')).toBeInTheDocument();
      expect(screen.getByText('权限不足或服务不可用')).toBeInTheDocument();
    });
  });

  it('hides edit/ack actions on historical SUPERSEDED batch and removes internal phase jargon', async () => {
    const activeBatch = {
      id: 12,
      month: '2026-11',
      batch_version: 2,
      status: 'ACTIVE',
      source_filename: 'v2.xlsx',
      source_sha256: 'hash2',
      row_count: 1,
      total_commission: '4000.00',
      loss_alert_count: 0,
      note: '',
      imported_by_name: '财务专员',
      created_at: '2026-11-29T08:00:00Z',
    };
    const oldBatch = {
      id: 11,
      month: '2026-11',
      batch_version: 1,
      status: 'SUPERSEDED',
      source_filename: 'v1.xlsx',
      source_sha256: 'hash1',
      row_count: 1,
      total_commission: '3000.00',
      loss_alert_count: 1,
      note: '',
      imported_by_name: '财务专员',
      created_at: '2026-11-28T08:00:00Z',
    };
    vi.mocked(commissionsApi.overview).mockResolvedValue({
      month: '2026-11',
      capabilities: { can_view: true, can_manage: true },
      active_batch: activeBatch,
      batches: [activeBatch, oldBatch],
      has_final_results: false,
      last_calculated_at: null,
      total_finance_commission: '4000.00',
      total_final_commission: '4000.00',
      guarantee_hit_count: 0,
      guarantee_no_project_count: 0,
      unsettled_loss_alert_count: 0,
      unacknowledged_loss_alert_count: 0,
      positive_manager_pool_count: 1,
    });
    vi.mocked(commissionsApi.results).mockResolvedValue({
      month: '2026-11',
      batch_id: 12,
      has_final_results: false,
      total: 1,
      items: [],
      import_rows: [
        {
          id: 201,
          batch_id: 12,
          month: '2026-11',
          person_id: 1,
          employee_no: 'MCE00010001',
          person_name: '张经理',
          person_category: 'MANAGER',
          person_category_label: '经理',
          finance_commission: '4000.00',
          has_unsettled_loss_alert: true,
          unsettled_loss_snapshot: '500.00',
          loss_alert_acknowledged: false,
          loss_alert_ack_note: '',
          loss_alert_ack_by_name: '',
          loss_alert_ack_at: null,
          remarks: '初始备注',
          source_row_no: 2,
          updated_at: '2026-11-29T08:00:00Z',
        },
      ],
    });
    vi.mocked(commissionsApi.pmLosses).mockResolvedValue({
      month: '2026-11',
      total: 0,
      unsettled_count: 0,
      total_ending_balance: '0.00',
      opening_batches: [],
      items: [],
    });
    vi.mocked(commissionsApi.positiveManagerPool).mockResolvedValue({
      month: '2026-11',
      batch_id: 12,
      total: 1,
      total_finance_commission: '4000.00',
      items: [],
    });

    render(<CommissionsWorkbenchPage search="?month=2026-11" />);

    await waitFor(() => {
      expect(screen.getByText('张经理')).toBeInTheDocument();
    });
    // No internal phase jargon
    expect(screen.queryByText(/二期总监/)).not.toBeInTheDocument();
    // Active batch shows edit/ack buttons
    expect(screen.getByText('共 1 条导入明细').closest('.erp-scroll-list-pager')).toBeInTheDocument();
    expect(screen.getByText('备注')).toBeInTheDocument();
    expect(screen.getByText('确认复核')).toBeInTheDocument();

    // Switch to historical SUPERSEDED batch (V1) -> edit/ack buttons must be hidden
    const batchCombo = screen.getAllByRole('combobox')[0];
    fireEvent.mouseDown(batchCombo);
    const oldOption = await screen.findByText(/V1 \(已替代\)/);
    fireEvent.click(oldOption);
    await waitFor(() => {
      expect(commissionsApi.results).toHaveBeenCalledWith(
        expect.objectContaining({ batch_id: 11 }),
        expect.any(AbortSignal),
      );
      expect(screen.queryByText('备注')).not.toBeInTheDocument();
      expect(screen.queryByText('确认复核')).not.toBeInTheDocument();
    });
  });

  it('supports remote search, preserves selected remote option label, and falls back opening preview when cleared', async () => {
    mockHappyResponses(true);
    const defaultOptions = {
      month: '2026-11',
      items: [
        {
          person_id: 1,
          employee_no: 'MCE00010001',
          person_name: '张经理',
          employment_status: 'EMPLOYED',
          previous_ending_balance: '0.00',
          previous_month: null,
        },
      ],
    };
    const remoteOption = {
      month: '2026-11',
      items: [
        {
          person_id: 88,
          employee_no: 'MCE00088888',
          person_name: '孙远程经理',
          employment_status: 'EMPLOYED',
          previous_ending_balance: '1200.00',
          previous_month: '2026-10',
        },
      ],
    };
    vi.mocked(commissionsApi.pmLossPersonOptions).mockImplementation(async (_m, searchText) => {
      if (searchText === '孙远程') return remoteOption;
      return defaultOptions;
    });

    render(<CommissionsWorkbenchPage search="?month=2026-11" />);
    await waitFor(() => {
      expect(screen.getByText('张经理')).toBeInTheDocument();
    });

    // Switch to PM loss tab & edit existing entry (opening_balance 2000, offset 500 -> ending 1500)
    fireEvent.click(screen.getByRole('tab', { name: /PM历史亏损台账/ }));
    await waitFor(() => {
      expect(screen.getByText('编辑')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('编辑'));
    await waitFor(() => {
      expect(screen.getByText(/预计期末待抵扣结余：¥1,500\.00/)).toBeInTheDocument();
    });

    // Clear opening_balance -> should fall back to editingLoss.opening_balance (2000), NOT 0!
    const openingInput = screen.getByLabelText('期初待抵扣亏损（元）');
    fireEvent.change(openingInput, { target: { value: '' } });
    await waitFor(() => {
      expect(screen.getByText(/预计期末待抵扣结余：¥1,500\.00/)).toBeInTheDocument();
    });

    // Close edit modal & open create modal to verify remote search + option label preservation
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    fireEvent.click(screen.getByText('新增/维护月度亏损'));
    await waitFor(() => {
      expect(commissionsApi.pmLossPersonOptions).toHaveBeenCalledWith(
        '2026-11',
        '',
        expect.any(AbortSignal),
      );
    });

    // Search for remote person #88 (not in default top-200 list) and select them
    const personSelectInput = screen.getByLabelText('选择项目经理');
    fireEvent.change(personSelectInput, { target: { value: '孙远程' } });
    await waitFor(
      () => {
        expect(commissionsApi.pmLossPersonOptions).toHaveBeenCalledWith(
          '2026-11',
          '孙远程',
          expect.any(AbortSignal),
        );
      },
      { timeout: 1500 },
    );
    const remoteChoice = await screen.findByText(/MCE00088888 · 孙远程经理/);
    fireEvent.click(remoteChoice);

    // Wait >300ms for any post-select onSearch('') refresh back to defaultOptions; label must stay!
    await new Promise((resolve) => window.setTimeout(resolve, 350));
    const selectedDisplay = screen
      .getAllByTitle(/MCE00088888 · 孙远程经理/)
      .find((el) => el.classList.contains('ant-select-content-has-value'));
    expect(selectedDisplay).toBeDefined();
    expect(selectedDisplay?.textContent).toContain('孙远程经理');
    expect(selectedDisplay?.textContent?.trim()).not.toBe('88');
  });

  it('commission preview cannot authorize a replacement workbook', async () => {
    mockHappyResponses(true);
    render(<CommissionsWorkbenchPage search="?month=2026-11" />);
    fireEvent.click(await screen.findByText('导入财务提成表'));
    await screen.findByText('选择财务提成表文件');
    const check = vi.mocked(commissionsApi.previewImport);
    const send = vi.mocked(commissionsApi.confirmImport);
    type Preview = Awaited<ReturnType<typeof commissionsApi.previewImport>>;
    let finish!: (data: Preview) => void;
    check.mockImplementationOnce(
      () =>
        new Promise<Preview>(resolve => {
          finish = resolve;
        }),
    );
    send.mockImplementationOnce(() => new Promise(() => {}));
    const upload = async (name: string, amount: number) => {
      const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      const file = new File(['员工编号,姓名,人员类别,财务实得提成\nMCE001,合成经理,经理,' + amount], name, {
        type: 'text/csv',
      });
      fireEvent.change(input, { target: { files: [file] } });
      await screen.findByText(name);
    };
    await upload('提成A.csv', 100);
    fireEvent.click(screen.getByRole('button', { name: /第一步：上传预检/ }));
    await waitFor(() => expect(check).toHaveBeenCalledTimes(1));
    await upload('提成B.csv', 800);
    const preview: Preview = {
      can_confirm: true,
      total_rows: 1,
      valid_rows: 1,
      month: '2026-11',
      preview_rows: [],
      errors: [],
      error_count: 0,
      loss_alert_count: 0,
      sheet_name: '汇总',
      source_filename: '提成A.csv',
      source_sha256: 'a'.repeat(64),
      total_commission: '100.00',
    };
    await act(async () => {
      finish(preview);
    });
    const displayed = !!screen.queryByText(/预检通过（工作表：汇总）.*提成合计 ¥100.00/);
    fireEvent.click(screen.getByRole('button', { name: /第二步：确认入库/ }));
    expect(displayed).toBe(false);
    expect(check.mock.calls[0][1].name).toBe('提成A.csv');
    expect(send).not.toHaveBeenCalled();
    check.mockResolvedValueOnce({
      ...preview,
      source_filename: '提成B.csv',
      source_sha256: 'b'.repeat(64),
      total_commission: '800.00',
    });
    fireEvent.click(screen.getByRole('button', { name: /第一步：上传预检/ }));
    await screen.findByText(/预检通过（工作表：汇总）.*提成合计 ¥800.00/);
    fireEvent.click(screen.getByRole('button', { name: /第二步：确认入库/ }));
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][1]).toBe(check.mock.calls[1][1]);
  });
});
