import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { clearAllPersistedPageStates } from '../../shared/navigation/pageStateStore';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { formDetailRows } from './approvalFormDetail';
import { ApprovalDetailPage } from './ApprovalDetailPage';
import { ApprovalListPage } from './ApprovalListPage';
import { HistoricalAssignments } from './HistoricalAssignments';
import { SubmittedMaterialDialog } from './SubmittedMaterialDialog';
import { TrainingScopeDialog } from './TrainingScopeDialog';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({
  erpApi: { GET: get, POST: post, PUT: vi.fn(), PATCH: vi.fn(), DELETE: vi.fn() },
}));

const ok = <T,>(data: T) => ({ data, error: undefined, response: new Response(null, { status: 200 }) });

beforeEach(() => {
  clearAllPersistedPageStates();
  get.mockReset();
  post.mockReset();
});

it('HR-14: HistoricalAssignments renders fixed modal footer and placeholders for inputs', async () => {
  get.mockImplementation((path: string) => {
    if (path.endsWith('/historical-assignments')) {
      return Promise.resolve(ok({ assignment_version: 1, items: [] }));
    }
    return Promise.resolve(ok([]));
  });
  render(
    <AppProviders>
      <HistoricalAssignments personId={12} canImport onSaved={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '补录历史任职' }));
  const dialog = await screen.findByRole('dialog');
  expect(within(dialog).getByPlaceholderText('请输入历史审批单号或来源编号')).toBeInTheDocument();
  expect(within(dialog).getByPlaceholderText(/可核实的材料依据/)).toBeInTheDocument();
  expect(within(dialog).getByPlaceholderText('请选择任职开始日期')).toBeInTheDocument();
  expect(within(dialog).getByPlaceholderText('请选择任职结束日期')).toBeInTheDocument();
  expect(within(dialog).getByPlaceholderText('请说明本次历史任职补录或更正的原因')).toBeInTheDocument();
  const footer = dialog.querySelector('.ant-modal-footer');
  expect(footer).not.toBeNull();
  expect(within(footer as HTMLElement).getByRole('button', { name: '预览补录内容' })).toBeInTheDocument();
  expect(within(footer as HTMLElement).getByRole('button', { name: /取\s*消/ })).toBeInTheDocument();
});

it('HR-01: SubmittedMaterialDialog maps both MATCHED enum and 已匹配 display label to 已关联', async () => {
  get.mockResolvedValue(
    ok({
      recruitment_number: 'RC-01',
      match_status: '已匹配',
      match_issue: '',
      has_registered_binding: false,
      can_reveal_identity: false,
      can_reveal_bank: false,
      material_check: { state: 'COMPLETE', missing_fields: [] },
      submitted_at: '2026-12-20T02:00:00Z',
      fields: [{ label: '姓名', value: '张三' }],
      attachments: [],
    }),
  );
  render(
    <AppProviders>
      <SubmittedMaterialDialog intakeId={5} close={vi.fn()} />
    </AppProviders>,
  );
  expect(await screen.findByText('已关联')).toBeInTheDocument();
  expect(screen.queryByText('待核对')).not.toBeInTheDocument();
});

it('HR-10: ApprovalListPage merges duplicate failure alerts and opens read failure details modal', async () => {
  get.mockResolvedValue(
    ok({
      history_read_state: 'FAILED',
      history_progress: {
        state: 'FAILED',
        discovered_count: 10,
        completed_count: 8,
        failed_count: 2,
        pending_count: 0,
      },
      can_backfill: true,
      read_failures: 2,
      read_failure_items: [
        {
          instance_code: 'leave-fail-1',
          serial_number: 'LV-20261201',
          error_code: 'approval_read_rejected',
          reason: '飞书审批读取权限或实例访问被拒绝',
        },
      ],
      pending_reads: 0,
      count: 0,
      items: [],
      summary: {},
      statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 },
      form_kind_options: [],
    }),
  );
  render(
    <AppProviders>
      <ApprovalListPage approvalType="LEAVE" title="请假申请" navigate={vi.fn()} />
    </AppProviders>,
  );
  const alerts = await screen.findAllByRole('alert');
  expect(alerts).toHaveLength(1);
  expect(alerts[0]).toHaveTextContent(/共 2 条读取失败/);
  fireEvent.click(screen.getByRole('button', { name: '查看失败明细' }));
  const modal = await screen.findByRole('dialog');
  expect(within(modal).getByText('LV-20261201')).toBeInTheDocument();
  expect(within(modal).getByText('飞书审批读取权限或实例访问被拒绝')).toBeInTheDocument();
});

it('HR-11 & HR-17: ApprovalDetailPage renders salary evidence preview/download links, hides redundant duration_unit, and deduplicates timeline', async () => {
  const rows = formDetailRows({ duration: '2', duration_unit: 'HOUR', leave_type: '事假' });
  expect(rows.some(r => r.key === 'duration_unit')).toBe(false);
  expect(rows.find(r => r.key === 'duration')?.value).toBe('2小时');
  expect(
    formDetailRows({ duration: '2小时', duration_unit: 'HOUR' }).find(r => r.key === 'duration')?.value,
  ).toBe('2小时');

  get.mockResolvedValueOnce(
    ok({
      instance_code: 'sal-001',
      latest_event_id: 2,
      serial_number: 'SAL-20261225',
      approval_type: 'SALARY_ADJUSTMENT',
      person_id: 7,
      employee_no: 'MCE007',
      person_name: '员工甲',
      feishu_status: 'APPROVED',
      erp_status: 'OBSERVED',
      metadata_status: 'READ',
      metadata_error_code: '',
      form_detail: { change_kind: '调薪', attachment_count: '1' },
      evidence_attachments: [{ index: 0, name: '调薪证明.pdf' }],
      received_at: '2026-12-25T08:00:00Z',
      occurred_at: '2026-12-25T08:00:00Z',
      effective_at: null,
      personnel_change_ids: [],
      read_only: true,
      target: {},
      unprocessed_reason: null,
      timeline: [
        {
          id: 1,
          event_version: 1766649600100,
          feishu_status: 'APPROVED',
          erp_status: 'OBSERVED',
          transport: 'API_POLL',
          occurred_at: '2026-12-25T08:00:00Z',
          received_at: '2026-12-25T08:00:01Z',
          check_count: 1,
        },
        {
          id: 2,
          event_version: 1766649600950,
          feishu_status: 'APPROVED',
          erp_status: 'OBSERVED',
          transport: 'SDK_WEBSOCKET',
          occurred_at: '2026-12-25T08:00:00Z',
          received_at: '2026-12-25T08:00:02Z',
          check_count: 1,
        },
      ],
    }),
  );
  get
    .mockResolvedValueOnce({
      error: { detail: '飞书附件已过期，请稍后重试' },
      response: new Response(null, { status: 409 }),
    })
    .mockResolvedValueOnce({
      data: new Blob(['%PDF-1.4']),
      response: new Response(null, {
        status: 200,
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': 'inline; filename="salary.pdf"',
        },
      }),
    });
  const createUrlSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-pdf');
  const revokeUrlSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  try {
    render(
      <AppProviders>
        <ApprovalDetailPage instanceCode="sal-001" capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} />
      </AppProviders>,
    );
    expect(await screen.findByText('调薪证明.pdf')).toBeInTheDocument();
    const previewBtn = screen.getByRole('button', { name: '预览' });
    expect(screen.getByRole('button', { name: '下载' })).toBeInTheDocument();
    fireEvent.click(previewBtn);
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/api/v1/integrations/feishu/approvals/{instance_code}/attachments/{attachment_index}',
        expect.objectContaining({
          params: { path: { instance_code: 'sal-001', attachment_index: 0 }, query: { preview: true } },
          parseAs: 'blob',
        }),
      ),
    );
    expect(await screen.findByText('飞书附件已过期，请稍后重试')).toBeInTheDocument();
    await waitFor(() => expect(previewBtn).not.toHaveClass('ant-btn-loading'));
    fireEvent.click(previewBtn);
    const previewDialog = await screen.findByRole('dialog');
    const iframe = within(previewDialog).getByTitle('salary.pdf');
    expect(iframe).toHaveAttribute('src', 'blob:mock-pdf');
    expect(screen.queryByText(/浏览器拦截/)).not.toBeInTheDocument();
    expect(anchorClickSpy).not.toHaveBeenCalled();
    expect(revokeUrlSpy).not.toHaveBeenCalled();
    fireEvent.click(within(previewDialog).getAllByRole('button', { name: '关闭' }).at(-1)!);
    await waitFor(() => expect(revokeUrlSpy).toHaveBeenCalledWith('blob:mock-pdf'));
    await waitFor(() => {
      const timelineSection = screen.getByText('事件时间线').nextElementSibling as HTMLElement;
      expect(timelineSection.querySelectorAll('tbody tr.ant-table-row')).toHaveLength(1);
    });
  } finally {
    createUrlSpy.mockRestore();
    revokeUrlSpy.mockRestore();
    anchorClickSpy.mockRestore();
  }
});

it('HR-16: TrainingScopeDialog includes placeholder guidance on 核对依据', async () => {
  get.mockResolvedValue(ok([]));
  render(
    <AppProviders>
      <TrainingScopeDialog
        candidate={{
          id: 1,
          source_record_id: 'rec-1',
          recruitment_number: 'RC-1',
          number_verified: true,
          day_one_passed: false,
          day_one_outcome: null,
          day_two_outcome: null,
          onboarding_id: null,
          reserve_requirement: null,
          subsidy_amount: null,
          subsidy_days: null,
          can_edit: true,
          can_correct: false,
          can_create_onboarding: false,
        }}
        close={vi.fn()}
        saved={vi.fn()}
      />
    </AppProviders>,
  );
  expect(await screen.findByPlaceholderText(/请填写核对依据/)).toBeInTheDocument();
});
