import { Table } from "antd";
import type { Schema } from "../projects/api";
export function CandidateTable({ candidates }: { candidates: Schema["RoutingCandidate"][] }) {
 return <Table rowKey="person_id" size="small" pagination={false} scroll={{ x: 520 }} dataSource={candidates} columns={[
 { title: "姓名", dataIndex: "name" },
 { title: "添加方式", render: (_, row) => row.sources.map(source => `${source.kind === "person" ? "指定人员" : "按部门"}：${source.name}${source.include_descendants ? "（含子部门）" : ""}`).join("、") },
 { title: "审批权限", render: (_, row) => row.eligible ? `${row.can_approve ? "可审批" : ""}${row.can_return ? " 可退回" : ""}`.trim() : `不可审批：${row.exclusion_reason}` },
 ]} locale={{ emptyText: "暂无审批人" }} />;
}
