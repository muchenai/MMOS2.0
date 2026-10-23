import { useCallback, useState } from "react";
import { Button, Input, Pagination, Space, Table } from "antd";
import { groupApi, type AcceptanceGroup } from "./groupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { AcceptanceGroupDetail } from "./AcceptanceGroupDetail";
import { formatDateTime } from "../../shared/presentation/dateTime";

export function FinanceGroups({ projectId, onDenied, onChanged }: { projectId?: number; onDenied?: (error: Error) => void; onChanged?: () => void }) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => groupApi.financeGroups({ project_id: projectId, search, offset: (page - 1) * 20, limit: 20 }, signal), [page, projectId, search]), { refreshOnPermissionsChanged: true });
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (selected) return <Space orientation="vertical" style={{ width: "100%" }}><Button onClick={() => { setSelected(undefined); state.reload(); }}>返回合并开票事项</Button><AcceptanceGroupDetail key={selected} groupId={selected} finance onDenied={deny} onChanged={onChanged} /></Space>;
  return <Space orientation="vertical" style={{ width: "100%" }}><Input.Search aria-label="搜索合并开票事项" placeholder="搜索客户、项目、验收编号" onSearch={value => { setSearch(value.trim()); setPage(1); }} />
    <Table<AcceptanceGroup> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 900 }} columns={[
      { title: "合并组", dataIndex: "id" }, { title: "客户", dataIndex: "customer_name" }, { title: "验收分项", render: (_, row) => `${row.members.length} 条` },
      { title: "原审批合计（CNY）", dataIndex: "total_amount" }, { title: "当前开票合计（CNY）", dataIndex: "current_target_amount" },
      { title: "审批时间", dataIndex: "approved_at", render: formatDateTime }, { title: "事项状态", render: (_, row) => row.finance_status === "COMPLETED" ? "已处理" : row.finance_status === "ADJUSTMENT_PENDING" ? "差额待处理" : "待处理" },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => setSelected(row.id)}>查看合并开票事项</Button> },
    ]} /><Pagination current={page} pageSize={20} total={state.data.count} onChange={setPage} showSizeChanger={false} /></Space>;
}
