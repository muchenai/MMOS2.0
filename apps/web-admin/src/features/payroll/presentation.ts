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
  'funding.estimate_generated': '生成月度资金需求测算',
  'funding.notice_retry': '重试发送资金审批通知',
  'coverage.rule_configured': '维护保障缴存规则',
  'coverage.manual_request': '人工登记保障变更任务',
  'coverage.auto_generate': '自动生成月度保障名单',
  'coverage.incident_recorded': '登记保障异常事件',
  'coverage.roster_exported': '导出月度保障明细',
  'payroll.arrears.imported': '导入欠款扣回台账',
  'payroll.monthly_adjustment.revised': '维护月度手工调项',
  'payroll.rate_approval.saved': '维护项目单价与提成审批',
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
