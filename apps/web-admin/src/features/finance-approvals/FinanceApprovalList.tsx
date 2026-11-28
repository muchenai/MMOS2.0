const Table = financeTable("finance_approval");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useState } from "react";
import { ScrollableListPage, clickableRow } from "@mmos/ui";
import { Alert, Button, Input, Pagination, Select, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { financeApprovalApi, type FinanceApprovalQuery, type FinanceApprovalRecord } from "./api";
import { conclusionLabels, financeApprovalSectionPath, financeApprovalSections, hasProjectFields, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from "./presentation";
import { approvalMoney, compactApprovalColumns } from "./compactColumns";
import { canSearchFinanceApprovals } from "./access";
import type { FieldAccessMap } from "../../shared/finance/fieldAccess";

type Section = typeof financeApprovalSections[number];
const connectionLabels: Record<string, string> = { NOT_CONFIGURED: "飞书审批读取未配置，请联系管理员", READ_FAILED: "飞书审批同步失败，请联系管理员核对读取配置" };

export function FinanceApprovalList({ section, access, navigate }: { section?: Section; access?: FieldAccessMap; navigate: (path: string) => void }) {
  const projects = hasProjectFields(section?.type);
  const loan = section?.type === "LOAN_REQUEST";
  const title = section?.label ?? "财务审批";
  const canSearch = canSearchFinanceApprovals(access);
  const [page, setPage] = useState(() => financePage("approval_page"));
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("approval_search") ?? "");
  const [readStatus, setReadStatus] = useState<FinanceApprovalQuery["read_status"]>(() => {
    const value = new URLSearchParams(window.location.search).get("approval_read_status");
    return value === "PENDING" || value === "READ" || value === "FAILED" ? value : undefined;
  });
  const openRecord = (id: number) => navigate(withFinanceReturnTo(`${financeApprovalSectionPath(section?.type)}/records/${id}`));
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.list({ ...(section ? { approval_type: section.type } : {}), ...(canSearch ? { q: search } : {}), ...(readStatus ? { read_status: readStatus } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [section, canSearch, search, readStatus, page]), { refreshOnPermissionsChanged: true });
  const connection = state.data?.connection;
  const changePage = (value: number) => { setPage(value); updateFinanceQuery({ approval_page: value === 1 ? undefined : value }); };
  return <ScrollableListPage title={title} showTitle={false}
    filters={<div role="search" aria-label={`${title}筛选`} className="commercial-toolbar">
      {canSearch && <Input.Search aria-label="搜索财务审批" placeholder={projects ? "审批单号、事由、项目编号或名称" : "审批单号、事由"} maxLength={128} defaultValue={search}
        onSearch={value => { const next = value.trim(); setSearch(next); setPage(1); updateFinanceQuery({ approval_search: next, approval_page: undefined }); }} />}
      <Select aria-label="读取状态" placeholder="读取状态" value={readStatus} allowClear style={{ minWidth: 150 }}
        options={Object.entries(readStatusLabels).map(([value, label]) => ({ value, label }))}
        onChange={value => { setReadStatus(value); setPage(1); updateFinanceQuery({ approval_read_status: value, approval_page: undefined }); }} />
      <Button onClick={state.reload}>刷新</Button>
    </div>}
    footer={state.data ? <>
      <Pagination size="small" current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={changePage} />
      <span className="erp-scroll-list-total">共 {state.data.count} 条</span>
    </> : undefined}>
    {connection && connectionLabels[connection.state] ? <Alert showIcon type="warning" title={connection.reason ? sourceDiagnostic(connection.reason) : connectionLabels[connection.state]} /> : null}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<FinanceApprovalRecord> aria-label="财务审批记录" onRow={row => clickableRow(() => openRecord(row.id))} rowKey="id" dataSource={state.data.items} scroll={{ x: projects ? 1300 : 1900 }} locale={{ emptyText: section ? `暂无${title}审批记录` : "暂无财务审批记录" }} pagination={false} columns={projects ? compactApprovalColumns(section?.type === "EXPENSE_CLAIM", openRecord) : [
      { title: "飞书审批单号", dataIndex: "serial_number", render: value => value || "—" },
      { title: loan ? "借款事由" : section ? "付款事由" : "申请事由", dataIndex: "reason", ellipsis: true, render: value => value || "—" },
      { title: "审批结论", dataIndex: "conclusion", render: value => conclusionLabels[value] || value || "未提供" },
      { title: loan ? "申请借款金额" : "申请金额", dataIndex: "requested_amount", align: "right", render: (_, row) => approvalMoney(row, "requested_amount") },
      { title: "审批通过金额", dataIndex: "approved_amount", align: "right", render: (value, row) => value == null ? "未提供" : approvalMoney(row, "approved_amount") },
      { title: loan ? "已放款金额" : "已付金额", dataIndex: "paid_amount", align: "right", render: (_, row) => approvalMoney(row, "paid_amount") },
      { title: loan ? "待放款金额" : "未付金额", dataIndex: "unpaid_amount", align: "right", render: (_, row) => approvalMoney(row, "unpaid_amount") },
      { title: loan ? "放款状态" : "付款状态", dataIndex: "payment_status", render: value => paymentStatusLabel(value, loan) },
      { title: "读取状态", dataIndex: "read_status", render: value => <Tag color={value === "READ" ? "green" : value === "FAILED" ? "orange" : "default"}>{readStatusLabels[value] || "待读取"}</Tag> },
      { title: "最后成功读取", dataIndex: "last_success_at", render: formatDateTime },
      { title: "本次失败原因", dataIndex: "failure_reason", render: value => value ? sourceDiagnostic(value) : "—" },
      { title: "操作", fixed: "right", width: 110, render: (_, row) => <Button type="link" onClick={() => openRecord(row.id)}>查看详情</Button> },
    ]} />}
  </ScrollableListPage>;
}
