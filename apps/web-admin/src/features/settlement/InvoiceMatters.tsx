import { useCallback, useEffect, useState, type RefObject } from "react";
import { Button, Input, Pagination, Select, Space, Table, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { ledgerSlot } from "./ledgerSlot";
import { erpApi } from "../../shared/api/client";
import { canReadField, financialResponse, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError, result, type Schema } from "../projects/api";
import { companyLabel } from "../projects/customerContactDefinitions";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";

type Matter = Schema["InvoiceMatterOut"];
type Status = NonNullable<Matter["status"]>;
const labels: Record<Status, string> = { PENDING: "待开票", PROCESSING: "处理中", COMPLETED: "已完成", NEEDS_INFO: "需补充资料", CANCELLED: "已取消" };
const sourceLabels = { APPLICATION: "开票申请", REQUEST: "历史开票事项", GROUP: "历史合并事项" };
const text = (value: unknown) => value == null ? "无权查看" : String(value || "—");

export function InvoiceMatters({ projectId, access, navigate, onDenied, filters: filterTarget, pager }: { projectId?: number; access?: FieldAccessMap; navigate?: (path: string) => void; onDenied?: (error: Error) => void; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> }) {
  const query = new URLSearchParams(window.location.search);
  const [page, setPage] = useState(() => financePage("matter_page"));
  const [search, setSearch] = useState(() => query.get("matter_search") ?? query.get("application_search") ?? query.get("billing_search") ?? "");
  const [status, setStatus] = useState<Status | undefined>(() => { const value = query.get("matter_status"); return value && Object.hasOwn(labels, value) ? value as Status : undefined; });
  const canSearch = projectId !== undefined || ["project_name", "project_code", "acceptance_no", "customer_name"].every(key => access?.[key]?.read === "full");
  const canFilterStatus = projectId !== undefined || ["status", "amount"].every(key => access?.[key]?.read === "full");
  const state = useResource(useCallback((signal: AbortSignal) => {
    const filters = { search: canSearch ? search : undefined, status: canFilterStatus ? status : undefined, offset: (page - 1) * 20, limit: 20 };
    return projectId !== undefined
      ? result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/invoice-matters", { params: { path: { project_id: projectId }, query: filters }, signal }))
      : financialResponse(result(erpApi.GET("/api/v1/annotation-projects/finance/invoice-matters", { params: { query: filters }, signal })), "invoice");
  }, [projectId, search, status, page, canSearch, canFilterStatus]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  const open = (row: Matter) => {
    if (!row.target_url) return;
    const path = withFinanceReturnTo(row.target_url);
    if (navigate) navigate(path); else window.location.assign(path);
  };
  const filters = (canSearch || canFilterStatus) && <>
    {canSearch && <Input.Search aria-label="搜索开票事项" placeholder="搜索客户、项目名称、编号或验收编号" allowClear defaultValue={search} onSearch={value => { setSearch(value.trim()); setPage(1); updateFinanceQuery({ matter_search: value.trim(), matter_page: undefined }); }} />}
    {canFilterStatus && <Select<Status> aria-label="开票事项状态" allowClear placeholder="全部状态" value={status} style={{ minWidth: 160 }} options={Object.entries(labels).map(([value, label]) => ({ value, label }))} onChange={value => { setStatus(value); setPage(1); updateFinanceQuery({ matter_status: value, matter_page: undefined }); }} />}
  </>;
  const content = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
    {projectId !== undefined && <Typography.Paragraph>当前条件共 {state.data.count} 项</Typography.Paragraph>}
    <Table<Matter> rowKey="key" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} onRow={row => clickableRow(() => open(row))} columns={[
      { title: "事项", render: (_, row) => `${sourceLabels[row.source_type]} #${row.source_id}` },
      { title: "客户", dataIndex: "customer_name", render: text },
      { title: "项目 / 验收批次", render: (_, row) => <Space orientation="vertical" size={0}>{row.members.map((member, index) => <span key={index}>{text(member.project_name)} · {text(member.acceptance_no)}</span>)}</Space> },
      { title: "公司主体", render: (_, row) => companyLabel(row.company_snapshot) },
      { title: "金额（CNY）", dataIndex: "total_amount", align: "right", render: text },
      { title: "状态", render: (_, row) => <Tag>{(projectId !== undefined || canReadField(row.field_access, "status")) && row.status ? labels[row.status] : "无权查看"}</Tag> },
      { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
      { title: "操作", fixed: "right", width: 100, render: (_, row) => row.target_url && <Button type="link" onClick={event => { event.stopPropagation(); open(row); }}>查看详情</Button> },
    ]} />
    {ledgerSlot(pager, <>
      <Pagination size={projectId === undefined ? "small" : "default"} current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => { setPage(value); updateFinanceQuery({ matter_page: value === 1 ? undefined : value }); }} />
      {projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}
    </>)}
  </>;
  if (projectId !== undefined) {
    return <EntityListPage title="开票事项" variant="commercial" filters={<FilterPanel>{filters}</FilterPanel>}>{content}</EntityListPage>;
  }
  return <>
    {filters && ledgerSlot(filterTarget, <div role="search" aria-label="开票事项筛选" className="commercial-toolbar">{filters}</div>)}
    {content}
  </>;
}
