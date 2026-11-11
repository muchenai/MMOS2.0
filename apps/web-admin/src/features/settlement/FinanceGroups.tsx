const Table = financeTable("invoice");
import { financeTable } from "../../shared/finance/FinanceTable";
import { canReadField } from "../../shared/finance/fieldAccess";
import { useCallback, useState } from "react";
import { Button, Input, Pagination, Space, } from "antd";
import { clickableRow } from "@mmos/ui";
import { groupApi, type AcceptanceGroup } from "./groupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";

export function FinanceGroups({ projectId, navigate }: { projectId?: number; onDenied?: (error: Error) => void; onChanged?: () => void; navigate?: (path: string) => void }) {
  const [page, setPage] = useState(() => financePage("group_page"));
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("group_search") ?? "");
  const state = useResource(useCallback((signal: AbortSignal) => (projectId ? groupApi.projectFinanceGroups(projectId, { search, offset: (page - 1) * 20, limit: 20 }, signal) : groupApi.financeGroups({ search, offset: (page - 1) * 20, limit: 20 }, signal)), [page, projectId, search]), { refreshOnPermissionsChanged: true });
  const openGroup = (id: number) => {
    const source = new URL(projectId ? `/projects/${projectId}/finance` : "/invoices", window.location.origin);
    source.search = window.location.search;
    if (projectId) source.searchParams.set("finance_tab", "requests");
    source.searchParams.delete("billing_request_id");
    source.searchParams.delete("return_to");
    source.searchParams.set("invoice_tab", "requests");
    source.searchParams.set("billing_mode", "groups");
    const path = withFinanceReturnTo(projectId ? `/projects/${projectId}/finance/groups/${id}` : `/finance-groups/${id}`, source.pathname + source.search);
    if (navigate) navigate(path); else window.location.assign(path);
  };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Space orientation="vertical" style={{ width: "100%" }}><Input.Search aria-label="搜索合并开票事项" placeholder="搜索客户、项目、验收编号" defaultValue={search} onSearch={value => { const next = value.trim(); setSearch(next); setPage(1); updateFinanceQuery({ group_search: next, group_page: undefined }); }} />
    <Table<AcceptanceGroup> onRow={row => clickableRow(() => openGroup(row.id))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 900 }} columns={[
      { title: "合并组", dataIndex: "id" }, { title: "客户", dataIndex: "customer_name" }, { title: "验收分项", render: (_, row) => `${row.members.length} 条` },
      { title: "原审批合计（CNY）", dataIndex: "total_amount" }, { title: "当前开票合计（CNY）", dataIndex: "current_target_amount" },
      { title: "审批时间", dataIndex: "approved_at", render: formatDateTime }, { title: "事项状态", render: (_, row) => !projectId && !canReadField(row.field_access, "finance_status") ? "无权限" : row.finance_status === "COMPLETED" ? "已处理" : row.finance_status === "ADJUSTMENT_PENDING" ? "差额待处理" : "待处理" },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => openGroup(row.id)}>查看合并开票事项</Button> },
    ]} /><Pagination current={page} pageSize={20} total={state.data.count} onChange={value => { setPage(value); updateFinanceQuery({ group_page: value === 1 ? undefined : value }); }} showSizeChanger={false} /></Space>;
}
