const EMPLOYMENT_STATUS_LABELS: Record<string, string> = {
  EMPLOYED: '在职',
  LEAVING: '离职中',
  LEFT: '已离职',
  PENDING_ONBOARDING: '待入职',
  ONBOARDING: '入职中',
  PROBATION: '试用期',
  RESIGNED: '已离职',
  ACTIVE: '在职',
  INACTIVE: '已停用',
};

const EMPLOYMENT_TYPE_LABELS: Record<string, string> = {
  FULL_TIME: '全职',
  REGULAR: '全职',
  INTERN: '实习生',
  STUDENT_INTERN: '在校实习生',
  FORMER_INTERN: '实习留任',
  PART_TIME: '兼职',
  OUTSOURCING: '外包',
  DISPATCH: '劳务派遣',
  CONTRACTOR: '外部合作',
};

const ERROR_CODE_LABELS: Record<string, string> = {
  FEISHU_ACCOUNT_UNBOUND: '未绑定有效企业飞书账号',
  FEISHU_ACCOUNT_CHANGED: '员工企业飞书账号已变更',
  RETRY_ACCOUNT_CHANGED: '员工企业飞书账号已变更',
  PREVIEW_STALE: '预览信息已过期，请重新预览',
  WORKER_REDELIVERED_UNCONFIRMED: '推送结果待核查',
  CONFIRMED_UNDELIVERED: '经核查原推送未送达',
  FADADA_LAUNCH_REDELIVERED: '发送中断需人工核对',
  FADADA_CREATE_UNKNOWN: '签署平台响应异常需人工核对',
  SOURCE_ROLLED_BACK: '已退回原申请重发',
  UNMATCHED: '未匹配到适用规则',
};

export function formatEmploymentStatus(raw: string | null | undefined): string {
  const key = (raw ?? '').trim().toUpperCase();
  if (!key) return '—';
  return EMPLOYMENT_STATUS_LABELS[key] ?? raw ?? '—';
}

export function formatEmploymentType(raw: string | null | undefined): string {
  const key = (raw ?? '').trim().toUpperCase();
  if (!key) return '—';
  return EMPLOYMENT_TYPE_LABELS[key] ?? raw ?? '—';
}

export function formatDeliveryErrorReason(
  errorCode: string | null | undefined,
  errorMessage: string | null | undefined,
): string {
  const msg = (errorMessage ?? '').trim();
  const code = (errorCode ?? '').trim();
  if (msg) return msg;
  if (!code) return '—';
  return ERROR_CODE_LABELS[code] ?? '推送异常，请查看详情或联系管理员';
}
