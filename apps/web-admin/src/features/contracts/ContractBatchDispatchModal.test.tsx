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

const PUBLISHED_TEMPLATES = {
  total: 1,
  page: 1,
  page_size: 100,
  contract_types: ['劳动合同'],
  items: [
    {
      id: 10,
      code: 'labor_ft_2026',
      name: '全职劳动合同',
      contract_type: '劳动合同',
      status: 'PUBLISHED',
      current_version_id: 101,
      current_version_no: 1,
      signing_order: 'EMPLOYEE_FIRST',
      enable_cross_page_seal: true,
      cross_page_seal_config: {},
      sign_anchors: {},
      default_term_config: {},
      allow_manual_select: true,
      active_rule_count: 1,
      total_rule_count: 1,
      version_count: 1,
      updated_by_name: '配置员',
      created_at: '2026-12-18T08:00:00Z',
      updated_at: '2026-12-18T09:00:00Z',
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
    if (path === '/api/v1/hr/contract-templates') {
      return Promise.resolve({ data: PUBLISHED_TEMPLATES, response: new Response() });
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
  expect(screen.getByRole('button', { name: '下一步：预检与逐人核对' })).toBeDisabled();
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
    return Promise.resolve({ data: {}, response: new Response() });
  });

  vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response('%PDF-1.4', {
      status: 200,
      headers: {
        'Content-Type': 'application/pdf',
        'X-MMOS-Pdf-Pages': '2',
        'X-MMOS-Preview-Fingerprint': 'f'.repeat(64),
        'X-MMOS-Sample-Person-Id': '1',
        'X-MMOS-Sample-Item-Key': 'p-1',
      },
    }),
  );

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
  fireEvent.click(screen.getByRole('button', { name: '下一步：预检与逐人核对' }));

  // Controlled readonly field renders as non-input text
  expect(await screen.findByTestId('readonly-p-1-员工姓名')).toHaveTextContent('张三');

  // Edit editable field & verify 还原 appears
  const locInput = screen.getByLabelText('张三-工作地点');
  fireEvent.change(locInput, { target: { value: '重庆-汉国中心' } });
  expect(await screen.findByRole('button', { name: '还原' })).toBeInTheDocument();

  // Select both rows -> open bulk same-value fill -> verify 仅填空白 default checked & 手机号 disabled
  const checkboxes = screen.getAllByRole('checkbox');
  fireEvent.click(checkboxes[0]); // select all rows in table
  fireEvent.click(screen.getByRole('button', { name: /批量填相同内容/ }));
  expect(await screen.findByText('仅填空白（取消勾选将覆盖已选人员原有的可编辑值）')).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: /仅填空白/ })).toBeChecked();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '批量填充目标字段' }));
  const mobileOpt = await screen.findByText('手机号（个人唯一字段，禁止多人同值填充）', {
    selector: '.ant-select-item-option-content',
  });
  expect(mobileOpt.closest('.ant-select-item-option')).toHaveClass('ant-select-item-option-disabled');
  const cancelButtons = screen.getAllByRole('button', { name: /取\s*消/ });
  fireEvent.click(cancelButtons[cancelButtons.length - 1]);

  // Blocked row prevents Step 4 until "跳过异常行" is checked
  const nextPreviewBtn = screen.getByRole('button', { name: '下一步：首人样例预览' });
  expect(nextPreviewBtn).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: /跳过异常行/ }));
  expect(nextPreviewBtn).not.toBeDisabled();

  // Step 4: Sample PDF preview & Confirm Dispatch
  fireEvent.click(nextPreviewBtn);
  expect(await screen.findByTitle('合同样例 PDF 预览')).toBeInTheDocument();
  expect(screen.getByText(/即将发送 1 人，已跳过 1 人/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: '确认发送（1 人）' }));
  expect(await screen.findByText('批量发送批次 #99 已创建')).toBeInTheDocument();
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
  expect(within(dialog).getByText('严格三要素实时核验')).toBeInTheDocument();
  fireEvent.mouseDown(within(dialog).getByRole('combobox'));
  const opt = await screen.findByText(/周八（MCE007/);
  fireEvent.click(opt);
  fireEvent.change(within(dialog).getByPlaceholderText('例如 1700000000000000000'), {
    target: { value: 'EXT-777' },
  });
  fireEvent.change(
    within(dialog).getByPlaceholderText(/系统发起超时后在法大大后台核实任务已生成/),
    { target: { value: '后台核实已签署' } },
  );
  fireEvent.click(within(dialog).getByRole('button', { name: '核验并认领' }));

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
