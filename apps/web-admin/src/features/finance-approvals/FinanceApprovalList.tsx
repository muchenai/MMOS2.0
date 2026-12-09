const Table = financeTable("finance_approval");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback } from "react";
import { ScrollableListPage, SummaryCards, clickableRow } from "@mmos/ui";
import { Alert, Button, Pagination, Select, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { financePageFromParams, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { financeApprovalApi, type FinanceApprovalQuery, type FinanceApprovalRecord, type FinanceApprovalSummary } from "./api";
import { conclusionLabels, financeApprovalSectionPath, financeApprovalSections, hasProjectFields, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from "./presentation";
import { approvalMoney, compactApprovalColumns } from "./compactColumns";
import { canSearchFinanceApprovals } from "./access";
import type { FieldAccessMap } from "../../shared/finance/fieldAccess";
import { withheld } from "../../shared/finance/totals";

type Section = typeof financeApprovalSections[number];
const connectionLabels: Record<string, string> = { NOT_CONFIGURED: "飞书审批读取未配置，请联系管理员", READ_FAILED: "飞书审批同步失败，请联系管理员核对读取配置" };
const totalLabels = (type: Section["type"] | undefined) => type === "LOAN_REQUEST"
  ? { unpaid: "待放款金额", count: "待放款审批", paid: "已放款金额" }
  : type === "EXPENSE_CLAIM"
    ? { unpaid: "待结算金额", count: "待结算审批", paid: "已付金额" }
    : { unpaid: "待付金额", count: "待付款审批", paid: "已付金额" };

/** Totals of the whole category, unaffected by the search and sync-status filters below them. */
function ApprovalTotals({ section, totals }: { section?: Section; totals: { data?: FinanceApprovalSummary; error?: Error } }) {
  const labels = totalLabels(section?.type);
  const unavailable = withheld(totals);
  return <SummaryCards items={[
    { label: labels.unpaid, kind: "amount", unit: "元", value: totals.data?.unpaid_amount, unavailable },
    { label: labels.count, kind: "count", unit: "单", value: totals.data?.unpaid_count, unavailable },
    // Paid is the cumulative paid column, not a monthly figure.
    { label: labels.paid, kind: "amount", unit: "元", status: "negative", value: totals.data?.paid_amount, unavailable, hint: totals.data ? `累计至 ${totals.data.as_of}` : undefined },
  ]} />;
}

const APPROVAL_OWNED_PARAMS = ["approval_search", "approval_read_status", "approval_page"] as const;

type ApprovalListFilters = {
  search: string;
  readStatus: FinanceApprovalQuery["read_status"];
  page: number;
};

const defaultApprovalFilters: ApprovalListFilters = { search: "", readStatus: undefined, page: 1 };

function normalizeApprovalFilters(raw: unknown, fallback: ApprovalListFilters): ApprovalListFilters {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const readStatus =
    obj.readStatus === "PENDING" || obj.readStatus === "READ" || obj.readStatus === "FAILED"
      ? obj.readStatus
      : undefined;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    readStatus,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

export function FinanceApprovalList({ section, access, navigate }: { section?: Section; access?: FieldAccessMap; navigate: (path: string) => void }) {
  const projects = hasProjectFields(section?.type);
  const loan = section?.type === "LOAN_REQUEST";
  const title = section?.label ?? "审批记录";
  const canSearch = canSearchFinanceApprovals(access);
  const [filters, setFilters, resetFilters] = useUrlSyncedPersistedState<ApprovalListFilters>({
    slotKey: `finance.approvals.${section?.type ?? "all"}`,
    defaultValue: defaultApprovalFilters,
    ownedParams: APPROVAL_OWNED_PARAMS,
    readFromUrl: params => {
      const value = params.get("approval_read_status");
      return {
        search: (params.get("approval_search") ?? "").trim(),
        readStatus: value === "PENDING" || value === "READ" || value === "FAILED" ? value : undefined,
        page: financePageFromParams(params, "approval_page"),
      };
    },
    writeToUrl: (value, params) => {
      if (value.search) params.set("approval_search", value.search);
      if (value.page > 1) params.set("approval_page", String(value.page));
      if (value.readStatus) params.set("approval_read_status", value.readStatus);
    },
    normalize: normalizeApprovalFilters,
  });
  const { page, search, readStatus } = filters;
  const openRecord = (id: number) => navigate(withFinanceReturnTo(`${financeApprovalSectionPath(section?.type)}/records/${id}`));
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.list({ ...(section ? { approval_type: section.type } : {}), ...(canSearch ? { q: search } : {}), ...(readStatus ? { read_status: readStatus } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [section, canSearch, search, readStatus, page]), { refreshOnPermissionsChanged: true });
  // Declared after the list so the list request still goes out first.
  const totals = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.summary(section ? { approval_type: section.type } : {}, signal), [section]));
  const connection = state.data?.connection;
  const changePage = useCallback((value: number) => setFilters(prev => ({ ...prev, page: value })), [setFilters]);
  useClampPage(state.data?.count, page, 20, changePage);
  const hasFilters = (canSearch && Boolean(search)) || Boolean(readStatus);
  const refresh = () => { state.reload(); totals.reload(); };
  return <ScrollableListPage title={title} showTitle={false}
    summary={<ApprovalTotals section={section} totals={totals} />}
    filters={<div role="search" aria-label={`${title}筛选`} className="commercial-toolbar">
      {canSearch && <ControlledSearchInput aria-label="搜索审批记录" placeholder={projects ? "审批单号、事由、项目编号或名称" : "审批单号、事由"} allowClear maxLength={128} value={search}
        onSearch={value => setFilters(prev => ({ ...prev, search: value, page: 1 }))} />}
      <Select aria-label="同步状态" placeholder="同步状态" value={readStatus} allowClear style={{ minWidth: 150 }}
        options={Object.entries(readStatusLabels).map(([value, label]) => ({ value, label }))}
        onChange={value => setFilters(prev => ({ ...prev, readStatus: value, page: 1 }))} />
      {hasFilters && <Button onClick={resetFilters}>清除条件</Button>}
      <Button onClick={refresh}>刷新</Button>
    </div>}
    footer={state.data ? <>
      <Pagination size="small" current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={changePage} />
      <span className="erp-scroll-list-total">共 {state.data.count} 条</span>
    </> : undefined}>
    {connection && connectionLabels[connection.state] ? <Alert showIcon type="warning" title={connection.reason ? sourceDiagnostic(connection.reason) : connectionLabels[connection.state]} /> : null}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<FinanceApprovalRecord> aria-label="审批记录" onRow={row => clickableRow(() => openRecord(row.id))} rowKey="id" dataSource={state.data.items} scroll={{ x: projects ? 1300 : 1900 }} locale={{ emptyText: section ? `暂无${title}审批记录` : "暂无财务审批记录" }} pagination={false} columns={projects ? compactApprovalColumns(section?.type === "EXPENSE_CLAIM", openRecord) : [
      ...(!section && access?.approval_type?.read === "full" ? [{ title: "审批类型", dataIndex: "approval_type", width: 110, render: (value: string | null) => financeApprovalSections.find(item => item.type === value)?.label ?? value ?? "—" }] : []),
      { title: "飞书审批单号", dataIndex: "serial_number", render: value => value || "—" },
      { title: loan ? "借款事由" : section ? "付款事由" : "申请事由", dataIndex: "reason", ellipsis: true, render: value => value || "—" },
      { title: "审批结果", dataIndex: "conclusion", render: value => conclusionLabels[value] || value || "未提供" },
      { title: loan ? "申请借款金额" : "申请金额", dataIndex: "requested_amount", align: "right", render: (_, row) => approvalMoney(row, "requested_amount") },
      { title: "审批通过金额", dataIndex: "approved_amount", align: "right", render: (value, row) => value == null ? "未提供" : approvalMoney(row, "approved_amount") },
      { title: loan ? "已放款金额" : "已付金额", dataIndex: "paid_amount", align: "right", render: (_, row) => approvalMoney(row, "paid_amount") },
      { title: loan ? "待放款金额" : "未付金额", dataIndex: "unpaid_amount", align: "right", render: (_, row) => approvalMoney(row, "unpaid_amount") },
      { title: loan ? "放款状态" : "付款状态", dataIndex: "payment_status", render: value => paymentStatusLabel(value, loan) },
      { title: "同步状态", dataIndex: "read_status", render: value => <Tag color={value === "READ" ? "green" : value === "FAILED" ? "orange" : "default"}>{readStatusLabels[value] || "待读取"}</Tag> },
      { title: "最后成功读取", dataIndex: "last_success_at", render: formatDateTime },
      { title: "本次失败原因", dataIndex: "failure_reason", render: value => value ? sourceDiagnostic(value) : "—" },
      { title: "操作", fixed: "right", width: 110, render: (_, row) => <Button type="link" onClick={() => openRecord(row.id)}>查看详情</Button> },
    ]} />}
  </ScrollableListPage>;
}
