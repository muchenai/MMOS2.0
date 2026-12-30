import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import ProfitCommissionsPage from './ProfitCommissionsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const reply = (data: unknown) => ({ data, response: new Response() });
const data = {
  status: 'REVIEW',
  month: '2026-11',
  period_start: '2026-10-20',
  period_end_exclusive: '2026-11-20',
  version: 1,
  fingerprint: 'sha',
  revision_id: 4,
  inputs: {},
  parents: [{ parent_id: 1, name: '核对主项目', income: '60000.123456789012345', profit: '15000' }],
  projects: [{ project_id: 2, name: '逐笔子项目', parent_id: 1, parent_name: '核对主项目', income: '60000.123456789', profit: '15000', margin: '0.25' }],
  lines: [],
  allocations: [],
  issues: [],
  issue_labels: [],
  losses: [{ person_id: 18, employee_no: 'MCE-PM-18', name: '张经理', opening: '10000', profit: '15000', offset: '10000', closing: '0', rate: '0.05', mpr: '0.25', commission: '250', basis: '交接单 P1' }],
  results: [],
  can_confirm: true,
};
const caps = (...labels: string[]) => ({ ...EMPTY_CAPABILITIES, operations: Object.fromEntries(labels.map(k => [`payroll.${k}_profit_commissions`, true])) });
function page(...labels: string[]) {
  return render(<ConfigProvider theme={{ token: { motion: false } }}><ProfitCommissionsPage capabilities={caps(...labels)} /></ConfigProvider>);
}
function mockBatchGet(payload: unknown, personItems: unknown[] = [{ person_id: 18, name: '张经理', employee_no: 'MCE-PM-18' }]) {
  get.mockImplementation((path: string) => {
    if (path.includes('/person-options')) return Promise.resolve(reply({ items: personItems }));
    return Promise.resolve(reply(payload));
  });
}

beforeEach(() => { get.mockReset(); post.mockReset(); });

describe('项目利润提成办理', () => {
  it('非薪资权限不能读取页面数据', () => {
    page('manage'); expect(screen.getByText('无权查看项目利润提成')).toBeVisible(); expect(get).not.toHaveBeenCalled();
  });

  it('读者可下钻主项目和非零亏损流水，金额统一保留 2 位小数且不暴露内部 ID', async () => {
    mockBatchGet(data);
    page('view');
    const main = (await screen.findByText('核对主项目')).closest('tr')!;
    expect(within(main).getByText('60,000.12')).toBeVisible();
    fireEvent.click(within(main).getByRole('button'));
    expect(await screen.findByText('逐笔子项目')).toBeVisible();
    expect(screen.queryByText(/#2/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'PM 亏损台账' }));
    expect(await screen.findByText('张经理 · MCE-PM-18')).toBeVisible();
    expect(screen.queryByText(/#18/)).not.toBeInTheDocument();
    expect(screen.getByText('250.00')).toBeVisible();
    expect(screen.getByText('0.00')).toBeVisible();
    expect(screen.getByText('5.00%')).toBeVisible();
    expect(screen.getByText('交接单 P1')).toBeVisible();
    expect(screen.queryByRole('button', { name: /录入数据并试算|确认入账|导出提成表/ })).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it('保存试算只增加版本，隐藏成本校验码与原生 JSON 提示，二次确认才发送确认命令', async () => {
    mockBatchGet({ ...data, status: 'PENDING', version: 0, parents: [], can_confirm: false });
    post.mockResolvedValueOnce(reply(data)).mockResolvedValueOnce(reply({ ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false }));
    page('view', 'manage', 'confirm', 'export');
    fireEvent.click(await screen.findByRole('button', { name: '录入数据并试算' }));
    expect(screen.queryByText(/成本文件校验码/)).not.toBeInTheDocument();
    expect(screen.queryByText(/UTF-8 编码的 JSON/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '下载待核定成本模板（Excel）' })).toBeVisible();
    expect(screen.getByRole('button', { name: '下载职能绩效模板（Excel）' })).toBeVisible();
    fireEvent.click(await screen.findByRole('button', { name: '保存并开始试算' }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0][0]).toContain('/trial');
    expect(post.mock.calls[0][1].body.expected_version).toBe(0);
    await screen.findByText('试算核对中 · V1');
    const confirmButton = screen.getByRole('button', { name: '确认入账' });
    await waitFor(() => expect(confirmButton).toBeEnabled());
    fireEvent.click(confirmButton);
    expect(post).toHaveBeenCalledTimes(1);
    const title = await screen.findByText('确认将提成结果写入月薪？');
    const confirm = within(title.closest('[role="dialog"]') as HTMLElement);
    fireEvent.click(confirm.getByRole('button', { name: '确认入账' }));
    await screen.findByRole('button', { name: '导出提成表（CSV）' });
    expect(post.mock.calls[1][0]).toContain('/confirm');
    expect(post.mock.calls[1][1].body.expected_version).toBe(1);
    expect(screen.queryByRole('button', { name: '录入数据并试算' })).not.toBeInTheDocument();
  });

  it('过账后只可另试算、确认缺列；补录没有原提成行的工号，不再展示成本或项目拆分', async () => {
    const base = { ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false };
    const input = { employee_no: 'MCE-LATE', kind: 'STAFF', base_amount: '200', factor: '0.6', amount: '120', no_project_commission: true, basis: '本月考核及无项目保底核准' };
    const output = { person_id: 63, name: '合成员工', employee_no: input.employee_no, components: {}, salary_columns: { AH: '0', AI: '120' }, basis: [input.basis] };
    const preview = { ...data, project_version: 1, version: 2, inputs: { assessments: [input] }, results: [output] };
    mockBatchGet(base);
    post.mockResolvedValueOnce(reply(preview)).mockResolvedValueOnce(reply({ ...preview, status: 'CONFIRMED', can_confirm: false }));
    page('view', 'manage', 'confirm');
    fireEvent.click(await screen.findByRole('button', { name: '补充职能绩效' }));
    expect(screen.queryByText('共同负责比例（同一项目、同一角色合计 100%）')).not.toBeInTheDocument();
    const file = new File([JSON.stringify([input])], 'assessments.json', { type: 'application/json' });
    fireEvent.change(await screen.findByLabelText('导入职能绩效模板'), { target: { files: [file] } });
    await screen.findByText(/已填入 1 行/);
    fireEvent.click(screen.getByRole('button', { name: '保存补充试算' }));
    await screen.findByText('补充待确认 · V2');
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][1].body).toMatchObject({ purpose: 'PERFORMANCE_COMPLETION', expected_version: 1, inputs: { assessments: [input] } });
    fireEvent.click(screen.getByRole('tab', { name: '个人提成与绩效' }));
    expect(await screen.findByText('120.00')).toBeVisible();
    expect(screen.getByText('合成员工 · MCE-LATE')).toBeVisible();
    expect(screen.queryByText(/#63/)).not.toBeInTheDocument();
    const review = screen.getByRole('button', { name: '确认发布补充' });
    await waitFor(() => expect(review).toBeEnabled());
    fireEvent.click(review);
    const title = await screen.findByText('确认发布绩效补充？');
    const dialog = title.closest('[role="dialog"]') as HTMLElement;
    fireEvent.click(within(dialog).getByRole('button', { name: '确认发布补充' }));
    await screen.findByText('补充已发布 · V2');
    expect(post.mock.calls[1][1].body).toMatchObject({ expected_version: 2, purpose: 'PERFORMANCE_COMPLETION' });
  });

  it('未解决的经营缺项自动去重折叠且不会导致页面滚动锁死', async () => {
    const manyIssues = [
      'allocation:10（项目A）：缺少核定成本：performance',
      'allocation:11（项目A）：缺少核定成本：performance',
      '项目B：缺少核定成本：overage',
      '项目C：缺少核定成本：other',
      '项目D：缺少核定成本：subsidy',
      '项目E：缺少核定成本：part_time',
      '项目F：缺少核定成本：employee_theory',
    ];
    mockBatchGet({ ...data, issues: manyIssues, can_confirm: false });
    page('view', 'confirm');
    expect(await screen.findByText('项目A：缺少核定成本：项目专项绩效（涉及 2 条明细）')).toBeVisible();
    expect(screen.getByRole('button', { name: '展开查看全部 6 项' })).toBeVisible();
    expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  });

  it('支持 CSV 模板导入并在抽屉提交失败时仅在抽屉内提示，不重复弹错', async () => {
    const named = {
      ...data,
      status: 'CONFIRMED',
      project_version: 1,
      can_confirm: false,
      losses: [{ ...data.losses[0], name: '张经理', employee_no: 'MCE-PM-18' }],
    };
    mockBatchGet(named);
    post.mockRejectedValueOnce(new Error('人员类别为「经理」时，请补齐必填项：经理岗位系数'));
    page('view', 'manage');
    fireEvent.click(await screen.findByRole('tab', { name: 'PM 亏损台账' }));
    expect(await screen.findByText('张经理 · MCE-PM-18')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '补充职能绩效' }));
    const csv = '员工编号,人员类别,绩效基数,考核系数,绩效金额,核定依据\nMCE-CSV-01,专员/主管,1000,0.8,800,月度考核A档\n';
    const file = new File([csv], 'staff.csv', { type: 'text/csv' });
    fireEvent.change(await screen.findByLabelText('导入职能绩效模板'), { target: { files: [file] } });
    await screen.findByText(/已填入 1 行/);
    fireEvent.click(screen.getByRole('button', { name: '保存补充试算' }));
    await waitFor(() => expect(screen.getAllByText('人员类别为「经理」时，请补齐必填项：经理岗位系数')).toHaveLength(1));
  });

  it('单项目与开票明细展示中文业务标识与横线缺失日期', async () => {
    mockBatchGet({
      ...data,
      lines: [
        {
          line: 'allocation:23',
          source: 'invoice:20',
          subject: 'acceptance:152',
          source_label: '发票 INV-2026-020',
          line_label: '开票分摊（验收 YS-152）',
          subject_label: '验收单 YS-152',
          project_id: 2,
          project_name: '逐笔子项目',
          parent_id: 1,
          parent_name: '核对主项目',
          day: '2026-11-05',
          period_start: null,
          period_end: null,
          tax_basis: 'INCLUSIVE',
          face: '1000',
          income: '943.3962264150943',
          costs: { performance: null },
          profit: null,
          margin: null,
          sources: ['billing-request:64:pm:630'],
          source_labels: ['开票申请单（验收 YS-152，项目经理：张经理）'],
          issues: [],
        },
      ],
    });
    page('view');
    fireEvent.click(await screen.findByRole('tab', { name: '单项目与开票明细' }));
    expect(await screen.findByText('发票 INV-2026-020 · 开票分摊（验收 YS-152）')).toBeVisible();
    expect(screen.getByText('943.40')).toBeVisible();
    expect(screen.queryByText(/invoice:20|allocation:23/)).not.toBeInTheDocument();
    const row = screen.getByText('逐笔子项目').closest('tr')!;
    fireEvent.click(within(row).getByRole('button'));
    expect(await screen.findByText('验收单 YS-152')).toBeVisible();
    expect(screen.getByText(/开票申请单（验收 YS-152，项目经理：张经理）/)).toBeVisible();
    expect(screen.queryByText(/未知 至 未知/)).not.toBeInTheDocument();
  });
});
