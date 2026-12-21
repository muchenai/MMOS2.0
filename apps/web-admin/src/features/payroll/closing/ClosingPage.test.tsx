import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EMPTY_CAPABILITIES } from '../../projects/permissions';
import ClosingPage from './ClosingPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  erpApi: { GET: get, POST: post },
}));

const ok = (data: unknown) => ({ data, response: new Response() });

function renderClosing(...codes: string[]) {
  return render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <ClosingPage
        capabilities={{
          ...EMPTY_CAPABILITIES,
          operations: Object.fromEntries(codes.map(code => [`payroll.${code}`, true])),
        }}
      />
    </ConfigProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
});

describe('月薪核对与归档页（无人工锁账/反锁按钮）', () => {
  it('不再渲染人工锁账或反锁按钮，提供试算核对与关联飞书审批单自动归档入口', async () => {
    get.mockResolvedValue(
      ok({
        notices: [],
        month: '2026-12',
        state: 'CALCULATED',
        revision: 4,
        next_version: 2,
        active_close_id: 12,
        active_version: 1,
        linked_approval_ref: '',
        calculation_id: 55,
        digest: 'a'.repeat(64),
        history: [
          {
            id: 12,
            version: 1,
            locked_at: '2026-12-17T10:00:00Z',
            digest: 'a'.repeat(64),
            approval_ref: 'CALC-2026-12-V1-55',
            mode: 'CALCULATED_SNAPSHOT',
          },
        ],
      }),
    );
    post.mockResolvedValue(
      ok({ month: '2026-12', action: 'APPROVAL_LINK', receipt_id: 7, reference: 12 }),
    );
    renderClosing(
      'prepare_monthly_salary',
      'view_subsidy_ledgers',
      'lock_monthly_salary',
      'reopen_monthly_salary',
      'waive_monthly_income_tax',
    );
    expect(await screen.findByText(/核对通过 · 修改次数 4 · 当前生效版本 V1/)).toBeVisible();
    expect(screen.getByText('生效中')).toBeVisible();
    expect(screen.getByRole('button', { name: '执行算薪核对' })).toBeVisible();
    expect(screen.getByRole('button', { name: '同步补贴与培训数据' })).toBeVisible();
    expect(screen.getByRole('button', { name: '登记免扣个税' })).toBeVisible();
    expect(screen.queryByRole('button', { name: /核验飞书终审并锁账/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /反锁并建立更正版/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '关联飞书审批单' }));
    const modal = within(await screen.findByRole('dialog'));
    fireEvent.change(modal.getByLabelText('飞书审批单号'), {
      target: { value: 'FEISHU-INST-202612' },
    });
    fireEvent.click(modal.getByRole('button', { name: '确认提交' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/api/v1/payroll/closing/approval-link', {
        body: {
          month: expect.stringMatching(/^\d{4}-\d{2}$/),
          expected_revision: 4,
          approval_ref: 'FEISHU-INST-202612',
          reason: '',
          idempotency_key: expect.any(String),
        },
      }),
    );
  });

  it('已归档月份向具备更正重开权限的用户提供受控飞书更正审批入口（仍无随意人工解锁按钮）', async () => {
    get.mockResolvedValue(
      ok({
        notices: [],
        month: '2026-12',
        state: 'LOCKED',
        revision: 6,
        next_version: 2,
        active_close_id: 19,
        active_version: 1,
        linked_approval_ref: 'FEISHU-V1-APPROVED',
        calculation_id: null,
        digest: 'b'.repeat(64),
        history: [
          {
            id: 19,
            version: 1,
            locked_at: '2026-12-18T10:00:00Z',
            digest: 'b'.repeat(64),
            approval_ref: 'FEISHU-V1-APPROVED',
            mode: 'ARCHIVED',
          },
        ],
      }),
    );
    post.mockResolvedValue(
      ok({ month: '2026-12', action: 'REOPEN', receipt_id: 9, reference: 19 }),
    );
    renderClosing('prepare_monthly_salary', 'reopen_monthly_salary');
    expect(await screen.findByText(/已归档 · 修改次数 6 · 当前生效版本 V1/)).toBeVisible();
    expect(screen.queryByRole('button', { name: /核验飞书终审并锁账/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /反锁并建立更正版/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '关联飞书更正审批开启重算' }));
    const modal = within(await screen.findByRole('dialog'));
    fireEvent.change(modal.getByLabelText('飞书更正审批单号'), {
      target: { value: 'FEISHU-CORR-202612-V2' },
    });
    fireEvent.change(modal.getByLabelText('更正原因'), {
      target: { value: '补录个别员工漏报个税扣除后发起 V2 重算' },
    });
    fireEvent.click(modal.getByRole('button', { name: '确认提交' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/api/v1/payroll/closing/reopen', {
        body: {
          month: expect.stringMatching(/^\d{4}-\d{2}$/),
          expected_revision: 6,
          version: 1,
          approval_ref: 'FEISHU-CORR-202612-V2',
          reason: '补录个别员工漏报个税扣除后发起 V2 重算',
          idempotency_key: expect.any(String),
        },
      }),
    );
  });
});
