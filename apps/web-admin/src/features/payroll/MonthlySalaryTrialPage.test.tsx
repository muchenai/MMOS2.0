import { Suspense, type ReactElement } from 'react';
import { ConfigProvider, Grid } from 'antd';
import { act, fireEvent, render as renderUi, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/AppRoutes';
import { buildNavigation } from '../../app/navigation';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import MonthlySalaryTrialPage from './MonthlySalaryTrialPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const render = (ui: ReactElement) => renderUi(ui, { wrapper: ({ children }) => <ConfigProvider theme={{ token: { motion: false } }}>{children}</ConfigProvider> });
const reply = (data: unknown) => ({ data, response: new Response() });
const fail = (status: number, detail: string) => ({ error: { detail }, response: new Response(null, { status }) });
const caps = (enabled = true, extra: Record<string, boolean> = {}) => ({ ...EMPTY_CAPABILITIES,
  operations: { 'payroll.view_salary_profiles': true, 'payroll.view_monthly_salary_trial': enabled, ...extra },
});
const adjustments = { 'payroll.manage_monthly_salary_adjustments': true };
const row = { person_id: 1, employee_no: 'MCE_TEST_1', name: '试算测试人员', salary_line: 'PROJECT', profile_versions: [1],
  adjustment_version: 0, adjustment: null, missing_columns: ['BB'], issues: ['缺少年假来源', 'AN 资格与档案不一致，待核对', 'BB 实发工资为负，请复核代扣归属'], columns: { M: '0.0000', AF: '102.35', BB: null } };
const trial = { month: '2026-12', state: 'PREVIEW', cycle_version: 4, sealed_at: '2027-01-08T10:00:00+08:00', total: 1,
  items: [row], missing_sources: ['尚无五险实缴'], can_lock: false };
const uuid = /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i;

beforeEach(() => { get.mockReset(); post.mockReset(); vi.setSystemTime(new Date(2027, 0, 15)); });
afterEach(() => vi.useRealTimers());

describe('月薪试算', () => {
  it('独立授权控制菜单和直接路由，只有档案查看或调整权限时不读取试算', () => {
    const menu = (enabled: boolean) => buildNavigation({ capabilities: caps(enabled), canReadAudit: false }).find(x => x.key === 'payroll-management')?.children?.map(x => x.key);
    expect(menu(true)).toContain('/payroll/monthly-trial');
    expect(menu(false)).not.toContain('/payroll/monthly-trial');
    render(<AppRoutes path="/payroll/monthly-trial" user={{ id: 1, display_name: '测试用户', employee_no: 'E1', permissions: [] }}
      capabilities={caps(false, adjustments)} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} />);
    expect(get).not.toHaveBeenCalled();
  });

  it('只有单报确认或旧底表授权不应开放申报入口，发薪表权限仅开放工资条菜单', () => {
    const menu = (code: string) => buildNavigation({ capabilities: caps(false, { [`payroll.${code}`]: true }), canReadAudit: false })
      .find(x => x.key === 'payroll-management')?.children?.map(x => x.key);
    for (const code of ['confirm_tax_compensation', 'export_salary_settlement']) {
      expect(menu(code)).not.toContain('/payroll/monthly-trial');
      expect(menu(code)).not.toContain('/payroll/payslips');
    }
    expect(menu('export_salary_bank')).toContain('/payroll/payslips');
    expect(menu('export_salary_bank')).not.toContain('/payroll/monthly-trial');
    expect(menu('prepare_tax_filing')).not.toContain('/payroll/closing');
    expect(get).not.toHaveBeenCalled();
  });

  it('报税工资超过 5,000 且未回填才强提醒，低于阈值、已回零税和财务豁免分开显示', async () => {
    get.mockResolvedValue(reply({ ...trial, total: 4, items: [
      { ...row, columns: { AU: '5000.01', AV: null } },
      { ...row, person_id: 2, employee_no: 'SYN2', columns: { AU: '5000.00', AV: null } },
      { ...row, person_id: 3, employee_no: 'SYN3', columns: { AU: '5100.00', AV: '0.00' } },
      { ...row, person_id: 4, employee_no: 'SYN4', columns: { AU: '5200.00', AV: '0.00' }, source_refs: { tax_waiver: '21' } },
    ] }));
    render(<MonthlySalaryTrialPage capabilities={caps()} />);
    const high = await screen.findByText('报税工资超过 5,000 元，个税未回填');
    expect(high.closest('tr')).toHaveTextContent('MCE_TEST_1');
    expect(screen.getByText('个税待回填').closest('tr')).toHaveTextContent('SYN2');
    expect(screen.getByText('0.00').closest('tr')).toHaveTextContent('SYN3');
    expect(screen.getByText('已豁免').closest('tr')).toHaveTextContent('SYN4');
  });

  it('桌面端固定实发、核对及操作列，窄屏只保留表内横滚', async () => {
    get.mockResolvedValue(reply(trial));
    const screens = vi.spyOn(Grid, 'useBreakpoint').mockReturnValue({ lg: true });
    try {
      const view = render(<MonthlySalaryTrialPage capabilities={caps(true, adjustments)} />);
      await screen.findByRole('button', { name: '调整薪资' });
      const titles = ['实发工资', '核对提示', '操作'];
      for (const name of titles) {
        expect(screen.getByRole('columnheader', { name })).toHaveClass('ant-table-cell-fix-end');
      }
      screens.mockReturnValue({ xs: true });
      view.rerender(<MonthlySalaryTrialPage capabilities={caps(true, adjustments)} />);
      for (const name of titles) {
        expect(screen.getByRole('columnheader', { name })).not.toHaveClass('ant-table-cell-fix-end');
      }
      expect(screen.getByRole('button', { name: '调整薪资' })).toBeInTheDocument();
    } finally {
      screens.mockRestore();
    }
  });

  it('未锁定不显示工资或正式动作', async () => {
    get.mockResolvedValue(reply({ ...trial, state: 'NOT_SEALED', total: 0, items: [] }));
    render(<MonthlySalaryTrialPage capabilities={caps()} />);
    expect(await screen.findByText('2026-12 的月度考勤尚未确认锁定')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /锁账|归档|发薪|导出|调整薪资/ })).not.toBeInTheDocument();
  });

  it('显示格式化金额与天数、中文业务提示与去技术化来源，对只读人员隐藏财务页签和写操作，展开不泄露证件、卡号', async () => {
    get.mockResolvedValue(reply({ ...trial, items: [{
      ...row,
      source_refs: { attendance: '1@9' },
      issues: [...row.issues, 'FULL_TIME 须有生效的月薪底薪；请核实末段 p_unit 与人员类型'],
      columns: { ...row.columns, L: '21', M: '0.0000', AA: '4285.7142857', G: 'FULL_TIME', BC: '卡号测试标记', BE: '证件测试标记' },
    }] }));
    render(<MonthlySalaryTrialPage capabilities={caps()} />);
    await screen.findByText('MCE_TEST_1');
    expect(screen.getByText('102.35')).toBeVisible();
    expect(screen.getByText('4285.71')).toBeVisible();
    expect(screen.getByText('21.00')).toBeVisible();
    expect(screen.getByText('0.00')).toBeVisible();
    expect(screen.queryByText('4285.7142857')).not.toBeInTheDocument();
    expect(screen.queryByText('0.0000')).not.toBeInTheDocument();
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.getByText('尚无五险实缴')).toBeVisible();
    expect(screen.queryByRole('tab', { name: '个税结果与公积金导入' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '调整薪资' })).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByText('MCE_TEST_1').closest('tr')!).getByRole('button'));
    expect(await screen.findByText('待补充项：实发工资')).toBeVisible();
    expect(screen.getByText(/考勤已锁定（第 9 版）/)).toBeVisible();
    expect(screen.queryByText(/1@9/)).not.toBeInTheDocument();
    expect(screen.getByText(/全职员工须配置生效中的月薪底薪/)).toBeVisible();
    expect(screen.queryByText(/FULL_TIME|p_unit/)).not.toBeInTheDocument();
    expect(screen.getByText('全职')).toBeVisible();
    expect(screen.getByText('稳岗补贴资格与档案不一致，待核对')).toBeVisible();
    expect(screen.getByText('实发工资为负，请复核代扣归属')).toBeVisible();
    expect(screen.queryByText(/^(AU|BB|BA|AA|L|M|O|P) /)).not.toBeInTheDocument();
    expect(screen.queryByText(/卡号测试标记|证件测试标记/)).not.toBeInTheDocument();
    expect(get.mock.calls.every(([path]) => path === '/api/v1/payroll/monthly-trial')).toBe(true);
  });

  it('整月汇总核对按需请求，显示待补人数、可用小计和服务端分主体差额', async () => {
    get.mockResolvedValueOnce(reply(trial)).mockResolvedValueOnce(reply({ month: '2026-12', state: 'INCOMPLETE', can_lock: false,
      company: { name: '公司整体', entity_id: null, people: 8, ready_people: 3, totals: null, difference: null },
      entities: [{ name: '测试主体', entity_id: 9, people: 2, ready_people: 2, totals: { AU: '172.00', AS: '11.00', BA: '36.00', BB: '124.11' }, difference: '0.89' }] }));
    render(<MonthlySalaryTrialPage capabilities={caps()} />);
    await screen.findByText('MCE_TEST_1');
    expect(get).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: '整月汇总核对' }));
    const modal = within(await screen.findByRole('dialog'));
    const company = (await modal.findByText('公司整体')).closest('tr')!;
    await waitFor(() => expect(within(company).getByText('5')).toBeVisible());
    expect(within(modal.getByText('公司整体').closest('tr')!).getAllByText('—')).toHaveLength(5);
    expect(within(modal.getByText('测试主体').closest('tr')!).getByText('0.89')).toBeVisible();
    expect(modal.queryByRole('button', { name: /锁账|归档|发薪/ })).not.toBeInTheDocument();
    expect(get).toHaveBeenLastCalledWith('/api/v1/payroll/monthly-trial/reconciliation', expect.objectContaining({ params: { query: { month: '2026-12' } } }));
  });

  it('路由传递操作权限，校验扣款和补发依据，原样重试复用 UUID，成功后读取最新服务端试算', async () => {
    const adjusted = { ...row, adjustment_version: 3, adjustment: { amounts: { AM: null, AQ: '0.00', AR: '0.00', AS: '0.00', AT: '0.00' },
      reason: '上次核对', approval_ref: '', arrears_formula: '', taxable_arrears_formula: '' } };
    get.mockResolvedValueOnce(reply({ ...trial, items: [adjusted] })).mockResolvedValue(reply({ ...trial, items: [{ ...row, columns: { BB: '246.80' } }] }));
    post.mockResolvedValueOnce(fail(503, '暂时无法确认保存结果')).mockResolvedValue(reply({ person_id: 1, version: 4 }));
    render(<Suspense><AppRoutes path="/payroll/monthly-trial" user={{ id: 1, display_name: '测试用户', employee_no: 'E1', permissions: [] }}
      capabilities={caps(true, adjustments)} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} /></Suspense>);
    fireEvent.click(await screen.findByRole('button', { name: '调整薪资' }));
    const form = within(await screen.findByRole('dialog'));
    expect(form.getByLabelText('调整原因')).toHaveValue('上次核对');
    expect(form.getByLabelText('扣款金额')).toHaveAttribute('placeholder', expect.stringContaining('负数'));
    expect(form.queryByLabelText('补发计算过程')).not.toBeInTheDocument();
    fireEvent.change(form.getByLabelText('补发金额'), { target: { value: '20.50' } });
    await waitFor(() => expect(form.getByLabelText('补发计算过程')).toBeVisible());
    fireEvent.change(form.getByLabelText('扣款金额'), { target: { value: '3.25' } });
    fireEvent.click(form.getByRole('button', { name: '保存并刷新' }));
    await waitFor(() => {
      expect(form.getByText('扣款请填写负数或 0，最多两位小数')).toBeVisible();
      expect(form.getByText('补发金额不为 0 时，请填写计算过程')).toBeVisible();
    });
    expect(post).not.toHaveBeenCalled();
    fireEvent.change(form.getByLabelText('补发计算过程'), { target: { value: '10+10.50' } });
    fireEvent.change(form.getByLabelText('扣款金额'), { target: { value: '-3.25' } });
    fireEvent.click(form.getByRole('button', { name: '保存并刷新' }));
    await form.findByText('暂时无法确认保存结果');
    const body = { month: '2026-12', expected_version: 3, idempotency_key: expect.stringMatching(uuid),
      amounts: { AM: null, AQ: '0.00', AR: '20.50', AS: '0.00', AT: '-3.25' }, reason: '上次核对', approval_ref: '', arrears_formula: '10+10.50', taxable_arrears_formula: '' };
    expect(post).toHaveBeenCalledWith('/api/v1/payroll/monthly-trial/adjustments/{person_id}', { params: { path: { person_id: 1 } }, body });
    fireEvent.click(form.getByRole('button', { name: '保存并刷新' }));
    await screen.findByText('246.80');
    expect(post.mock.calls[1]).toEqual(post.mock.calls[0]);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it.each([401, 403])('保存返回 %i 时清除工资、编辑表单和已输入的筛选条件', async status => {
    get.mockResolvedValue(reply({ ...trial, items: [{ ...row, adjustment_version: 2, adjustment: { amounts: { AM: null, AQ: '0', AR: '0', AS: '0', AT: '0' }, reason: '私有原因' } }] }));
    post.mockResolvedValue(fail(status, '拒绝操作'));
    render(<MonthlySalaryTrialPage capabilities={caps(true, adjustments)} />);
    await screen.findByText('MCE_TEST_1');
    fireEvent.change(screen.getByLabelText('员工编号'), { target: { value: '待查员工' } });
    fireEvent.click(screen.getByRole('button', { name: '调整薪资' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '保存并刷新' }));
    await screen.findByText(/已清除页面资料/);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByText('MCE_TEST_1')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(/私有原因|待查员工/)).not.toBeInTheDocument();
  });

  it('换月立即清理筛选和已加载金额，旧月份的延迟响应不能覆盖当前月份', async () => {
    let finish!: (response: ReturnType<typeof reply>) => void;
    get.mockResolvedValueOnce(reply(trial)).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
      .mockResolvedValue(reply({ ...trial, month: '2026-11', items: [{ ...row, employee_no: 'MCE_NEW_MONTH' }] }));
    render(<MonthlySalaryTrialPage capabilities={caps()} />);
    await screen.findByText('MCE_TEST_1');
    fireEvent.change(screen.getByLabelText('员工编号'), { target: { value: '旧月筛选' } });
    fireEvent.click(screen.getByRole('button', { name: /^刷\s*新$/ }));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    fireEvent.mouseDown(screen.getByLabelText('工资归属月'));
    fireEvent.click(screen.getByLabelText('工资归属月'));
    fireEvent.click(await screen.findByTitle('2026-11'));
    await screen.findByText('MCE_NEW_MONTH');
    expect(screen.getByLabelText('员工编号')).toHaveValue('');
    await act(async () => finish(reply(trial)));
    expect(screen.queryByText('MCE_TEST_1')).not.toBeInTheDocument();
    expect(get.mock.calls[1][1].signal.aborted).toBe(true);
  });

  it('存在多段薪档时提供分段计薪核定弹窗并提交各段计薪天数', async () => {
    const segmented = {
      ...row,
      columns: { ...row.columns, O: '13.5' },
      rate_approval_version: 0,
      rate_segments: [
        { segment_key: '101', version_id: 101, version_no: 1, kind: 'FULL_TIME', starts_on: '2026-12-01', ends_on: '2026-12-10', working_capacity: '8', paid_capacity: '8' },
        { segment_key: '102', version_id: 102, version_no: 2, kind: 'FULL_TIME', starts_on: '2026-12-11', ends_on: '2026-12-31', working_capacity: '13', paid_capacity: '13' },
      ],
    };
    get.mockResolvedValueOnce(reply({ ...trial, items: [segmented] })).mockResolvedValue(reply(trial));
    post.mockResolvedValue(reply({ id: 5, person_id: 1, month: '2026-12', version: 1, mode: 'REGULAR', source_ref: 'RATE-2026-12-1', basis_digest: 'd'.repeat(64), reason: '请假发生在前段' }));
    render(<MonthlySalaryTrialPage capabilities={caps(true, adjustments)} />);
    fireEvent.click(await screen.findByRole('button', { name: '分段计薪核定' }));
    const dialog = within(await screen.findByRole('dialog'));
    fireEvent.change(dialog.getByLabelText(/V1（2026-12-01/), { target: { value: '4.5' } });
    fireEvent.change(dialog.getByLabelText(/V2（2026-12-11/), { target: { value: '9' } });
    fireEvent.change(dialog.getByLabelText('核定说明'), { target: { value: '请假发生在前段' } });
    fireEvent.click(dialog.getByRole('button', { name: '保存分段核定' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/api/v1/payroll/monthly-trial/rate-approvals/{person_id}',
      expect.objectContaining({
        params: { path: { person_id: 1 } },
        body: expect.objectContaining({
          month: '2026-12',
          expected_version: 0,
          mode: 'REGULAR',
          paid_days: { '101': '4.5', '102': '9' },
          reason: '请假发生在前段',
        }),
      }),
    ));
  });
});
