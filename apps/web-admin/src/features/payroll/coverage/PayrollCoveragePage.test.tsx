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
    expect(screen.getByRole('button', { name: '配置办理规则' })).toBeInTheDocument();
    expect(coverageApi.desk).toHaveBeenLastCalledWith('LIABILITY', expect.any(String), 0, expect.any(AbortSignal), undefined);
  });

  it('雇主责任险参保档案支持五态展示筛选与出险备注入口，公积金个人面板展示个人及单位比例', async () => {
    vi.mocked(coverageApi.desk).mockResolvedValueOnce({
      ...empty,
      profiles: [{
        id: 7, person_id: 12, employee_no: 'INT-01', name: '线下实习甲', work_no: '', document_tail: '1234',
        company_name: '沐晨', department: '标注部', position: '实习标注员', location: '重庆职场',
        employment_type: 'STUDENT_INTERN', employment_status: 'EMPLOYED', entity_id: 1, entity_name: '沐晨主体',
        entity_enabled: true, state: 'ACTIVE', display_state: 'PURCHASED', workflow_state: '', effective_on: '2026-12-01',
        start_month: '2026-12', stop_month: null, city: '', account_tail: '', base: null, personal_rate: null, employer_rate: null,
        note: '', created_at: '2026-12-01', version: 1, incidents: [{ id: 1, note: '职场滑倒已报案', attachment_name: 'case.pdf', fingerprint: 'abc', archive: 'READY', created_at: '2026-12-10T00:00:00Z' }],
      }],
      count: 1,
    });
    render(<PayrollCoveragePage capabilities={auth('payroll.view_intern_liability', 'payroll.manage_intern_liability')} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '台账视图' }));
    fireEvent.click(await screen.findByText('参保档案', { selector: '.ant-select-item-option-content' }));
    expect(await screen.findByText('已购买')).toBeVisible();
    expect(screen.getByRole('button', { name: '出险备注' })).toBeVisible();
    fireEvent.click(screen.getByText('查看档案'));
    expect(await screen.findByText(/职场滑倒已报案/)).toBeInTheDocument();
  });
});
