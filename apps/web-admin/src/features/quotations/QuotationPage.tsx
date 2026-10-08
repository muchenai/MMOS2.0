import { useCallback, useState } from "react";
import { Button, Input, Space, Table, Tabs } from "antd";
import { EntityListPage, PageState } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import type { Schema } from "../projects/api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { quotationApi, type QuoteStage } from "./api";
import { QuotationDrawer } from "./QuotationDrawer";
import "./quotations.css";

export default function QuotationPage({ path, navigate }: { path: string; navigate: (path: string) => void }) {
  const [stage, setStage] = useState<QuoteStage>("ALL");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.list(search, stage, (page - 1) * 20, signal), [search, stage, page]));
  const match = /^\/quotations\/(\d+)$/.exec(path);
  if (path !== "/quotations" && !match) return <PageState state="forbidden" />;
  const summary = state.data?.summary;
  const counts = [(summary?.WAITING_QUOTE ?? 0) + (summary?.DRAFT ?? 0) + (summary?.RETURNED ?? 0), summary?.SUBMITTED ?? 0, summary?.SUCCEEDED ?? 0];
  return <EntityListPage title="报价管理" description="提交项目报价，查看内部审核与各轮报价结果。">
    <div className="quotation-summary">{["待报价", "待审核", "报价结果"].map((label, index) => <div key={label} className="quotation-stat"><span>{label}</span><strong aria-label={`${label}数量`}>{state.data ? counts[index] : "—"}</strong></div>)}</div>
    <Tabs activeKey={stage} onChange={key => { setStage(key as QuoteStage); setPage(1); }} items={[{ key: "ALL", label: "全部" }, { key: "ACTIONABLE", label: "待报价" }, { key: "SUBMITTED", label: "待审核" }, { key: "SUCCEEDED", label: "报价结果" }]} />
    <Space wrap style={{ marginBottom: 16 }}><Input.Search aria-label="搜索报价项目" placeholder="搜索项目编号、名称、客户或 PM" allowClear onSearch={value => { setSearch(value.trim()); setPage(1); }} style={{ width: 320, maxWidth: "100%" }} /><Button onClick={state.reload}>刷新列表</Button></Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema["QuotationListItem"]> rowKey="project_id" size="small" dataSource={state.data.items} locale={{ emptyText: "暂无报价项目" }} scroll={{ x: 1250 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "编号", dataIndex: "project_code", width: 200, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value}</span> }, { title: "项目名称", dataIndex: "project_name", width: 180 }, { title: "客户", dataIndex: "customer_name", width: 160 }, { title: "PM", dataIndex: "pm_name", width: 100 }, { title: "计价方式", dataIndex: "pricing_method", width: 100, render: (value: string | null) => value || "—" }, { title: "单价（CNY）", dataIndex: "unit_price", width: 120, render: (value: string | null) => value ?? "—" }, { title: "报价次数", dataIndex: "submitted_round_count", width: 100 }, { title: "项目状态", dataIndex: "project_status", width: 110, render: (value: string) => <EnumTag domain="project" value={value} /> }, { title: "报价状态", dataIndex: "stage", width: 100, render: (value: string) => <EnumTag domain="quotation" value={value} /> }, { title: "更新时间", dataIndex: "updated_at", width: 160, render: formatDateTime },
      { title: "操作", fixed: "right", width: 150, render: (_, row) => <Button type="link" onClick={() => navigate(`/quotations/${row.project_id}`)}>{row.capabilities.can_create || row.capabilities.can_edit || row.capabilities.can_requote ? "提交项目报价" : row.capabilities.can_review ? "审核报价" : "查看详情"}</Button> },
    ]} />}
    {match && <QuotationDrawer key={match[1]} projectId={Number(match[1])} onClose={() => navigate("/quotations")} onChanged={state.reload} />}
  </EntityListPage>;
}
