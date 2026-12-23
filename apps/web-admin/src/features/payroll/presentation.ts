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

function roundDecimalHalfUp(raw: string, decimals: number): string | null {
  const trimmed = raw.trim();
  const match = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(trimmed);
  if (!match) return null;
  const negative = match[1] === '-';
  const intPart = match[2];
  const fracPart = match[3] ?? '';
  const scale = 10n ** BigInt(decimals);
  let scaled: bigint;
  if (fracPart.length <= decimals) {
    scaled = BigInt(intPart + fracPart.padEnd(decimals, '0'));
  } else {
    const keep = fracPart.slice(0, decimals);
    const nextDigit = Number(fracPart[decimals]);
    scaled = BigInt(intPart + keep) + (nextDigit >= 5 ? 1n : 0n);
  }
  if (scaled === 0n) {
    return decimals > 0 ? `0.${'0'.repeat(decimals)}` : '0';
  }
  const whole = scaled / scale;
  const rem = scaled % scale;
  const sign = negative ? '-' : '';
  return decimals > 0 ? `${sign}${whole}.${rem.toString().padStart(decimals, '0')}` : `${sign}${whole}`;
}

export function formatPayrollMoney(value: string | number | null | undefined, empty = '—'): string {
  if (value == null || value === '') return empty;
  const text = typeof value === 'number' ? (Number.isFinite(value) ? value.toFixed(6) : '') : String(value).trim();
  if (!text) return empty;
  return roundDecimalHalfUp(text, 2) ?? text;
}

export function formatPayrollDays(value: string | number | null | undefined, empty = '—'): string {
  if (value == null || value === '') return empty;
  const text = typeof value === 'number' ? (Number.isFinite(value) ? value.toFixed(6) : '') : String(value).trim();
  if (!text) return empty;
  return roundDecimalHalfUp(text, 2) ?? text;
}

export function formatPayrollPercent(value: string | number | null | undefined, empty = '—'): string {
  if (value == null || value === '') return empty;
  const raw = typeof value === 'number' ? value : Number(String(value).trim());
  if (!Number.isFinite(raw)) return String(value);
  return `${(raw * 100).toFixed(2)}%`;
}

function extractVersion(ref: string): string | null {
  const match = /@(\d+)/.exec(ref);
  return match ? match[1] : null;
}

export function formatSourceRef(key: string, ref: string): string {
  const ver = extractVersion(ref);
  const verSuffix = ver ? `（第 ${ver} 版）` : '';
  switch (key) {
    case 'attendance':
      return `考勤已锁定${verSuffix}`;
    case 'adjustment':
      return `手工薪资调整${verSuffix}`;
    case 'benefits':
      return `补贴数据已确认${verSuffix}`;
    case 'performance':
      return `提成与绩效已确认${verSuffix}`;
    case 'training':
      return `培训补贴已确认${verSuffix}`;
    case 'insurance':
      return `五险实缴已确认${verSuffix}`;
    case 'social_fee_month':
      return `五险费款所属月 ${ref}`;
    case 'social_mapping':
      return '五险归属规则已核对';
    case 'tax':
      return `个税结果已确认${verSuffix}`;
    case 'tax_filing':
      return '个税申报分项已确认';
    case 'tax_waiver':
      return '已登记免扣个税';
    case 'tax_fee_month':
      return `个税费款所属月 ${ref}`;
    case 'fund':
      return `公积金结果已确认${verSuffix}`;
    case 'fund_backpay':
      return `公积金补缴已确认${verSuffix}`;
    case 'fund_fee_month':
      return `公积金费款所属月 ${ref}`;
    case 'fund_not_applicable':
      return '本月无需缴存公积金';
    case 'leave_coverage':
      return `带薪年假已核对${verSuffix}`;
    case 'rate_approval':
      return `分段计薪已核定${verSuffix}`;
    default:
      return ver ? `已确认来源${verSuffix}` : '已确认来源';
  }
}
