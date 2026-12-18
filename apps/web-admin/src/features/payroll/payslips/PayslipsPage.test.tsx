import { ConfigProvider } from 'antd';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import PayslipsPage from './PayslipsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const root = '/api/v1/payroll/payslips';
const entry = { id: 13, person_id: 27, employee_no: 'SYN-CASE-27', name: '合成甲', department: '标注部', employment_status: 'LEFT', close_version: 2, slip_id: 34, version: 2, state: 'EXPORTED' };
const groups = [{ title: '发薪信息（脱敏）', items: [{ key: 'BC', label: '银行卡尾号', value: '0088' }] }];
const employee = { month: '2027-01', version: 2, reason: '已重新核准：发薪信息', groups };
function show(...codes: string[]) {
  return render(<ConfigProvider theme={{ token: { motion: false } }}><PayslipsPage capabilities={{ ...EMPTY_CAPABILITIES, operations: Object.fromEntries(codes.map(code => [`payroll.${code}`, true])) }} /></ConfigProvider>);
}
function data(path: string) {
  if (path === `${root}/period`) return ok({ month: '2027-01', close_id: 45, version: 2 });
  if (path === `${root}/entries`) return ok({ count: 1, items: [entry] });
  if (path === `${root}/summary`) return ok({ month: '2027-01', version: 2, people: 2, states: { EXPORTED: 2 }, AU: '141.50', BA: '7.20', BB: '121.80' });
  if (path === `${root}/entries/{entry_id}/preview`) return ok(employee);
  if (path === `${root}/entries/{entry_id}/reconcile`) return ok({ ...employee, as_difference: '12.50', internal_reason: '仅核对视图可见', state: 'EXPORTED', events: [] });
  if (path === `${root}/exports` || path === `${root}/settlements`) return ok({ items: [] });
  throw new Error(`未预期路径：${path}`);
}
beforeEach(() => { get.mockReset().mockImplementation(async path => data(path)); post.mockReset(); });

describe('工资条、发薪表与报税表', () => {
  it('没有独立权限不读取；汇总授权只请求全月汇总', async () => {
    const hidden = show('view_monthly_salary_trial');
    expect(get).not.toHaveBeenCalled(); hidden.unmount();
    show('view_payslip_summary');
    expect(await screen.findByText('121.80')).toBeVisible();
    expect(screen.queryByRole('tab', { name: '员工工资条' })).not.toBeInTheDocument();
    expect(get.mock.calls.map(([path]) => path)).toEqual([`${root}/period`, `${root}/summary`]);
  });
  it('展示离职员工，员工预览与 AS 核对分开申请，送达登记绑定所见版本', async () => {
    post.mockResolvedValue(ok({ receipt_id: 90, count: 1 })); show('manage_payslips');
    expect(await screen.findByText('已离职')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '员工版预览' }));
    const drawer = within(await screen.findByRole('dialog'));
    expect(await drawer.findByText('0088')).toBeVisible();
    expect(drawer.queryByText(/补发应报税|仅核对视图可见/)).not.toBeInTheDocument();
    fireEvent.click(drawer.getByRole('button', { name: /close/i }));
    fireEvent.click(screen.getByRole('button', { name: '内部核对/登记送达' }));
    expect(await screen.findByText(/补发应报税差额 12.50/)).toBeVisible();
    fireEvent.change(screen.getByLabelText('线下办理备注'), { target: { value: '合成送达' } });
    fireEvent.click(screen.getByRole('button', { name: '登记已送达' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${root}/entries/{entry_id}/register`, { params: { path: { entry_id: 13 } }, body: { expected_slip_id: 34, action: 'DELIVERED', note: '合成送达', idempotency_key: expect.any(String) } }));
  });
  it('未通过试算核对时不显示生成按钮，底表导出被禁用；试算就绪无需人工锁账即可直接生成工资条和底表', async () => {
    get.mockImplementation(async path => path === `${root}/period` ? ok({ month: '2027-01', close_id: null, version: null, ready: false, state: 'COLLECTING' }) : ok({ count: 0, items: [] }));
    const unready = show('manage_payslips', 'export_salary_settlement');
    await screen.findByText('待算薪核对');
    expect(screen.queryByRole('button', { name: '生成工资条' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: '发薪与报税表' }));
    expect(await screen.findByRole('button', { name: '导出银行发薪表' })).toBeDisabled();
    expect(post).not.toHaveBeenCalled();
    unready.unmount();

    get.mockImplementation(async path => {
      if (path === `${root}/period`) return ok({ month: '2027-01', close_id: null, version: 1, ready: true, state: 'CALCULATED', calculation_id: 88 });
      if (path === `${root}/entries`) return ok({ count: 0, items: [] });
      return ok({ items: [] });
    });
    post.mockResolvedValue(ok({ receipt_id: 91, count: 2 }));
    show('manage_payslips', 'export_salary_settlement');
    await screen.findByText('可生成 V1');
    fireEvent.click(await screen.findByRole('button', { name: '生成工资条' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${root}/generate`, {
      body: { month: expect.stringMatching(/^\d{4}-\d{2}$/), all_staff: false, idempotency_key: expect.any(String) },
    }));
  });
  it('用中文说明导出失败原因，失败文件不能下载', async () => {
    get.mockImplementation(async path => path === `${root}/settlements`
      ? ok({ items: [{ id: 91, close_id: 45, kind: 'BANK', people: 2, state: 'FAILED', attempts: 1, error_code: 'MISSING_FROZEN_BANK' }] })
      : data(path));
    show('export_salary_settlement');
    expect(await screen.findByText('缺少已核对的银行信息')).toBeVisible();
    expect(screen.queryByText('MISSING_FROZEN_BANK')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '下载文件' })).not.toBeInTheDocument();
  });
  it('财务底表走单独入口；核准样板未配置时不伪造下载成功', async () => {
    post.mockResolvedValue({ error: { detail: '报税底表缺少核准配置' }, response: new Response(null, { status: 409 }) });
    show('export_salary_settlement');
    fireEvent.click(await screen.findByRole('button', { name: '导出个税申报表' }));
    expect(await screen.findByText('报税底表缺少核准配置')).toBeVisible();
    expect(post.mock.calls[0]).toEqual([`${root}/settlements`, { body: { close_id: 45, kind: 'TAX', idempotency_key: expect.any(String) } }]);
    expect(screen.queryByRole('button', { name: '下载文件' })).not.toBeInTheDocument();
    expect(get.mock.calls.some(([path]) => path.includes('/entries'))).toBe(false);
  });
  it('身份失效立即清除打开的预览、筛选与表格内容', async () => {
    show('view_payslips');
    fireEvent.click(await screen.findByRole('button', { name: '员工版预览' }));
    await screen.findByText('0088');
    act(() => window.dispatchEvent(new Event('erp:auth-expired')));
    expect(screen.queryByText('0088')).not.toBeInTheDocument();
    expect(screen.queryByText('SYN-CASE-27')).not.toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
