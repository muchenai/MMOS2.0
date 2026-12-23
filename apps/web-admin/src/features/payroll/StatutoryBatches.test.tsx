import { ConfigProvider } from 'antd';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import MonthlySalaryTrialPage from './MonthlySalaryTrialPage';
import type { Batch, BatchRow } from './monthlyTrialApi';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const root = '/api/v1/payroll/statutory-batches';
const trialUrl = '/api/v1/payroll/monthly-trial';
const caps = (manage: boolean, confirm: boolean, correct = false) => ({ ...EMPTY_CAPABILITIES, operations: {
  'payroll.correct_statutory_tax': correct,
  'payroll.view_monthly_salary_trial': true, 'payroll.manage_statutory_imports': manage, 'payroll.confirm_statutory_imports': confirm,
} });
const ok = (data: unknown) => ({ data, response: new Response() });
const fail = (status: number, detail: string) => ({ error: { detail }, response: new Response(null, { status }) });
const trial = { month: '2026-12', state: 'EMPTY', items: [], cycle_version: 2, total: 0, sealed_at: null, missing_sources: [], can_lock: false };
const row: BatchRow = { id: 70, retained: false, file_index: 1, template: 'TAX_B2', number: 6, original_issue: 'ambiguous_person', issue: 'ambiguous_person', person_id: null, employee_no: '',
  allowed_decisions: ['SELECT_CANDIDATE'], candidates: [
    { person_id: 11, employee_no: 'MCE_CHOICE', document_tail: '4400', taxable_wage: '1520.00', filing_amount: '920.00', selectable: true },
    { person_id: 12, employee_no: 'MCE_HINT', document_tail: '仅允许尾号6612', taxable_wage: null, selectable: false },
  ], sealed: false, reported_wage: '920.00', reported_tax: '33.25', reported_personal: null, reported_employer: null };
const batch: Batch = { id: 37, salary_month: '2026-12', fee_month: '2027-01', entity_id: 8, entity_name: '核验主体', status: 'REVIEW', version: 4, file_count: 1, row_count: 1,
  issues: [], can_confirm: false, files: [{ index: 1, template: 'TAX_B2', fingerprint: 'test-hash', issue: null, issues: [] }],
  rows: [row], totals: { tax: null, personal_fund: null, employer_fund: null } };
const ready: Batch = { ...batch, can_confirm: true, version: 5, totals: { tax: '33.25', personal_fund: null, employer_fund: null },
  rows: [{ ...row, issue: null, person_id: 11, candidates: [], allowed_decisions: [] }] };
const uuid = /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i;

function serve(current = batch) {
  get.mockImplementation(async (path: string) => {
    switch (path) {
      case '/api/v1/payroll/closing/status': return ok({ state: 'CALCULATED', revision: 9, history: [{ version: 1 }] });
      case trialUrl: return ok(trial);
      case root: return ok({ count: 1, items: [current] });
      case `${root}/entities`: return ok({ items: [{ id: 8, name: '核验主体' }] });
      case `${root}/{batch_id}`: return ok(current);
      default: throw new Error('测试未指定此读取');
    }
  });
}
async function openFinance(manage: boolean, confirm: boolean, current = batch, correct = false) {
  serve(current);
  const view = render(<MonthlySalaryTrialPage capabilities={caps(manage, confirm, correct)} />, {
    wrapper: ({ children }) => <ConfigProvider theme={{ token: { motion: false } }}>{children}</ConfigProvider>,
  });
  fireEvent.click(await screen.findByRole('tab', { name: '个税结果与公积金导入' }));
  await screen.findByRole('button', { name: '查看明细' });
  return view;
}
async function openDetail() {
  fireEvent.click(screen.getByRole('button', { name: '查看明细' }));
  await screen.findByText('逐行核对明细');
  return within(screen.getByRole('dialog'));
}
async function choose(label: string, text: RegExp) {
  fireEvent.mouseDown(screen.getByRole('combobox', { name: label }));
  fireEvent.click(await screen.findByText(text, { selector: '.ant-select-item-option-content' }));
}
beforeEach(() => { get.mockReset(); post.mockReset(); vi.setSystemTime(new Date(2027, 0, 15)); });
afterEach(() => vi.useRealTimers());

describe('个税结果与公积金导入', () => {
  it('默认预填费款所属月为工资归属月 M，也支持切换费款月或选择公积金补缴分类；多文件同批预检不夹带名单或本地文件名', async () => {
    post.mockResolvedValueOnce(fail(503, '预检回执未知')).mockResolvedValueOnce(ok(batch));
    await openFinance(true, false);
    expect(screen.getByRole('columnheader', { name: '公司主体' })).toBeInTheDocument();
    expect(screen.queryByText('公司主体编号')).not.toBeInTheDocument();
    expect(screen.getByText('核验主体')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '上传个税结果/公积金表' }));
    const modal = within(await screen.findByRole('dialog'));
    const fileInput = modal.getByLabelText('个税或公积金文件');
    expect(fileInput).toHaveStyle({ display: 'none' });
    const monthInput = await modal.findByLabelText('费款所属月');
    expect(monthInput).toHaveValue('2026-12');
    const first = new File(['synthetic-one'], '脱敏测试甲.xls'); const second = new File(['synthetic-two'], '脱敏测试乙.xlsx');
    fireEvent.change(modal.getByLabelText('个税或公积金文件'), { target: { files: [first, second] } });
    await waitFor(() => expect(modal.getByText('已选 2 份')).toBeVisible());
    expect(modal.queryByText(first.name)).not.toBeInTheDocument();
    expect(modal.getByRole('button', { name: '上传并检查' })).toBeDisabled();
    await choose('申报或缴存主体', /核验主体/);
    fireEvent.click(modal.getByRole('button', { name: '上传并检查' }));
    await modal.findByText('预检回执未知');
    const [url, init] = post.mock.calls[0];
    expect(url).toBe(`${root}/stage`);
    expect(init.params).toEqual({ query: { salary_month: '2026-12', fee_month: '2026-12', entity_id: 8, idempotency_key: expect.stringMatching(uuid) } });
    const multipart: FormData = init.bodySerializer();
    expect([...multipart.keys()]).toEqual(['files', 'files']);
    expect(multipart.getAll('files')).toEqual([first, second]);
    fireEvent.click(modal.getByRole('button', { name: '上传并检查' }));
    await screen.findByText('逐行核对明细');
    expect(post.mock.calls[1][1].params).toEqual(init.params);
    expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
    expect(screen.queryByText(/已确认导入/)).not.toBeInTheDocument();
  });

  it('只对可办行提供复核，可选人员来自服务端，不会上传候选清单、工资或未经复核的整行', async () => {
    const unresolved: BatchRow = { ...row, id: 71, number: 7, issue: 'person_not_found', allowed_decisions: [], candidates: [] };
    post.mockResolvedValue(ok(ready));
    await openFinance(true, false, { ...batch, rows: [row, unresolved], row_count: 2 });
    const detail = await openDetail();
    const first = within(detail.getByText('1 / 6').closest('tr')!);
    fireEvent.click(first.getAllByRole('button')[0]);
    await waitFor(() => expect(detail.getByText(/MCE_HINT.*6612/)).toBeVisible());
    expect(detail.getByText(/MCE_CHOICE.*分项金额 920.00.*整月报税工资 1520.00/)).toBeVisible();
    expect(detail.queryByText(/仅允许尾号/)).not.toBeInTheDocument();
    expect(within(detail.getByText('1 / 7').closest('tr')!).queryByRole('button', { name: /选择候选人员|合并汇总/ })).not.toBeInTheDocument();
    expect(detail.queryByRole('button', { name: '合并汇总' })).not.toBeInTheDocument();
    fireEvent.click(first.getByRole('button', { name: '选择候选人员' }));
    const form = within(await screen.findByRole('dialog', { name: /选择候选人员/ }));
    expect(form.getByRole('button', { name: '提交本行复核' })).toBeDisabled();
    await choose('候选人员', /MCE_CHOICE/);
    expect(screen.queryByText(/MCE_HINT/, { selector: '.ant-select-item-option-content' })).not.toBeInTheDocument();
    fireEvent.change(form.getByLabelText('复核原因'), { target: { value: '已按来源记录核对' } });
    fireEvent.click(form.getByRole('button', { name: '提交本行复核' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${root}/{batch_id}/review`, { params: { path: { batch_id: 37 } },
      body: { row_id: 70, expected_version: 4, decision: 'SELECT_CANDIDATE', person_id: 11, reason: '已按来源记录核对', idempotency_key: expect.stringMatching(uuid) } }));
    await waitFor(() => expect(screen.getByText('V5')).toBeVisible());
    expect(screen.queryByText(/已确认导入/)).not.toBeInTheDocument();
  });

  it('误传申报底表按文件提示个税结果表用途，分项异常不放行', async () => {
    await openFinance(true, true, { ...batch, files: [{ ...batch.files[0], issue: 'filing_template_instead_of_result' }],
      rows: [{ ...row, income_project: '其他连续劳务报酬', filing_difference: '-600.00', issue: 'filing_total_mismatch', allowed_decisions: [] }] });
    const detail = await openDetail();
    await waitFor(() => expect(detail.getByText(/请选择含应补退税额的个税结果表/)).toBeVisible());
    expect(detail.getByText('其他连续劳务报酬')).toBeVisible();
    expect(detail.getByText('-600.00')).toBeVisible();
    expect(detail.getByText('各主体申报收入合计与整月报税工资不符')).toBeVisible();
    expect(detail.getByRole('button', { name: '确认导入' })).toBeDisabled();
    expect(post).not.toHaveBeenCalled();
  });

  it('同人多分项先选择本张税单的分项，核对已确认的其他税单与补偿后再逐行分拆核对', async () => {
    const partRow: BatchRow = { ...row, template: 'TAX_A', candidates: [], issue: 'filing_part_ambiguous', person_id: 11,
      allowed_decisions: ['SELECT_PART'], filing_parts: [
        { id: 'first', tax_type: '工资薪金', project: '', amount: '920.00' },
        { id: 'second', tax_type: '一次性补偿', project: '', amount: '600.00' },
      ], related_slips: [{ batch_id: 35, entity_id: 9, entity_name: '关联主体', template: 'TAX_B2', project: '其他连续劳务报酬', amount: '1200.00', tax: '88.50' }] };
    post.mockResolvedValueOnce(ok({ ...batch, version: 5, rows: [{ ...partRow, issue: 'multiple_tax_slips', filing_part_id: 'first', allowed_decisions: ['VERIFY_TAX_SLIPS'] }] }))
      .mockResolvedValueOnce(ok({ ...ready, version: 6 }));
    await openFinance(true, true, { ...batch, row_count: 2, rows: [partRow, {
      ...row, id: 74, file_index: 2, number: 8, person_id: 11, issue: null, candidates: [], allowed_decisions: [],
      income_project: '同批项目', reported_wage: '490.00', reported_tax: '11.00',
    }] });
    const detail = await openDetail();
    fireEvent.click(detail.getByRole('button', { name: '选择申报分项' }));
    const select = within(await screen.findByRole('dialog', { name: /选择申报分项/ }));
    expect(select.getByText(/文件 2 第 8 行.*同批项目.*490.00.*11.00/)).toBeInTheDocument();
    fireEvent.change(select.getByLabelText('复核原因'), { target: { value: '核实收入' } });
    expect(select.getByRole('button', { name: '提交本行复核' })).toBeDisabled();
    await choose('申报分项', /工资薪金/);
    fireEvent.click(select.getByRole('button', { name: '提交本行复核' }));
    fireEvent.click(await screen.findByRole('button', { name: '分拆核对' }));
    expect(post.mock.calls[0][1].body).toEqual({ expected_version: 4, row_id: 70, decision: 'SELECT_PART', filing_part_id: 'first', reason: '核实收入', idempotency_key: expect.stringMatching(uuid) });
    const verify = within(await screen.findByRole('dialog', { name: /分拆核对/ }));
    await waitFor(() => expect(verify.getByText(/已选择.*工资薪金/)).toBeVisible());
    expect(verify.getByText(/一次性补偿.*600.00/)).toBeVisible();
    expect(verify.getByText(/批次 #35.*关联主体.*其他连续劳务报酬.*1200.00.*88.50/)).toBeVisible();
    fireEvent.change(verify.getByLabelText('复核原因'), { target: { value: '已核对补偿' } });
    fireEvent.click(verify.getByRole('button', { name: '提交本行复核' }));
    await screen.findByText('V6');
    expect(post.mock.calls[1][1].body).toEqual({ expected_version: 5, row_id: 70, decision: 'VERIFY_TAX_SLIPS', reason: '已核对补偿', idempotency_key: expect.stringMatching(uuid) });
  });

  it('原批次仅变更人员待重核，保留原单的行没有重复复核入口', async () => {
    await openFinance(true, true, { ...batch, row_count: 2, rows: [
      { ...row, person_id: 11, candidates: [], issue: 'filing_recheck_required', allowed_decisions: ['VERIFY_TAX_SLIPS'] },
      { ...row, id: 71, number: 7, person_id: 12, candidates: [], retained: true, issue: null, allowed_decisions: [] },
    ] });
    const detail = await openDetail();
    await waitFor(() => expect(detail.getByText('申报分项已变更，请核对原税单')).toBeVisible());
    expect(detail.getByText('保留原单').closest('tr')).toHaveTextContent('1 / 7');
    expect(detail.getByRole('button', { name: '分拆核对' }).closest('tr')).toHaveTextContent('1 / 6');
    expect(post).not.toHaveBeenCalled();
  });

  it('合并汇总只传这一行的决定。确认需要第二次点击，提交新版本，只有 CONFIRMED 才切回试算', async () => {
    const merge = { ...batch, rows: [{ ...row, issue: 'multiple_tax_slips', person_id: 11, candidates: [], allowed_decisions: ['MERGE_TAX_SLIPS' as const] }] };
    post.mockResolvedValueOnce(ok(ready)).mockResolvedValueOnce(ok({ ...ready, status: 'CONFIRMED' }));
    await openFinance(true, true, merge);
    const detail = await openDetail();
    expect(detail.getByRole('button', { name: '确认导入' })).toBeDisabled();
    fireEvent.click(detail.getByRole('button', { name: '合并汇总' }));
    fireEvent.change(await screen.findByLabelText('复核原因'), { target: { value: '核准同人分拆申报' } });
    fireEvent.click(screen.getByRole('button', { name: '提交本行复核' }));
    await screen.findByText('V5');
    expect(post.mock.calls[0][1].body).toEqual({ expected_version: 4, row_id: 70, decision: 'MERGE_TAX_SLIPS', reason: '核准同人分拆申报', idempotency_key: expect.stringMatching(uuid) });
    fireEvent.click(screen.getByRole('button', { name: '确认导入' }));
    expect(post).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByRole('button', { name: '确认导入并刷新试算' }));
    await screen.findByText('财务批次 #37 已确认导入');
    expect(post).toHaveBeenLastCalledWith(`${root}/{batch_id}/confirm`, { params: { path: { batch_id: 37 } }, body: { expected_version: 5, idempotency_key: expect.stringMatching(uuid) } });
    expect(get.mock.calls.filter(([path]) => path === trialUrl)).toHaveLength(2);
  });

  it('更正确认绑定实际反锁或首锁前版本和草稿修订，普通确认权不能替代更正权', async () => {
    const preLock = {...ready, corrects_version: 0};
    const deniedZero = await openFinance(false, true, preLock);
    expect((await openDetail()).queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
    deniedZero.unmount();
    const correcting = {...ready, corrects_version: 1};
    const denied = await openFinance(false, true, correcting);
    expect((await openDetail()).queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
    denied.unmount();
    await openFinance(false, true, correcting, true);
    fireEvent.click((await openDetail()).getByRole('button', {name:'确认导入'}));
    await screen.findByText(/替换原版本 V1（当前修改次数 9）/);
    post.mockResolvedValueOnce(ok({...correcting, status:'CONFIRMED'}));
    fireEvent.click(screen.getByRole('button', {name:'确认导入并刷新试算'}));
    await screen.findByText('财务批次 #37 已确认导入');
    expect(post.mock.calls[0][1].body).toMatchObject({corrects_version:1, expected_draft_revision:9, expected_version:5});
  });

  it('只有确认权限时不能预检或复核；HTTP 成功但批次仍有阻断时，不宣告入账或刷新试算', async () => {
    post.mockResolvedValueOnce(ok({ ...batch, issues: ['来源快照已变更'], version: 6 }));
    await openFinance(false, true, ready);
    expect(screen.queryByRole('button', { name: '上传个税结果/公积金表' })).not.toBeInTheDocument();
    const detail = await openDetail();
    expect(detail.queryByText('人工复核')).not.toBeInTheDocument();
    fireEvent.click(detail.getByRole('button', { name: '确认导入' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认导入并刷新试算' }));
    await waitFor(() => expect(screen.getByText('暂未通过核对，请先处理下方异常项。')).toBeVisible());
    expect(screen.getByText('来源快照已变更')).toBeVisible();
    expect(screen.getByRole('button', { name: '确认导入' })).toBeDisabled();
    expect(screen.queryByText(/已确认导入/)).not.toBeInTheDocument();
    expect(get.mock.calls.some(([path]) => path.endsWith('/entities'))).toBe(false);
    expect(get.mock.calls.filter(([path]) => path === trialUrl)).toHaveLength(1);
  });

  it.each([
    ['其他批次已确认同一来源或同人扣款，不会重复入账', '其他批次已确认同一来源或同人扣款，不会重复入账'],
    ['导入前请先处理以下问题：invalid_document, person_not_found', '导入前请先处理以下问题：证件信息无法核验、未找到匹配人员'],
  ])('确认返回 409 时保留具体原因且不入账，重读返回 403 时清除资料（%s）', async (message, expected) => {
    post.mockResolvedValue(fail(409, message));
    await openFinance(false, true, ready);
    fireEvent.click((await openDetail()).getByRole('button', { name: '确认导入' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认导入并刷新试算' }));
    await screen.findByText(expected);
    expect(screen.getByRole('button', { name: '确认导入并刷新试算' })).toBeDisabled();
    expect(screen.queryByText(/已确认导入/)).not.toBeInTheDocument();
    get.mockResolvedValueOnce(fail(403, '已撤销授权'));
    fireEvent.click(screen.getByRole('button', { name: '读取最新批次' }));
    await screen.findByText(/已清除页面资料/);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByText('#37')).not.toBeInTheDocument();
    expect(screen.queryByText('33.25')).not.toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('收回导入权限立即清除当前批次；旧权限下的迟到确认回执不能影响试算', async () => {
    let finish!: (r: ReturnType<typeof ok>) => void;
    post.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const view = await openFinance(false, true, ready);
    fireEvent.click((await openDetail()).getByRole('button', { name: '确认导入' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认导入并刷新试算' }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    view.rerender(<MonthlySalaryTrialPage capabilities={caps(false, false)} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '个税结果与公积金导入' })).not.toBeInTheDocument();
    await act(async () => finish(ok({ ...ready, status: 'CONFIRMED' })));
    expect(screen.queryByText(/已确认导入/)).not.toBeInTheDocument();
  });
});
