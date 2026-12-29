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
    expect(await screen.findByText('修改次数 4')).toBeVisible();
    expect(screen.getByText(/核对通过/)).toBeVisible();
    expect(screen.getByText(/当前生效版本 V1/)).toBeVisible();
    expect(screen.getByRole('heading', { name: '月薪核对归档' })).toBeVisible();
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
    expect(await screen.findByText('修改次数 6')).toBeVisible();
    expect(screen.getAllByText(/已归档/).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole('button', { name: /核验飞书终审并锁账/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /反锁并建立更正版/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '关联飞书更正审批开启重算' }));
    const modal = within(await screen.findByRole('dialog'));
    expect(modal.queryByText(/历史归档快照|演进下一版本/)).not.toBeInTheDocument();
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

  it('支持查看修改记录、勾选当月已确认培训记录并联动提交按钮，免扣个税默认选中设为免扣且按姓名工号选择', async () => {
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/payroll/closing/status') {
        return ok({
          notices: [], month: '2026-12', state: 'COLLECTING', revision: 3, next_version: 1,
          active_close_id: null, active_version: null, linked_approval_ref: '', calculation_id: null, digest: null, history: [],
        });
      }
      if (path === '/api/v1/payroll/closing/revisions') {
        return ok({
          month: '2026-12', revision: 3, items: [
            { id: 'close:1', action: 'COLLECT', action_label: '同步补贴与培训数据', actor_name: '张财务', target: '', reason: '', evidence_ref: 'REF-01', created_at: '2026-12-17T10:00:00Z' },
          ],
        });
      }
      if (path === '/api/v1/payroll/closing/training-options') {
        return ok({
          month: '2026-12', items: [
            { payable_id: 91, person_id: 10, name: '李新人', employee_no: 'MCE-091', basis: 'PASS', basis_label: '培训通过补贴', days: '2', amount: '200.00', selected: true },
          ],
        });
      }
      if (path === '/api/v1/payroll/closing/waiver-candidates') {
        return ok({
          month: '2026-12', items: [
            { person_id: 10, name: '李新人', employee_no: 'MCE-091', currently_waived: false },
          ],
        });
      }
      return ok({});
    });
    post.mockResolvedValue(ok({ month: '2026-12', action: 'COLLECT', receipt_id: 1, reference: 1 }));
    renderClosing('prepare_monthly_salary', 'view_subsidy_ledgers', 'waive_monthly_income_tax');

    // View revision history drawer (#29)
    fireEvent.click(await screen.findByRole('button', { name: '修改次数 3' }));
    const drawer = within(await screen.findByRole('dialog'));
    expect(await drawer.findByText('张财务')).toBeVisible();
    expect(drawer.getByText('同步补贴与培训数据')).toBeVisible();
    fireEvent.click(drawer.getByRole('button', { name: 'Close' }));

    // Disabled approval button when calculation_id is null (#32)
    expect(screen.getByRole('button', { name: '关联飞书审批单' })).toBeDisabled();

    // Collect modal: training checkbox list & attest checkbox disables submit (#30)
    fireEvent.click(screen.getByRole('button', { name: '同步补贴与培训数据' }));
    const collectModal = within(await screen.findByRole('dialog', { name: '同步补贴与培训数据' }));
    expect(await collectModal.findByText(/李新人（MCE-091）/)).toBeInTheDocument();
    const confirmBtn = collectModal.getByRole('button', { name: '确认提交' });
    expect(confirmBtn).toBeDisabled();
    fireEvent.click(collectModal.getByRole('checkbox', { name: /我已核对本月全部补贴与培训数据/ }));
    expect(confirmBtn).toBeEnabled();
    fireEvent.change(collectModal.getByLabelText('审批或依据编号'), { target: { value: 'SUB-202612' } });
    fireEvent.click(confirmBtn);
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/payroll/closing/collect', {
      body: expect.objectContaining({ source_ref: 'SUB-202612', training_payable_ids: [91], attest_complete: true }),
    }));

    // Waiver modal: default active=true & person search select (#31)
    await waitFor(() => expect(screen.queryByRole('dialog', { name: '同步补贴与培训数据' })).not.toBeInTheDocument());
    fireEvent.click(await screen.findByRole('button', { name: '登记免扣个税' }));
    const waiveModal = within(await screen.findByRole('dialog', { name: '登记免扣个税' }));
    expect(waiveModal.getByRole('radio', { name: '设为免扣个税' })).toBeChecked();
  });

  it('培训补贴查询失败时禁止静默提交空列表，403 立即退出弹窗并清理状态', async () => {
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/payroll/closing/status') {
        return ok({
          notices: [], month: '2026-12', state: 'COLLECTING', revision: 3, next_version: 1,
          active_close_id: null, active_version: null, linked_approval_ref: '', calculation_id: null, digest: null, history: [],
        });
      }
      if (path === '/api/v1/payroll/closing/training-options') {
        return { data: undefined, error: { detail: '培训补贴服务暂不可用' }, response: new Response(null, { status: 500 }) };
      }
      return ok({});
    });
    renderClosing('prepare_monthly_salary', 'view_subsidy_ledgers');
    expect(await screen.findByText('修改次数 3')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '同步补贴与培训数据' }));
    const collectModal = within(await screen.findByRole('dialog', { name: '同步补贴与培训数据' }));
    expect(await collectModal.findByText('培训补贴服务暂不可用')).toBeInTheDocument();
    expect(collectModal.queryByText(/暂无可勾选的已确认培训补贴记录/)).not.toBeInTheDocument();
    fireEvent.click(collectModal.getByRole('checkbox', { name: /我已核对本月全部补贴与培训数据/ }));
    expect(collectModal.getByRole('button', { name: '确认提交' })).toBeDisabled();

    // Retry returns 403 -> modal unmounts and page transitions to denial state
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/payroll/closing/training-options') {
        return { data: undefined, error: { detail: '权限已变更' }, response: new Response(null, { status: 403 }) };
      }
      return ok({});
    });
    fireEvent.click(collectModal.getByRole('button', { name: '重新加载' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
  });
});
