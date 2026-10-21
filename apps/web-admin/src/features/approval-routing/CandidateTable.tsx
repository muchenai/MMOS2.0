import { Table } from "antd";
import type { Schema } from "../projects/api";
export function CandidateTable({ candidates }: { candidates: Schema["RoutingCandidate"][] }) {
 return <Table rowKey="person_id" size="small" pagination={false} scroll={{ x: 520 }} dataSource={candidates} columns={[
 { title: "候选人员", dataIndex: "name" },
 { title: "冻结来源", render: (_, row) => row.sources.map(source => `${source.kind === "person" ? "指定人员" : "部门"}：${source.name}${source.include_descendants ? "（含子部门）" : ""}`).join("、") },
 { title: "预览时资格", render: (_, row) => row.eligible ? `${row.can_approve ? "可通过" : ""}${row.can_return ? " 可退回" : ""}` : `已排除：${row.exclusion_reason}` },
 ]} locale={{ emptyText: "暂无候选人员" }} />;
}
