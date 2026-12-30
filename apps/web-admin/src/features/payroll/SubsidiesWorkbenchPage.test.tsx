import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, render, screen, waitFor, fireEvent } from '@testing-library/react';
import SubsidiesWorkbenchPage from './SubsidiesWorkbenchPage';
import { subsidiesApi } from './subsidiesApi';

vi.mock('./subsidiesApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./subsidiesApi')>();
  return {
    ...actual,
    subsidiesApi: {
      overview: vi.fn(),
      policies: vi.fn(),
      updatePolicy: vi.fn(),
      specialList: vi.fn(),
      syncSpecial: vi.fn(),
      confirmSpecialMonthlyCheck: vi.fn(),
      exportSpecial: vi.fn(),
      referralsList: vi.fn(),
      syncReferralsMaster: vi.fn(),
      importReferrals: vi.fn(),
      exportReferrals: vi.fn(),
      eligibility: vi.fn(),
      exportInternship: vi.fn(),
      exportCommute: vi.fn(),
      scanAnomalies: vi.fn(),
      pushAnomalies: vi.fn(),
      resolveAnomaly: vi.fn(),
      retentionList: vi.fn(),
      retentionDetail: vi.fn(),
      importRetentionOpening: vi.fn(),
      syncRetentionMonth: vi.fn(),
      exportRetentionQualified: vi.fn(),
      trainingList: vi.fn(),
      exportTrainingReadonly: vi.fn(),
    },
    triggerSubsidyCsvDownload: vi.fn(),
  };
});

function mockHappyResponses() {
  vi.mocked(subsidiesApi.overview).mockResolvedValue({
    month: '2026-11',
    configured_approval_codes: ['21CE312F-EE90-4F32-9304-477E56D121E8'],
    special_active_count: 1,
    special_active_amount: '600.00',
    special_excluded_count: 1,
    special_unmatched_count: 0,
    referral_count: 1,
    referral_amount: '800.00',
    internship_active_count: 1,
    internship_monthly_standard: '200.00',
    internship_valid_until_month: '2026-12',
    commute_eligible_count: 1,
    commute_monthly_standard: '500.00',
    open_anomaly_count: 1,
    retention_accumulating_count: 1,
    retention_qualified_pending_count: 0,
    retention_active_for_month_count: 1,
    retention_threshold_days: '50',
    retention_monthly_standard: '500.00',
    training_payable_count: 1,
    training_payable_amount: '160.00',
    can_manage: true,
  });

  const polInternship = {
    policy_key: 'INTERNSHIP_SUBSIDY',
    policy_label: '见习补贴（AP）',
    monthly_amount: '200.00',
    threshold_days: null,
    valid_until_month: '2026-12',
    effective_from_month: null,
    note: '',
    version: 1,
    updated_by_name: '管理员',
    updated_at: '2026-11-01T00:00:00Z',
  };
  const polCommute = {
    policy_key: 'COMMUTE_SUBSIDY',
    policy_label: '线下小语种通勤补贴（AL）',
    monthly_amount: '500.00',
    threshold_days: null,
    valid_until_month: null,
    effective_from_month: null,
    note: '',
    version: 1,
    updated_by_name: '管理员',
    updated_at: '2026-11-01T00:00:00Z',
  };
  const polRetention = {
    policy_key: 'RETENTION_SUBSIDY',
    policy_label: '稳岗补贴',
    monthly_amount: '500.00',
    threshold_days: '50',
    valid_until_month: null,
    effective_from_month: null,
    note: '',
    version: 1,
    updated_by_name: '管理员',
    updated_at: '2026-11-01T00:00:00Z',
  };
  vi.mocked(subsidiesApi.policies).mockResolvedValue({
    items: [polInternship, polCommute, polRetention],
    changes: [],
  });

  vi.mocked(subsidiesApi.specialList).mockResolvedValue({
    month: '2026-11',
    configured_approval_codes: ['21CE312F-EE90-4F32-9304-477E56D121E8'],
    total_count: 2,
    active_count: 1,
    active_amount: '600.00',
    excluded_count: 1,
    unmatched_count: 0,
    items: [
      {
        id: 1,
        approval_code: '21CE312F-EE90-4F32-9304-477E56D121E8',
        instance_code: 'INST-1',
        serial_number: '202611100001',
        detail_index: 0,
        beneficiary_index: 0,
        feishu_status: 'APPROVED',
        feishu_status_label: '已通过',
        application_type: '其他组织共建或兼任补贴',
        subsidy_kind: 'RECURRING',
        subsidy_kind_label: '周期性（每月）',
        person_id: 101,
        employee_no: 'MCE0001',
        person_name: '张三',
        employment_status: 'EMPLOYED',
        employment_status_label: '在职',
        beneficiary_open_id: 'ou_1',
        amount: '600.00',
        first_payout_month: '2026-11',
        last_payout_month: '2026-12',
        reason: '组织共建补贴',
        remark: '',
        attachments: [],
        status: 'ACTIVE',
        status_label: '发放中',
        status_note: '周期性补贴发放中',
        month_eligible_to_receive: true,
        month_check_note: '',
        month_checked_by: null,
        approved_at: '2026-11-10T02:00:00Z',
        synced_at: '2026-11-10T03:00:00Z',
      },
    ],
  });

  vi.mocked(subsidiesApi.referralsList).mockResolvedValue({
    month: '2026-11',
    total_count: 1,
    total_amount: '800.00',
    items: [
      {
        id: 10,
        source_kind: 'EXCEL_IMPORT',
        source_kind_label: '招聘底表导入',
        import_batch_id: 1,
        person_id: 101,
        employee_no: 'MCE0001',
        person_name: '内推达人',
        employment_status: 'EMPLOYED',
        employment_status_label: '在职',
        payout_month: '2026-11',
        amount: '800.00',
        source_key: '新员工甲',
        note: '',
        created_by_name: '管理员',
        created_at: '2026-11-11T00:00:00Z',
      },
    ],
    batches: [],
  });

  vi.mocked(subsidiesApi.eligibility).mockResolvedValue({
    month: '2026-11',
    internship_policy: polInternship,
    commute_policy: polCommute,
    internship_items: [
      {
        person_id: 201,
        employee_no: 'MCE0002',
        person_name: '见习员工',
        department_name: '标注交付部',
        position_name: '标注实习生（线下）',
        work_location_name: '渝-金山中心',
        employment_type: 'INTERN',
        employment_type_label: '实习生',
        employment_status: 'EMPLOYED',
        employment_status_label: '在职',
        source_basis: '雇主责任险：见习人员',
        monthly_standard: '200.00',
        eligible: true,
        status_label: '当月有效',
        note: '见习人员不买雇主责任险',
      },
    ],
    internship_eligible_count: 1,
    internship_excluded_count: 0,
    commute_items: [
      {
        person_id: 202,
        employee_no: 'MCE0003',
        person_name: '日语小语种',
        department_name: '标注交付部',
        position_name: '小语种实习生（线下）',
        work_location_name: '渝-金山中心',
        employment_type: 'INTERN',
        employment_type_label: '实习生',
        employment_status: 'EMPLOYED',
        employment_status_label: '在职',
        source_basis: '岗位=小语种实习生（线下）且工作地点为线下（日薪制实习生）',
        monthly_standard: '500.00',
        eligible: true,
        status_label: '具备通勤补贴资格',
        note: '仅维护资格与月标准额，不做按出勤折算',
      },
    ],
    commute_eligible_count: 1,
    anomalies: [
      {
        id: 301,
        month: '2026-11',
        anomaly_kind: 'COMMUTE_LOCATION_CONFLICT',
        anomaly_kind_label: '小语种线下岗位与工作地点矛盾',
        person_id: 203,
        employee_no: 'MCE0004',
        person_name: '地点矛盾员',
        position_name: '小语种实习生（线下）',
        work_location_name: '线上',
        summary: '岗位为「小语种实习生（线下）」但工作地点为「线上」',
        details: {},
        is_resolved: false,
        resolved_note: '',
        resolved_at: null,
        created_at: '2026-11-11T00:00:00Z',
      },
    ],
    open_anomaly_count: 1,
    recent_pushes: [],
  });

  vi.mocked(subsidiesApi.retentionList).mockResolvedValue({
    month: '2026-11',
    policy: polRetention,
    sealed_attendance_available: true,
    accumulating_count: 0,
    qualified_pending_count: 0,
    active_for_month_count: 1,
    cancelled_or_reset_count: 0,
    items: [
      {
        tenure_id: 401,
        person_id: 205,
        employee_no: 'MCE0005',
        person_name: '稳岗达标实习生',
        department_name: '标注交付部',
        position_name: 'AI标注实习生（线上）',
        work_location_name: '线上',
        employment_type: 'INTERN',
        employment_status: 'EMPLOYED',
        employment_status_label: '在职',
        tenure_seq: 1,
        is_current: true,
        status: 'ACTIVE_IN_PROFILE',
        status_label: '档案生效中',
        month_status_label: '档案生效中（当月享稳岗）',
        payout_eligible_for_month: true,
        opening_days: '35',
        opening_cutoff_month: '2026-09',
        cumulative_days: '53',
        threshold_days: '50',
        monthly_standard: '500.00',
        qualified_month: '2026-10',
        effective_month: '2026-11',
        synced_to_profile_at: '2026-11-08T00:00:00Z',
        terminated_month: null,
        termination_reason: '',
        profile_retention_active: true,
        profile_retention_effective_month: '2026-11',
      },
    ],
    opening_batches: [],
  });

  vi.mocked(subsidiesApi.retentionDetail).mockResolvedValue({
    person_id: 205,
    employee_no: 'MCE0005',
    person_name: '稳岗达标实习生',
    department_name: '标注交付部',
    position_name: 'AI标注实习生（线上）',
    work_location_name: '线上',
    employment_type: 'INTERN',
    employment_status: 'EMPLOYED',
    employment_status_label: '在职',
    profile_retention_active: true,
    profile_retention_amount: '500.00',
    profile_retention_effective_month: '2026-11',
    profile_retention_cancelled_month: null,
    tenures: [
      {
        tenure_id: 401,
        tenure_seq: 1,
        is_current: true,
        status: 'ACTIVE_IN_PROFILE',
        status_label: '档案生效中',
        opening_days: '35',
        opening_cutoff_month: '2026-09',
        cumulative_days: '53',
        threshold_days: '50',
        monthly_standard: '500.00',
        qualified_month: '2026-10',
        effective_month: '2026-11',
        synced_to_profile_at: '2026-11-08T00:00:00Z',
        terminated_month: null,
        termination_reason: '',
        logs: [
          {
            id: 1,
            month: '2026-09',
            source_kind: 'OPENING_IMPORT',
            source_kind_label: '期初历史累计导入',
            salary_line: '',
            salary_line_label: '—',
            monthly_days: '35',
            cumulative_before: '0',
            cumulative_after: '35',
            triggered_qualified: false,
            note: '期初累计',
          },
          {
            id: 2,
            month: '2026-10',
            source_kind: 'SEALED_FUSION',
            source_kind_label: '闭环三已封口融合底表',
            salary_line: 'PROJECT',
            salary_line_label: '项目线',
            monthly_days: '18',
            cumulative_before: '35',
            cumulative_after: '53',
            triggered_qualified: true,
            note: '10月封口出勤',
          },
        ],
      },
    ],
  });

  vi.mocked(subsidiesApi.trainingList).mockResolvedValue({
    month: '2026-11',
    total_count: 1,
    total_amount: '160.00',
    readonly_notice: '本视图仅只读展示上游候选人培训补贴应发记录，不修改原记录，不回写锁账状态。',
    items: [
      {
        payable_id: 501,
        candidate_id: 9001,
        candidate_name: '培训退出候选人',
        employee_no: 'MCE0009',
        project_name: '测试项目',
        department_name: '标注交付部',
        basis: 'confirmed_exit',
        basis_label: '超72小时放弃（人事确认160元）',
        days: '2',
        amount: '160.00',
        downstream_locked_at: null,
        revision_count: 1,
        updated_at: '2026-11-10T00:00:00Z',
      },
    ],
  });
}

describe('SubsidiesWorkbenchPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState({}, '', '/payroll/subsidies?month=2026-11');
  });

  it('renders all 5 tabs, eligibility conflict alert, and retention drill-down drawer', async () => {
    mockHappyResponses();
    render(<SubsidiesWorkbenchPage />);

    await waitFor(() => {
      expect(screen.getByText('张三')).toBeInTheDocument();
    });
    expect(screen.getByText('同步飞书专项补贴审批')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: '补贴金额（元）' })).toBeInTheDocument();
    expect(screen.getByText('内推奖励（独立）')).toBeInTheDocument();

    // 切换到内推奖励
    fireEvent.click(screen.getByRole('tab', { name: /内推奖励/ }));
    await waitFor(() => {
      expect(screen.getByText('内推达人')).toBeInTheDocument();
    });

    // 切换到见习与小语种通勤资格
    fireEvent.click(screen.getByRole('tab', { name: /见习与小语种通勤资格/ }));
    await waitFor(() => {
      expect(screen.getByText('见习员工')).toBeInTheDocument();
      expect(screen.getByText('日语小语种')).toBeInTheDocument();
      expect(screen.getByText('地点矛盾员')).toBeInTheDocument();
    });

    // 切换到稳岗满 50 天达标并打开单人明细抽屉
    fireEvent.click(screen.getByRole('tab', { name: /稳岗满 50 天达标/ }));
    await waitFor(() => {
      expect(screen.getByText('稳岗达标实习生')).toBeInTheDocument();
    });
    expect(screen.getByText(/月度考勤已锁定/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /累加 2026-11 已锁定出勤并自动入档/ })).toBeInTheDocument();
    expect(screen.queryByText('按月下钻')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('查看月度明细'));
    await waitFor(() => {
      expect(screen.getByText('第 1 段任职')).toBeInTheDocument();
      expect(screen.getByText('闭环三已封口融合底表')).toBeInTheDocument();
    });

    // 切换到培训补贴明细
    fireEvent.click(screen.getByRole('tab', { name: /培训补贴明细/ }));
    await waitFor(() => {
      expect(screen.getByText('培训退出候选人')).toBeInTheDocument();
    });
  });

  it('refreshes only current tab on explicit search and follows URL search deep-link changes', async () => {
    mockHappyResponses();
    const { rerender } = render(<SubsidiesWorkbenchPage search="?month=2026-11&tab=special" />);

    await waitFor(() => {
      expect(screen.getByText('张三')).toBeInTheDocument();
    });
    const initialOverviewCalls = vi.mocked(subsidiesApi.overview).mock.calls.length;
    const initialSpecialCalls = vi.mocked(subsidiesApi.specialList).mock.calls.length;

    // 仅输入文字不应触发任何请求
    const searchInput = screen.getByPlaceholderText('搜单号 / 姓名 / 工号 / 申请类型');
    fireEvent.change(searchInput, { target: { value: '张三' } });
    expect(vi.mocked(subsidiesApi.overview).mock.calls.length).toBe(initialOverviewCalls);
    expect(vi.mocked(subsidiesApi.specialList).mock.calls.length).toBe(initialSpecialCalls);

    // 按回车提交搜索：仅刷新专项补贴列表，不重打总览接口
    fireEvent.keyDown(searchInput, { key: 'Enter', code: 'Enter' });
    await waitFor(() => {
      expect(vi.mocked(subsidiesApi.specialList).mock.calls.length).toBe(initialSpecialCalls + 1);
    });
    expect(vi.mocked(subsidiesApi.overview).mock.calls.length).toBe(initialOverviewCalls);

    // 模拟通知中心深链跳转 ?month=2026-10&tab=eligibility
    rerender(<SubsidiesWorkbenchPage search="?month=2026-10&tab=eligibility" />);
    await waitFor(() => {
      expect(screen.getByText('巡检并自动消警')).toBeInTheDocument();
      expect(screen.getByText('导出见习名单')).toBeInTheDocument();
      expect(screen.getByText('导出通勤资格名单')).toBeInTheDocument();
    });
  });

  it('surfaces explicit error alert when loading fails instead of swallowing errors', async () => {
    vi.mocked(subsidiesApi.overview).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.policies).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.specialList).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.referralsList).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.eligibility).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.retentionList).mockRejectedValue(new Error('模拟后端服务不可用'));
    vi.mocked(subsidiesApi.trainingList).mockRejectedValue(new Error('模拟后端服务不可用'));

    render(<SubsidiesWorkbenchPage />);

    await waitFor(() => {
      expect(screen.getByText('数据加载失败')).toBeInTheDocument();
      expect(screen.getByText('模拟后端服务不可用')).toBeInTheDocument();
    });
  });

  it('slow November search must not change the December payout switch', async () => {
    mockHappyResponses();
    const api = vi.mocked(subsidiesApi.specialList);
    const { rerender } = render(<SubsidiesWorkbenchPage search="?month=2026-11&tab=special" />);
    await screen.findByText('张三');
    const first = await api.mock.results[0].value;
    const special = screen.getByPlaceholderText('搜单号 / 姓名 / 工号 / 申请类型');
    let finish!: (value: typeof first) => void;
    api.mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finish = resolve;
        }),
    );
    fireEvent.change(special, { target: { value: '张三' } });
    fireEvent.keyDown(special, { key: 'Enter', code: 'Enter' });
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(expect.objectContaining({ month: '2026-11', keyword: '张三' })),
    );
    api.mockResolvedValueOnce({
      ...first,
      month: '2026-12',
      items: [{ ...first.items[0], month_eligible_to_receive: false }],
    });
    rerender(<SubsidiesWorkbenchPage search="?month=2026-12&tab=special" />);
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(expect.objectContaining({ month: '2026-12', keyword: '张三' })),
    );
    await screen.findAllByText('2026-12 领取确认');
    await waitFor(() => expect(screen.getAllByRole('switch')[0]).toHaveAttribute('aria-checked', 'false'));
    await act(async () => {
      finish(first);
    });
    expect(screen.getAllByText('2026-12 领取确认')[0]).toBeInTheDocument();
    expect(screen.getAllByRole('switch')[0]).toHaveAttribute('aria-checked', 'false');
  });

  it('disables special subsidy export button when list is empty (#28)', async () => {
    mockHappyResponses();
    vi.mocked(subsidiesApi.specialList).mockResolvedValue({
      month: '2026-11',
      total_count: 0,
      active_count: 0,
      active_amount: '0.00',
      excluded_count: 0,
      unmatched_count: 0,
      configured_approval_codes: [],
      items: [],
    });
    render(<SubsidiesWorkbenchPage search="?month=2026-11&tab=special" />);
    const exportBtn = await screen.findByRole('button', { name: /导出专项补贴底表/ });
    await waitFor(() => expect(exportBtn).toBeDisabled());
  });

  it('R51-UI-01: uses xl={8} xxl={4} breakpoints on the 6 overview cards to prevent narrow 1280px wrapping', async () => {
    mockHappyResponses();
    render(<SubsidiesWorkbenchPage search="?month=2026-11&tab=special" />);
    const titles = [
      '专项补贴有效',
      '内推奖励（独立）',
      '见习补贴有效',
      '小语种通勤资格',
      '稳岗当月生效',
      '培训补贴',
    ];
    for (const title of titles) {
      const el = await screen.findByText(title);
      const col = el.closest('.ant-col');
      expect(col).not.toBeNull();
      expect(col?.className).toContain('ant-col-xl-8');
      expect(col?.className).toContain('ant-col-xxl-4');
      expect(col?.className).not.toContain('ant-col-xl-4');
    }
  });
});
