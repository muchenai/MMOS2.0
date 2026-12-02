export const statuses: Record<string, string> = { PENDING_REVIEW: "待审批", REJECTED: "已驳回", PENDING_ASSIGNMENT: "待分配", ACTIVE: "招聘中", ENDED: "已结束" };
export const statusColors: Record<string, string> = {
  PENDING_REVIEW: "blue",
  REJECTED: "red",
  PENDING_ASSIGNMENT: "orange",
  ACTIVE: "green",
  ENDED: "purple",
};
export const deliveries: Record<string, string> = { WAITING: "待触发", PENDING: "待回写", RUNNING: "回写中", SUCCEEDED: "已回写", FAILED: "回写失败", UNKNOWN: "同步结果未确认", STOPPED: "已停止回写" };
export const actions: Record<string, string> = { SUBMITTED: "提交", RESUBMITTED: "修改重提", APPROVED: "审批通过", REVIEWED: "审批", RETRY: "重试回写", REJECTED: "驳回", ASSIGNED: "分配HR", REASSIGNED: "更换HR", ENDED: "结束", IMPORTED: "历史导入" };

