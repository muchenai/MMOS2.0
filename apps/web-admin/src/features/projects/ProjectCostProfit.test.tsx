import type { ReactElement } from 'react';
import { ConfigProvider } from 'antd';
import { fireEvent, render as renderUi, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ProjectCostProfit } from './ProjectCostProfit';
import { PERMISSIONS_CHANGED_EVENT } from './permissions';

function render(view: ReactElement) {
  return renderUi(<ConfigProvider theme={{ token: { motion: false } }}>{view}</ConfigProvider>);
}

const { get, trend, draw } = vi.hoisted(() => ({ get: vi.fn(), trend: vi.fn(), draw: vi.fn() }));
vi.mock('../operations/OperatingChart', () => ({ OperatingChart: ({ title, option }: { title: string; option: unknown }) => { draw(title, option); return null; } }));
vi.mock('../operations/dashboardApi', () => ({ dashboardApi: { trend } }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
const metric = (value: string | null) => ({ value, complete: value !== null, issues: [], confirmed: true });
const data = {
  project_id: 3, scope: 'all', date_from: '2024-01-01', date_to: '2026-10-28',
  totals: { value: metric('1000'), cost: metric('600'), profit: metric('400'), margin: metric('0.4') },
  components: { internal_cost: metric('200'), external_cost: metric('300'), external_trial_cost: metric('50'), subsidy: metric('70'), extra_cost: metric('30') },
  approved_settlement: { ...metric('0.00'), permitted: true, subtotal: '0.00', record_count: 0, pending_count: 0, undated_count: 0, undated_amount: '0.00', period_complete: true },
  can_view_details: true, rows: [{ id: 8, work_date: '2026-10-16', employee_no: 'EMP01', person_name: '测试甲', position_name: '训练师', source_kind: 'internal', attendance_hours: '8', hourly_cost: '25', cost_month: '2026-09', amount: '200', trial_cost: '0', source_version: 2, job_id: 5, issues: [] }],
  row_count: 1, offset: 0, limit: 50, missing_week_count: 0, issues: [], computed_at: '2026-10-28T01:00:00Z',
};
const ok = (value: unknown) => ({ data: value, response: new Response() });
beforeEach(() => { get.mockReset(); get.mockResolvedValue(ok(data)); trend.mockReset().mockResolvedValue({ points: [] }); });

async function openPersonnel() {
  fireEvent.click(await screen.findByRole('tab', { name: '人员成本明细' }));
  await waitFor(() => expect(screen.getByRole('region', { name: '人员成本明细' })).toBeVisible());
}

async function openDailySource() {
  await openPersonnel();
  fireEvent.click(await screen.findByRole('button', { name: '测试甲' }));
  const daily = within(await screen.findByRole('dialog', { name: '测试甲 · 每日成本' }));
  await waitFor(() => expect(daily.getByText('产出记录 #8')).toBeVisible());
  return within(daily.getByText('产出记录 #8').closest('tr')!);
}

async function openSettlement() {
  fireEvent.click(await screen.findByRole('tab', { name: '财务结算成本' }));
  await waitFor(() => expect(screen.getByRole('region', { name: '项目付款' })).toBeVisible());
}

it('labels a partial cost total and distinguishes pending labels from price review', async () => {
  const issues = [
    { code: 'missing:monthly_cost_label', message: '2 人待补标签，成本未算全' },
    { code: 'missing:monthly_cost_rate', message: '取价待核对' },
  ];
  get.mockResolvedValue(ok({ ...data, pending_cost_label_count: 2, issues,
    totals: { ...data.totals, cost: { ...metric('406.44'), complete: false, issues: issues.map(issue => issue.code) } },
    rows: [{ ...data.rows[0], cost_label: 'QA' }],
  }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const title = await screen.findByText('已算成本（元）');
  expect(within(title.parentElement!).getByText('406.44')).toBeVisible();
  for (const issue of issues) expect(screen.getByText(issue.message)).toBeVisible();
  expect((await openDailySource()).getByText('QA')).toBeVisible();
});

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
  const summary = within(screen.getByRole('region', { name: '期间经营指标' }));
  expect(summary.getAllByText('—').length).toBeGreaterThan(0);
  expect(summary.queryByText('0.00')).not.toBeInTheDocument();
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
  expect(screen.queryByRole('tab', { name: '人员成本明细' })).not.toBeInTheDocument();
  expect(screen.queryByText('岗位小时成本')).not.toBeInTheDocument();
  expect(screen.queryByText('测试甲')).not.toBeInTheDocument();
  expect(screen.getByText('人员成本明细需「查看项目人员成本明细」权限。')).toBeVisible();
});

it.each([
  ['missing_column:output_quantity', '来源表缺少字段：产出量'],
  ['invalid:output_quantity', '格式无效：产出量'],
  ['missing:cost_pricing_method', '缺少人员成本结算方式'],
  ['invalid:cost_pricing_method', '格式无效：人员成本结算方式'],
])('identifies the cost operand needing correction for %s', async (code, message) => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], source_kind: 'external', amount: null, issues: [code] }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const row = await openDailySource();
  expect(row.getByText(message)).toBeVisible();
  expect(row.queryByText('存在未识别的数据异常，请查看异常详情')).not.toBeInTheDocument();
});

it.each([
  ['83.125', '83.13'],
  ['0', '0.00'],
  [null, '—'],
])('shows the external trial source amount %s without requesting a rate', async (amount, displayed) => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], source_kind: 'external', cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity: amount, cost_quantity_unit: '元', cost_unit_price: null, additional_trial_cost: '0', amount, issues: amount === null ? ['invalid:trial_cost'] : [] }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const row = await openDailySource();
  expect(row.getByText('按来源表试标成本')).toBeVisible();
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
  const row = await openDailySource();
  for (const label of ['按培训人天', '4 小时', '80.00 元/人天', '40.00']) {
    expect(row.getByText(label)).toBeVisible();
  }
});

it('shows actual piecework cost operands independently of attendance hours', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '120', cost_quantity_unit: '件', cost_unit_price: '2', amount: '240' }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const row = await openDailySource();
  expect(screen.getByRole('columnheader', { name: '出勤工时' })).toBeVisible();
  expect(screen.queryByRole('columnheader', { name: '来源字段' })).not.toBeInTheDocument();
  expect(row.getByText('8 小时')).toBeVisible();
  expect(row.getByText('2.00 元/件')).toBeVisible();
  expect(row.getByText('240.00')).toBeVisible();
});


it('includes the separate trial fee in the displayed final line amount without summing it twice', async () => {
  get.mockResolvedValue(ok({ ...data, rows: [{ ...data.rows[0], cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '12', cost_quantity_unit: '件', cost_unit_price: '2', additional_trial_cost: '5', amount: '29' }] }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const row = await openDailySource();
  expect(row.getByText('8 小时')).toBeVisible();
  expect(row.getByText('2.00 元/件')).toBeVisible();
  expect(row.getByText('5.00')).toBeVisible();
  expect(row.getByText('29.00')).toBeVisible();
  expect(row.queryByText('34.00')).not.toBeInTheDocument();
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
  expect(screen.getByText('无人员成本明细查看权限。')).toBeVisible();
});

it('separates pending financial settlement from operating cost and masks unauthorized settlement data', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: { ...metric(null), permitted: true, subtotal: '1234.56', currency: 'CNY', record_count: 2, pending_count: 1, undated_count: 0, undated_amount: '0.00', period_complete: false } }));
  const view = render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openSettlement();
  const settlement = await screen.findByRole('region', { name: '项目付款' });
  expect(screen.getByRole('tab', { name: '财务结算成本' })).toBeVisible();
  expect(screen.getByText('理论成本（元）').parentElement).toHaveTextContent('600.00');
  expect(within(settlement).getByText('1,234.56').parentElement).toHaveTextContent('1,234.56 CNY');
  expect(within(settlement).getByText('归集处理中')).toBeVisible();
  expect(within(settlement).queryByText('日期缺失')).not.toBeInTheDocument();
  expect(screen.getByText('400.00')).toBeVisible();
  view.unmount();
  get.mockResolvedValue(ok({ ...data, approved_settlement: { ...metric('1234.56'), permitted: false, record_count: 999 } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await screen.findByText('1,000.00');
  expect(screen.queryByText('1,234.56')).not.toBeInTheDocument();
  expect(screen.queryByText('999')).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '财务结算成本' })).not.toBeInTheDocument();
  expect(screen.getByRole('tab', { name: '人员产值明细' })).toHaveAttribute('aria-selected', 'true');
});

it('shows the settlement currency alongside each known amount without converting it', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: {
    ...data.approved_settlement, value: '1234.56', subtotal: '1234.56', currency: 'USD',
    record_count: 2, undated_count: 1, undated_amount: '12.34', period_complete: false,
  } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openSettlement();
  const payment = within(screen.getByRole('region', { name: '项目付款' }));
  const totals = payment.getAllByText('1,234.56');
  expect(totals).toHaveLength(2);
  for (const total of totals) expect(total.parentElement).toHaveTextContent('1,234.56 USD');
  expect(payment.getByText('12.34').parentElement).toHaveTextContent('12.34 USD');
});

it('keeps mixed currencies under review even with a pending record and presents no total', async () => {
  get.mockResolvedValue(ok({ ...data, approved_settlement: {
    ...data.approved_settlement, ...metric(null), issues: ['incompatible:approval_cost_currency'],
    subtotal: null, currency: null, record_count: 2, pending_count: 1, period_complete: false, undated_amount: null,
  } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openSettlement();
  const payment = within(screen.getByRole('region', { name: '项目付款' }));
  expect(payment.getAllByText('待核对')).toHaveLength(2);
  expect(payment.queryByText('归集处理中')).not.toBeInTheDocument();
  expect(payment.getAllByText('—')).toHaveLength(3);
  expect(payment.queryByText(/CNY|USD|0\.00/)).not.toBeInTheDocument();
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

it('defaults to finance and switches between the ordered detail tabs', async () => {
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  const finance = await screen.findByRole('tab', { name: '财务结算成本' });
  const value = screen.getByRole('tab', { name: '人员产值明细' });
  const cost = screen.getByRole('tab', { name: '人员成本明细' });
  expect(screen.getAllByRole('tab')).toEqual([finance, value, cost]);
  expect(finance).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByRole('region', { name: '项目付款' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '测试甲' })).not.toBeInTheDocument();
  fireEvent.click(value);
  expect(await screen.findByText(/超过 13 个业务周/)).toBeVisible();
  expect(screen.queryByRole('region', { name: '项目付款' })).not.toBeInTheDocument();
  fireEvent.click(cost);
  expect(await screen.findByRole('button', { name: '测试甲' })).toBeVisible();
  fireEvent.click(finance);
  expect(screen.getByRole('region', { name: '项目付款' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '测试甲' })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});

it('combines all cost pages before showing person and day totals', async () => {
  get.mockImplementation(async (_path, options) => {
    const offset = options.params.query.offset;
    const rows = Array.from({ length: offset ? 1 : 50 }, (_, i) => ({
      ...data.rows[0], id: i + offset, work_date: offset ? '2026-10-17' : '2026-10-16', amount: '1.125',
    }));
    return ok({ ...data, rows, offset, row_count: 51 });
  });
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  expect(await screen.findByText('57.38')).toBeVisible();
  expect(screen.getByRole('columnheader', { name: '人员类型' })).toBeVisible();
  expect(screen.getByRole('cell', { name: '内部' })).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '测试甲' }));
  const daily = within(await screen.findByRole('dialog'));
  await waitFor(() => expect(daily.getByText('2026-10-17')).toBeVisible());
  expect(daily.getAllByText('1.13')).toHaveLength(10);
  expect(get).toHaveBeenLastCalledWith(expect.stringContaining('/cost-profit'), expect.objectContaining({
    params: { path: { project_id: 3 }, query: { offset: 50, limit: 100 } },
  }));
});

it.each(["计件", "计时", "包时", "包天", "包月"])("uses the correct output value column for %s", async method => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/cost-profit")) return ok({ ...data, date_from: "2026-10-01", date_to: "2026-10-01" });
    if (path.endsWith("/reports")) return ok({ total: method === "计件" ? 1 : 0, items: method === "计件" ? [{ project_id: 7, id: 8, week_start: "2026-09-25" }] : [] });
    return ok({ calculation_detail: { pricing_method: method, rows: [{ source_id: 1, source_kind: "external", person_name: "测试乙", date: "2026-10-01", quantity: "51", settlement_hours: "3.5" }] } });
  });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectCostProfit projectId={7} navigate={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("tab", { name: "人员产值明细" }));
  expect(screen.queryByRole("button", { name: "查看产值明细" })).not.toBeInTheDocument();
  expect(await screen.findByRole('cell', { name: '外部' })).toBeVisible();
  fireEvent.click(await screen.findByRole("button", { name: "测试乙" }));
  const dialog = within(await screen.findByRole("dialog"));
  const piecework = method === "计件";
  await waitFor(() => expect(dialog.getByRole("columnheader", { name: piecework ? "有效产量" : "结算工时" })).toBeVisible());
  expect(dialog.getByRole("cell", { name: piecework ? "51" : "3.5" })).toBeVisible();
});

it('scopes the trend and inline personnel value lines to the displayed project and period', async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/cost-profit')) return ok({ ...data, date_from: '2026-11-18', date_to: '2026-11-19',
      totals: { ...data.totals, value: metric('160') },
      daily: [{ day: '2026-11-18', value: '160', cost: '32', profit: '128' }, { day: '2026-11-19', value: '0', cost: null, profit: null }],
    });
    if (path.endsWith('/reports')) return ok({ items: [], total: 0 });
    return ok({ calculation_detail: { pricing_method: '计件', rows: [
      { source_id: 1, date: '2026-11-17', person_name: '范围外' },
      { source_id: 2, date: '2026-11-19', person_name: '范围内', quantity: '51', unit_price: '5', value: '240.57' },
    ] } });
  });
  render(<ProjectCostProfit projectId={13} navigate={vi.fn()} />);
  const details = await screen.findByRole('tab', { name: '人员产值明细' });
  await waitFor(() => expect(draw).toHaveBeenCalledWith('每日产值、理论成本与利润趋势', expect.objectContaining({
    xAxis: expect.objectContaining({ data: ['2026-11-18', '2026-11-19'] }),
    series: [expect.objectContaining({ data: ['160', '0'] }), expect.objectContaining({ data: ['32', null] }), expect.objectContaining({ data: ['128', null] })],
  })));
  expect(trend).not.toHaveBeenCalled();
  expect(get.mock.calls.some(([path]) => path.endsWith('/reports'))).toBe(false);
  fireEvent.click(details);
  await waitFor(() => expect(screen.getByText('240.57')).toBeVisible());
  expect(screen.getByText('范围内')).toBeVisible();
  expect(screen.queryByText('范围外')).not.toBeInTheDocument();
});

it('includes both submitted and unsubmitted weeks and distinguishes unallocated value from zero', async () => {
  const line = { employee_no: 'A1', person_name: '林清', source_kind: 'internal' };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/cost-profit')) return ok({ ...data, date_from: '2026-11-19', date_to: '2026-11-23' });
    if (path.endsWith('/reports')) return ok({ total: 1, items: [{ id: 2, project_id: 3, week_start: '2026-11-20' }] });
    if (path.endsWith('/reports/{report_id}')) return ok({ checked_quantity: '506', calculation_detail: { rows: [
      { ...line, source_id: 3, date: '2026-11-23', value: null },
    ] } });
    return ok({ calculation_detail: { rows: [
      { ...line, source_id: 1, date: '2026-11-19', value: '10.145' },
      { ...line, source_id: 2, date: '2026-11-19', value: '10.145' },
      { ...line, source_id: 4, employee_no: 'A2', date: '2026-11-19', value: '0' },
    ] } });
  });
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '人员产值明细' }));
  const subtotal = await screen.findByText('20.29（已知小计）');
  fireEvent.click(within(subtotal.closest('tr')!).getByRole('button', { name: '林清' }));
  const daily = within(await screen.findByRole('dialog'));
  await waitFor(() => expect(daily.getAllByText('10.15')[0]).toBeVisible());
  expect(within(daily.getByText('2026-11-23').closest('tr')!).getAllByText('—').at(-1)).toBeVisible();
  expect(screen.getByText(/周级金额未分摊到个人/)).toBeInTheDocument();
});

it('stops large period loads before paging costs or looking up weekly reports', async () => {
  get.mockResolvedValue(ok({ ...data, row_count: 2001 }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  expect(await screen.findByText(/超过 2,000 条成本记录/)).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '人员产值明细' }));
  expect(await screen.findByText(/超过 13 个业务周/)).toBeVisible();
  expect(get).toHaveBeenCalledTimes(1);
});

it('reuses weekly value data for two cost dialogs and the value panel', async () => {
  const rows = [data.rows[0], { ...data.rows[0], id: 9, person_name: '测试乙', employee_no: 'EMP02' }];
  get.mockImplementation(async path => {
    if (path.endsWith('/cost-profit')) return ok({ ...data, rows, row_count: 2, date_from: '2026-10-16', date_to: '2026-10-16' });
    if (path.endsWith('/reports')) return ok({ items: [], total: 0 });
    return ok({ calculation_detail: { rows: rows.map(row => ({ ...row, source_id: row.id, date: row.work_date, value: '210' })) } });
  });
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  for (const row of rows) {
    fireEvent.click(await screen.findByRole('button', { name: row.person_name }));
    const dialog = within(await screen.findByRole('dialog'));
    fireEvent.click(dialog.getByRole('tab', { name: '产值与成本对比' }));
    const comparison = await dialog.findByRole('tabpanel', { name: '产值与成本对比' });
    await within(comparison).findByRole('region', { name: '人员每日经营趋势' }, { timeout: 5000 });
    fireEvent.click(dialog.getByRole('button', { name: /close|关闭/i }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  }
  fireEvent.click(screen.getByRole('tab', { name: '人员产值明细' }));
  expect((await screen.findAllByText('210.00')).length).toBe(2);
  expect(get).toHaveBeenCalledTimes(3);
});

it('keeps same-name records without an employee number separate and never pairs them by record ID', async () => {
  const rows = [8, 9].map(id => ({ ...data.rows[0], id, employee_no: '  ' }));
  get.mockResolvedValue(ok({ ...data, rows, row_count: 2 }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  expect(await screen.findAllByText('未关联员工编号')).toHaveLength(2);
  fireEvent.click(screen.getAllByRole('button', { name: '测试甲' })[0]);
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.click(dialog.getByRole('tab', { name: '产值与成本对比' }));
  expect(await dialog.findByText('未关联员工编号，无法匹配个人产值和成本')).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});

it('merges external worker rows by external subject ID, shows EXT code, separates same-name subjects, and enables comparison', async () => {
  const costRows = [
    { ...data.rows[0], id: 21, work_date: '2026-10-16', employee_no: '', external_subject_id: 963, external_subject_code: 'EXT0000000963', person_name: '杜言', position_name: null, source_kind: 'external', amount: '32' },
    { ...data.rows[0], id: 22, work_date: '2026-10-17', employee_no: '', external_subject_id: 963, external_subject_code: 'EXT0000000963', person_name: '杜言', position_name: null, source_kind: 'external', amount: '48' },
    { ...data.rows[0], id: 23, work_date: '2026-10-16', employee_no: '', external_subject_id: 964, external_subject_code: 'EXT0000000964', person_name: '杜言', position_name: null, source_kind: 'external', amount: '10' },
  ];
  get.mockImplementation(async path => {
    if (path.endsWith('/cost-profit')) return ok({ ...data, rows: costRows, row_count: 3, date_from: '2026-10-16', date_to: '2026-10-17' });
    if (path.endsWith('/reports')) return ok({ items: [], total: 0 });
    return ok({ calculation_detail: { pricing_method: '包时', rows: [
      { source_id: 21, date: '2026-10-16', employee_no: '', external_subject_id: 963, external_subject_code: 'EXT0000000963', person_name: '杜言', position_name: null, source_kind: 'external', value: '100' },
      { source_id: 22, date: '2026-10-17', employee_no: '', external_subject_id: 963, external_subject_code: 'EXT0000000963', person_name: '杜言', position_name: null, source_kind: 'external', value: '120' },
      { source_id: 23, date: '2026-10-16', employee_no: '', external_subject_id: 964, external_subject_code: 'EXT0000000964', person_name: '杜言', position_name: null, source_kind: 'external', value: '50' },
    ] } });
  });
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  await openPersonnel();
  const extA = await screen.findByText('EXT0000000963');
  const extB = screen.getByText('EXT0000000964');
  expect(screen.queryByText('未关联员工编号')).not.toBeInTheDocument();
  expect(within(extA.closest('tr')!).getByText('2')).toBeVisible();
  expect(within(extA.closest('tr')!).getByText('80.00')).toBeVisible();
  expect(within(extB.closest('tr')!).getByText('1')).toBeVisible();
  expect(within(extB.closest('tr')!).getByText('10.00')).toBeVisible();

  fireEvent.click(within(extA.closest('tr')!).getByRole('button', { name: '杜言' }));
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.click(dialog.getByRole('tab', { name: '产值与成本对比' }));
  const comparison = await dialog.findByRole('tabpanel', { name: '产值与成本对比' });
  await within(comparison).findByRole('region', { name: '人员每日经营趋势' }, { timeout: 5000 });
  expect(dialog.queryByText('未关联员工编号，无法匹配个人产值和成本')).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: /close|关闭/i }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

  fireEvent.click(screen.getByRole('tab', { name: '人员产值明细' }));
  const valuePanel = within(await screen.findByRole('tabpanel', { name: '人员产值明细' }));
  const valExtA = await valuePanel.findByText('EXT0000000963');
  expect(within(valExtA.closest('tr')!).getByText('2')).toBeVisible();
  expect(within(valExtA.closest('tr')!).getByText('220.00')).toBeVisible();
  expect(within(valuePanel.getByText('EXT0000000964').closest('tr')!).getByText('50.00')).toBeVisible();
});

it('shows approved income separately from invoiced value and company-borne actual cost', async () => {
  get.mockResolvedValue(ok({ ...data, actual: {
    acceptance_net: metric('2000'), invoiced_net: metric('1500'), cost: metric('800'),
    company_borne_cost: metric('200'), profit: metric('1200'),
  } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('tab', { name: '期间真实利润' }));
  const panel = within(await screen.findByRole('region', { name: '期间真实利润' }));
  expect(panel.getByText('1,200.00')).toBeVisible();
  expect(panel.getByText('1,500.00')).toBeVisible();
  expect(panel.getByText('公司承担成本')).toBeVisible();
});

it('marks deferred pricing without hiding known costs or displaying zero revenue', async () => {
  const deferred = { ...metric(null), issues: ['missing:deferred_quote'] };
  get.mockResolvedValue(ok({ ...data, totals: { ...data.totals, value: deferred, profit: deferred } }));
  render(<ProjectCostProfit projectId={3} navigate={vi.fn()} />);
  expect(await screen.findAllByText('待补报价')).toHaveLength(2);
  expect(screen.getByText('600.00')).toBeVisible();
  expect(screen.queryByRole('tab', { name: '期间真实利润' })).not.toBeInTheDocument();
});
