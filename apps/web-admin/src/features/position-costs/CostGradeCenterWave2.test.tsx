import { Suspense, useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { AppRoutes } from '../../app/AppRoutes';
import { buildNavigation } from '../../app/navigation';
import { legacyCapabilities } from '../../test/fixtures';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { catalogPermission } from '../../test/permissionCatalogFixtures';
import type { Capabilities, Schema } from '../projects/api';
import { RolePermissionPicker } from '../permissions/RolePermissionPicker';
import { PermissionEditor } from '../permissions/PermissionEditor';
import { RoleWorkspace } from '../permissions/RoleWorkspace';
import { PermissionLocator } from '../permissions/PermissionLocatorPanel';
import { MenuPagesContext } from '../permissions/permissionLocator';
import type { State } from '../permissions/api';
import type { CatalogPermission } from '../permissions/permissionCatalog';
import PositionCostsPage from './PositionCostsPage';
import { CostGradeReevaluationModal } from './CostGradeReevaluationModal';
import { CostGradeRecalculationsTab } from './CostGradeRecalculationsTab';
import { SpecialistMNonzeroTab } from './SpecialistMNonzeroTab';
import { CostGradeMappingsTab } from './CostGradeMappingsTab';
import { CostGradeTimelineTable } from '../hr/CostGradeTimelineDrawer';
import {
  formatLabelWithStatus,
  MONTHLY_LABEL_STATUS_LABELS,
  REEVAL_CHANGE_CATEGORY_META,
  validateGradeBandsContinuity,
} from './costGradeCenterApi';

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PUT: put } }));

const baseCaps: Capabilities = {
  ...legacyCapabilities,
  permissions_mode: 'GRANULAR',
  finance_access: false,
  operations: {},
  position_costs: {},
};

const highRiskPerm: CatalogPermission = catalogPermission({
  code: 'payroll.publish_cost_grade_reevaluation',
  name: '发布成本等级改版并批量重评',
  description: '高风险全员成本级别重评发布',
  module: 'payroll',
  object: 'cost_grade_center',
  action: 'publish',
  kind: 'operation',
  kind_label: '操作',
  integration_status: 'integrated',
  supported_scopes: ['all'],
  deprecated: false,
  high_risk: true,
  page_key: 'position_costs',
});

const normalPerm: CatalogPermission = catalogPermission({
  ...highRiskPerm,
  code: 'payroll.view_cost_grade_standards',
  name: '查看成本等级标准',
  description: '查看16项成本等级标准',
  high_risk: false,
});

const permState: State = {
  catalog: [highRiskPerm, normalPerm],
  menu_pages: [],
  roles: [
    {
      id: 1,
      name: '薪酬治理角色',
      description: '含高风险发布权限',
      is_active: true,
      permission_codes: [highRiskPerm.code, normalPerm.code],
      version: 1,
    },
  ],
  bindings: [],
  exceptions: [],
  departments: [],
  positions: [],
  people: [],
  events: [],
} as unknown as State;

const sampleStandards = {
  month: '2027-01',
  can_edit_rates: false,
  can_edit_standards: true,
  can_publish_reevaluation: true,
  can_retry_recalculation: false,
  items: [
    {
      label: 'L0', display_name: '初级·入门', is_grade_band: true,
      salary_lower: 3500, salary_upper: 5000, median_value: '4600.00', median_unit: 'MONTHLY',
      daily_rate: '363.47', hourly_rate: '45.43375', positioning: '入门',
      persona: '第一行画像\n第二行画像详情', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '1:1', rate_version: '1:1',
    },
    {
      label: 'L1', display_name: '初级', is_grade_band: true,
      salary_lower: 5001, salary_upper: 6000, median_value: '5550.00', median_unit: 'MONTHLY',
      daily_rate: '407.15', hourly_rate: '50.89375', positioning: '独立工单',
      persona: 'L1画像', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '2:1', rate_version: '2:1',
    },
    {
      label: 'L2', display_name: '中级', is_grade_band: true,
      salary_lower: 6001, salary_upper: 7200, median_value: '6650.00', median_unit: 'MONTHLY',
      daily_rate: '457.73', hourly_rate: '57.21625', positioning: '复杂工单',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '3:1', rate_version: '3:1',
    },
    {
      label: 'L3', display_name: '中高级', is_grade_band: true,
      salary_lower: 7201, salary_upper: 8600, median_value: '7950.00', median_unit: 'MONTHLY',
      daily_rate: '517.50', hourly_rate: '64.6875', positioning: '稳定产出',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '4:1', rate_version: '4:1',
    },
    {
      label: 'L4', display_name: '高级', is_grade_band: true,
      salary_lower: 8601, salary_upper: 10200, median_value: '9450.00', median_unit: 'MONTHLY',
      daily_rate: '586.46', hourly_rate: '73.3075', positioning: '交付质量',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '5:1', rate_version: '5:1',
    },
    {
      label: 'L5', display_name: '资深', is_grade_band: true,
      salary_lower: 10201, salary_upper: 12000, median_value: '11150.00', median_unit: 'MONTHLY',
      daily_rate: '664.62', hourly_rate: '83.0775', positioning: '局部标准',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '6:1', rate_version: '6:1',
    },
    {
      label: 'L6', display_name: '专家', is_grade_band: true,
      salary_lower: 12001, salary_upper: 16200, median_value: '14150.00', median_unit: 'MONTHLY',
      daily_rate: '802.56', hourly_rate: '100.32', positioning: '平台能力',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '7:1', rate_version: '7:1',
    },
    {
      label: 'L7', display_name: '高级专家', is_grade_band: true,
      salary_lower: 16201, salary_upper: 22500, median_value: '19400.00', median_unit: 'MONTHLY',
      daily_rate: '1043.93', hourly_rate: '130.49125', positioning: '架构设计',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '8:1', rate_version: '8:1',
    },
    {
      label: 'L8', display_name: '首席', is_grade_band: true,
      salary_lower: 22501, salary_upper: 32000, median_value: '27300.00', median_unit: 'MONTHLY',
      daily_rate: '1407.15', hourly_rate: '175.89375', positioning: '技术决策',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '9:1', rate_version: '9:1',
    },
    {
      label: 'PM', display_name: '经理', is_grade_band: false,
      salary_lower: null, salary_upper: null, median_value: '7500.00', median_unit: 'MONTHLY',
      daily_rate: '531.27', hourly_rate: '66.40875', positioning: '',
      persona: '', standard_effective_month: '2026-12',
      rate_effective_month: '2026-12', standard_version: '10:1', rate_version: '10:1',
    },
  ],
};

const sampleMappings = {
  month: '2027-01',
  can_edit: false,
  scope_effective_month: '2026-12',
  scope_version: 1,
  delivery_departments: [{ organization_id: 10, organization_name: 'AI数据交付中心', include_descendants: true }],
  default_delivery_departments: [{ organization_id: 10, organization_name: 'AI数据交付中心', include_descendants: true }],
  expanded_department_ids: [10, 11],
  mappings: [
    {
      id: 1, position_id: 101, position_name: '项目经理', position_code: 'PM-01',
      department_id: 10, department_name: 'AI数据交付中心', path_type: 'FIXED_MANAGEMENT',
      target_label: 'PM', location_mode: 'ANY', is_active: true, effective_month: '2026-12', version: 1,
    },
    {
      id: 2, position_id: 102, position_name: 'AI训练与评测专员(线上实习生)', position_code: 'INT-01',
      department_id: 10, department_name: 'AI数据交付中心', path_type: 'DELIVERY_INTERN',
      target_label: '线上实习生', location_mode: 'ONLINE', is_active: true, effective_month: '2026-12', version: 1,
    },
  ],
};

const samplePreviewBatch = {
  id: 501,
  target_month: '2027-01',
  mode: 'CUTOVER_CALIBRATION',
  status: 'PREVIEW',
  overwrite_manual: false,
  preview_digest: 'digest-xyz-123',
  total_evaluated: 120,
  upgraded_count: 5,
  downgraded_count: 2,
  added_count: 3,
  cancelled_count: 8,
  special_preserved_count: 1,
  pending_salary_count: 2,
  unchanged_count: 99,
  reason: '',
  previewed_at: '2027-01-01T01:00:00Z',
  previewed_by_name: '财务管理员',
  published_at: null,
  published_by_name: null,
  recalculation_ids: [],
  recalculation_statuses: [],
  items_total: 1,
  page: 1,
  limit: 20,
  items: [
    {
      id: 9001,
      person_id: 42,
      employee_no: 'MCE042',
      person_name: '王专员',
      department_name: 'AI数据交付中心',
      position_name: 'AI训练与评测专员',
      salary_basis: '7800.00',
      before_label: 'L2',
      before_status: 'AUTO_STANDARD',
      after_label: 'L3',
      after_status: 'AUTO_STANDARD',
      change_category: 'UPGRADED',
      special_plan_preserved: false,
      has_manual_override: false,
      specialist_m_nonzero: true,
      location_conflict: false,
      note: '按新区间升级',
    },
  ],
};

describe('Cost Grade Center Wave 2 — IAM High-Risk Badges, Decoupling, F01/F02/F03/F07/F09', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    window.sessionStorage.clear();
  });

  it('renders red 高风险 badge across all 4 IAM permission UI components', async () => {
    // 1. RolePermissionPicker
    const pickerView = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <MenuPagesContext.Provider value={[]}>
          <RolePermissionPicker permissions={[highRiskPerm, normalPerm]} selectedCodes={[]} onChange={vi.fn()} />
        </MenuPagesContext.Provider>
      </ConfigProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: '添加权限' }));
    expect(await screen.findByText('高风险')).toBeInTheDocument();
    pickerView.unmount();

    // 2. PermissionEditor (role selected permissions)
    const editorView = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <MenuPagesContext.Provider value={[]}>
          <PermissionEditor
            data={permState}
            initial={{
              kind: 'role',
              id: 1,
              name: '薪酬治理角色',
              description: '',
              permission_codes: [highRiskPerm.code, normalPerm.code],
              reason: '',
              is_active: true,
              include_descendants: false,
              effect: 'allow',
              target_type: 'person',
              scopes: [],
              sync_existing_bindings: false,
              sync_scopes: [],
            }}
            onClose={vi.fn()}
            onSaved={vi.fn()}
            onDenied={vi.fn()}
          />
        </MenuPagesContext.Provider>
      </ConfigProvider>,
    );
    expect(await screen.findByText('高风险')).toBeInTheDocument();
    editorView.unmount();

    // 3. RoleWorkspace (role detail table)
    const workspaceView = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <MenuPagesContext.Provider value={[]}>
            <RoleWorkspace
              data={permState}
              canManage={false}
              onCreate={vi.fn()}
              onEditRole={vi.fn()}
              onToggle={vi.fn()}
              onEditBinding={vi.fn()}
              onDeleteBinding={vi.fn()}
              onEvent={vi.fn()}
              onHistory={vi.fn()}
            />
          </MenuPagesContext.Provider>
        </ConfigProvider>
      </AppProviders>,
    );
    fireEvent.click(await screen.findByText('薪酬治理角色'));
    expect(await screen.findByText('高风险')).toBeInTheDocument();
    workspaceView.unmount();

    // 4. PermissionLocator (table + detail drawer)
    const locatorView = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <MenuPagesContext.Provider value={[]}>
          <PermissionLocator data={permState} canManage={false} />
        </MenuPagesContext.Provider>
      </ConfigProvider>,
    );
    expect(await screen.findByText('高风险')).toBeInTheDocument();
    fireEvent.click(screen.getByText(highRiskPerm.name));
    await waitFor(() => expect(screen.getAllByText('高风险').length).toBeGreaterThanOrEqual(2));
    locatorView.unmount();
  });

  it('decouples menu and /position-costs route for HR-Comp, PMO read-only, and unauthorized users', async () => {
    // HR-Comp without finance_access
    const hrCompCaps: Capabilities = {
      ...baseCaps,
      finance_access: false,
      operations: {
        'payroll.view_cost_grade_standards': true,
        'payroll.manage_cost_grade_standards': true,
        'payroll.publish_cost_grade_reevaluation': true,
        'payroll.view_salary_profiles': true,
      },
    };
    const hrNav = buildNavigation({ capabilities: hrCompCaps, canReadAudit: false });
    expect(JSON.stringify(hrNav)).toContain('/position-costs');
    expect(JSON.stringify(hrNav)).not.toContain('/workbench/cash');

    // PMO with only payroll.view_cost_grade_mappings and finance_access=false
    const pmoCaps: Capabilities = {
      ...baseCaps,
      finance_access: false,
      operations: { 'payroll.view_cost_grade_mappings': true },
    };
    const pmoNav = buildNavigation({ capabilities: pmoCaps, canReadAudit: false });
    expect(JSON.stringify(pmoNav)).toContain('/position-costs');

    get.mockResolvedValue({ data: sampleMappings, response: new Response() });
    const pmoView = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage capabilities={pmoCaps} />
        </ConfigProvider>
      </AppProviders>,
    );
    expect(await screen.findByText('AI数据交付中心（含下级部门）')).toBeVisible();
    expect(screen.getByText('只读查看')).toBeVisible();
    expect(screen.queryByRole('button', { name: '编辑映射配置' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '成本级别' })).not.toBeInTheDocument();
    // PMO must NEVER fire /standards request
    expect(get.mock.calls.every(([url]) => url === '/api/v1/payroll/cost-grade-center/mappings')).toBe(true);
    pmoView.unmount();

    // Unauthorized user gets immediate Forbidden without any API calls
    get.mockReset();
    const deniedNav = buildNavigation({ capabilities: baseCaps, canReadAudit: false });
    expect(JSON.stringify(deniedNav)).not.toContain('/position-costs');
    render(
      <AppProviders>
        <Suspense>
          <AppRoutes
            path="/position-costs"
            capabilities={baseCaps}
            capabilitiesFailed={false}
            canReadAudit={false}
            user={{ id: 9 } as Schema['SessionUser']}
            navigate={vi.fn()}
          />
        </Suspense>
      </AppProviders>,
    );
    expect(get).not.toHaveBeenCalled();
  });

  it('validates L0-L8 continuity live and blocks non-contiguous bands with PRD error text', () => {
    const validBands = sampleStandards.items
      .filter(i => i.is_grade_band)
      .map(i => ({ label: i.label, salary_lower: i.salary_lower, salary_upper: i.salary_upper }));
    expect(validateGradeBandsContinuity(validBands).size).toBe(0);

    const brokenBands = validBands.map(b => (b.label === 'L1' ? { ...b, salary_lower: 5005 } : b));
    const errors = validateGradeBandsContinuity(brokenBands);
    expect(errors.get('L1')).toBe('L1 薪资下限必须等于 L0 薪资上限 + 1，请修正后重试');
  });

  it('opens multi-line persona drawer without truncation and directly saves metadata-only standard edits', async () => {
    get.mockResolvedValue({ data: sampleStandards, response: new Response() });
    put.mockResolvedValue({ data: sampleStandards, response: new Response() });

    const hrCompCaps: Capabilities = {
      ...baseCaps,
      operations: {
        'payroll.view_cost_grade_standards': true,
        'payroll.manage_cost_grade_standards': true,
        'payroll.publish_cost_grade_reevaluation': true,
      },
    };
    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage capabilities={hrCompCaps} />
        </ConfigProvider>
      </AppProviders>,
    );

    const l0Row = await screen.findByRole('row', { name: /L0\s/ });
    // Non-Finance HR-Comp sees NO '改价' button, only '查看画像' & '编辑标准'
    expect(within(l0Row).queryByRole('button', { name: '改价' })).not.toBeInTheDocument();
    fireEvent.click(within(l0Row).getByRole('button', { name: '查看画像' }));
    expect(await screen.findByText(/第一行画像[\s\S]*第二行画像详情/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: /关\s*闭/ })[0]);

    fireEvent.click(within(l0Row).getByRole('button', { name: '编辑标准' }));
    expect(await screen.findByText('维护成本等级区间与标准 · 2027-01')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '保存标准与画像' }));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(
        '/api/v1/payroll/cost-grade-center/standards/{label}',
        expect.objectContaining({
          params: { path: { label: 'L0' } },
          body: expect.objectContaining({ month: '2027-01', expected_version: '1:1' }),
        }),
      ),
    );
  });

  it('hides salary_basis column in F03 preview when lacking payroll.view_salary_profiles and handles 409 drift with re-preview', async () => {
    post
      .mockResolvedValueOnce({ data: samplePreviewBatch, response: new Response() })
      .mockResolvedValueOnce({
        error: { detail: '规则或人员基线已发生变化，请点击重新试算后再发布' },
        response: new Response(null, { status: 409 }),
      })
      .mockResolvedValueOnce({
        data: { ...samplePreviewBatch, id: 502, preview_digest: 'digest-fresh-999' },
        response: new Response(),
      });

    const view = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeReevaluationModal
          open
          targetMonth="2027-01"
          mode="CUTOVER_CALIBRATION"
          canViewSalary={false}
          canPublish
          onClose={vi.fn()}
        />
      </ConfigProvider>,
    );

    expect(await screen.findByText('总评估人数')).toBeVisible();
    expect(screen.getByText(/缺薪资待补标签|缺少有效薪资档案/)).toBeVisible();
    // Salary column MUST be hidden when canViewSalary=false
    expect(screen.queryByRole('columnheader', { name: /定级薪资基数/ })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('本次改版原因'), {
      target: { value: '2027年1月新成本等级上线存量校准' },
    });
    fireEvent.click(screen.getByRole('checkbox', { name: /确认发布生效并触发全员批量重评/ }));
    fireEvent.click(screen.getByRole('button', { name: '确认发布并批量重评' }));

    // 409 drift prompt + one-click re-preview
    expect(await screen.findByText(/规则或人员基线已发生变化/)).toBeVisible();
    const retryPreviewBtns = screen.getAllByRole('button', { name: '重新试算' });
    fireEvent.click(retryPreviewBtns[0]);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
    view.unmount();

    // When canViewSalary=true, salary column IS visible
    post.mockResolvedValueOnce({ data: samplePreviewBatch, response: new Response() });
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeReevaluationModal
          open
          targetMonth="2027-01"
          mode="CUTOVER_CALIBRATION"
          canViewSalary
          canPublish
          onClose={vi.fn()}
        />
      </ConfigProvider>,
    );
    expect(await screen.findByRole('columnheader', { name: /定级薪资基数/ })).toBeInTheDocument();
  });

  it('gates F09 recalculation retry button to Finance only and renders F07 specialist M!=0 review with jump action', async () => {
    const failedRecalc = {
      can_retry: true,
      total: 1,
      page: 1,
      limit: 10,
      items: [
        {
          change_id: 'chg-1',
          status: 'FAILED',
          error_code: 'project_recalculation_failed',
          generation: 1,
          affected_project_ids: [10],
          failed_project_ids: [10],
          saved_report_count: 1,
          unsubmitted_week_count: 0,
          created_at: '2027-01-05T02:00:00Z',
          updated_at: '2027-01-05T02:05:00Z',
          targets: [],
        },
      ],
    };
    get.mockImplementation(async (url: string) => ({
      data: url.includes('/recalculations') ? failedRecalc : { total: 0, page: 1, limit: 10, items: [] },
      response: new Response(),
    }));
    post.mockResolvedValue({ data: { change_id: 'chg-1', status: 'PENDING', error_code: '', generation: 2 }, response: new Response() });

    const finView = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeRecalculationsTab canViewSalary />
      </ConfigProvider>,
    );
    const retryBtn = await screen.findByRole('button', { name: /重\s*试/ });
    fireEvent.click(retryBtn);
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/payroll/cost-grade-center/recalculations/{change_id}/retry',
        { params: { path: { change_id: 'chg-1' } } },
      ),
    );
    finView.unmount();

    // HR-Comp (can_retry=false) sees NO retry button
    get.mockImplementation(async (url: string) => ({
      data: url.includes('/recalculations') ? { ...failedRecalc, can_retry: false } : { total: 0, page: 1, limit: 10, items: [] },
      response: new Response(),
    }));
    const hrView = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeRecalculationsTab canViewSalary />
      </ConfigProvider>,
    );
    expect(await screen.findByText('部分失败待重试')).toBeVisible();
    expect(screen.queryByRole('button', { name: /重\s*试/ })).not.toBeInTheDocument();
    hrView.unmount();

    // F07 Specialist M!=0 review
    const navigate = vi.fn();
    get.mockResolvedValue({
      data: {
        month: '2027-01',
        total: 1,
        page: 1,
        limit: 20,
        items: [
          {
            person_id: 42,
            employee_no: 'MCE042',
            person_name: '李专员',
            department_name: 'AI数据交付中心',
            position_name: 'AI训练与评测专员',
            current_label: 'L3',
            effective_month: '2027-01',
            p_amount: '6000.00',
            p_unit: 'MONTHLY',
            a_amount: '1000.00',
            a_unit: 'MONTHLY',
            m_amount: '500.00',
            m_unit: 'MONTHLY',
            salary_basis: '7500.00',
            version_no: 2,
            version_effective_from: '2027-01-01',
          },
        ],
      },
      response: new Response(),
    });
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <SpecialistMNonzeroTab navigate={navigate} />
      </ConfigProvider>,
    );
    expect(await screen.findByText('李专员')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '去薪资档案核实' }));
    expect(navigate).toHaveBeenCalledWith('/payroll/profiles?search=MCE042');
  });

  it('keeps finance full access working with all 4 cost grade center tabs', async () => {
    get.mockResolvedValue({ data: { ...sampleStandards, can_edit_rates: true }, response: new Response() });
    const financeCaps: Capabilities = {
      ...baseCaps,
      finance_access: true,
      finance_fields: { position_cost: fullFinanceAccess('position_cost') },
      position_costs: { view_position_costs: true, retry_position_cost_recalculation: true },
      operations: {
        'payroll.view_cost_grade_standards': true,
        'payroll.manage_cost_grade_standards': true,
        'payroll.view_cost_grade_mappings': true,
        'payroll.publish_cost_grade_reevaluation': true,
        'payroll.view_salary_profiles': true,
      },
    };
    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage capabilities={financeCaps} />
        </ConfigProvider>
      </AppProviders>,
    );
    expect(await screen.findByRole('tab', { name: '成本级别' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '岗位映射配置' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '改版与重算记录' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '专员岗 M≠0 复核' })).toBeInTheDocument();
  });

  it('aligns MONTHLY_LABEL_STATUS_LABELS and REEVAL_CHANGE_CATEGORY_META with backend enums (P1-1 & P1-3)', () => {
    expect(Object.keys(MONTHLY_LABEL_STATUS_LABELS).sort()).toEqual([
      'AUTO_STANDARD',
      'CANCELLED',
      'EXEMPT',
      'MANUAL',
      'PENDING',
      'SPECIAL_PLAN',
    ]);
    expect(formatLabelWithStatus('', 'EXEMPT')).toBe('无（职能豁免）');
    expect(formatLabelWithStatus('', 'CANCELLED')).toBe('已取消（转出至职能）');
    expect(formatLabelWithStatus('', 'PENDING')).toBe('待补标签');
    expect(REEVAL_CHANGE_CATEGORY_META.MANUAL_PRESERVED.label).toBe('保留本月人工纠错');
    expect(REEVAL_CHANGE_CATEGORY_META.MANUAL_OVERWRITTEN.label).toBe('覆盖本月人工纠错');
  });

  it('prevents silent removal of saved F02 mappings and submits is_active=false via toggle (P1-2)', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/payroll/cost-grade-center/mappings') {
        return { data: { ...sampleMappings, can_edit: true }, response: new Response() };
      }
      if (url === '/api/v1/organization/departments') {
        return { data: [{ organization_id: 10, organization_name: 'AI数据交付中心', organization_code: 'D10', organization_type: 'DEPARTMENT', company_id: 1, parent_id: null, remarks: '', sort_order: 1, status: 'ACTIVE', version: 1 }], response: new Response() };
      }
      if (url === '/api/v1/organization/positions') {
        return { data: [{ position_id: 101, position_name: '项目经理', position_code: 'PM-01', department_id: 10, department_name: 'AI数据交付中心', organization_id: 10, status: 'ACTIVE' }], response: new Response() };
      }
      return { data: [], response: new Response() };
    });
    post.mockResolvedValue({ data: { valid: true, month: '2027-01', expanded_department_ids: [10, 11] }, response: new Response() });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeMappingsTab month="2027-01" onMonthChange={vi.fn()} canViewSalary canPublishReevaluation />
      </ConfigProvider>,
    );

    fireEvent.click(await screen.findByRole('button', { name: '编辑映射配置' }));
    // Saved rows must NOT show silent '移除' button
    expect(screen.queryByRole('button', { name: '移除' })).not.toBeInTheDocument();
    expect(screen.getAllByText('用开关停用').length).toBeGreaterThanOrEqual(2);

    // Toggle saved PM row switch to disabled and submit validation
    const pmSwitch = screen.getByRole('switch', { name: '项目经理启用状态' });
    fireEvent.click(pmSwitch);
    fireEvent.click(screen.getByRole('button', { name: '试算影响并发布' }));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/payroll/cost-grade-center/mappings/validate',
        expect.objectContaining({
          body: expect.objectContaining({
            month: '2027-01',
            mappings: expect.arrayContaining([
              expect.objectContaining({ position_id: 101, is_active: false }),
            ]),
          }),
        }),
      ),
    );
  });

  it('hides mappings/recalculations tabs for summary-only finance and skips /reevaluations for legacy view_position_costs (P1-4)', async () => {
    get.mockResolvedValue({ data: sampleStandards, response: new Response() });
    const summaryCaps: Capabilities = {
      ...baseCaps,
      finance_access: true,
      position_costs: { view_current_position_cost_summary: true },
    };
    const summaryView = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage capabilities={summaryCaps} />
        </ConfigProvider>
      </AppProviders>,
    );
    expect(await screen.findByRole('tab', { name: '成本级别' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '岗位映射配置' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '改版与重算记录' })).not.toBeInTheDocument();
    summaryView.unmount();

    // Legacy view_position_costs without payroll.view_cost_grade_standards: recalculations tab must NOT call /reevaluations
    get.mockReset();
    get.mockImplementation(async (url: string) => ({
      data: url.includes('/recalculations')
        ? { can_retry: true, total: 0, page: 1, limit: 10, items: [] }
        : sampleStandards,
      response: new Response(),
    }));
    const legacyFinCaps: Capabilities = {
      ...baseCaps,
      finance_access: true,
      position_costs: { view_position_costs: true },
    };
    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage capabilities={legacyFinCaps} />
        </ConfigProvider>
      </AppProviders>,
    );
    const recalcTab = await screen.findByRole('tab', { name: '改版与重算记录' });
    fireEvent.click(recalcTab);
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith('/api/v1/payroll/cost-grade-center/recalculations', expect.anything()),
    );
    expect(get.mock.calls.some(([url]) => url === '/api/v1/payroll/cost-grade-center/reevaluations')).toBe(false);
    expect(screen.queryByText('规则改版与存量校准批次历史')).not.toBeInTheDocument();
  });

  it('shows blue default scope status Tag instead of gray disabled-looking badge and offers restore button only after customizing draft', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/payroll/cost-grade-center/mappings') {
        return {
          data: {
            ...sampleMappings,
            scope_effective_month: null,
            can_edit: true,
          },
          response: new Response(),
        };
      }
      if (url === '/api/v1/organization/departments') {
        return {
          data: [
            { organization_id: 10, organization_name: 'AI数据交付中心', organization_code: 'D10', organization_type: 'DEPARTMENT', company_id: 1, parent_id: null, remarks: '', sort_order: 1, status: 'ACTIVE', version: 1 },
          ],
          response: new Response(),
        };
      }
      return { data: [], response: new Response() };
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeMappingsTab month="2027-01" onMonthChange={vi.fn()} canViewSalary canPublishReevaluation />
      </ConfigProvider>,
    );

    const statusTag = await screen.findByText('当前范围：系统默认交付部门');
    expect(statusTag).toBeInTheDocument();
    expect(statusTag.closest('.ant-tag-blue')).not.toBeNull();
    expect(screen.queryByText('使用默认交付范围')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '恢复默认范围' })).not.toBeInTheDocument();

    // Enter edit mode and toggle include_descendants -> now restore button appears and resets draft cleanly
    fireEvent.click(screen.getByRole('button', { name: '编辑映射配置' }));
    const switches = await screen.findAllByRole('switch');
    // First switch inside the department scope tag toggles include_descendants
    fireEvent.click(switches[0]);
    const restoreBtn = await screen.findByRole('button', { name: '恢复默认范围' });
    expect(restoreBtn).toBeInTheDocument();
    fireEvent.click(restoreBtn);
    await waitFor(() => expect(screen.queryByRole('button', { name: '恢复默认范围' })).not.toBeInTheDocument());
  });

  it('R51-FN-01 & R51-UI-02: locks cutover calibration targetMonth to 2027-01 from 2026-12 and renders compact hourly column', async () => {
    get.mockResolvedValue({
      data: { ...sampleStandards, month: '2026-12' },
      response: new Response(),
    });
    post.mockResolvedValue({ data: samplePreviewBatch, response: new Response() });

    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PositionCostsPage
            capabilities={{
              ...baseCaps,
              finance_access: true,
              operations: {
                'payroll.view_cost_grade_standards': true,
                'payroll.manage_cost_grade_standards': true,
                'payroll.publish_cost_grade_reevaluation': true,
              },
              position_costs: { view_position_costs: true },
            }}
          />
        </ConfigProvider>
      </AppProviders>,
    );

    expect(await screen.findByRole('columnheader', { name: '小时成本（元/小时）' })).toBeInTheDocument();
    const calBtn = await screen.findByRole('button', { name: '上线存量校准试算' });
    fireEvent.click(calBtn);

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/payroll/cost-grade-center/reevaluations/preview',
        expect.objectContaining({
          body: expect.objectContaining({
            target_month: '2027-01',
            mode: 'CUTOVER_CALIBRATION',
          }),
        }),
      ),
    );
    expect(await screen.findByText('存量校准默认自 2027-01 起生效，不回改 2026-12 历史账')).toBeInTheDocument();
  });

  it('R51-FN-02: shows restore default scope button when editing a published custom delivery scope month', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/payroll/cost-grade-center/mappings') {
        return {
          data: {
            ...sampleMappings,
            month: '2027-01',
            scope_effective_month: '2027-01',
            can_edit: true,
            delivery_departments: [{ organization_id: 20, organization_name: '研发中心', include_descendants: false }],
            default_delivery_departments: [
              { organization_id: 10, organization_name: 'AI数据交付中心', include_descendants: true },
            ],
          },
          response: new Response(),
        };
      }
      if (url === '/api/v1/organization/departments') {
        return {
          data: [
            { organization_id: 10, organization_name: 'AI数据交付中心', organization_code: 'D10', organization_type: 'DEPARTMENT', company_id: 1, parent_id: null, remarks: '', sort_order: 1, status: 'ACTIVE', version: 1 },
            { organization_id: 20, organization_name: '研发中心', organization_code: 'D20', organization_type: 'DEPARTMENT', company_id: 1, parent_id: null, remarks: '', sort_order: 2, status: 'ACTIVE', version: 1 },
          ],
          response: new Response(),
        };
      }
      return { data: [], response: new Response() };
    });
    post.mockResolvedValue({
      data: { valid: true, month: '2027-01', expanded_department_ids: [10] },
      response: new Response(),
    });

    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeMappingsTab month="2027-01" onMonthChange={vi.fn()} canViewSalary canPublishReevaluation />
      </ConfigProvider>,
    );

    expect(await screen.findByText('本月生效')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '编辑映射配置' }));

    const restoreBtn = await screen.findByRole('button', { name: '恢复默认范围' });
    expect(restoreBtn).toBeInTheDocument();
    fireEvent.click(restoreBtn);

    await waitFor(() => expect(screen.queryByRole('button', { name: '恢复默认范围' })).not.toBeInTheDocument());
    expect(screen.getAllByText('AI数据交付中心').length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: '试算影响并发布' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/payroll/cost-grade-center/mappings/validate',
        expect.objectContaining({
          body: expect.objectContaining({
            delivery_departments: [{ organization_id: 10, include_descendants: true }],
          }),
        }),
      ),
    );
  });

  it('R51-FN-03: calls previewReevaluation strictly once even after publish triggers parent re-render with fresh draft references', async () => {
    post.mockImplementation(async (url: string) => {
      if (url === '/api/v1/payroll/cost-grade-center/reevaluations/preview') {
        return { data: samplePreviewBatch, response: new Response() };
      }
      if (url === '/api/v1/payroll/cost-grade-center/reevaluations/{batch_id}/publish') {
        return {
          data: {
            ...samplePreviewBatch,
            status: 'COMPLETED',
            reason: '2027年1月规则改版发布',
            published_at: '2027-01-02T00:00:00Z',
          },
          response: new Response(),
        };
      }
      return { data: {}, response: new Response() };
    });

    function ParentWrapper() {
      const [refreshTick, setRefreshTick] = useState(0);
      // 每次父组件刷新都构造新的数组引用，复现原幽灵试算触发条件
      const freshDraftDepts = [{ organization_id: 10, include_descendants: true }];
      return (
        <ConfigProvider theme={{ token: { motion: false } }}>
          <div data-refresh-tick={refreshTick} />
          <CostGradeReevaluationModal
            open
            targetMonth="2027-01"
            mode="RULE_CHANGE"
            draftDeliveryDepartments={freshDraftDepts}
            canViewSalary
            canPublish
            onClose={vi.fn()}
            onPublished={() => setRefreshTick(t => t + 1)}
          />
        </ConfigProvider>
      );
    }

    render(<ParentWrapper />);
    await screen.findByText('王专员');

    const previewCalls = () =>
      post.mock.calls.filter(([url]) => url === '/api/v1/payroll/cost-grade-center/reevaluations/preview');
    expect(previewCalls()).toHaveLength(1);

    fireEvent.change(screen.getByLabelText('本次改版原因'), {
      target: { value: '2027年1月规则改版发布' },
    });
    fireEvent.click(
      screen.getByRole('checkbox', { name: /我已核对以上受影响人数与逐人变动明细/ }),
    );
    fireEvent.click(screen.getByRole('button', { name: '确认发布并批量重评' }));

    await screen.findByText('新规则与批量重评已正式发布生效');
    await waitFor(() => {
      expect(document.querySelector('[data-refresh-tick="1"]')).not.toBeNull();
    });
    // 给微任务/effect 留出调度窗口，确认绝对不会产生第 2 次 previewReevaluation 调用
    await new Promise(resolve => setTimeout(resolve, 30));
    expect(previewCalls()).toHaveLength(1);
  });

  it('R51-UI-03: CostGradeTimelineTable uses compact 882px column widths fitting inside 911px drawer', () => {
    const { container } = render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CostGradeTimelineTable
          items={[
            {
              id: 1,
              effective_month: '2027-01',
              before_label: 'L2',
              before_status: 'AUTO_STANDARD',
              after_label: 'L3',
              after_status: 'AUTO_STANDARD',
              source_mode: 'AUTO_STANDARD',
              source_mode_label: '常规自动生效',
              trigger_ref: '规则改版批次 #1',
              actor_name: '财务管理员',
              is_system: false,
              reason: '薪资区间调整',
              specialist_m_nonzero: false,
              location_conflict: false,
              metadata: {},
              created_at: '2027-01-01T08:30:00Z',
            },
          ]}
        />
      </ConfigProvider>,
    );
    const cols = Array.from(container.querySelectorAll('colgroup col')).map(col =>
      Number.parseInt((col as HTMLElement).style.width || '0', 10),
    );
    expect(cols).toEqual([84, 120, 124, 124, 196, 98, 136]);
    expect(cols.reduce((sum, w) => sum + w, 0)).toBe(882);
    expect(screen.getByRole('columnheader', { name: '记录时间' })).toBeInTheDocument();
  });
});
