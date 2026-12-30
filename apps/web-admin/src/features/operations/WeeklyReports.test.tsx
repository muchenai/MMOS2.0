import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import type { PropsWithChildren } from 'react';
import { AppProviders as ApplicationProviders } from '../../app/AppProviders';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import WeeklyReportDetail from './WeeklyReportDetail';
import WeeklyReportList from './WeeklyReportList';
import WeeklyReportPreview from './WeeklyReportPreview';

function AppProviders({ children }: PropsWithChildren) {
  // jsdom does not play the modal entrance animation.
  return <ApplicationProviders><ConfigProvider theme={{ token: { motion: false } }}>{children}</ConfigProvider></ApplicationProviders>;
}

const mocks = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn(), create: vi.fn(), update: vi.fn(), comment: vi.fn() }));
vi.mock('./reportApi', () => ({ reportApi: mocks }));
const outputMocks = vi.hoisted(() => ({ job: vi.fn() }));
vi.mock('../output/api', () => ({ outputApi: outputMocks }));
const previewMocks = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn() }));
vi.mock('./previewApi', () => ({ previewApi: previewMocks }));
const report = {
  inclusion_reasons: [], scope_issues: [],
  id: 1, project_id: 7, project_name: '甲项目', project_code: 'P07', pm_id: 3, pm_name: '张经理',
  week_start: '2026-10-23', week_end: '2026-10-29', first_submitted_at: '2026-10-26T08:00:00Z', updated_at: '2026-10-26T08:00:00Z',
  version: 1, comment_version: 0, checked_quantity: '12.3400000000001', subsidy: '0', extra_cost: '2.5', deviation: '无偏差', measures: '持续核对',
  plan_quantity: null, staffing_plan: '', remarks: '', pmo_comment: '', can_edit: true, can_comment: false,
  confirmation_status: 'CONFIRMED', calculation_status: 'PENDING', computed_at: null, input_version: 1, calculated_version: 0, baseline_version: 'MMOS1.0-WEEKLY-20261023-V1',
  automatic_quantity: null, output_value: null, total_cost: null, profit: null, profit_margin: null,
  quantity_unit: '件', reference_unit: '件', issues: [{ code: 'missing:price', message: '缺少报价' }], audit: [], metrics: [], lookups: {}, financial_summary: null,
};

it.each([['NOT_REQUIRED', '本周无需填报'], ['RECONCILIATION_REQUIRED', '来源待核对']])('does not label %s source-only preview as an overdue report', async (status, label) => {
  previewMocks.detail.mockResolvedValue({ ...report, id: null, first_submitted_at: null, confirmation_status: status, calculation_status: 'PREVIEW', warnings: [], issues: [], can_create: false });
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText(label, { exact: true })).toBeVisible();
  expect(screen.getByRole('article')).toHaveClass('erp-sticky-list');
  expect(screen.queryByText('本项目周尚未提交')).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: '周补充' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '填写周报' })).not.toBeInTheDocument();
});

it('backfills the displayed historical week and explains inclusion without changing the week', async () => {
  previewMocks.detail.mockResolvedValue({ ...report, id: null, first_submitted_at: null,
    confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', warnings: [],
    can_create: true, is_backfill: true, inclusion_reasons: ['本周结束', '本周有试标记录'],
    scope_issues: [{ code: 'output_after_pause_or_end', message: '暂停或结束后仍有产出记录，已保留数据，请核对业务日期。' }],
  });
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={navigate} /></AppProviders>);
  expect(await screen.findByText('本周结束')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '填写周报' }));
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '补录试标周' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '核对源表' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ project_id: 7, week_start: '2026-10-23' })));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/workbench/reports/1', { replace: true }));
});

beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  window.history.replaceState({}, '', '/');
  outputMocks.job.mockRejectedValue(new ApiError(403, '无权读取产出任务'));
  mocks.detail.mockResolvedValue(report);
  mocks.list.mockResolvedValue({ items: [report], total: 21 });
  mocks.update.mockResolvedValue({ ...report, version: 2 });
  mocks.create.mockResolvedValue(report);
  mocks.comment.mockResolvedValue({ ...report, pmo_comment: '关注进度', comment_version: 1 });
  previewMocks.list.mockResolvedValue({ items: [], total: 0 });
  previewMocks.detail.mockResolvedValue({ ...report, id: null, project_name: '未交项目', first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, warnings: [] });
});

it('uses one search toolbar and sticky header for all reports', async () => {
  render(<WeeklyReportList navigate={vi.fn()} />);
  const section = screen.getByRole('region', { name: '详细周报' });
  const header = await within(section).findByRole('columnheader', { name: '业务周' });
  expect(header.closest('.ant-table-sticky-holder')).toBeInTheDocument();
  expect(within(section).getByRole('columnheader', { name: '理论成本（元）' })).toBeVisible();
  expect(within(section).getByText('原单整周成本')).toBeVisible();
  expect(screen.getAllByRole('textbox')).toHaveLength(1);
  expect(within(section).getByLabelText('搜索周报项目').closest('[data-sticky-layer]')?.parentElement).toBe(section);
});

it('labels manager-period costs with the actual visible dates in the list and detail', async () => {
  const message = '筛选范围小计（2026-10-23 至 2026-10-24、2026-10-28 至 2026-10-29）';
  const scoped = { ...report, total_cost: '25', issues: [{ code: 'manager_period_subtotal', message }] };
  mocks.list.mockResolvedValue({ items: [scoped], total: 1 });
  mocks.detail.mockResolvedValue(scoped);
  const list = render(<WeeklyReportList navigate={vi.fn()} />);
  const cell = (await screen.findByText(message)).closest('td');
  expect(cell).toHaveTextContent('25.00');
  expect(screen.queryByText('原单整周成本')).not.toBeInTheDocument();
  list.unmount();
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText(message)).toBeVisible();
  expect(screen.getByText('范围内理论成本（元）').parentElement).toHaveTextContent('25.00');
  expect(screen.queryByText('原单整周理论成本（元）')).not.toBeInTheDocument();
});

it('preserves blank inputs and exact numeric strings on submit', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.getByLabelText('核对有效量（选填）')).toHaveValue('');
  expect(screen.getByLabelText('项目补贴（元）')).toHaveValue('');
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await screen.findByText('请填写关键偏差，无偏差也请说明');
  expect(mocks.create).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('核对有效量（选填）'), { target: { value: '12.3400000000001' } });
  fireEvent.change(screen.getByLabelText('项目补贴（元）'), { target: { value: '0' } });
  fireEvent.change(screen.getByLabelText('额外成本（元）'), { target: { value: '2.5' } });
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ checked_quantity: '12.3400000000001', subsidy: '0', extra_cost: '2.5', plan_quantity: null })));
});

it('rejects negative numbers and scientific notation in weekly supplement numeric inputs', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('核对有效量（选填）'), { target: { value: '1e5' } });
  fireEvent.change(screen.getByLabelText('额外成本（元）'), { target: { value: '-2.5' } });
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  expect((await screen.findAllByText('请输入非负十进制数值')).length).toBeGreaterThanOrEqual(2);
  expect(mocks.create).not.toHaveBeenCalled();
});

it('clears the 409 conflict alert after reading the latest version and formats dates consistently', async () => {
  mocks.update.mockRejectedValueOnce(new ApiError(409, '周报已被修改'));
  mocks.detail.mockResolvedValueOnce({ ...report, version: 2 });
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.getByText('2026-10-26 16:00')).toBeInTheDocument();
  expect(screen.queryByText(/2026\/10\/26/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('补充备注'), { target: { value: '保留我的输入' } });
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await screen.findByText(/周报已被修改/);
  fireEvent.click(screen.getByRole('button', { name: '读取最新版本并保留输入' }));
  await waitFor(() => expect(screen.queryByText(/周报已被修改/)).not.toBeInTheDocument());
  expect(screen.getByLabelText('补充备注')).toHaveValue('保留我的输入');
});

it('sends the explicit current business week when creating from a project selection', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} weekStart="2026-10-23" onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ project_id: 7, week_start: '2026-10-23', idempotency_key: expect.any(String) })));
});

it('keeps conflict edits and sends only changed fields without clearing optional values', async () => {
  mocks.update.mockRejectedValue(new ApiError(409, '周报已被修改'));
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('补充备注'), { target: { value: '保留我的输入' } });
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await screen.findByText(/周报已被修改/);
  expect(screen.getByLabelText('补充备注')).toHaveValue('保留我的输入');
  expect(mocks.update).toHaveBeenCalledWith(1, { version: 1, remarks: '保留我的输入' });
});

it('keeps the same creation idempotency key after a failed network attempt', async () => {
  mocks.create.mockRejectedValueOnce(new Error('网络中断'));
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  for (const [label, value] of [['核对有效量（选填）', '1'], ['项目补贴（元）', '0'], ['额外成本（元）', '0'], ['关键偏差', '无'], ['应对措施', '持续关注']]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await screen.findByText('网络中断');
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledTimes(2));
  expect(mocks.create.mock.calls[0][0].idempotency_key).toBe(mocks.create.mock.calls[1][0].idempotency_key);
});

it('closes the editor immediately when permissions change', async () => {
  const close = vi.fn();
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={close} onSaved={vi.fn()} /></AppProviders>);
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(close).toHaveBeenCalledOnce();
});

it('can open the creation dialog on LAN HTTP without randomUUID', async () => {
  const original = Object.getOwnPropertyDescriptor(crypto, 'randomUUID');
  Object.defineProperty(crypto, 'randomUUID', { configurable: true, value: undefined });
  try {
    render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
    await waitFor(() => expect(screen.getByLabelText('核对有效量（选填）')).toBeVisible());
  } finally {
    if (original) Object.defineProperty(crypto, 'randomUUID', original);
    else Reflect.deleteProperty(crypto, 'randomUUID');
  }
});

it('shows five detail groups and unknown values without granting write actions to finance', async () => {
  mocks.detail.mockResolvedValue({ ...report, can_edit: false, can_comment: false });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  for (const name of ['计费与成本', '内部岗位与出勤', '周补充']) expect(screen.getByRole('heading', { name })).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '财务与记录' }));
  for (const name of ['开票与回款', '操作记录']) expect(screen.getByRole('heading', { name })).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '来源与核对' }));
  expect(screen.queryByRole('button', { name: '修改周报' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '保存批注' })).not.toBeInTheDocument();
  expect(screen.getByText('缺少报价')).toBeInTheDocument();
  expect(screen.queryByText('0.00%')).not.toBeInTheDocument();
});

it('keeps the overview compact and opens source issues and cumulative finance on demand', async () => {
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole('tab', { name: '周报概览' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByRole('article')).toHaveClass('erp-sticky-list');
  expect(screen.getByText(/业务周：/).closest('[data-sticky-layer]')).toContainElement(screen.getByText('已提交'));
  expect(screen.getByRole('tablist')).toHaveAttribute('data-sticky-layer');
  const metrics = screen.getByLabelText('本周经营指标');
  expect(metrics.closest('[data-sticky-layer]')).toBeNull();
  expect(within(metrics).getByText('原单整周理论成本（元）')).toBeVisible();
  expect(screen.queryByRole('heading', { name: '产值明细' })).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: '操作记录' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '待核对 1 项' }));
  expect(await screen.findByText('缺少报价')).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '财务与记录' }));
  expect(await screen.findByText('项目累计财务汇总，不限于本周。')).toBeVisible();
  expect(screen.queryByText('计算基线')).not.toBeInTheDocument();
});

it('retains an unsaved comment across tabs and keeps refresh paused until cancelled', async () => {
  mocks.detail.mockResolvedValue({ ...report, can_comment: true });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '编辑批注' }));
  fireEvent.change(screen.getByLabelText('PMO批注'), { target: { value: '尚未保存的批注' } });
  fireEvent.click(screen.getByRole('tab', { name: '计算明细' }));
  expect(screen.getByRole('button', { name: /刷\s*新/ })).toBeDisabled();
  fireEvent.click(screen.getByRole('tab', { name: '周报概览' }));
  expect(screen.getByLabelText('PMO批注')).toHaveValue('尚未保存的批注');
  fireEvent.click(screen.getByRole('button', { name: '取消编辑' }));
  expect(screen.getByRole('button', { name: /刷\s*新/ })).toBeEnabled();
  expect(mocks.comment).not.toHaveBeenCalled();
});

it('saves PMO comment with its independent version', async () => {
  mocks.detail.mockResolvedValue({ ...report, can_comment: true, comment_version: 3 });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '编辑批注' }));
  fireEvent.change(await screen.findByLabelText('PMO批注'), { target: { value: '关注进度' } });
  fireEvent.click(screen.getByRole('button', { name: '保存批注' }));
  await waitFor(() => expect(mocks.comment).toHaveBeenCalledWith(1, { version: 3, comment: '关注进度' }));
  expect(mocks.update).not.toHaveBeenCalled();
});

it('keeps a saved comment and its new version when the follow-up refresh fails', async () => {
  mocks.detail.mockResolvedValueOnce({ ...report, can_comment: true, pmo_comment: '原批注', comment_version: 3 }).mockRejectedValue(new Error('网络中断'));
  mocks.comment.mockResolvedValue({ ...report, can_comment: true, pmo_comment: '已保存的新批注', comment_version: 4 });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '编辑批注' }));
  fireEvent.change(screen.getByLabelText('PMO批注'), { target: { value: '已保存的新批注' } });
  fireEvent.click(screen.getByRole('button', { name: '保存批注' }));
  await screen.findByText('刷新失败，当前保留上次成功结果');
  expect(screen.getByText('已保存的新批注')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '编辑批注' }));
  expect(screen.getByLabelText('PMO批注')).toHaveValue('已保存的新批注');
  fireEvent.change(screen.getByLabelText('PMO批注'), { target: { value: '继续修改' } });
  fireEvent.click(screen.getByRole('button', { name: '保存批注' }));
  await waitFor(() => expect(mocks.comment).toHaveBeenLastCalledWith(1, { version: 4, comment: '继续修改' }));
});

it('keeps a second comment draft when the first save refresh returns after editing resumes', async () => {
  let releaseRefresh!: (value: typeof report) => void;
  const refresh = new Promise<typeof report>(resolve => { releaseRefresh = resolve; });
  mocks.detail.mockResolvedValueOnce({ ...report, can_comment: true, comment_version: 0 })
    .mockImplementationOnce(() => refresh);
  mocks.comment.mockResolvedValue({ ...report, can_comment: true, pmo_comment: 'A', comment_version: 1 });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '编辑批注' }));
  fireEvent.change(screen.getByLabelText('PMO批注'), { target: { value: 'A' } });
  fireEvent.click(screen.getByRole('button', { name: '保存批注' }));
  await waitFor(() => expect(mocks.detail).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByRole('button', { name: '编辑批注' }));
  fireEvent.change(screen.getByLabelText('PMO批注'), { target: { value: 'B' } });
  releaseRefresh({ ...report, project_name: '刷新后的项目', can_comment: true, pmo_comment: 'A', comment_version: 1 });
  await screen.findByText('刷新后的项目');
  expect(screen.getByLabelText('PMO批注')).toHaveValue('B');
});

it('requests server pagination and project filters and hides unauthorized editing', async () => {
  mocks.list.mockResolvedValue({ items: [{ ...report, can_edit: false }], total: 21 });
  const countChanged = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} projectId={7} start="2026-10-23" end="2026-10-29" onCountChanged={countChanged} /></AppProviders>);
  await screen.findByText('甲项目');
  await waitFor(() => expect(countChanged).toHaveBeenLastCalledWith(21));
  expect(mocks.list).toHaveBeenCalledWith(expect.objectContaining({ project_id: 7, offset: 0, limit: 20 }), expect.any(AbortSignal));
  expect(screen.queryByRole('button', { name: '修改周报' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 20 }), expect.any(AbortSignal)));
});

it('includes unsubmitted weeks by default and switches submitted status filters on the server', async () => {
  mocks.list.mockResolvedValue({ items: [report], total: 1 });
  previewMocks.list.mockResolvedValue({ items: [{ ...report, id: null, project_id: 8, project_name: '未交项目', first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, inclusion_reasons: ['本周有试标记录'], warnings: [] }], total: 1 });
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={navigate} /></AppProviders>);
  await screen.findByText('未交项目');
  const previewRow = screen.getByText('未交项目').closest('tr')!;
  expect(previewRow.closest('tbody')).toBe(screen.getByText('甲项目').closest('tbody'));
  expect(screen.queryByText('本周有试标记录')).not.toBeInTheDocument();
  vi.useFakeTimers();
  try {
    fireEvent.mouseEnter(within(previewRow).getByText('未提交'));
    await act(() => vi.advanceTimersByTimeAsync(499));
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByRole('tooltip')).toHaveTextContent('本周有试标记录');
  } finally { vi.useRealTimers(); }
  fireEvent.click(screen.getByRole('radio', { name: '已提交' }));
  await screen.findByText('甲项目');
  expect(screen.queryByText('未交项目')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('radio', { name: '未提交' }));
  await screen.findByText('未交项目');
  expect(screen.queryByText('甲项目')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '详情' }));
  expect(navigate).toHaveBeenCalledWith('/workbench/projects/8/weeks/2026-10-23');
  fireEvent.click(screen.getByText('数据或计算异常'));
  await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ has_issues: true }), expect.any(AbortSignal)));
});

it('opens the shared form from eligible list rows and keeps other previews view-only', async () => {
  const preview = { ...report, id: null, project_id: 8, week_start: '2026-10-16', week_end: '2026-10-22', project_name: '可填项目', confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: true };
  mocks.list.mockResolvedValue({ items: [report], total: 1 });
  const previews = [preview, { ...preview, project_id: 9, project_name: '只读项目', can_create: false },
    { ...preview, project_id: 10, project_name: '无需填报项目', confirmation_status: 'NOT_REQUIRED' },
    { ...preview, project_id: 11, project_name: '来源待核对项目', confirmation_status: 'RECONCILIATION_REQUIRED' }];
  previewMocks.list.mockResolvedValue({ items: previews, total: previews.length });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('可填项目');
  expect(screen.getAllByRole('button', { name: '详情' })).toHaveLength(5);
  expect(screen.getAllByRole('button', { name: '填写周报' })).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: '修改周报' }));
  const editDialog = await screen.findByRole('dialog', { name: '修改周报' });
  expect(editDialog.closest('.ant-modal-centered')).toBeInTheDocument();
  const edit = within(editDialog);
  await waitFor(() => expect(edit.getByRole('button', { name: '保存修改' })).toBeVisible());
  fireEvent.click(edit.getByRole('button', { name: /取\s*消/ }));
  fireEvent.click(screen.getByRole('button', { name: '填写周报' }));
  const createDialog = await screen.findByRole('dialog', { name: '填写周报' });
  expect(createDialog.closest('.ant-modal-centered')).toBeInTheDocument();
  const create = within(createDialog);
  fireEvent.change(create.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(create.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(create.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ project_id: 8, week_start: '2026-10-16' })));
  expect(mocks.update).not.toHaveBeenCalled();
});

it('pages a single week with unsubmitted rows first and no history toggles', async () => {
  const submitted = Array.from({ length: 19 }, (_, i) => ({ ...report, id: i + 1, project_id: i + 1, project_name: `已交项目${i + 1}` }));
  const previews = Array.from({ length: 4 }, (_, i) => ({ ...report, id: null, project_id: i + 100, project_name: `未交项目${i + 1}`, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW' }));
  mocks.list.mockImplementation(({ offset, limit }) => Promise.resolve({ items: submitted.slice(offset, offset + limit), total: submitted.length }));
  previewMocks.list.mockImplementation(({ offset, limit }) => Promise.resolve({ items: previews.slice(offset, offset + limit), total: previews.length }));
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} start="2026-10-23" end="2026-10-29" /></AppProviders>);
  await screen.findByText('已交项目16');
  const body = screen.getByText('未交项目1').closest('tbody')!;
  expect(within(body).getAllByRole('row')[0]).toHaveTextContent('未交项目1');
  expect(screen.queryByRole('button', { name: /历史/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  await screen.findByText('已交项目19');
  expect(screen.queryByText('已交项目16')).not.toBeInTheDocument();
  expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 16 }), expect.any(AbortSignal));
});

it('folds earlier project weeks, flags historical submissions and keeps history actions tied to their week', async () => {
  const older = { ...report, id: 2, week_start: '2026-10-09', week_end: '2026-10-15' };
  const pending = { ...report, id: null, week_start: '2026-10-16', week_end: '2026-10-22', pm_id: 10, pm_name: '周经理', confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: true };
  mocks.list.mockResolvedValue({ items: [older, report], total: 2 });
  previewMocks.list.mockResolvedValue({ items: [pending], total: 1 });
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={navigate} /></AppProviders>);
  const history = await screen.findByRole('button', { name: /历史 2 周.*1 份未提交/ });
  expect(history).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText('2026-10-09')).not.toBeInTheDocument();
  fireEvent.click(history);
  expect(screen.getByText('2026-10-09').closest('tr')!.cells[0].textContent).toBe('');
  const historyRow = screen.getByText('当周 PM：周经理').closest('tr')!;
  expect(historyRow).toHaveTextContent('2026-10-16');
  fireEvent.click(within(historyRow).getByRole('button', { name: '详情' }));
  expect(navigate).toHaveBeenCalledWith('/workbench/projects/7/weeks/2026-10-16');
  fireEvent.click(screen.getByRole('radio', { name: '已提交' }));
  expect(await screen.findByRole('button', { name: '历史 1 周' })).toHaveAttribute('aria-expanded', 'false');
  fireEvent.click(screen.getByRole('radio', { name: '未提交' }));
  expect(await screen.findByText('2026-10-16')).toBeVisible();
  expect(screen.queryByRole('button', { name: /历史/ })).not.toBeInTheDocument();
});

it('finds historical weeks on later API pages before paginating projects', async () => {
  const projects = Array.from({ length: 100 }, (_, i) => ({ ...report, project_id: i + 1, project_name: `项目${i + 1}`, id: i + 1 }));
  const records = [...projects, { ...projects[0], id: 101, week_start: '2026-10-16', week_end: '2026-10-22' }];
  mocks.list.mockImplementation(({ offset, limit }) => Promise.resolve({ items: records.slice(offset, offset + limit), total: records.length }));
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  const project = (await screen.findByText('项目1')).closest('tr')!;
  fireEvent.click(within(project).getByRole('button', { name: /历史 1 周/ }));
  expect(await screen.findByText('2026-10-16')).toBeVisible();
  expect(mocks.list).toHaveBeenCalledWith(expect.objectContaining({ offset: 100 }), expect.any(AbortSignal));
  expect(screen.getByText('共 100 个项目')).toBeVisible();
});

it('preserves a successful report on transient refresh failure but clears it on access denial', async () => {
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  mocks.detail.mockRejectedValueOnce(new Error('网络中断'));
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  await screen.findByText('刷新失败，当前保留上次成功结果');
  expect(screen.getByText('甲项目')).toBeVisible();
  mocks.detail.mockRejectedValueOnce(new ApiError(403, '权限已撤销'));
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(screen.queryByText('甲项目')).not.toBeInTheDocument());
});

it('does not show previous filter results after a new query fails', async () => {
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  mocks.list.mockRejectedValue(new Error('新筛选失败'));
  fireEvent.change(screen.getByLabelText('搜索周报项目'), { target: { value: '另一项目' } });
  await screen.findByText('新筛选失败');
  expect(screen.queryByText('甲项目')).not.toBeInTheDocument();
});

it('allows a different report after access denial without reusing the denied report data', async () => {
  mocks.detail.mockRejectedValueOnce(new ApiError(403, '没有权限'));
  const view = render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('当前无权访问或记录不存在，已清除页面资料。');
  mocks.detail.mockResolvedValue({ ...report, id: 2, project_name: '新授权项目' });
  view.rerender(<AppProviders><WeeklyReportDetail id={2} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('新授权项目');
  expect(mocks.detail).toHaveBeenLastCalledWith(2, expect.any(AbortSignal));
});

it('persists optional columns for the session while keeping project week and actions visible', async () => {
  const view = render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  expect(screen.queryByRole('columnheader', { name: '项目补贴（元）' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '显示列' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: '项目补贴（元）' }));
  fireEvent.click(screen.getByRole('checkbox', { name: '关键偏差' }));
  expect(screen.getByRole('columnheader', { name: '项目补贴（元）' })).toBeVisible();
  expect(screen.queryByRole('columnheader', { name: '关键偏差' })).not.toBeInTheDocument();
  view.unmount();
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  expect(screen.getByRole('columnheader', { name: '项目补贴（元）' })).toBeVisible();
  expect(screen.queryByRole('columnheader', { name: '关键偏差' })).not.toBeInTheDocument();
  expect(within(screen.getByRole('region', { name: '详细周报' })).getByRole('columnheader', { name: '项目 / PM' })).toBeVisible();
  expect(screen.getAllByRole('columnheader', { name: '业务周' })).toHaveLength(1);
  expect(screen.getByRole('button', { name: '详情' })).toBeVisible();
});

it('does not restore cleared project and manager filters from an old browser URL', async () => {
  history.replaceState({}, '', '/?project=999&pm=888&start=2020-01-01');
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={navigate} /></AppProviders>);
  await screen.findByText('甲项目');
  fireEvent.click(screen.getByRole('button', { name: '详情' }));
  const saved = JSON.parse(sessionStorage.getItem('mmos:operating-report-return')!);
  const query = new URLSearchParams(saved.query);
  expect(query.has('project')).toBe(false);
  expect(query.has('pm')).toBe(false);
  expect(query.has('start')).toBe(false);
  history.replaceState({}, '', '/');
  sessionStorage.removeItem('mmos:operating-report-return');
});

it('shows historical unsubmitted preview without fabricating a submission or enabling backfill', async () => {
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2025-01-03" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('未交项目');
  expect(screen.getByText('本项目周尚未提交')).toBeVisible();
  expect(screen.queryByRole('button', { name: '填写周报' })).not.toBeInTheDocument();
});

const partialCalculation = {
  status: 'PARTIAL', cutoff: '2026-10-28', pricing_method: 'HOURLY', source_url: 'https://example.feishu.cn/base/source', latest_sync_id: 17, latest_sync_status: 'PARTIAL',
  metrics: [
    { key: 'automatic_quantity', label: '自动参考量', unit: '小时', value: null, subtotal: '294', complete: false, known_count: 47, missing_count: 14, issues: [{ code: 'settlement', message: '缺少结算工时' }] },
    { key: 'value', label: '产值', unit: '元', value: null, subtotal: '5547.169811', complete: false, known_count: 47, missing_count: 14, issues: [{ code: 'settlement', message: '缺少结算工时' }] },
    { key: 'internal_cost', label: '内部成本', unit: '元', value: null, subtotal: '14608.818125', complete: false, known_count: 48, missing_count: 13, issues: [{ code: 'attendance', message: '缺少出勤工时' }] },
    { key: 'cost', label: '成本', unit: '元', value: null, subtotal: '14608.818125', complete: false, known_count: 48, missing_count: 15, issues: [{ code: 'fees', message: '周费用未确认' }] },
    { key: 'profit', label: '利润', unit: '元', value: null, subtotal: '-9061.648314', complete: false, known_count: 0, missing_count: 15, issues: [] },
    { key: 'margin', label: '利润率', unit: '%', value: null, subtotal: '-1.6336', complete: false, known_count: 0, missing_count: 15, issues: [] },
  ],
  rows: [{ source_id: 61, job_id: 17, date: '2026-10-28', employee_no: 'E001', person_name: '测试成员', source_kind: 'INTERNAL', position_name: '标注员', work_type: 'production', attendance_hours: null, settlement_hours: '6', effective_quantity: null, quantity: null, unit_price: '20', hourly_cost: '30', value: '113.207547', cost: null, issues: [{ code: 'attendance', message: '缺少出勤工时' }] }],
  issues: [
    { code: 'attendance', message: '缺少出勤工时', count: 13, source_ids: [61], dates: ['2026-10-28'], job_id: 17 },
    { code: 'settlement', message: '缺少结算工时', count: 14, source_ids: [62], dates: ['2026-10-27', '2026-10-28'], job_id: 17 },
  ],
};

it('sets fees to exact zero only after explicit confirmation without submitting or filling other fields', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.getByLabelText('项目补贴（元）')).toHaveValue('');
  expect(screen.getByLabelText('额外成本（元）')).toHaveValue('');
  fireEvent.click(screen.getByRole('button', { name: '确认无补贴' }));
  expect(screen.getByLabelText('项目补贴（元）')).toHaveValue('0');
  expect(screen.getByLabelText('额外成本（元）')).toHaveValue('');
  fireEvent.click(screen.getByRole('button', { name: '确认无额外成本' }));
  expect(screen.getByLabelText('额外成本（元）')).toHaveValue('0');
  expect(screen.getByLabelText('核对有效量（选填）')).toHaveValue('');
  expect(mocks.create).not.toHaveBeenCalled();
});

it.each([
  ['SUCCEEDED', false, ['已提交']],
  ['COMPLETE', false, ['已提交']],
  ['RUNNING', false, ['已提交', '更新中']],
  ['PENDING', false, ['已提交', '更新中']],
  ['RUNNING', true, ['已提交', '需核对']],
  ['FAILED', true, ['已提交', '结果未更新']],
] as const)('limits list badges for %s with issues=%s', async (status, withIssues, labels) => {
  mocks.list.mockResolvedValue({ items: [{ ...report, calculation_status: status, issues: withIssues ? report.issues : [], calculation_detail: null }], total: 1 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  const row = (await screen.findByRole('button', { name: '甲项目' })).closest('tr')!;
  const cell = within(row).getByText('已提交').closest('td')!;
  expect(cell.textContent).toBe(labels.join(''));
});

it('shows known list subtotals and missing counts separately from complete profit', async () => {
  mocks.list.mockResolvedValue({ items: [{ ...report, calculation_detail: partialCalculation }], total: 1 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('5,547.17');
  const row = screen.getByText('甲项目').closest('tr')!;
  expect(within(row).getByText('14,608.82')).toBeVisible();
  expect(within(row).getAllByText(/已知小计/).length).toBeGreaterThan(0);
  expect(within(row).getAllByText(/缺14项/).length).toBeGreaterThan(0);
  expect(within(row).getByText('已提交')).toBeVisible();
  expect(within(row).getByText('需核对')).toBeVisible();
  expect(screen.queryByText('-9,061.65')).not.toBeInTheDocument();
  expect(screen.queryByText('-163.36%')).not.toBeInTheDocument();
});

it('groups detail provenance and exposes actionable dates without repeating financial cascades', async () => {
  mocks.detail.mockResolvedValue({ ...report, calculation_detail: partialCalculation });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole('heading', { name: '周补充' })).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '计算明细' }));
  for (const name of ['产值明细', '成本明细']) expect(await screen.findByRole('heading', { name })).toBeVisible();
  expect(screen.getAllByText('测试成员')).toHaveLength(2);
  fireEvent.click(screen.getByRole('tab', { name: '来源与核对' }));
  expect(screen.getByText('缺少出勤工时 · 13项')).toBeVisible();
  expect(screen.getByText('2026-10-27、2026-10-28')).toBeVisible();
  expect(screen.getByRole('link', { name: '打开来源表' })).toHaveAttribute('href', 'https://example.feishu.cn/base/source');
});

it('keeps preview unsubmitted while showing known values and no incomplete profit', async () => {
  previewMocks.detail.mockResolvedValue({ ...report, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, warnings: [], calculation_detail: partialCalculation });
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('5,547.17');
  expect(screen.getByText('本项目周尚未提交')).toBeVisible();
  expect(screen.queryByText('-9,061.65')).not.toBeInTheDocument();
  expect(screen.queryByText(/2026\/10\/26/)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '提交周报' })).not.toBeInTheDocument();
});

it('renders verified zero amounts and margin without treating null legacy values as zero', async () => {
  const calculation = { ...partialCalculation, status: 'COMPLETE', rows: [], issues: [], metrics: partialCalculation.metrics.map(metric => ({ ...metric, value: '0', subtotal: '0', complete: true, missing_count: 0, issues: [] })) };
  mocks.list.mockResolvedValue({ items: [{ ...report, calculation_detail: calculation }, { ...report, id: 2, project_id: 8, project_name: '旧版空值' }], total: 2 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('旧版空值');
  const zeroRow = screen.getByText('甲项目').closest('tr')!;
  expect(within(zeroRow).getAllByText('0.00')).toHaveLength(3);
  expect(within(zeroRow).getByText('0%')).toBeVisible();
  const legacyRow = screen.getByText('旧版空值').closest('tr')!;
  expect(within(legacyRow).queryByText('0.00')).not.toBeInTheDocument();
  expect(screen.queryByText(/NaN|undefined/)).not.toBeInTheDocument();
});

it('offers only an authorized latest sync task and revokes its link when permissions change', async () => {
  outputMocks.job.mockResolvedValue({ job: { id: 17 }, errors: [], error_count: 0 });
  mocks.detail.mockResolvedValue({ ...report, calculation_detail: partialCalculation });
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportDetail id={1} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '来源与核对' }));
  fireEvent.click(await screen.findByRole('button', { name: '查看同步任务 #17' }));
  expect(navigate).toHaveBeenCalledWith('/outputs/jobs/17');
  outputMocks.job.mockRejectedValue(new ApiError(403, '权限已撤销'));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole('button', { name: '查看同步任务 #17' })).not.toBeInTheDocument());
  expect(await screen.findByText('甲项目')).toBeVisible();
});

it('keeps authorized report detail when its raw sync task is forbidden', async () => {
  mocks.detail.mockResolvedValue({ ...report, calculation_detail: partialCalculation });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '来源与核对' }));
  expect(await screen.findByText('同步任务 #17')).toBeVisible();
  expect(screen.queryByRole('button', { name: '查看同步任务 #17' })).not.toBeInTheDocument();
  expect(screen.getByText('甲项目')).toBeVisible();
});

it('preserves nonblocking source warnings alongside detail without repeating an existing issue', async () => {
  previewMocks.detail.mockResolvedValue({ ...report, id: null, first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, calculation_detail: partialCalculation, warnings: [{ code: 'intern', message: '线上实习生尚无目标数据' }, { code: 'attendance', message: '缺少出勤工时' }] });
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('线上实习生尚无目标数据')).toBeVisible();
  expect(screen.getByText('缺少出勤工时 · 13项')).toBeVisible();
  const source = screen.getByRole('heading', { name: '来源核对' }).closest('section')!;
  expect(within(source).queryByText('缺少出勤工时', { exact: true })).not.toBeInTheDocument();
});

it.each(['submitted', 'preview'])('shows known staffing days with missing count in %s detail', async mode => {
  const fixture = { ...report, can_create: false, warnings: [], metrics: [{ key: 'full_time_days', label: '全职岗位出勤', section: 'staffing', unit: '人天', value: null, complete: false, issues: ['缺少出勤工时'] }], calculation_detail: { ...partialCalculation, metrics: [...partialCalculation.metrics, { key: 'full_time_days', label: '全职岗位出勤', unit: '人天', value: null, subtotal: '41.625', complete: false, known_count: 48, missing_count: 13, issues: [{ code: 'attendance', message: '缺少出勤工时' }] }] } };
  mocks.detail.mockResolvedValue(fixture);
  previewMocks.detail.mockResolvedValue({ ...fixture, id: null, first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW' });
  render(<AppProviders>{mode === 'submitted' ? <WeeklyReportDetail id={1} navigate={vi.fn()} /> : <WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} />}</AppProviders>);
  expect(await screen.findByText('41.625')).toBeVisible();
  const staffing = screen.getByRole('heading', { name: '内部岗位与出勤' }).closest('section')!;
  expect(within(staffing).getByText('已知小计 · 缺13项')).toBeVisible();
});

it('keeps preview subtotal context in the creation drawer without treating preview as submitted input', async () => {
  previewMocks.detail.mockResolvedValue({ ...report, id: null, first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: true, warnings: [], calculation_detail: partialCalculation });
  render(<AppProviders><WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '填写周报' }));
  const drawer = screen.getByRole('dialog');
  await waitFor(() => expect(within(drawer).getByText('294')).toBeVisible());
  expect(within(drawer).getByText('数据不完整')).toBeVisible();
  expect(within(drawer).getByLabelText('核对有效量（选填）')).toHaveValue('');
  expect(within(drawer).getByLabelText('项目补贴（元）')).toHaveValue('');
  expect(within(drawer).queryByText('首次提交')).not.toBeInTheDocument();
  expect(mocks.create).not.toHaveBeenCalled();
});

it.each([['计件', '有效产量（件）'], ['包时', '结算工时（小时）'], ['包天', '结算工时（小时）'], ['包月', '结算工时（小时）']])('labels value operands using backend pricing method %s', async (pricingMethod, header) => {
  mocks.detail.mockResolvedValue({ ...report, lookups: { pricing_method: pricingMethod }, calculation_detail: { ...partialCalculation, pricing_method: pricingMethod } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '计算明细' }));
  expect(await screen.findByRole('columnheader', { name: header })).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '周报概览' }));
  expect(screen.getByText(pricingMethod)).toBeVisible();
});

it('shows the cost standard effective month and the exact hourly cost behind a rounded display', async () => {
  mocks.detail.mockResolvedValue({ ...report, calculation_detail: { ...partialCalculation, rows: [{ ...partialCalculation.rows[0], attendance_hours: '6', hourly_cost: '30.123456', cost_pricing_method: '包时', cost_quantity_field: 'attendance_hours', cost_quantity: '6', cost_quantity_unit: '小时', cost_unit_price: '30.123456', cost: '180.740736', cost_effective_month: '2026-09' }] } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '计算明细' }));
  expect(await screen.findByRole('columnheader', { name: '成本生效月份' })).toBeVisible();
  const cost = screen.getByRole('heading', { name: '成本明细' }).closest('section')!;
  expect(within(cost).getByText('2026-09')).toBeVisible();
  expect(within(cost).getByText('180.74')).toBeVisible();
  fireEvent.mouseOver(within(cost).getByText('30.12 元/小时'));
  expect(await screen.findByRole('tooltip')).toHaveTextContent('计算使用原始精度：30.123456 元/小时');
});

it('keeps the personnel column fixed while scrolling the cost detail table', async () => {
  const rows = [
    partialCalculation.rows[0],
    { ...partialCalculation.rows[0], source_id: 62, employee_no: 'E002', person_name: '第二成员', cost: '208.58' },
  ];
  mocks.detail.mockResolvedValue({ ...report, calculation_status: 'SUCCEEDED', calculation_detail: { ...partialCalculation, rows } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '计算明细' }));
  const cost = (await screen.findByRole('heading', { name: '成本明细' })).closest('section')!;
  const personnelCell = within(cost).getByText('第二成员', { exact: true }).closest('td');
  const amountCell = within(within(cost).getByText('第二成员', { exact: true }).closest('tr')!).getByText('208.58').closest('td');
  expect(personnelCell).toHaveClass('ant-table-cell-fix', 'ant-table-cell-fix-start');
  expect(amountCell).toHaveClass('ant-table-cell-fix', 'ant-table-cell-fix-end');
});


it.each(['submitted', 'preview'])('groups daily attendance by actual HR position in %s detail', async mode => {
  const positions = [
    { position_name: '代理PM', person_count: 1, attendance_hours: '12', attendance_days: '1.5', known_count: 2, missing_count: 0, complete: true, issues: [] },
    { position_name: '项目助理', person_count: 2, attendance_hours: '8', attendance_days: '1', known_count: 1, missing_count: 1, complete: false, issues: [{ code: 'missing:attendance_hours', message: '缺少出勤工时' }] },
  ];
  const fixture = { ...report, can_create: false, warnings: [], metrics: [{ key: 'assistant_days', label: '项目助理出勤', section: 'staffing', unit: '人天', value: '2.5', complete: true, issues: [] }], calculation_detail: { ...partialCalculation, position_attendance: positions } };
  mocks.detail.mockResolvedValue(fixture);
  previewMocks.detail.mockResolvedValue({ ...fixture, id: null, first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW' });
  render(<AppProviders>{mode === 'submitted' ? <WeeklyReportDetail id={1} navigate={vi.fn()} /> : <WeeklyReportPreview projectId={7} weekStart="2026-10-23" navigate={vi.fn()} />}</AppProviders>);
  const position = await screen.findByText('代理PM', { exact: true });
  const staffing = position.closest('section')!;
  expect(within(staffing).getByText('项目助理', { exact: true })).toBeVisible();
  expect(within(staffing).getByText('1.5', { exact: true })).toBeVisible();
  expect(within(staffing).getByText('已知小计 · 缺1条')).toBeVisible();
  expect(within(staffing).queryByText('项目助理出勤')).not.toBeInTheDocument();
  expect(within(staffing).queryByText('2.5')).not.toBeInTheDocument();
});


it('saves blank weekly numbers as automatic quantity and zero charges', async () => {
  mocks.create.mockResolvedValue(report);
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ checked_quantity: '', subsidy: '0', extra_cost: '0' })));
});


it('keeps monthly system hours distinct from manual person-months and uses an explicit manual zero', async () => {
  mocks.detail.mockResolvedValue({ ...report, automatic_quantity: '160', checked_quantity: '0', reference_unit: '小时', quantity_unit: '人月', calculation_status: 'SUCCEEDED', calculation_detail: { ...partialCalculation, pricing_method: '包月', metrics: [] } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('本周产值采用：人工核定 0 人月')).toBeVisible();
  expect(screen.getByText('160').closest('span.weekly-billing-value')).toHaveTextContent('160 小时');
  expect(screen.getByText('来源：结算工时')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '修改周报' }));
  await waitFor(() => expect(screen.getByText('人工核定单位：人月；系统统计单位：小时。')).toBeVisible());
  const input = screen.getByLabelText('核对有效量（选填）');
  fireEvent.change(input, { target: { value: '' } });
  await waitFor(() => expect(within(screen.getByRole('dialog')).getByText('本周产值采用：系统统计 160 小时')).toBeVisible());
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, { version: 1, checked_quantity: '' }));
});

it('shows independent piecework and hourly cost operands even when customer pricing is piecework', async () => {
  const row = partialCalculation.rows[0];
  mocks.detail.mockResolvedValue({ ...report, checked_quantity: '95', automatic_quantity: '100', calculation_detail: { ...partialCalculation, pricing_method: '计件', rows: [
    { ...row, person_name: '按件人员', attendance_hours: '8', effective_quantity: '100', quantity: '100', output_quantity: '120', cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '120', cost_quantity_unit: '件', cost_unit_price: '2', cost: '240' },
    { ...row, source_id: 62, person_name: '按时人员', attendance_hours: '8', cost_pricing_method: '包时', cost_quantity_field: 'attendance_hours', cost_quantity: '8', cost_quantity_unit: '小时', cost_unit_price: '30', cost: '240' },
  ] } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '计算明细' }));
  await screen.findByRole('heading', { name: '成本明细' });
  const cost = screen.getByRole('heading', { name: '成本明细' }).closest('section')!;
  const piece = within(cost).getByText('按件人员').closest('tr')!;
  const hourly = within(cost).getByText('按时人员').closest('tr')!;
  expect(within(piece).getByText('产出量')).toBeVisible();
  expect(within(piece).getByText('120 件')).toBeVisible();
  expect(within(piece).getByText('2.00 元/件')).toBeVisible();
  expect(within(hourly).getByText('出勤工时')).toBeVisible();
  expect(within(hourly).getByText('8 小时')).toBeVisible();
  expect(within(hourly).getByText('30.00 元/小时')).toBeVisible();
  expect(within(cost).queryByText('95 件')).not.toBeInTheDocument();
});

it('shows blank manual quantity as system fallback and labels list values with billing units', async () => {
  mocks.list.mockResolvedValue({ items: [{ ...report, automatic_quantity: '80', checked_quantity: null, reference_unit: '小时', quantity_unit: '小时' }], total: 1 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  const row = (await screen.findByText('甲项目')).closest('tr')!;
  expect(within(row).getByText('80').closest('td')).toHaveTextContent('80 小时');
  const quantity = within(row).getByText('未填写');
  expect(quantity).toBeVisible();
  expect(screen.queryByText('采用系统统计')).not.toBeInTheDocument();
  vi.useFakeTimers();
  try {
    fireEvent.mouseEnter(quantity);
    await act(() => vi.advanceTimersByTimeAsync(499));
    expect(screen.queryByText('采用系统统计')).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByRole('tooltip')).toHaveTextContent('采用系统统计');
  } finally {
    vi.useRealTimers();
  }
});

it('keeps trial value at zero regardless of manual billable quantity', async () => {
  mocks.detail.mockResolvedValue({ ...report, checked_quantity: '99', reference_unit: '小时', quantity_unit: '小时', calculation_detail: { ...partialCalculation, trial_only: true } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('本周产值采用：试标产值固定为 0')).toBeVisible();
  expect(screen.queryByText('本周产值采用：人工核定 99 小时')).not.toBeInTheDocument();
});

it('does not show zero revenue while a deferred quotation is missing', async () => {
  const pending = { code: 'missing:deferred_quote', message: '待补报价（暂未核算产值）' };
  mocks.detail.mockResolvedValue({ ...report, output_value: null, profit: null, calculation_detail: {
    ...partialCalculation, trial_only: false, cost_only: true, pricing_method: null, metrics: [], issues: [pending],
  } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('本周产值采用：待补报价（暂未核算产值）')).toBeVisible();
  expect(screen.queryByText(/尚未报价，产值为/)).not.toBeInTheDocument();
});

it('keeps unquoted revenue at zero while manual quantity changes and identifies attendance as reference', async () => {
  mocks.detail.mockResolvedValue({ ...report, checked_quantity: '99', automatic_quantity: '8', reference_unit: '小时', quantity_unit: '小时', calculation_detail: { ...partialCalculation, trial_only: false, cost_only: true, pricing_method: null, metrics: [] } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('本周产值采用：尚未报价，产值为 0')).toBeVisible();
  expect(screen.getByText('来源：出勤工时 · 产值为0')).toBeVisible();
  expect(screen.queryByText('用于本周产值')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '修改周报' }));
  fireEvent.change(screen.getByLabelText('核对有效量（选填）'), { target: { value: '20' } });
  const drawer = within(screen.getByRole('dialog'));
  await waitFor(() => expect(drawer.getByText('本周产值采用：尚未报价，产值为 0')).toBeVisible());
  expect(drawer.queryByText(/填写后优先用于本周产值/)).not.toBeInTheDocument();
});


it('saves explicit zero as manual quantity without changing weekly cost inputs', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('核对有效量（选填）'), { target: { value: '0' } });
  await waitFor(() => expect(screen.getByText('本周产值采用：人工核定 0')).toBeVisible());
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, { version: 1, checked_quantity: '0' }));
});


it('shows additional trial fees already included in line cost and distinguishes missing rates from legacy results', async () => {
  const row = partialCalculation.rows[0];
  mocks.detail.mockResolvedValue({ ...report, calculation_detail: { ...partialCalculation, rows: [
    { ...row, person_name: '附加试标费用人员', cost_pricing_method: '计件', cost_quantity_field: 'output_quantity', cost_quantity: '12', cost_quantity_unit: '件', cost_unit_price: '2', additional_trial_cost: '5', cost: '29' },
    { ...row, source_id: 62, person_name: '未配费率人员', cost_pricing_method: null, additional_trial_cost: '0' },
    { ...row, source_id: 63, person_name: '旧结果人员' },
  ] } });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '计算明细' }));
  const cost = (await screen.findByRole('heading', { name: '成本明细' })).closest('section')!;
  const feeRow = within(cost).getByText('附加试标费用人员').closest('tr')!;
  expect(within(feeRow).getByText('12 件')).toBeVisible();
  expect(within(feeRow).getByText('2.00 元/件')).toBeVisible();
  expect(within(feeRow).getByText('5.00')).toBeVisible();
  expect(within(feeRow).getByText('29.00')).toBeVisible();
  expect(within(cost).getByRole('columnheader', { name: '附加试标费用（已含）' })).toBeVisible();
  expect(within(within(cost).getByText('未配费率人员').closest('tr')!).getByText('未配置，待核对')).toBeVisible();
  expect(within(within(cost).getByText('旧结果人员').closest('tr')!).getByText('未记录，待重算')).toBeVisible();
});

it('omits hidden cost inputs instead of overwriting them during report edits', async () => {
  const masked = { ...report, amount_permissions: { value: true, cost: false, profit: false }, subsidy: null, extra_cost: null };
  mocks.update.mockResolvedValue(masked);
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={masked} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.queryByLabelText('项目补贴（元）')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('额外成本（元）')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '只修改业务说明' } });
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalled());
  const body = mocks.update.mock.calls[0][1];
  expect(body).toMatchObject({ deviation: '只修改业务说明' });
  expect(body).not.toHaveProperty('subsidy');
  expect(body).not.toHaveProperty('extra_cost');
});

it('omits unpermitted cost inputs when creating directly from a project selection', async () => {
  mocks.create.mockResolvedValue(report);
  render(<AppProviders><WeeklySupplementDrawer projectId={7} amountPermissions={{value:true,cost:false,profit:false}} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.queryByLabelText('项目补贴（元）')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '保持' } });
  fireEvent.click(screen.getByRole('button', { name: '提交周报' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalled());
  expect(mocks.create.mock.calls[0][0]).not.toHaveProperty('subsidy');
  expect(mocks.create.mock.calls[0][0]).not.toHaveProperty('extra_cost');
});

it('shows permission denial instead of missing-cost warnings or retained monetary values', async () => {
  const denied = { value: false, cost: false, profit: false };
  mocks.detail.mockResolvedValue({ ...report, amount_permissions: denied, output_value:'98765', total_cost:'87654', profit:'11111', profit_margin:'.11', subsidy:null, extra_cost:null, issues:[], calculation_detail:{...partialCalculation, amount_permissions:denied, issues:[]} });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect((await screen.findAllByText('无权限')).length).toBeGreaterThanOrEqual(4);
  expect(screen.queryByText('98,765.00')).not.toBeInTheDocument();
  expect(screen.queryByText('87,654.00')).not.toBeInTheDocument();
  expect(screen.queryByText('需核对')).not.toBeInTheDocument();
  expect(screen.queryByText('数据不完整')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', {name:'计算明细'}));
  expect(await screen.findByText('无产值查看权限')).toBeVisible();
  expect(within(screen.getByRole('tabpanel', {name:'计算明细'})).getByText('无成本查看权限')).toBeVisible();
});

it('keeps standalone profit visible but hides margin without value permission', async () => {
  mocks.detail.mockResolvedValue({ ...report, amount_permissions: {value:false,cost:false,profit:true}, profit:'123', profit_margin:'.4', issues:[] });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('123.00')).toBeVisible();
  const metrics = within(screen.getByLabelText('本周经营指标'));
  expect(screen.queryByText('40.00%')).not.toBeInTheDocument();
  expect(metrics.getAllByText('无权限')).toHaveLength(3);
});

it.each([[true, false], [false, true], [true, true]])('separates quote visibility (%s) from output value (%s) in weekly prices and line items', async (canViewQuote, canViewValue) => {
  const amounts = { value: canViewValue, cost: false, profit: false };
  mocks.detail.mockResolvedValue({
    ...report,
    can_view_quote: canViewQuote,
    amount_permissions: amounts,
    lookups: { unit_price: '71.25' },
    metrics: [{ key: 'formula_price', label: '用于计算的价格', value: '72.50', section: 'operating', unit: '元', complete: true, issues: [] }],
    calculation_detail: {
      ...partialCalculation, can_view_quote: canViewQuote, amount_permissions: amounts,
      rows: [{ ...partialCalculation.rows[0], unit_price: '82.75', value: '918.45' }],
    },
  });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('报价单价（元）');
  for (const value of ['71.25', '72.50']) {
    if (canViewQuote) expect(screen.getByText(value)).toBeVisible();
    else expect(screen.queryByText(value)).not.toBeInTheDocument();
  }
  fireEvent.click(screen.getByRole('tab', { name: '计算明细' }));
  const tables = within(screen.getByRole('tabpanel', { name: '计算明细' }));
  if (canViewQuote) {
    expect(tables.getByText('82.75')).toBeVisible();
  } else {
    expect(tables.queryByText('82.75')).not.toBeInTheDocument();
  }
  if (canViewQuote && canViewValue) expect(tables.getByText('918.45')).toBeVisible();
  else expect(tables.queryByText('918.45')).not.toBeInTheDocument();
});

it('syncs reportStatus in URL on mode change so changing top-level scope never reverts to stale URL mode', async () => {
  window.history.replaceState({}, '', '/?tab=reports&reportStatus=CONFIRMED');
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/">
        <WeeklyReportList navigate={vi.fn()} projectId={7} start="2026-10-23" end="2026-10-29" />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText('甲项目');
  expect(screen.getByRole('heading', { name: '已提交周报' })).toBeVisible();
  fireEvent.click(screen.getByRole('radio', { name: '未提交' }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('reportStatus')).toBe('UNSUBMITTED'));
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/">
        <WeeklyReportList navigate={vi.fn()} projectId={8} start="2026-10-23" end="2026-10-29" />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(screen.getByRole('heading', { name: '未提交周报' })).toBeVisible());
  fireEvent.click(screen.getByRole('button', { name: '清除条件' }));
  await waitFor(() => expect(screen.getByRole('heading', { name: '全部周报' })).toBeVisible());
  expect(new URLSearchParams(window.location.search).get('reportStatus')).toBeNull();
});

it('returns from weekly report detail and preview to their real navigation origin and persists active detail tab', async () => {
  const navigate = vi.fn();
  window.history.replaceState({}, '', '/todos?todo_category=OPERATING');
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/todos">
        <div />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  window.history.replaceState({}, '', '/workbench/reports/1');
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/workbench/reports/1" previousLocation="/todos?todo_category=OPERATING">
        <WeeklyReportDetail id={1} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText('甲项目');
  fireEvent.click(screen.getByRole('tab', { name: '财务与记录' }));
  expect(screen.getByRole('tab', { name: '财务与记录' })).toHaveAttribute('aria-selected', 'true');
  fireEvent.click(screen.getByRole('button', { name: '返回待办中心' }));
  expect(navigate).toHaveBeenCalledWith('/todos?todo_category=OPERATING');
  view.unmount();

  // Remounting report #1 restores the persisted sub-tab.
  render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/workbench/reports/1">
        <WeeklyReportDetail id={1} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole('tab', { name: '财务与记录' })).toHaveAttribute('aria-selected', 'true');
});

it('renders pure dash without unit suffixes for empty quantities and ignores whitespace-only search', async () => {
  mocks.list.mockResolvedValue({ items: [{ ...report, automatic_quantity: null, reference_unit: '小时', quantity_unit: '小时' }], total: 1 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  const row = (await screen.findByText('甲项目')).closest('tr')!;
  expect(row.textContent).not.toContain('— 小时');
  const initialCalls = mocks.list.mock.calls.length;
  vi.useFakeTimers();
  try {
    fireEvent.change(screen.getByLabelText('搜索周报项目'), { target: { value: '   ' } });
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(mocks.list).toHaveBeenCalledTimes(initialCalls);
    expect(screen.queryByRole('button', { name: '清除条件' })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('搜索周报项目'), { target: { value: '  甲' } });
    fireEvent.change(screen.getByLabelText('搜索周报项目'), { target: { value: '  甲项目  ' } });
    expect(mocks.list).toHaveBeenCalledTimes(initialCalls);
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(mocks.list).toHaveBeenCalledTimes(initialCalls + 1);
    expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ search: '甲项目' }), expect.any(AbortSignal));
  } finally {
    vi.useRealTimers();
  }
});

it('displays 待上游补齐 instead of 待补齐 · 缺0项 when derived profit and margin metrics are incomplete with zero missing items', async () => {
  const upstreamPendingReport = {
    ...report,
    output_value: null,
    total_cost: null,
    profit: null,
    profit_margin: null,
    calculation_detail: {
      ...partialCalculation,
      status: 'UNAVAILABLE',
      metrics: [
        { key: 'automatic_quantity', label: '自动参考量', unit: '小时', value: null, subtotal: null, complete: false, known_count: 0, missing_count: 1, issues: [{ code: 'missing:source', message: '未配置产出来源' }] },
        { key: 'value', label: '产值', unit: '元', value: null, subtotal: null, complete: false, known_count: 0, missing_count: 1, issues: [{ code: 'missing:source', message: '未配置产出来源' }] },
        { key: 'cost', label: '成本', unit: '元', value: null, subtotal: null, complete: false, known_count: 0, missing_count: 1, issues: [{ code: 'missing:cost', message: '成本待补齐' }] },
        { key: 'profit', label: '利润', unit: '元', value: null, subtotal: null, complete: false, known_count: 0, missing_count: 0, issues: [] },
        { key: 'margin', label: '利润率', unit: '%', value: null, subtotal: null, complete: false, known_count: 0, missing_count: 0, issues: [] },
      ],
    },
  };
  mocks.list.mockResolvedValue({ items: [upstreamPendingReport], total: 1 });
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} /></AppProviders>);
  const row = (await screen.findByText('甲项目')).closest('tr')!;
  expect(within(row).getAllByText('待上游补齐')).toHaveLength(2);
  expect(row.textContent).not.toContain('缺0项');
});

it('formats 报价单价（元） using the shared unit price formatter without six trailing zeros (UI-C04)', async () => {
  mocks.detail.mockResolvedValueOnce({
    ...report,
    lookups: { pricing_method: '包天', unit_price: '800.000000' },
  });
  const view = render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('800.00')).toBeInTheDocument();
  expect(screen.queryByText('800.000000')).not.toBeInTheDocument();
  view.unmount();

  mocks.detail.mockResolvedValueOnce({
    ...report,
    lookups: { pricing_method: '计件', unit_price: '0.012500' },
  });
  render(<AppProviders><WeeklyReportDetail id={2} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('0.0125')).toBeInTheDocument();
  expect(screen.queryByText('0.012500')).not.toBeInTheDocument();
});
