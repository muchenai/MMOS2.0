import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Drawer, Space, Table, Typography } from "antd";
import type { Schema } from "../projects/api";
import { ApiError, api } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { ProjectLifecycle } from "../projects/ProjectLifecycle";
import { safeLink } from "../projects/fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { refreshTodos } from "../todos/api";
import { quotationApi, type Quote } from "./api";
import { QuotationForm } from "./QuotationForm";
import { QuotationActions } from "./QuotationActions";
import { CommercialDetail } from "@mmos/ui";

const actionLabels: Record<string, string> = { CREATE: "创建报价", EDIT: "修改草稿", SUBMIT: "提交报价", APPROVE: "通过报价", RETURN: "退回报价" };

export function QuotationReadOnly({ quote }: { quote: Quote }) {
  return <>
    <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
      { key: "id", label: "报价标识", children: quote.quote_id }, { key: "round", label: "报价轮次", children: quote.round },
      { key: "status", label: "报价状态", children: <EnumTag domain="quotation" value={quote.status} /> }, { key: "pricing", label: "计价方式", children: quote.pricing_method || "—" },
      { key: "price", label: "单价（CNY）", children: quote.unit_price ?? "—" }, { key: "submitted", label: "提交时间", children: formatDateTime(quote.submitted_at) },
      { key: "plan", label: "项目计划", span: 2, children: <span className="quotation-multiline">{quote.project_plan || "—"}</span> },
      { key: "output", label: "理论产值", children: <span className="quotation-multiline">{quote.theoretical_output || "—"}</span> },
      { key: "profit", label: "理论利润测算表", children: safeLink(quote.profit_url) ? <Typography.Link href={quote.profit_url} target="_blank" rel="noopener noreferrer">查看测算表</Typography.Link> : quote.profit_file_id ? <Typography.Link href={`/api/v1/integrations/files/${quote.profit_file_id}/download`} target="_blank" rel="noopener noreferrer">已关联附件 #{quote.profit_file_id}</Typography.Link> : "—" },
    ]} />
    <Typography.Title level={5}>处理记录</Typography.Title>
    <Table<Schema["QuotationEventOut"]> size="small" rowKey="id" dataSource={quote.events} pagination={false} scroll={{ x: 500 }} columns={[
      { title: "时间", dataIndex: "recorded_at", render: formatDateTime }, { title: "动作", dataIndex: "action", render: (value: string) => actionLabels[value] || value }, { title: "操作人", dataIndex: "actor_name", render: personName }, { title: "原因", dataIndex: "reason" },
    ]} />
  </>;
}

function HistoricQuote({ id, onDenied }: { id: number; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => quotationApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  return state.data ? <QuotationReadOnly quote={state.data} /> : <ResourceState error={state.error} reload={state.reload} />;
}

function Content({ projectId, onChanged }: { projectId: number; onChanged: () => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const [context, project] = await Promise.all([quotationApi.context(projectId, signal), api.project(projectId, signal)]);
    return { context, project };
  }, [projectId]), { refreshOnPermissionsChanged: true });
  const [editing, setEditing] = useState(false);
  const [historyId, setHistoryId] = useState<number | null>(null);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { context, project } = state.data;
  const quote = context.latest_quote;
  const changed = () => { setEditing(false); setHistoryId(null); refreshTodos(); state.reload(); onChanged(); };
  const canWrite = context.capabilities.can_create || context.capabilities.can_edit || context.capabilities.can_requote;
  const source = context.source;
  return <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    <Space wrap>{canWrite && quote && quote.status !== "DRAFT" && !editing && <Button type="primary" onClick={() => { setHistoryId(null); setEditing(true); }}>提交项目报价</Button>}</Space>
    <section aria-label="项目关联字段">
      <Typography.Title level={5}>项目关联字段</Typography.Title>
      <dl className="quotation-source-grid">{[
        ["报价标识", quote?.quote_id ?? "提交后生成"], ["项目标识", source.project_id], ["项目编号", source.project_code],
        ["需求标识", source.requirement_code || source.requirement_id], ["试标标识", source.trial_id ?? "—"], ["立项申请标识", source.initiation_id ?? "—"],
        ["客户", source.customer_name], ["项目状态", enumLabel("project", project.status)], ["报价次数", quote?.submitted_round_count ?? 0],
      ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    </section>
    {context.blocked_reason && <Alert type="info" showIcon title={context.blocked_reason} />}
    {canWrite && (!quote || editing || quote.status === "DRAFT") ? <section><Typography.Title level={5}>报价内容</Typography.Title><QuotationForm key={`${quote?.quote_id ?? "new"}-${quote?.version ?? 0}`} context={context} onChanged={changed} onDenied={state.deny} onCancel={quote && quote.status !== "DRAFT" ? () => setEditing(false) : undefined} /></section> : quote && <section>
      <Typography.Title level={5}>当前报价</Typography.Title><QuotationReadOnly quote={quote} />
      <QuotationActions quote={quote} onChanged={changed} onDenied={state.deny} />
      {quote.status === "SUCCEEDED" && project.status === "ESTABLISHED" && <ProjectLifecycle projectId={projectId} projectVersion={project.version} executionPlan={project.execution_plan} actions={project.lifecycle_actions as Schema["DeliveryAction"]["action"][]} onChanged={changed} onDenied={state.deny} />}
    </section>}
    {context.history.length > 0 && <section><Typography.Title level={5}>历史报价</Typography.Title>
      <Table<Schema["QuotationHistoryOut"]> size="small" rowKey="id" pagination={false} scroll={{ x: 600 }} dataSource={context.history} columns={[
        { title: "报价标识", dataIndex: "id" }, { title: "轮次", dataIndex: "round" }, { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="quotation" value={value} /> }, { title: "计价方式", dataIndex: "pricing_method" }, { title: "单价（CNY）", dataIndex: "unit_price" }, { title: "提交时间", dataIndex: "submitted_at", render: formatDateTime },
        { title: "操作", render: (_, row) => <Button type="link" onClick={() => setHistoryId(row.id)}>查看历史</Button> },
      ]} />
      {historyId && <section aria-label="历史报价详情"><Space><Typography.Title level={5}>历史报价详情</Typography.Title><Button onClick={() => setHistoryId(null)}>收起历史</Button></Space><HistoricQuote key={historyId} id={historyId} onDenied={state.deny} /></section>}
    </section>}
  </Space>;
}

export function QuotationDrawer({ projectId, onClose, onChanged }: { projectId: number; onClose: () => void; onChanged: () => void }) {
  return <Drawer title="项目报价" open onClose={onClose} size="min(760px, 100vw)" className="quotation-drawer" destroyOnHidden><Content key={projectId} projectId={projectId} onChanged={onChanged} /></Drawer>;
}

export function QuotationDetailPage({ projectId, onClose }: { projectId: number; onClose: () => void }) {
  return <CommercialDetail title="项目报价" onBack={onClose}><Content key={projectId} projectId={projectId} onChanged={() => {}} /></CommercialDetail>;
}
