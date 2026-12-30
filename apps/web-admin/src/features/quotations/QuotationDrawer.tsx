import { ApprovalHistory } from "../todos/ApprovalProgress";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Drawer, Empty, Space, Table, Tabs, Typography } from "antd";
import type { Schema } from "../projects/api";
import { ApiError, api } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { safeLink } from "../projects/fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { formatUnitPrice } from "../../shared/presentation/formatUnitPrice";
import { PIECEWORK, QUOTED_EFFICIENCY_LABEL, quotedEfficiencyText } from "../../shared/presentation/quotedEfficiency";
import { refreshTodos } from "../todos/api";
import { quotationApi, type Quote } from "./api";
import { QuotationForm } from "./QuotationForm";
import { QuotationActions } from "./QuotationActions";
import { QuotationSigningDetails } from "./QuotationSigningDetails";
import { CommercialDetail } from "@mmos/ui";
import { QuotationAmendmentRecords } from "./QuotationAmendmentReview";
import { amendmentApi } from "./amendmentApi";
import { QuotationPolicyNotice } from "../approval-routing/QuotationPolicyNotice";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";

type QuotationDetailPersistedState = {
  activeTab: string;
  amendmentPage: number;
};

const DEFAULT_QUOTATION_DETAIL_STATE: QuotationDetailPersistedState = {
  activeTab: "content",
  amendmentPage: 1,
};

const VALID_QUOTATION_TABS = new Set(["content", "events", "history", "amendments", "source"]);

function normalizeQuotationDetailState(
  raw: unknown,
  fallback: QuotationDetailPersistedState,
): QuotationDetailPersistedState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const activeTab = typeof obj.activeTab === "string" && VALID_QUOTATION_TABS.has(obj.activeTab)
    ? obj.activeTab
    : "content";
  const amendmentPage = typeof obj.amendmentPage === "number" && Number.isInteger(obj.amendmentPage) && obj.amendmentPage >= 1
    ? obj.amendmentPage
    : 1;
  return { activeTab, amendmentPage };
}

/** 当次提交的报价人效；修改报价改了计价方式时注明它来自提交时的计件报价。 */
function quotedEfficiencyValue(quote: Quote) {
  const text = quotedEfficiencyText(quote.quoted_efficiency);
  return quote.pricing_method === PIECEWORK ? text : `${text}（提交时为计件报价）`;
}

const actionLabels: Record<string, string> = { CREATE: "创建报价", EDIT: "修改草稿", SUBMIT: "提交报价", APPROVE: "通过报价", RETURN: "退回报价", TERMINATE: "终止报价", AMEND: "报价修改生效", SIGNING_CONFIRMED: "签单确认" };

function QuotationEvents({ quote }: { quote: Quote }) {
  return <Table<Schema["QuotationEventOut"]> size="small" rowKey="id" dataSource={quote.events} pagination={false} scroll={{ x: 500 }} columns={[
    { title: "时间", dataIndex: "recorded_at", render: formatDateTime }, { title: "动作", dataIndex: "action", render: (value: string) => actionLabels[value] || value }, { title: "操作人", dataIndex: "actor_name", render: personName }, { title: "原因", dataIndex: "reason" },
  ]} />;
}

export function QuotationReadOnly({ quote, compact = false }: { quote: Quote; compact?: boolean }) {
  return <div className="quotation-readonly">
    <QuotationPolicyNotice policy={quote.quotation_policy} frozen />
    {quote.source_type === "SUPPLEMENTARY" && <Typography.Text strong>补充报价</Typography.Text>}
    {quote.source_type === "SUBPROJECT" && <Alert type="info" title={(quote.flow_revision ?? 1) >= 7 ? "报价关联子项目立项" : "初始报价已随子项目立项确认"} description={`来源立项申请 #${quote.source_application_id}；后续修改按报价修订流程处理，原立项记录保留。`} />}
    {quote.source_type === "HISTORICAL_IMPORT" && <Alert type="info" title="历史导入生效报价" description="来源于历史项目主库导入，无历史审批流程；后续单价或计价方式调整按报价修订流程处理。" />}
    {!compact && <Descriptions size="small" colon={false} column={{ xs: 1, sm: 2 }} items={[
      { key: "round", label: "报价轮次", children: `第 ${quote.round} 轮` },
      { key: "status", label: "报价状态", children: <EnumTag domain="quotation" value={quote.status} /> },
      { key: "price", label: quote.source_type === "SUBPROJECT" && quote.status === "SUCCEEDED" ? "当前生效单价（CNY）" : "单价（CNY）", children: formatUnitPrice(quote.unit_price) },
      { key: "pricing", label: "计价方式", children: quote.pricing_method || "—" },
      ...(quote.quoted_efficiency_visible ? [{ key: "efficiency", label: QUOTED_EFFICIENCY_LABEL, children: quotedEfficiencyValue(quote) }] : []),
    ]} />}
    <section className="stage-detail-section">
      <h2>项目计划</h2><p className="stage-detail-prose">{quote.project_plan || "—"}</p>
      <div className="quotation-delivery-grid">
        <div><h2>理论产值</h2><p className="stage-detail-prose">{quote.theoretical_output || "—"}</p></div>
        <div><h2>理论利润测算表</h2>{safeLink(quote.profit_url) ? <Typography.Link href={quote.profit_url} target="_blank" rel="noopener noreferrer">查看测算表</Typography.Link> : quote.profit_file_id ? <FilePreviewLink fileId={quote.profit_file_id} label={`已关联附件 #${quote.profit_file_id}`} /> : "—"}</div>
      </div>
    </section>
    <QuotationSigningDetails quote={quote} />
    {!compact && <section className="stage-detail-section"><h2>处理记录</h2><QuotationEvents quote={quote} /></section>}
  </div>;
}

function HistoricQuote({ id, onDenied }: { id: number; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  return state.data ? <QuotationReadOnly quote={state.data} /> : <ResourceState error={state.error} reload={state.reload} />;
}

function Content({ projectId, onChanged, navigate }: { projectId: number; onChanged: () => void; navigate?: (path: string) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const [context, project] = await Promise.all([quotationApi.context(projectId, signal), api.project(projectId, signal)]);
    return { context, project };
  }, [projectId]), { refreshOnPermissionsChanged: true });
  const [editing, setEditing] = useState(false);
  const [detailState, setDetailState] = usePersistedEntityState<QuotationDetailPersistedState>(
    "detail.quotation",
    projectId,
    DEFAULT_QUOTATION_DETAIL_STATE,
    { normalize: normalizeQuotationDetailState },
  );
  const setActiveTab = useCallback(
    (activeTab: string) => setDetailState((current) => ({ ...current, activeTab })),
    [setDetailState],
  );
  const setAmendmentPage = useCallback(
    (amendmentPage: number) => setDetailState((current) => ({ ...current, amendmentPage })),
    [setDetailState],
  );
  const [historyId, setHistoryId] = useState<number | null>(null);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { context: loaded, project } = state.data;
  // Previous rounds remain under history. A supplementary quote starts from a blank form.
  const context = loaded.source.manual_closure_id && loaded.capabilities.can_requote
    ? { ...loaded, latest_quote: null }
    : loaded;
  const quote = context.latest_quote;
  const activeTab = detailState.activeTab === "amendments" && quote?.status !== "SUCCEEDED"
    ? "content"
    : detailState.activeTab;
  const changed = () => { setActiveTab("content"); setEditing(false); setHistoryId(null); refreshTodos(); state.reload(); onChanged(); };
  const canWrite = context.capabilities.can_create || context.capabilities.can_edit || context.capabilities.can_requote;
  const source = context.source;
  const startSupplement = canWrite && Boolean(source.manual_closure_id);
  const content = <>
    {quote && quote.source_type !== "SUPPLEMENTARY" && <ApprovalHistory objectType="project_quote" objectId={quote.quote_id}/>}
    {canWrite && (!quote || editing || quote.status === "DRAFT")
      ? <section className="stage-detail-section"><h2>{startSupplement ? "补充报价" : "报价内容"}</h2><QuotationForm key={`${quote?.quote_id ?? "new"}-${quote?.version ?? 0}`} context={context} onChanged={changed} onDenied={state.deny} onCancel={quote && quote.status !== "DRAFT" ? () => setEditing(false) : undefined} /></section>
      : quote ? <div className={quote.capabilities.can_review ? "quotation-review-workspace" : undefined}><section className="stage-detail-section">
        <h2>当前报价</h2><QuotationReadOnly quote={quote} compact />
      </section><QuotationActions key={`${quote.quote_id}-${quote.version}`} quote={quote} onChanged={changed} onDenied={state.deny} /></div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无报价内容" />}
  </>;
  const history = <section className="stage-detail-section">
    <Table<Schema["QuotationHistoryOut"]> size="small" rowKey="id" pagination={false} scroll={{ x: 600 }} dataSource={context.history} columns={[
      { title: "报价版本", key: "version_label", render: (_, row) => `第 ${row.round} 轮` }, { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="quotation" value={value} /> }, { title: "计价方式", dataIndex: "pricing_method" }, { title: "单价（CNY）", dataIndex: "unit_price", render: (value: string | null) => formatUnitPrice(value) }, { title: "提交时间", dataIndex: "submitted_at", render: formatDateTime },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => setHistoryId(row.id)}>查看历史</Button> },
    ]} />
    {historyId && <section className="quotation-history-detail" aria-label="历史报价详情"><Space><Typography.Title level={5}>历史报价详情</Typography.Title><Button onClick={() => setHistoryId(null)}>收起历史</Button></Space><HistoricQuote key={historyId} id={historyId} onDenied={state.deny} /></section>}
  </section>;
  return <div className="quotation-detail-layout">
    <section className="stage-detail-summary" aria-label="报价概况">
      <div className="quotation-detail-heading">
        <div><Typography.Title level={3}>{source.project_name}</Typography.Title>
          <Typography.Text type="secondary">{source.project_code} · {source.customer_name} · {source.pm_name || "—"}</Typography.Text></div>
        {canWrite && quote && quote.status !== "DRAFT" && !editing && <Button type="primary" onClick={() => { setActiveTab("content"); setHistoryId(null); setEditing(true); }}>提交项目报价</Button>}
        {navigate && quote?.status === "SUCCEEDED" && (quote.capabilities.can_request_amendment || quote.capabilities.can_apply_amendment) && <Button type="primary" onClick={() => navigate(`/quotations/${projectId}/amend`)}>修改报价</Button>}
      </div>
      <Space wrap><span>报价状态</span><EnumTag domain="quotation" value={quote?.status ?? "WAITING_QUOTE"} />
        {quote && <><span>项目状态</span><EnumTag domain="project" value={project.status} /></>}</Space>
      <dl className="stage-detail-facts">
        <div><dt>{quote?.source_type === "SUBPROJECT" && quote.status === "SUCCEEDED" ? "当前生效单价（CNY）" : "单价（CNY）"}</dt><dd>{formatUnitPrice(quote?.unit_price)}</dd></div>
        <div><dt>计价方式</dt><dd>{quote?.pricing_method || "—"}</dd></div>
        {quote?.quoted_efficiency_visible && <div><dt>{QUOTED_EFFICIENCY_LABEL}</dt><dd>{quotedEfficiencyValue(quote)}</dd></div>}
        <div><dt>已提交报价</dt><dd>{quote?.submitted_round_count ?? 0} 次</dd></div>
      </dl>
      <div className="quotation-detail-reference"><span>报价版本：<span>{quote ? `第 ${quote.round} 轮 · V${quote.version}` : "提交后生成"}</span></span>{quote?.submitted_at && <span>提交时间：{formatDateTime(quote.submitted_at)}</span>}</div>
    </section>
    {context.blocked_reason && (!quote || ["DRAFT", "RETURNED"].includes(quote.status)) && <Alert type="info" showIcon title={context.blocked_reason} />}
    <section className="stage-detail-tabs" aria-label="报价资料">
      <Tabs activeKey={activeTab} onChange={setActiveTab} tabBarGutter={16} items={[
        { key: "content", label: "报价内容", children: content },
        { key: "events", label: "处理记录", children: <section className="stage-detail-section">{quote ? <QuotationEvents quote={quote} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无处理记录" />}</section> },
        { key: "history", label: `历史报价（${context.history.length}）`, children: history },
        ...(quote?.status === "SUCCEEDED" ? [{ key: "amendments", label: "报价修改记录", children: <section className="stage-detail-section"><QuotationAmendmentRecords projectId={projectId} page={detailState.amendmentPage} onPageChange={setAmendmentPage} navigate={navigate} onDenied={state.deny} />{navigate && <AdjustmentLink projectId={projectId} navigate={navigate} onDenied={state.deny} />}</section> }] : []),
        { key: "source", label: "关联信息", children: <section className="stage-detail-section" aria-label="项目关联字段">
          <h2>项目关联字段</h2>
          <dl className="quotation-source-grid">{[
            ["项目标识", source.project_id], ["项目编号", source.project_code], ["需求标识", source.requirement_code || source.requirement_id],
            ["试标标识", source.trial_id ?? "—"], ["立项申请标识", source.initiation_id ?? "—"], ["客户", source.customer_name], ["项目状态", enumLabel("project", project.status)],
          ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        </section> },
      ]} />
    </section>
  </div>;

}

export function QuotationDrawer({ projectId, onClose, onChanged, navigate }: { projectId: number; onClose: () => void; onChanged: () => void; navigate?: (path: string) => void }) {
  return <Drawer title="项目报价" open onClose={onClose} size="min(760px, 100vw)" className="quotation-drawer" destroyOnHidden><Content key={projectId} projectId={projectId} onChanged={onChanged} navigate={navigate} /></Drawer>;
}

export function QuotationDetailPage({ projectId, onClose, navigate, backLabel }: { projectId: number; onClose: () => void; navigate?: (path: string) => void; backLabel?: string }) {
  return <div className="quotation-detail-page"><CommercialDetail title="项目报价" onBack={onClose} backLabel={backLabel}><Content key={projectId} projectId={projectId} onChanged={() => {}} navigate={navigate} /></CommercialDetail></div>;
}

function AdjustmentLink({ projectId, navigate, onDenied }: { projectId: number; navigate: (path: string) => void; onDenied: (e: Error) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.context(projectId, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied(e); throw e; } }, [projectId, onDenied]), { refreshOnPermissionsChanged: true });
  return state.data?.capabilities.can_view_adjustments ? <Button onClick={() => navigate(`/quotations/${projectId}/adjustments`)}>查看财务差额</Button> : null;
}

export function QuotationHistoryPage({ projectId, quoteId, onClose }: { projectId: number; quoteId: number; onClose: () => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const quote = await quotationApi.detail(quoteId, signal);
    if (quote.project_id !== projectId) throw new ApiError(404, "报价与项目不匹配");
    return quote;
  }, [projectId, quoteId]), { refreshOnPermissionsChanged: true });
  return <div className="quotation-detail-page"><CommercialDetail title="历史报价" onBack={onClose}>
    {state.data ? <><Typography.Title level={3}>{state.data.source.project_name}</Typography.Title><QuotationReadOnly quote={state.data} /></> : <ResourceState error={state.error} reload={state.reload} />}
  </CommercialDetail></div>;
}
