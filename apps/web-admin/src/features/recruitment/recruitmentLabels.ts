export const statuses: Record<string, string> = { PENDING_REVIEW: "待审批", REJECTED: "已驳回", PENDING_ASSIGNMENT: "待分配", ACTIVE: "招聘中", ENDED: "已结束" };
export const statusColors: Record<string, string> = {
  PENDING_REVIEW: "blue",
  REJECTED: "red",
  PENDING_ASSIGNMENT: "orange",
  ACTIVE: "green",
  ENDED: "purple",
};
export const deliveries: Record<string, string> = { WAITING: "未同步", PENDING: "待同步", RUNNING: "同步中", SUCCEEDED: "已同步飞书", FAILED: "同步失败", UNKNOWN: "结果待确认", STOPPED: "已停止同步" };
export const actions: Record<string, string> = { SUBMITTED: "提交", RESUBMITTED: "修改重提", APPROVED: "审批通过", REVIEWED: "审批", RETRY: "重新同步飞书", REJECTED: "驳回", ASSIGNED: "分配HR", REASSIGNED: "更换HR", ENDED: "结束", IMPORTED: "历史导入" };

