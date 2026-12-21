import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import ProfitCommissionsPage from './ProfitCommissionsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const reply = (data: unknown) => ({ data, response: new Response() });
const data = { status: 'REVIEW', month: '2026-11', period_start: '2026-10-20', period_end_exclusive: '2026-11-20', version: 1, fingerprint: 'sha', revision_id: 4,
  inputs: {}, parents: [{ parent_id: 1, name: '核对主项目', income: '60000', profit: '15000' }], projects: [{ project_id: 2, name: '逐笔子项目', parent_id: 1, parent_name: '核对主项目', income: '60000', profit: '15000', margin: '0.25' }],
  lines: [], allocations: [], issues: [], losses: [{ person_id: 18, opening: '10000', profit: '15000', offset: '10000', closing: '0', rate: '0.05', mpr: '0.25', commission: '250', basis: '交接单 P1' }], results: [], can_confirm: true };
const caps = (...labels: string[]) => ({ ...EMPTY_CAPABILITIES, operations: Object.fromEntries(labels.map(k => [`payroll.${k}_profit_commissions`, true])) });
function page(...labels: string[]) {
  return render(<ConfigProvider theme={{ token: { motion: false } }}><ProfitCommissionsPage capabilities={caps(...labels)} /></ConfigProvider>);
}
beforeEach(() => { get.mockReset(); post.mockReset(); });

describe('项目利润提成办理', () => {
  it('非薪资权限不能读取页面数据', () => {
    page('manage'); expect(screen.getByText('无权查看项目利润提成')).toBeVisible(); expect(get).not.toHaveBeenCalled();
  });
  it('读者可下钻主项目和非零亏损流水，不能确认、编辑或导出', async () => {
    get.mockResolvedValue(reply(data)); page('view');
    const main = (await screen.findByText('核对主项目')).closest('tr')!;
    fireEvent.click(within(main).getByRole('button')); expect(await screen.findByText('逐笔子项目（#2）')).toBeVisible();
    fireEvent.click(screen.getByRole('tab', { name: 'PM 亏损台账' }));
    expect(await screen.findByText('250')).toBeVisible(); expect(screen.getByText('交接单 P1')).toBeVisible();
    expect(screen.queryByRole('button', { name: /录入数据并试算|确认入账|导出提成表/ })).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
  it('保存试算只增加版本，必须另外二次确认才发送确认命令', async () => {
    get.mockResolvedValue(reply({ ...data, status: 'PENDING', version: 0, parents: [], can_confirm: false }));
    post.mockResolvedValueOnce(reply(data)).mockResolvedValueOnce(reply({ ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false }));
    page('view','manage','confirm','export'); fireEvent.click(await screen.findByRole('button', { name: '录入数据并试算' }));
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
    const confirm = within(title.closest('[role="dialog"]') as HTMLElement); fireEvent.click(confirm.getByRole('button', { name: '确认入账' }));
    await screen.findByRole('button', { name: '导出提成表（CSV）' });
    expect(post.mock.calls[1][0]).toContain('/confirm'); expect(post.mock.calls[1][1].body.expected_version).toBe(1);
    expect(screen.queryByRole('button', { name: '录入数据并试算' })).not.toBeInTheDocument();
  });
  it('过账后只可另试算、确认缺列；补录没有原提成行的工号，不再展示成本或项目拆分', async () => {
    const base = { ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false };
    const input = { employee_no: 'MCE-LATE', kind: 'STAFF', base_amount: '200', factor: '0.6', amount: '120', no_project_commission: true, basis: '本月考核及无项目保底核准' };
    const output = { person_id: 63, name: '合成员工', employee_no: input.employee_no, components: {}, salary_columns: { AH: '0', AI: '120' }, basis: [input.basis] };
    const preview = { ...data, project_version: 1, version: 2, inputs: { assessments: [input] }, results: [output] };
    get.mockResolvedValue(reply(base));
    post.mockResolvedValueOnce(reply(preview)).mockResolvedValueOnce(reply({ ...preview, status: 'CONFIRMED', can_confirm: false }));
    page('view','manage','confirm');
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
    expect(await screen.findByText('120')).toBeVisible();
    const review = screen.getByRole('button', { name: '确认发布补充' });
    await waitFor(() => expect(review).toBeEnabled());
    fireEvent.click(review);
    const title = await screen.findByText('确认发布绩效补充？');
    const dialog = title.closest('[role="dialog"]') as HTMLElement;
    fireEvent.click(within(dialog).getByRole('button', { name: '确认发布补充' }));
    await screen.findByText('补充已发布 · V2');
    expect(post.mock.calls[1][1].body).toMatchObject({ expected_version: 2, purpose: 'PERFORMANCE_COMPLETION' });
  });
  it('未解决的经营缺项在管理台可见且不能确认', async () => {
    get.mockResolvedValue(reply({ ...data, issues: ['缺少核定成本：performance'], can_confirm: false })); page('view','confirm');
    expect(await screen.findByText('缺少核定成本：项目专项绩效')).toBeVisible(); expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  });
  it('支持 CSV 模板导入专员/主管职能绩效，并在亏损与分配台账展示员工姓名和工号', async () => {
    const named = {
      ...data,
      status: 'CONFIRMED',
      project_version: 1,
      can_confirm: false,
      losses: [{ ...data.losses[0], name: '张经理', employee_no: 'MCE-PM-18' }],
    };
    get.mockResolvedValue(reply(named));
    post.mockResolvedValue(reply({ ...named, version: 2 }));
    page('view', 'manage');
    fireEvent.click(await screen.findByRole('tab', { name: 'PM 亏损台账' }));
    expect(await screen.findByText('张经理 · MCE-PM-18（#18）')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '补充职能绩效' }));
    const csv = '员工编号,人员类别,绩效基数,考核系数,绩效金额,核定依据\nMCE-CSV-01,专员/主管,1000,0.8,800,月度考核A档\n';
    const file = new File([csv], 'staff.csv', { type: 'text/csv' });
    fireEvent.change(await screen.findByLabelText('导入职能绩效模板'), { target: { files: [file] } });
    await screen.findByText(/已填入 1 行/);
    fireEvent.click(screen.getByRole('button', { name: '保存补充试算' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/api/v1/payroll/commissions/{month}/trial',
      expect.objectContaining({
        body: expect.objectContaining({
          inputs: {
            assessments: [
              expect.objectContaining({
                employee_no: 'MCE-CSV-01',
                kind: 'STAFF',
                base_amount: '1000',
                factor: '0.8',
                amount: '800',
                basis: '月度考核A档',
              }),
            ],
          },
        }),
      }),
    ));
  });
});
