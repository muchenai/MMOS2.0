import { Tag } from "antd";
const statuses: Record<string, string> = {
  QUEUED: "待读取",
  RUNNING: "读取中",
  FAILED: "读取失败",
  PARTIAL: "部分成功",
  SUCCEEDED: "读取成功",
  PENDING_REVIEW: "待 HR 审核",
  NOT_REQUIRED: "无需审批",
  APPROVED: "已通过",
  RETURNED: "已驳回",
  REJECTED: "已驳回",
};
export function AttendanceStatus({ value }: { value: string }) {
  return (
    <Tag
      color={
        ["PENDING_REVIEW", "PARTIAL"].includes(value)
          ? "warning"
          : ["FAILED", "RETURNED", "REJECTED"].includes(value)
            ? "error"
            : ["APPROVED", "SUCCEEDED"].includes(value)
              ? "success"
              : "default"
      }
    >
      {statuses[value] || value}
    </Tag>
  );
}
