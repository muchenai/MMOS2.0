import { useCallback, useState } from "react";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { Alert, Button, Input, Select, Space, Table, Tabs, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { financeApprovalApi, type FinanceApprovalQuery, type FinanceApprovalRecord } from "./api";
import { conclusionLabels, financeApprovalBase, financeApprovalSectionPath, financeApprovalSections, projectMatchLabels, readStatusLabels, sourceDiagnostic } from "./presentation";

type Section = typeof financeApprovalSections[number];
const connectionLabels: Record<string, string> = { NOT_CONFIGURED: "财务审批来源未配置", UNVERIFIED: "财务审批来源待验证", READ_SUCCEEDED: "已有读取成功记录", READ_FAILED: "最近一次来源读取失败" };

export function FinanceApprovalList({ section, navigate }: { section: Section; navigate: (path: string) => void }) {
  const [page, setPage] = useState(() => financePage("approval_page"));
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("approval_search") ?? "");
  const [readStatus, setReadStatus] = useState<FinanceApprovalQuery["read_status"]>(() => {
    const value = new URLSearchParams(window.location.search).get("approval_read_status");
    return value === "PENDING" || value === "READ" || value === "FAILED" ? value : undefined;
  });
  const openRecord = (id: number) => navigate(withFinanceReturnTo(`${financeApprovalBase}/records/${id}`));
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.list({ approval_type: section.type, q: search, ...(readStatus ? { read_status: readStatus } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [section.type, search, readStatus, page]), { refreshOnPermissionsChanged: true });
  const connection = state.data?.connection;
  return <EntityListPage title="财务审批" description="飞书提交和审核，MMOS读取并保存审批事实。审批通过不代表实际付款或成本生效。"
    filters={<FilterPanel><Input.Search aria-label="搜索财务审批" placeholder="审批编号、项目编号或名称" maxLength={128} defaultValue={search} onSearch={value => { const next = value.trim(); setSearch(next); setPage(1); updateFinanceQuery({ approval_search: next, approval_page: undefined }); }} /><Select aria-label="读取状态" placeholder="读取状态" value={readStatus} allowClear style={{ minWidth: 150 }} options={Object.entries(readStatusLabels).map(([value, label]) => ({ value, label }))} onChange={value => { setReadStatus(value); setPage(1); updateFinanceQuery({ approval_read_status: value, approval_page: undefined }); }} /><Button onClick={state.reload}>刷新</Button></FilterPanel>}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {connection && <Alert showIcon type={connection.state === "READ_FAILED" ? "warning" : "info"} title={connectionLabels[connection.state] || "来源状态待核实"} description={connection.reason ? sourceDiagnostic(connection.reason) : connection.state === "READ_SUCCEEDED" ? "已有成功读取事实；这不表示事件订阅当前持续在线。" : "尚未完成真实来源读取验证。"} />}
      <Tabs activeKey={section.type} onChange={type => navigate(financeApprovalSectionPath(type))} items={financeApprovalSections.map(item => ({ key: item.type, label: `${item.label}${state.data?.summary?.[item.type] == null ? "" : `（${state.data.summary[item.type]}）`}` }))} />
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<FinanceApprovalRecord> aria-label="财务审批记录" onRow={row => clickableRow(() => openRecord(row.id))} rowKey="id" dataSource={state.data.items} scroll={{ x: 1900 }} locale={{ emptyText: `暂无${section.label}审批记录` }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: value => { setPage(value); updateFinanceQuery({ approval_page: value === 1 ? undefined : value }); } }} columns={[
        { title: "项目名称", dataIndex: "project_name", render: value => value || "未匹配" }, { title: "项目编号", dataIndex: "project_code", render: value => value || "未提供" },
        { title: "审批编号", dataIndex: "source_instance_code" }, { title: "审批结论", dataIndex: "conclusion", render: value => conclusionLabels[value] || value || "未提供" },
        { title: "审批金额", dataIndex: "approved_amount", render: (value, row) => value == null ? "未提供" : `${value} ${row.currency}` },
        { title: "已付金额", render: () => "尚未接入" }, { title: "未付金额", render: () => "尚未接入" }, { title: "付款状态", render: () => "尚未接入" }, { title: "项目成本", render: () => "尚未接入" },
        { title: "项目匹配", dataIndex: "project_match", render: value => projectMatchLabels[value] || value || "待核对" },
        { title: "读取状态", dataIndex: "read_status", render: value => <Tag color={value === "READ" ? "green" : value === "FAILED" ? "orange" : "default"}>{readStatusLabels[value] || "待读取"}</Tag> },
        { title: "最后成功读取", dataIndex: "last_success_at", render: formatDateTime },
        { title: "本次失败原因", dataIndex: "failure_reason", render: value => value ? sourceDiagnostic(value) : "—" },
        { title: "操作", fixed: "right", render: (_, row) => <Button type="link" onClick={() => openRecord(row.id)}>查看详情</Button> },
      ]} />}
    </Space>
  </EntityListPage>;
}
