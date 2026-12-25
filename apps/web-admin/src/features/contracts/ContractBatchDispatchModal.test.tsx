import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import {
  ContractBatchDispatchModal,
  type BatchDispatchSeedPerson,
} from './ContractBatchDispatchModal';
import { parseSingleColumnPaste } from './contractDispatchApi';
import { ExternalFadadaClaimModal } from './ExternalFadadaClaimModal';

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
}));

vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  csrfCookie: () => 'csrf-test',
  erpApi: { GET: get, POST: post, PATCH: vi.fn() },
}));

const TEMPLATE_OPTIONS = {
  total: 1,
  items: [
    {
      id: 10,
      code: 'labor_ft_2026',
      name: '全职劳动合同',
      contract_type: '劳动合同',
      current_version_id: 101,
      current_version_no: 1,
      enable_cross_page_seal: true,
      allow_manual_select: true,
    },
  ],
};

function makePreflightResponse(overrides?: { blockedSecond?: boolean }) {
  return {
    entry_source: 'ONBOARDING_LIST',
    selection_mode: 'RULE_MATCHED',
    default_template_id: null,
    total_count: 2,
    sendable_count: overrides?.blockedSecond ? 1 : 2,
    blocked_count: overrides?.blockedSecond ? 1 : 0,
    skipped_count: 0,
    preflight_fingerprint: 'f'.repeat(64),
    all_variables: ['员工姓名', '工作地点', '手机号'],
    editable_variables: ['工作地点', '手机号'],
    readonly_variables: ['员工姓名'],
    personal_unique_variables: ['手机号'],
    items: [
      {
        item_key: 'p-1',
        person_id: 1,
        employee_no: 'MCE001',
        person_name: '张三',
        onboarding_id: 11,
        renewal_id: null,
        scene: 'ONBOARDING',
        company_id: 1,
        company_name: '重庆沐晨',
        signing_entity_config_id: 1,
        employment_type: 'FULL_TIME',
        department_name: '数据交付部',
        position_name: '标注师',
        matched_rule_id: 1,
        matched_rule_name: '全职规则',
        template_id: 10,
        template_code: 'labor_ft_2026',
        template_name: '全职劳动合同',
        contract_type: '劳动合同',
        template_version_id: 101,
        template_version_no: 1,
        template_switched: false,
        template_switch_reason: '',
        skip: false,
        skip_reason: '',
        blocked: false,
        blockers: [],
        missing_fields: [],
        system_fields: { 员工姓名: '张三', 工作地点: '', 手机号: '13800000001' },
        field_overrides: {},
        resolved_fields: { 员工姓名: '张三', 工作地点: '', 手机号: '13800000001' },
        field_metas: [
          {
            var: '员工姓名',
            source: 'system',
            required: true,
            readonly: true,
            personal_unique: false,
            system_value: '张三',
            resolved_value: '张三',
            overridden: false,
            missing: false,
            empty_display: '',
          },
          {
            var: '工作地点',
            source: 'system',
            required: false,
            readonly: false,
            personal_unique: false,
            system_value: '',
            resolved_value: '',
            overridden: false,
            missing: false,
            empty_display: '',
          },
          {
            var: '手机号',
            source: 'system',
            required: true,
            readonly: false,
            personal_unique: true,
            system_value: '13800000001',
            resolved_value: '13800000001',
            overridden: false,
            missing: false,
            empty_display: '',
          },
        ],
      },
      {
        item_key: 'p-2',
        person_id: 2,
        employee_no: 'MCE002',
        person_name: '李四',
        onboarding_id: 12,
        renewal_id: null,
        scene: 'ONBOARDING',
        company_id: 1,
        company_name: '重庆沐晨',
        signing_entity_config_id: 1,
        employment_type: 'FULL_TIME',
        department_name: '数据交付部',
        position_name: '标注师',
        matched_rule_id: 1,
        matched_rule_name: '全职规则',
        template_id: 10,
        template_code: 'labor_ft_2026',
        template_name: '全职劳动合同',
        contract_type: '劳动合同',
        template_version_id: 101,
        template_version_no: 1,
        template_switched: false,
        template_switch_reason: '',
        skip: false,
        skip_reason: '',
        blocked: Boolean(overrides?.blockedSecond),
        blockers: overrides?.blockedSecond ? ['缺少必填字段：合同开始日期'] : [],
        missing_fields: overrides?.blockedSecond ? ['合同开始日期'] : [],
        system_fields: { 员工姓名: '李四', 工作地点: '成都', 手机号: '13800000002' },
        field_overrides: {},
        resolved_fields: { 员工姓名: '李四', 工作地点: '成都', 手机号: '13800000002' },
        field_metas: [
          {
            var: '员工姓名',
            source: 'system',
            required: true,
            readonly: true,
            personal_unique: false,
            system_value: '李四',
            resolved_value: '李四',
            overridden: false,
            missing: false,
            empty_display: '',
          },
          {
            var: '工作地点',
            source: 'system',
            required: false,
            readonly: false,
            personal_unique: false,
            system_value: '成都',
            resolved_value: '成都',
            overridden: false,
            missing: false,
            empty_display: '',
          },
          {
            var: '手机号',
            source: 'system',
            required: true,
            readonly: false,
            personal_unique: true,
            system_value: '13800000002',
            resolved_value: '13800000002',
            overridden: false,
            missing: false,
            empty_display: '',
          },
        ],
      },
    ],
  };
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches/template-options') {
      return Promise.resolve({ data: TEMPLATE_OPTIONS, response: new Response() });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:mock-pdf'),
    revokeObjectURL: vi.fn(),
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

it('TC-29: parseSingleColumnPaste preserves middle blank lines and blocks tabs / row mismatch', () => {
  const ok = parseSingleColumnPaste('重庆-汉国\n\n成都-太平洋\n', 3);
  expect(ok).toEqual({ ok: true, values: ['重庆-汉国', '', '成都-太平洋'] });

  const tabErr = parseSingleColumnPaste('重庆\t额外列\n成都\t额外列', 2);
  expect(tabErr.ok).toBe(false);
  if (!tabErr.ok) expect(tabErr.error).toContain('多列粘贴');

  const countErr = parseSingleColumnPaste('重庆\n成都', 3);
  expect(countErr.ok).toBe(false);
  if (!countErr.ok) expect(countErr.error).toContain('不一致');
});

it('TC-27: blocks advancing past Step 2 when more than 100 people are selected', async () => {
  const people101: BatchDispatchSeedPerson[] = Array.from({ length: 101 }, (_, idx) => ({
    itemKey: `p-${idx}`,
    personId: idx + 1,
    name: `员工${idx + 1}`,
  }));

  render(
    <AppProviders>
      <ContractBatchDispatchModal
        open
        entrySource="ONBOARDING_LIST"
        initialPeople={people101}
        onClose={vi.fn()}
      />
    </AppProviders>,
  );

  fireEvent.click(screen.getByRole('button', { name: '下一步：选择人员' }));
  expect(await screen.findByText('单批最多 100 人')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '下一步：核对人员信息' })).toBeDisabled();
});

it('TC-28/30/31: enforces readonly lock, bulk fill blank-only + personal_unique block, skip-blocked, and PDF preview dispatch', async () => {
  post.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches/preflight') {
      return Promise.resolve({
        data: makePreflightResponse({ blockedSecond: true }),
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contract-batches/dispatch') {
      return Promise.resolve({
        data: {
          id: 99,
          idempotency_key: 'idem-99',
          entry_source: 'ONBOARDING_LIST',
          selection_mode: 'RULE_MATCHED',
          default_template_id: null,
          default_template_name: '',
          sample_person_id: 1,
          preview_fingerprint: 'f'.repeat(64),
          confirmed_scope_summary: {},
          total_count: 2,
          queued_count: 1,
          dispatched_count: 0,
          failed_count: 0,
          needs_review_count: 0,
          skipped_count: 1,
          signed_count: 0,
          created_by_name: 'HR',
          created_at: '2026-12-21T03:00:00Z',
          updated_at: '2026-12-21T03:00:00Z',
          items: [],
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contract-batches/preview-pdf') {
      return Promise.resolve({
        data: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
        response: new Response(null, {
          status: 200,
          headers: {
            'Content-Type': 'application/pdf',
            'X-MMOS-Pdf-Pages': '2',
            'X-MMOS-Preview-Fingerprint': 'f'.repeat(64),
            'X-MMOS-Sample-Person-Id': '1',
            'X-MMOS-Sample-Item-Key': 'p-1',
          },
        }),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  const initialPeople: BatchDispatchSeedPerson[] = [
    { itemKey: 'p-1', personId: 1, onboardingId: 11, name: '张三', employeeNo: 'MCE001' },
    { itemKey: 'p-2', personId: 2, onboardingId: 12, name: '李四', employeeNo: 'MCE002' },
  ];

  render(
    <AppProviders>
      <ContractBatchDispatchModal
        open
        entrySource="ONBOARDING_LIST"
        initialPeople={initialPeople}
        onClose={vi.fn()}
      />
    </AppProviders>,
  );

  // Step 1 -> Step 2 -> Step 3
  fireEvent.click(screen.getByRole('button', { name: '下一步：选择人员' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步：核对人员信息' }));

  // Controlled readonly field renders as non-input text
  expect(await screen.findByLabelText('张三-工作地点')).toBeTruthy();
  fireEvent.click(screen.getByRole('switch', { name: /仅看需补填/ }));
  expect(screen.getByTestId('readonly-p-1-员工姓名')).toHaveTextContent('张三');

  // Blocked row must be rechecked before Step 4; the button triggers a fresh preflight.
  const nextPreviewBtn = screen.getByRole('button', { name: '下一步：预览合同效果' });
  expect(nextPreviewBtn).not.toBeDisabled();

  // Edit editable field & verify 还原 appears
  const locInput = screen.getByLabelText('张三-工作地点');
  fireEvent.change(locInput, { target: { value: '重庆-汉国中心' } });
  expect(await screen.findByRole('button', { name: '还原' })).toBeInTheDocument();

  // Select both rows -> open bulk same-value fill -> verify 仅填空白 respects live edited value & 手机号 disabled
  const checkboxes = screen.getAllByRole('checkbox');
  fireEvent.click(checkboxes[0]); // select all rows in table
  fireEvent.click(screen.getByRole('button', { name: /批量填相同内容/ }));
  expect(await screen.findByText('仅填空白（取消勾选将覆盖已选人员原有的可编辑值）')).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: /仅填空白/ })).toBeChecked();
  // 张三已手填工作地点、李四原有成都 -> 仅填空白实际填充 0 人（绝不覆盖刚手填值）
  expect(screen.getByText('已勾选 2 人，本次实际将填充 0 人。')).toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '批量填充目标字段' }));
  const mobileOpt = await screen.findByText('手机号（个人唯一字段，禁止多人同值填充）', {
    selector: '.ant-select-item-option-content',
  });
  expect(mobileOpt.closest('.ant-select-item-option')).toHaveClass('ant-select-item-option-disabled');
  const cancelButtons = screen.getAllByRole('button', { name: /取\s*消/ });
  fireEvent.click(cancelButtons[cancelButtons.length - 1]);

  fireEvent.click(screen.getByRole('checkbox', { name: /跳过暂不可发送人员/ }));
  expect(nextPreviewBtn).not.toBeDisabled();

  // Step 4: rerun preflight for the latest input, then sample PDF preview & dispatch
  fireEvent.click(nextPreviewBtn);
  expect(await screen.findByTitle('合同样例 PDF 预览')).toBeInTheDocument();
  expect(screen.getByText(/即将发送 1 人，已跳过 1 人/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: '确认发送（1 人）' }));
  expect(await screen.findByText('批量发送任务 #99 已创建')).toBeInTheDocument();
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      '/api/v1/hr/contract-batches/dispatch',
      expect.objectContaining({
        body: expect.objectContaining({
          preview_fingerprint: 'f'.repeat(64),
          skip_blocked: true,
        }),
      }),
    ),
  );
});

it('ignores an older preflight response after a newer concurrent preflight is requested', async () => {
  let resolveFirst!: (value: { data: unknown; response: Response }) => void;
  let resolveSecond!: (value: { data: unknown; response: Response }) => void;
  let resolveThird!: (value: { data: unknown; response: Response }) => void;
  const signals: Array<AbortSignal | undefined> = [];
  let preflightCall = 0;
  post.mockImplementation(async (path: string, opts?: { signal?: AbortSignal }) => {
    if (path === '/api/v1/hr/contract-batches/preflight') {
      preflightCall += 1;
      signals.push(opts?.signal);
      if (preflightCall === 1) {
        return new Promise(resolve => {
          resolveFirst = resolve;
        });
      }
      if (preflightCall === 2) {
        return new Promise(resolve => {
          resolveSecond = resolve;
        });
      }
      if (preflightCall === 3) {
        return new Promise(resolve => {
          resolveThird = resolve;
        });
      }
      return {
        data: makePreflightResponse({ blockedSecond: false }),
        response: new Response(),
      };
    }
    return { data: {}, response: new Response() };
  });

  render(
    <AppProviders>
      <ContractBatchDispatchModal
        open
        entrySource="ONBOARDING_LIST"
        initialTemplateId={10}
        initialPeople={[
          { itemKey: 'p-1', personId: 1, name: '张三', employeeNo: 'MCE001' },
          { itemKey: 'p-2', personId: 2, name: '李四', employeeNo: 'MCE002' },
        ]}
        onClose={vi.fn()}
      />
    </AppProviders>,
  );

  // First preflight enters Step 3
  fireEvent.click(screen.getByRole('button', { name: '下一步：选择人员' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步：核对人员信息' }));
  await waitFor(() => expect(preflightCall).toBe(1));
  resolveFirst({
    data: makePreflightResponse({ blockedSecond: true }),
    response: new Response(),
  });
  expect(await screen.findByText('异常 1 人')).toBeInTheDocument();

  // Edit a field so the 「还原」 button appears (which triggers a concurrent runPreflight)
  fireEvent.change(screen.getByLabelText('张三-工作地点'), { target: { value: '并发修改地点' } });
  const restoreBtn = await screen.findByRole('button', { name: '还原' });

  // Trigger Request #2 via 「重新核对」, then IMMEDIATELY trigger Request #3 via 「还原」 while #2 is in-flight
  fireEvent.click(screen.getByRole('button', { name: '重新核对' }));
  await waitFor(() => expect(preflightCall).toBe(2));

  fireEvent.click(restoreBtn);
  await waitFor(() => expect(preflightCall).toBe(3));
  // Request #2's AbortSignal must have been aborted by Request #3
  expect(signals[1]?.aborted).toBe(true);

  // Resolve Request #3 FIRST (latest), then resolve stale Request #2 AFTER (out-of-order)
  resolveThird({
    data: makePreflightResponse({ blockedSecond: false }),
    response: new Response(),
  });
  resolveSecond({
    data: makePreflightResponse({ blockedSecond: true }),
    response: new Response(),
  });

  // Latest Request #3 wins; stale Request #2 must NOT overwrite with 异常 1 人
  expect(await screen.findByText('异常 0 人')).toBeInTheDocument();
  expect(screen.queryByText('异常 1 人')).not.toBeInTheDocument();
});

it('P1-FE-3: renders 重试发单 in Step 5 for retryable failed items and refreshes batch detail', async () => {
  const failedBatch = {
    id: 108,
    entry_source: 'ONBOARDING_LIST',
    selection_mode: 'UNIFIED_TEMPLATE',
    total_count: 1,
    queued_count: 0,
    dispatched_count: 0,
    signed_count: 0,
    failed_count: 1,
    needs_review_count: 0,
    skipped_count: 0,
    created_at: '2026-12-24T08:00:00Z',
    items: [
      {
        id: 501,
        item_key: 'p-1',
        person_id: 1,
        person_name: '张三',
        employee_no: 'MCE001',
        contract_id: 801,
        template_id: 10,
        template_name: '全职劳动合同模板',
        item_status: 'FAILED',
        task_id: '',
        error_code: 'TEMPLATE_READ_FAILED',
        error_message: '模板读取暂不可用',
        template_switch_reason: '',
        can_get_signing_url: false,
        can_retry: true,
        can_rollback_source: false,
      },
    ],
  };
  const retriedBatch = {
    ...failedBatch,
    queued_count: 1,
    failed_count: 0,
    items: [{ ...failedBatch.items[0], item_status: 'QUEUED', error_message: '', can_retry: false }],
  };

  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches/template-options') {
      return Promise.resolve({
        data: {
          items: [
            {
              id: 10,
              code: 'TPL-FT',
              name: '全职劳动合同模板',
              contract_type: '全职劳动合同',
              current_version_id: 100,
              current_version_no: 1,
            },
          ],
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contract-batches/{batch_id}') {
      return Promise.resolve({ data: retriedBatch, response: new Response() });
    }
    return Promise.resolve({ data: { items: [] }, response: new Response() });
  });

  post.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches/preflight') {
      return Promise.resolve({ data: makePreflightResponse({ blockedSecond: false }), response: new Response() });
    }
    if (path === '/api/v1/hr/contract-batches/preview-pdf') {
      return Promise.resolve({
        data: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
        response: new Response(null, {
          headers: {
            'X-MMOS-Pdf-Pages': '1',
            'X-MMOS-Preview-Fingerprint': 'f'.repeat(64),
            'X-MMOS-Sample-Person-Id': '1',
            'X-MMOS-Sample-Item-Key': 'p-1',
          },
        }),
      });
    }
    if (path === '/api/v1/hr/contract-batches/dispatch') {
      return Promise.resolve({ data: failedBatch, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-batches/{batch_id}/items/{item_id}/retry') {
      return Promise.resolve({ data: { status: 'queued' }, response: new Response() });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  render(
    <AppProviders>
      <ContractBatchDispatchModal
        open
        entrySource="ONBOARDING_LIST"
        initialTemplateId={10}
        initialPeople={[{ itemKey: 'p-1', personId: 1, name: '张三', employeeNo: 'MCE001' }]}
        onClose={vi.fn()}
      />
    </AppProviders>,
  );

  fireEvent.click(screen.getByRole('button', { name: '下一步：选择人员' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步：核对人员信息' }));
  expect(await screen.findByText('可发送 2 人')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '下一步：预览合同效果' }));
  expect(await screen.findByTitle('合同样例 PDF 预览')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '确认发送（2 人）' }));

  const retryBtn = await screen.findByRole('button', { name: '重试发单' });
  fireEvent.click(retryBtn);

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-batches/{batch_id}/items/{item_id}/retry', {
      params: { path: { batch_id: 108, item_id: 501 } },
      signal: undefined,
    }),
  );
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith('/api/v1/hr/contract-batches/{batch_id}', {
      params: { path: { batch_id: 108 }, query: undefined },
      signal: undefined,
    }),
  );
});

it('TC-08: ExternalFadadaClaimModal submits 3-factor claim payload cleanly', async () => {
  post.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches/resolve-people') {
      return Promise.resolve({
        data: {
          matched: [
            {
              person_id: 7,
              employee_no: 'MCE007',
              name: '周八',
              company_id: 1,
              company_name: '重庆沐晨',
              department_name: '交付部',
              position_name: '标注师',
              employment_type: 'FULL_TIME',
              employment_status: 'EMPLOYED',
            },
          ],
          ambiguous: [],
          unmatched: [],
          duplicate_count: 0,
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contracts/claim-external-fadada') {
      return Promise.resolve({
        data: {
          contract_id: 77,
          person_id: 7,
          sign_task_id: 'EXT-777',
          company_id: 1,
          state: 'archived',
          archived: true,
          render_mode: 'external_claimed',
        },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  const onClaimed = vi.fn();
  render(
    <AppProviders>
      <ExternalFadadaClaimModal open onClose={vi.fn()} onClaimed={onClaimed} />
    </AppProviders>,
  );

  const dialog = await screen.findByRole('dialog');
  expect(within(dialog).getByText('关联前自动核对')).toBeInTheDocument();
  fireEvent.mouseDown(within(dialog).getByRole('combobox'));
  const opt = await screen.findByText(/周八（MCE007/);
  fireEvent.click(opt);
  fireEvent.change(within(dialog).getByPlaceholderText('例如 1700000000000000000'), {
    target: { value: 'EXT-777' },
  });
  fireEvent.change(
    within(dialog).getByPlaceholderText(/在法大大后台直接发起的合同/),
    { target: { value: '后台核实已签署' } },
  );
  fireEvent.click(within(dialog).getByRole('button', { name: '确认关联' }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      '/api/v1/hr/contracts/claim-external-fadada',
      expect.objectContaining({
        body: expect.objectContaining({
          person_id: 7,
          sign_task_id: 'EXT-777',
          reason: '后台核实已签署',
        }),
      }),
    ),
  );
  expect(onClaimed).toHaveBeenCalled();
});

it('Audit P0/P1: uses dispatch template-options without 403, allows inline fix -> Step 4, sample switch without deadlock, and cross-page selection', async () => {
  // 1) Verify modal fetches /contract-batches/template-options (NOT /contract-templates)
  let preflightCalls = 0;
  let previewCalls = 0;
  post.mockImplementation((path: string, opts?: { body?: Record<string, unknown> }) => {
    if (path === '/api/v1/hr/contract-batches/resolve-people') {
      const page = Number(opts?.body?.page ?? 1);
      if (page === 1) {
        return Promise.resolve({
          data: {
            matched: [
              {
                person_id: 1,
                employee_no: 'MCE001',
                name: '张三',
                company_id: 1,
                company_name: '重庆沐晨',
                department_name: '数据交付部',
                position_name: '标注师',
                employment_type: 'FULL_TIME',
                employment_status: 'EMPLOYED',
              },
            ],
            ambiguous: [],
            unmatched: [],
            duplicate_count: 0,
            total: 25,
            page: 1,
            page_size: 20,
          },
          response: new Response(),
        });
      }
      return Promise.resolve({
        data: {
          matched: [
            {
              person_id: 2,
              employee_no: 'MCE002',
              name: '李四',
              company_id: 1,
              company_name: '重庆沐晨',
              department_name: '数据交付部',
              position_name: '标注师',
              employment_type: 'FULL_TIME',
              employment_status: 'EMPLOYED',
            },
          ],
          ambiguous: [],
          unmatched: [],
          duplicate_count: 0,
          total: 25,
          page: 2,
          page_size: 20,
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contract-batches/preflight') {
      preflightCalls += 1;
      // 1st preflight has 1 blocked item; 2nd preflight (after inline edit) clears blocker
      return Promise.resolve({
        data: makePreflightResponse({ blockedSecond: preflightCalls === 1 }),
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/contract-batches/preview-pdf') {
      previewCalls += 1;
      const key = String(opts?.body?.sample_item_key || 'p-1');
      return Promise.resolve({
        data: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
        response: new Response(null, {
          status: 200,
          headers: {
            'Content-Type': 'application/pdf',
            'X-MMOS-Pdf-Pages': key === 'p-2' ? '3' : '2',
            'X-MMOS-Preview-Fingerprint': 'f'.repeat(64),
            'X-MMOS-Sample-Person-Id': key === 'p-2' ? '2' : '1',
            'X-MMOS-Sample-Item-Key': key,
          },
        }),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  render(
    <AppProviders>
      <ContractBatchDispatchModal open entrySource="CONTRACT_MANAGEMENT" onClose={vi.fn()} />
    </AppProviders>,
  );

  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      '/api/v1/hr/contract-batches/template-options',
      expect.anything(),
    ),
  );
  expect(get).not.toHaveBeenCalledWith('/api/v1/hr/contract-templates', expect.anything());

  // Step 1 -> Step 2: select person on page 1, switch to page 2 and select person 2 (cross-page!)
  fireEvent.click(screen.getByRole('button', { name: '下一步：选择人员' }));
  expect(await screen.findByText('张三')).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('checkbox')[1]);
  expect(screen.getByText(/当前已选 1 人/)).toBeInTheDocument();

  const page2Btn = screen.getByTitle('2');
  fireEvent.click(page2Btn);
  expect(await screen.findByText('李四')).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('checkbox')[1]);
  expect(screen.getByText(/当前已选 2 人/)).toBeInTheDocument();

  // Step 2 -> Step 3 (initial preflight has blockedSecond=true)
  fireEvent.click(screen.getByRole('button', { name: '下一步：核对人员信息' }));
  expect(await screen.findByLabelText('张三-工作地点')).toBeTruthy();
  fireEvent.click(screen.getByRole('switch', { name: /仅看需补填/ }));
  expect(screen.getByTestId('readonly-p-1-员工姓名')).toHaveTextContent('张三');
  const nextStep4Btn = screen.getByRole('button', { name: '下一步：预览合同效果' });
  expect(nextStep4Btn).not.toBeDisabled();

  // Inline edit requires a fresh preflight before entering Step 4.
  fireEvent.change(screen.getByLabelText('张三-工作地点'), { target: { value: '重庆-汉国' } });
  expect(nextStep4Btn).not.toBeDisabled();
  fireEvent.click(nextStep4Btn);

  expect(await screen.findByTitle('合同样例 PDF 预览')).toBeInTheDocument();
  expect(await screen.findByText('共 2 页')).toBeInTheDocument();

  // Switch sample person in Step 4 -> renders new preview without deadlocking
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '切换样例预览人员' }));
  const optLi = await screen.findByText('李四 (MCE002)', {
    selector: '.ant-select-item-option-content',
  });
  fireEvent.click(optLi);
  expect(await screen.findByText('共 3 页')).toBeInTheDocument();
  expect(previewCalls).toBe(2);
});
