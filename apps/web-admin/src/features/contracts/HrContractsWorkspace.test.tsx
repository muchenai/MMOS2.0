import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { HrContractsWorkspace } from './HrContractsWorkspace';

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));

vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired',
  csrfCookie: () => 'csrf-test',
  erpApi: { GET: get, POST: post, PATCH: patch },
}));

const TEMPLATE_LIST = {
  total: 1,
  page: 1,
  page_size: 20,
  contract_types: ['劳动合同', '实习生协议'],
  items: [
    {
      id: 10,
      code: 'labor_ft_2026',
      name: '全职劳动合同',
      contract_type: '劳动合同',
      status: 'PUBLISHED',
      current_version_id: 101,
      current_version_no: 2,
      signing_order: 'EMPLOYEE_FIRST',
      enable_cross_page_seal: true,
      cross_page_seal_config: { position_y_ratio: 0.5, page_range: 'all' },
      sign_anchors: {},
      default_term_config: { term_type: 'fixed', contract_years: 3, probation_months: 3 },
      allow_manual_select: true,
      active_rule_count: 1,
      total_rule_count: 1,
      version_count: 2,
      updated_by_name: '配置员',
      created_at: '2026-12-18T08:00:00Z',
      updated_at: '2026-12-18T09:00:00Z',
    },
  ],
};

const VARIABLES_CATALOG = {
  groups: [{ key: 'company', label: '签约主体（甲方）' }],
  items: [
    {
      name: '公司名称',
      placeholder: '{{公司名称}}',
      group: 'company',
      group_label: '签约主体（甲方）',
      source_type: 'system',
      resolver_key: 'company.name',
      description: '合同甲方全称',
      format_rule: '缺失拦截',
      mock_value: '重庆沐晨人工智能科技有限公司',
      default_required: true,
      default_empty_display: '',
    },
  ],
  default_sign_anchors: {},
  deprecated_variables: [
    {
      name: '签署日期',
      message: '请移除 {{签署日期}}，改为留空的 甲方签署日期： 与 乙方签署日期： 锚点',
    },
  ],
};

const RULES_LIST = {
  total: 1,
  items: [
    {
      id: 21,
      name: '全职入职标准规则',
      scene: 'ONBOARDING',
      trigger_mode: 'MANUAL_CONFIRM',
      priority: 10,
      is_enabled: true,
      template_id: 10,
      template_code: 'labor_ft_2026',
      template_name: '全职劳动合同',
      template_status: 'PUBLISHED',
      template_current_version_no: 2,
      template_ids_reserved: [],
      company_ids: [1],
      company_names: ['重庆沐晨人工智能科技有限公司'],
      employment_types: ['FULL_TIME'],
      department_ids: [],
      department_names: [],
      position_ids: [],
      position_names: [],
      position_keywords: [],
      pay_unit: 'MONTHLY',
      salary_min: '5000.00',
      salary_max: '20000.00',
      condition_fingerprint: 'abc',
      condition_summary: '公司=重庆沐晨人工智能科技有限公司；用工=全职',
      shadow_warnings: [],
      updated_by_name: '配置员',
      created_at: '2026-12-18T08:00:00Z',
      updated_at: '2026-12-18T09:00:00Z',
    },
  ],
  shadow_warnings: [],
  company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC', extra: '' }],
  department_options: [],
  position_options: [],
  template_options: [{ id: 10, name: '全职劳动合同', code: 'labor_ft_2026', extra: 'PUBLISHED' }],
  employment_type_options: [
    { value: 'FULL_TIME', label: '全职' },
    { value: 'STUDENT_INTERN', label: '在校实习生' },
  ],
};

const ENTITIES_LIST = {
  total: 1,
  items: [
    {
      id: 31,
      company_id: 1,
      company_name: '重庆沐晨人工智能科技有限公司',
      company_code: 'MC',
      fadada_corp_open_id: 'corp-001',
      default_seal_id: 'seal-001',
      cross_page_seal_id: '',
      silent_sign_enabled: true,
      legal_representative: '张明',
      registered_address: '重庆市渝北区示例路 88 号',
      contact_phone: '023-60000000',
      last_verified_at: '2026-12-18T09:30:00Z',
      last_verify_result: { ok: true, message: '法大大连通性校验通过' },
      is_enabled: true,
      dispatch_ready: true,
      updated_by_name: '配置员',
      created_at: '2026-12-18T08:00:00Z',
      updated_at: '2026-12-18T09:30:00Z',
    },
  ],
  company_options: [{ id: 1, name: '重庆沐晨人工智能科技有限公司', code: 'MC', extra: 'configured' }],
};

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  patch.mockReset();
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-templates') {
      return Promise.resolve({ data: TEMPLATE_LIST, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-templates/variables') {
      return Promise.resolve({ data: VARIABLES_CATALOG, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-dispatch-rules') {
      return Promise.resolve({ data: RULES_LIST, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-signing-entities') {
      return Promise.resolve({ data: ENTITIES_LIST, response: new Response() });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

it('renders only config tabs for template-only readonly admin and hides all write actions', async () => {
  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates
        canManageTemplates={false}
      />
    </AppProviders>,
  );

  // 严禁暴露入职合同或历史合同页签
  expect(screen.queryByRole('tab', { name: '入职合同' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '历史合同' })).not.toBeInTheDocument();

  // 三个配置页签均存在
  expect(screen.getByRole('tab', { name: '合同模板库' })).toBeInTheDocument();
  expect(screen.getByRole('tab', { name: '合同发送规则' })).toBeInTheDocument();
  expect(screen.getByRole('tab', { name: '签约主体电子签配置' })).toBeInTheDocument();

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  // 只读权限隐藏写按钮
  expect(screen.queryByRole('button', { name: '新建合同模板' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '上传新版' })).not.toBeInTheDocument();

  // 切到发送规则页签：只读隐藏新建规则，保留模拟匹配测试
  fireEvent.click(screen.getByRole('tab', { name: '合同发送规则' }));
  expect(await screen.findByText('全职入职标准规则')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新建发送规则' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '模拟匹配测试' })).toBeInTheDocument();

  // 切到签约主体页签：只读隐藏新增与连通性校验按钮
  fireEvent.click(screen.getByRole('tab', { name: '签约主体电子签配置' }));
  expect(await screen.findByText('corp-001')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新增签约主体配置' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '一键连通性校验' })).not.toBeInTheDocument();

  // 确认未调用员工合同接口
  expect(
    get.mock.calls.every(([path]) => !String(path).includes('onboarding-contract-samples')),
  ).toBe(true);
});

it('shows backend inspection error alert when uploading an invalid template docx', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
    new Response(
      JSON.stringify({
        detail: '模板体检未通过：请移除 {{签署日期}}，改为留空的 甲方签署日期： 与 乙方签署日期： 锚点',
      }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    ),
  );

  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates
        canManageTemplates
      />
    </AppProviders>,
  );

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '新建合同模板' }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.change(within(dialog).getByPlaceholderText('例如 labor_ft_2026'), {
    target: { value: 'bad_tpl_01' },
  });
  fireEvent.change(within(dialog).getByPlaceholderText('例如 重庆沐晨-全职劳动合同（标准版）'), {
    target: { value: '错误模板' },
  });
  const fileInput = within(dialog).getByLabelText('选择新建模板Word文件');
  const fakeDocx = new File(['PK\x03\x04'], 'bad.docx', {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  fireEvent.change(fileInput, { target: { files: [fakeDocx] } });
  fireEvent.click(within(dialog).getByRole('button', { name: '上传并体检' }));

  expect(await screen.findByText('模板安全体检未通过')).toBeInTheDocument();
  expect(await screen.findByText(/请移除 \{\{签署日期\}\}/)).toBeInTheDocument();
});

it('runs dispatch rule simulation inside drawer and displays matched template and candidates', async () => {
  post.mockResolvedValueOnce({
    data: {
      scene: 'ONBOARDING',
      status: 'MATCHED',
      matched: true,
      input_summary: { employment_type: 'FULL_TIME' },
      matched_rule_id: 21,
      matched_rule_name: '全职入职标准规则',
      trigger_mode: 'MANUAL_CONFIRM',
      locked_template_id: 10,
      locked_template_code: 'labor_ft_2026',
      locked_template_name: '全职劳动合同',
      locked_template_version_id: 101,
      locked_template_version_no: 2,
      candidates: [
        {
          rule_id: 21,
          rule_name: '全职入职标准规则',
          priority: 10,
          trigger_mode: 'MANUAL_CONFIRM',
          template_id: 10,
          template_name: '全职劳动合同',
          template_version_no: 2,
          matched: true,
          selected: true,
          reasons: ['公司主体命中', '用工类型命中'],
        },
      ],
      shadow_warnings: [],
    },
    response: new Response(),
  });

  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates
        canManageTemplates
      />
    </AppProviders>,
  );

  fireEvent.click(screen.getByRole('tab', { name: '合同发送规则' }));
  expect(await screen.findByText('全职入职标准规则')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '模拟匹配测试' }));
  const drawer = await screen.findByRole('dialog');
  fireEvent.click(within(drawer).getByRole('button', { name: '开始模拟匹配' }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      '/api/v1/hr/contract-dispatch-rules/simulate',
      expect.objectContaining({
        body: expect.objectContaining({ scene: 'ONBOARDING' }),
      }),
    ),
  );
  expect(await within(drawer).findByText('已命中规则：全职入职标准规则')).toBeInTheDocument();
  expect(within(drawer).getByText('最终命中')).toBeInTheDocument();
});
