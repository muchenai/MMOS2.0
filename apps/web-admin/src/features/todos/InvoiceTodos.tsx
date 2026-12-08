import { financialResponse } from "../../shared/finance/fieldAccess";
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect, useState } from "react";
import { Button, Input, Tag, Typography } from "antd";
import { clickableRow } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import "./invoiceTodos.css";

const Table = financeTable("invoice");
type Row = Schema["ProjectWorkItemOut"];
export function InvoiceTodos({ navigate, canProcess = false, canSearch = false, permissionsLoading = false }: {
  navigate: (path: string) => void;
  canProcess?: boolean;
  canSearch?: boolean;
  permissionsLoading?: boolean;
}) {
  const [page, setPage] = useState(() => financePage("invoice_todo_page"));
  const [term, setSearch] = useState(() => canSearch ? new URLSearchParams(window.location.search).get("invoice_todo_search") ?? "" : "");
  const [draft, setDraft] = useState(term);
  const search = canSearch ? term : undefined;
  useEffect(() => {
    if (!canSearch && new URLSearchParams(window.location.search).has("invoice_todo_search")) updateFinanceQuery({ invoice_todo_search: undefined });
  }, [canSearch]);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (permissionsLoading) return;
    return financialResponse(startupApi.work((page - 1) * 20, signal, false, { category: "INVOICE_PENDING", search }), "invoice");
  }, [page, search, permissionsLoading]), { refreshOnPermissionsChanged: true });
  if (permissionsLoading) return <ResourceState error={state.error} reload={state.reload} />;
  const open = (row: Row) => {
    const source = new URL("/todos", window.location.origin);
    source.searchParams.set("todo_category", "INVOICE");
    if (page > 1) source.searchParams.set("invoice_todo_page", String(page));
    if (search) source.searchParams.set("invoice_todo_search", search);
    const requestId = /^\/invoices\?billing_request_id=(\d+)$/.exec(row.target_url ?? "")?.[1];
    navigate(withFinanceReturnTo(requestId ? `/invoices/requests/${requestId}` : row.target_url ?? "/invoices", source.pathname + source.search));
  };
  return <section className="invoice-todos" aria-label="待开票">
    <div className="invoice-todo-toolbar"><Typography.Title level={4}>待开票{state.data && <Typography.Text type="secondary">（{state.data.count} 项）</Typography.Text>}</Typography.Title>
      {canSearch ? <Input.Search value={draft} onChange={event => setDraft(event.target.value)} aria-label="搜索待开票" placeholder="搜索客户、项目、验收编号" allowClear onSearch={value => { const next = value.trim(); setDraft(next); setSearch(next); setPage(1); updateFinanceQuery({ invoice_todo_search: next || undefined, invoice_todo_page: undefined }); }} /> : <Typography.Text type="secondary">当前可浏览列表；按关键词搜索需完整查看项目编号、项目名称、客户和验收编号。</Typography.Text>}
    </div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Row>
      aria-label="待开票申请" rowKey="id" dataSource={state.data.items}
      onRow={row => clickableRow(() => open(row))} scroll={{ x: 800 }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: value => { setPage(value); updateFinanceQuery({ invoice_todo_page: value === 1 ? undefined : value }); } }}
      locale={{ emptyText: "暂无待开票申请" }} columns={[
        { title: "客户", render: (_, row) => row.members?.[0]?.customer_name || "待补充" },
        { title: "关联项目", render: (_, row) => {
          const projects = [...new Map((row.members ?? []).map(member => [member.project_code, member.project_name])).values()];
          return <span className="invoice-todo-projects">{projects.length ? projects.join("、") : row.project_name}</span>;
        } },
        { title: "事项类型", render: (_, row) => {
          const members = row.members ?? [];
          const count = new Set(members.map(member => member.project_code)).size;
          return <Tag>{count > 1 ? "跨项目合票" : members.length > 1 ? "同项目合票" : "单条验收"}</Tag>;
        } },
        { title: "待开票金额（元）", dataIndex: "current_target_total_amount", align: "right", render: value => <span className="invoice-todo-amount">{value ?? "待补充"}</span> },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "操作", width: 105, render: (_, row) => <Button type="link" onClick={() => open(row)}>{canProcess ? "去处理" : "查看详情"}</Button> },
      ]}
    />}
  </section>;
}
