import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { useCallback } from "react";
import { Button, Input, Table } from "antd";
import { CommercialWorkbench, PageState, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import type { Schema } from "../projects/api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { quotationApi, type QuoteStage } from "./api";
import { QuotationDetailPage, QuotationHistoryPage } from "./QuotationDrawer";
import { QuotationEntryPage } from "./QuotationEntryPage";
import { QuotationAmendmentPage } from "./QuotationAmendmentPage";
import { QuotationAmendmentReview } from "./QuotationAmendmentReview";
import { QuotationAdjustmentPage } from "./QuotationAdjustmentPanel";
import "./quotations.css";

export default function QuotationPage({ path, navigate }: { path: string; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const [filters, setFilters] = usePilotFilters("quotations");
  const amendment = /^\/quotations\/(\d+)\/amend$/.exec(path);
  if (amendment) return <QuotationAmendmentPage key={amendment[1]} projectId={Number(amendment[1])} navigate={navigate} />;
  const review = /^\/quotations\/(\d+)\/amendments\/(\d+)$/.exec(path);
  if (review) return <QuotationAmendmentReview key={path} projectId={Number(review[1])} amendmentId={Number(review[2])} navigate={navigate} />;
  const adjustments = /^\/quotations\/(\d+)\/adjustments$/.exec(path);
  if (adjustments) return <QuotationAdjustmentPage key={path} projectId={Number(adjustments[1])} navigate={navigate} />;
  const history = /^\/quotations\/(\d+)\/history\/(\d+)$/.exec(path);
  if (history) return <QuotationHistoryPage key={path} projectId={Number(history[1])} quoteId={Number(history[2])} onClose={() => navigate(`/projects/${history[1]}/signing`)} />;
  const entry = /^\/quotations\/(\d+)\/edit$/.exec(path);
  if (entry) return <QuotationEntryPage key={entry[1]} projectId={Number(entry[1])} navigate={navigate} />;
  const match = /^\/quotations\/(\d+)$/.exec(path);
  if (match) return <QuotationDetailPage projectId={Number(match[1])} onClose={() => navigate("/quotations")} navigate={navigate} />;
  if (path !== "/quotations") return <PageState state="forbidden" />;
  return <QuotationList navigate={navigate} filters={filters} onFilter={change => setFilters(previous => ({ ...previous, ...change }))} />;
}

type Filters = { stage: QuoteStage; search: string; page: number };
function destination(row: Schema["QuotationListItem"]) {
  const canWrite = row.capabilities.can_create || row.capabilities.can_edit || row.capabilities.can_requote;
  return row.stage === "SUCCEEDED" ? `/projects/${row.project_id}`
    : ["WAITING_QUOTE", "DRAFT", "RETURNED"].includes(row.stage) && (canWrite || !row.quote_id) ? `/quotations/${row.project_id}/edit`
    : `/quotations/${row.project_id}`;
}
function QuotationList({ navigate, filters, onFilter }: { navigate: (path: string) => void; filters: Filters; onFilter: (change: Partial<Filters>) => void }) {
  const { stage, search, page } = filters;
  const setStage = (stage: QuoteStage) => onFilter({ stage });
  const setSearch = (search: string) => onFilter({ search });
  const setPage = (page: number) => onFilter({ page });
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.list(search, stage, (page - 1) * 20, signal), [search, stage, page]), { refreshOnPermissionsChanged: true });
  const summary = state.data?.summary;
  const counts = [(summary?.WAITING_QUOTE ?? 0) + (summary?.DRAFT ?? 0) + (summary?.RETURNED ?? 0), summary?.SUBMITTED ?? 0, summary?.SUCCEEDED ?? 0];
  return <CommercialWorkbench title="报价管理" description="试标成功后提交项目报价，由有权限的审核人完成内部审核。"
    stats={["待报价", "待审核", "报价结果"].map((label, index) => ({ label, value: state.data ? counts[index] : undefined }))}
    tabs={{ activeKey: stage, onChange: key => { setStage(key as QuoteStage); setPage(1); }, items: [{ key: "ALL", label: "全部" }, { key: "ACTIONABLE", label: "待报价" }, { key: "SUBMITTED", label: "待审核" }, { key: "SUCCEEDED", label: "报价结果" }] }}
    toolbar={<><Input.Search aria-label="搜索报价项目" placeholder="搜索项目编号、名称、客户或 PM" defaultValue={search} allowClear onSearch={value => { setSearch(value.trim()); setPage(1); }} /></>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema["QuotationListItem"]> tableLayout="fixed" onRow={(row) => clickableRow(() => navigate(destination(row)))} rowKey="project_id" size="small" dataSource={state.data.items} locale={{ emptyText: "暂无报价项目" }} scroll={{ x: 1560 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "项目编号", dataIndex: "project_code", width: 200, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value}</span> },
      { title: "项目名称", width: 260, render: (_, row) => <ProjectNameCell name={row.project_name} subtitle={row.customer_name} icon={<FileTextOutlined />} onClick={() => navigate(destination(row))} /> },
      { title: "客户", dataIndex: "customer_name", width: 160 }, { title: "PM", dataIndex: "pm_name", width: 100 },
      { title: "计价方式", dataIndex: "pricing_method", width: 100, render: (value: string | null) => value || "—" }, { title: "单价（CNY）", dataIndex: "unit_price", width: 120, render: (value: string | null) => value ?? "—" },
      { title: "报价次数", dataIndex: "submitted_round_count", width: 100 }, { title: "项目状态", dataIndex: "project_status", width: 110, render: (value: string) => <EnumTag domain="project" value={value} /> },
      { title: "报价状态", dataIndex: "stage", width: 100, render: (value: string) => <EnumTag domain="quotation" value={value} /> }, { title: "更新时间", dataIndex: "updated_at", width: 160, render: formatDateTime },
      { title: "操作", fixed: "right", width: 150, render: (_, row) => <Button type="link" onClick={() => navigate(destination(row))}>{row.stage === "SUCCEEDED" ? "查看项目" : row.capabilities.can_create || row.capabilities.can_edit || row.capabilities.can_requote ? "提交项目报价" : row.capabilities.can_review ? "审核报价" : "查看详情"}</Button> },
    ]} />}
  </CommercialWorkbench>;
}
import { clickableRow } from "@mmos/ui";
