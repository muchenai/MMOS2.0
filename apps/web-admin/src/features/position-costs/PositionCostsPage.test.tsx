import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { Suspense } from 'react';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { AppRoutes } from '../../app/AppRoutes';
import { legacyCapabilities } from '../../test/fixtures';
import type { Schema } from '../projects/api';
import { HistoricalPositionCosts } from './PositionCostsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "position_cost"), response: new Response() });
const caps = { ...legacyCapabilities, finance_fields: { position_cost: fullFinanceAccess("position_cost") }, position_costs: { view_position_costs: true, create_position_costs: true, change_position_costs: true, delete_position_costs: true, import_position_costs: true } };
const row = { id: 1, position_id: 21, version: 1, is_carried: false, position_name: '测试岗位', effective_month: '2026-09', daily_cost: '0.00', hourly_cost: '0.000000', hourly_cost_display: '0.00', status: 'available', source_reference: '' };
const imported = { total_count: 2, created_count: 1, unchanged_count: 1, missing_count: 1, preview: true, digest: 'digest-1' };
const mount = (allowed = true) => render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, position_costs: allowed ? caps.position_costs : {} }} /></ConfigProvider></AppProviders>);
beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue(ok({ items: [row, { ...row, id: 2, position_name: '缺失岗位', daily_cost: null, hourly_cost: null, hourly_cost_display: null, status: 'missing' }], total: 25, offset: 0, limit: 20, mode: 'current', month: '2026-10' }));
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/file') ? { archive_id: 'source-1', original_file_id: 71, original_name: 'costs.csv' } : imported)));
});
it('keeps maintenance actions in the list header row when the change log has no filters', async () => {
  get.mockResolvedValue(ok({ items: [], total: 0 }));
  mount();
  expect(screen.queryByRole('heading', { name: '岗位成本' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '变更记录' }));
  const tabBar = screen.getByRole('tablist');
  const headerRow = tabBar.closest<HTMLElement>('.erp-scroll-list-tabs-row');
  expect(headerRow).not.toBeNull();
  for (const name of ['批量维护', '导入历史数据', /^刷\s*新$/]) {
    expect(headerRow!).toContainElement(screen.getByRole('button', { name }));
  }
  // Actions sit beside the tab strip, never inside tabBarExtraContent: rc-tabs
  // subtracts that content's width from the tab viewport even after wrapping.
  expect(tabBar).not.toContainElement(screen.getByRole('button', { name: /^刷\s*新$/ }));
  expect(screen.queryByLabelText('搜索岗位')).not.toBeInTheDocument();
  expect(await screen.findByRole('columnheader', { name: '重算状态' })).toBeVisible();
});

it('loads daily-only fields without sending unauthorized filters on the first request or after revocation', async () => {
  const partial = { daily_cost: { read: "full" as const, editable: false, exportable: false } };
  get.mockResolvedValue(ok({ items: [{ ...row, field_access: partial }], total: 1, offset: 0, limit: 20, mode: 'current' }));
  const view = render(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, finance_fields: { position_cost: partial } }} /></AppProviders>);
  await screen.findByText('0.00');
  expect(get.mock.calls[0][1].params.query.month).toBeUndefined();
  expect(get.mock.calls[0][1].params.query.search).toBeUndefined();
  expect(screen.queryByLabelText('适用月份')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('搜索岗位')).not.toBeInTheDocument();
  view.rerender(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={caps} /></AppProviders>);
  fireEvent.change(await screen.findByLabelText('搜索岗位'), { target: { value: '原筛选' } });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: expect.objectContaining({ search: '原筛选' }) } })));
  view.rerender(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, finance_fields: { position_cost: partial } }} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: expect.objectContaining({ search: undefined, month: undefined }) } })));
  expect(screen.queryByLabelText('搜索岗位')).not.toBeInTheDocument();
});
it('never requests data without the explicit capability, including the route', () => {
  const view = mount(false);
  expect(get).not.toHaveBeenCalled();
  view.unmount();
  render(<AppProviders><Suspense><AppRoutes path="/position-costs" capabilities={{ ...caps, position_costs: {} }} capabilitiesFailed={false} canReadAudit={false} user={{ id: 1 } as Schema['SessionUser']} navigate={vi.fn()} /></Suspense></AppProviders>);
  expect(get).not.toHaveBeenCalled();
});
it('shows missing separately from valid zero and exposes exact hourly precision', async () => {
  mount();
  expect(await screen.findByText('待补齐')).toBeVisible();
  expect(screen.getAllByText('0.00')).toHaveLength(2);
  expect(screen.getByRole('columnheader', { name: '日成本（元/人天）' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '小时成本（元/小时）' })).toBeInTheDocument();
  fireEvent.mouseOver(screen.getAllByText('0.00')[1]);
  expect(await screen.findByText('精确小时成本：0.000000')).toBeInTheDocument();
});
it('opens change history by stable position ID', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: [], total: 0, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  mount(); await screen.findByText('测试岗位');
  expect(screen.getByRole('tab', { name: '适用标准' }).closest('.erp-scroll-list-chrome')).toBeInTheDocument();
  expect(screen.getByLabelText('搜索岗位').closest('.erp-scroll-list-filters')).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '岗位名称' }).closest('.erp-scroll-list-table')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看变更记录' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/payroll/position-costs/changes', expect.objectContaining({ params: { query: expect.objectContaining({ position_id: 21 }) } })));
  expect(screen.queryByLabelText('搜索岗位')).not.toBeInTheDocument();
  expect((await screen.findByRole('columnheader', { name: '适用月份' })).closest('.erp-scroll-list-table')).toBeInTheDocument();
});
it('separately gates batch and CSV actions', () => {
  render(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, position_costs: { view_position_costs: true, import_position_costs: true } }} /></AppProviders>);
  expect(screen.getByRole('button', { name: '导入历史数据' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: '批量维护' })).not.toBeInTheDocument();
});
it('does not allow an old filter response to replace the latest results', async () => {
  let resolveOld!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  mount();
  fireEvent.change(screen.getByLabelText('搜索岗位'), { target: { value: '新搜索' } });
  await screen.findByText('测试岗位');
  const oldSignal = get.mock.calls[0][1].signal as AbortSignal;
  expect(oldSignal.aborted).toBe(true);
  resolveOld(ok({ items: [{ ...row, position_name: '过期响应' }], total: 1 }));
  await waitFor(() => expect(screen.queryByText('过期响应')).not.toBeInTheDocument());
});
it('clears loaded rows while new filter criteria are still pending', async () => {
  mount(); await screen.findByText('测试岗位');
  get.mockImplementationOnce(() => new Promise(() => {}));
  fireEvent.change(screen.getByLabelText('搜索岗位'), { target: { value: '另一岗位' } });
  expect(screen.queryByText('测试岗位')).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: expect.objectContaining({ search: '另一岗位' }) } })));
  expect(screen.queryByText('测试岗位')).not.toBeInTheDocument();
});
it('invalidates preview after content changes and imports precisely the previewed payload', async () => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const input = screen.getByLabelText('CSV内容');
  expect(screen.getByText(/CSV 表头：生效月份,岗位名称/)).toBeInTheDocument();
  fireEvent.change(input, { target: { value: 'first' } });
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  await waitFor(() => expect(screen.getByText('确认导入').closest('button')).toBeEnabled());
  fireEvent.change(input, { target: { value: 'second' } });
  expect(screen.getByText('确认导入').closest('button')!).toBeDisabled();
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  await waitFor(() => expect(screen.getByText('确认导入').closest('button')).toBeEnabled());
  let finish!: (value: unknown) => void;
  post.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  fireEvent.click(screen.getByText('确认导入').closest('button')!);
  await waitFor(() => expect(post).toHaveBeenLastCalledWith('/api/v1/payroll/position-costs/import', { body: { content: 'second', apply: true, preview_digest: 'digest-1' } }));
  expect(screen.getByText(/取\s*消/).closest('button')).toBeDisabled();
  expect(document.querySelector('.ant-modal-close')).not.toBeInTheDocument();
  await act(async () => finish(ok({ ...imported, preview: false })));
  await waitFor(() => expect(screen.getByText('导入回执')).toBeVisible());
});
it('reads the selected CSV file and blocks oversized UTF-8 content', async () => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const file = new File(['生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）'], 'costs.csv', { type: 'text/csv' });
  Object.defineProperty(file, 'text', { value: async () => 'file csv' });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: [file] } });
  await waitFor(() => expect(screen.getByLabelText('CSV内容')).toHaveValue('file csv'));
  fireEvent.change(screen.getByLabelText('CSV内容'), { target: { value: '中'.repeat(350000) } });
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  expect(post.mock.calls.filter(call => call[0].endsWith('/import'))).toHaveLength(0);
});
it('clears a previewed payload immediately while a replacement file is reading and ignores superseded readers', async () => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const content = screen.getByLabelText('CSV内容');
  fireEvent.change(content, { target: { value: 'old csv' } });
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  await waitFor(() => expect(screen.getByText('确认导入').closest('button')).toBeEnabled());
  let resolveFirst!: (value: string) => void;
  let resolveSecond!: (value: string) => void;
  const first = new File(['a'], 'first.csv');
  const second = new File(['b'], 'second.csv');
  Object.defineProperty(first, 'text', { value: () => new Promise<string>(resolve => { resolveFirst = resolve; }) });
  Object.defineProperty(second, 'text', { value: () => new Promise<string>(resolve => { resolveSecond = resolve; }) });
  const chooser = screen.getByLabelText('选择 CSV 文件（最大 1 MiB）');
  fireEvent.change(chooser, { target: { files: [first] } });
  expect(content).toHaveValue('');
  expect(content).toBeDisabled();
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  expect(screen.getByText('确认导入').closest('button')).toBeDisabled();
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  fireEvent.click(screen.getByText('确认导入').closest('button')!);
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.change(chooser, { target: { files: [second] } });
  await act(async () => resolveFirst('stale file'));
  expect(content).toHaveValue('');
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  await act(async () => resolveSecond('replacement csv'));
  expect(content).toHaveValue('replacement csv');
  expect(screen.getByText('预览导入').closest('button')).toBeEnabled();
  expect(screen.getByText('确认导入').closest('button')).toBeDisabled();
});
it.each(['cancel', 'oversize', 'error'] as const)('drops the old payload after replacement file %s', async kind => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const content = screen.getByLabelText('CSV内容');
  fireEvent.change(content, { target: { value: 'old csv' } });
  const file = new File(['a'], 'new.csv');
  Object.defineProperty(file, 'size', { value: kind === 'oversize' ? 1024 * 1024 + 1 : 1 });
  Object.defineProperty(file, 'text', { value: async () => { throw new Error('read failed'); } });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: kind === 'cancel' ? [] : [file] } });
  if (kind === 'error') await screen.findByText('文件读取失败，请重新选择');
  expect(content).toHaveValue('');
  expect(content).toBeEnabled();
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  expect(screen.getByText('确认导入').closest('button')).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it.each(['txt', 'oversize', 'unreadable'])('allows a fresh text preview and confirmation after a %s file in the same dialog', async kind => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const file = new File(['x'], kind === 'txt' ? 'not-csv.txt' : 'bad.csv');
  if (kind === 'oversize') Object.defineProperty(file, 'size', { value: 1024 * 1024 + 1 });
  Object.defineProperty(file, 'text', { value: async () => { throw new Error('读取失败'); } });
  const picker = screen.getByLabelText('选择 CSV 文件（最大 1 MiB）');
  fireEvent.change(picker, { target: { files: [file] } });
  await screen.findByText(kind === 'txt' ? '请选择 CSV 文件' : kind === 'oversize' ? 'CSV 文件不能超过 1 MiB' : '文件读取失败，请重新选择');
  const content = '生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n2026-09,测试岗位,80,10';
  fireEvent.change(screen.getByLabelText('CSV内容'), { target: { value: content } });
  expect(screen.getByRole('button', { name: '确认导入' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: '预览导入' }));
  await waitFor(() => expect(screen.getByRole('button', { name: '确认导入' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: '确认导入' }));
  await screen.findByText('导入回执');
  expect(post.mock.calls).toEqual([
    ['/api/v1/payroll/position-costs/import', { body: { content, apply: false } }],
    ['/api/v1/payroll/position-costs/import', { body: { content, apply: true, preview_digest: 'digest-1' } }],
  ]);
});

it('keeps selected source identity through edits and retains receipt file links', async () => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const file = new File(['raw'], 'source.csv');
  Object.defineProperty(file, 'text', { value: async () => 'original content' });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: [file] } });
  await waitFor(() => expect(screen.getByText('预览导入').closest('button')).toBeEnabled());
  fireEvent.change(screen.getByLabelText('CSV内容'), { target: { value: 'edited content' } });
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  await waitFor(() => expect(screen.getByText('确认导入').closest('button')).toBeEnabled());
  post.mockResolvedValueOnce(ok({ ...imported, preview: false, archive_id: 'receipt-1', original_file_id: 71, submitted_file_id: 72 }));
  fireEvent.click(screen.getByText('确认导入').closest('button')!);
  expect(await screen.findByRole('button', { name: '提交内容' })).toBeVisible();
  expect(screen.getByRole('button', { name: '原始文件' })).toBeVisible();
  expect(post).toHaveBeenLastCalledWith('/api/v1/payroll/position-costs/import', { body: { content: 'edited content', apply: true, preview_digest: 'digest-1', archive_id: 'source-1' } });
  expect(post.mock.calls.filter(call => call[0].endsWith('/file'))).toHaveLength(1);
});

it('rejects a superseded upload response and blocks preview until the current upload finishes', async () => {
  let oldUpload!: (value: unknown) => void;
  let newUpload!: (value: unknown) => void;
  post.mockImplementationOnce(() => new Promise(resolve => { oldUpload = resolve; }));
  post.mockImplementationOnce(() => new Promise(resolve => { newUpload = resolve; }));
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const first = new File(['a'], 'first.csv'); const second = new File(['b'], 'second.csv');
  Object.defineProperty(first, 'text', { value: async () => 'first content' });
  Object.defineProperty(second, 'text', { value: async () => 'second content' });
  const picker = screen.getByLabelText('选择 CSV 文件（最大 1 MiB）');
  fireEvent.change(picker, { target: { files: [first] } });
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  fireEvent.change(picker, { target: { files: [second] } });
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  await act(async () => oldUpload(ok({ archive_id: 'old', original_file_id: 81, original_name: 'first.csv' })));
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  await act(async () => newUpload(ok({ archive_id: 'new', original_file_id: 82, original_name: 'second.csv' })));
  fireEvent.click(screen.getByText('预览导入').closest('button')!);
  await waitFor(() => expect(post).toHaveBeenLastCalledWith('/api/v1/payroll/position-costs/import', { body: { content: 'second content', apply: false, archive_id: 'new' } }));
});

it('preserves editable text after upload failure and retries the chosen file', async () => {
  post.mockRejectedValueOnce(new Error('归档失败'));
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const file = new File(['raw'], 'source.csv');
  Object.defineProperty(file, 'text', { value: async () => 'original content' });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: [file] } });
  await screen.findByText('归档失败');
  const input = screen.getByLabelText('CSV内容');
  expect(input).toBeEnabled(); expect(input).toHaveValue('original content');
  fireEvent.change(input, { target: { value: 'edited after failure' } });
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: '重试上传' }));
  await waitFor(() => expect(screen.getByText('预览导入').closest('button')).toBeEnabled());
  expect(input).toHaveValue('edited after failure');
});

it('loads completed import history with controlled downloads', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/archives') ? { items: [{ id: 'receipt-1', original_name: 'history.csv', actor_name: '测试人员', created_at: '2026-11-05T00:00:00Z', original_file_id: 71, submitted_file_id: 72 }], total: 1, offset: 0, limit: 20 } : { items: [], total: 0 })));
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  fireEvent.click(screen.getByRole('tab', { name: '导入记录' }));
  await waitFor(() => expect(screen.getByText('history.csv')).toBeVisible());
  expect(screen.getByRole('button', { name: '提交内容' })).toBeVisible();
});

const accessDeniedMessage = (status: number) => status === 401
  ? '登录已失效，请重新登录。完成登录后再打开此页面。'
  : '当前无权访问或记录不存在，已清除页面资料。';

it.each([401, 403])('clears the import modal on denied source upload (%s)', async status => {
  post.mockResolvedValueOnce({ error: { detail: '权限已失效' }, response: new Response(null, { status }) });
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  const file = new File(['raw'], 'source.csv');
  Object.defineProperty(file, 'text', { value: async () => 'sensitive content' });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: [file] } });
  expect(await screen.findByText(accessDeniedMessage(status))).toBeVisible();
  expect(screen.queryByLabelText('CSV内容')).not.toBeInTheDocument();
});
it('allows closing while only reading and ignores the read after the modal unmounts', async () => {
  mount(); fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  let finish!: (value: string) => void;
  const file = new File(['a'], 'new.csv');
  Object.defineProperty(file, 'text', { value: () => new Promise<string>(resolve => { finish = resolve; }) });
  fireEvent.change(screen.getByLabelText('选择 CSV 文件（最大 1 MiB）'), { target: { files: [file] } });
  const cancel = screen.getByText(/取\s*消/).closest('button')!;
  expect(cancel).toBeEnabled(); fireEvent.click(cancel);
  await waitFor(() => expect(screen.queryByLabelText('CSV内容')).not.toBeInTheDocument());
  await act(async () => finish('ignored csv'));
  fireEvent.click(screen.getByRole('button', { name: '导入历史数据' }));
  expect(screen.getByLabelText('CSV内容')).toHaveValue('');
  expect(screen.getByText('预览导入').closest('button')).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it('closes an open editor and clears rows immediately when view permission is revoked', async () => {
  const view = render(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={caps} /></AppProviders>);
  await screen.findByText('测试岗位');
  fireEvent.click(screen.getByRole('button', { name: '批量维护' }));
  expect(screen.getByText('批量维护岗位成本')).toBeInTheDocument();
  view.rerender(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, position_costs: {} }} /></AppProviders>);
  expect(screen.queryByText('测试岗位')).not.toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText('批量维护岗位成本')).not.toBeInTheDocument());
});

it('allows the summary route without the old sensitive management gate', async () => {
  get.mockResolvedValue(ok({
    month: '2026-12',
    can_edit_rates: false,
    can_edit_standards: false,
    can_publish_reevaluation: false,
    can_retry_recalculation: false,
    items: [],
  }));
  render(<AppProviders><Suspense><AppRoutes path="/position-costs" capabilities={{ ...legacyCapabilities, manage_position_costs: false, position_costs: { view_current_position_cost_summary: true } }} capabilitiesFailed={false} canReadAudit={false} user={{ id: 1 } as Schema['SessionUser']} navigate={vi.fn()} /></Suspense></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/payroll/cost-grade-center/standards', expect.anything()));
  expect(get.mock.calls.every(call => call[0] === '/api/v1/payroll/cost-grade-center/standards')).toBe(true);
});

it.each([401, 403])('revokes rows after a %s response on refresh', async status => {
  mount(); await screen.findByText('测试岗位');
  get.mockResolvedValueOnce({ error: { detail: '权限已失效' }, response: new Response(null, { status }) });
  fireEvent.click(screen.getByText(/刷\s*新/).closest('button')!);
  await waitFor(() => expect(screen.queryByText('测试岗位')).not.toBeInTheDocument());
  expect(await screen.findByText(accessDeniedMessage(status))).toBeInTheDocument();
});

it('polls pending change records while visible', async () => {
  const pending = { change_id: 'abc', position_id: 21, actor_id: 1, created_at: '2026-10-01T00:00:00Z', before: [], after: [], commands: [], intervals: [], recalculation_status: 'PENDING', recalculation_error_code: '', recalculation_summary: {} };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: [pending], total: 1, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  const view = mount(); await screen.findByText('测试岗位');
  fireEvent.click(screen.getByRole('tab', { name: '变更记录' }));
  await screen.findByText('等待重算');
  const count = () => get.mock.calls.filter(call => call[0].endsWith('/changes')).length;
  const before = count();
  await waitFor(() => expect(count()).toBeGreaterThan(before), { timeout: 7000 });
  view.unmount(); const after = count();
  expect(count()).toBe(after);
});

it('names the operator of each change and hides it without field access', async () => {
  const base = { change_id: 'abc', position_id: 21, actor_id: 7, created_at: '2026-10-01T00:00:00Z', before: [], after: [], commands: [], intervals: [], recalculation_status: 'SUCCEEDED', recalculation_error_code: '', recalculation_summary: {} };
  const hidden = { ...fullFinanceAccess('position_cost'), actor_name: { read: 'hidden', editable: false, exportable: false } } as const;
  const changes = [{ ...base, actor_name: '测试操作人' }, { ...base, change_id: 'def', actor_name: '隐藏操作人', field_access: hidden }];
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: changes, total: 2, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  mount(); await screen.findByText('测试岗位');
  fireEvent.click(screen.getByRole('tab', { name: '变更记录' }));
  expect(await screen.findByText('测试操作人')).toBeInTheDocument();
  expect(screen.queryByText('隐藏操作人')).not.toBeInTheDocument();
  expect(screen.queryByText('用户 7')).not.toBeInTheDocument();
  expect(screen.getByText('无权限')).toBeInTheDocument();
});

it.each([500, 0])('keeps change history visible and shows retry failure for status %s', async status => {
  const failed = { change_id: 'abc', position_id: 21, actor_id: 1, created_at: '2026-10-01T00:00:00Z', before: [], after: [], commands: [], intervals: [], recalculation_status: 'FAILED', recalculation_error_code: '', recalculation_summary: {} };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: [failed], total: 1, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  if (status) post.mockResolvedValue({ error: { detail: '服务暂不可用' }, response: new Response(null, { status }) });
  else post.mockRejectedValue(new Error('网络失败'));
  render(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, position_costs: { ...caps.position_costs, retry_position_cost_recalculation: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '变更记录' }));
  fireEvent.click(await screen.findByRole('button', { name: /重\s*试/ }));
  expect(await screen.findByText(status ? '服务暂不可用' : '网络失败')).toBeInTheDocument();
  expect(screen.getByText('重算失败')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /重\s*试/ })).toBeEnabled();
});

it.each([401, 403])('clears change history when a retry is denied with %s', async status => {
  const failed = { change_id: 'abc', position_id: 21, actor_id: 1, created_at: '2026-10-01T00:00:00Z', before: [], after: [], commands: [], intervals: [], recalculation_status: 'FAILED', recalculation_error_code: '', recalculation_summary: {} };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: [failed], total: 1, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  post.mockResolvedValue({ error: { detail: '权限已失效' }, response: new Response(null, { status }) });
  render(<AppProviders><HistoricalPositionCosts onBack={vi.fn()} capabilities={{ ...caps, position_costs: { ...caps.position_costs, retry_position_cost_recalculation: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '变更记录' }));
  fireEvent.click(await screen.findByRole('button', { name: /重\s*试/ }));
  expect(await screen.findByText(accessDeniedMessage(status))).toBeInTheDocument();
  expect(screen.queryByText('重算失败')).not.toBeInTheDocument();
});

it('shows the active position filter banner in change history and lets the user return to all positions', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/changes') ? { items: [], total: 0, offset: 0, limit: 20 } : { items: [row], total: 1, offset: 0, limit: 20 })));
  mount();
  await screen.findByText('测试岗位');
  fireEvent.click(screen.getByRole('button', { name: '查看变更记录' }));
  expect(await screen.findByText(/当前仅查看岗位：测试岗位/)).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '查看全部岗位' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/payroll/position-costs/changes', expect.objectContaining({ params: { query: { position_id: undefined, offset: 0, limit: 20 } } })));
  expect(screen.queryByText(/当前仅查看岗位/)).not.toBeInTheDocument();
});
