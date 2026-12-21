export const PLAN_FACT_LABELS: Record<string, string> = {
  id: '对象 ID',
  pk: '主键 ID',
  version: '对象版本',
  action: '实际动作',
  decision: '审批决定',
  amount: '金额',
  cumulative_amount: '累计回款金额',
  actual_amount: '实际收入金额',
  income: '收入金额',
  expense: '支出金额',
  unit_price: '单价',
  quantity: '数量',
  tax_rate: '税率',
  evidence: '证据',
  members: '成员',
  downstream: '下游影响',
  creates: '将创建',
  name: '对象名称',
  status: '当前状态',
  from_status: '原状态',
  expires_at: '对象到期时间',
  flow_revision: '流程修订',
  result_reference: '结果关联',
  claims: '承接记录',
  to_status: '目标状态',
  reason: '原因',
  pm_id: '项目经理 ID',
  responsible_pm_id: '负责 PM ID',
  task_id: '审批任务 ID',
  instance_id: '审批实例 ID',
  instance_status: '实例状态',
  type: '业务类型',
  object_type: '对象类型',
  object_id: '业务对象 ID',
  round: '审批轮次',
  current_round: '当前轮次',
  initiator_id: '发起人 ID',
  assignment_version: '分配版本',
  routing_version_id: '路由版本 ID',
  quotation_policy_version_id: '报价策略版本 ID',
  commercial_workflow_version: '商业流程版本',
  is_legacy: '是否历史数据',
  project_prefix: '项目编号前缀',
  project_id: '项目 ID',
  project_name: '项目名称',
  customer_id: '客户 ID',
  company_id: '公司主体 ID',
  bank_account_id: '银行账户 ID',
  batch_id: '批次 ID',
  person_id: '人员 ID',
  employee_no: '员工编号',
  department_id: '部门 ID',
  position_id: '岗位 ID',
  contract_id: '合同 ID',
  renewal_id: '续签 ID',
  role_id: '角色 ID',
  job_id: '任务 ID',
  month: '月份',
  effective_date: '生效日期',
  summary: '摘要',
  count: '数量统计',
  added: '新增项',
  removed: '移除项',
  target: '目标对象',
  items: '明细列表',
  purpose: '立项用途',
  member_count: '成员数',
  from_company_id: '原客户主体 ID',
  to_company_id: '新客户主体 ID',
  from_state: '原签单状态',
  signing_file_id: '签单文件 ID',
  from_result: '原试标结果',
  to_result: '新试标结果',
  pricing_method: '计价方式',
  direct: '是否直接生效',
  history_count: '涉及历史验收数',
  tax_basis: '含税口径',
  tax_amount: '税额',
  acceptance_ids: '验收单 ID 列表',
  item_count: '条目数',
  parent_id: '父项目 ID',
  application_id: '立项申请 ID',
  initiation_entry: '立项入口',
  scheduling_action: '调配动作',
  row_count: '明细行数',
  project_ids: '项目 ID 列表',
  person_ids: '人员 ID 列表',
  subject_id: '外部人员主体 ID',
  display_name: '显示姓名',
  apply: '是否落库生效',
  plan_id: '激励计划 ID',
  serial_number: '审批单号',
  date_from: '开始日期',
  date_to: '结束日期',
  period_start: '周期开始日',
  period_end: '周期结束日',
  closes_project: '是否关闭项目',
  project_status: '项目目标状态',
  requirement_status: '需求目标状态',
  quotation_policy_required: '是否需报价策略',
  quotation_composite: '是否复合报价',
  quotation_effect: '报价后续影响',
  cancel_pending_tasks: '是否取消待办',
  sync_revision7_work_items: '是否同步工作项',
  preview_id: '预览批次 ID',
  changed_count: '受影响记录数',
  affected_report_count: '受影响周报数',
  change_id: '变更批次 ID',
  owner_pm_name: '责任 PM',
  valid_count: '有效行数',
  error_count: '异常行数',
  month_id: '月度出勤 ID',
  target_kind: '目标类型',
  target_id: '目标 ID',
  effective_id: '生效记录 ID',
  outcome: '裁决结论',
  note: '说明',
  line_id: '明细行 ID',
  target_subject_id: '目标外部人员 ID',
  confirmed: '是否确认',
  person_type: '人员类型',
  employment_status: '在职状态',
  is_primary: '是否主任职',
  work_stage: '作业阶段',
  effective_from: '生效起始日',
  unit_rate: '外部单价',
  required_days: '月度折算天数',
  account_id: '银行账户 ID',
  entry_id: '日记账 ID',
  allocation_id: '关联分配 ID',
  transfer_id: '内部转账 ID',
  intent_id: '转账意向 ID',
  expense_id: '报销审批 ID',
  offset_id: '冲抵记录 ID',
  invoice_no: '发票号码',
  issued_on: '开票日期',
  invoice_file_id: '发票文件 ID',
  opening_date: '期初日期',
  opening_amount: '期初金额',
  as_of_date: '核对截止日',
  actual_balance: '实际余额',
  evidence_reference: '依据说明',
  outgoing_entry_id: '转出流水 ID',
  incoming_entry_id: '转入流水 ID',
  target_account_id: '目标账户 ID',
  decision_count: '决策行数',
  business_date: '业务发生日期',
  payer: '收付款人',
  total_amount: '总金额',
  taxpayer_id: '纳税人识别号',
  short_name: '公司简称',
  full_name: '公司全称',
  payment_terms_days: '账期（天）',
  lines: '冲抵明细',
  replacement: '替代流水',
  project_type: '项目类型',
  enabled: '是否启用',
  kind: '策略类别',
  mode: '审批模式',
  location_id: '工作地点 ID',
  confirm_history: '确认历史影响',
  daily_rate: '日成本标准',
  daily_cost: '岗位日成本',
  group_count: '分组数',
  archive_id: '归档 ID',
  request_id: '招聘需求 ID',
  candidate_id: '候选人 ID',
  onboarding_id: '入职个案 ID',
  current_status: '当前状态',
  current_stage: '当前阶段',
  expected_version: '预期版本',
  expected_revision: '预期修订号',
  subsidy_days: '补贴天数',
  organization_id: '部门 ID',
  effective_to: '结束日期',
  cost_label: '成本标签',
  app_profile: '飞书应用配置',
  batch_key: '同步批次键',
  result: '办理结果',
  current_revision: '当前修订号',
  user_id: '登录账号 ID',
  source_id: '同步来源 ID',
  sync_config_id: '同步配置 ID',
  sync_enabled: '启用同步',
  person_count: '人员数',
  department_count: '部门数',
  instance_count: '审批实例数',
  config_id: '配置 ID',
  start_date: '起始日期',
  through_date: '截止日期',
  enabled_types: '启用的审批类型',
  outing_type: '外出类型',
  start_at: '开始时间',
  end_at: '结束时间',
  label: '成本标签',
  manager_id: '直属上级 ID',
  taxpayer_id_updated: '是否更新税号',
  bank_account_updated: '是否更新银行账号',
  account_number_updated: '是否更新账户号码',
  preview_token: '预览校验令牌',
  token_digest: '令牌摘要',
  inheritance_token: '继承校验令牌',
  facts_digest: '事实摘要',
  detail_digest: '详情摘要',
  snapshot_digest: '快照摘要',
  outputs_digest: '产出配置摘要',
  snapshot: '快照摘要',
  object: '对象摘要',
  group: '验收组摘要',
  customer_information: '客户资料摘要',
  task: '审批任务',
  tasks: '关联审批任务',
  project: '项目信息',
  customer: '客户信息',
  commercial: '商机与财务校验',
  application: '立项申请',
  requirement: '项目需求',
  people: '相关人员',
  assignments: '任职信息',
  trial: '试标信息',
  policy: '策略依据',
  policy_config: '授权策略配置',
  target_pm: '目标项目经理',
  execution_plan: '执行计划',
  outstanding_stage_acceptances: '未结阶段验收',
  allocations: '分配明细',
  receivables: '应收记录',
  receipts: '回款记录',
  batches: '验收批次',
  quotes: '报价记录',
  adjustments: '报价调整',
  revision: '权限配置修订号',
  affected_count: '预计影响人数',
  affected_people: '受影响人员',
  role_name: '角色名称',
  permission_count: '角色权限数',
  scope_count: '配置范围数',
  sync_existing_bindings: '同步已有授权',
  sync_scope_count: '同步范围项数',
  sync_binding_count: '同步目标授权数',
  sync_binding_ids: '指定同步授权 ID',
  target_type: '授权对象类型',
  target_label: '目标说明',
  targets: '变更目标列表',
  effect: '例外类型',
  times_digest: '有效期状态摘要',
};

export const LONG_TEXT_THRESHOLD = 120;
export const TOKEN_COLLAPSE_THRESHOLD = 48;
const COMPACT_ATOMIC_MAX_LENGTH = 32;
const COMPACT_ATOMIC_RE = /^[A-Za-z0-9_.:/@+-]+$/;
const SHA256_HEX_RE = /^[0-9a-f]{64}$/i;

export function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** True for non-empty nested objects or arrays containing structured objects/arrays. */
export function isStructuredGroupValue(value: unknown): boolean {
  if (isPlainRecord(value)) {
    return Object.keys(value).length > 0;
  }
  if (Array.isArray(value)) {
    return value.some(item => isPlainRecord(item) || Array.isArray(item));
  }
  return false;
}

/** True when a top-level section value (such as bindings) contains nested object groups. */
export function hasNestedStructure(value: unknown): boolean {
  if (isPlainRecord(value)) {
    return Object.values(value).some(isStructuredGroupValue);
  }
  if (Array.isArray(value)) {
    return value.some(item => isPlainRecord(item) || Array.isArray(item));
  }
  return false;
}

export function splitObjectEntries(record: Record<string, unknown>): {
  scalarEntries: Array<[string, unknown]>;
  groupEntries: Array<[string, unknown]>;
} {
  const scalarEntries: Array<[string, unknown]> = [];
  const groupEntries: Array<[string, unknown]> = [];
  for (const entry of Object.entries(record)) {
    if (isStructuredGroupValue(entry[1])) {
      groupEntries.push(entry);
    } else {
      scalarEntries.push(entry);
    }
  }
  return { scalarEntries, groupEntries };
}

export function isTokenField(fieldKey?: string): boolean {
  return Boolean(fieldKey && (fieldKey === 'preview_token' || fieldKey.endsWith('_token')));
}

export function isDigestField(fieldKey?: string, text?: string): boolean {
  if (fieldKey && fieldKey.endsWith('_digest')) return true;
  return Boolean(text && SHA256_HEX_RE.test(text));
}

export function isCollapsibleCodeField(fieldKey?: string, text?: string): boolean {
  return isTokenField(fieldKey) || isDigestField(fieldKey, text);
}

export function shouldCollapseFactText(text: string, fieldKey?: string): boolean {
  return (
    text.length > LONG_TEXT_THRESHOLD ||
    (isCollapsibleCodeField(fieldKey, text) && text.length > TOKEN_COLLAPSE_THRESHOLD)
  );
}

export function summarizeFactText(text: string, codeLike: boolean): string {
  if (codeLike) {
    if (text.length > 64) {
      return `${text.slice(0, 20)}…${text.slice(-12)}`;
    }
    if (text.length > 32) {
      return `${text.slice(0, 12)}…${text.slice(-8)}`;
    }
  }
  return `${text.slice(0, 88)}…`;
}

/**
 * Short atomic tokens (enums like CLOSED/ACTIVE, numbers like 1323, command IDs, ISO dates)
 * must never be split mid-token across vertical lines.
 */
export function isCompactAtomicValue(text: string): boolean {
  return text.length > 0 && text.length <= COMPACT_ATOMIC_MAX_LENGTH && COMPACT_ATOMIC_RE.test(text);
}

export function describeGroupSummary(value: unknown): string {
  if (Array.isArray(value)) {
    return `共 ${value.length} 项`;
  }
  if (isPlainRecord(value)) {
    return `${Object.keys(value).length} 个字段`;
  }
  return '';
}

export function resolveFactLabel(key: string): { zh?: string; key: string } {
  const zh = PLAN_FACT_LABELS[key];
  return zh ? { zh, key } : { key };
}
