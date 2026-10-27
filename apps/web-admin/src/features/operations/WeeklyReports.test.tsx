import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import WeeklyReportDetail from './WeeklyReportDetail';
import WeeklyReportList from './WeeklyReportList';
import WeeklyReportPreview from './WeeklyReportPreview';

const mocks = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn(), create: vi.fn(), update: vi.fn(), comment: vi.fn() }));
vi.mock('./reportApi', () => ({ reportApi: mocks }));
const previewMocks = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn() }));
vi.mock('./previewApi', () => ({ previewApi: previewMocks }));
const report = {
  id: 1, project_id: 7, project_name: '甲项目', project_code: 'P07', pm_id: 3, pm_name: '张经理',
  week_start: '2026-10-23', week_end: '2026-10-29', first_submitted_at: '2026-10-26T08:00:00Z', updated_at: '2026-10-26T08:00:00Z',
  version: 1, comment_version: 0, checked_quantity: '12.3400000000001', subsidy: '0', extra_cost: '-2.5', deviation: '无偏差', measures: '持续核对',
  plan_quantity: null, staffing_plan: '', remarks: '', pmo_comment: '', can_edit: true, can_comment: false,
  confirmation_status: 'CONFIRMED', calculation_status: 'PENDING', computed_at: null, input_version: 1, calculated_version: 0, baseline_version: 'MMOS1.0-WEEKLY-20261023-V1',
  automatic_quantity: null, output_value: null, total_cost: null, profit: null, profit_margin: null,
  quantity_unit: '件', reference_unit: '件', issues: [{ code: 'missing:price', message: '缺少报价' }], audit: [], metrics: [], lookups: {}, financial_summary: null,
};

beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  mocks.detail.mockResolvedValue(report);
  mocks.list.mockResolvedValue({ items: [report], total: 21 });
  mocks.update.mockResolvedValue({ ...report, version: 2 });
  mocks.create.mockResolvedValue(report);
  mocks.comment.mockResolvedValue({ ...report, pmo_comment: '关注进度', comment_version: 1 });
  previewMocks.list.mockResolvedValue({ items: [], total: 0 });
  previewMocks.detail.mockResolvedValue({ ...report, id: null, project_name: '未交项目', first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, warnings: [] });
});

it('does not prefill mandatory numeric values with zero and preserves exact strings on submit', async () => {
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.getByLabelText('核对有效量')).toHaveValue('');
  expect(screen.getByLabelText('项目补贴（元）')).toHaveValue('');
  fireEvent.click(screen.getByRole('button', { name: '保存周补充' }));
  await screen.findByText('请输入核对有效量');
  expect(mocks.create).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('核对有效量'), { target: { value: '12.3400000000001' } });
  fireEvent.change(screen.getByLabelText('项目补贴（元）'), { target: { value: '0' } });
  fireEvent.change(screen.getByLabelText('额外成本（元）'), { target: { value: '-2.5' } });
  fireEvent.change(screen.getByLabelText('关键偏差'), { target: { value: '无偏差' } });
  fireEvent.change(screen.getByLabelText('应对措施'), { target: { value: '持续核对' } });
  fireEvent.click(screen.getByRole('button', { name: '保存周补充' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({ checked_quantity: '12.3400000000001', subsidy: '0', extra_cost: '-2.5', plan_quantity: null })));
});

it('keeps conflict edits and sends only changed fields without clearing optional values', async () => {
  mocks.update.mockRejectedValue(new ApiError(409, '周报已被修改'));
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('补充备注'), { target: { value: '保留我的输入' } });
  fireEvent.click(screen.getByRole('button', { name: '保存周补充' }));
  await screen.findByText(/周报已被修改/);
  expect(screen.getByLabelText('补充备注')).toHaveValue('保留我的输入');
  expect(mocks.update).toHaveBeenCalledWith(1, { version: 1, remarks: '保留我的输入' });
});

it('keeps the same creation idempotency key after a failed network attempt', async () => {
  mocks.create.mockRejectedValueOnce(new Error('网络中断'));
  render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  for (const [label, value] of [['核对有效量', '1'], ['项目补贴（元）', '0'], ['额外成本（元）', '0'], ['关键偏差', '无'], ['应对措施', '持续关注']]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  fireEvent.click(screen.getByRole('button', { name: '保存周补充' }));
  await screen.findByText('网络中断');
  fireEvent.click(screen.getByRole('button', { name: '保存周补充' }));
  await waitFor(() => expect(mocks.create).toHaveBeenCalledTimes(2));
  expect(mocks.create.mock.calls[0][0].idempotency_key).toBe(mocks.create.mock.calls[1][0].idempotency_key);
});

it('closes the editor immediately when permissions change', async () => {
  const close = vi.fn();
  render(<AppProviders><WeeklySupplementDrawer projectId={7} report={report} onClose={close} onSaved={vi.fn()} /></AppProviders>);
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(close).toHaveBeenCalledOnce();
});

it('can open the creation drawer on LAN HTTP without randomUUID', () => {
  const original = Object.getOwnPropertyDescriptor(crypto, 'randomUUID');
  Object.defineProperty(crypto, 'randomUUID', { configurable: true, value: undefined });
  try {
    render(<AppProviders><WeeklySupplementDrawer projectId={7} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
    expect(screen.getByLabelText('核对有效量')).toBeVisible();
  } finally {
    if (original) Object.defineProperty(crypto, 'randomUUID', original);
    else Reflect.deleteProperty(crypto, 'randomUUID');
  }
});

it('shows five detail groups and unknown values without granting write actions to finance', async () => {
  mocks.detail.mockResolvedValue({ ...report, can_edit: false, can_comment: false });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('甲项目');
  for (const name of ['经营数据', '人员与出勤', '计划与说明', '开票与回款', '操作记录']) expect(screen.getByText(name)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '填写周补充' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '保存批注' })).not.toBeInTheDocument();
  expect(screen.getByText('缺少报价')).toBeInTheDocument();
  expect(screen.queryByText('0.00%')).not.toBeInTheDocument();
});

it('saves PMO comment with its independent version', async () => {
  mocks.detail.mockResolvedValue({ ...report, can_comment: true, comment_version: 3 });
  render(<AppProviders><WeeklyReportDetail id={1} navigate={vi.fn()} /></AppProviders>);
  fireEvent.change(await screen.findByLabelText('PMO批注'), { target: { value: '关注进度' } });
  fireEvent.click(screen.getByRole('button', { name: '保存批注' }));
  await waitFor(() => expect(mocks.comment).toHaveBeenCalledWith(1, { version: 3, comment: '关注进度' }));
  expect(mocks.update).not.toHaveBeenCalled();
});

it('requests server pagination and project filters and hides unauthorized editing', async () => {
  mocks.list.mockResolvedValue({ items: [{ ...report, can_edit: false }], total: 21 });
  const countChanged = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={vi.fn()} projectId={7} onCountChanged={countChanged} /></AppProviders>);
  await screen.findByText('甲项目');
  await waitFor(() => expect(countChanged).toHaveBeenLastCalledWith(21));
  expect(mocks.list).toHaveBeenCalledWith(expect.objectContaining({ project_id: 7, offset: 0, limit: 20 }), expect.any(AbortSignal));
  expect(screen.queryByRole('button', { name: '周补充' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 20 }), expect.any(AbortSignal)));
});

it('includes unsubmitted weeks by default and switches submitted status filters on the server', async () => {
  previewMocks.list.mockResolvedValue({ items: [{ ...report, id: null, project_id: 8, project_name: '未交项目', first_submitted_at: null, confirmation_status: 'UNSUBMITTED', calculation_status: 'PREVIEW', can_create: false, warnings: [] }], total: 1 });
  const navigate = vi.fn();
  render(<AppProviders><WeeklyReportList navigate={navigate} /></AppProviders>);
  await screen.findByText('未交项目');
  fireEvent.click(screen.getByRole('button', { name: '查看未提交周' }));
  expect(navigate).toHaveBeenCalledWith('/workbench/projects/8/weeks/2026-10-23');
  fireEvent.click(screen.getByText('数据或计算异常'));
  await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ has_issues: true }), expect.any(AbortSignal)));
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
  expect(screen.getByRole('columnheader', { name: '项目 / PM' })).toBeVisible();
  expect(screen.getAllByRole('columnheader', { name: '业务周' })).toHaveLength(2);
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
  expect(screen.queryByRole('button', { name: '填写本周周补充' })).not.toBeInTheDocument();
});
