import { useCallback, useEffect, type RefObject } from "react";
import { Button, Pagination, Select, Space, Table, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { ledgerSlot } from "./ledgerSlot";
import { erpApi } from "../../shared/api/client";
import { canReadField, canSearchInvoiceFields, financialResponse, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { financePageFromParams, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { formatAmount } from "../../shared/presentation/formatAmount";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError, result, type Schema } from "../projects/api";
import { companyLabel } from "../projects/customerContactDefinitions";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";

type Matter = Schema["InvoiceMatterOut"];
type Status = NonNullable<Matter["status"]>;
const labels: Record<Status, string> = { PENDING: "待开票", PROCESSING: "处理中", COMPLETED: "已完成", NEEDS_INFO: "需补充资料", CANCELLED: "已取消" };
const sourceLabels = { APPLICATION: "开票申请", REQUEST: "历史开票申请", GROUP: "历史合并开票申请" };
const text = (value: unknown) => value == null ? "无权查看" : String(value || "—");
const amountText = (value: unknown) => value == null ? "无权查看" : formatAmount(value);

const MATTER_OWNED_PARAMS = [
  "matter_search",
  "application_search",
  "billing_search",
  "matter_status",
  "matter_page",
] as const;

type MatterFiltersState = {
  search: string;
  status: Status | undefined;
  page: number;
};

const defaultMatterFilters: MatterFiltersState = { search: "", status: undefined, page: 1 };

function normalizeMatterFilters(raw: unknown, fallback: MatterFiltersState): MatterFiltersState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const status =
    typeof obj.status === "string" && Object.hasOwn(labels, obj.status) ? (obj.status as Status) : undefined;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    status,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

type InvoiceMattersProps = {
  projectId?: number;
  access?: FieldAccessMap;
  navigate?: (path: string) => void;
  onDenied?: (error: Error) => void;
  filters?: RefObject<HTMLDivElement | null>;
  pager?: RefObject<HTMLDivElement | null>;
};

export function InvoiceMatters(props: InvoiceMattersProps) {
  return <InvoiceMattersView key={props.projectId ?? "workspace"} {...props} />;
}

function InvoiceMattersView({ projectId, access, navigate, onDenied, filters: filterTarget, pager }: InvoiceMattersProps) {
  const [queryState, setQueryState, resetQueryState] = useUrlSyncedPersistedState<MatterFiltersState>({
    slotKey: projectId === undefined ? "finance.invoices.matters" : `detail.projectFinance.matters.${projectId}`,
    defaultValue: defaultMatterFilters,
    ownedParams: MATTER_OWNED_PARAMS,
    readFromUrl: params => {
      const value = params.get("matter_status");
      return {
        search: (params.get("matter_search") ?? params.get("application_search") ?? params.get("billing_search") ?? "").trim(),
        status: value && Object.hasOwn(labels, value) ? (value as Status) : undefined,
        page: financePageFromParams(params, "matter_page"),
      };
    },
    writeToUrl: (value, params) => {
      if (value.search) params.set("matter_search", value.search);
      if (value.status) params.set("matter_status", value.status);
      if (value.page > 1) params.set("matter_page", String(value.page));
    },
    normalize: normalizeMatterFilters,
  });
  const { page, search, status } = queryState;
  const canSearch = projectId !== undefined || canSearchInvoiceFields(access);
  const canFilterStatus = projectId !== undefined || ["status", "amount"].every(key => access?.[key]?.read === "full");
  const state = useResource(useCallback((signal: AbortSignal) => {
    const filters = { search: canSearch ? search : undefined, status: canFilterStatus ? status : undefined, offset: (page - 1) * 20, limit: 20 };
    return projectId !== undefined
      ? result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/invoice-matters", { params: { path: { project_id: projectId }, query: filters }, signal }))
      : financialResponse(result(erpApi.GET("/api/v1/annotation-projects/finance/invoice-matters", { params: { query: filters }, signal })), "invoice");
  }, [projectId, search, status, page, canSearch, canFilterStatus]), { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => setQueryState(prev => ({ ...prev, page: nextPage })), [setQueryState]);
  useClampPage(state.data?.count, page, 20, clampPage);
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  const open = (row: Matter) => {
    if (!row.target_url) return;
    const path = withFinanceReturnTo(row.target_url);
    if (navigate) navigate(path); else window.location.assign(path);
  };
  const hasFilters = (canSearch && Boolean(search)) || (canFilterStatus && Boolean(status));
  const filters = (canSearch || canFilterStatus) && <>
    {canSearch && <ControlledSearchInput aria-label="搜索开票申请" placeholder="搜索客户、项目名称、编号或验收编号" value={search} onSearch={value => setQueryState(prev => ({ ...prev, search: value, page: 1 }))} />}
    {canFilterStatus && <Select<Status> aria-label="开票申请状态" allowClear placeholder="全部状态" value={status} style={{ minWidth: 160 }} options={Object.entries(labels).map(([value, label]) => ({ value, label }))} onChange={value => setQueryState(prev => ({ ...prev, status: value, page: 1 }))} />}
    {hasFilters && <Button onClick={resetQueryState}>清除条件</Button>}
  </>;
  const content = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
    {projectId !== undefined && <Typography.Paragraph>当前条件共 {state.data.count} 项</Typography.Paragraph>}
    <Table<Matter> rowKey="key" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} onRow={row => clickableRow(() => open(row))} columns={[
      { title: "事项", render: (_, row) => `${sourceLabels[row.source_type]} #${row.source_id}` },
      { title: "客户", dataIndex: "customer_name", render: text },
      { title: "项目 / 验收批次", render: (_, row) => <Space orientation="vertical" size={0}>{row.members.map((member, index) => <span key={index}>{text(member.project_name)} · {text(member.acceptance_no)}</span>)}</Space> },
      { title: "公司主体", render: (_, row) => companyLabel(row.company_snapshot) },
      { title: "金额（元）", dataIndex: "total_amount", align: "right", render: amountText },
      { title: "状态", render: (_, row) => <Tag>{(projectId !== undefined || canReadField(row.field_access, "status")) && row.status ? labels[row.status] : "无权查看"}</Tag> },
      { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
      { title: "操作", fixed: "right", width: 100, render: (_, row) => row.target_url && <Button type="link" onClick={event => { event.stopPropagation(); open(row); }}>查看详情</Button> },
    ]} />
    {ledgerSlot(pager, <>
      <Pagination size={projectId === undefined ? "small" : "medium"} current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => setQueryState(prev => ({ ...prev, page: value }))} />
      {projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}
    </>)}
  </>;
  if (projectId !== undefined) {
    return <EntityListPage title="开票申请" variant="commercial" filters={<FilterPanel>{filters}</FilterPanel>}>{content}</EntityListPage>;
  }
  return <>
    {filters && ledgerSlot(filterTarget, <div role="search" aria-label="开票申请筛选" className="commercial-toolbar">{filters}</div>)}
    {content}
  </>;
}
