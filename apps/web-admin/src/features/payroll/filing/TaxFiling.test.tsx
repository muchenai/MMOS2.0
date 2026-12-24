import { ConfigProvider } from 'antd';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildNavigation } from '../../../app/navigation';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import MonthlySalaryTrialPage from '../MonthlySalaryTrialPage';
import type { FilingFile, FilingRow, Ledger } from './api';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post } }));
const url = '/api/v1/payroll/tax-filings';
const job = `${url}/exports/{job_id}`;
const ok = (data: unknown) => ({ data, response: new Response() });
const person: FilingRow = {
  history: [], person_id: 16, name: '合成甲', employee_no: 'SYN-16', document_tail: '仅可显示尾号0112', document_type: '居民身份证',
  entity_id: 5, tax_type: '工资薪金', au: '12000.00', aq: '2000.00', compensation: null, compensation_entity_id: null,
  compensation_tax_type: null, compensation_project: '', parts: [], version: 0, state: 'PENDING', source_digest: 'd'.repeat(64),
  issues: ['请核对单报金额'], can_edit: true, reason: '',
};
const file: FilingFile = { entity_id: 5, tax_type: '工资薪金', state: 'READY', people: 1, total: '10500.00', issues: [], digest: 'f'.repeat(64), job_id: null };
const entity = { id: 5, name: '主体甲', can_prepare: true, can_export: false, can_confirm_compensation: true };
const ledger: Ledger = {
  month: '2026-12', entities: [entity, { ...entity, id: 7, name: '主体乙' }],
  document_types: ['居民身份证', '护照'], projects: { 连续劳务: ['其他连续劳务报酬'], 非连续劳务: ['一般劳务报酬所得'] },
  items: [person], files: [{ ...file, state: 'PENDING', issues: ['单报金额未知'] }],
};
function show(...codes: string[]) {
  const capabilities = { ...EMPTY_CAPABILITIES, operations: Object.fromEntries(codes.map(code => [`payroll.${code}`, true])) };
  const items = buildNavigation({ capabilities, canReadAudit: false }).find(group => group.key === 'payroll-management')?.children;
  expect(items?.map(item => item.key)).toContain('/payroll/monthly-trial');
  expect(items?.map(item => item.key)).not.toContain('/payroll/payslips');
  return render(<ConfigProvider theme={{ token: { motion: false } }}><MonthlySalaryTrialPage capabilities={capabilities} /></ConfigProvider>);
}
async function edit(row = person) {
  get.mockResolvedValue(ok({ ...ledger, items: [row] }));
  show('prepare_tax_filing', 'confirm_tax_compensation');
  fireEvent.click(await screen.findByRole('button', { name: row.version ? '更正申报' : '核对分项' }));
  return within(await screen.findByRole('dialog'));
}
async function choose(label: string, text: RegExp) {
  fireEvent.mouseDown(screen.getByRole('combobox', { name: label }));
  fireEvent.click(await screen.findByText(text, { selector: '.ant-select-item-option-content' }));
}

beforeEach(() => { vi.setSystemTime(new Date(2027, 0, 15)); get.mockReset(); post.mockReset(); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('报税准备', () => {
  it('核对历史单报金额、分项与确认人', async () => {
    const item: FilingRow = { ...person, version: 2, history: [{
      version: 1, au: '12000.00', aq: '2000.00', compensation: '0.00', reason: '原始单报决定',
      confirmed_by_id: 880, confirmed_by_name: '', confirmed_at: '2026-12-30T11:00:00Z', source_digest: 'c'.repeat(64),
      parts: [{ entity_id: 5, tax_type: '工资薪金', project: '', amount: '12000.00' }],
    }] };
    get.mockResolvedValue(ok({ ...ledger, items: [item] }));
    show('prepare_tax_filing');
    const tr = (await screen.findByText('合成甲')).closest('tr');
    if (!tr) throw new Error('缺少申报行');
    fireEvent.click(within(tr).getAllByRole('button')[0]);
    expect(await screen.findByText('原始单报决定')).toBeInTheDocument();
    expect(screen.getByText('#880')).toBeInTheDocument();
    expect(screen.getByText('主体甲 · 工资薪金 · 12000.00')).toBeInTheDocument();
  });

  it.each([['确认零元', '0.00', '12000.00'], ['全额单报', '2000.00', '10000.00']])('%s 与未确认区分，使用当月依据确认本人普通收入', async (label, amount, income) => {
    post.mockResolvedValue(ok({ version: 1 }));
    const form = await edit();
    expect(screen.getByText('0112')).toBeInTheDocument();
    expect(screen.queryByText(/仅可显示尾号/)).not.toBeInTheDocument();
    expect(form.getByLabelText('单报金额')).toHaveValue('');
    const submit = form.getByRole('button', { name: '确认申报' });
    expect(submit).toBeDisabled();
    fireEvent.change(form.getByLabelText('单报金额'), { target: { value: '2000.01' } });
    expect(submit).toBeDisabled();
    fireEvent.click(form.getByRole('button', { name: label }));
    expect(form.getByLabelText('普通收入 1')).toHaveValue(income);
    fireEvent.click(submit);
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${url}/confirm`, { body: {
      person_id: 16, month: '2026-12', document_type: '居民身份证', source_digest: person.source_digest, expected_version: 0,
      compensation: amount, compensation_entity_id: amount === '0.00' ? null : 5, compensation_tax_type: amount === '0.00' ? null : '工资薪金',
      compensation_project: '', parts: [{ entity_id: 5, tax_type: '工资薪金', project: '', amount: income }], reason: '', idempotency_key: expect.any(String),
    } }));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(get.mock.calls.every(([path]) => path === url)).toBe(true);
  });

  it('跨主体拆分必须按税类核对所得项目、明确单报扣减分项、逐分核对整月合计', async () => {
    post.mockResolvedValue(ok({ version: 1 }));
    const form = await edit();
    const submit = form.getByRole('button', { name: '确认申报' });
    await choose('证件类型', /^护照$/);
    fireEvent.change(form.getByLabelText('单报金额'), { target: { value: '1500' } });
    expect(form.getByLabelText('普通收入 1')).toHaveValue('10500.00');
    fireEvent.click(form.getByRole('button', { name: '新增分项' }));
    await choose('报税主体 2', /^主体乙$/);
    await choose('收入类型 2', /^连续劳务$/);
    await choose('所得项目 2', /其他连续劳务报酬/);
    await choose('收入类型 2', /^非连续劳务$/);
    expect(form.queryByText('其他连续劳务报酬')).not.toBeInTheDocument();
    await choose('所得项目 2', /一般劳务报酬所得/);
    fireEvent.change(form.getByLabelText('普通收入 1'), { target: { value: '6500.00' } });
    fireEvent.change(form.getByLabelText('普通收入 2'), { target: { value: '4000.01' } });
    expect(submit).toBeDisabled();
    expect(form.getByText('整月差额 0.01')).toBeInTheDocument();
    fireEvent.change(form.getByLabelText('普通收入 2'), { target: { value: '4000.00' } });
    expect(submit).toBeDisabled();
    await choose('单报扣减分项', /主体甲.*工资薪金/);
    fireEvent.click(submit);
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${url}/confirm`, { body: expect.objectContaining({
      document_type: '护照', compensation: '1500.00', compensation_entity_id: 5, compensation_tax_type: '工资薪金',
      parts: [
        { entity_id: 5, tax_type: '工资薪金', project: '', amount: '6500.00' },
        { entity_id: 7, tax_type: '非连续劳务', project: '一般劳务报酬所得', amount: '4000.00' },
      ],
    }) }));
  });

  it('更正提交所见版本及原因，原样重试复用请求键，冲突后必须重读', async () => {
    post.mockResolvedValueOnce({ error: { detail: '回执未知' }, response: new Response(null, { status: 503 }) })
      .mockResolvedValueOnce({ error: { detail: '当前依据变化' }, response: new Response(null, { status: 409 }) });
    const form = await edit({ ...person, aq: '0.00', version: 2, state: 'STALE' });
    expect(form.queryByLabelText('单报金额')).not.toBeInTheDocument();
    const submit = form.getByRole('button', { name: '确认申报' });
    expect(submit).toBeDisabled();
    fireEvent.change(form.getByLabelText('更正原因'), { target: { value: '按新收入更正' } });
    fireEvent.click(submit);
    await form.findByText('回执未知');
    fireEvent.click(submit);
    await form.findByText('当前依据变化');
    expect(submit).toBeDisabled();
    expect(post.mock.calls[0][1].body).toMatchObject({ expected_version: 2, reason: '按新收入更正', compensation: null });
    expect(post.mock.calls[0]).toEqual(post.mock.calls[1]);
    fireEvent.click(form.getByRole('button', { name: '读取最新资料' }));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it('只准备已就绪主体的底表，任务失败可以重提，未授下载和单报权限时不展示对应操作', async () => {
    const files = [...ledger.files, { ...file, entity_id: 7 }];
    get.mockImplementation(async (path, options) => {
      if (path === url) return ok({ ...ledger, entities: ledger.entities.map(e => ({ ...e, can_confirm_compensation: false })),
        items: [{ ...person, can_edit: false }], files });
      if (path === job) return ok(options.params.path.job_id === 8
        ? { id: 8, state: 'FAILED', error: '生成失败，请重试' } : { id: 9, state: 'READY', error: '' });
      throw Error(path);
    });
    post.mockResolvedValueOnce(ok({ id: 8, state: 'QUEUED' })).mockResolvedValueOnce(ok({ id: 9, state: 'QUEUED' }));
    show('prepare_tax_filing');
    fireEvent.click(await screen.findByRole('button', { name: '生成底表' }));
    await screen.findByText('生成失败，请重试');
    fireEvent.click(screen.getByRole('button', { name: '重新生成' }));
    expect(await screen.findByText('#9 · 可下载')).toBeVisible();
    expect(post).toHaveBeenCalledWith(`${url}/exports`, { body: { month: '2026-12', tax_type: '工资薪金', entity_id: 7, digest: file.digest, idempotency_key: expect.any(String) } });
    expect(post.mock.calls[0][1].body.idempotency_key).not.toEqual(post.mock.calls[1][1].body.idempotency_key);
    expect(screen.queryByRole('button', { name: /下载底表|核对分项/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: '月薪明细' })).not.toBeInTheDocument();
  });

  it('下载遇到存储失败允许有准备权限的用户重新生成，旧文件不标记已导出', async () => {
    get.mockImplementation(async (path, options) => {
      if (path === url) return ok({ ...ledger, entities: [{ ...entity, can_export: true }], files: [{ ...file, job_id: 8 }] });
      if (path === job) return ok({ id: options.params.path.job_id, state: 'READY', error: '' });
      if (path === `${job}/download`) return { response: new Response(null, { status: 503 }), error: { detail: '申报文件暂不可读，请重新生成' } };
      throw Error(path);
    });
    post.mockResolvedValue(ok({ id: 10, state: 'QUEUED' }));
    show('prepare_tax_filing', 'export_tax_filing');
    fireEvent.click(await screen.findByRole('button', { name: '下载底表' }));
    await screen.findByText('申报文件暂不可读，请重新生成');
    fireEvent.click(screen.getByRole('button', { name: '重新生成' }));
    expect(await screen.findByText('#10 · 可下载')).toBeVisible();
    expect(screen.queryByText('已导出')).not.toBeInTheDocument();
    expect(screen.queryByText('申报文件暂不可读，请重新生成')).not.toBeInTheDocument();
  });

  it('仅下载授权不显示申报人员和生成入口，下载成功才刷新状态，身份失效清空', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const create = vi.fn(() => 'blob:filing');
    vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = vi.fn(); });
    const blob = new Blob(['mock']);
    get.mockImplementation(async path => {
      if (path === url) return ok({ ...ledger, entities: [{ ...entity, can_prepare: false, can_confirm_compensation: false, can_export: true }],
        items: [], files: [{ ...file, state: create.mock.calls.length ? 'EXPORTED' : 'READY', job_id: 8 }] });
      if (path === job) return ok({ id: 8, state: 'READY', error: '' });
      if (path === `${job}/download`) return ok(blob);
      throw Error(path);
    });
    show('export_tax_filing');
    const download = await screen.findByRole('button', { name: '下载底表' });
    expect(screen.queryByText('合成甲')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '生成底表' })).not.toBeInTheDocument();
    expect(screen.queryByText('已导出')).not.toBeInTheDocument();
    fireEvent.click(download);
    expect(await screen.findByText('已导出')).toBeVisible();
    expect(create).toHaveBeenCalledWith(blob);
    expect(click).toHaveBeenCalledOnce();
    expect(get).toHaveBeenCalledWith(`${job}/download`, expect.objectContaining({ params: { path: { job_id: 8 } }, parseAs: 'blob' }));
    act(() => window.dispatchEvent(new Event('erp:auth-expired')));
    expect(screen.queryByText('主体甲')).not.toBeInTheDocument();
  });

  it('报税工资尚未生成时在确认申报弹窗给出明确阻塞原因，且历史记录优先展示确认人姓名', async () => {
    const missingAu: FilingRow = {
      ...person,
      au: null,
      aq: '0.00',
      version: 1,
      history: [{
        version: 1, au: '0.00', aq: '0.00', compensation: null, reason: '初审',
        confirmed_by_id: 880, confirmed_by_name: '王会计', confirmed_at: '2026-12-30T11:00:00Z', source_digest: 'c'.repeat(64),
        parts: [{ entity_id: 5, tax_type: '工资薪金', project: '', amount: '0.00' }],
      }],
    };
    const form = await edit(missingAu);
    expect(form.getByRole('button', { name: '确认申报' })).toBeDisabled();
    expect(form.getByText(/当前报税工资尚未生成，请先完善月薪试算/)).toBeInTheDocument();
  });
});
