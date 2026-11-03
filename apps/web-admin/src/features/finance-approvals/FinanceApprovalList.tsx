import { useCallback, useState } from "react";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { Alert, Button, Input, Select, Space, Table, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { financeApprovalApi, type FinanceApprovalQuery, type FinanceApprovalRecord } from "./api";
import { conclusionLabels, financeApprovalSectionPath, financeApprovalSections, hasProjectFields, paymentStatusLabel, projectMatchLabels, readStatusLabels, sourceDiagnostic } from "./presentation";

type Section = typeof financeApprovalSections[number];
const connectionLabels: Record<string, string> = { NOT_CONFIGURED: "审批来源未配置，请联系管理员", READ_FAILED: "审批同步失败，请核对来源配置" };

export function FinanceApprovalList({ section, navigate }: { section: Section; navigate: (path: string) => void }) {
  const projects = hasProjectFields(section.type);
  const loan = section.type === "LOAN_REQUEST";
  const [page, setPage] = useState(() => financePage("approval_page"));
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("approval_search") ?? "");
  const [readStatus, setReadStatus] = useState<FinanceApprovalQuery["read_status"]>(() => {
    const value = new URLSearchParams(window.location.search).get("approval_read_status");
    return value === "PENDING" || value === "READ" || value === "FAILED" ? value : undefined;
  });
  const openRecord = (id: number) => navigate(withFinanceReturnTo(`${financeApprovalSectionPath(section.type)}/records/${id}`));
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.list({ approval_type: section.type, q: search, ...(readStatus ? { read_status: readStatus } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [section.type, search, readStatus, page]), { refreshOnPermissionsChanged: true });
  const connection = state.data?.connection;
  return <EntityListPage title={section.label}
    filters={<FilterPanel><Input.Search aria-label="搜索财务审批" placeholder={projects ? "审批单号、事由、项目编号或名称" : "审批单号、事由"} maxLength={128} defaultValue={search} onSearch={value => { const next = value.trim(); setSearch(next); setPage(1); updateFinanceQuery({ approval_search: next, approval_page: undefined }); }} /><Select aria-label="读取状态" placeholder="读取状态" value={readStatus} allowClear style={{ minWidth: 150 }} options={Object.entries(readStatusLabels).map(([value, label]) => ({ value, label }))} onChange={value => { setReadStatus(value); setPage(1); updateFinanceQuery({ approval_read_status: value, approval_page: undefined }); }} /><Button onClick={state.reload}>刷新</Button></FilterPanel>}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {connection && connectionLabels[connection.state] && <Alert showIcon type="warning" title={connection.reason ? sourceDiagnostic(connection.reason) : connectionLabels[connection.state]} />}
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<FinanceApprovalRecord> aria-label="财务审批记录" onRow={row => clickableRow(() => openRecord(row.id))} rowKey="id" dataSource={state.data.items} scroll={{ x: 1900 }} locale={{ emptyText: `暂无${section.label}审批记录` }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: value => { setPage(value); updateFinanceQuery({ approval_page: value === 1 ? undefined : value }); } }} columns={[
        { title: "飞书审批单号", render: (_, row) => row.serial_number || "—" },
        { title: loan ? "借款事由" : section.type === "EXPENSE_CLAIM" ? "报销事由" : "付款事由", dataIndex: "reason", ellipsis: true, render: value => value || "—" },
        ...(projects ? [{ title: "关联项目", render: (_: unknown, row: FinanceApprovalRecord) => <div>{row.project_name || "未匹配"}<div className="ant-typography-secondary">{row.project_code || "未提供"}</div></div> }] : []),
        { title: "审批结论", dataIndex: "conclusion", render: value => conclusionLabels[value] || value || "未提供" },
        { title: loan ? "申请借款金额" : "申请金额", dataIndex: "requested_amount", render: (value, row) => value == null ? "—" : `${value} ${row.currency}` },
        { title: "审批通过金额", dataIndex: "approved_amount", render: (value, row) => value == null ? "未提供" : `${value} ${row.currency}` },
        { title: loan ? "已放款金额" : "已付金额", dataIndex: "paid_amount", render: (value, row) => value == null ? "—" : `${value} ${row.currency}` },
        { title: loan ? "待放款金额" : "未付金额", dataIndex: "unpaid_amount", render: (value, row) => value == null ? "—" : `${value} ${row.currency}` },
        { title: loan ? "放款状态" : "付款状态", dataIndex: "payment_status", render: value => paymentStatusLabel(value, loan) },
        ...(projects ? [
          { title: "项目匹配", dataIndex: "project_match", render: (value: string) => projectMatchLabels[value] || "待核对" },
          { title: "成本归集", render: () => "尚未接入" },
        ] : []),
        ...(section.type === "EXPENSE_CLAIM" ? [{ title: "发票核验", render: (_: unknown, row: FinanceApprovalRecord) => row.invoice_confirmed ? "已确认" : row.invoice_number ? "待确认" : "—" }] : []),
        { title: "读取状态", dataIndex: "read_status", render: value => <Tag color={value === "READ" ? "green" : value === "FAILED" ? "orange" : "default"}>{readStatusLabels[value] || "待读取"}</Tag> },
        { title: "最后成功读取", dataIndex: "last_success_at", render: formatDateTime },
        { title: "本次失败原因", dataIndex: "failure_reason", render: value => value ? sourceDiagnostic(value) : "—" },
        { title: "操作", fixed: "right", render: (_, row) => <Button type="link" onClick={() => openRecord(row.id)}>查看详情</Button> },
      ]} />}
    </Space>
  </EntityListPage>;
}
