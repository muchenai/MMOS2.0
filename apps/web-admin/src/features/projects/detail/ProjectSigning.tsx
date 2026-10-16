import { Button, Space, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { ApiError, type Schema } from "../api";
import { formatDateTime } from "../../../shared/presentation/dateTime";
import { useCallback } from "react";
import { useResource } from "../useResource";
import { amendmentApi } from "../../quotations/amendmentApi";

type Summary = Schema["ProjectSigningSummary"];
const labels: Record<Summary["state"], string> = { CONFIRMED: "已确认", PENDING: "待确认", HISTORICAL: "历史未记录", NOT_REQUIRED: "无需确认" };
const newQuoteLabels: Record<string, string> = { DRAFT: "当前有新报价草稿", SUBMITTED: "当前有新报价待审核", RETURNED: "当前新报价已退回" };

export function ProjectSigningStatus({ summary }: { summary: Summary }) {
  return <ValueTag label={labels[summary.state]} tone={summary.state === "CONFIRMED" ? "success" : summary.state === "PENDING" ? "attention" : "neutral"} />;
}

export function ProjectSigningCell({ projectId, summary, navigate }: {
  projectId: number; summary: Summary | null | undefined; navigate: (path: string) => void;
}) {
  if (!summary) return <>—</>;
  return <Button type="link" className="project-signing-cell" aria-label="查看签单情况" onClick={() => navigate(`/projects/${projectId}/signing`)}><span>
    <ProjectSigningStatus summary={summary} />
    {summary.signing_confirmed_at && <small>{formatDateTime(summary.signing_confirmed_at)}</small>}
    {summary.has_newer_quote && <small>上次通过记录</small>}
  </span></Button>;
}

export function ProjectSigningDetails({ projectId, summary, navigate, onDenied }: {
  projectId: number; summary: Summary | null | undefined; navigate: (path: string) => void; onDenied: (e: Error) => void;
}) {
  if (!summary) return <p className="pd-empty">暂无报价查看权限，签单资料不可见。</p>;
  const file = summary.signing_file_id;
  const previewable = ["image/png", "image/jpeg", "image/webp", "application/pdf"].includes(summary.signing_file_content_type);
  return <div className="pd-signing">
    <div className="pd-signing-summary">
      {summary.quote_id && <Typography.Text type="secondary">来自第 {summary.quote_round} 轮已通过报价</Typography.Text>}
      {summary.has_newer_quote && <Typography.Text type="secondary">{newQuoteLabels[summary.latest_quote_status ?? ""] ?? "当前有新一轮报价"}，下列资料仍为上次通过记录。</Typography.Text>}
      {!summary.quote_id && summary.latest_quote_status && <Typography.Text type="secondary">{({ DRAFT: "当前报价为草稿", SUBMITTED: "当前报价待审核", RETURNED: "当前报价已退回" } as Record<string, string>)[summary.latest_quote_status] ?? "当前报价尚未通过"}，尚无审核通过记录。</Typography.Text>}
    </div>
    <dl className="pd-field-grid pd-signing-fields">
      <div className="pd-field"><dt>AIDP项目ID</dt><dd>{summary.aidp_project_id ? <Typography.Text copyable>{summary.aidp_project_id}</Typography.Text> : "未填写"}</dd></div>
      <div className="pd-field"><dt>AIDP子项目ID</dt><dd>{summary.aidp_subproject_id ? <Typography.Text copyable>{summary.aidp_subproject_id}</Typography.Text> : "未填写"}</dd></div>
      <div className="pd-field"><dt>确认结果</dt><dd><ProjectSigningStatus summary={summary} /></dd></div>
      <div className="pd-field"><dt>确认时间（北京时间）</dt><dd>{summary.signing_confirmed_at ? formatDateTime(summary.signing_confirmed_at) : "未记录"}</dd></div>
      <div className="pd-field pd-field--wide"><dt>签单凭证</dt><dd>{file ? <Space wrap>
        <Typography.Link href={`/api/v1/integrations/files/${file}/download`} target="_blank" rel="noreferrer">{summary.signing_file_name || "下载凭证"}</Typography.Link>
        {previewable && <Typography.Link href={`/api/v1/integrations/files/${file}/preview`} target="_blank" rel="noreferrer">预览凭证</Typography.Link>}
      </Space> : "未记录"}</dd></div>
    </dl>
    {summary.quote_id && <Button type="link" className="pd-signing-source" onClick={() => navigate(`/quotations/${projectId}/history/${summary.quote_id}`)}>查看对应报价</Button>}
    {summary.quote_id && <CurrentQuotationEntry projectId={projectId} navigate={navigate} onDenied={onDenied} />}
  </div>;
}

function CurrentQuotationEntry({ projectId, navigate, onDenied }: { projectId: number; navigate: (path: string) => void; onDenied: (e: Error) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.context(projectId, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied(e); throw e; } }, [projectId, onDenied]), { refreshOnPermissionsChanged: true });
  return <Space wrap><Button onClick={() => navigate(`/quotations/${projectId}`)}>查看当前报价及修改记录</Button>{state.data && (state.data.capabilities.can_request || state.data.capabilities.can_apply) && <Button onClick={() => navigate(`/quotations/${projectId}/amend`)}>修改报价</Button>}{state.data?.capabilities.can_view_adjustments && <Button onClick={() => navigate(`/quotations/${projectId}/adjustments`)}>查看财务差额</Button>}</Space>;
}
