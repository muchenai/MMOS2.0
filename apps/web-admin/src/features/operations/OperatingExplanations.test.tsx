import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { OperatingExplanations } from './OperatingExplanations';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
const row = {
  project_id: 149, project_code: 'P149', project_name: '待核对项目', week_start: '2026-10-23', week_end: '2026-10-29',
  report_id: null, report_status: 'UNSUBMITTED', calculation_state: 'success', computed_at: null,
  affected_metrics: ['cost', 'profit'], can_create: false, can_view_output: true,
  reasons: [{ code: 'unknown:external_person_type', message: '需核对外部人员类别', count: 1, dates: ['2026-10-28'],
    record_count: 1, records: [{ id: 1768, person_name: '李四', employee_no: 'E002', date: '2026-10-28' }], records_note: '',
    job_id: 47, job_status: 'PARTIAL', can_view_job: true, job_errors: [{ code: 'missing_project_name', count: 7 }] }],
};
beforeEach(() => get.mockReset().mockResolvedValue({ response: new Response(), data: {
  period: { start: '2026-10-23', end: '2026-10-29' }, total: 21, offset: 0, limit: 20,
  matching_project_count: 1, unconfirmed_project_count: 1, unconfirmed_week_count: 1,
  checked_at: '2026-10-30T01:00:00Z', items: [row],
} }));
const query = { kind: 'custom', selected_date: '2026-10-23', custom_end: '2026-10-29', project_ids: '149' };

it('locates the project, week, person and sync error without inventing edit permission', async () => {
  const navigate = vi.fn();
  render(<OperatingExplanations query={query} category="incomplete" metric="cost" navigate={navigate} onClose={vi.fn()} />);
  await screen.findByText('待核对项目');
  expect(screen.queryByText(/李四.*E002/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /展开明细/ }));
  await waitFor(() => expect(screen.getByText(/李四.*E002/)).toBeVisible());
  expect(screen.getByText(/李四.*E002/)).toBeVisible();
  expect(screen.getByText(/项目名称为空.*7/)).toBeVisible();
  expect(screen.queryByRole('button', { name: '填写该周周报' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看同步任务 #47' }));
  expect(navigate).toHaveBeenCalledWith('/outputs/jobs/47');
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining('/explanations'), expect.objectContaining({
    params: { query: { ...query, category: 'incomplete', metric: 'cost', offset: 20, limit: 20 } },
  })));
});

it('groups repeated sync evidence once without adding task-wide counts or treating unsubmitted as a fault', async () => {
  get.mockResolvedValue({ response: new Response(), data: {
    period: { start: '2026-10-23', end: '2026-10-29' }, total: 1, matching_project_count: 1,
    checked_at: '2026-10-30T01:00:00Z', items: [{ ...row, reasons: [
      { ...row.reasons[0], code: 'report:unsubmitted', message: '未提交说明', job_id: null, job_errors: [] },
      { ...row.reasons[0], code: 'incomplete:output_date_coverage', message: '部分产出未导入' },
      { ...row.reasons[0], code: 'incomplete:latest_output_sync', message: '同步未全部成功' },
    ] }],
  } });
  render(<OperatingExplanations query={query} category="incomplete" navigate={vi.fn()} onClose={vi.fn()} />);
  await screen.findByText('待核对项目');
  expect(screen.getAllByRole('button', { name: '查看同步任务 #47' })).toHaveLength(1);
  expect(screen.queryByText('未提交说明')).not.toBeInTheDocument();
  expect(screen.queryByText('7 条')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /展开明细/ }));
  await waitFor(() => expect(screen.getByText(/项目名称为空.*7 条/)).toBeVisible());
  expect(screen.getAllByText(/项目名称为空.*7 条/)).toHaveLength(1);
  expect(screen.getByText('整个同步任务，非仅本周')).toBeVisible();
  expect(screen.getAllByRole('button', { name: '查看同步任务 #47' })).toHaveLength(1);
});

it('shows confirmation alone for calculable unsubmitted reports and retains refresh', async () => {
  get.mockResolvedValue({ response: new Response(), data: {
    period: { start: '2026-10-23', end: '2026-10-29' }, total: 1, matching_project_count: 1,
    checked_at: '2026-10-30T01:00:00Z', items: [{ ...row, affected_metrics: [], reasons: [
      { ...row.reasons[0], code: 'report:unsubmitted', job_id: null, job_errors: [] },
    ] }],
  } });
  render(<OperatingExplanations query={query} category="unconfirmed" navigate={vi.fn()} onClose={vi.fn()} />);
  expect(await screen.findByText('指标可计算，待提交确认')).toBeVisible();
  expect(screen.queryByText('主要问题')).not.toBeInTheDocument();
  const calls = get.mock.calls.length;
  fireEvent.click(screen.getByRole('button', { name: '刷新原因' }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls));
});

it('labels source-only reconciliation without implying a submitted or overdue weekly report', async () => {
  get.mockResolvedValue({ response: new Response(), data: {
    period: { start: '2026-10-23', end: '2026-10-29' }, total: 1, matching_project_count: 1,
    checked_at: '2026-10-30T01:00:00Z', items: [{ ...row, report_status: 'RECONCILIATION_REQUIRED', reasons: [
      { ...row.reasons[0], code: 'source_state_unverified', message: '产出来源尚未成功读取，请核对同步状态', job_id: null, job_errors: [] },
    ] }],
  } });
  render(<OperatingExplanations query={query} category="incomplete" navigate={vi.fn()} onClose={vi.fn()} />);
  expect(await screen.findByText('来源待核对')).toBeVisible();
  expect(screen.queryByText('周报已提交')).not.toBeInTheDocument();
  expect(screen.queryByText('周报未提交')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '填写该周周报' })).not.toBeInTheDocument();
  expect(screen.getByText('产出来源尚未成功读取，请核对同步状态')).toBeVisible();
});

it('keeps saved-report status distinct from source-only reconciliation', async () => {
  get.mockResolvedValue({ response: new Response(), data: {
    period: { start: '2026-10-23', end: '2026-10-29' }, total: 1, matching_project_count: 1,
    checked_at: '2026-10-30T01:00:00Z', items: [{ ...row, report_id: 4, report_status: 'SUBMITTED' }],
  } });
  render(<OperatingExplanations query={query} category="incomplete" navigate={vi.fn()} onClose={vi.fn()} />);
  expect(await screen.findByText('周报已提交')).toBeVisible();
  expect(screen.queryByText('周报状态待核对')).not.toBeInTheDocument();
});

it('clears explanation details when access is revoked', async () => {
  render(<OperatingExplanations query={query} category="all" navigate={vi.fn()} onClose={vi.fn()} />);
  await screen.findByText('待核对项目');
  get.mockResolvedValue({ error: { detail: '权限已撤销' }, response: new Response(null, { status: 403 }) });
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText('待核对项目')).not.toBeInTheDocument());
  await screen.findByText('权限已撤销');
});

it('does not expose task, output or create actions without the corresponding permission', async () => {
  get.mockResolvedValue({ response: new Response(), data: {
    period: { start: '2026-10-23', end: '2026-10-29' }, total: 1, matching_project_count: 1,
    checked_at: '2026-10-30T01:00:00Z', items: [{ ...row, can_view_output: false, can_create: false, reasons: [
      { ...row.reasons[0], code: 'incomplete:latest_output_sync', can_view_job: false, job_errors: [], records: [] },
      { ...row.reasons[0], code: 'missing:configured_output_source', job_id: null, can_view_job: false, job_errors: [], records: [] },
    ] }],
  } });
  render(<OperatingExplanations query={query} category="incomplete" navigate={vi.fn()} onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getByText('无任务查看权限')).toBeVisible());
  expect(screen.queryByRole('button', { name: /查看同步任务/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '查看项目产出' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '填写该周周报' })).not.toBeInTheDocument();
});

it('explains a missing endpoint without presenting an empty successful result', async () => {
  get.mockResolvedValue({ error: { detail: 'Not Found' }, response: new Response(null, { status: 404 }) });
  render(<OperatingExplanations query={query} category="all" navigate={vi.fn()} onClose={vi.fn()} />);
  await screen.findByText('原因说明接口尚不可用，请同步更新后端服务');
  expect(screen.queryByText('当前筛选范围暂无对应问题，数据可能已更新')).not.toBeInTheDocument();
});
