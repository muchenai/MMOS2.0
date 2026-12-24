import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import MonthlySalaryTrialPage from './MonthlySalaryTrialPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const fail = (status: number, detail: string) => ({ error: { detail }, response: new Response(null, { status }) });
const caps = (allow: boolean, read = true) => ({ ...EMPTY_CAPABILITIES, operations: {
  'payroll.view_monthly_salary_trial': read, 'payroll.import_salary_arrears': allow,
  'payroll.manage_statutory_imports': true, 'payroll.manage_monthly_salary_adjustments': true,
} });
const trial = { month: '2026-12', state: 'EMPTY', items: [], cycle_version: 2, total: 0, sealed_at: null, missing_sources: [], can_lock: false };
const receipt = { batch_id: 37, month: '2026-12', row_count: 2, source_sha256: 'a'.repeat(64) };
const file = new File(['synthetic'], '不应出现在收据中的名字.xlsx');
const button = '导入补发表';

function page(allowed: boolean, read = true) {
  return <MonthlySalaryTrialPage capabilities={caps(allowed, read)} />;
}
async function open() {
  render(page(true), { wrapper: ({ children }) => <ConfigProvider theme={{ token: { motion: false } }}>{children}</ConfigProvider> });
  fireEvent.click(await screen.findByRole('button', { name: button }));
  const dialog = await screen.findByRole('dialog');
  await waitFor(() => expect(dialog).toBeVisible());
  return within(dialog);
}
function choose(modal: ReturnType<typeof within>, selected = file) {
  fireEvent.change(modal.getByLabelText('补发表文件'), { target: { files: [selected] } });
}
beforeEach(() => { vi.setSystemTime(new Date(2027, 0, 15)); get.mockReset().mockResolvedValue(ok(trial)); post.mockReset(); });
afterEach(() => vi.useRealTimers());

it('财务导入和手工调整都不开放补发表；独立授权失去试算前置条件时清除对话框', async () => {
  const view = render(page(false));
  await screen.findByText('本月考勤已确认锁定，暂无明细');
  expect(screen.queryByRole('button', { name: button })).not.toBeInTheDocument();
  view.rerender(page(true));
  fireEvent.click(await screen.findByRole('button', { name: button }));
  choose(within(await screen.findByRole('dialog')));
  view.rerender(page(true, false));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('网络结果未知时复用同一请求键，只发送 multipart 文件，成功显示安全回执并重新读取工资试算', async () => {
  post.mockResolvedValueOnce(fail(503, '暂时不能确认结果')).mockResolvedValueOnce(ok({ ...receipt, reason: '不应展示的原因' }));
  const modal = await open();
  await waitFor(() => expect(modal.getByText(/仅支持考勤已确认锁定/)).toBeVisible());
  expect(modal.getByLabelText('补发表文件')).toHaveStyle({ display: 'none' });
  const submit = modal.getByRole('button', { name: '确认导入' });
  expect(submit).toBeDisabled();
  choose(modal, new File(['invalid'], 'other.csv'));
  expect(modal.getByText(/请选择非空且不超过/)).toBeVisible();
  expect(submit).toBeDisabled();
  choose(modal);
  fireEvent.click(submit);
  expect(await modal.findByText('暂时不能确认结果')).toBeVisible();
  const [path, init] = post.mock.calls[0];
  expect(path).toBe('/api/v1/payroll/arrears/import');
  expect(init.params.query).toEqual({ month: '2026-12', idempotency_key: expect.stringMatching(/^[\da-f-]{36}$/i) });
  const multipart: FormData = init.bodySerializer();
  expect([...multipart.keys()]).toEqual(['file']);
  expect((multipart.get('file') as File).name).toBe('payroll-arrears.xlsx');
  expect((multipart.get('file') as File).size).toBe(file.size);
  fireEvent.click(submit);
  expect(await modal.findByText('批次 #37 已导入 2 行')).toBeVisible();
  expect(modal.queryByText(/文件校验码/)).not.toBeInTheDocument();
  expect(modal.queryByText(receipt.source_sha256)).not.toBeInTheDocument();
  expect(modal.queryByText(/不应出现在|不应展示的原因/)).not.toBeInTheDocument();
  expect(post.mock.calls[1][1].params).toEqual(init.params);
  await waitFor(() => expect(get.mock.calls.filter(([url]) => url === '/api/v1/payroll/monthly-trial')).toHaveLength(2));
});

it('过期状态不盲目重试；修订文件另取请求键', async () => {
  post.mockResolvedValueOnce(fail(409, '第 3 行：该员工调整已更新')).mockResolvedValueOnce(ok(receipt));
  const modal = await open();
  choose(modal);
  const submit = modal.getByRole('button', { name: '确认导入' });
  fireEvent.click(submit);
  await modal.findByText('第 3 行：该员工调整已更新');
  expect(submit).toBeDisabled();
  expect(modal.queryByText(/已导入 2 行/)).not.toBeInTheDocument();
  choose(modal, new File(['corrected'], 'corrected.xlsx'));
  fireEvent.click(submit);
  await modal.findByText('批次 #37 已导入 2 行');
  expect(post.mock.calls[1][1].params.query.idempotency_key).not.toBe(post.mock.calls[0][1].params.query.idempotency_key);
});

it.each([401, 403])('模板下载拒绝（%i）时清除导入文件和已加载页面', async status => {
  const modal = await open();
  choose(modal);
  get.mockResolvedValueOnce(fail(status, '权限已变化'));
  fireEvent.click(modal.getByRole('button', { name: '下载模板及填写说明' }));
  await screen.findByText(/已清除页面资料/);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(get.mock.calls.at(-1)?.[0]).toBe('/api/v1/payroll/arrears/template');
  expect(post).not.toHaveBeenCalled();
});
