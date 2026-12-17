export const COMMISSION_ROLE_LABELS: Record<string, string> = {
  PM: '项目经理', PA: '项目助理', QA: '质控组长', QC: '质检员', TEACHING: '带教', AWARD: '带教成果补贴',
};

export const SALARY_LINE_LABELS: Record<string, string> = {
  PROJECT: '项目线',
  FUNCTIONAL: '职能线',
};

export const TAX_TYPE_LABELS: Record<string, string> = {
  WAGES_SALARIES: '工资薪金',
  CONTINUOUS_LABOR: '连续劳务',
  NON_CONTINUOUS_LABOR: '非连续劳务',
  LABOR_REMUNERATION: '劳务报酬',
  INTERN_STIPEND: '实习劳务',
};

export const PAY_UNIT_LABELS: Record<string, string> = {
  DAILY: '元/天',
  MONTHLY: '元/月',
};

export const CHANGE_TYPE_LABELS: Record<string, string> = {
  INITIAL: '建档初始化',
  CONVERSION: '转正',
  INTERN_LOCATION_CHANGE: '实习生工作地点变更',
  TRANSFER: '调岗',
  PROMOTION: '晋升',
  INTERN_RETENTION: '实习留任',
  MANUAL_ADJUSTMENT: '人工调薪/标准变更',
};

export const VERSION_STATUS_META: Record<string, { label: string; color: string }> = {
  EFFECTIVE: { label: '已生效', color: 'green' },
  CONFLICT_PENDING: { label: '同日冲突待核', color: 'red' },
  SUPERSEDED: { label: '已替代', color: 'default' },
};

export const COST_SOURCE_LABELS: Record<string, string> = {
  AUTO_STANDARD: '按公司标准自动定级',
  SPECIAL_PLAN: '特殊成本方案优先',
  SPECIAL_PLAN_EXPIRED: '特殊方案到期回退常规标准',
};

export const CARD_ENTRYPOINT_LABELS: Record<string, string> = {
  AUTO_INIT: '建档自动初始化',
  PAYROLL_PROFILE: '个人薪资档案',
  PERSON_BANK_TAB: '人员主库 · 银行资料',
};

export const SPECIAL_PLAN_STATUS_META: Record<string, { label: string; color: string }> = {
  ACTIVE: { label: '生效中', color: 'purple' },
  SCHEDULED: { label: '未到生效日', color: 'blue' },
  EXPIRED: { label: '已到期回退', color: 'default' },
  INACTIVE: { label: '已停用', color: 'default' },
};

export const ENTITY_CHANGE_ACTION_LABELS: Record<string, string> = {
  CREATE: '新增主体',
  UPDATE: '编辑资料',
  ENABLE: '启用主体',
  DISABLE: '停用主体',
};

export const SENSITIVE_AUDIT_ACTION_LABELS: Record<string, string> = {
  'payroll_profile.created': '新建薪资档案',
  'payroll_profile.version_created': '新增薪资版本',
  'payroll_profile.conflict_resolved': '同日冲突排序确认',
  'payroll_profile.line_segment_added': '新增薪资线路分段',
  'payroll_profile.identity_updated': '维护加密证件号',
  'payroll_profile.retention_subsidy_updated': '更新稳岗补贴状态',
  'payroll_bank_card.switched': '原子切换发薪卡',
  'payroll_sensitive.revealed': '受控查看敏感明文',
  'payroll_sensitive.exported': '受控导出薪资明文',
};

export function formatPayItem(amount: string | null | undefined, unit: string | null | undefined): string {
  const num = Number(amount ?? '0');
  const formatted = Number.isFinite(num)
    ? num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : amount ?? '0.00';
  return `${formatted} ${PAY_UNIT_LABELS[unit ?? 'MONTHLY'] ?? '元/月'}`;
}

export function formatPamSummary(row: {
  p_amount: string;
  p_unit: string;
  a_amount: string;
  a_unit: string;
  m_amount: string;
  m_unit: string;
}): string {
  const parts: string[] = [`底薪 ${formatPayItem(row.p_amount, row.p_unit)}`];
  if (Number(row.a_amount) > 0) parts.push(`能力 ${formatPayItem(row.a_amount, row.a_unit)}`);
  if (Number(row.m_amount) > 0) parts.push(`管理 ${formatPayItem(row.m_amount, row.m_unit)}`);
  return parts.join(' + ');
}
