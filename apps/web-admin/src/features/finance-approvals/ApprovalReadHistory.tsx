import { Descriptions, Table } from "antd";
import type { FinanceApprovalDetail } from "./api";
import { ApprovalDetailSections } from "./ApprovalDetailSections";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { sourceDiagnostic } from "./presentation";

const jobStateLabels: Record<string, string> = { PENDING: "等待处理", PROCESSING: "读取中", SUCCEEDED: "读取成功", FAILED: "读取失败", STALE: "已被较新读取替代" };

/** Feishu coordinates of an attachment; diagnostic only, never a download link. */
export type AttachmentReference = { key: string; name: string; fieldId?: string | null; reference?: string | null };

export function ApprovalReadHistory({ row, sticky, attachments = [] }: { row: FinanceApprovalDetail; sticky?: boolean; attachments?: AttachmentReference[] }) {
  return <>
        <ApprovalDetailSections row={row} technical />
        <Descriptions items={[{ key: "source", label: "飞书审批实例编码", children: row.source_instance_code }, { key: "definition", label: "飞书审批定义编码", children: row.source_approval_code }]} />
        {attachments.length > 0 && <section aria-label="附件引用">
          <Table size="small" rowKey="key" dataSource={attachments} pagination={false} scroll={{ x: 600 }} title={() => "附件引用"} columns={[
            { title: "附件名称", dataIndex: "name" },
            { title: "飞书控件编码", dataIndex: "fieldId", render: value => value || "未提供" },
            { title: "飞书附件引用", dataIndex: "reference", render: value => <span style={{ overflowWrap: "anywhere" }}>{value || "未提供"}</span> },
          ]} />
        </section>}
        <Table sticky={sticky} rowKey="id" dataSource={row.jobs} pagination={false} scroll={{ x: 900 }} title={() => "读取任务"} locale={{ emptyText: "暂无读取任务记录" }} columns={[
          { title: "任务编号", dataIndex: "id" }, { title: "触发方式", dataIndex: "trigger", render: value => value === "EVENT" ? "飞书审批推送" : "手动重新读取" },
          { title: "同步结果", dataIndex: "state", render: value => jobStateLabels[value] || value }, { title: "尝试次数", dataIndex: "attempt_count" },
          { title: "最近尝试", dataIndex: "last_attempt_at", render: formatDateTime }, { title: "下次尝试", dataIndex: "next_attempt_at", render: formatDateTime }, { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
          { title: "失败原因", dataIndex: "error_code", render: value => value ? sourceDiagnostic(value) : "—" },
        ]} />
  </>;
}
