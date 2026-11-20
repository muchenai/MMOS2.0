import { Descriptions, Table } from "antd";
import type { FinanceApprovalDetail } from "./api";
import { ApprovalDetailSections } from "./ApprovalDetailSections";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { sourceDiagnostic } from "./presentation";

const jobStateLabels: Record<string, string> = { PENDING: "等待处理", PROCESSING: "读取中", SUCCEEDED: "读取成功", FAILED: "读取失败", STALE: "已被较新读取替代" };

export function ApprovalReadHistory({ row, sticky }: { row: FinanceApprovalDetail; sticky?: boolean }) {
  return <>
        <ApprovalDetailSections row={row} technical />
        <Descriptions items={[{ key: "source", label: "来源实例标识", children: row.source_instance_code }, { key: "definition", label: "来源流程编号", children: row.source_approval_code }]} />
        <Table sticky={sticky} rowKey="id" dataSource={row.jobs} pagination={false} scroll={{ x: 900 }} locale={{ emptyText: "暂无读取任务记录" }} columns={[
          { title: "任务编号", dataIndex: "id" }, { title: "来源", dataIndex: "trigger", render: value => value === "EVENT" ? "审批事件" : "财务重试" },
          { title: "读取结果", dataIndex: "state", render: value => jobStateLabels[value] || value }, { title: "尝试次数", dataIndex: "attempt_count" },
          { title: "最近尝试", dataIndex: "last_attempt_at", render: formatDateTime }, { title: "下次尝试", dataIndex: "next_attempt_at", render: formatDateTime }, { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
          { title: "原因", dataIndex: "error_code", render: value => value ? sourceDiagnostic(value) : "—" },
        ]} />
  </>;
}
