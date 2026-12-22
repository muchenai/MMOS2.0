import { useCallback, useState } from "react";
import { Table } from "antd";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { statuses as recruitmentStatuses } from "../recruitment/recruitmentLabels";
import { enumLabel } from "../../shared/presentation/enumPresentation";

type Section = "acceptance" | "recruitment" | "output";
const labels: Record<Section, string> = { acceptance: "验收进度", recruitment: "招聘进度", output: "产出进度" };
const outputStatuses: Record<string, string> = { COLLECTED: "已归集", NEEDS_REVIEW: "待核对" };
// 验收状态与验收列表、详情共用统一枚举文案。
const statusLabel = (section: Section, status: string) => section === "acceptance"
  ? enumLabel("acceptance", status)
  : (section === "recruitment" ? recruitmentStatuses : outputStatuses)[status] ?? status;
type Row = Schema["MemberProgressPage"]["items"][number];

export function ProjectMemberProgress({ projectId, section }: { projectId: number; section: Section }) {
  return <ProgressTable key={`${projectId}-${section}`} projectId={projectId} section={section} />;
}

function ProgressTable({ projectId, section }: { projectId: number; section: Section }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) =>
    api.memberProgress(projectId, section, (page - 1) * 20, signal), [projectId, section, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <section aria-label={labels[section]}><Table<Row> rowKey="id" dataSource={state.data.items}
    pagination={{ current: page, total: state.data.count, pageSize: 20, showSizeChanger: false, onChange: setPage }}
    locale={{ emptyText: "暂无记录" }} columns={[
      { title: section === "output" ? "日期" : "编号", dataIndex: "label" },
      { title: "状态", dataIndex: "status", render: (status: string) => statusLabel(section, status) },
      ...(section === "output" ? [
        { title: "产出量", render: (_: unknown, row: Row) => "output_quantity" in row ? row.output_quantity ?? "—" : "—" },
        { title: "有效产出", render: (_: unknown, row: Row) => "effective_quantity" in row ? row.effective_quantity ?? "—" : "—" },
      ] : []),
      { title: "更新时间", dataIndex: "updated_at", render: (value: string) => new Date(value).toLocaleString("zh-CN", { hour12: false }) },
    ]}
  /></section>;
}
