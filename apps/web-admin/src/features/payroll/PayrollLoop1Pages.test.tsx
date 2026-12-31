import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/AppRoutes';
import { buildNavigation } from '../../app/navigation';
import type { Capabilities } from '../projects/api';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { PersonBankPanel, PersonBenefitsPanel } from '../hr/PersonBenefitsPanel';
import { PayrollEntitiesPage } from './PayrollEntitiesPage';
import { PayrollProfileDetailDrawer } from './PayrollProfileDetailDrawer';
import { PayrollProfilesPage } from './PayrollProfilesPage';
import { attendanceFusionApi } from './attendanceFusionApi';
import { commissionsApi } from './commissionsApi';
import { subsidiesApi } from './subsidiesApi';

const get = vi.fn();
const post = vi.fn();
const put = vi.fn();

vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  csrfCookie: () => 'test-csrf-token',
  erpApi: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PUT: (...args: unknown[]) => put(...args),
  },
}));

function ok<T>(data: T) {
  return { data, error: undefined, response: new Response(null, { status: 200 }) };
}

const baseCapabilities: Capabilities = {
  permissions_mode: 'GRANULAR',
  can_view_projects: true,
  can_manage_project_signing: false,
  view_permission_management: false,
  manage_permission_management: false,
  operations: {
    'hr.view_people': true,
    'annotation.view_project': true,
  },
} as unknown as Capabilities;

const payrollCapabilities: Capabilities = {
  ...baseCapabilities,
  operations: {
    ...baseCapabilities.operations,
    'payroll.view_payroll_entities': true,
    'payroll.manage_payroll_entities': true,
    'payroll.view_salary_profiles': true,
    'payroll.manage_salary_profiles': true,
    'payroll.change_payroll_bank_card': true,
    'payroll.manage_special_cost_plans': true,
    'payroll.export_sensitive_payroll': true,
  },
};

const sessionUser = { id: 1, username: 'test-user', display_name: '测试员' } as never;

describe('Payroll Phase 1 Loop 1 Frontend', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    put.mockReset();
  });

  it('hides payroll menu and blocks routes before mount for ordinary HR/PM without payroll permissions', () => {
    const nav = buildNavigation({ capabilities: baseCapabilities, canReadAudit: false });
    expect(nav.some(item => item.key === 'payroll-management')).toBe(false);

    render(
      <AppRoutes
        path="/payroll/profiles"
        user={sessionUser}
        capabilities={baseCapabilities}
        capabilitiesFailed={false}
        canReadAudit={false}
        navigate={vi.fn()}
      />,
    );
    expect(get).not.toHaveBeenCalled();
    expect(screen.getByText(/无权|没有权限|禁止/)).toBeInTheDocument();
  });

  it('exposes 薪资管理 menu items when independent payroll permissions are granted', () => {
    const nav = buildNavigation({ capabilities: payrollCapabilities, canReadAudit: false });
    const group = nav.find(item => item.key === 'payroll-management');
    expect(group?.label).toBe('薪资管理');
    expect(group?.children?.map(c => c.key)).toEqual(['/payroll/entities', '/payroll/profiles']);
  });

  it('renders dynamic company payroll entities including disabled historical entities', async () => {
    get.mockResolvedValueOnce(
      ok({
        can_manage: true,
        total: 3,
        items: [
          { id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '915101000001', region_note: '成都主发', is_enabled: true, version: 1, profile_count: 12, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z', updated_by_name: '财务甲' },
          { id: 2, code: 'CHENGCHEN', name: '橙晨', taxpayer_id: '915101000002', region_note: '重庆发薪', is_enabled: true, version: 1, profile_count: 5, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z', updated_by_name: '财务甲' },
          { id: 3, code: 'OLD_CO', name: '历史停用主体', taxpayer_id: '', region_note: '', is_enabled: false, version: 2, profile_count: 1, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-02T00:00:00Z', updated_by_name: '系统/未认证' },
        ],
      }),
    );

    render(<PayrollEntitiesPage />);
    expect(await screen.findByText('沐晨')).toBeInTheDocument();
    expect(screen.getByText('橙晨')).toBeInTheDocument();
    expect(screen.getByText('历史停用主体')).toHaveStyle({ '--erp-clamp-lines': '1' });
    expect(screen.getByText('系统/未认证')).toHaveStyle({ '--erp-clamp-lines': '1' });
    expect(screen.getByRole('button', { name: '新增发薪主体' })).toBeInTheDocument();
  });

  it('renders mixed-unit salary profiles with masked bank card and ID number', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/entities/options') {
        return Promise.resolve(ok({ items: [{ id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '', region_note: '', is_enabled: true }] }));
      }
      if (path === '/api/v1/payroll/cost-grade-catalog') {
        return Promise.resolve(ok({ items: [{ label: '线下实习生', daily_rate: '150.00', reference_salary_lower: null, reference_salary_upper: null, description: '线下实习生', is_grade_band: false }] }));
      }
      return Promise.resolve(
        ok({
          can_manage: true,
          can_change_bank_card: true,
          can_manage_special_cost: true,
          can_export_sensitive: true,
          total: 1,
          offset: 0,
          limit: 20,
          items: [
            {
              id: 10,
              person_id: 101,
              employee_no: '0000123456789012',
              person_name: '陈实',
              employment_status: 'EMPLOYED',
              employment_type: 'INTERN',
              department_name: '交付部',
              position_name: '标注实习生',
              payroll_entity_id: 1,
              payroll_entity_name: '沐晨',
              payroll_entity_enabled: true,
              tax_type: 'INTERN_STIPEND',
              salary_line: 'PROJECT',
              position_grade: '实习生',
              is_probation: false,
              probation_ratio: '0.8000',
              probation_end_date: null,
              p_amount: '100.00',
              p_unit: 'DAILY',
              a_amount: '0.00',
              a_unit: 'MONTHLY',
              m_amount: '500.00',
              m_unit: 'MONTHLY',
              retention_subsidy_active: false,
              retention_subsidy_amount: '500.00',
              current_cost_label: '线下实习生',
              effective_cost_label: '魔鬼训练营第1月',
              cost_source_mode: 'SPECIAL_PLAN',
              payroll_card_summary: '招商银行 尾号5678',
              id_number_masked: '510104********1234',
              has_conflict: true,
              version: 2,
              updated_at: '2026-12-10T02:00:00Z',
            },
          ],
        }),
      );
    });

    render(<PayrollProfilesPage />);
    expect(await screen.findByText('陈实')).toBeInTheDocument();
    expect(screen.getByText('0000123456789012')).toHaveStyle({ whiteSpace: 'nowrap' });
    expect(screen.getByText('底薪 100.00 元/天 + 管理 500.00 元/月')).toBeInTheDocument();
    expect(screen.getByText('魔鬼训练营第1月')).toBeInTheDocument();
    expect(screen.getByText('招商银行 尾号5678')).toBeInTheDocument();
    expect(screen.getByText('510104********1234')).toBeInTheDocument();
    expect(screen.getByText('冲突')).toBeInTheDocument();
  });

  it('highlights current payroll card and exposes switch action in PersonBankPanel, and loads Loop 1 authoritative summary in PersonBenefitsPanel', async () => {
    get.mockResolvedValueOnce(
      ok({
        authorized: true,
        has_profile: true,
        person_id: 7,
        summary: {
          profile_id: 22,
          payroll_entity_name: '橙晨',
          payroll_entity_enabled: true,
          tax_type: 'WAGES_SALARIES',
          salary_line: 'FUNCTIONAL',
          position_grade: 'PM',
          default_performance_plan: 'PM绩效',
          is_probation: false,
          probation_ratio: '1.0000',
          probation_end_date: null,
          p_amount: '12000.00',
          p_unit: 'MONTHLY',
          a_amount: '1000.00',
          a_unit: 'MONTHLY',
          m_amount: '500.00',
          m_unit: 'MONTHLY',
          pm_guaranteed_performance: '2000.00',
          pm_guaranteed_until: '2027-06-30',
          retention_subsidy_active: true,
          retention_subsidy_amount: '500.00',
          effective_cost_label: 'PM',
          standard_cost_label: 'PM',
          cost_source_mode: 'AUTO_STANDARD',
          effective_from: '2026-12-01',
        },
      }),
    );

    const { rerender } = render(
      <PersonBankPanel
        personId={7}
        personName="孙定"
        canChangePayrollCard
        data={{
          bank_accounts: [
            {
              account_id: 11,
              bank_name: '招商银行',
              account_number: '************5678',
              branch_name: '高新支行',
              source: '结构化银行资料',
              state: 'VERIFIED',
              is_payroll_card: true,
              source_records: [],
              source_details: [],
            },
          ],
        }}
      />,
    );
    expect(screen.getByText('当前发薪卡')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '变更发薪卡' }));
    expect(await screen.findByText('变更唯一当前发薪卡 · 孙定')).toBeInTheDocument();

    rerender(
      <PersonBenefitsPanel
        personId={7}
        canViewPayrollProfile
        navigate={vi.fn()}
      />,
    );
    await waitFor(() => expect(screen.getByText('个人薪资档案')).toBeInTheDocument());
    expect(screen.getByText('橙晨')).toBeInTheDocument();
    expect(screen.getByText('12,000.00 元/月')).toBeInTheDocument();
  });

  it('loads structured payroll bank cards via payroll API when finance user lacks HR bank summary permission', async () => {
    get.mockResolvedValueOnce(
      ok({
        person_id: 9,
        can_change: true,
        current_card: {
          account_id: 31,
          bank_name: '招商银行',
          branch_name: '天府支行',
          account_number_masked: '************8888',
          last4: '8888',
          state: 'VERIFIED',
          is_payroll_card: true,
        },
        cards: [
          {
            account_id: 31,
            bank_name: '招商银行',
            branch_name: '天府支行',
            account_number_masked: '************8888',
            last4: '8888',
            state: 'VERIFIED',
            is_payroll_card: true,
          },
        ],
        change_logs: [],
      }),
    );

    render(
      <PersonBankPanel
        personId={9}
        personName="财务可见员工"
        canChangePayrollCard
        data={null}
      />,
    );

    expect(await screen.findByText('当前发薪卡')).toBeInTheDocument();
    expect(screen.getByText('************8888')).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith(
      '/api/v1/payroll/profiles/{person_id}/bank-cards',
      expect.objectContaining({ params: { path: { person_id: 9 } } }),
    );
  });

  it('shows an explicit error alert in create modal when loading person options fails', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/entities/options') {
        return Promise.resolve(ok({ items: [{ id: 1, code: 'MUCHEN', name: '沐晨', taxpayer_id: '915101000001', region_note: '', is_enabled: true }] }));
      }
      if (path === '/api/v1/payroll/cost-grade-catalog') {
        return Promise.resolve(ok({ items: [] }));
      }
      if (path === '/api/v1/payroll/profiles/person-options') {
        return Promise.resolve({
          data: undefined,
          error: { detail: '服务端校验失败' },
          response: new Response(null, { status: 500 }),
        });
      }
      return Promise.resolve(
        ok({
          can_manage: true,
          can_change_bank_card: true,
          can_manage_special_cost: true,
          can_export_sensitive: true,
          total: 0,
          offset: 0,
          limit: 20,
          items: [],
        }),
      );
    });

    render(<PayrollProfilesPage />);
    const createBtn = await screen.findByRole('button', { name: '新建薪资档案' });
    fireEvent.click(createBtn);

    expect(await screen.findByText(/加载可选员工失败/)).toBeInTheDocument();
  });

  it('leaves company resolution to the effective date unless a company was manually selected', async () => {
    get.mockImplementation(async (path: string) => {
      if (path.endsWith('/entities/options')) {
        return ok({ items: [{ id: 1, name: '第一主体' }, { id: 2, name: '第二主体' }] });
      }
      if (path.endsWith('/person-options')) {
        const defaults = {
          default_salary_line: 'PROJECT', default_p_unit: 'MONTHLY',
          default_a_unit: 'MONTHLY', default_m_unit: 'MONTHLY',
        };
        return ok({ items: [
          { ...defaults, person_id: 51, name: '待核对员工', default_payroll_entity_id: null },
          { ...defaults, person_id: 52, name: '已签约员工', default_payroll_entity_id: 1 },
        ] });
      }
      return ok({ can_manage: true, total: 0, items: [] });
    });
    post.mockResolvedValue({ error: { detail: '请核对主体' }, response: new Response(null, { status: 422 }) });
    render(<PayrollProfilesPage />);
    fireEvent.click(await screen.findByRole('button', { name: '新建薪资档案' }));
    const choose = async (field: RegExp, name: RegExp) => {
      fireEvent.mouseDown(await screen.findByRole('combobox', { name: field }));
      fireEvent.click(await screen.findByText(name, { selector: '.ant-select-item-option-content' }));
    };
    const save = async (count: number) => {
      fireEvent.click(screen.getByRole('button', { name: '建档并自动定级' }));
      await waitFor(() => expect(post).toHaveBeenCalledTimes(count));
      return post.mock.calls[count - 1][1].body;
    };
    await choose(/选择员工/, /待核对员工/);
    expect((await save(1)).payroll_entity_id).toBeUndefined();
    await choose(/公司发薪主体/, /第二主体/);
    expect((await save(2)).payroll_entity_id).toBe(2);
    await choose(/选择员工/, /已签约员工/);
    const body = await save(3);
    expect(body.person_id).toBe(52);
    expect(body.payroll_entity_id).toBeUndefined();
  });

  it('prevents cross-person sensitive plaintext leak when switching drawer person during reveal', async () => {
    let resolveRevealA!: (val: unknown) => void;
    const baseDetail = (pid: number, name: string) => ({
      person_id: pid,
      person_name: name,
      employee_no: `MCE00${pid}`,
      employment_type: 'FULL_TIME',
      employment_status: 'EMPLOYED',
      payroll_entity_id: 1,
      payroll_entity_name: '沐晨',
      payroll_entity_enabled: true,
      tax_type: 'WAGES_SALARIES',
      salary_line: 'PROJECT',
      is_probation: false,
      probation_ratio: '1.0000',
      probation_months: null,
      probation_end_date: null,
      position_grade: 'L2',
      default_performance_plan: '',
      pm_guaranteed_performance: null,
      pm_guaranteed_until: null,
      retention_subsidy_active: false,
      retention_subsidy_amount: '0.00',
      cost_grade: { standard_label: 'C1', effective_label: 'C1', source_mode: 'STANDARD_AUTO' },
      current_card: {
        account_id: 1,
        bank_name: '招商银行',
        branch_name: '支行',
        account_number_masked: '************1111',
        last4: '1111',
        state: 'VERIFIED',
        is_payroll_card: true,
      },
      bank_cards: [],
      has_id_number: true,
      id_number_masked: '5101**********1234',
      as_of: '2026-12-01',
      as_of_version: null,
      conflict_dates: [],
      versions: [],
      line_segments: [],
      card_change_logs: [],
      special_cost_plans: [],
      cost_grade_logs: [],
      version: 1,
      can_manage: true,
      can_change_bank_card: true,
      can_manage_special_cost: true,
      can_export_sensitive: true,
    });
    get.mockImplementation((path: string, opts?: { params?: { path?: { person_id?: number } } }) => {
      if (path === '/api/v1/payroll/profiles/{person_id}') {
        const pid = opts?.params?.path?.person_id ?? 1;
        return Promise.resolve(ok(baseDetail(pid, pid === 1 ? '员工甲' : '员工乙')));
      }
      if (path === '/api/v1/payroll/sensitive-audit-logs') {
        return Promise.resolve(ok({ total: 0, items: [] }));
      }
      return Promise.resolve(ok({ items: [] }));
    });
    post.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/profiles/{person_id}/sensitive/reveal') {
        return new Promise(resolve => {
          resolveRevealA = resolve;
        });
      }
      return Promise.resolve(ok({}));
    });

    const { rerender } = render(
      <PayrollProfileDetailDrawer
        personId={1}
        entities={[]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );
    expect(await screen.findByText(/个人薪资档案 · 员工甲/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: '发薪卡与证件脱敏' }));
    fireEvent.click(await screen.findByRole('button', { name: '受控查看明文（记审计）' }));
    const reasonInput = await screen.findByPlaceholderText('必填：请输入查看明文的业务原因');
    fireEvent.change(reasonInput, { target: { value: '发薪退票核对卡号' } });
    fireEvent.click(screen.getByRole('button', { name: /确认查看明文/ }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

    // Switch drawer to Person B before Person A's plaintext response arrives
    rerender(
      <PayrollProfileDetailDrawer
        personId={2}
        entities={[]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );
    expect(await screen.findByText(/个人薪资档案 · 员工乙/)).toBeInTheDocument();

    resolveRevealA(
      ok({
        audit_log_id: 901,
        bank_name: '招商银行',
        bank_card_plain: '6225888899990001',
        id_number_plain: '510104199001011234',
      }),
    );
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(screen.queryByText(/6225888899990001/)).not.toBeInTheDocument();
    expect(screen.queryByText(/510104199001011234/)).not.toBeInTheDocument();
  });

  it('hides Feishu legacy salary fallback when payroll profile summary is unauthorized or fails', async () => {
    get.mockResolvedValueOnce(
      ok({
        person_id: 10,
        authorized: false,
        has_profile: false,
        summary: null,
      }),
    );
    render(
      <PersonBenefitsPanel
        personId={10}
        canViewPayrollProfile
        data={{
          benefits: {
            salary: '18000 元/月',
            subsidy: '2000 元/月',
            standby: '是',
            social_start: '2026-01-01',
            social_end: '',
            social_unit: '沐晨',
            housing: '是',
            insurance: '',
            star_cost: '',
          },
        }}
      />,
    );
    expect(await screen.findByText(/未授予该员工范围的薪资档案权限/)).toBeInTheDocument();
    expect(screen.queryByText('18000 元/月')).not.toBeInTheDocument();
    expect(screen.queryByText('当前薪资')).not.toBeInTheDocument();
    expect(screen.getByText('社保与公积金')).toBeInTheDocument();
  });

  it('hides Feishu legacy salary section in PersonBenefitsPanel when canViewPayrollProfile is false', () => {
    render(
      <PersonBenefitsPanel
        personId={10}
        canViewPayrollProfile={false}
        data={{
          benefits: {
            salary: '18000 元/月',
            subsidy: '2000 元/月',
            standby: '是',
            social_start: '2026-01-01',
            social_end: '',
            social_unit: '沐晨',
            housing: '是',
            insurance: '',
            star_cost: '',
          },
        }}
      />,
    );
    expect(screen.getByText(/未授予独立薪资档案权限/)).toBeInTheDocument();
    expect(screen.queryByText('18000 元/月')).not.toBeInTheDocument();
    expect(screen.queryByText('当前薪资')).not.toBeInTheDocument();
    expect(screen.getByText('社保与公积金')).toBeInTheDocument();
  });

  it.each([403, 404])(
    'clears revealed plaintext and detail when refreshing the same person fails with %s',
    async status => {
      get.mockImplementation((path: string) => {
        if (path === '/api/v1/payroll/profiles/{person_id}') {
          return Promise.resolve(
            ok({
              person_id: 1,
              employee_no: 'E001',
              person_name: '员工甲',
              employment_type: 'FULL_TIME',
              employment_status: 'ACTIVE',
              department_name: '标注部',
              position_name: '标注员',
              work_location_name: '成都',
              has_profile: true,
              profile_id: 101,
              payroll_entity_id: 1,
              payroll_entity_name: '沐晨',
              payroll_entity_enabled: true,
              tax_type: 'WAGE_SALARY',
              salary_line: 'PROJECT',
              p_amount: '5000.00',
              p_unit: 'MONTHLY',
              a_amount: '0.00',
              a_unit: 'MONTHLY',
              m_amount: '0.00',
              m_unit: 'MONTHLY',
              is_probation: false,
              probation_ratio: '1.00',
              probation_months: null,
              probation_end_date: null,
              position_grade: 'L2',
              default_performance_plan: '',
              pm_guaranteed_performance: null,
              pm_guaranteed_until: null,
              retention_subsidy_active: false,
              retention_subsidy_amount: '0.00',
              cost_grade: { standard_label: 'C1', effective_label: 'C1', source_mode: 'STANDARD_AUTO' },
              current_card: {
                account_id: 1,
                bank_name: '招商银行',
                branch_name: '支行',
                account_number_masked: '************1111',
                last4: '1111',
                state: 'VERIFIED',
                is_payroll_card: true,
              },
              bank_cards: [],
              has_id_number: true,
              id_number_masked: '5101**********1234',
              as_of: '2026-12-01',
              as_of_version: null,
              conflict_dates: [],
              versions: [],
              line_segments: [],
              card_change_logs: [],
              special_cost_plans: [],
              cost_grade_logs: [],
              version: 1,
              can_manage: true,
              can_change_bank_card: true,
              can_manage_special_cost: true,
              can_export_sensitive: true,
            }),
          );
        }
        if (path === '/api/v1/payroll/sensitive-audit-logs') {
          return Promise.resolve(ok({ total: 0, items: [] }));
        }
        return Promise.resolve(ok({ items: [] }));
      });
      post.mockResolvedValueOnce(
        ok({
          audit_log_id: 902,
          bank_name: '招商银行',
          bank_card_plain: 'SYNTHETIC-REVEALED-PLAIN',
          id_number_plain: '510104199001019999',
        }),
      );

      render(
        <PayrollProfileDetailDrawer
          personId={1}
          entities={[]}
          onClose={vi.fn()}
          onChanged={vi.fn()}
        />,
      );
      expect(await screen.findByText(/个人薪资档案 · 员工甲/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('tab', { name: '发薪卡与证件脱敏' }));
      fireEvent.click(await screen.findByRole('button', { name: '受控查看明文（记审计）' }));
      fireEvent.change(await screen.findByPlaceholderText('必填：请输入查看明文的业务原因'), {
        target: { value: '核对退票卡号' },
      });
      fireEvent.click(screen.getByRole('button', { name: /确认查看明文/ }));
      expect(await screen.findByText(/SYNTHETIC-REVEALED-PLAIN/)).toBeVisible();

      get.mockImplementation(() =>
        Promise.resolve({ response: new Response(null, { status }), error: { detail: '已撤权或不存在' } }),
      );
      fireEvent.click(screen.getByRole('button', { name: /^刷\s*新$/ }));
      expect(await screen.findByText('已撤权或不存在')).toBeVisible();
      expect(screen.queryByText(/SYNTHETIC-REVEALED-PLAIN/)).not.toBeInTheDocument();
      expect(screen.queryByText(/510104199001019999/)).not.toBeInTheDocument();
      expect(screen.queryByText(/5101\*\*\*\*\*\*\*\*\*\*1234/)).not.toBeInTheDocument();
    },
  );

  it('prefills new version modal from as_of_version rather than future head version (S06)', async () => {
    const currentVer = {
      id: 1,
      version_no: 1,
      status: 'EFFECTIVE',
      effective_from: '2026-10-01',
      effective_to: '2026-12-31',
      change_type: 'INITIAL',
      conflict_group_date: null,
      sort_order: 1,
      payroll_entity_id: 1,
      payroll_entity_name: '本月主体甲',
      payroll_entity_current_name: '本月主体甲',
      payroll_entity_enabled: true,
      tax_type: 'WAGES_SALARIES',
      salary_line: 'PROJECT',
      p_amount: '6000.00',
      p_unit: 'MONTHLY',
      a_amount: '500.00',
      a_unit: 'MONTHLY',
      m_amount: '0.00',
      m_unit: 'MONTHLY',
      is_probation: false,
      probation_ratio: '0.8000',
      probation_end_date: null,
      intern_probation_offset_days: 0,
      position_grade: 'L2',
      default_performance_plan: 'P-OLD',
      pm_guaranteed_performance: null,
      pm_guaranteed_until: null,
      approval_ref: '',
      reason: '初始',
      cost_label_snapshot: 'C1',
      created_by_name: '测试员',
      created_at: '2026-10-01T00:00:00Z',
    };
    const futureVer = {
      ...currentVer,
      id: 2,
      version_no: 2,
      effective_from: '2027-01-01',
      effective_to: null,
      payroll_entity_id: 2,
      payroll_entity_name: '下月主体乙',
      payroll_entity_current_name: '下月主体乙',
      tax_type: 'NON_CONTINUOUS_LABOR',
      salary_line: 'FUNCTIONAL',
      p_amount: '9000.00',
    };
    const detailPayload = {
      id: 101,
      person_id: 101,
      employee_no: 'MCE101',
      person_name: '合成人员',
      employment_status: 'EMPLOYED',
      employment_type: 'FULL_TIME',
      department_name: '标注部',
      position_name: '标注员',
      payroll_entity_id: 2,
      payroll_entity_name: '下月主体乙',
      payroll_entity_enabled: true,
      tax_type: 'NON_CONTINUOUS_LABOR',
      salary_line: 'FUNCTIONAL',
      position_grade: 'L3',
      default_performance_plan: 'P-FUTURE',
      is_probation: false,
      probation_ratio: '0.8000',
      probation_months: null,
      probation_end_date: null,
      pm_guaranteed_performance: null,
      pm_guaranteed_until: null,
      retention_subsidy_active: false,
      retention_subsidy_amount: '0.00',
      retention_subsidy_effective_month: null,
      retention_subsidy_cancelled_month: null,
      retention_subsidy_note: '',
      id_number_masked: null,
      has_id_number: false,
      version: 2,
      as_of: '2026-12-21',
      as_of_version: currentVer,
      conflict_dates: [],
      versions: [futureVer, currentVer],
      line_segments: [],
      current_card: null,
      bank_cards: [],
      card_change_logs: [],
      special_cost_plans: [],
      cost_grade_logs: [],
      cost_grade: { standard_label: 'C1', effective_label: 'C1', source_mode: 'AUTO_STANDARD' },
      can_manage: true,
      can_change_bank_card: false,
      can_manage_special_cost: false,
      can_export_sensitive: false,
    };
    get.mockImplementation((path: string) => {
      if (path === '/api/v1/payroll/profiles/{person_id}') {
        return Promise.resolve(ok(detailPayload));
      }
      return Promise.resolve(ok({ total: 0, items: [] }));
    });
    post.mockResolvedValueOnce(ok(detailPayload));

    render(
      <PayrollProfileDetailDrawer
        personId={101}
        entities={[
          { id: 1, code: 'A', name: '本月主体甲', taxpayer_id: '', region_note: '', is_enabled: true },
          { id: 2, code: 'B', name: '下月主体乙', taxpayer_id: '', region_note: '', is_enabled: true },
        ]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    );
    fireEvent.click(await screen.findByRole('button', { name: '新增薪资变动' }));
    fireEvent.change(
      await screen.findByPlaceholderText('说明本次调薪/转正/晋升/调岗/实习留任依据'),
      { target: { value: 'S06 回归测试调薪' } },
    );
    fireEvent.click(await screen.findByRole('button', { name: '保存新版本' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/api/v1/payroll/profiles/{person_id}/versions',
        expect.objectContaining({
          body: expect.objectContaining({
            tax_type: 'WAGES_SALARIES',
            salary_line: 'PROJECT',
            p_amount: '6000.00',
            a_amount: '500.00',
          }),
        }),
      ),
    );
  });
  it('routes payroll multipart uploads through erpApi with FormData and unified ApiError/403 handling', async () => {
    post.mockImplementation(async () => ({
      data: undefined,
      error: { detail: '权限不足' },
      response: new Response(null, { status: 403 }),
    }));
    let deniedCount = 0;
    const onDenied = () => {
      deniedCount += 1;
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, onDenied);
    const file = new File(['a,b\n1,2'], 'sample.csv', { type: 'text/csv' });
    try {
      await expect(commissionsApi.previewImport('2026-12', file)).rejects.toBeInstanceOf(ApiError);
      await expect(subsidiesApi.importReferrals('2026-12', file)).rejects.toBeInstanceOf(ApiError);
      await expect(
        attendanceFusionApi.importResignedAttendance('2026-12', file),
      ).rejects.toBeInstanceOf(ApiError);
      expect(post).toHaveBeenCalledTimes(3);
      for (const call of post.mock.calls) {
        const init = call[1] as { bodySerializer?: () => FormData };
        const form = init.bodySerializer?.();
        expect(form).toBeInstanceOf(FormData);
        const uploaded = form?.get('file');
        expect(uploaded).toBeInstanceOf(File);
        expect((uploaded as File).name).toBe('sample.csv');
      }
      await waitFor(() => expect(deniedCount).toBe(3));
    } finally {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, onDenied);
    }
  });
});
