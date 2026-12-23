import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ApprovalExecutionSettings } from './ApprovalExecutionSettings';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const job = { job_id: 9, instance_code: 'HR-JOB-REVIEW', serial_number: '202610190001', person_name: '张三', employee_no: 'MCE001', approval_type: 'PROBATION_CONVERSION', state: 'REVIEW_REQUIRED', execution_error: '需要人工核实', source_created_at: '2026-10-19T03:00:00Z', effective_at: null, last_checked_at: null, can_retry: true };
const config = { config_id: 1, config_version: 1, company_name: '测试公司', version: 1, enabled: true, enabled_types: ['PROBATION_CONVERSION'], started_at: '2026-10-19T02:00:00Z', valid_until: '2026-12-31T16:00:00Z', runtime_enabled: true, can_manage: true, last_scan_at: null, last_scan_error: '', department_mapping_count: 0, position_mapping_count: 0 };
const operations = { 'integration.configure_hr_approvals': true, 'integration.view_approval_events': true, 'hr.view_people': true };
function renderPage(overrides = {}) { return render(<AppProviders><ApprovalExecutionSettings capabilities={{ ...EMPTY_CAPABILITIES, operations: { ...operations, ...overrides } }} /></AppProviders>); }
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/jobs') ? { total: 1, items: [job] } : { items: [config] })));
  post.mockResolvedValue(ok({ job_id: job.job_id, state: 'PENDING' }));
});

it('loads scoped execution jobs in pages of 20 and resets the offset on search', async () => {
  get.mockImplementation((path: string, options: { params?: { query?: { offset?: number } } }) => Promise.resolve(ok(path.endsWith('/jobs') ? { total: 21, items: [{ ...job, instance_code: options.params?.query?.offset ? 'HR-JOB-PAGE-2' : job.instance_code, serial_number: options.params?.query?.offset ? '202610190002' : job.serial_number }] } : { items: [config] })));
  renderPage();
  expect(await screen.findByText('202610190001')).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/jobs', expect.objectContaining({ params: { path: { config_id: 1 }, query: { q: '', offset: 0, limit: 20 } } }));
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByText('202610190002')).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/jobs', expect.objectContaining({ params: { path: { config_id: 1 }, query: { q: '', offset: 20, limit: 20 } } }));
  const search = screen.getByRole('searchbox', { name: '搜索审批执行任务' });
  fireEvent.change(search, { target: { value: 'HR-JOB-REVIEW' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter', charCode: 13 });
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/jobs', expect.objectContaining({ params: { path: { config_id: 1 }, query: { q: 'HR-JOB-REVIEW', offset: 0, limit: 20 } } })));
});

it('uses server retry eligibility and reloads after a successful idempotent retry', async () => {
  renderPage();
  const section = await screen.findByRole('region', { name: '审批执行任务' });
  fireEvent.click(await within(section).findByRole('button', { name: '重新核验' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/instances/{instance_code}/retry', { params: { path: { instance_code: job.instance_code } }, body: { idempotency_key: expect.any(String) } });
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/jobs'))).toHaveLength(2));
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/jobs') ? { total: 1, items: [{ ...job, can_retry: false, state: 'APPLIED' }] } : { items: [config] })));
  fireEvent.click(screen.getByRole('button', { name: '刷新执行任务' }));
  await waitFor(() => expect(within(section).queryByRole('button', { name: '重新核验' })).not.toBeInTheDocument());
  expect(await within(section).findByText('已生效')).toBeInTheDocument();
});

it.each(['hr.view_people', 'integration.view_approval_events'])('does not fetch execution jobs without %s', async permission => {
  renderPage({ [permission]: false });
  await screen.findByText('测试公司');
  expect(get.mock.calls.every(([path]) => !path.endsWith('/jobs'))).toBe(true);
  expect(screen.queryByRole('region', { name: '审批执行任务' })).not.toBeInTheDocument();
});

it('clears cached execution jobs when retry receives a scope denial', async () => {
  post.mockResolvedValue({ error: { detail: 'denied' }, response: new Response('', { status: 403 }) });
  renderPage();
  fireEvent.click(await screen.findByRole('button', { name: '重新核验' }));
  await screen.findByText(/已清除页面资料/);
  expect(screen.queryByText(job.instance_code)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '重新核验' })).not.toBeInTheDocument();
});

it('ignores a late job response after permission revocation clears the page', async () => {
  let resolveJobs: (value: unknown) => void = () => {};
  get.mockImplementation((path: string) => path.endsWith('/jobs') ? new Promise(resolve => { resolveJobs = resolve; }) : Promise.resolve(ok({ items: [config] })));
  renderPage();
  await screen.findByText('测试公司');
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith('/jobs'))).toBe(true));
  get.mockResolvedValue({ error: { detail: 'denied' }, response: new Response('', { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  await act(async () => resolveJobs(ok({ total: 1, items: [job] })));
  expect(screen.queryByText(job.instance_code)).not.toBeInTheDocument();
});
