import { usePilotFilters, useQuotationReturn, useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useCallback } from "react";
import { Button, Table } from "antd";
import { CommercialListPage, PageState, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { useResource } from "../projects/useResource";
import { useProjectTableDrag } from "../projects/useProjectTableDrag";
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
  const projectId = Number(/^\/quotations\/(\d+)/.exec(path)?.[1]);
  const returnTo = useQuotationReturn(projectId);
  const history = /^\/quotations\/(\d+)\/history\/(\d+)$/.exec(path);
  const historyOrigin = useReturnOrigin(history ? `quotation:${history[1]}` : null);
  const onFilter = useCallback(
    (change: Partial<Filters>) => setFilters((previous) => ({ ...previous, ...change })),
    [setFilters],
  );
  const amendment = /^\/quotations\/(\d+)\/amend$/.exec(path);
  if (amendment) return <QuotationAmendmentPage key={amendment[1]} projectId={Number(amendment[1])} navigate={navigate} />;
  const review = /^\/quotations\/(\d+)\/amendments\/(\d+)$/.exec(path);
  if (review) return <QuotationAmendmentReview key={path} projectId={Number(review[1])} amendmentId={Number(review[2])} navigate={navigate} />;
  const adjustments = /^\/quotations\/(\d+)\/adjustments$/.exec(path);
  if (adjustments) return <QuotationAdjustmentPage key={path} projectId={Number(adjustments[1])} navigate={navigate} />;
  if (history) {
    const historyBack =
      historyOrigin?.pathname === `/quotations/${history[1]}`
        ? `/quotations/${history[1]}`
        : `/projects/${history[1]}/signing`;
    return <QuotationHistoryPage key={path} projectId={Number(history[1])} quoteId={Number(history[2])} onClose={() => navigate(historyBack)} />;
  }
  const entry = /^\/quotations\/(\d+)\/edit$/.exec(path);
  if (entry) return <QuotationEntryPage key={entry[1]} projectId={Number(entry[1])} navigate={navigate} />;
  const match = /^\/quotations\/(\d+)$/.exec(path);
  if (match) return <QuotationDetailPage projectId={Number(match[1])} onClose={() => navigate(returnTo)} backLabel={returnTo.startsWith("/projects/") ? "返回项目详情" : returnTo.startsWith("/trials") ? "返回试标" : "返回列表"} navigate={navigate} />;
  if (path !== "/quotations") return <PageState state="forbidden" />;
  return <QuotationList navigate={navigate} filters={filters} onFilter={onFilter} />;
}

type Filters = { stage: QuoteStage; search: string; page: number };
function formatUnitPrice(value: string | null | undefined): string {
  if (value == null || value === "") return "—";
  const trimmed = value.trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(trimmed) || !trimmed.includes(".")) return trimmed;
  const [integerPart, decimalPart] = trimmed.split(".");
  const stripped = decimalPart.replace(/0+$/, "");
  if (!stripped) return `${integerPart}.00`;
  return stripped.length === 1 ? `${integerPart}.${stripped}0` : `${integerPart}.${stripped}`;
}
function destination(row: Schema["QuotationListItem"]) {
  return `/quotations/${row.project_id}`;
}
function QuotationList({ navigate, filters, onFilter }: { navigate: (path: string) => void; filters: Filters; onFilter: (change: Partial<Filters>) => void }) {
  const { stage, search, page } = filters;
  const dragHandlers = useProjectTableDrag();
  const setPage = useCallback((nextPage: number) => onFilter({ page: nextPage }), [onFilter]);
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.list(search, stage, (page - 1) * 20, signal), [search, stage, page]), { refreshOnPermissionsChanged: true });
  useClampPage(state.data?.count, page, 20, setPage);
  const hasFilters = stage !== "ALL" || Boolean(search);
  return <CommercialListPage label="报价管理"
    tabs={{ activeKey: stage, onChange: key => onFilter({ stage: key as QuoteStage, page: 1 }), items: [{ key: "ALL", label: "全部" }, { key: "ACTIONABLE", label: "待报价" }, { key: "SUBMITTED", label: "待审核" }, { key: "SUCCEEDED", label: "报价结果" }] }}
    toolbar={<>
      <ControlledSearchInput aria-label="搜索报价项目" placeholder="搜索项目编号、名称、客户或 PM" value={search} onSearch={value => onFilter({ search: value, page: 1 })} />
      {hasFilters && <Button onClick={() => onFilter({ stage: "ALL", search: "", page: 1 })}>清除条件</Button>}
    </>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <div {...dragHandlers}>
      <Table<Schema["QuotationListItem"]> sticky tableLayout="fixed" onRow={(row) => clickableRow(() => navigate(destination(row)))} rowKey="project_id" size="small" dataSource={state.data.items} locale={{ emptyText: "暂无报价项目" }} scroll={{ x: 1400 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
        { title: "项目编号", dataIndex: "project_code", width: 200, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value}</span> },
        { title: "项目名称", width: 260, render: (_, row) => <ProjectNameCell name={row.project_name} subtitle={row.customer_name} icon={<FileTextOutlined />} onClick={() => navigate(destination(row))} /> },
        { title: "PM", dataIndex: "pm_name", width: 100 },
        { title: "计价方式", dataIndex: "pricing_method", width: 100, render: (value: string | null) => value || "—" }, { title: "单价（CNY）", dataIndex: "unit_price", width: 120, render: (value: string | null) => formatUnitPrice(value) },
        { title: "报价次数", dataIndex: "submitted_round_count", width: 100 }, { title: "项目状态", dataIndex: "project_status", width: 110, render: (value: string) => <EnumTag domain="project" value={value} /> },
        { title: "报价状态", dataIndex: "stage", width: 132, render: (value: string, row) => row.is_deferred ? "先启动待补报价" : <EnumTag domain="quotation" value={value} /> }, { title: "更新时间", dataIndex: "updated_at", width: 160, render: formatDateTime },
        { title: "操作", fixed: "right", width: 150, render: (_, row) => <Button type="link" onClick={() => navigate(destination(row))}>{row.stage === "SUCCEEDED" ? "查看详情" : row.capabilities.can_create || row.capabilities.can_edit || row.capabilities.can_requote ? "提交项目报价" : row.capabilities.can_review ? "审核报价" : "查看详情"}</Button> },
      ]} />
    </div>}
  </CommercialListPage>;
}
import { clickableRow } from "@mmos/ui";
