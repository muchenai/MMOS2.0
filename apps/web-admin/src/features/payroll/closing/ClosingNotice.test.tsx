import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ClosingNotice from './ClosingNotice';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({ erpApi: { POST: post }, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));
const props = { month: '2026-12', revision: 3, reload: vi.fn(), onDenied: vi.fn() };
const base = { id: 17, state: 'SENT', attempts: 1, error_code: '' };

beforeEach(() => { vi.clearAllMocks(); });
describe('关账页本人通知', () => {
  it.each([
    ['TAX_MISSING', '本月个税资料不全，尚未登记免扣'],
    ['IDENTITY_UNVERIFIED', '身份证件缺失或核验异常'],
    ['BENEFIT_DIFFERENCE', '五险或公积金对账有差额'],
    ['MONTH_DIFFERENCE', '全月金额核对不一致'],
    ['NEGATIVE_NET', '实发工资为负'],
  ])('显示 %s 的原因和本次修订，不重复提供已送达的补发动作', (kind, label) => {
    render(<ClosingNotice {...props} notice={{ ...base, kind }} />);
    expect(screen.getByText(`算薪前提醒 · ${label}`)).toBeVisible();
    expect(screen.getByText(/当前修改次数 3；通知状态：已发送/)).toBeVisible();
    expect(screen.queryByRole('button', { name: '重新发送提醒' })).not.toBeInTheDocument();
  });

  it('送达未知须先核实；补发沿用原事件、归属月与幂等键', async () => {
    post.mockResolvedValueOnce({ response: new Response(null, { status: 503 }), error: { detail: '暂不可用' } })
      .mockResolvedValue({ data: { reference: 17 }, response: new Response() });
    render(<ClosingNotice {...props} notice={{ ...base, kind: 'TAX_MISSING', state: 'UNKNOWN', error_code: 'delivery_unconfirmed' }} />);
    expect(screen.getByText(/请先在飞书核实原通知是否送达/)).toBeVisible();
    for (let i = 0; i < 2; i++) {
      fireEvent.click(await screen.findByRole('button', { name: '重新发送提醒' }));
      const confirm = await screen.findByRole('button', { name: '确认重发' });
      expect(post).toHaveBeenCalledTimes(i);
      fireEvent.click(confirm);
      await waitFor(() => expect(post).toHaveBeenCalledTimes(i + 1));
      if (i === 0) {
        expect(await screen.findByText(/暂不可用/)).toBeVisible();
        await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument());
      }
    }
    expect(post.mock.calls[1]).toEqual(post.mock.calls[0]);
    expect(post).toHaveBeenCalledWith('/api/v1/payroll/closing/retry-notice', {
      body: { month: '2026-12', notice_id: 17, idempotency_key: expect.any(String) },
    });
    await waitFor(() => expect(props.reload).toHaveBeenCalledOnce());
  });

  it('原有更正待办仍显示发送状态和安全的失败原因', () => {
    render(<ClosingNotice {...props} notice={{ ...base, kind: 'CORRECTION', state: 'FAILED', error_code: 'queue_unavailable' }} />);
    expect(screen.getByText('工资更正后，请重新送达工资条')).toBeVisible();
    expect(screen.getByText(/通知服务暂不可用/)).toBeVisible();
    expect(screen.queryByText(/当前修改次数/)).not.toBeInTheDocument();
  });
});
