import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Capabilities } from '../../projects/api';
import PayrollCoveragePage from './PayrollCoveragePage';
import { CoveragePersonPanel } from './CoveragePersonPanel';
import { coverageApi, type Desk } from './coverageApi';

vi.mock('./coverageApi', async original => {
  const actual = await original<typeof import('./coverageApi')>();
  return { ...actual, coverageApi: { ...actual.coverageApi, desk: vi.fn(), precheck: vi.fn(), generate: vi.fn() } };
});
const auth = (...codes: string[]) => ({ operations: Object.fromEntries(codes.map(code => [code, true])) }) as Capabilities;
const empty: Desk = { version: '合成规则 V1', tasks: [], profiles: [], bills: [], notices: [], alerts: [], fund_ledger: [], entities: [], count: 0 };
const view = 'payroll.view_housing_fund';
const manage = 'payroll.manage_housing_fund';

describe('人员保障操作台', () => {
  beforeEach(() => { vi.clearAllMocks(); vi.mocked(coverageApi.desk).mockResolvedValue(empty); });
  it('普通人事权限不发起保障请求，撤权立即卸载工作台', async () => {
    const { rerender } = render(<PayrollCoveragePage capabilities={auth('hr.view_people')} />);
    expect(screen.getByText('暂无公积金或实习生责任险查看权限')).toBeInTheDocument();
    expect(coverageApi.desk).not.toHaveBeenCalled();
    rerender(<PayrollCoveragePage capabilities={auth(view)} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: '核查今日增减员变动' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '导出增减员名单' })).not.toBeInTheDocument();
    rerender(<PayrollCoveragePage capabilities={auth()} />);
    expect(screen.queryByText('公积金与责任险')).not.toBeInTheDocument();
  });
  it('预检与生成是不同操作，使用同一次预检指纹生成待办', async () => {
    vi.mocked(coverageApi.precheck).mockResolvedValue({ day: '2026-12-15', digest: 'a'.repeat(64), rows: [], issues: [] });
    vi.mocked(coverageApi.generate).mockResolvedValue({ id: 4, object_id: null, status: 'GENERATED', version: null, count: 0, fingerprint: null });
    render(<PayrollCoveragePage capabilities={auth(view, manage)} />);
    fireEvent.click(screen.getByRole('button', { name: '核查今日增减员变动' }));
    const modal = await screen.findByRole('dialog');
    expect(coverageApi.generate).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole('button', { name: /生成待办/ }));
    await waitFor(() => expect(coverageApi.generate).toHaveBeenCalledWith(expect.any(String), { kind: 'FUND', preview_digest: 'a'.repeat(64) }));
  });
  it('人员详情请求按人限定，责任险独立授权不显示公积金办理按钮', async () => {
    const box = render(<CoveragePersonPanel personId={12} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalledWith('FUND', expect.any(String), 0, expect.any(AbortSignal), 12));
    expect(await screen.findByRole('heading', { name: '公积金参保档案' })).toBeVisible();
    expect(await screen.findByText('暂无公积金档案')).toBeVisible();
    box.unmount();
    render(<PayrollCoveragePage capabilities={auth('payroll.view_intern_liability', 'payroll.manage_intern_liability')} />);
    expect(await screen.findByRole('button', { name: '登记/导入月度账单' })).toBeInTheDocument();
    expect(coverageApi.desk).toHaveBeenLastCalledWith('LIABILITY', expect.any(String), 0, expect.any(AbortSignal), undefined);
  });
});
