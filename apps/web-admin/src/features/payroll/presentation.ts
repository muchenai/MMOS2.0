import { formatAmount } from '../../shared/presentation/formatAmount';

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
  AUTO_STANDARD: '薪资变动自动定级',
  SPECIAL_PLAN: '特殊方案启用',
  SPECIAL_PLAN_EXPIRED: '特殊方案到期回退',
  TRANSFER_INTERNAL: '交付内调岗换档',
  TRANSFER_INTO_DELIVERY: '职能转入交付定级',
  TRANSFER_OUT_FUNCTIONAL: '转出职能取消',
  RULE_REEVALUATION: '规则改版批量重评',
  MANUAL_OVERRIDE: '人工补填/纠错',
  HISTORICAL_IMPORT: '历史导入',
  LOCATION_CONFLICT: '实习生岗位与地点冲突待核',
  FUNCTIONAL_EXEMPT: '无（职能豁免）',
  CANCELLED_FUNCTIONAL: '已取消（转出至职能）',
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
  'payroll_bank_card.switched': '切换发薪卡',
  'payroll_sensitive.revealed': '受控查看敏感明文',
  'payroll_sensitive.exported': '受控导出薪资明文',
  'payroll_entity.created': '新增公司发薪主体',
  'payroll_entity.updated': '编辑公司发薪主体',
  'payroll_entity.enabled': '变更发薪主体启停状态',
  'payroll_special_cost_plan.created': '新增员工特殊成本方案',
  'payroll_special_cost_plan.deactivated': '停用员工特殊成本方案',
  'payroll.cost_grade_rate_changed': '调整人员成本级别标准',
  'position_cost_batch.applied': '批量维护岗位成本',
  'position_cost_batch.retried': '重试岗位成本批量维护',
  'position_cost_mapping.applied': '维护岗位成本映射',
  // 补贴与稳岗台账
  'payroll_subsidy.policy_updated': '更新补贴规则配置',
  'payroll_subsidy.referrals_synced': '同步内推奖励台账',
  'payroll_subsidy.referrals_imported': '导入内推奖励记录',
  'payroll_subsidy.referrals_exported': '导出内推奖励台账',
  'payroll_subsidy.special_synced': '同步特殊补贴台账',
  'payroll_subsidy.special_monthly_checked': '核对月度特殊补贴',
  'payroll_subsidy.special_exported': '导出特殊补贴台账',
  'payroll_subsidy.internship_exported': '导出实习生补贴台账',
  'payroll_subsidy.commute_exported': '导出通勤补贴台账',
  'payroll_subsidy.training_exported': '导出培训补贴台账',
  'payroll_subsidy.anomalies_scanned': '扫描补贴异常提醒',
  'payroll_subsidy.anomaly_resolved': '处理补贴异常提醒',
  'payroll_subsidy.anomalies_pushed': '推送补贴异常提醒',
  'payroll_retention.opening_imported': '导入稳岗满50天期初余额',
  'payroll_retention.month_synced': '累加同步月度稳岗天数',
  'payroll_retention.qualified_exported': '导出稳岗达标名单',
  // 月度考勤核对
  'payroll_attendance_cycle.prechecked': '执行月度考勤异常核查',
  'payroll_attendance_cycle.issue_resolved': '人工核验放行考勤异常',
  'payroll_attendance_cycle.issues_pushed': '推送考勤异常通知',
  'payroll_attendance_cycle.baseline_frozen': '保存当月初版出勤快照',
  'payroll_attendance_cycle.functional_reread': '重读职能线飞书月度考勤',
  'payroll_attendance_cycle.resigned_imported': '导入历史离职人员考勤',
  'payroll_attendance_cycle.fused': '生成双线月度考勤汇总',
  'payroll_attendance_cycle.sealed': '封口月度考勤周期',
  'payroll_attendance_cycle.verification_exported': '导出月度考勤核对表',
  'payroll_attendance_cycle.fusion_exported': '导出双线考勤汇总表',
  // 社保五险台账
  'payroll_social.profile_saved': '维护五险参保档案',
  'payroll_social.tasks_synced': '刷新两轮增减员名单',
  'payroll_social.tasks_merged': '合入次月增减员队列',
  'payroll_social.task_submitted': '提交五险增减员办理',
  'payroll_social.task_completed': '登记五险增减员回执成功',
  'payroll_social.task_failed': '登记五险增减员办理失败',
  'payroll_social.tasks_exported': '导出五险增减员申报表',
  'payroll_social.stop_reminders_pushed': '推送离职停保提醒',
  'payroll_social.payments_imported': '导入五险实缴明细',
  'payroll_social.reconciled': '执行五险实缴与台账对账',
  'payroll_social.alert_resolved': '核销五险对账差异预警',
  'payroll_social.alerts_pushed': '推送五险对账差异预警',
  'payroll_social.ledger_exported': '导出五险月度实缴台账',
  'payroll_social.overdue_expense_recorded': '登记离职逾期停保公司承担费用',
  'payroll_social.overdue_expenses_exported': '导出离职逾期公司承担明细',
  // 提成与 PM 保底台账
  'payroll_commission.batch_imported': '导入财务月度提成表',
  'payroll_commission.row_remarks_updated': '更新提成行备注',
  'payroll_commission.loss_alert_acknowledged': '复核确认历史亏损预警',
  'payroll_commission.pm_loss_opening_imported': '导入PM历史亏损期初余额',
  'payroll_commission.pm_loss_entry_saved': '维护PM月度历史亏损记录',
  'payroll_commission.final_calculated': '执行提成与Offer保底就高核算',
  'payroll_commission.final_exported': '导出月度提成最终核算表',
  'payroll_commission.positive_manager_pool_exported': '导出正数项目经理提成池',
  // 薪资二期关联动作
  'salary_close.snapshot_materialized': '固化月度封账算薪快照',
  'salary_close.approval_link': '关联月度发薪终审单号',
  'funding.estimate_generated': '生成月度资金需求测算',
  'funding.approval_export': '导出资金审批申请表',
  'funding.forecast_export': '导出资金测算明细表',
  'funding.notice_retry': '重试发送资金审批通知',
  'coverage.rule_configured': '维护保障缴存规则',
  'coverage.manual_request': '人工登记保障变更任务',
  'coverage.auto_generate': '自动生成月度保障名单',
  'coverage.incident_recorded': '登记保障异常事件',
  'coverage.roster_exported': '导出月度保障明细',
  'payroll.arrears.imported': '导入欠款扣回台账',
  'payroll.monthly_adjustment.revised': '维护月度手工调项',
  'payroll.rate_approval.saved': '维护项目单价与提成审批',
  'payslip.export.download': '下载工资条/发薪明细',
  STATUTORY_CONFIRM: '确认个税与公积金导入入账',
  STATUTORY_MERGE_TAX_SLIPS: '合并税单重算',
  TAX_FILING_CONFIRMED: '报税申报确认',
  TAX_FILING_DOWNLOADED: '下载报税申报底表',
  TAX_FILING_FAILED: '报税申报底表生成失败',
  TAX_FILING_DOWNLOAD_FAILED: '报税申报底表下载失败',
};

export const COMMON_CHINESE_BANK_OPTIONS = [
  '招商银行',
  '中国工商银行',
  '中国建设银行',
  '中国农业银行',
  '中国银行',
  '交通银行',
  '中国邮政储蓄银行',
  '中信银行',
  '中国光大银行',
  '华夏银行',
  '中国民生银行',
  '广发银行',
  '平安银行',
  '兴业银行',
  '上海浦东发展银行',
  '重庆银行',
  '成都银行',
  '重庆农村商业银行',
] as const;

export function validateChineseBankName(value: string | null | undefined): string | null {
  const clean = (value ?? '').trim();
  if (!clean) return '请填写银行名称（如：招商银行）';
  const cjkCount = (clean.match(/[\u4e00-\u9fff]/g) ?? []).length;
  if (cjkCount < 2 || !/^[\u4e00-\u9fffA-Za-z0-9\s()（）·\-&]+$/.test(clean)) {
    return '银行名称格式无效，请输入包含至少 2 个中文汉字的规范银行名称（如：招商银行）';
  }
  return null;
}

export function validatePersonIdNumber(value: string | null | undefined): string | null {
  const raw = (value ?? '').trim();
  if (!raw) return '请输入完整身份证件号';
  if (/\s/.test(raw)) return '身份证件号不可包含空格，请检查后重新输入';
  const canonical = raw.replace(/（/g, '(').replace(/）/g, ')').toUpperCase();
  if (/^\d{17}[\dX]$/.test(canonical) || /^\d{15}$/.test(canonical)) {
    return null;
  }
  if (!/^[0-9A-Z()]{6,20}$/.test(canonical) || !/\d/.test(canonical)) {
    return '身份证件号格式无效：请输入 18 位中国大陆身份证号，或 6~20 位含数字的有效通行证/护照号（不可含空格或纯字母）';
  }
  if ((canonical.includes('(') || canonical.includes(')')) && !/^[0-9A-Z]+\([0-9A-Z]\)$/.test(canonical)) {
    return '身份证件号括号格式无效，请检查后重新输入';
  }
  return null;
}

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

export function formatPayrollYuan(value: string | number | null | undefined): string {
  const amount = formatAmount(value);
  return amount === '—' ? amount : `¥${amount}`;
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
