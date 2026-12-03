import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { HistoricalAssignments } from './HistoricalAssignments';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const snapshot = {
  department: { id: 2, name: '原部门' }, position: { id: 3, name: '原岗位' },
  work_location: { id: 4, name: '原地点' }, manager: { id: 5, name: '原主管' },
};
const receipt = {
  id: 11, person_id: 7, assignment_id: null, record_version: 2, source_reference: '任职原件-001',
  evidence_reference: '纸质证明第3页', effective_from: '2025-01-01', effective_to: null,
  before: snapshot, after: snapshot, reason: '原始任职核对', status: 'REVIEW_REQUIRED',
  review_issues: ['历史任职结束日期待核对'], updated_at: '2026-11-28T10:00:00Z',
};

function page(canImport: boolean, onSaved = vi.fn()) {
  return render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <HistoricalAssignments personId={7} canImport={canImport} onSaved={onSaved} />
  </ConfigProvider></AppProviders>);
}

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('options') ? [] : { assignment_version: 4, items: [receipt] })));
});

it('shows preserved materials and missing dates to history readers', async () => {
  page(false);
  expect(await screen.findByText('任职原件-001')).toBeVisible();
  expect(screen.getByText('历史任职结束日期待核对')).toBeVisible();
  expect(screen.queryByRole('button', { name: '补录历史任职' })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/historical-assignments', expect.objectContaining({ params: { path: { person_id: 7 } } }));
});

it('submits the displayed record and person versions when correcting history', async () => {
  const saved = vi.fn();
  post.mockResolvedValue(ok({ ...receipt, record_version: 3 }));
  page(true, saved);
  fireEvent.click(await screen.findByRole('button', { name: '核对更正' }));
  const dialog = within(await screen.findByRole('dialog'));
  const endDate = dialog.getByLabelText('任职结束日期');
  fireEvent.change(endDate, { target: { value: '2025-12-31' } });
  fireEvent.keyDown(endDate, { key: 'Enter', code: 'Enter' });
  fireEvent.click(dialog.getByRole('button', { name: '预览补录内容' }));
  await waitFor(() => expect(dialog.getByText('请核对本次补录内容')).toBeVisible());
  expect(dialog.getByText('纸质证明第3页')).toBeVisible();
  expect(dialog.getByText('2025-12-31')).toBeVisible();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole('button', { name: '返回修改' }));
  expect(dialog.getByLabelText('任职结束日期')).toHaveValue('2025-12-31');
  fireEvent.click(dialog.getByRole('button', { name: '预览补录内容' }));
  await dialog.findByText('请核对本次补录内容');
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole('button', { name: '确认保存补录' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/historical-assignments', expect.objectContaining({
    params: { path: { person_id: 7 } }, body: expect.objectContaining({ source_reference: '任职原件-001', expected_record_version: 2, expected_assignment_version: 4, effective_to: '2025-12-31' }),
  })));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
});

it('keeps the original material and input visible after a version conflict', async () => {
  post.mockResolvedValue({ error: { detail: '任职记录已变化，请刷新后核对' }, response: new Response('', { status: 409 }) });
  page(true);
  fireEvent.click(await screen.findByRole('button', { name: '核对更正' }));
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: '预览补录内容' }));
  await dialog.findByText('请核对本次补录内容');
  fireEvent.click(dialog.getByRole('button', { name: '确认保存补录' }));
  await waitFor(() => expect(dialog.getByText('任职记录已变化，请刷新后核对')).toBeVisible());
  expect(dialog.getByText('纸质证明第3页')).toBeVisible();
});

it('records an explicitly confirmed first assignment without inventing prior values', async () => {
  post.mockResolvedValue(ok({ ...receipt, before: null }));
  page(true);
  fireEvent.click(await screen.findByRole('button', { name: '补录历史任职' }));
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.change(dialog.getByLabelText('历史审批或来源编号'), { target: { value: '首次任职-002' } });
  fireEvent.change(dialog.getByLabelText('补录或更正原因'), { target: { value: '已核对首次任职材料' } });
  fireEvent.click(dialog.getByRole('checkbox', { name: '已核实此次为首次任职，变动前无任职信息' }));
  await waitFor(() => expect(dialog.getByText('当时未任职')).toBeVisible());
  fireEvent.click(dialog.getByRole('button', { name: '预览补录内容' }));
  await dialog.findByText('请核对本次补录内容');
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole('button', { name: '确认保存补录' }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  const body = post.mock.calls[0][1].body;
  expect(body.before).toBeNull();
  expect(body).not.toHaveProperty('no_previous_assignment');
});
