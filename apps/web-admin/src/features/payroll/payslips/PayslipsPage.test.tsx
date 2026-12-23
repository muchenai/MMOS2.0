import { ConfigProvider } from 'antd';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import PayslipsPage from './PayslipsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const root = '/api/v1/payroll/payslips';
const entry = {
  id: 13,
  person_id: 27,
  employee_no: 'SYN-CASE-27',
  name: '合成甲',
  department: '标注部',
  employment_status: 'LEFT',
  close_version: 2,
  slip_id: 34,
  version: 2,
  state: 'EXPORTED',
};
const groups = [{ title: '发薪信息（脱敏）', items: [{ key: 'BC', label: '银行卡尾号', value: '0088' }] }];
const employee = { month: '2027-01', version: 2, reason: '已重新核准：发薪信息', groups };
function show(...codes: string[]) {
  return render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PayslipsPage
        capabilities={{
          ...EMPTY_CAPABILITIES,
          operations: Object.fromEntries(codes.map(code => [`payroll.${code}`, true])),
        }}
      />
    </ConfigProvider>,
  );
}
const option = {
  entity_id: 3,
  entity_name: '发薪甲',
  month: '2027-01',
  version: 2,
  close_id: 45,
  calculation_id: 80,
  people: 1,
  total: '121.80',
  historical: false,
  issues: [],
  rows: [{ name: '合成乙', person_id: 27, employee_no: 'SYN-CASE-27', bank_name: '合成银行', bank_last4: '0018', amount: '121.80' }],
};
async function choose(label: string, text: string) {
  fireEvent.mouseDown(screen.getByRole('combobox', { name: label }));
  fireEvent.click(await screen.findByText(text, { selector: '.ant-select-item-option-content' }));
}
function data(path: string) {
  if (path === `${root}/bank-options`) return ok({ items: [option] });
  if (path === `${root}/period`) return ok({ month: '2027-01', close_id: 45, version: 2, departments: ['标注部', '研发部'] });
  if (path === `${root}/entries`) return ok({ count: 1, items: [entry] });
  if (path === `${root}/summary`) return ok({ month: '2027-01', version: 2, people: 2, states: { EXPORTED: 2 }, AU: '141.50', BA: '7.20', BB: '121.80' });
  if (path === `${root}/entries/{entry_id}/preview`) return ok(employee);
  if (path === `${root}/entries/{entry_id}/reconcile`) {
    return ok({
      ...employee,
      as_difference: '12.50',
      internal_reason: '仅核对视图可见',
      state: 'EXPORTED',
      events: [{ action: 'EXPORTED', actor_id: 9, actor_name: '王财务', at: '2027-01-10T09:30:00+08:00', note: '' }],
    });
  }
  if (path === `${root}/exports` || path === `${root}/settlements`) return ok({ items: [] });
  throw new Error(`未预期路径：${path}`);
}
beforeEach(() => {
  get.mockReset().mockImplementation(async path => data(path));
  post.mockReset();
});

describe('工资条与发薪表', () => {
  it('没有独立权限不读取；汇总授权只请求全月汇总，未核对时展示居中引导空态', async () => {
    const hidden = show('view_monthly_salary_trial');
    expect(get).not.toHaveBeenCalled();
    hidden.unmount();
    show('view_payslip_summary');
    expect(await screen.findByText('121.80')).toBeVisible();
    expect(screen.queryByRole('tab', { name: '员工工资条' })).not.toBeInTheDocument();
    expect(get.mock.calls.map(([path]) => path)).toEqual([`${root}/period`, `${root}/summary`]);
  });

  it('合并重复刷新按钮，部门改下拉选择且带出文件格式标签', async () => {
    show('manage_payslips', 'export_payslips');
    expect(await screen.findByText('合成甲')).toBeVisible();
    expect(screen.getAllByRole('button', { name: /刷\s*新/ })).toHaveLength(1);
    expect(screen.getByText('导出格式')).toBeVisible();
    expect(screen.getByRole('combobox', { name: '部门' })).toBeInTheDocument();
  });

  it('展示离职员工，员工预览与 AS 核对分开申请，办理记录展示经办人姓名不露内部 ID', async () => {
    post.mockResolvedValue(ok({ receipt_id: 90, count: 1 }));
    show('manage_payslips');
    expect(await screen.findByText('已离职')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '员工版预览' }));
    const drawer = within(await screen.findByRole('dialog'));
    expect(await drawer.findByText('0088')).toBeVisible();
    expect(drawer.queryByText(/补发应报税|仅核对视图可见/)).not.toBeInTheDocument();
    fireEvent.click(drawer.getByRole('button', { name: /close/i }));
    fireEvent.click(screen.getByRole('button', { name: '内部核对/登记送达' }));
    expect(await screen.findByText(/补发应报税差额 12.50/)).toBeVisible();
    expect(screen.getByText(/王财务/)).toBeVisible();
    expect(screen.queryByText(/操作人 #9/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('线下办理备注'), { target: { value: '合成送达' } });
    fireEvent.click(screen.getByRole('button', { name: '登记已送达' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(`${root}/entries/{entry_id}/register`, {
        params: { path: { entry_id: 13 } },
        body: { expected_slip_id: 34, action: 'DELIVERED', note: '合成送达', idempotency_key: expect.any(String) },
      }),
    );
  });

  it('试算只能预览，不提供手工生成、导出或送达，旧授权无发薪表入口', async () => {
    get.mockImplementation(async (path, options) => {
      if (path === `${root}/period`) return ok({ close_id: null, ready: true, calculation_id: 88, departments: ['标注部'] });
      if (path === `${root}/entries` && options.params.query.trial) {
        return ok({ count: 1, items: [{ ...entry, slip_id: null, version: null, state: 'TRIAL', trial_groups: groups }] });
      }
      return ok({ count: 0, items: [] });
    });
    show('manage_payslips', 'export_payslips', 'export_salary_settlement');
    await screen.findByText('试算已核对');
    expect(screen.queryByRole('button', { name: '生成工资条' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '发薪表' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('试算预览'));
    fireEvent.click(await screen.findByRole('button', { name: '查看试算' }));
    await waitFor(() => expect(screen.getByText('0088')).toBeVisible());
    expect(screen.queryByRole('button', { name: /导出单人|登记送达/ })).not.toBeInTheDocument();
    expect(get.mock.calls.every(([path]) => [`${root}/entries`, `${root}/period`].includes(path))).toBe(true);
    expect(post).not.toHaveBeenCalled();
  });

  it('生成失败只能按当前归档重试，历史个人版本不可导出或登记', async () => {
    get.mockImplementation(async (path, options) => {
      if (path === `${root}/entries/{entry_id}/reconcile`) {
        return ok({ ...employee, as_difference: '12.50', internal_reason: '仅核对视图可见', state: 'EXPORTED', events: [] });
      }
      if (path !== `${root}/entries`) return data(path);
      if (options.params.query.version === 1) return ok({ count: 1, items: [{ ...entry, version: 1, state: 'DELIVERED' }] });
      return ok({
        count: 1,
        items: [
          post.mock.calls.length
            ? { ...entry, redelivery: true, correction_reason: '核对后调整' }
            : { ...entry, state: 'PENDING', slip_id: null, generation_error: '生成失败' },
        ],
      });
    });
    post.mockResolvedValue(ok({ receipt_id: 91, count: 1 }));
    show('manage_payslips', 'export_payslips');
    fireEvent.click(await screen.findByRole('button', { name: '重试失败项' }));
    expect(await screen.findByText('待补送')).toBeVisible();
    expect(screen.getByText('核对后调整')).toBeVisible();
    expect(post).toHaveBeenCalledWith(`${root}/retry-generation`, { body: { close_id: 45, idempotency_key: expect.any(String) } });
    fireEvent.click(screen.getByText('历史版本'));
    expect(await screen.findByText('已送达')).toBeVisible();
    expect(screen.getByRole('button', { name: '员工版预览' })).toBeVisible();
    expect(screen.queryByRole('button', { name: /导出单人|登记送达|重试失败项/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '核对记录' }));
    await waitFor(() => expect(screen.getByText('暂无办理记录')).toBeVisible());
    expect(screen.queryByRole('button', { name: '登记已送达' })).not.toBeInTheDocument();
  });

  it('用中文说明导出失败原因且不暴露未知英文码与主体编号，失败文件不能下载', async () => {
    get.mockImplementation(async path =>
      path === `${root}/settlements`
        ? ok({
            items: [
              { id: 91, close_id: 45, kind: 'BANK', people: 2, entity_id: 3, entity_name: '发薪甲', state: 'FAILED', attempts: 1, error_code: 'MISSING_FROZEN_BANK', error_message: '缺少已核对的员工银行卡信息' },
              { id: 92, close_id: 45, kind: 'BANK', people: 1, entity_id: 3, entity_name: '发薪甲', state: 'FAILED', attempts: 1, error_code: 'SOME_UNKNOWN_CODE', error_message: '' },
            ],
          })
        : data(path),
    );
    show('export_salary_bank');
    expect(await screen.findByText('缺少已核对的员工银行卡信息')).toBeVisible();
    expect(screen.getByText('导出失败，请重试或联系管理员')).toBeVisible();
    expect(screen.queryByText('MISSING_FROZEN_BANK')).not.toBeInTheDocument();
    expect(screen.queryByText(/SOME_UNKNOWN_CODE/)).not.toBeInTheDocument();
    expect(screen.queryByText('#3')).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /刷\s*新/ })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: '下载文件' })).not.toBeInTheDocument();
  });

  it('独立发薪权限按主体和版本核对脱敏明细，过期任务只能选择历史版本重导', async () => {
    get.mockImplementation(async path => {
      if (path === `${root}/bank-options`) return ok({ items: [option, { ...option, version: 1, close_id: 38, historical: true }] });
      if (path === `${root}/settlements`) return ok({ items: [{ id: 87, entity_id: 3, entity_name: '发薪甲', close_id: 38, version: 1, kind: 'BANK', state: 'READY', available: false }] });
      return data(path);
    });
    post.mockResolvedValue(ok({ id: 91 }));
    show('export_salary_bank');
    expect(await screen.findByText('已失效')).toBeVisible();
    expect(screen.queryByRole('button', { name: '下载文件' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '导出发薪表' })).toBeDisabled();
    await choose('发薪主体', '发薪甲');
    await choose('批次版本', 'V1 · 历史版本');
    expect(screen.getByText('**** 0018')).toBeVisible();
    expect(screen.getByText('合成银行')).toBeVisible();
    expect(screen.getAllByText('121.80')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: '重导历史版' }));
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: '确认重导' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(`${root}/settlements`, {
        body: { kind: 'BANK', close_id: 38, historical: true, entity_id: 3, approval_ref: '', idempotency_key: expect.any(String) },
      }),
    );
    expect(get.mock.calls.every(([path]) => [`${root}/bank-options`, `${root}/settlements`].includes(path))).toBe(true);
  });

  it('接入终审回执的试算不能通过发薪表手动归档，回执完成后统一刷新按归档版本导出', async () => {
    let archived = false;
    get.mockImplementation(async path =>
      path === `${root}/bank-options` && !archived
        ? ok({ items: [{ ...option, close_id: null, issues: ['请等待飞书终审回执完成归档'] }] })
        : data(path),
    );
    post.mockResolvedValue(ok({ id: 92 }));
    show('export_salary_bank');
    await screen.findByRole('button', { name: '导出发薪表' });
    await choose('发薪主体', '发薪甲');
    await choose('批次版本', 'V2 · 待归档');
    expect(screen.getByText('请等待飞书终审回执完成归档')).toBeVisible();
    expect(screen.getByRole('button', { name: '导出发薪表' })).toBeDisabled();
    expect(post).not.toHaveBeenCalled();
    archived = true;
    fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
    await screen.findByRole('button', { name: '导出发薪表' });
    await choose('发薪主体', '发薪甲');
    await choose('批次版本', 'V2 · 已归档');
    fireEvent.click(screen.getByRole('button', { name: '导出发薪表' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(`${root}/settlements`, {
        body: { kind: 'BANK', close_id: 45, historical: false, entity_id: 3, approval_ref: '', idempotency_key: expect.any(String) },
      }),
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('未归档批次检查异常，只对选定主体、批次、终审单号与说明发起归档', async () => {
    get.mockImplementation(async path =>
      path === `${root}/bank-options`
        ? ok({
            items: [
              { ...option, issues: ['合成乙缺少银行卡'] },
              { ...option, entity_id: 9, entity_name: '发薪乙', close_id: null },
            ],
          })
        : data(path),
    );
    post.mockResolvedValue({ error: { detail: '试算版本已变更' }, response: new Response(null, { status: 409 }) });
    show('export_salary_bank');
    await screen.findByRole('button', { name: '导出发薪表' });
    await choose('发薪主体', '发薪甲');
    await choose('批次版本', 'V2 · 已归档');
    expect(screen.getByText('合成乙缺少银行卡')).toBeVisible();
    expect(screen.getByRole('button', { name: '导出发薪表' })).toBeDisabled();
    await choose('发薪主体', '发薪乙');
    expect(screen.getByRole('button', { name: '导出发薪表' })).toBeDisabled();
    await choose('批次版本', 'V2 · 待归档');
    fireEvent.click(screen.getByRole('button', { name: '导出发薪表' }));
    const archive = await screen.findByRole('button', { name: '确认归档' });
    expect(archive).toBeDisabled();
    fireEvent.change(screen.getByLabelText('飞书终审通过单号'), { target: { value: 'SYN-TEST' } });
    expect(archive).toBeEnabled();
    fireEvent.change(screen.getByLabelText('归档确认说明'), { target: { value: '已核对终审' } });
    fireEvent.click(archive);
    await waitFor(() => expect(screen.getByText('试算版本已变更')).toBeVisible());
    expect(post).toHaveBeenCalledWith(`${root}/settlements`, {
      body: {
        kind: 'BANK',
        historical: false,
        entity_id: 9,
        month: expect.stringMatching(/^\d{4}-\d{2}$/),
        calculation_id: 80,
        approval_ref: 'SYN-TEST',
        reason: '已核对终审',
        idempotency_key: expect.any(String),
      },
    });
    expect(screen.queryByRole('button', { name: '下载文件' })).not.toBeInTheDocument();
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

  it('财务只读核对权限可查看 AS 补发应报税差额，不开放送达或异议写操作', async () => {
    show('view_payslips', 'view_payslip_summary');
    fireEvent.click(await screen.findByRole('button', { name: '核对记录' }));
    expect(await screen.findByText(/补发应报税差额 12.50/)).toBeVisible();
    expect(screen.queryByRole('button', { name: /登记已送达|登记线下异议|确认异议已处理/ })).not.toBeInTheDocument();
  });
});
