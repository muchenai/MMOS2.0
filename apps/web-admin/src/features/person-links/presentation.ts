export const profileLabel = { login: '通讯录身份', hr: '人事审批身份' };
export const linkLabels = { UNLINKED: '未关联', LINKED: '已关联', REVIEW_REQUIRED: '需重新核验', CONFIG_UNAVAILABLE: '配置不可用' };
export const accessLabels = { NOT_PROVISIONED: '未开通', ENABLED: '已启用', DISABLED: '已停用', CONFLICT: '账号冲突', RESTRICTED: '无权查看' };
export const batchLabels = { READING: '预检中', READY: '待确认', CONFIRMED: '已确认，等待执行', RUNNING: '执行中', SUCCEEDED: '已完成', PARTIAL: '部分完成', FAILED: '失败', EXPIRED: '已过期' };
export const classificationLabels = { READY: '可关联', UNCHANGED: '已关联不变', BLOCKED: '已阻断' };
export const executionLabels = { PENDING: '待执行', RUNNING: '执行中', APPLIED: '已关联', UNCHANGED: '已关联不变', FAILED: '关联失败' };
export const refreshLabels = { NOT_REQUESTED: '未请求', PENDING: '等待刷新', SUCCEEDED: '已刷新', FAILED: '刷新失败（关联结果不变）' };
const errorLabels: Record<string, string> = { MISSING_EMPLOYEE_NO: '缺少工号，请先核实人员主库', EMPLOYEE_NO_MISMATCH: '工号不一致', NOT_FOUND: '飞书中未找到准确工号', PERSON_INELIGIBLE: '人员不符合关联条件', CONFIG_UNAVAILABLE: '配置不可用', IDENTITY_CONFLICT: '身份冲突，请人工核实', TRANSIENT_ERROR: '暂时读取失败，请重新预检' };
export const linkError = (code: string) => errorLabels[code] ?? code;
