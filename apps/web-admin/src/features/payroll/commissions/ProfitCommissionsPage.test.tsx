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
    fireEvent.click(screen.getByRole('tab', { name: 'PM 亏损流水' }));
    expect(await screen.findByText('250')).toBeVisible(); expect(screen.getByText('交接单 P1')).toBeVisible();
    expect(screen.queryByRole('button', { name: /录入依据|确认写入|导出标准/ })).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
  it('保存试算只增加版本，必须另外二次确认才发送确认命令', async () => {
    get.mockResolvedValue(reply({ ...data, status: 'PENDING', version: 0, parents: [], can_confirm: false }));
    post.mockResolvedValueOnce(reply(data)).mockResolvedValueOnce(reply({ ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false }));
    page('view','manage','confirm','export'); fireEvent.click(await screen.findByRole('button', { name: '录入依据 / 试算' }));
    fireEvent.click(await screen.findByRole('button', { name: '保存依据并拉取试算' }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0][0]).toContain('/trial');
    expect(post.mock.calls[0][1].body.expected_version).toBe(0);
    await screen.findByText('试算核对中 · V1');
    const confirmButton = screen.getByRole('button', { name: '确认写入' });
    await waitFor(() => expect(confirmButton).toBeEnabled());
    fireEvent.click(confirmButton);
    expect(post).toHaveBeenCalledTimes(1);
    const title = await screen.findByText('确认写入项目提成？');
    const confirm = within(title.closest('[role="dialog"]') as HTMLElement); fireEvent.click(confirm.getByRole('button', { name: '确认写入' }));
    await screen.findByRole('button', { name: '导出标准提成 CSV' });
    expect(post.mock.calls[1][0]).toContain('/confirm'); expect(post.mock.calls[1][1].body.expected_version).toBe(1);
    expect(screen.queryByRole('button', { name: '录入依据 / 试算' })).not.toBeInTheDocument();
  });
  it('过账后只可另试算、确认缺列；补录没有原提成行的工号，不再展示成本或项目拆分', async () => {
    const base = { ...data, status: 'CONFIRMED', project_version: 1, can_confirm: false };
    const input = { employee_no: 'MCE-LATE', kind: 'STAFF', base_amount: '200', factor: '0.6', amount: '120', no_project_commission: true, basis: '本月考核及无项目保底核准' };
    const output = { person_id: 63, name: '合成员工', employee_no: input.employee_no, components: {}, salary_columns: { AH: '0', AI: '120' }, basis: [input.basis] };
    const preview = { ...data, project_version: 1, version: 2, inputs: { assessments: [input] }, results: [output] };
    get.mockResolvedValue(reply(base));
    post.mockResolvedValueOnce(reply(preview)).mockResolvedValueOnce(reply({ ...preview, status: 'CONFIRMED', can_confirm: false }));
    page('view','manage','confirm');
    fireEvent.click(await screen.findByRole('button', { name: '补录绩效依据' }));
    expect(screen.queryByText('共同负责比例（按单项目、角色合计 100%）')).not.toBeInTheDocument();
    const file = new File([JSON.stringify([input])], 'assessments.json', { type: 'application/json' });
    fireEvent.change(await screen.findByLabelText('导入职能绩效模板'), { target: { files: [file] } });
    await screen.findByText(/已暂填 1 行/);
    fireEvent.click(screen.getByRole('button', { name: '保存绩效补充试算' }));
    await screen.findByText('补充待确认 · V2');
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][1].body).toMatchObject({ purpose: 'PERFORMANCE_COMPLETION', expected_version: 1, inputs: { assessments: [input] } });
    fireEvent.click(screen.getByRole('tab', { name: '个人核定 / AH、AI' }));
    expect(await screen.findByText('120')).toBeVisible();
    const review = screen.getByRole('button', { name: '确认补充发布' });
    await waitFor(() => expect(review).toBeEnabled());
    fireEvent.click(review);
    const title = await screen.findByText('确认发布绩效补充？');
    const dialog = title.closest('[role="dialog"]') as HTMLElement;
    fireEvent.click(within(dialog).getByRole('button', { name: '确认补充发布' }));
    await screen.findByText('补充已发布 · V2');
    expect(post.mock.calls[1][1].body).toMatchObject({ expected_version: 2, purpose: 'PERFORMANCE_COMPLETION' });
  });
  it('未解决的经营缺项在管理台可见且不能确认', async () => {
    get.mockResolvedValue(reply({ ...data, issues: ['缺少核定成本：performance'], can_confirm: false })); page('view','confirm');
    expect(await screen.findByText('缺少核定成本：performance')).toBeVisible(); expect(screen.getByRole('button', { name: '确认写入' })).toBeDisabled();
  });
});
