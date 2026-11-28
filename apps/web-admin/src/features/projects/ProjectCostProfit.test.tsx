import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ProjectCostProfit } from './ProjectCostProfit';
import { PERMISSIONS_CHANGED_EVENT } from './permissions';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
const metric = (value: string | null) => ({ value, complete: value !== null, issues: [], confirmed: true });
const data = {
  project_id: 3, scope: 'all', date_from: '2024-01-01', date_to: '2026-10-28',
  totals: { value: metric('1000'), cost: metric('600'), profit: metric('400'), margin: metric('0.4') },
  components: { internal_cost: metric('200'), external_cost: metric('300'), external_trial_cost: metric('50'), subsidy: metric('70'), extra_cost: metric('30') },
  can_view_details: true, rows: [{ id: 8, work_date: '2026-10-16', employee_no: 'EMP01', person_name: '测试甲', position_name: '训练师', source_kind: 'internal', attendance_hours: '8', hourly_cost: '25', cost_month: '2026-09', amount: '200', trial_cost: '0', source_version: 2, job_id: 5, issues: [] }],
  row_count: 1, offset: 0, limit: 50, missing_week_count: 0, issues: [], computed_at: '2026-10-28T01:00:00Z',
};
const ok = (value: unknown) => ({ data: value, response: new Response() });
beforeEach(() => { get.mockReset(); get.mockResolvedValue(ok(data)); });

async function openPersonnel() {
  fireEvent.click(await screen.findByRole('button', { name: '人员成本明细' }));
  await waitFor(() => expect(screen.getByRole('region', { name: '人员成本明细' })).toBeVisible());
}

async function openSettlement() {
  fireEvent.click(await screen.findByRole('button', { name: '财务结算成本' }));
  await waitFor(() => expect(screen.getByRole('region', { name: '项目付款' })).toBeVisible());
}

it('defaults to all project history and does not send a hidden one-year date cap', async () => {
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await screen.findByText('1,000.00');
  expect(screen.getByText(/2024-01-01/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringContaining('/cost-profit'), expect.objectContaining({ params: { path: { project_id: 3 }, query: { offset: 0, limit: 50 } } }));
  await openPersonnel();
  expect(screen.getByText('测试甲')).toBeInTheDocument();
  expect(screen.queryByText('暂未接入')).not.toBeInTheDocument();
  expect(screen.getByText(/已包含在外部成本中/)).toBeInTheDocument();
});

it('explains an unconfigured output source without labeling empty costs as incomplete data', async () => {
  const emptyMetric = { value: null, complete: false, issues: ['no_records'], confirmed: false };
  const navigate = vi.fn();
  get.mockResolvedValue(ok({
    ...data,
    output_readiness: { source_status: 'UNCONFIGURED', sync_status: 'NOT_SYNCED', latest_job_id: null, latest_sync_at: null, can_manage: true, can_sync: true },
    totals: { value: emptyMetric, cost: emptyMetric, profit: emptyMetric, margin: emptyMetric },
    components: { internal_cost: emptyMetric, external_cost: emptyMetric, subsidy: emptyMetric, extra_cost: emptyMetric },
    rows: [], row_count: 0,
    issues: [{ code: 'no_records', message: '暂无可计算数据，请先配置并同步产出表' }],
  }));
  render(<ProjectCostProfit projectId={3} navigate={navigate} />);
  expect(await screen.findByText('未配置产出表')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '配置产出表' }));
  expect(navigate).toHaveBeenCalledWith('/projects/3/startup/OUTPUT');
  expect(screen.getAllByText('待配置').length).toBeGreaterThan(0);
  expect(screen.queryByText('数据不完整')).not.toBeInTheDocument();
  expect(screen.queryByText('含未确认数据')).not.toBeInTheDocument();
});

it('shows a configured output source waiting for its first sync', async () => {
  const emptyMetric = { value: null, complete: false, issues: ['no_records'], confirmed: false };
  get.mockResolvedValue(ok({
    ...data,
    output_readiness: { source_status: 'CONFIGURED', sync_status: 'NOT_SYNCED', latest_job_id: null, latest_sync_at: null, can_manage: true, can_sync: true },
    totals: { value: emptyMetric, cost: emptyMetric, profit: emptyMetric, margin: emptyMetric },
    components: { internal_cost: emptyMetric, external_cost: emptyMetric, subsidy: emptyMetric, extra_cost: emptyMetric },
    rows: [], row_count: 0,
    issues: [{ code: 'no_records', message: '暂无可计算数据，请先配置并同步产出表' }],
  }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  expect((await screen.findAllByText('待同步')).length).toBeGreaterThan(0);
  expect(screen.getByRole('button', { name: '同步产出' })).toBeVisible();
  expect(screen.queryByText('数据不完整')).not.toBeInTheDocument();
  expect(screen.queryByText('含未确认数据')).not.toBeInTheDocument();
});

it('keeps data quality tags after a successful output sync', async () => {
  get.mockResolvedValue(ok({
    ...data,
    output_readiness: { source_status: 'CONFIGURED', sync_status: 'SUCCEEDED', latest_job_id: 9, latest_sync_at: '2026-10-28T01:00:00Z', can_manage: true, can_sync: true },
    components: { ...data.components, internal_cost: { value: null, complete: false, issues: ['incomplete:internal_cost'], confirmed: true } },
    issues: [{ code: 'incomplete:internal_cost', message: '内部出勤成本不完整，请核对工时和岗位成本标准' }],
  }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  expect(await screen.findByText('数据不完整')).toBeVisible();
  expect(screen.getByText('内部出勤成本不完整，请核对工时和岗位成本标准')).toBeVisible();
});

it('keeps complete components while total cost and profit are unknown', async () => {
  get.mockResolvedValue(ok({ ...data, totals: { ...data.totals, cost: metric(null), profit: metric(null), margin: metric(null) }, issues: [{ code: 'missing:subsidy', message: '缺少本周项目补贴' }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await screen.findByText('缺少本周项目补贴');
  expect(screen.getAllByText('200.00').length).toBeGreaterThan(0);
  expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  expect(screen.queryByText('0.00')).not.toBeInTheDocument();
});

it.each([
  ['2024-01-01', '2026-10-28', '查看已提交周报', '&reportStatus=CONFIRMED'],
  ['2026-10-01', '2026-10-28', '查看经营周报', ''],
])('groups the report action before pricing while preserving navigation for %s to %s', async (start, end, label, suffix) => {
  const navigate = vi.fn();
  get.mockResolvedValue(ok({ ...data, date_from: start, date_to: end }));
  render(<ProjectCostProfit projectId={3} navigate={navigate} />);
  await screen.findByText('1,000.00');
  const actions = within(screen.getByRole('group', { name: '经营操作' }));
  const report = actions.getByRole('button', { name: label });
  const pricing = actions.getByRole('button', { name: '维护经营参数' });
  expect(actions.getAllByRole('button')).toEqual([report, pricing]);
  expect(screen.getAllByRole('button', { name: label })).toHaveLength(1);
  fireEvent.click(pricing);
  expect(navigate).toHaveBeenCalledWith('/projects/3/pricing');
  fireEvent.click(report);
  expect(navigate).toHaveBeenCalledWith('/workbench?tab=reports&start=' + start + '&end=' + end + '&project=3' + suffix);
});

it('clears sensitive rows on permission invalidation and does not keep a denied result', async () => {
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  await screen.findByText('测试甲');
  get.mockResolvedValue({ error: { detail: '无权查看' }, response: new Response(null, { status: 403 }) });
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText('测试甲')).not.toBeInTheDocument());
  expect(screen.queryByText('1,000.00')).not.toBeInTheDocument();
});

it('does not render personnel rates for summary-only access', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [], can_view_details: false, row_count: 0 }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await screen.findByText('1,000.00');
  expect(screen.queryByText('岗位小时成本')).not.toBeInTheDocument();
  expect(screen.queryByText('测试甲')).not.toBeInTheDocument();
});

it.each([
  ['missing_column:output_quantity', '来源表缺少字段：产出量'],
  ['invalid:output_quantity', '格式无效：产出量'],
  ['missing:cost_pricing_method', '缺少人员成本结算方式'],
  ['invalid:cost_pricing_method', '格式无效：人员成本结算方式'],
])('identifies the cost operand needing correction for %s', async (code, message) => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], source_kind: 'external', amount: null, issues: [code] }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const row = (await screen.findByText('测试甲')).closest('tr')!;
  expect(within(row).getByText(message)).toBeVisible();
  expect(within(row).queryByText('存在未识别的数据异常，请查看异常详情')).not.toBeInTheDocument();
});

it.each([
  ['83.125', '83.13 元'],
  ['0', '0.00 元'],
  [null, '— 元'],
])('shows the external trial source amount %s without requesting a rate', async (amount, displayed) => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], source_kind: 'external', cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity: amount, cost_quantity_unit: '元', cost_unit_price: null, additional_trial_cost: '0', amount, issues: amount === null ? ['invalid:trial_cost'] : [] }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const row = within((await screen.findByText('测试甲')).closest('tr')!);
  expect(row.getByText('按来源表试标成本')).toBeVisible();
  expect(row.getByText('来源表试标成本')).toBeVisible();
  expect(row.getByText(displayed)).toBeVisible();
  expect(row.getByText('不适用')).toBeVisible();
  expect(row.queryByText('未配置，待核对')).not.toBeInTheDocument();
  if (amount === null) expect(row.getByText('格式无效：试标成本')).toBeVisible();
});


it('shows training cost in person-days calculated from attendance', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [{
    ...data.rows[0], attendance_hours: '4', cost_pricing_method: null, cost_quantity_field: 'training_days',
    cost_quantity: '0.5', cost_quantity_unit: '人天', cost_unit_price: '80', amount: '40',
  }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const row = within((await screen.findByText('测试甲')).closest('tr')!);
  for (const label of ['按培训人天', '出勤工时', '0.5 人天', '80.00 元/人天', '40.00']) {
    expect(row.getByText(label)).toBeVisible();
  }
});

it('shows actual piecework cost operands independently of attendance hours', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '120', cost_quantity_unit: '件', cost_unit_price: '2', amount: '240' }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const row = (await screen.findByText('测试甲')).closest('tr')!;
  expect(within(row).getByText('产出量')).toBeVisible();
  expect(within(row).getByText('120 件')).toBeVisible();
  expect(within(row).getByText('2.00 元/件')).toBeVisible();
  expect(within(row).getByText('240.00')).toBeVisible();
});


it('includes the separate trial fee in the displayed final line amount without summing it twice', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '12', cost_quantity_unit: '件', cost_unit_price: '2', additional_trial_cost: '5', amount: '29' }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const row = (await screen.findByText('测试甲')).closest('tr')!;
  expect(within(row).getByText('12 件')).toBeVisible();
  expect(within(row).getByText('2.00 元/件')).toBeVisible();
  expect(within(row).getByText('5.00')).toBeVisible();
  expect(within(row).getByText('29.00')).toBeVisible();
  expect(within(row).queryByText('34.00')).not.toBeInTheDocument();
});

it('renders restricted cost and profit as permissions, not unknown or zero monetary data', async () => {
  const hidden={value:null,complete:false,issues:[],confirmed:false,permitted:false};
  get.mockResolvedValue(ok({...data,amount_permissions:{value:true,cost:false,profit:false},totals:{...data.totals,cost:hidden,profit:hidden,margin:hidden},components:{},can_view_details:false,rows:[],row_count:0}));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()}/>);
  expect(await screen.findByText('1,000.00')).toBeVisible();
  expect(screen.getAllByText('无权限')).toHaveLength(3);
  expect(screen.queryByText('数据不完整')).not.toBeInTheDocument();
  expect(screen.queryByText('含未确认数据')).not.toBeInTheDocument();
  expect(screen.queryByText('测试甲')).not.toBeInTheDocument();
});

it('separates pending financial settlement from operating cost and masks unauthorized settlement data', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: { ...metric(null), permitted: true, subtotal: '1234.56', currency: 'CNY', record_count: 2, pending_count: 1, undated_count: 0, undated_amount: '0.00', period_complete: false } }));
  const view = render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openSettlement();
  const settlement = await screen.findByRole('region', { name: '项目付款' });
  expect(screen.getByRole('heading', { name: '财务结算成本' })).toBeVisible();
  expect(screen.getByText('理论成本（元）').parentElement).toHaveTextContent('600.00');
  expect(within(settlement).getAllByText('1,234.56')[0]).toBeVisible();
  expect(within(settlement).getByText('归集处理中')).toBeVisible();
  expect(within(settlement).queryByText('日期缺失')).not.toBeInTheDocument();
  expect(screen.getByText('400.00')).toBeVisible();
  view.unmount();
  get.mockResolvedValue(ok({ ...data, approved_settlement: { ...metric('1234.56'), permitted: false, record_count: 999 } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await screen.findByText('1,000.00');
  expect(screen.queryByText('1,234.56')).not.toBeInTheDocument();
  expect(screen.queryByText('999')).not.toBeInTheDocument();
});

it('shows an empty settlement period without claiming a completed payment', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: {
    ...metric('0.00'), permitted: true, subtotal: '0.00', currency: null,
    record_count: 0, pending_count: 0, undated_count: 0, undated_amount: '0.00', period_complete: true,
  } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openSettlement();
  const settlement = await screen.findByRole('region', { name: '项目付款' });
  expect(within(settlement).getByText('暂无结算')).toBeVisible();
});

it('orders cost sections and lets users independently open both collapsed details without another request', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: {
    ...metric('1234.56'), permitted: true, subtotal: '1234.56', currency: 'CNY',
    record_count: 2, pending_count: 0, undated_count: 0, undated_amount: '0.00', period_complete: true,
  } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const settlementButton = await screen.findByRole('button', { name: '财务结算成本' });
  const personnelButton = screen.getByRole('button', { name: '人员成本明细' });
  const headings = screen.getAllByRole('heading', { level: 3 });
  expect(headings.map(heading => heading.textContent)).toEqual(['成本构成', '财务结算成本', '人员成本明细']);
  expect(within(screen.getByRole('region', { name: '成本构成' })).getByText('内部出勤成本')).toBeVisible();
  expect(settlementButton).toHaveAttribute('aria-expanded', 'false');
  expect(personnelButton).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText('1,234.56')).not.toBeInTheDocument();
  expect(screen.queryByText('测试甲')).not.toBeInTheDocument();

  fireEvent.click(settlementButton);
  await waitFor(() => expect(screen.getAllByText('1,234.56')[0]).toBeVisible());
  expect(personnelButton).toHaveAttribute('aria-expanded', 'false');
  fireEvent.click(personnelButton);
  await waitFor(() => expect(screen.getByText('测试甲')).toBeVisible());
  expect(settlementButton).toHaveAttribute('aria-expanded', 'true');
  fireEvent.click(settlementButton);
  expect(settlementButton).toHaveAttribute('aria-expanded', 'false');
  expect(personnelButton).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByText('测试甲')).toBeVisible();
  expect(get).toHaveBeenCalledTimes(1);
});

it('keeps personnel details expanded after paging and preserves the existing request parameters', async () => {
  get.mockImplementation(async (_path, options) => ok({
    ...data, row_count: 51, offset: options.params.query.offset,
    rows: [{ ...data.rows[0], person_name: options.params.query.offset ? '测试乙' : '测试甲' }],
  }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  expect(screen.getByText('测试甲')).toBeVisible();
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByText('测试乙')).toBeVisible();
  expect(screen.getByRole('button', { name: '人员成本明细' })).toHaveAttribute('aria-expanded', 'true');
  expect(get).toHaveBeenLastCalledWith(expect.stringContaining('/cost-profit'), expect.objectContaining({
    params: { path: { project_id: 3 }, query: { offset: 50, limit: 50 } },
  }));
});
