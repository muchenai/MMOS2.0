import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import PartTimeSettlementsPage from './PartTimeSettlementsPage';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: vi.fn() } }));
const capabilities = { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_part_time_settlements_all': true } };
beforeEach(() => { get.mockReset(); get.mockResolvedValue({ data: { items: [], total: 0, offset: 0, limit: 20 }, response: new Response() }); });
it('searches by button and Enter without a project selector', async () => {
  render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('暂无记录')).toBeVisible();
  const search = screen.getByRole('searchbox', { name: '搜索结算' });
  fireEvent.change(search, { target: { value: 'P-2' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('P-2'));
  fireEvent.change(search, { target: { value: '审批2' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('审批2'));
  expect(screen.queryByRole('button', { name: '刷新来源' })).not.toBeInTheDocument();
});

it('resets paging when a search is submitted and displays server errors', async () => {
  get.mockResolvedValue({ data: { items: [], total: 41, offset: 0, limit: 20 }, response: new Response() });
  render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByTitle('2'));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(20));
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'new' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(0));
  get.mockResolvedValue({ error: { detail: '读取失败' }, response: new Response(null, { status: 500 }) });
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'failure' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  expect(await screen.findByText('读取失败')).toBeVisible();
});

it('ignores an older response after a newer search finishes', async () => {
  let resolveOld!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'current' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await screen.findByText('暂无记录');
  resolveOld({ data: { items: [{ id: 1, project_name: '过期项目' }], total: 1, offset: 0, limit: 20 }, response: new Response() });
  await waitFor(() => expect(screen.queryByText('过期项目')).not.toBeInTheDocument());
});


it.each([['identity', '查看证件'], ['remark', '查看备注']])('masks %s again after a tab switch and discards a hidden in-flight reveal', async (kind, label) => {
  let resolveReveal!: (value: unknown) => void;
  const row = { id: 8, record_id: 7, version: 1, name: '测试人员', identity_mask: '000***000', amount: '20.00', subject_code: 'EXT8', association_status: 'MATCHED', can_link: false, remark_available: true };
  get.mockImplementation((path: string) => {
    if (path.endsWith(`/${kind}`)) return new Promise(resolve => { resolveReveal = resolve; });
    if (path.endsWith('/part-time-settlement-lines')) return Promise.resolve({ data: { items: [row], total: 1, offset: 0, limit: 20 }, response: new Response() });
    return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 }, response: new Response() });
  });
  render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'annotation.reveal_part_time_identity': true } }} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  fireEvent.click(screen.getByRole('button', { name: label }));
  await act(async () => resolveReveal({ data: kind === 'identity' ? { id: 8, identity_number: 'hidden-plaintext' } : { id: 8, remark: 'hidden-plaintext' }, response: new Response() }));
  expect(await screen.findByText('hidden-plaintext')).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '付款记录' }));
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  expect(screen.queryByText('hidden-plaintext')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: label }));
  fireEvent.click(screen.getByRole('tab', { name: '付款记录' }));
  await act(async () => resolveReveal({ data: kind === 'identity' ? { id: 8, identity_number: 'hidden-plaintext' } : { id: 8, remark: 'hidden-plaintext' }, response: new Response() }));
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  expect(screen.queryByText('hidden-plaintext')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: label })).toBeVisible();
});

it('retains applied search after unmounting the list for a detail', async () => {
  const props = { capabilities, navigate: vi.fn() };
  const view = render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' {...props} /></AppProviders>);
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'private-query' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('private-query'));
  get.mockImplementationOnce(() => new Promise(() => {}));
  view.rerender(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements/7' {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: /返回/ }));
  expect(props.navigate).toHaveBeenCalledWith('/finance/part-time-settlements');
  view.rerender(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' {...props} /></AppProviders>);
  expect(screen.getByRole('searchbox', { name: '搜索结算' })).toHaveValue('private-query');
});

it('restores the people tab and applied search after detail return', async () => {
  const props = { capabilities, navigate: vi.fn() };
  const view = render(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  const input = screen.getByLabelText('搜索人员');
  fireEvent.change(input, { target: { value: 'private-person-search' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('private-person-search'));
  get.mockImplementationOnce(() => new Promise(() => {}));
  view.rerender(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements/7' {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: /返回/ }));
  view.rerender(<AppProviders><PartTimeSettlementsPage path='/finance/part-time-settlements' {...props} /></AppProviders>);
  expect(screen.getByRole('tab', { name: '人员明细' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByLabelText('搜索人员')).toHaveValue('private-person-search');
});
