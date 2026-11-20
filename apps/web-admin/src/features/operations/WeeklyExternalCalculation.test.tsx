import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { WeeklyCalculationTables, WeeklySourceVerification, WeeklyStaffing } from './WeeklyCalculation';
import { groupReasons, type ExplanationReason } from './explanationPresentation';
import { operatingIssueLabel } from './issueLabels';
import type { CalculationDetail, CalculationRow } from './weeklyCalculationModel';

const external: CalculationRow = {
  source_id: 41, job_id: 7, date: '2026-10-28', employee_no: '', person_name: '外协甲',
  source_kind: 'external', position_name: null, work_type: '标注', attendance_hours: '8',
  settlement_hours: '6', effective_quantity: '999', quantity: '6', unit_price: null,
  hourly_cost: null, cost_effective_month: null, external_rate: '25',
  external_pricing_method: '包时', external_rate_date: '2026-10-01',
  output_quantity: '20', cost_pricing_method: '包时', cost_quantity_field: 'attendance_hours', cost_quantity: '8', cost_quantity_unit: '小时', cost_unit_price: '25', additional_trial_cost: '0',
  external_person_type: '兼职', external_cost_quantity: '8', external_trial_fee: '0', value: '0', cost: '200', issues: [],
};
const detail: CalculationDetail = {
  status: 'COMPLETE', trial_only: false, cost_only: true, cutoff: '2026-10-29',
  pricing_method: null, source_url: '', latest_sync_id: null, latest_sync_status: null,
  metrics: [], position_attendance: null, rows: [external], issues: [],
};
function costSection() {
  return within(screen.getByRole('heading', { name: '成本明细' }).closest('section')!);
}

it('shows internal training cost using person-days', () => {
  render(<WeeklyCalculationTables detail={{ ...detail, rows: [{
    ...external, source_kind: 'internal', work_type: '培训', attendance_hours: '4',
    cost_quantity_field: 'training_days', cost_pricing_method: null, cost_quantity: '0.5',
    cost_quantity_unit: '人天', cost_unit_price: '80', cost: '40',
  }] }} />);
  const row = within(costSection().getByText('外协甲').closest('tr')!);
  for (const label of ['按培训人天', '出勤工时', '0.5 人天', '80.00 元/人天', '40.00']) {
    expect(row.getByText(label)).toBeVisible();
  }
});

it.each(['试标', '标注', '培训'])('shows project payment rows without individual cost operands for %s', workType => {
  const paymentRow = { ...external, work_type: workType, cost_quantity_field: 'project_payment', external_rate: null, external_pricing_method: null, external_cost_quantity: null, external_trial_fee: null, cost: null };
  render(<WeeklyCalculationTables detail={{ ...detail, rows: [paymentRow] }} />);
  const cost = costSection();
  expect(cost.getByText('按项目归集')).toBeVisible();
  expect(cost.getByText('项目付款')).toBeVisible();
  expect(cost.queryByText('待配置')).not.toBeInTheDocument();
  expect(cost.queryByText(/来源表试标成本|单价 × 数量/)).not.toBeInTheDocument();
});

it('displays current rate-based costs without a source trial fee', async () => {
  render(<WeeklyCalculationTables detail={{ ...detail, rows: [{ ...external, external_person_type: '外包', external_trial_fee: null }] }} />);
  const cost = costSection();
  expect(cost.getByText('单价 × 数量')).toBeVisible();
  fireEvent.mouseOver(cost.getByText('200.00'));
  expect(await screen.findByRole('tooltip')).toHaveTextContent('8 × 25 = 200 元');
});

it('explains the internal staffing scope when external-only costs have no internal attendance', () => {
  render(<WeeklyStaffing report={{ automatic_quantity: '0', output_value: '0', total_cost: '200', profit: '-200', profit_margin: null, metrics: [], calculation_detail: { ...detail, position_attendance: [] } }} />);
  expect(screen.getByRole('heading', { name: '内部岗位与出勤' })).toBeVisible();
  expect(screen.getByText('暂无本周内部人员出勤记录')).toBeVisible();
});

it('shows independent external hourly costs and zero unquoted revenue without an HR requirement', () => {
  render(<WeeklyCalculationTables detail={detail} />);
  const values = within(screen.getByRole('heading', { name: '产值明细' }).closest('section')!);
  expect(values.getByRole('columnheader', { name: '出勤参考（小时）' })).toBeVisible();
  const cost = costSection();
  expect(cost.getByText('外部人员 · 兼职')).toBeVisible();
  expect(cost.getByText('生产 · 标注')).toBeVisible();
  expect(cost.getByText('包时')).toBeVisible();
  expect(cost.getByText('25.00 元/小时')).toBeVisible();
  expect(cost.getByText('2026-10-01')).toBeVisible();
  expect(cost.getByText('200.00')).toBeVisible();
  expect(cost.queryByText(/无员工编号|未关联岗位|岗位未配置/)).not.toBeInTheDocument();
});

it('uses the external piecework operand when sales quantities and methods differ', async () => {
  render(<WeeklyCalculationTables detail={{ ...detail, cost_only: false, pricing_method: '包月', rows: [{ ...external, external_pricing_method: '计件', external_rate: '1.25', external_cost_quantity: '12.5', output_quantity: '12.5', cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '12.5', cost_quantity_unit: '件', cost_unit_price: '1.25', quantity: '6', cost: '15.625', value: '100' }] }} />);
  const cost = costSection();
  expect(cost.getByText('1.25 元/件')).toBeVisible();
  expect(cost.getByText('12.5 件')).toBeVisible();
  expect(cost.getByText('产出量')).toBeVisible();
  expect(cost.getByText('15.63')).toBeVisible();
  expect(cost.queryByText('6 件')).not.toBeInTheDocument();
  fireEvent.mouseOver(cost.getByText('15.63'));
  expect(await screen.findByRole('tooltip')).toHaveTextContent('计算使用原始精度：12.5 × 1.25 + 0 = 15.625 元');
});

it('shows trial source money without suggesting rate, hours or quantity are needed', async () => {
  render(<WeeklyCalculationTables detail={{ ...detail, rows: [{ ...external, external_trial_fee: '50', additional_trial_cost: '50', cost: '250' }, { ...external, source_id: 43, person_name: '外协丙', work_type: ' 试标 ', attendance_hours: null, effective_quantity: null, external_rate: null, external_pricing_method: null, external_rate_date: null, external_cost_quantity: null, external_trial_fee: '83.125', cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity: '83.125', cost_quantity_unit: '元', cost_unit_price: null, cost: '83.125' }] }} />);
  const cost = costSection();
  const production = within(cost.getByText('外协甲').closest('tr')!);
  const trial = within(cost.getByText('外协丙').closest('tr')!);
  expect(production.getByText('50.00')).toBeVisible();
  expect(production.getByText('250.00')).toBeVisible();
  expect(production.getByText('单价 × 数量 + 独立试标成本')).toBeVisible();
  expect(trial.getByText('按来源表试标成本')).toBeVisible();
  expect(trial.getByText('来源表试标成本')).toBeVisible();
  expect(trial.getAllByText('不适用')).toHaveLength(3);
  expect(trial.getAllByText('83.13')).toHaveLength(2);
  expect(trial.getByText('本行成本＝试标成本')).toBeVisible();
  expect(trial.queryByText('待配置')).not.toBeInTheDocument();
  fireEvent.mouseOver(trial.getAllByText('83.13')[1]);
  expect(await screen.findByRole('tooltip')).toHaveTextContent('计算使用原始精度：本行成本＝试标成本 83.125 元');
});

it('distinguishes a zero trial source amount from a missing or invalid source amount', () => {
  const trial = { ...external, work_type: '试标', external_rate: null, external_pricing_method: null, external_rate_date: null, external_cost_quantity: null, cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity_unit: '元', cost_unit_price: null };
  render(<WeeklyCalculationTables detail={{ ...detail, rows: [{ ...trial, external_trial_fee: '0', cost_quantity: '0', cost: '0' }, { ...trial, source_id: 44, person_name: '异常试标', external_trial_fee: null, cost_quantity: null, cost: null, issues: [{ code: 'invalid:trial_cost', message: '试标成本格式无效' }] }] }} />);
  const cost = costSection();
  const zero = within(cost.getByText('外协甲').closest('tr')!);
  const invalid = within(cost.getByText('异常试标').closest('tr')!);
  expect(zero.getAllByText('0.00')).toHaveLength(2);
  expect(invalid.getAllByText('—')).toHaveLength(2);
  expect(invalid.getByText('试标成本格式无效')).toBeVisible();
  expect(invalid.queryByText('0.00')).not.toBeInTheDocument();
});

it('retains internal hourly lineage while distinguishing external trial and legacy hourly costs', async () => {
  const internal: CalculationRow = { ...external, source_id: 42, person_name: '内部乙', employee_no: 'E042', source_kind: 'internal', position_name: '标注员', hourly_cost: '30.123456', cost_unit_price: '30.123456', cost_effective_month: '2026-09', external_rate: null, external_pricing_method: null, external_rate_date: null, external_person_type: null, external_cost_quantity: null, cost: '240.987648' };
  render(<WeeklyCalculationTables detail={{ ...detail, trial_only: true, rows: [{ ...external, work_type: '试标', external_pricing_method: null, external_rate: null, external_rate_date: null, external_cost_quantity: null, external_trial_fee: '50', cost: '50' }, { ...external, source_id: 45, external_pricing_method: '包月' }, internal] }} />);
  const cost = costSection();
  expect(cost.getByText('试标')).toBeVisible();
  expect(cost.getByText('包月（历史按小时）')).toBeVisible();
  expect(cost.getByText('标注员')).toBeVisible();
  expect(cost.getByText('2026-09')).toBeVisible();
  fireEvent.mouseOver(cost.getByText('30.12 元/小时'));
  expect(await screen.findByRole('tooltip')).toHaveTextContent('计算使用原始精度：30.123456 元/小时');
  expect(screen.queryByText('试标阶段产值为0；成本按出勤工时乘岗位小时成本计算。')).not.toBeInTheDocument();
});

it('identifies missing rate people, categories, stage and date and links to project pricing', () => {
  const missing = { code: 'missing:external_rate', message: '缺少外部人员单价' };
  const missingDetail: CalculationDetail = { ...detail, status: 'PARTIAL', rows: [{ ...external, external_rate: null, external_pricing_method: null, external_rate_date: null, external_cost_quantity: null, cost: null, issues: [missing] }], issues: [{ ...missing, count: 1, source_ids: [41], dates: ['2026-10-28'], job_id: null }] };
  const navigate = vi.fn();
  render(<><WeeklyCalculationTables detail={missingDetail} /><WeeklySourceVerification detail={missingDetail} issues={[missing]} navigate={navigate} projectId={3} /></>);
  const verification = within(screen.getByRole('heading', { name: '来源核对' }).closest('section')!);
  expect(verification.getByText('外协甲 · 兼职 · 生产 · 2026-10-28')).toBeVisible();
  fireEvent.click(verification.getByRole('button', { name: '前往项目参数' }));
  expect(navigate).toHaveBeenCalledWith('/projects/3/pricing');
  const cost = costSection();
  const costColumn = cost.getAllByRole('columnheader').findIndex(node => node.textContent === '行成本（元）');
  const cells = within(cost.getByText('外协甲').closest('tr')!).getAllByRole('cell');
  expect(cells[costColumn]).toHaveTextContent('—');
  expect(cells[costColumn]).not.toHaveTextContent('0.00');
});

it('classifies invalid independent methods and ambiguous rates as external cost configuration', () => {
  const reasons: ExplanationReason[] = ['invalid:external_pricing_method', 'ambiguous:external_rate'].map(code => ({ code, message: code, count: 1, dates: [], records: [], record_count: 0, records_note: '', job_id: null, job_status: null, can_view_job: false, job_errors: [] }));
  const groups = groupReasons(reasons);
  expect(groups).toHaveLength(1);
  expect(groups[0].topic).toBe('people');
  expect(groups[0].title).toBe('外部成本方式无效；外部人员费率存在冲突');
  expect(operatingIssueLabel('invalid:external_pricing_method')).toBe('格式无效：外部成本方式');
  expect(operatingIssueLabel('ambiguous:external_rate')).toBe('外部人员费率存在冲突，请核对工作阶段和生效日期');
});
