import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Capabilities } from '../../projects/api';
import PayrollCoveragePage from './PayrollCoveragePage';
import { CoveragePersonPanel } from './CoveragePersonPanel';
import { coverageApi, type Desk } from './coverageApi';

vi.mock('./coverageApi', async original => {
  const actual = await original<typeof import('./coverageApi')>();
  return {
    ...actual,
    coverageApi: {
      ...actual.coverageApi,
      desk: vi.fn(),
      precheck: vi.fn(),
      generate: vi.fn(),
      personOptions: vi.fn().mockResolvedValue({ items: [{ person_id: 12, name: '线下实习甲', employee_no: 'INT-01' }] }),
    },
  };
});
const auth = (...codes: string[]) => ({ operations: Object.fromEntries(codes.map(code => [code, true])) }) as Capabilities;
const empty: Desk = { version: '合成规则 V1', tasks: [], profiles: [], bills: [], notices: [], alerts: [], fund_ledger: [], entities: [], count: 0 };
const view = 'payroll.view_housing_fund';
const manage = 'payroll.manage_housing_fund';

describe('人员保障操作台', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(coverageApi.desk).mockResolvedValue(empty);
  });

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

  it('预检与生成是不同操作，核查弹窗展示姓名工号和中文原因且使用同一次预检指纹', async () => {
    vi.mocked(coverageApi.precheck).mockResolvedValue({
      day: '2026-12-15',
      digest: 'a'.repeat(64),
      rows: [{ person_id: 7681, person_name: '', employee_no: '', entity_id: 1, entity_name: '', event_on: '2026-12-15', action: 'ADD', batch_month: '2026-12-01', round: 'MONTH', source: 'HR_EFFECTIVE', pending_id: null }],
      issues: [{ person_id: 7716, person_name: '', employee_no: '', entity_name: '', code: 'STATUS_UNVERIFIED' }],
      person_labels: { '7681': '实习乙 · INT-02', '7716': '实习丙 · INT-03' },
      entity_labels: { '1': '沐晨主体' },
    });
    vi.mocked(coverageApi.generate).mockResolvedValue({ id: 4, object_id: null, status: 'GENERATED', version: null, count: 0, fingerprint: null });
    render(<PayrollCoveragePage capabilities={auth(view, manage)} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: '核查今日增减员变动' }));
    const modal = await screen.findByRole('dialog');
    expect(within(modal).getByText('实习乙 · INT-02')).toBeInTheDocument();
    expect(within(modal).getByText('沐晨主体')).toBeInTheDocument();
    expect(within(modal).getByText('实习丙 · INT-03')).toBeInTheDocument();
    expect(within(modal).getByText('在职状态待核实')).toBeInTheDocument();
    expect(within(modal).queryByText('STATUS_UNVERIFIED')).not.toBeInTheDocument();
    expect(within(modal).queryByText('7716')).not.toBeInTheDocument();
    expect(coverageApi.generate).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole('button', { name: /生成待办/ }));
    await waitFor(() => expect(coverageApi.generate).toHaveBeenCalledWith(expect.any(String), { kind: 'FUND', preview_digest: 'a'.repeat(64) }));
  });

  it('无本月规则时置灰核查与导出按钮，不暴露内部编号表头', async () => {
    vi.mocked(coverageApi.desk).mockResolvedValue({ ...empty, version: null, entities: [] });
    render(<PayrollCoveragePage capabilities={auth(view, manage, 'payroll.export_sensitive_payroll')} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalled());
    expect(screen.getByRole('button', { name: '核查今日增减员变动' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '导出增减员名单' })).toBeDisabled();
    expect(screen.queryByText('人员编号')).not.toBeInTheDocument();
    expect(screen.queryByText('公司主体编号')).not.toBeInTheDocument();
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

  it('雇主责任险参保档案支持五态展示筛选与出险备注入口，支持按姓名或工号搜索', async () => {
    vi.mocked(coverageApi.desk).mockResolvedValue({
      ...empty,
      profiles: [
        {
          id: 7, person_id: 12, employee_no: 'INT-01', name: '线下实习甲', work_no: '', document_tail: '1234',
          company_name: '沐晨', department: '标注部', position: '实习标注员', location: '重庆职场',
          employment_type: 'STUDENT_INTERN', employment_status: 'EMPLOYED', entity_id: 1, entity_name: '沐晨主体',
          entity_enabled: true, state: 'ACTIVE', display_state: 'INSURED', workflow_state: '', effective_on: '2026-12-01',
          start_month: '2026-12', stop_month: null, city: '', account_tail: '', base: null, personal_rate: null, employer_rate: null,
          note: '', created_at: '2026-12-01', version: 1, incidents: [{ id: 1, note: '职场滑倒已报案', attachment_name: 'case.pdf', fingerprint: 'abc', archive: 'READY', created_at: '2026-12-10T00:00:00Z' }],
        },
        {
          id: 8, person_id: 13, employee_no: 'INT-02', name: '线下实习乙', work_no: '', document_tail: '5678',
          company_name: '沐晨', department: '标注部', position: '实习标注员', location: '重庆职场',
          employment_type: 'STUDENT_INTERN', employment_status: 'EMPLOYED', entity_id: 1, entity_name: '沐晨主体',
          entity_enabled: true, state: 'NONE', display_state: 'SHOULD_INSURE', workflow_state: '', effective_on: null,
          start_month: null, stop_month: null, city: '', account_tail: '', base: null, personal_rate: null, employer_rate: null,
          note: '', created_at: '2026-12-01', version: 1, incidents: [],
        },
      ],
      count: 2,
    });
    render(<PayrollCoveragePage capabilities={auth('payroll.view_intern_liability', 'payroll.manage_intern_liability')} />);
    await waitFor(() => expect(coverageApi.desk).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '台账视图' }));
    fireEvent.click(await screen.findByText('参保档案', { selector: '.ant-select-item-option-content' }));
    expect(await screen.findByText('已投保')).toBeVisible();
    expect(screen.getByText('应投保')).toBeVisible();
    // Filter by real backend enum value INSURED -> keeps 线下实习甲 and hides 线下实习乙
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '责任险状态筛选' }));
    fireEvent.click(await screen.findByText('已投保', { selector: '.ant-select-item-option-content' }));
    expect(screen.getByText('线下实习甲')).toBeVisible();
    expect(screen.queryByText('线下实习乙')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '出险备注' })).toBeVisible();
    fireEvent.click(screen.getByText('查看档案'));
    expect(await screen.findByText(/职场滑倒已报案/)).toBeInTheDocument();

    const searchBox = screen.getByPlaceholderText('按姓名或员工编号筛选');
    fireEvent.change(searchBox, { target: { value: '实习甲' } });
    fireEvent.keyDown(searchBox, { key: 'Enter', code: 'Enter' });
    await waitFor(() =>
      expect(coverageApi.desk).toHaveBeenLastCalledWith('LIABILITY', expect.any(String), 0, expect.any(AbortSignal), undefined, '实习甲'),
    );
  });
});
