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
    { value: 'FORMER_INTERN', label: '往届实习生' },
    { value: 'PART_TIME_LABOR', label: '兼职劳务' },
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
  window.history.replaceState(null, '', '/hr/contracts');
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
  expect(screen.getByRole('tab', { name: '签约主体设置' })).toBeInTheDocument();

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  // 只读权限隐藏写按钮
  expect(screen.queryByRole('button', { name: '新建合同模板' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '上传新版' })).not.toBeInTheDocument();

  // 切到发送规则页签：只读隐藏新建规则，保留模拟匹配测试
  fireEvent.click(screen.getByRole('tab', { name: '合同发送规则' }));
  expect(await screen.findByText('全职入职标准规则')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新建发送规则' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '模拟匹配测试' })).toBeInTheDocument();

  // 切到签约主体页签：只读隐藏新增与测试连接按钮
  fireEvent.click(screen.getByRole('tab', { name: '签约主体设置' }));
  expect(await screen.findByText('corp-001')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新增签约主体' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '测试连接' })).not.toBeInTheDocument();

  // 确认未调用员工合同接口
  expect(
    get.mock.calls.every(([path]) => !String(path).includes('onboarding-contract-samples')),
  ).toBe(true);
});

it('shows backend inspection error alert when uploading an invalid template docx', async () => {
  post.mockResolvedValueOnce({
    data: undefined,
    error: {
      detail: '模板体检未通过：请移除 {{签署日期}}，改为留空的 甲方签署日期： 与 乙方签署日期： 锚点',
    },
    response: new Response(null, { status: 422 }),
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

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '新建合同模板' }));
  const dialog = await screen.findByRole('dialog');
  expect(within(dialog).queryByPlaceholderText('例如 labor_ft_2026')).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByPlaceholderText('例如 重庆沐晨-全职劳动合同（标准版）'), {
    target: { value: '错误模板' },
  });
  const fileInput = within(dialog).getByLabelText('选择新建模板Word文件');
  const fakeDocx = new File(['PK\x03\x04'], 'bad.docx', {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  fireEvent.change(fileInput, { target: { files: [fakeDocx] } });
  fireEvent.click(within(dialog).getByRole('button', { name: '上传并检查' }));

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

it('defaults to templates tab when user has history and template perms without locking page', async () => {
  const navigate = vi.fn();
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-templates') {
      return Promise.resolve({ data: TEMPLATE_LIST, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-templates/variables') {
      return Promise.resolve({ data: VARIABLES_CATALOG, response: new Response() });
    }
    if (path === '/api/v1/hr/historical-contracts') {
      return Promise.resolve({
        data: { count: 0, can_add: false, contract_types: [], items: [] },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={navigate}
        canViewOnboarding={false}
        canReadHistory
        canViewTemplates
        canManageTemplates={false}
      />
    </AppProviders>,
  );

  // 默认进入合同模板库而非自动弹出历史合同抽屉，并同步 URL ?tab=templates
  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  expect(window.location.search).toContain('tab=templates');
  expect(screen.getByRole('radio', { name: '办理' })).toBeInTheDocument();
  expect(screen.getByRole('radio', { name: '配置' })).toBeChecked();
  fireEvent.click(screen.getByRole('radio', { name: '办理' }));
  expect(screen.getByRole('tab', { name: '历史合同' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('radio', { name: '配置' }));
  fireEvent.click(screen.getByRole('tab', { name: '合同发送规则' }));
  fireEvent.click(screen.getByRole('radio', { name: '办理' }));
  fireEvent.click(screen.getByRole('radio', { name: '配置' }));
  expect(screen.getByRole('tab', { name: '合同发送规则' })).toHaveAttribute('aria-selected', 'true');
  fireEvent.click(screen.getByRole('radio', { name: '办理' }));

  // 切换到历史合同页签 -> 展示受控面板卡片而非锁死整页，且关闭抽屉不会 navigate('/')
  fireEvent.click(screen.getByRole('tab', { name: '历史合同' }));
  expect(window.location.search).toContain('tab=history');
  const openBtn = await screen.findByRole('button', { name: '打开历史合同台账' });
  fireEvent.click(openBtn);
  const drawer = await screen.findByRole('dialog');
  fireEvent.click(within(drawer).getByRole('button', { name: /Close|关闭/ }));
  expect(navigate).not.toHaveBeenCalled();
});

it('opens HistoricalContractsDrawer directly for history-only readonly users and navigates home on close', async () => {
  const navigate = vi.fn();
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/historical-contracts') {
      return Promise.resolve({
        data: { count: 0, can_add: false, contract_types: [], items: [] },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={navigate}
        canViewOnboarding={false}
        canReadHistory
        canViewTemplates={false}
        canManageTemplates={false}
      />
    </AppProviders>,
  );

  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  const drawer = await screen.findByRole('dialog');
  fireEvent.click(within(drawer).getByRole('button', { name: /Close|关闭/ }));
  expect(navigate).toHaveBeenCalledWith('/');
});

it('displays 409 conflict alert inside template detail drawer when disabling fails', async () => {
  const currentVersion = {
    id: 101,
    template_id: 10,
    version_no: 2,
    source_file_path: 'hr/contract-templates/10/v2/abc.docx',
    file_name: 'labor_v2.docx',
    file_sha256: 'a'.repeat(64),
    declared_variables: ['公司名称', '员工姓名'],
    field_mappings: [],
    detected_anchors: { corp_seal: 1, person_sign: 1, corp_date: 1, person_date: 1 },
    sign_anchors_snapshot: {},
    enable_cross_page_seal_snapshot: true,
    cross_page_seal_config_snapshot: {},
    default_term_config_snapshot: {},
    inspection_ok: true,
    inspection_errors: [],
    change_note: 'v2',
    created_by_id: 1,
    created_by_name: '配置员',
    created_at: '2026-12-18T09:00:00Z',
  };
  const detailData = {
    ...TEMPLATE_LIST.items[0],
    current_version: currentVersion,
    versions: [currentVersion],
  };
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-templates') {
      return Promise.resolve({ data: TEMPLATE_LIST, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-templates/variables') {
      return Promise.resolve({ data: VARIABLES_CATALOG, response: new Response() });
    }
    if (path === '/api/v1/hr/contract-templates/{template_id}') {
      return Promise.resolve({ data: detailData, response: new Response() });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });
  patch.mockResolvedValueOnce({
    data: undefined,
    error: { detail: '模板仍被启用中的发送规则引用（全职入职标准规则），请先停用相关规则后再停用模板' },
    response: new Response(null, { status: 409 }),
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

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看与配置' }));
  const drawer = await screen.findByRole('dialog');
  expect(await within(drawer).findByText('{{员工姓名}}')).toBeInTheDocument();
  expect(within(drawer).getByText('企业公章锚点：1')).toBeInTheDocument();
  fireEvent.click(within(drawer).getByRole('button', { name: '停用模板' }));

  expect(
    await within(drawer).findByText(/模板仍被启用中的发送规则引用/),
  ).toBeInTheDocument();
});

it('enables AUTO_DISPATCH for full-time/intern onboarding & renewal while disabling unrestricted, part-time, and conversion', async () => {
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
  fireEvent.click(screen.getByRole('button', { name: '新建发送规则' }));
  const dialog = await screen.findByRole('dialog');

  // 1) 默认用工类型为空（不限）-> 禁用 AUTO_DISPATCH
  expect(
    within(dialog).getByText(
      /仅当场景为「入职\/续签」且用工类型限定为全职、在校实习生或往届实习生时才可选自动发送/,
    ),
  ).toBeInTheDocument();
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '触发方式' }));
  const autoOptDisabled = await screen.findByText('自动发送（入职/续签）', {
    selector: '.ant-select-item-option-content',
  });
  expect(autoOptDisabled.closest('.ant-select-item-option')).toHaveClass(
    'ant-select-item-option-disabled',
  );

  // 2) 选择「全职」-> 入职场景下 AUTO_DISPATCH 可选
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '用工类型（留空不限）' }));
  fireEvent.click(
    await screen.findByText('全职', { selector: '.ant-select-item-option-content' }),
  );
  await waitFor(() =>
    expect(
      within(dialog).getByText(/当前为全职\/实习生入职或续签规则，可选择自动发送或人工预览确认/),
    ).toBeInTheDocument(),
  );
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '触发方式' }));
  const autoOptsAfterFt = await screen.findAllByText('自动发送（入职/续签）', {
    selector: '.ant-select-item-option-content',
  });
  const enabledOpt = autoOptsAfterFt.at(-1)!;
  expect(enabledOpt.closest('.ant-select-item-option')).not.toHaveClass(
    'ant-select-item-option-disabled',
  );
  fireEvent.click(enabledOpt);

  // 3) 切换场景为「实习留任」-> AUTO_DISPATCH 自动禁用并回退人工预览确认
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '适用场景' }));
  fireEvent.click(
    await screen.findByText('实习留任', { selector: '.ant-select-item-option-content' }),
  );
  await waitFor(() =>
    expect(
      within(dialog).getByText(
        /仅当场景为「入职\/续签」且用工类型限定为全职、在校实习生或往届实习生时才可选自动发送/,
      ),
    ).toBeInTheDocument(),
  );

  // 4) 切回「续签」-> 全职续签可选 AUTO_DISPATCH；再叠加「兼职劳务」-> 再次禁用
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '适用场景' }));
  fireEvent.click(
    await screen.findByText('续签', { selector: '.ant-select-item-option-content' }),
  );
  await waitFor(() =>
    expect(
      within(dialog).getByText(/当前为全职\/实习生入职或续签规则，可选择自动发送或人工预览确认/),
    ).toBeInTheDocument(),
  );
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '用工类型（留空不限）' }));
  fireEvent.click(
    await screen.findByText('兼职劳务', { selector: '.ant-select-item-option-content' }),
  );
  await waitFor(() =>
    expect(
      within(dialog).getByText(
        /仅当场景为「入职\/续签」且用工类型限定为全职、在校实习生或往届实习生时才可选自动发送/,
      ),
    ).toBeInTheDocument(),
  );
});

it('allows dispatch-only role into batches tab without falling into HistoricalContractsDrawer', async () => {
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-batches') {
      return Promise.resolve({
        data: { total: 0, offset: 0, limit: 20, items: [] },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: {}, response: new Response() });
  });

  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates={false}
        canManageTemplates={false}
        canDispatchContracts
      />
    </AppProviders>,
  );

  expect(screen.getByRole('tab', { name: '批量发送记录' })).toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '合同模板库' })).not.toBeInTheDocument();
  expect(await screen.findByRole('button', { name: '批量发送合同' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '关联法大大已有合同' })).toBeInTheDocument();
});

it('collapses secondary template row actions into More dropdown and preserves no-space 2-char buttons', async () => {
  render(
    <AppProviders>
      <HrContractsWorkspace
        navigate={vi.fn()}
        canViewOnboarding={false}
        canReadHistory={false}
        canViewTemplates
        canManageTemplates
        canDispatchContracts
      />
    </AppProviders>,
  );

  expect(await screen.findByText('全职劳动合同')).toBeInTheDocument();
  // Two-character button must NOT insert space under AppProviders
  expect(screen.getByRole('button', { name: '刷新' })).toBeInTheDocument();
  // Inline actions keep primary actions only; 上传新版 / 停用 are collapsed inside 更多
  expect(screen.getByRole('button', { name: '查看与配置' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '批量发送' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '上传新版' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '停用' })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: '更多操作 全职劳动合同' }));
  expect(await screen.findByText('上传新版')).toBeInTheDocument();
  expect(await screen.findByText('停用')).toBeInTheDocument();
});

it('renders high-contrast enabled signing entity rows, muted disabled rows, and copyable corp open id', async () => {
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/contract-signing-entities') {
      return Promise.resolve({
        data: {
          items: [
            {
              id: 1,
              company_id: 101,
              company_name: '重庆沐晨人工智能科技有限公司',
              fadada_corp_open_id: 'corp-enabled-001',
              default_seal_id: 'seal-001',
              cross_page_seal_id: '',
              silent_sign_enabled: true,
              legal_representative: '张明',
              registered_address: '重庆市渝北区',
              contact_phone: '023-60000000',
              is_enabled: true,
              dispatch_ready: true,
              last_verified_at: null,
              last_verify_result: {},
              updated_at: '2026-12-18T10:00:00+08:00',
            },
            {
              id: 2,
              company_id: 102,
              company_name: '历史停用主体公司',
              fadada_corp_open_id: 'corp-disabled-002',
              default_seal_id: 'seal-002',
              cross_page_seal_id: '',
              silent_sign_enabled: false,
              legal_representative: '李四',
              registered_address: '成都市高新区',
              contact_phone: '',
              is_enabled: false,
              dispatch_ready: false,
              last_verified_at: null,
              last_verify_result: {},
              updated_at: '2026-12-18T10:00:00+08:00',
            },
          ],
          company_options: [],
        },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: { total: 0, page: 1, page_size: 20, contract_types: [], items: [] }, response: new Response() });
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

  fireEvent.click(screen.getByRole('tab', { name: '签约主体设置' }));
  const enabledName = await screen.findByText('重庆沐晨人工智能科技有限公司');
  const disabledName = await screen.findByText('历史停用主体公司');
  expect(enabledName.closest('tr')).toHaveClass('signing-entity-row--enabled');
  expect(disabledName.closest('tr')).toHaveClass('signing-entity-row--disabled');

  // Copyable corp open id renders copy button
  const corpCode = screen.getByText('corp-enabled-001');
  expect(corpCode.closest('.ant-typography')?.querySelector('.ant-typography-copy')).not.toBeNull();
});
