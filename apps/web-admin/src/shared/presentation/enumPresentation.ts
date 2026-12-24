import type { ValueTone } from "@mmos/ui";

type Entry = { label: string; tone: ValueTone };
const neutral = (label: string): Entry => ({ label, tone: "neutral" });
const processing = (label: string): Entry => ({ label, tone: "processing" });
const attention = (label: string): Entry => ({ label, tone: "attention" });
const success = (label: string): Entry => ({ label, tone: "success" });
const error = (label: string): Entry => ({ label, tone: "error" });

const catalog = {
  projectGroup: { PENDING: attention('等待建群'), RUNNING: processing('正在建群'), SUCCEEDED: success('建群成功'), FAILED: error('建群失败'), UNKNOWN: attention('结果待核实') },
  hrApprovalType: { RESIGNATION: neutral('离职'), PROBATION_CONVERSION: neutral('转正'), POSITION_TRANSFER: neutral('岗位变动'), PERSONAL_INFO_CHANGE: neutral('个人信息变更'), BUSINESS_TRIP: neutral('出差'), SALARY_ADJUSTMENT: neutral('薪资变动'), REMOTE_WORK: neutral('居家办公'), OUTING_REQUEST: neutral('外出'), LEAVE: neutral('请假'), OVERTIME: neutral('加班'), WORK_LOCATION_CHANGE: neutral('工作地点变更'), ASSIGNMENT: neutral('任职维护'), HISTORICAL_ASSIGNMENT: neutral('历史任职补录'), UNKNOWN: attention('历史/未映射类型') },
  feishuApproval: { PENDING: attention('待审批'), APPROVED: success('已通过'), REJECTED: error('已拒绝'), CANCELED: neutral('已取消'), DELETED: neutral('已删除'), REVERTED: attention('已撤销') },
  hrExecution: { OBSERVED: neutral('仅展示'), RECEIVED: neutral('已接收'), PROCESSING: processing('处理中'), PROCESSED: processing('事件处理完成'), PENDING: neutral('待核验'), RUNNING: processing('核验中'), PENDING_APPROVAL: attention('待审批通过'), BEFORE_CUTOFF: neutral('启用前审批'), FAILED: error('处理失败'), IGNORED_STALE: neutral('旧事件已忽略'), CONFLICT: error('冲突'), WAITING: attention('待生效'), APPLIED: success('已生效'), REVIEW_REQUIRED: attention('待人工核实'), CANCELED: neutral('已取消'), COMPENSATION_REQUIRED: error('需补偿处理'), UNCHANGED: neutral('无变更') },
  probation: { UNKNOWN: neutral('未确认'), PROBATION: attention('试用期'), REGULAR: success('已转正') },
  approvalMetadata: { NOT_READ: neutral('待读取'), READ: success('已读取'), FAILED: error('读取失败') },
  security: { L1: processing("L1"), L2: { label: "L2", tone: "purple" }, L3: attention("L3"), L4: error("L4") },
  businessType: {},
  acceptance: {
    DRAFT: neutral("草稿"), SUBMITTED: attention("待审核"), INTERNAL_APPROVED: attention("待客户确认"),
    NEEDS_CHANGES: error("待修改"), WITHDRAWN: neutral("已撤回"), PROCESSING: processing("财务交接中"),
    ACCEPTED: success("已通过"), VOIDED: error("已作废"),
  },
  requirement: {
    ACTIVE: neutral("草稿"), DRAFT: neutral("草稿"), INCOMPLETE: attention("待补充"),
    AVAILABLE: processing("可承接"), CLAIMING: attention("承接中"), CLAIMED: neutral("已承接"), OFFLINE: neutral("已下架"),
  },
  project: {
    WAITING_TRIAL: attention("待试标"), TRIAL: processing("试标中"),
    TRIAL_FAILURE_REVIEW: attention("外因待确认"),
    TRIAL_SUCCEEDED: success("试标成功"), TRIAL_FAILED: error("试标失败"),
    RETROSPECTIVE: attention("复盘中"), ENDED: neutral("试标失败已结束"),
    QUOTING: processing("报价中"), ESTABLISHED: success("已立项"),
    WAITING_QUOTE: attention("待报价"),
    WAITING_START: { label: "待启动", tone: "cyan" }, STAGE_DELIVERED: attention("阶段交付"), FINAL_DELIVERED: success("最终交付"),
    OPERATING: processing("进行中"), PAUSED: attention("已暂停"), DELIVERY_COMPLETED: success("业务交付完成"), ACCEPTING: attention("最终验收中"),
    SETTLING: processing("结算中"), CLOSED: success("项目结束"),
    VOIDED: error("已作废"), CANCELLED: neutral("已取消"),
  },
  projectType: {
    ORDINARY: neutral("主项目"),
    SUBPROJECT: { label: "子项目", tone: "purple" },
  },
  trial: {
    PENDING_PMO_CONFIRM: attention("外因待确认"),
    IN_PROGRESS: processing("试标中"), RETROSPECTIVE: attention("复盘中"),
    SUCCEEDED: success("试标成功"), FAILED: error("试标失败"),
  },
  trialResult: { SUCCESS: success("成功"), FAILURE: error("失败") },
  application: {
    EDITING: neutral("草稿"), RETURNED: error("已退回"),
    SUBMITTED: attention("待审核"), APPROVED: success("申请通过"),
    WITHDRAWN: neutral("已撤回"),
  },
  initiationMethod: { DIRECT: neutral("直接立项"), REVIEW: neutral("审核立项") },
  todo: {
    PENDING: attention("待处理"),
    APPROVED: success("已通过"),
    APPROVE: success("已通过"),
    REJECTED: error("已驳回"),
    REJECT: error("已驳回"),
    RETURNED: error("已退回"),
    RETURN: error("已退回"),
    WITHDRAWN: neutral("已撤回"),
    WITHDRAW: neutral("已撤回"),
    CANCELLED: neutral("已取消"),
    CANCELED: neutral("已取消"),
    COMPLETED: success("已完成"),
    DONE: success("已处理"),
    CLOSED: neutral("已关闭"),
  },
  quotation: {
    WAITING_QUOTE: attention("待报价"), DRAFT: neutral("草稿"),
    SUBMITTED: attention("待审核"), RETURNED: error("已退回"),
    SUCCEEDED: success("报价成功"), LEGACY: neutral("历史流程"),
  },
  person: {
    ACTIVE: success("启用"), INACTIVE: neutral("停用"),
    PROBATION: attention("试用期"), TRIAL: attention("试用期"),
    RESIGNED: neutral("已离职"),
  },
  account: { ACTIVE: success("启用"), INACTIVE: neutral("停用") },
  customer: { ACTIVE: success("启用"), INACTIVE: neutral("停用") },
  organization: { ACTIVE: success("启用"), INACTIVE: neutral("停用") },
  employment: {
    PENDING_ONBOARDING: neutral("待入职"),
    EMPLOYED: success("在职"), LEAVING: attention("离职中"),
    LEFT: neutral("已离职"),
  },
  directoryBatch: {
    PENDING: neutral("待读取"), READING: processing('读取中'), RUNNING: processing("导入中"),
    PREVIEW: attention("待确认"), CONFIRMED: attention("已确认待执行"),
    SUCCEEDED: success('全部成功'), PARTIAL_FAILED: error('部分失败'),
    FAILED: error("失败"), CANCELLED: neutral('已取消'),
  },
  directoryMode: { INITIAL: neutral("首次导入"), DIFF: neutral("差异快照") },
  directoryClassification: {
    MAPPED: success("已映射"), MATCH: success("一致"), NEW: processing("新增"),
    UNASSIGNED: attention("未任职"), DIFF: attention("有差异"),
    INACTIVE: neutral("已停用"), MISSING: attention("资料缺失"),
    CONFLICT: error("冲突"),
    CHANGED: attention('有差异'), UNCHANGED: success('一致'), NOT_VISIBLE: neutral('本次不可见'),
  },
  directoryDecision: {
    APPLY: processing('接受变更'),
    KEEP: neutral("保留"), REVIEW: attention("待人工确认"),
    CREATE: processing("创建部门"), USE: processing("映射已有部门"),
    IMPORT: processing("导入"), SKIP: neutral("跳过"),
  },
  permissionConfig: { ACTIVE: processing("启用配置"), INACTIVE: neutral("停用配置") },
  permissionPerson: {
    ready: success("主任职有效"), assignment_invalid: attention("主任职数据待修正"),
    inactive: neutral("人员已停用"),
  },
  permissionEffect: { allow: neutral("人员额外授予"), deny: error("人员明确禁止") },
  permissionScope: {
    none: error("无（拒绝）"), self: neutral("本人 / 本人负责"),
    all: neutral("全部"), all_except_self: attention("全部扣除本人 / 本人负责"),
    restricted: attention("限定部门 / 人员范围"),
  },
  auditOutcome: {
    ok: success("成功"),
    approved: success("已批准"),
    denied: error("已拒绝"),
  },
} as const satisfies Record<string, Record<string, Entry>>;

export type EnumDomain = keyof typeof catalog;
export type EnumPresentation = Entry & { rawValue?: string };

const AUDIT_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const AUDIT_COMMAND_ID_RE = /^[a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)+$/i;

export function enumPresentation(domain: EnumDomain, value: string | null | undefined): EnumPresentation {
  if (value == null || value === "") return neutral("—");
  const known = (catalog[domain] as Record<string, Entry>)[value];
  if (known) return known;
  if (domain === "security") return { ...neutral(value), rawValue: "历史密级，请编辑时重新选择 L1–L4；密级不控制访问权限" };
  if (domain === "businessType") return neutral(value);
  if (domain === "auditOutcome") {
    if (AUDIT_UUID_RE.test(value) || AUDIT_COMMAND_ID_RE.test(value)) {
      return { ...success("成功"), rawValue: value };
    }
    return { ...error("未完成"), rawValue: value };
  }
  const unknownLabel = domain === "initiationMethod" || domain === "directoryMode" || domain === "projectType"
    ? "未知类型"
    : domain === "trialResult" || domain === "directoryDecision"
      ? "未知结果"
      : "未知状态";
  return { ...neutral(unknownLabel), rawValue: value };
}

export function enumLabel(domain: EnumDomain, value: string | null | undefined): string {
  return enumPresentation(domain, value).label;
}

/** 筛选下拉与列表/详情共用同一份文案，页面不再各自维护标签表。 */
export function enumOptions(domain: EnumDomain): { value: string; label: string }[] {
  return Object.entries(catalog[domain] as Record<string, Entry>).map(([value, entry]) => ({ value, label: entry.label }));
}
