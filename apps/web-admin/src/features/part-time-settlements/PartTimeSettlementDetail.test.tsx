import { fireEvent, render, screen, within, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { PartTimeSettlementDetail } from './PartTimeSettlementDetail';
const { get, post } = vi.hoisted(() => ({
    get: vi.fn(), post: vi.fn()
}));
vi.mock('../../shared/api/client', () => ({
    erpApi: {
        GET: get, POST: post
    }
}));
beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState(null, '', '/finance/approvals/project-payment/records/7');
});
it.each([false, true])('opens dedicated detail with prior source history and no redirect, finance=%s', async (finance) => {
    const fields = fullFinanceAccess('finance_approval');
    const row = {
        id: 7, version: 1, field_access: fields, approval_type: 'PROJECT_PAYMENT', approved_amount: '1200.00', currency: 'CNY', conclusion: 'APPROVED', project_name: '项目甲', project_code: 'P7', project_match: 'MATCHED', read_status: 'READ', cost_status: 'SUCCEEDED', can_retry: false, can_link_payment: false, application: {
            field_access: fields, source_fields_status: 'unavailable', payment_details: []
        }, processing: [], payments: [], payment_history: [], history: [], attachments: [], jobs: [{
                id: 2, field_access: fields, trigger: 'MANUAL', state: 'SUCCEEDED', attempt_count: 1
            }, {
                id: 1, field_access: fields, trigger: 'EVENT', state: 'FAILED', attempt_count: 2, error_code: 'finance_approval_read_unavailable'
            }]
    };
    get.mockImplementation((path: string) => Promise.resolve({
        data: path.endsWith('/part-time-settlement-lines') ? {
            items: [], total: 0, offset: 0, limit: 20
        } : row, response: new Response()
    }));
    const navigate = vi.fn();
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={{
        ...EMPTY_CAPABILITIES, finance_access: finance, finance_fields: {
            finance_approval: fields
        }, operations: finance ? {
            'integration.view_finance_approval': true
        } : {
            'annotation.view_part_time_settlements_all': true
        }
    }} navigate={navigate}/></AppProviders>);
    expect(await screen.findByRole('tab', { name: '发佣明细' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('1200.00 CNY')).toBeVisible();
    expect(screen.queryByText('读取成功')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: '审批资料' }));
    expect(await screen.findByText('已归集')).toBeVisible();
    expect(screen.getByRole('columnheader', {name: '任务编号'}).closest('.ant-table-sticky-holder')).toBeInTheDocument();
    expect(screen.getByText('读取成功')).toBeVisible();
    expect(screen.getByText('读取失败')).toBeVisible();
    expect(screen.getByText('财务重试')).toBeVisible();
    expect(screen.queryByText('尚未接入')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {
        name: /重读来源/
    })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {
        name: '重试处理'
    })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {
        name: '关联流水'
    })).not.toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
    expect(get.mock.calls.every(call => !String(call[0]).startsWith('/api/v1/integrations/finance-approvals'))).toBe(true);
});
it('opens a rejected payment on its approval materials without an unpaid balance or line request', async () => {
    const fields = fullFinanceAccess('finance_approval');
    get.mockResolvedValue({data: {id: 7, version: 1, conclusion: 'REJECTED', currency: 'CNY', unpaid_amount: '963.28',
        approval_type: 'PROJECT_PAYMENT', field_access: fields, application: {field_access: fields, payment_details: []},
        attachments: [], history: [], processing: [], jobs: [], payments: [], payment_history: []}, response: new Response()});
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} /></AppProviders>);
    expect(await screen.findByRole('tab', {name: '审批资料'})).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByText(/963\.28/)).not.toBeInTheDocument();
    expect(get.mock.calls.some(call => String(call[0]).endsWith('/part-time-settlement-lines'))).toBe(false);
});

it('shows an unavailable attachment manifest alongside a successful approval read on both tabs', async () => {
    const fields = fullFinanceAccess('finance_approval');
    const row = { id: 7, version: 1, approval_type: 'PROJECT_PAYMENT', conclusion: 'APPROVED',
        read_status: 'READ', attachment_read_status: 'UNAVAILABLE', approved_amount: '80.10', currency: 'CNY',
        field_access: fields, application: { field_access: fields, payment_details: [] },
        attachments: [], processing: [], jobs: [], payments: [], payment_history: [], history: [] };
    get.mockImplementation((path: string) => Promise.resolve({
        data: path.endsWith('/part-time-settlement-lines') ? {items: [], total: 0} : row, response: new Response(),
    }));
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} /></AppProviders>);
    expect(await screen.findByText('附件清单暂不可用')).toBeVisible();
    expect(screen.getByText('80.10 CNY')).toBeVisible();
    expect(screen.queryByText('暂无附件')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', {name: '审批资料'}));
    expect(await within(screen.getByRole('region', {name: '来源附件'})).findByText('附件清单暂不可用')).toBeVisible();
    expect(screen.queryByRole('button', {name: '下载附件'})).not.toBeInTheDocument();
});

it.each(['APPROVED', null])('omits restricted lines, preserves readable amounts and masks unavailable currency (conclusion=%s)', async conclusion => {
    const hidden = {read: 'hidden', exportable: false, editable: false};
    const fields = {...fullFinanceAccess('finance_approval'), attachments: hidden, currency: hidden, paid_amount: hidden,
        ...(!conclusion ? {conclusion: hidden} : {})};
    get.mockResolvedValue({data: {id: 7, version: 1, conclusion, currency: null, paid_amount: null, unpaid_amount: '728.57', attachment_read_status: 'UNAVAILABLE',
        approval_type: 'PROJECT_PAYMENT', field_access: fields, application: {field_access: fields, payment_details: []},
        attachments: [], history: [], processing: [], jobs: [], payments: [], payment_history: []}, response: new Response()});
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} /></AppProviders>);
    expect(await screen.findByRole('tab', {name: '审批资料'})).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByRole('tab', {name: '发佣明细'})).not.toBeInTheDocument();
    expect(screen.queryByText('附件清单暂不可用')).not.toBeInTheDocument();
    const summary = screen.getByLabelText('付款摘要');
    expect(within(summary).getByText(/728\.57.*币种无权限/)).toBeVisible();
    expect(within(summary).getByText('已付金额').nextElementSibling).toHaveTextContent('无权限');
    expect(get.mock.calls.some(call => String(call[0]).endsWith('/part-time-settlement-lines'))).toBe(false);
});

it('opens a failed sync link on approval materials and returns to the filtered list', async () => {
    const fields = fullFinanceAccess('finance_approval');
    const source = '/finance/approvals/project-payment?tab=people&search=A';
    window.history.replaceState(null, '', '/finance/approvals/project-payment/records/7?detail_tab=approval&return_to=' + encodeURIComponent(source));
    const navigate = vi.fn();
    get.mockResolvedValue({data: {id: 7, version: 1, conclusion: 'APPROVED', read_status: 'FAILED',
        approval_type: 'PROJECT_PAYMENT', field_access: fields, application: {field_access: fields, payment_details: []},
        attachments: [{occurrence_key: '7:attachment:1', ordinal: 1, name: '发佣.xlsx', field_access: fields, source_field_id: 'file-widget', status: 'UNAVAILABLE'}],
        history: [], processing: [], jobs: [], payments: [], payment_history: []}, response: new Response()});
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={EMPTY_CAPABILITIES} navigate={navigate} /></AppProviders>);
    expect(await screen.findByRole('tab', {name: '审批资料'})).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('1. 发佣.xlsx')).toBeVisible();
    expect(screen.getByText('file-widget')).toBeVisible();
    fireEvent.click(screen.getByRole('button', {name: '返回'}));
    expect(navigate).toHaveBeenCalledWith(source);
});

it('traces duplicate attachment occurrences and coordinates across processing, people and download rows', async () => {
    const fields = fullFinanceAccess('finance_approval');
    const attachments = [10, 2].map(ordinal => ({
        occurrence_key: `7:attachment:${ordinal}`, ordinal, attachment_index: ordinal - 1, name: '相同.xlsx', status: 'CONTROLLED', field_access: fields
    }));
    const processing = [2, 10].map(ordinal => ({
        id: ordinal, occurrence_key: `7:attachment:${ordinal}`, attachment_name: '相同.xlsx', attachment_ordinal: ordinal, sheet_name: '打款明细（请在此表填写）', archive_status: 'ARCHIVED', parse_status: ordinal === 10 ? 'PARTIAL' : 'PARSED', match_status: 'SUCCEEDED', detail_total: ordinal === 10 ? null : '12.30', issues: ordinal === 10 ? [{
                row_number: 3, column: '明细金额', code: 'amount_invalid'
            }] : []
    }));
    const people = [10, 2].map(ordinal => ({
        id: ordinal, record_id: 7, version: 1, name: '同一人员', identity_mask: '000***000', amount: '12.30', subject_code: 'EXT8', association_status: 'MATCHED', can_link: false, remark_available: false, attachment_occurrence: `7:attachment:${ordinal}`, attachment_name: '相同.xlsx', attachment_ordinal: ordinal, sheet_name: '打款明细（请在此表填写）', row_number: 2
    }));
    const row = {
        id: 7, version: 1, field_access: fields, approval_type: 'PROJECT_PAYMENT', approved_amount: '1200.00', currency: 'CNY', conclusion: 'APPROVED', read_status: 'READ', cost_status: 'SUCCEEDED', can_retry: false, can_link_payment: false, application: {
            field_access: fields, source_fields_status: 'unavailable', payment_details: []
        }, processing, payments: [], payment_history: [], history: [], attachments, jobs: []
    };
    const urls = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:synthetic');
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => { });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => { });
    get.mockImplementation((path: string, options) => Promise.resolve({
        data: path.endsWith('/part-time-settlement-lines') ? {
            items: people.filter(person => person.attachment_occurrence === options.params.query.attachment_occurrence), total: 1, offset: 0, limit: 20
        } : path.includes('/attachments/') ? new Blob(['original']) : row, response: new Response()
    }));
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={{
        ...EMPTY_CAPABILITIES, operations: {
            'annotation.view_part_time_settlements_all': true
        }
    }} navigate={vi.fn()}/></AppProviders>);
    await screen.findByText('同一人员');
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择附件' }));
    fireEvent.click(await screen.findByText('10. 相同.xlsx'));
    fireEvent.click(await screen.findByRole('button', {name: '解析异常'}));
    const processingDialog = await screen.findByRole('dialog');
    expect(within(processingDialog).getByText('处理详情')).toBeInTheDocument();
    expect(await within(processingDialog).findByText(/第 3 行.*明细金额.*金额无效/)).toBeInTheDocument();
    fireEvent.click(within(processingDialog).getByRole('button', {name: /关\s*闭|Close/i}));
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining('/part-time-settlement-lines'), expect.objectContaining({
        params: { query: expect.objectContaining({ record_id: 7, attachment_occurrence: '7:attachment:10', offset: 0 }) }
    })));
    fireEvent.click(screen.getByRole('button', {name: '下载附件'}));
    await screen.findAllByText('同一人员');
    expect(get).toHaveBeenCalledWith(expect.stringContaining('/attachments/{attachment_index}'), expect.objectContaining({
        params: {
            path: {
                record_id: 7, attachment_index: 9
            }
        }, parseAs: 'blob'
    }));
    urls.mockRestore();
    revoke.mockRestore();
    click.mockRestore();
});

it('retains uncertain retries and rotates keys after a version reload', async () => {
    let version = 1;
    const fields = fullFinanceAccess('finance_approval');
    get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith('/part-time-settlement-lines') ? { items: [], total: 0 } : {
        id: 7, version, field_access: fields, approval_type: 'PROJECT_PAYMENT', conclusion: 'APPROVED', can_retry: true,
        application: { field_access: fields, payment_details: [] }, processing: [], payments: [], payment_history: [], history: [], attachments: [], jobs: []
    }, response: new Response() }));
    const bodies: {version: number; idempotency_key: string}[] = [];
    post.mockImplementation((_path: string, options: {body: typeof bodies[number]}) => {
        bodies.push(options.body);
        if (bodies.length === 1) return Promise.reject(new Error('网络失败'));
        version += 1;
        return Promise.resolve({data: {id: 1}, response: new Response()});
    });
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={{...EMPTY_CAPABILITIES, finance_access: true, finance_fields: {finance_approval: fields}, operations: {'integration.view_finance_approval': true, 'integration.read_finance_approval': true}}} navigate={vi.fn()} /></AppProviders>);
    fireEvent.click(await screen.findByRole('tab', {name: '审批资料'}));
    fireEvent.click(await screen.findByRole('button', {name: /重读来源/}));
    await screen.findByText('网络失败');
    fireEvent.click(await screen.findByRole('button', {name: /重读来源/}));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toEqual(bodies[0]);
    fireEvent.click(await screen.findByRole('button', {name: /重读来源/}));
    await waitFor(() => expect(bodies).toHaveLength(3));
    expect(bodies[2].version).toBe(2);
    expect(bodies[2].idempotency_key).not.toBe(bodies[1].idempotency_key);
});

it.each([false, true])('uses source eligibility for the cash control and localizes related history, eligible=%s', async eligible => {
    const fields = fullFinanceAccess('finance_approval');
    const row = {id: 7, version: 1, field_access: fields, approval_type: 'PROJECT_PAYMENT', conclusion: 'APPROVED', can_retry: false, can_link_payment: eligible,
      application: {field_access: fields, payment_details: []}, processing: [], payments: [], attachments: [], jobs: [],
      payment_history: [{id: '1:1', action: 'created', created_at: '2026-11-17T01:02:00Z'}],
      history: [{id: 1, subject_code: 'EXT1', created_at: '2026-11-17T01:02:00Z'}]};
    get.mockImplementation((path: string) => Promise.resolve({data: path.endsWith('/part-time-settlement-lines') ? {items: [], total: 0} : row, response: new Response()}));
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={{...EMPTY_CAPABILITIES, finance_access: true, operations: {'annotation.view_cash_journal': true, 'annotation.allocate_cash_entry': true}}} navigate={vi.fn()} /></AppProviders>);
    fireEvent.click(await screen.findByRole('button', {name: '关联历史'}));
    const history = await screen.findByRole('dialog');
    expect(await within(history).findByText('2026-11-17 09:02')).toBeInTheDocument();
    fireEvent.click(within(history).getByRole('button', {name: /关\s*闭|Close/i}));
    fireEvent.click(screen.getByRole('tab', {name: '银行流水'}));
    expect(screen.queryByText('登记')).not.toBeInTheDocument();
    const toggle = await screen.findByRole('button', {name: '流水历史'});
    const bankTable = within(screen.getByRole('region', {name: '关联流水'}));
    expect(bankTable.getByRole('columnheader', {name: '日期'}).closest('.ant-table-sticky-holder')).toBeInTheDocument();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByText('登记')).toBeInTheDocument();
    expect(screen.getByText('2026-11-17 09:02')).toBeInTheDocument();
    expect(screen.queryByText('created')).not.toBeInTheDocument();
    if (eligible) expect(screen.getByRole('button', {name: '关联流水'})).toBeVisible();
    else expect(screen.queryByRole('button', {name: '关联流水'})).not.toBeInTheDocument();
});

it('refreshes parent association history after confirmed new-person linking and remasks protected values', async () => {
    const fields = fullFinanceAccess('finance_approval');
    let linked = false;
    get.mockImplementation((path: string) => {
        if (path.endsWith('/candidates')) return Promise.resolve({data: [], response: new Response()});
        if (path.endsWith('/identity')) return Promise.resolve({data: {identity_number: 'protected-identity'}, response: new Response()});
        if (path.endsWith('/part-time-settlement-lines')) return Promise.resolve({data: {items: [{
            id: 8, record_id: 7, version: linked ? 2 : 1, name: '合成人员', identity_mask: '000***000', amount: '1200.00',
            subject_code: linked ? 'EXTNEW' : null, association_status: linked ? 'MATCHED' : 'PENDING', can_link: !linked,
        }], total: 1}, response: new Response()});
        return Promise.resolve({data: {id: 7, version: 1, field_access: fields, approval_type: 'PROJECT_PAYMENT', conclusion: 'APPROVED',
            application: {field_access: fields, payment_details: []}, processing: [], payments: [], payment_history: [], attachments: [], jobs: [],
            history: linked ? [{id: 3, subject_code: 'EXTNEW', actor: '合成财务', created_at: '2026-11-17T01:02:00Z', confirmation_available: true}] : [],
        }, response: new Response()});
    });
    post.mockImplementation(() => {
        linked = true;
        return Promise.resolve({data: {id: 8, subject_id: 3}, response: new Response()});
    });
    render(<AppProviders><PartTimeSettlementDetail recordId={7} capabilities={{...EMPTY_CAPABILITIES, finance_access: true, finance_fields: {finance_approval: fields}, operations: {
        'integration.view_finance_approval': true, 'annotation.link_part_time_settlement_person': true, 'annotation.reveal_part_time_identity': true,
    }}} navigate={vi.fn()} /></AppProviders>);
    fireEvent.click(await screen.findByRole('button', {name: '关联历史'}));
    const history = await screen.findByRole('dialog');
    expect(within(history).getByText('暂无历史')).toBeInTheDocument();
    fireEvent.click(within(history).getByRole('button', {name: /关\s*闭|Close/i}));
    fireEvent.change(screen.getByLabelText('搜索人员'), {target: {value: '合成'}});
    fireEvent.keyDown(screen.getByLabelText('搜索人员'), {key: 'Enter', code: 'Enter'});
    fireEvent.click(await screen.findByRole('button', {name: '合成人员'}));
    fireEvent.click(await screen.findByRole('button', {name: '查看证件'}));
    expect(await within(screen.getByRole('dialog')).findByText('protected-identity')).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', {name: /关\s*闭|Close/i}));
    fireEvent.click(await screen.findByRole('button', {name: /^关\s*联$/}));
    const dialog = await screen.findByRole('dialog');
    fireEvent.mouseDown(await within(dialog).findByLabelText('关联人员'));
    fireEvent.click(await screen.findByText('新建人员'));
    fireEvent.change(within(dialog).getByLabelText('确认结果'), {target: {value: 'protected-confirmation'}});
    fireEvent.click(within(dialog).getByRole('button', {name: /提.*交/}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    fireEvent.click(await screen.findByRole('button', {name: '关联历史'}));
    const refreshedHistory = await screen.findByRole('dialog');
    expect(await within(refreshedHistory).findByText('EXTNEW')).toBeInTheDocument();
    expect(within(refreshedHistory).getByRole('button', {name: '查看结果'})).toBeInTheDocument();
    fireEvent.click(within(refreshedHistory).getByRole('button', {name: /关\s*闭|Close/i}));
    expect(screen.queryByText('protected-confirmation')).not.toBeInTheDocument();
    expect(screen.queryByText('protected-identity')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', {name: '合成人员'}));
    expect(await within(screen.getByRole('dialog')).findByRole('button', {name: '查看证件'})).toBeInTheDocument();
    expect(screen.getByLabelText('搜索人员')).toHaveValue('合成');
    expect(get.mock.calls.some(call => String(call[0]).endsWith('/confirmation'))).toBe(false);
});
