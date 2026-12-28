export const profileLabel = { login: '通讯录身份', hr: '人事审批身份' };
export const linkLabels = { UNLINKED: '未关联', LINKED: '已关联', REVIEW_REQUIRED: '需重新核验', CONFIG_UNAVAILABLE: '配置不可用' };
export const accessLabels = { NOT_PROVISIONED: '未开通', ENABLED: '已启用', DISABLED: '已停用', CONFLICT: '账号冲突', RESTRICTED: '无权查看' };
export const batchLabels = { READING: '预检中', READY: '待确认', CONFIRMED: '已确认，等待执行', RUNNING: '执行中', SUCCEEDED: '已完成', PARTIAL: '部分完成', FAILED: '失败', EXPIRED: '已过期' };
export const classificationLabels = { READY: '可关联', UNCHANGED: '核验无变更', BLOCKED: '已阻断' };
export const executionLabels = { PENDING: '待执行', RUNNING: '执行中', APPLIED: '已关联', UNCHANGED: '已确认核验（无变更）', FAILED: '关联失败' };
export const refreshLabels = { NOT_REQUESTED: '未请求', PENDING: '等待刷新', SUCCEEDED: '已刷新', FAILED: '刷新失败（关联结果不变）' };
export const historyActionLabels: Record<string, string> = {
  'person_identity_link.previewed': '生成身份关联预检',
  'person_identity_link.confirmed': '确认身份关联',
  'person_identity_link.applied': '执行身份关联',
  'person_identity_link.failed': '身份关联失败',
};
export const historyResultLabels: Record<string, string> = {
  READY: '可关联',
  UNCHANGED: '核验无变更',
  BLOCKED: '已阻断',
  CONFIRMED: '已确认，等待执行',
  APPLIED: '已关联',
  FAILED: '关联失败',
};
export const linkHistoryAction = (action: string) =>
  historyActionLabels[action] ?? (/[\u4e00-\u9fff]/.test(action) ? action : '身份关联操作');
export const linkHistoryResult = (result: string, errorCode?: string) =>
  errorCode
    ? linkError(errorCode)
    : (historyResultLabels[result] ?? (/[\u4e00-\u9fff]/.test(result) ? result : '已完成'));
const errorLabels: Record<string, string> = {
  MISSING_EMPLOYEE_NO: '缺少工号，请先核实人员主库',
  EMPLOYEE_NO_MISMATCH: '工号不一致，请人工核实两侧人员资料',
  NAME_MISMATCH: '历史核验记录：姓名不一致，当前已按工号核验，请重新预检',
  APP_NOT_VISIBLE: '当前应用未找到该人员或不可见，请核实应用通讯录范围',
  NOT_FOUND: '当前应用未找到该人员或不可见，请核实应用通讯录范围',
  DUPLICATE_EMPLOYEE_NO: '当前应用中工号重复，请先核实候选人员',
  PERSON_INELIGIBLE: '人员不符合关联条件，请核实人员资料',
  PERSON_TYPE_UNSUPPORTED: '当前人员类型不支持关联，请核实人员主库',
  CONFIG_UNAVAILABLE: '应用配置或公司归属不可用，请管理员核实配置',
  CONFIG_CHANGED: '应用配置已变化，请重新预检',
  TENANT_MISMATCH: '应用租户不一致，请管理员核实租户配置',
  IDENTITY_CONFLICT: '身份冲突，请人工核实；不能覆盖既有绑定',
  IDENTITY_OCCUPIED: '身份已被占用，请管理员人工核实；不能抢占绑定',
  IDENTITY_INCOMPLETE: '应用返回的身份资料不完整，请核实后重新预检',
  IDENTITY_ANCHOR_INVALID: '既有登录身份与人员资料不一致或失效，请管理员核实绑定',
  IDENTITY_CHANGED: '飞书身份已变化，请重新预检',
  PERMISSION_CHANGED: '操作权限已变化，请管理员核实权限后重新预检',
  PREVIEW_EXPIRED: '预检已过期，请重新预检',
  STALE_PREVIEW: '人员或身份依据已变化，请重新预检',
  READING: '正在读取，请等待预检完成',
  READ_FAILED: '应用读取失败，请核实应用可用性后重新预检',
  TRANSIENT_ERROR: '暂时读取失败，请重新预检',
  READ_RETRIES_EXHAUSTED: '自动读取重试已用尽，请核实应用后重新预检',
  ENQUEUE_FAILED: '后台任务投递失败，请管理员检查队列后重新预检',
  WORKER_BUDGET_EXHAUSTED: '本次读取时限已到，后台将续跑，请等待结果',
  EXECUTION_BUDGET_EXHAUSTED: '后台续跑次数已用尽，请重新预检',
};
export const linkError = (code: string) => errorLabels[code] ?? '核验未完成，请重新预检；若仍失败请联系管理员';
