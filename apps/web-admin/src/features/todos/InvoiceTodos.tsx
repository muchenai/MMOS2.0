import { financialResponse } from "../../shared/finance/fieldAccess";
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect } from "react";
import { Button, Space, Tag, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { clickableRow } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { formatAmount } from "../../shared/presentation/formatAmount";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { financePageFromParams, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import "./invoiceTodos.css";

const Table = financeTable("invoice");
type Row = Schema["ProjectWorkItemOut"];
type InvoiceTodoState = { search: string; page: number };
const INVOICE_OWNED_PARAMS = ["invoice_todo_search", "invoice_todo_page"] as const;
const DEFAULT_INVOICE_STATE: InvoiceTodoState = { search: "", page: 1 };

function normalizeInvoiceState(raw: unknown, fallback: InvoiceTodoState): InvoiceTodoState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const search = typeof candidate.search === "string" ? candidate.search : fallback.search;
  const page = typeof candidate.page === "number" && Number.isSafeInteger(candidate.page) && candidate.page > 0
    ? candidate.page
    : fallback.page;
  return { search, page };
}

function memberProjectKey(member: NonNullable<Row["members"]>[number], index: number): string {
  if (member.project_id != null) return `project:${member.project_id}`;
  if (member.project_code && !member.project_code.includes("*")) return `code:${member.project_code}`;
  if (member.billing_request_id != null) return `request:${member.billing_request_id}`;
  if (member.batch_id != null) return `batch:${member.batch_id}`;
  return `idx:${index}`;
}

export function InvoiceTodos({ navigate, canProcess = false, canSearch = false, permissionsLoading = false }: {
  navigate: (path: string) => void;
  canProcess?: boolean;
  canSearch?: boolean;
  permissionsLoading?: boolean;
}) {
  const [invoiceState, setInvoiceState, resetInvoiceState] = useUrlSyncedPersistedState<InvoiceTodoState>({
    slotKey: "todos.invoice",
    defaultValue: DEFAULT_INVOICE_STATE,
    ownedParams: INVOICE_OWNED_PARAMS,
    mirrorUrl: !permissionsLoading,
    readFromUrl: (params) => ({
      search: canSearch ? (params.get("invoice_todo_search") ?? "") : "",
      page: financePageFromParams(params, "invoice_todo_page"),
    }),
    writeToUrl: (value, params) => {
      if (canSearch && value.search) params.set("invoice_todo_search", value.search);
      if (value.page > 1) params.set("invoice_todo_page", String(value.page));
    },
    normalize: normalizeInvoiceState,
  });
  const { search: term, page } = invoiceState;
  const search = canSearch ? term : undefined;
  useEffect(() => {
    if (!permissionsLoading && !canSearch && new URLSearchParams(window.location.search).has("invoice_todo_search")) {
      updateFinanceQuery({ invoice_todo_search: undefined });
    }
  }, [canSearch, permissionsLoading]);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (permissionsLoading) return;
    return financialResponse(startupApi.work((page - 1) * 20, signal, false, { category: "INVOICE_PENDING", search }), "invoice");
  }, [page, search, permissionsLoading]), { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => {
    setInvoiceState(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setInvoiceState]);
  useClampPage(state.data?.count, page, 20, clampPage, !permissionsLoading && state.data !== undefined);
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
    <div className="invoice-todo-toolbar"><Typography.Title level={4}>待开票{state.data && <Typography.Text type="secondary">（共 {state.data.count} 项）</Typography.Text>}</Typography.Title>
      <Space wrap>
        {canSearch ? <>
          <ControlledSearchInput value={term} aria-label="搜索待开票" placeholder="搜索客户、项目、验收编号" onSearch={next => setInvoiceState({ search: next, page: 1 })} />
          {term !== "" && <Button onClick={resetInvoiceState}>清除条件</Button>}
        </> : <Typography.Text type="secondary">当前可浏览列表；按关键词搜索需完整查看项目编号、项目名称、客户和验收编号。</Typography.Text>}
        <Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button>
      </Space>
    </div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Row>
      aria-label="待开票申请" rowKey="id" dataSource={state.data.items}
      onRow={row => clickableRow(() => open(row))} scroll={{ x: 800 }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: value => setInvoiceState(prev => ({ ...prev, page: value })) }}
      locale={{ emptyText: "暂无待开票申请" }} columns={[
        { title: "客户", render: (_, row) => row.members?.[0]?.customer_name || "待补充" },
        { title: "关联项目", render: (_, row) => {
          const projects = [...new Map((row.members ?? []).map((member, index) => [memberProjectKey(member, index), member.project_name])).values()].filter((name): name is string => Boolean(name));
          return <span className="invoice-todo-projects">{projects.length ? projects.join("、") : row.project_name}</span>;
        } },
        { title: "事项类型", render: (_, row) => {
          const members = row.members ?? [];
          const count = new Set(members.map((member, index) => memberProjectKey(member, index))).size;
          return <Tag>{count > 1 ? "跨项目合票" : members.length > 1 ? "同项目合票" : "单条验收"}</Tag>;
        } },
        { title: "待开票金额（元）", dataIndex: "current_target_total_amount", align: "right", render: value => <span className="invoice-todo-amount">{formatAmount(value, "待补充")}</span> },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "操作", width: 105, render: (_, row) => <Button type="link" onClick={event => { event.stopPropagation(); open(row); }}>{canProcess ? "去处理" : "查看详情"}</Button> },
      ]}
    />}
  </section>;
}
