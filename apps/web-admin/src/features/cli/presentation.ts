import type { components } from '@mmos/api-client';

export type DeviceInfo = components['schemas']['DeviceInfo'];
export type GrantInfo = components['schemas']['GrantInfo'];
export type ScopeDetail = components['schemas']['ScopeDetail'];

const FALLBACK_GROUPS: Record<string, { domain: string; domain_label: string; group: string; group_label: string }> = {
  project: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  execution: { domain: 'annotation', domain_label: '项目经营与财务', group: 'execution', group_label: '项目执行与调配' },
  requirement: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  application: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  trial: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  quotation: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  acceptance: { domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营' },
  settlement: { domain: 'annotation', domain_label: '项目经营与财务', group: 'settlement', group_label: '结算与财务' },
  approval: { domain: 'approval', domain_label: '审批待办与治理', group: 'approval', group_label: '审批待办' },
  file: { domain: 'integration', domain_label: '文件与外部集成', group: 'file', group_label: '受控文件' },
};

const FALLBACK_SESSION_SCOPES = new Set([
  'requirement:unpublish',
  'application:direct-initiate',
  'project:reassign',
  'trial:result',
  'project:delivery:pause',
  'project:delivery:resume',
  'project:delivery:confirm-operating',
  'settlement:billing-request:complete-zero',
  'settlement:receipt:create',
  'settlement:receipt:allocate',
  'settlement:receipt:reverse',
  'settlement:allocation:reverse',
  'settlement:invoice:create',
  'settlement:group-invoice:create',
  'settlement:invoice:reverse',
  'settlement:invoice:register-receipt',
  'settlement:income:create',
  'settlement:income:allocate',
  'settlement:group:complete-zero',
  'approval:application:approve',
  'approval:application:return',
  'approval:quotation:approve',
  'approval:quotation:return',
  'approval:acceptance:approve',
  'approval:acceptance:return',
]);

export function resolveScopeDetails(
  scopes: string[],
  serverDetails?: ScopeDetail[],
): { details: ScopeDetail[]; unknownScopes: string[] } {
  const byScope = new Map((serverDetails ?? []).map(item => [item.scope, item]));
  const details: ScopeDetail[] = [];
  const unknownScopes: string[] = [];
  for (const scope of scopes) {
    const server = byScope.get(scope);
    if (server) {
      details.push(server);
      continue;
    }
    const label = scopeLabels[scope];
    if (!label) {
      unknownScopes.push(scope);
      continue;
    }
    const prefix = scope.startsWith('project:personnel:') ? 'execution' : scope.split(':')[0] ?? 'project';
    const meta = FALLBACK_GROUPS[prefix] ?? FALLBACK_GROUPS.project;
    details.push({
      scope,
      domain: meta.domain,
      domain_label: meta.domain_label,
      group: meta.group,
      group_label: meta.group_label,
      label,
      risk: scope.endsWith(':read') ? 'read' : 'write',
      confirmation_mode: FALLBACK_SESSION_SCOPES.has(scope) ? 'session' : 'none',
    });
  }
  return { details, unknownScopes };
}

export interface ScopeGroupBucket {
  group: string;
  group_label: string;
  domain_label: string;
  items: ScopeDetail[];
}

export function groupScopeDetails(details: ScopeDetail[]): ScopeGroupBucket[] {
  const buckets = new Map<string, ScopeGroupBucket>();
  for (const item of details) {
    const existing = buckets.get(item.group);
    if (existing) {
      existing.items.push(item);
    } else {
      buckets.set(item.group, {
        group: item.group,
        group_label: item.group_label,
        domain_label: item.domain_label,
        items: [item],
      });
    }
  }
  return [...buckets.values()];
}

export function scopeRiskTag(detail: ScopeDetail): { color: string; text: string } {
  if (detail.risk === 'read') return { color: 'blue', text: '只读' };
  if (detail.confirmation_mode === 'session') return { color: 'red', text: '高危·需Session确认' };
  return { color: 'orange', text: '写入' };
}

export function resolveGrantScopeLabels(scopes: string[], serverDetails?: ScopeDetail[]): string[] {
  const byScope = new Map((serverDetails ?? []).map(item => [item.scope, item.label]));
  return scopes.map(scope => byScope.get(scope) ?? scopeLabels[scope] ?? scope);
}

export function formatGrantScopes(scopes: string[], serverDetails?: ScopeDetail[]): string {
  return resolveGrantScopeLabels(scopes, serverDetails).join('、');
}
export const scopeLabels: Record<string, string> = {
  'requirement:unpublish': '下架需求',
  'application:direct-initiate': '直接立项',
  'project:reassign': '改派项目经理',
  'trial:result': '登记试标结果',
  'settlement:billing-request:complete-zero': '完成单项零额开票',
  'project:delivery:pause': '暂停项目',
  'project:delivery:resume': '恢复项目',
  'project:delivery:confirm-operating': '确认项目运营',
  'settlement:receipt:create': '旧回款登记（已停用）',
  'settlement:receipt:allocate': '旧回款分配（已停用）',
  'settlement:receipt:reverse': '回款冲销（未开放）',
  'settlement:allocation:reverse': '分配冲销（未开放）',
  'settlement:invoice:create': '创建旧版项目发票',
  'settlement:group-invoice:create': '创建验收组发票',
  'settlement:invoice:reverse': '冲销发票',
  'settlement:invoice:register-receipt': '登记累计回款',
  'settlement:income:create': '登记实际收入',
  'settlement:income:allocate': '追加收入分配',
  'settlement:group:complete-zero': '完成全组零额开票',
  'approval:application:approve': '通过立项审批',
  'approval:application:return': '退回立项审批',
  'approval:quotation:approve': '通过报价审批',
  'approval:quotation:return': '退回报价审批',
  'approval:acceptance:approve': '通过验收审批',
  'approval:acceptance:return': '退回验收审批',
  'file:write': '上传项目受控文件',
  'requirement:write': '创建和修改需求、承接需求',
  'requirement:submit': '提交需求',
  'application:write': '修改和撤回立项申请',
  'application:submit': '提交立项申请',
  'quotation:write': '创建和修改报价',
  'quotation:submit': '提交报价',
  'acceptance:write': '创建、修改和撤回验收',
  'acceptance:submit': '提交验收',
  'project:write': '修改项目基础资料和进展',
  'project:read': '读取项目', 'quotation:read': '读取报价',
  'requirement:read': '读取需求',
  'application:read': '读取立项申请',
  'trial:read': '读取试标',
  'acceptance:read': '读取验收',
  'settlement:read': '读取结算',
  'approval:read': '读取审批待办',
  'project:personnel:read': '读取项目人员名册、脱敏用人画像与执行招聘需求',
  'project:personnel:education-attachment:read': '下载项目成员学历证明原件（敏感只读）',
  'file:read': '查看和下载项目签单、利润、验收及发票文件',
};
const CLI_ERROR_MESSAGES: Record<string, string> = {
  REQUEST_FAILED: '请求未完成，请稍后重试',
  FORBIDDEN: '当前无权执行此操作',
  UNAUTHORIZED: '登录状态已失效，请重新登录',
  AUTHENTICATION_REQUIRED: '登录状态已失效，请重新登录',
  NOT_FOUND: '对应记录不存在或已失效',
  UNKNOWN_REQUEST: '授权请求不存在或已失效',
  UNKNOWN_PLAN: '计划不存在、已失效或当前账号无权查看',
  EXPIRED: '请求已过期',
  EXPIRED_REQUEST: '授权请求已过期',
  PLAN_EXPIRED: '计划已过期，请返回 CLI 重新生成计划',
  REQUEST_ALREADY_DECIDED: '该授权请求已处理',
  INSTANCE_MISMATCH: '当前系统实例不匹配',
  INVALID_SCOPE: '请求包含不支持的操作权限',
  SCOPE_DENIED: '当前权限不足',
  CLI_UNAVAILABLE: 'CLI 服务暂不可用',
  COMMAND_NOT_ENABLED: '当前命令暂未开放，无法继续操作',
  CONTRACT_MISMATCH: '客户端契约版本与服务端不一致，请更新后重试',
  RATE_LIMITED: '操作过于频繁，请稍后再试',
  MIXED_AUTH: '认证方式冲突，请刷新后重试',
  PLAN_STALE: '业务数据已变化，请返回 CLI 重新生成计划',
  PLAN_CONSUMED: '该计划已执行，无需重复确认',
  PLAN_NOT_CONFIRMED: '该计划尚未确认',
  IDEMPOTENCY_CONFLICT: '重复提交冲突，请核实处理结果',
  CONFLICT: '记录状态已变更，请刷新后重试',
  INVALID_PARAMS: '请求参数不符合要求',
  VALIDATION_ERROR: '请求参数不符合要求',
  STORAGE_DELETE_FAILED: '存储删除失败，请稍后刷新核实',
  AUTHORIZATION_REVOKED: '当前项目权限已失效',
  FILE_PROTECTED: '文件已受业务引用保护，无法清理',
  RETRIES_EXHAUSTED: '后台重试次数已用尽，请联系管理员核查',
  EXECUTION_OUTCOME_UNKNOWN: '执行结果暂不可确认，请刷新核实',
};

export interface CliFailureDetail {
  message: string;
  requestId?: string;
}

export class CliRequestError extends Error {
  readonly requestId?: string;

  constructor(message: string, requestId?: string) {
    super(message);
    this.name = 'CliRequestError';
    this.requestId = requestId;
  }
}

export function extractCliRequestId(
  value: unknown,
  response?: { headers?: { get(name: string): string | null } },
): string | undefined {
  if (value && typeof value === 'object') {
    if ('meta' in value && value.meta && typeof value.meta === 'object' && 'request_id' in value.meta) {
      const id = value.meta.request_id;
      if (typeof id === 'string' && id.trim()) return id.trim();
    }
    if ('request_id' in value && typeof value.request_id === 'string' && value.request_id.trim()) {
      return value.request_id.trim();
    }
  }
  const headerId = response?.headers?.get?.('X-Request-ID')?.trim();
  return headerId || undefined;
}

export function cliFailure(value: unknown): string {
  if (value && typeof value === 'object' && 'error' in value) {
    const error = value.error;
    if (error && typeof error === 'object' && 'code' in error &&
        typeof error.code === 'string' && /^[A-Z0-9_]{1,60}$/.test(error.code)) {
      return CLI_ERROR_MESSAGES[error.code] ?? '服务处理异常，请稍后重试';
    }
  }
  if (value && typeof value === 'object' && 'detail' in value && typeof value.detail === 'string') {
    const detail = value.detail.trim();
    if (detail && !/^[A-Z0-9_]{1,60}$/.test(detail)) return detail;
  }
  return CLI_ERROR_MESSAGES.REQUEST_FAILED;
}

export function cliFailureDetail(
  value: unknown,
  response?: { headers?: { get(name: string): string | null } },
): CliFailureDetail {
  return {
    message: cliFailure(value),
    requestId: extractCliRequestId(value, response),
  };
}

export function cliErrorMessage(cause: unknown): string {
  if (cause instanceof Error) {
    const text = cause.message.trim();
    if (/^[A-Z0-9_]{1,60}$/.test(text)) {
      return CLI_ERROR_MESSAGES[text] ?? CLI_ERROR_MESSAGES.REQUEST_FAILED;
    }
    if (text && text !== 'load') return text;
  }
  return CLI_ERROR_MESSAGES.REQUEST_FAILED;
}
