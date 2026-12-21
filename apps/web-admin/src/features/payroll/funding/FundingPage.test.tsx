import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import FundingPage from './FundingPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ erpApi: { GET: get, POST: post }, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));
const caps = (...codes: string[]) => ({ ...EMPTY_CAPABILITIES, operations: Object.fromEntries(codes.map(code => [`payroll.${code}`, true])) });
const reply = (data: unknown) => ({ data, response: new Response() });
const list = { items: [{ id: 3, month: '2026-12', version: 2, created_at: '2027-01-09T01:00:00Z' }], notices: [] };
const group = { scope: 'COMPANY', name: '全公司', entity_id: null, people: 2, ready_people: 1, net: null, known_net: '113.72', known_gross: '125.00', known_withheld: '11.28', pending: { '个税待补': 1 }, sources: { '养老：上月同人锁账 V3': 1, '已核手工调整（现金应发不含 AS）': 1 }, components: {}, extras: { employer_social: null } };
beforeEach(() => { get.mockReset(); post.mockReset(); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('发薪备资与审批表', () => {
  it('项目角色不能直接查看，独立附件授权不继承备资金查询', async () => {
    const ui = render(<FundingPage capabilities={caps('view_attendance_fusion')} />);
    expect(get).not.toHaveBeenCalled();
    ui.rerender(<FundingPage capabilities={caps('export_salary_approval_attachment')} />);
    expect(await screen.findByRole('button', { name: '导出审批用工资表' })).toBeVisible();
    expect(get).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: '生成备资预估' })).not.toBeInTheDocument();
  });

  it('下载审批附件仅调用本月审批表接口，不请求归档、发薪表或工资条', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    vi.stubGlobal('URL', class extends URL { static createObjectURL = () => 'blob:attachment'; static revokeObjectURL = vi.fn(); });
    post.mockResolvedValue(reply({ filename: 'approval.xlsx', audit_id: 42, digest: 'synthetic-digest',
      content_base64: btoa('synthetic-workbook'), mime_type: 'application/octet-stream' }));
    render(<FundingPage capabilities={caps('export_salary_approval_attachment')} />);
    fireEvent.click(await screen.findByRole('button', { name: '导出审批用工资表' }));
    expect(await screen.findByText(/审批核对码 synthetic-digest/)).toBeVisible();
    expect(post.mock.calls).toEqual([['/api/v1/payroll/funding/approval-attachment', { body: { month: expect.stringMatching(/^\d{4}-\d{2}$/) } }]]);
    expect(get).not.toHaveBeenCalled();
    expect(click).toHaveBeenCalledOnce();
  });

  it('不把部分人员小计显示为全公司实发；会话失效立即清除金额', async () => {
    get.mockResolvedValueOnce(reply(list)).mockResolvedValueOnce(reply({ groups: [group], version: 2, previous_version: 3, locked_version: null }));
    render(<FundingPage capabilities={caps('view_funding_estimates')} />);
    const row = (await screen.findByText('全公司')).closest('tr')!;
    expect(within(row).getByText('113.72')).toBeVisible();
    expect(within(row).getByText('1 / 2')).toBeVisible();
    expect(within(row).getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: '导出备资表（Excel）' })).not.toBeInTheDocument();
    fireEvent.click(within(row).getByRole('button'));
    expect(await screen.findByText(/个税待补（1）/)).toBeVisible();
    expect(screen.getByText(/该员工上月归档工资 V3/)).toHaveTextContent('现金应发不含补发应报税金额');
    act(() => window.dispatchEvent(new CustomEvent('erp:auth-expired')));
    expect(screen.queryByText('113.72')).not.toBeInTheDocument();
    expect(await screen.findByText(/已清除页面资料/)).toBeVisible();
  });

  it('原样重试使用相同幂等键，新的生成意图才换键', async () => {
    get.mockResolvedValue(reply({ items: [], notices: [] }));
    post.mockResolvedValueOnce({ response: new Response(null, { status: 503 }), error: { detail: '服务暂不可用' } }).mockResolvedValue(reply({ id: 3, version: 2 }));
    render(<FundingPage capabilities={caps('generate_funding_estimates', 'view_funding_estimates')} />);
    const generate = await screen.findByRole('button', { name: '生成备资预估' });
    fireEvent.click(generate);
    await screen.findByText('服务暂不可用');
    fireEvent.click(generate);
    await screen.findByText('备资预估 V2 已生成');
    expect(post.mock.calls[1]).toEqual(post.mock.calls[0]);
    fireEvent.click(generate);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
    expect(post.mock.calls[2][1].body.idempotency_key).not.toBe(post.mock.calls[1][1].body.idempotency_key);
  });
});
