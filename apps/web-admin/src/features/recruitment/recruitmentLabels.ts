import type { RecruitmentRequest } from "./api";

export const statuses: Record<string, string> = { PENDING_REVIEW: "待审批", REJECTED: "已驳回", PENDING_ASSIGNMENT: "待分配", ACTIVE: "进行中", ENDED: "已结束" };
export const statusColors: Record<string, string> = {
  PENDING_REVIEW: "blue",
  REJECTED: "red",
  PENDING_ASSIGNMENT: "orange",
  ACTIVE: "green",
  ENDED: "purple",
};
export const filterDeliveryStatuses: Record<string, string> = {
  PENDING: "待同步",
  RUNNING: "同步中",
  SUCCEEDED: "已同步",
  FAILED: "同步失败",
  UNKNOWN: "同步状态待核",
  STOPPED: "已停止同步",
};
export const deliveries: Record<string, string> = {
  ...filterDeliveryStatuses,
  WAITING: "待同步",
};

export function representativeDeliveryStatus(list?: RecruitmentRequest["deliveries"]): string {
  if (!list?.length) return "待同步";
  if (list.some(d => d.status === "FAILED")) return deliveries.FAILED;
  if (list.some(d => d.status === "UNKNOWN")) return deliveries.UNKNOWN;
  if (list.some(d => d.status === "RUNNING")) return deliveries.RUNNING;
  if (list.some(d => d.status === "PENDING")) return deliveries.PENDING;
  const last = list.at(-1)!;
  return deliveries[last.status] ?? "同步状态待核";
}
export const deliveryOperations: Record<string, string> = {
  CREATE: "首次建档",
  APPROVE: "审批通过",
  REJECT_FIELD: "驳回状态更新",
  REJECT_COMMENT: "飞书驳回批注",
  RESUBMIT: "修改重提更新",
  ASSIGN: "分配HR",
  REASSIGN: "改派HR",
  UPDATE_HR: "更新HR",
};
export const actions: Record<string, string> = {
  SUBMITTED: "提交",
  RESUBMITTED: "修改重提",
  APPROVED: "审批通过",
  REVIEWED: "审批",
  RETRY: "重新同步到飞书",
  REJECTED: "驳回",
  ASSIGNED: "分配HR",
  REASSIGNED: "改派HR",
  ENDED: "结束",
  IMPORTED: "历史导入",
};

export const endReasons: Record<string, string> = {
  DEADLINE: "已到截止日期",
  PROJECT_CLOSED: "项目手动结束",
  TRIAL_FAILED: "试标未通过",
  PROJECT_TERMINATED: "项目已结束",
  CANCELLED: "已取消",
  FINAL_ACCEPTANCE_INVOICED: "最终验收通过且开票完成",
  LEGACY_SOURCE_COMPLETED: "原记录已完成",
  LEGACY_REVIEWED_ENDED: "历史迁移已确认结束",
};

