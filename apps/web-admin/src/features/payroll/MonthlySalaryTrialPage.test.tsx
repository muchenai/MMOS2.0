import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../app/AppRoutes';
import { buildNavigation } from '../../app/navigation';
import type { Capabilities } from '../projects/api';
import MonthlySalaryTrialPage from './MonthlySalaryTrialPage';

const get = vi.fn();
vi.mock('../../shared/api/client', () => ({ csrfCookie: () => '', erpApi: { GET: (...args: unknown[]) => get(...args) } }));
const reply = (data: unknown) => ({ data, response: new Response(null, { status: 200 }) });
const caps = (enabled: boolean) => ({ permissions_mode: 'GRANULAR', operations: { 'payroll.view_salary_profiles': true, 'payroll.view_monthly_salary_trial': enabled } }) as unknown as Capabilities;

describe('月薪试算', () => {
  beforeEach(() => get.mockReset());
  it('独立授权控制菜单和直接路由；档案查看权限不触发试算请求', () => {
    const menu = (enabled: boolean) => buildNavigation({ capabilities: caps(enabled), canReadAudit: false }).find(x => x.key === 'payroll-management')?.children?.map(x => x.key);
    expect(menu(true)).toContain('/payroll/monthly-trial');
    expect(menu(false)).not.toContain('/payroll/monthly-trial');
    render(<AppRoutes path="/payroll/monthly-trial" user={{ id: 1 } as never} capabilities={caps(false)} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} />);
    expect(get).not.toHaveBeenCalled();
  });
  it('未封口不显示工资或正式动作', async () => {
    get.mockResolvedValue(reply({ month: '2026-12', state: 'NOT_SEALED', total: 0, items: [], missing_sources: [], can_lock: false }));
    render(<MonthlySalaryTrialPage />);
    const selectedMonth = (screen.getByLabelText('工资归属月') as HTMLInputElement).value;
    expect(await screen.findByText(`${selectedMonth} 的双线考勤尚未封口`)).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /锁账|导出/ })).not.toBeInTheDocument();
  });
  it('展示服务端非空金额、零出勤与待补实发，不在浏览器重算', async () => {
    get.mockResolvedValue(reply({ state: 'PREVIEW', month: '2026-12', cycle_version: 4, sealed_at: '2027-01-08T10:00:00+08:00', total: 1, missing_sources: ['尚无五险实缴'], items: [{ person_id: 1, employee_no: 'MCE_TEST_1', name: '合成员工', salary_line: 'PROJECT', profile_versions: [1], issues: ['缺少年假来源'], columns: { M: '0.0000', AF: '102.35', BB: null } }] }));
    render(<MonthlySalaryTrialPage />);
    expect(await screen.findByText('MCE_TEST_1')).toBeInTheDocument();
    expect(screen.getByText('102.35')).toBeInTheDocument();
    expect(screen.getByText('0.0000')).toBeInTheDocument();
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.getByText('尚无五险实缴')).toBeInTheDocument();
  });
});
