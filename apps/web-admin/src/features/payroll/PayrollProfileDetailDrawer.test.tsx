import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import dayjs from 'dayjs';
import { beforeEach, expect, it, vi } from 'vitest';
import { PayrollProfileDetailDrawer } from './PayrollProfileDetailDrawer';

const { api, erpGet } = vi.hoisted(() => ({
  api: {
    profileDetail: vi.fn(),
    sensitiveAuditLogs: vi.fn(),
    createProfileVersion: vi.fn(),
    createSpecialCostPlan: vi.fn(),
    deactivateSpecialCostPlan: vi.fn(),
  },
  erpGet: vi.fn(),
}));
vi.mock('./api', () => ({ payrollApi: api }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: erpGet } }));

const today = dayjs();
const current = {
  id: 1, version_no: 1, status: 'EFFECTIVE',
  effective_from: today.subtract(2, 'month').startOf('month').format('YYYY-MM-DD'),
  effective_to: today.endOf('month').format('YYYY-MM-DD'),
  payroll_entity_id: 1, payroll_entity_name: '本月主体甲', salary_line: 'PROJECT',
  tax_type: 'WAGES_SALARIES', p_amount: '6000.00', p_unit: 'MONTHLY',
  a_amount: '0.00', a_unit: 'MONTHLY', m_amount: '0.00', m_unit: 'MONTHLY',
};
const next = {
  ...current, id: 2, version_no: 2, payroll_entity_id: 2, payroll_entity_name: '下月主体乙',
  salary_line: 'FUNCTIONAL', tax_type: 'NON_CONTINUOUS_LABOR', p_amount: '9000.00',
  effective_from: today.add(1, 'month').startOf('month').format('YYYY-MM-DD'), effective_to: null,
};
const entity = { is_enabled: true, region_note: '', taxpayer_id: 'synthetic' };
const detail = {
  ...next, as_of: today.format('YYYY-MM-DD'), as_of_version: current, versions: [next, current],
  conflict_dates: [], line_segments: [], cost_grade: { source_mode: 'AUTO_STANDARD' },
  bank_cards: [], person_name: '合成人员', person_id: 101, employee_no: 'MCE101',
  version: 2, can_manage: true, payroll_entity_enabled: true,
};

beforeEach(async () => {
  vi.clearAllMocks();
  api.profileDetail.mockResolvedValue(detail);
  api.sensitiveAuditLogs.mockResolvedValue({ items: [] });
  api.createProfileVersion.mockResolvedValue(detail);
  erpGet.mockResolvedValue({
    data: { person_id: 101, person_name: '合成人员', employee_no: 'MCE101', total: 0, page: 1, limit: 20, items: [] },
    response: new Response(),
  });
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PayrollProfileDetailDrawer
        personId={101}
        entities={[{ ...entity, id: 1, name: '本月主体甲', code: 'A' }, { ...entity, id: 2, name: '下月主体乙', code: 'B' }]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />
    </ConfigProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '新增薪资变动' }));
  await screen.findByText('保存新版本');
});

it('uses the applicable standard and only overrides the contract for an explicit selection', async () => {
  const dialog = within(screen.getByText('保存新版本').closest('[role="dialog"]')!);
  await waitFor(() => expect(dialog.getByText('本月主体甲')).toBeVisible());
  fireEvent.click(dialog.getByText('保存新版本'));
  expect(await dialog.findByText('请填写关联审批单号或变动说明')).toBeVisible();
  expect(api.createProfileVersion).not.toHaveBeenCalled();
  fireEvent.change(dialog.getByLabelText('变动说明'), { target: { value: '晋升' } });
  fireEvent.click(dialog.getByText('保存新版本'));
  await waitFor(() => expect(api.createProfileVersion).toHaveBeenCalledTimes(1));
  const sent = api.createProfileVersion.mock.calls[0][1];
  expect(sent).toMatchObject({
    effective_from: today.format('YYYY-MM-DD'), tax_type: 'WAGES_SALARIES',
    salary_line: 'PROJECT', p_amount: '6000.00', reason: '晋升',
  });
  expect(sent).not.toHaveProperty('payroll_entity_id');
});

it('refreshes untouched fields after changing the effective date', async () => {
  const dialog = within(screen.getByText('保存新版本').closest('[role="dialog"]')!);
  fireEvent.change(dialog.getByLabelText('关联飞书审批单号'), { target: { value: 'T-1' } });
  const date = dialog.getByLabelText('生效日期');
  fireEvent.mouseDown(date);
  fireEvent.change(date, { target: { value: next.effective_from } });
  fireEvent.keyDown(date, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(dialog.getByText('下月主体乙')).toBeVisible());
  fireEvent.click(dialog.getByText('保存新版本'));
  await waitFor(() => expect(api.createProfileVersion).toHaveBeenCalledTimes(1));
  expect(api.createProfileVersion.mock.calls[0][1]).toMatchObject({
    effective_from: next.effective_from, tax_type: next.tax_type,
    salary_line: next.salary_line, p_amount: next.p_amount, approval_ref: 'T-1',
  });
});

it('submits an intentionally selected payroll entity', async () => {
  const dialog = within(screen.getByText('保存新版本').closest('[role="dialog"]')!);
  await waitFor(() => expect(dialog.getByText('本月主体甲')).toBeVisible());
  fireEvent.mouseDown(dialog.getByRole('combobox', { name: '发薪主体' }));
  fireEvent.click(await screen.findByText('下月主体乙', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(dialog.getByLabelText('变动说明'), { target: { value: '变更主体' } });
  fireEvent.click(dialog.getByText('保存新版本'));
  await waitFor(() => expect(api.createProfileVersion).toHaveBeenCalledTimes(1));
  expect(api.createProfileVersion.mock.calls[0][1]).toMatchObject({
    payroll_entity_id: next.payroll_entity_id, tax_type: current.tax_type,
    salary_line: current.salary_line, p_amount: current.p_amount, reason: '变更主体',
  });
});

it('displays functional exemption text instead of 未定级 and requires deactivate reason for active special plans only', async () => {
  const functionalDetail = {
    ...detail,
    person_id: 202,
    can_manage_special_cost: true,
    cost_grade: {
      source_mode: 'AUTO_STANDARD',
      effective_label: '',
      standard_label: '',
      in_delivery_scope: false,
      specialist_m_nonzero: false,
    },
    special_cost_plans: [
      {
        id: 11,
        plan_name: '魔鬼训练营第1月',
        label: '魔鬼训练营-M1',
        daily_rate: '220.00',
        effective_from: '2027-01-01',
        effective_to: '2027-01-31',
        status: 'ACTIVE',
        is_active: true,
        version: 3,
      },
      {
        id: 12,
        plan_name: '历史已到期方案',
        label: 'L2',
        daily_rate: null,
        effective_from: '2026-12-01',
        effective_to: '2026-12-31',
        status: 'EXPIRED',
        is_active: false,
        version: 1,
      },
    ],
    cost_grade_logs: [
      {
        id: 1,
        effective_month: '2027-01',
        before_label: 'L2',
        after_label: '',
        source_mode: 'RULE_REEVALUATION',
        actor_name: null,
        reason: '上线存量校准清理职能标签',
        created_at: '2027-01-02T01:00:00Z',
      },
    ],
  };
  api.profileDetail.mockResolvedValue(functionalDetail);
  api.deactivateSpecialCostPlan.mockResolvedValue({ ok: true });
  erpGet.mockResolvedValue({
    data: {
      person_id: 202,
      person_name: '合成人员',
      employee_no: 'MCE202',
      total: 1,
      page: 1,
      limit: 20,
      items: [
        {
          id: 1,
          effective_month: '2027-01',
          before_label: 'L2',
          before_status: 'AUTO_STANDARD',
          after_label: '',
          after_status: 'CANCELLED',
          source_mode: 'RULE_REEVALUATION',
          source_mode_label: '规则改版批量重评',
          trigger_ref: '重评批次 #501',
          reason: '上线存量校准清理职能标签',
          actor_name: '',
          is_system: true,
          specialist_m_nonzero: false,
          location_conflict: false,
          created_at: '2027-01-02T01:00:00Z',
        },
      ],
    },
    response: new Response(),
  });

  const view = render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PayrollProfileDetailDrawer
        personId={202}
        entities={[{ ...entity, id: 1, name: '本月主体甲', code: 'A' }]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />
    </ConfigProvider>,
  );

  expect(await screen.findByText('职能岗位不参与成本分级')).toBeVisible();
  expect(screen.queryByText('未定级')).not.toBeInTheDocument();

  const costTabs = screen.getAllByRole('tab', { name: '16项成本定级与特殊方案' });
  fireEvent.click(costTabs[costTabs.length - 1]);
  expect(await screen.findByText('规则改版批量重评')).toBeVisible();
  expect(screen.getByText('重评批次 #501')).toBeVisible();
  expect(screen.getByText('已取消（转出至职能）')).toBeVisible();
  expect(screen.getByText('系统自动执行')).toBeVisible();

  // Only ACTIVE plan shows 停用 button; EXPIRED plan is read-only
  const deactivateBtns = screen.getAllByRole('button', { name: /停\s*用/ });
  expect(deactivateBtns).toHaveLength(1);
  fireEvent.click(deactivateBtns[0]);

  const reasonInput = await screen.findByLabelText('停用原因');
  fireEvent.change(reasonInput, { target: { value: '提前结束培养计划转常规交付' } });
  fireEvent.click(screen.getByRole('button', { name: '确认停用' }));
  await waitFor(() =>
    expect(api.deactivateSpecialCostPlan).toHaveBeenCalledWith(202, 11, {
      reason: '提前结束培养计划转常规交付',
      expected_version: 3,
    }),
  );
  view.unmount();
});

it('prioritizes active SPECIAL_PLAN badge in drawer header even when in_delivery_scope is false (P2-4)', async () => {
  api.profileDetail.mockResolvedValue({
    ...detail,
    person_id: 303,
    cost_grade: {
      source_mode: 'SPECIAL_PLAN',
      effective_label: '魔鬼训练营-M1',
      standard_label: '',
      in_delivery_scope: false,
      specialist_m_nonzero: false,
    },
    special_cost_plans: [],
    cost_grade_logs: [],
  });
  const view = render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PayrollProfileDetailDrawer
        personId={303}
        entities={[{ ...entity, id: 1, name: '本月主体甲', code: 'A' }]}
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />
    </ConfigProvider>,
  );
  expect(await screen.findByText('魔鬼训练营-M1')).toBeVisible();
  expect(screen.getByText('特殊方案启用')).toBeVisible();
  view.unmount();
});
