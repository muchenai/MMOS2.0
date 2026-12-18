import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import dayjs from 'dayjs';
import { beforeEach, expect, it, vi } from 'vitest';
import { PayrollProfileDetailDrawer } from './PayrollProfileDetailDrawer';

const api = vi.hoisted(() => ({
  profileDetail: vi.fn(), sensitiveAuditLogs: vi.fn(), createProfileVersion: vi.fn(),
}));
vi.mock('./api', () => ({ payrollApi: api }));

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
